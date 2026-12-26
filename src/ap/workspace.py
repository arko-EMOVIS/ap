"""One AP folder and everything AP knows about it: reads the files, runs the engine, keeps the
last result, and saves marks. The bridge has one for the real folder and one for the demo.

A refresh runs on its own thread, one at a time. Whatever goes wrong in it, the last result stays
and the person is told why. The result is kept in the cache, so the next start shows it at once.
"""

from __future__ import annotations

import errno
import hashlib
import json
import logging
import math
import re
import threading
import time
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from ap import (
    accrual_desk,
    claude_run,
    excel,
    folders,
    listing,
    metrics,
    recorded,
    saving,
    sources,
)
from ap.accrual_model import Accrual
from ap.activity import Activity
from ap.blank_id import Rows, name_key
from ap.duplicates import find_duplicates, not_dismissed
from ap.engine.util import using
from ap.errors import APError
from ap.export_check import Counts
from ap.folders import Folders
from ap.history import History
from ap.inbox import Inbox, read_pdf_of
from ap.io.safe import WriteArea, read_steady
from ap.lines import LineStore, check
from ap.marks import LONG_AGO, MarkStore, Typed
from ap.match_settings import WHOLE, Refused, SettingsStore, other_settings
from ap.model import (
    Act,
    EngineInput,
    Invoice,
    LineRule,
    Mark,
    MoveRow,
    PdfChoice,
    ReminderList,
    RenameRow,
    Review,
    RunInfo,
    Snapshot,
    Stamping,
)
from ap.new_invoice_model import NewInvoices, SavedCopy
from ap.po_months import by_month
from ap.progress import Progress, posted_days
from ap.reminders import ReminderStore, build_list, for_later, said_now, starts_unticked
from ap.renaming import Row
from ap.saving import Desk
from ap.stamping import PREFIX, Ask, Done, Stamper
from ap.tax_review import Result as TaxResult
from ap.tax_review import TaxWatch, check_done

log = logging.getLogger(__name__)

Engine = Callable[[EngineInput, Callable[[str], None]], Review]
CACHE_VERSION = 5
STEPS = (
    "Reading the tracker",
    "Reading the SAP exports",
    "Reading Claude's results",
    "Looking through the PDF folders",
    "Matching",
    "Finishing",
)
FILED = timedelta(days=7)  # a PDF AP filed is not called misplaced this long
MIN_BETWEEN = 60.0  # seconds between refreshes AP starts by itself
AFTER_FAILURE = 300.0  # and after one that failed, while nothing changed
LATER = "later-"  # a paid invoice's PDF: looked for when the person opens it
PDF_MAX = 80 * 1024 * 1024
REFRESH_FAILED = "The refresh did not finish. What you see is from the last one that did."


def run_engine(inp: EngineInput, progress: Callable[[str], None]) -> Review:
    from ap.engine import review  # pandas loads only when it is needed

    return review(inp, progress)


def _replace_bad_numbers(value: Any) -> tuple[Any, int]:
    """NaN and infinity are not JSON and would stop the whole page: 0 instead, and counted."""
    if isinstance(value, float) and not math.isfinite(value):
        return 0.0, 1
    if isinstance(value, dict):
        n, out = 0, {}
        for k, v in value.items():
            out[k], bad = _replace_bad_numbers(v)
            n += bad
        return out, n
    if isinstance(value, list):
        pairs = [_replace_bad_numbers(v) for v in value]
        return [v for v, _ in pairs], sum(b for _, b in pairs)
    return value, 0


def _without(state: dict[str, Any], keys: set[str]) -> dict[str, Any]:
    """Claude's memory without the Wrong marks put back in AP, and without what they rejected."""
    if not keys:
        return state
    left = [k for k in state.get("wrong_keys") or [] if k not in keys]

    def rejected(some) -> set[tuple[str, str]]:
        parts = [str(k).split("|", 3) for k in some]
        return {
            (p[0], ref)
            for p in parts
            if len(p) == 4 and p[2] in ("PR/PO", "GR")
            for ref in re.findall(r"(?:45|20)\d{8}", p[3])
        }

    gone = rejected(keys) - rejected(left)
    feedback = [
        f for f in state.get("feedback") or [] if f[2] or (str(f[0]), str(f[1])) not in gone
    ]
    return {**state, "wrong_keys": left, "feedback": feedback}


_SAID = {
    "done": ("done", "Marked done"),
    "wrong": ("wrong", "Dismissed"),
    "emailed": ("mark", "Marked emailed"),
}


def _later_id(i: Invoice) -> str:
    return LATER + hashlib.sha256(i.id.encode()).hexdigest()[:24]


def _later(i: Invoice) -> Invoice:
    """With an id to ask for its PDF with, when that is not in a folder a refresh reads."""
    if i.file_id or not (i.file_name or i.number):
        return i
    return i.model_copy(update={"file_id": _later_id(i)})


class Workspace:
    def __init__(
        self,
        root: Path,
        cache: Path,
        *,
        demo: bool = False,
        engine: Engine = run_engine,
        emit: Callable[[str, Any], None] = lambda name, payload: None,
        today: Callable[[], date] = date.today,
        now: Callable[[], datetime] = lambda: datetime.now().astimezone(),
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.folders = Folders(Path(root))
        self.cache = cache
        self.demo = demo
        self.today, self.now, self.sleep, self.clock = today, now, sleep, clock
        self.engine, self.emit = engine, emit
        self.area = WriteArea(cache, self.folders.data, sleep=sleep)
        backups = cache / "backups"
        self.marks = MarkStore(self.area, self.folders.data, backups, now=now)
        self.lines = LineStore(self.area, self.folders.data, backups, now=now)
        self.history = History(self.area, self.folders.data, backups, now=now)
        self.progress = Progress(self.area, self.folders.data, backups, now=now)
        self.activity = Activity(self.area, self.folders.data, backups, now=now)
        self.activity.undoers.update(mark=self._undo_mark, line=self._undo_line)
        self.settings = SettingsStore(
            self.area, self.folders.data, backups, now=now,
            setup=lambda: claude_run.load_setup(self.folders, self.sleep),
            used=lambda: claude_run.last_settings(self.folders, self.sleep),
            acts=self._sure_acts,
        )  # fmt: skip
        self.activity.undoers["setting"] = self.settings.undo
        self.activity.undoers[WHOLE] = self.settings.undo_choice
        self.stamper = Stamper(self.folders, self.activity, cache / "stamps", sleep=sleep)
        self.activity.undoers.update(stamp=self._undo_stamps, move=self._undo_stamps)
        self.activity.undoers["rename"] = self._undo_stamps
        # the history itself says what was recorded: marking the act undone is all of it
        self.activity.undoers["assign"] = lambda saved: self.reminder_store.assign(
            str(saved["key"]), str(saved["name"]), str(saved["says"]),
            str(saved["since"]) or LONG_AGO.isoformat(), str(saved.get("vendor") or ""),
        )  # fmt: skip
        self.activity.undoers[recorded.KIND] = lambda saved: None
        self.reminder_store = ReminderStore(self.area, self.folders.data, backups, now=now)
        self.copies = sources.Copies(self.area, cache, sleep)
        self.counts = Counts(self.area, cache / "export-counts.json")
        self.taxes = TaxWatch(
            self.area, cache / "taxes.json", self.pdf_path, emit=emit, today=today, sleep=sleep
        )
        self.inbox = Inbox(self.area, cache / "emails.json", emit=emit, sleep=sleep)
        self.desk = Desk(
            self.folders, self.area, backups, self.activity, self.inbox, self.stamper.pdfs,
            now=now, sleep=sleep,
        )
        self.activity.undoers[saving.KIND] = self.desk.undo
        self.accruals = accrual_desk.AccrualDesk(
            self.area, self.folders.data, backups, self.activity, now=now
        )
        self.activity.undoers[accrual_desk.KIND] = self.accruals.undo
        self._lock = threading.RLock()  # the fields below
        self._read_from: tuple[Path, Path] | None = None  # the copies of the last refresh
        self._known: Any = None  # what New Invoices needs of them
        self._engine_read: EngineInput | None = None  # what the engine read in it
        self._recording = threading.Lock()
        self._running: threading.Thread | None = None
        self._snapshot: Snapshot | None = None
        self._paths: dict[str, str] = {}
        self._found: dict[str, Path] = {}  # paid invoices' PDFs already looked for
        self._workbook_marks: dict[str, Typed] = {}
        self._old_wrong: dict[str, str] = {}  # only Claude's run remembers: since when
        self._signature: Any = None  # of the files the snapshot was made from
        self._tried: Any = None
        self._waiting: Any = None
        self._started = -math.inf
        self._load_cache()

    # -- the last result ---------------------------------------------------------------------
    @property
    def _cache_file(self) -> Path:
        return self.cache / "snapshot.json"

    def _load_cache(self) -> None:
        try:
            raw = json.loads(self._cache_file.read_text(encoding="utf-8"))
            if raw["version"] != CACHE_VERSION or raw["root"] != str(self.folders.root):
                return
            self._snapshot = Snapshot.model_validate(raw["snapshot"])
            self._paths = {str(k): str(v) for k, v in raw["paths"].items()}
            self._workbook_marks = {
                k: Typed(Mark.model_validate(v), datetime.fromisoformat(since), bool(again))
                for k, (v, since, again) in raw["workbook_marks"].items()
            }
            self._old_wrong = {str(k): str(at) for k, at in raw.get("old_wrong", {}).items()}
            self._signature = raw["signature"]
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, TypeError, AttributeError, ValidationError):
            # from another version of AP, or damaged: the next refresh makes a new one
            log.info("the saved result could not be used", exc_info=True)
            self._snapshot = None

    def _save_cache(self) -> None:
        assert self._snapshot is not None
        try:
            self.area.write_json(
                self._cache_file,
                {
                    "version": CACHE_VERSION,
                    "root": str(self.folders.root),
                    "snapshot": self._snapshot.model_dump(mode="json"),
                    "paths": self._paths,
                    "workbook_marks": {
                        k: [t.mark.model_dump(mode="json"), t.since.isoformat(), t.carried]
                        for k, t in self._workbook_marks.items()
                    },
                    "old_wrong": self._old_wrong,
                    "signature": self._signature,
                },
            )
        except (OSError, ValueError, APError):
            log.warning("the result could not be kept for the next start", exc_info=True)

    def current_marks(self) -> dict[str, Mark]:
        """The marks that count for the tracker's rows as they are now."""
        return self._rows_now().read(self._kept_marks(), self.marks.put_back())

    def _rows_now(self) -> Rows:
        with self._lock:
            snap = self._snapshot
        return Rows((i.number, i.vendor_id, i.vendor) for i in snap.invoices) if snap else Rows()

    def _kept_marks(self) -> dict[str, Mark]:
        with self._lock:
            workbook, old = self._workbook_marks, self._old_wrong
        marks = self.marks.load(workbook)
        for key in self.marks.still_wrong(old):
            marks.setdefault(key, Mark(status="wrong", at=LONG_AGO))
        return marks

    def clear_mark(self, key: str) -> None:
        with self._lock:
            typed = self._workbook_marks.get(key) if isinstance(key, str) else None
        self.marks.clear(key, typed.mark if typed else None)
        self.activity.taken_back(key)

    def give_line(self, fields: Any) -> LineRule:
        """Saves whose a line is. Not a PR that became several POs: nobody can tell which."""
        ref, snap = check(fields).po, self.snapshot()
        pos = snap.split_prs.get(ref) if snap else None
        if pos:
            from ap.engine.lines import became  # pandas comes with it, so only when needed

            raise APError("invalid_input", became(ref, pos))
        rule = self.lines.add(fields)
        when = f"invoice {rule.invoice}" if rule.invoice else "from now on"
        self.activity.add(
            "line",
            f"Reassigned the {rule.item} line to {rule.person}, {when}",
            {"do": "line", "rule": rule.model_dump(mode="json")},
        )
        return rule

    def _undo_line(self, saved: dict[str, Any]) -> None:
        self.lines.remove(saved.get("rule"))

    def snapshot(self) -> Snapshot | None:
        """The last result with the marks as they are now."""
        with self._lock:
            snap = self._snapshot
        if snap is None:
            return None
        marks, acts = self.current_marks(), self.activity.load()
        ref_notes = self.settings.load().notes
        if self.stamper.settle(acts):
            acts = self.activity.load()
        notes = [*self.marks.warnings, *self.lines.warnings, *self.history.warnings,
                 *self.progress.warnings, *self.activity.warnings, *self.settings.warnings,
                 *self.desk.warnings]
        taxes, tax = self.taxes.review(snap.invoices, marks)
        notes += self.taxes.warnings(snap.invoices)
        warnings = list(dict.fromkeys([*notes, *snap.run.warnings]))
        run = snap.run.model_copy(update={"warnings": warnings, "demo": self.demo})
        files = snap.files
        filed = self._just_filed(acts, snap.run.refreshed_at)
        if filed and any(f.kind == "move" for f in files):
            with self._lock:
                paths = self._paths
            files = [f for f in files if f.kind != "move" or paths.get(f.file_id) not in filed]
        if any(f.kind == "rename" for f in files):  # renamed since the folders were read
            with self._lock:
                names = {k: Path(v).name for k, v in self._paths.items()}
            files = [
                f for f in files if f.kind != "rename" or names.get(f.file_id) != f.correct_name
            ]
        if any(not f.invoice_id for f in files):
            with self._lock:
                paths = self._paths
            files = saving.without_waiting(files, paths, self.desk.waiting(snap.invoices))
        paid = recorded.paid(acts, snap.invoices)
        return snap.model_copy(
            update={
                "invoices": [_later(i) if i.id in paid else i for i in snap.invoices],
                "files": files,
                "changes": [*snap.changes, *taxes.changes],
                "tax": tax,
                "marks": marks,
                "run": run,
                "duplicates": not_dismissed(snap.duplicates, marks),
                "recorded": recorded.waiting(acts, snap.invoices),
                "paid": paid,
                "notes": ref_notes,
            }
        )

    def snapshot_json(self) -> dict[str, Any] | None:
        snap = self.snapshot()
        return None if snap is None else snap.model_dump(mode="json")

    # -- refreshing ------------------------------------------------------------------------------
    @property
    def refreshing(self) -> bool:
        with self._lock:
            return self._running is not None

    def refresh(self) -> bool:
        """Start a refresh; False when one is running already."""
        with self._lock:
            if self._running is not None:
                return False
            self._running = threading.Thread(target=self._refresh, name="refresh", daemon=True)
            self._started = self.clock()
            thread = self._running
        thread.start()
        return True

    def wait(self, timeout: float | None = None) -> bool:
        """Until no refresh is running (tests, the self-test). False when time ran out."""
        with self._lock:
            thread = self._running
        if thread is not None:
            thread.join(timeout)
            return not thread.is_alive()
        return True

    def _refresh(self) -> None:
        event, payload = "refresh_failed", {"message": REFRESH_FAILED}
        try:
            self.refresh_now()
            event, payload = "snapshot", {"snapshot": self.snapshot_json()}
            with self._lock:
                invoices = self._snapshot.invoices if self._snapshot else []
        except Exception as exc:
            message = self._reason(exc)
            if message:
                payload = {"message": message}
                log.warning("refresh failed: %s", message)
            else:
                log.exception("refresh failed")
        finally:
            with self._lock:
                self._running = None
        self.emit(event, payload)
        if event == "snapshot":
            self.taxes.start(invoices)  # after the page has its result, and never in its way
            self.read_emails()

    @staticmethod
    def _reason(exc: Exception) -> str:
        """The plain sentence of an error AP raised on purpose; empty for anything else."""
        if isinstance(exc, APError):
            return exc.message
        full = getattr(exc, "winerror", 0) == 112 or getattr(exc, "errno", 0) == errno.ENOSPC
        if isinstance(exc, OSError) and full:
            return "This PC's disk is full, so AP kept its last result. Free some space first."
        try:
            from ap.engine import EngineError
        except ImportError:
            return ""
        return str(exc) if isinstance(exc, EngineError) else ""

    def _works_without_state(self, inp: EngineInput) -> bool:
        """Whether Claude's memory is what the engine cannot work with."""
        try:
            self.engine(inp.model_copy(update={"state": {}}), lambda label: None)
        except Exception:
            return False
        return True

    def _step(self, n: int, label: str = "") -> None:
        self.emit(
            "progress", {"step": n, "steps": len(STEPS), "label": label or STEPS[n - 1]}
        )

    def refresh_now(self) -> Snapshot:
        """The whole refresh, on this thread."""
        today = self.today()
        self.settings.prepare()
        signature = self.signature()
        with self._lock:
            self._tried = signature

        self._step(1)
        source = self.folders.tracker(today)
        if source is None:
            if not self.folders.root.is_dir():
                raise APError("no_folder", folders.gone(self.folders.root))
            raise APError("no_tracker", "The AP tracker was not found in its folder.")
        self.area.make_folder(self.cache)
        tracker, tracker_st = self.copies.tracker(source)

        self._step(2)
        exports = sources.find_exports(self.folders.exports, today)
        exports_copy = self.copies.exports(exports)
        files = {sources.EXPORTS[k]: exports_copy / p.name for k, p in exports.files.items()}
        with self._lock:
            has_result = self._snapshot is not None
        exports.warnings += self.counts.check(exports.folder, files, strict=has_result)

        self._step(3)
        run = claude_run.load_run(self.folders, self.sleep, today, self.area, self.cache)
        setup = self.settings.load()
        self.marks.absorb()
        self.lines.absorb()
        self.reminder_store.absorb()
        marks = self.marks.load(run.marks)
        since = run.state.get("wrong_at")
        since = since if isinstance(since, dict) else {}
        old = {
            str(k): str(since.get(k) or "")
            for k in run.state.get("wrong_keys") or []
            if len(str(k).split("|")) >= 4
        }
        kept = self.marks.still_wrong(old)
        state = _without(run.state, set(old) - set(kept))

        self._step(4)
        paid = self.copies.paid_rows(tracker, today, run.last_run, run.state)
        pdfs = listing.list_pdfs(self.folders, paid)

        self._step(5)
        inp = EngineInput(
            tracker=str(tracker),
            exports=str(exports_copy),
            today=today,
            state=state,
            claude_suggestions=run.suggestions,
            setup=setup,
            marks=marks,
            put_back=self.marks.put_back(),
            line_rules=self.lines.load(),
            undone_rules=self.lines.undone,
            pdfs=pdfs.files,
            pdf_folders=pdfs.folders,
        )
        try:
            review = self.engine(inp, lambda label: self._step(5, str(label)))
        except Exception as exc:
            if self._reason(exc) or not state or not self._works_without_state(inp):
                raise
            raise APError(
                "bad_results",
                "Something in Claude's results is not as AP expects, so AP kept its last result. "
                "Run AP Matching again to make a new file.",
            ) from exc

        with self._lock:
            before = self._snapshot
        if before and len(before.invoices) > 20 and not review.invoices:
            raise APError(
                "empty_tracker",
                "The tracker has no invoices in it now. AP kept its last result. Check the tracker "
                "in Excel, then refresh.",
            )
        self._step(6)
        raw, bad = _replace_bad_numbers(review.model_dump(mode="json"))
        notes = [
            *exports.warnings,
            *self.copies.older_tracker(self.folders.root, source, today),
            *run.warnings,
            other_settings(run.settings, setup),
            *pdfs.warnings,
            *review.warnings,
        ]
        if bad:
            review = Review.model_validate(raw)
            notes.append(f"{bad} amounts could not be read and show as 0. Check them in Excel.")
        invoices = [self._with_file(i) for i in review.invoices]
        days = self.history.save_day(metrics.day_entry(invoices, review.held, today))
        posted = posted_days(review.pos, review.shared)
        seen = self.progress.save(invoices, posted, today, fresh=exports.fresh)
        with using(setup):
            pos = [
                p.model_copy(update={"by_month": by_month(p, invoices, today, review.prs)})
                for p in review.pos
            ]
        snap = Snapshot(
            run=RunInfo(
                today=today,
                refreshed_at=self.now(),
                tracker_saved_at=datetime.fromtimestamp(tracker_st.st_mtime, UTC).astimezone(),
                exports_date=exports.day,
                exports_fresh=exports.fresh,
                claude_run_at=run.run_at,
                claude_results=run.status,
                held_suggestions=len(review.held),
                warnings=list(dict.fromkeys(n for n in notes if n)),
                demo=self.demo,
            ),
            **{name: getattr(review, name) for name in _FROM_REVIEW},
            checked=[
                *review.checked,
                *check_done(
                    invoices, self.taxes.review(invoices, marks)[0].changes, marks, today
                ),
            ],
            invoices=invoices,
            pos=pos,
            duplicates=find_duplicates(invoices),
            metrics=metrics.make_metrics(
                invoices, today, days, seen, posted, review.shared, review.pos
            ),
        )
        with self._lock:
            self._snapshot = snap
            self.copies.used(tracker, exports_copy)
            self._read_from, self._known = (tracker, exports_copy), None
            self._engine_read = inp
            self._paths = {p.id: str(Path(p.folder) / p.rel) for p in pdfs.files}
            self._found = {}
            self._workbook_marks = run.marks
            self._old_wrong = old
            self._signature = signature
            self._save_cache()
        self.counts.keep()
        return snap

    @staticmethod
    def _with_file(i: Invoice) -> Invoice:
        """A paid invoice's PDF is looked for only when asked: it still gets an id to ask with."""
        return _later(i) if i.stage == "paid" else i

    # -- noticing changes ----------------------------------------------------------------------
    def signature(self) -> Any:
        """The times and sizes of every file a refresh reads, without opening one. None while
        the tracker is not there (Excel swaps the file when it saves)."""

        def seen(path: Path | None) -> list[Any] | None:
            try:
                st = path.stat() if path else None
            except OSError:
                return None
            return [path.name, st.st_mtime_ns, st.st_size] if st else None

        today = self.today()
        tracker = seen(self.folders.tracker(today))
        if tracker is None:
            return None
        try:
            found = sources.find_exports(self.folders.exports, today)
            exports = [found.folder.name, *(seen(p) for _, p in sorted(found.files.items()))]
        except (APError, OSError):
            exports = []
        others = [seen(p) for p in (self.folders.results, self.folders.workbook)]
        others += [seen(self.lines.doc.path), seen(self.folders.settings)]
        return [today.isoformat(), tracker, exports, *others, seen(self.folders.setup)]

    def tick(self) -> bool:
        """Called every few seconds: refresh when a file changed, once it has stopped changing,
        and at most once a minute. True when a refresh was started."""
        if self.refreshing:
            return False
        now = self.signature()
        with self._lock:
            if now is None or now == self._signature:
                self._waiting = None
                return False
            if now != self._waiting:
                self._waiting = now  # still being saved or synced, perhaps: look once more
                return False
            wait = AFTER_FAILURE if now == self._tried else MIN_BETWEEN
            if self.clock() - self._started < wait:
                return False
        return self.refresh()

    # -- marks -------------------------------------------------------------------------------
    def set_mark(self, key: str, status: str, note: str) -> Mark:
        return self.mark(key, status, note)[0]

    def mark(self, key: str, status: str, note: str) -> tuple[Mark, Act]:
        label = self._label(key)
        before, typed = None, None
        if isinstance(key, str):
            before, typed = self._kept_marks().get(key), self._typed(key)
        vendor = self._rows_now().vendor(key) if isinstance(key, str) else ""
        mark = self.marks.set(key, status, note, label, self._billed().get(key), vendor=vendor)
        kind, said = _SAID.get(status, ("mark", "Marked"))
        if "|TAX|" in key:
            said = "No GST or QST"
        saved = {"do": "mark", "key": key, "status": mark.status, "note": mark.note}
        if typed is not None:
            saved["typed"] = [typed.status, typed.note]  # in the workbook at that moment
        if before is not None:
            saved["before"] = before.model_dump(mode="json")
        return mark, self.activity.add(kind, f"{said}: {label or key.replace('|', ' ')}", saved)

    def _undo_mark(self, saved: dict[str, Any]) -> None:
        """Put the mark back as it was, unless AP's mark is another one by now. A mark typed in the
        workbook since stays."""
        key, made = saved["key"], (saved["status"], saved["note"])
        own = self.marks.load().get(key)
        if own is None:
            return  # taken back already
        old = Mark.model_validate(saved["before"]) if saved.get("before") else None
        if old and (own.status, own.note) == (old.status, old.note) != made:
            return
        typed = self._typed(key)
        since = typed is not None and [typed.status, typed.note] != saved.get("typed")
        if old and not since:
            self.marks.set(
                key, old.status, old.note, old.label, old.amount,
                vendor=old.vendor, since=old.since or old.at, only=made,
            )  # fmt: skip
            return
        same = typed is not None and typed.status == saved["status"]
        self.marks.clear(key, typed if same else None, only=made, leave=None if same else typed)

    def _typed(self, key: str) -> Mark | None:
        """What the AP Matching workbook says about the item."""
        with self._lock:
            typed = self._workbook_marks.get(key)
        return typed.mark if typed else None

    def _billed(self) -> dict[str, float]:
        """What each person's part of a shared invoice is, by its mark key."""
        with self._lock:
            snap = self._snapshot
        return {x.key: x.billed for s in snap.shared for x in s.shares} if snap else {}

    def _taxes(self, snap: Snapshot) -> TaxResult:
        return self.taxes.review(snap.invoices, self.current_marks())[0]

    def _label(self, key: str) -> str:
        """The item in words, so the marks file can be read by a person and by Claude."""
        with self._lock:
            snap = self._snapshot
        if snap is None:
            return ""
        by_id = {i.id: i for i in snap.invoices}
        of_tax = isinstance(key, str) and re.search(r"\|(GST|QST|TAX)\|", key)
        tax = self._taxes(snap) if of_tax else TaxResult()
        if of_tax and key in tax.vendors:
            return tax.vendors[key]

        def name(invoice_id: str) -> str:
            i = by_id.get(invoice_id)
            return f"{i.vendor} {i.number}" if i else ""

        for c in [*snap.changes, *tax.changes]:
            if c.key == key:
                to = f"{c.field} {c.now or '(blank)'} to {c.to}" if c.to else c.title
                return f"{name(c.invoice_id)}: {to}".strip(": ")
        for m in tax.recorded:
            if m.key == key:
                return f"{name(m.invoice_id)}: {m.field} not in the tracker"
        for f in snap.files:
            if f.key == key:
                return f"{name(f.invoice_id)}: {f.title}".strip(": ")
        for s in snap.shared:
            for share in s.shares:
                if share.key == key:
                    return f"{name(s.invoice_id)}: GR to post, {share.person}".strip(": ")
        for d in snap.duplicates:
            if d.key == key:
                return f"{d.vendor} {d.number}: in the tracker {len(d.invoice_ids)} times"
        for c in snap.checked:
            if c.key == key:
                return c.label
        return ""

    # -- the settings for the matching -------------------------------------------------------------
    def change_setting(self, kind: str, key: str, value: Any) -> Act | None:
        """One item of the settings, as typed; None as the value removes it. The act, or None when
        nothing changed."""
        if kind == "note" and isinstance(value, dict):
            with self._lock:
                snap = self._snapshot
            known = {i.vendor_id or i.vendor: i.vendor for i in (snap.invoices if snap else ())}
            value = {**value, "vendors": {k: v for k, v in known.items() if k}}
        if kind == "folder" and isinstance(value, dict):
            value = self._existing_folder(key, value)
        done = self.settings.change(kind, key, value)
        return self.activity.add("setting", done.text, done.undo) if done else None

    def choose_settings(self, what: str) -> Act | None:
        """This computer's copy of the settings, or the file. None: it is no question any more."""
        done = self.settings.choose(what)
        return self.activity.add("setting", *done) if done else None

    def _sure_acts(self) -> list[Act]:
        """The history. Raises when it is not all there."""
        acts = self.activity.load()
        if self.activity.doc.problem:
            raise APError("not_readable", self.activity.doc.problem)
        return acts

    def _existing_folder(self, key: str, value: dict[str, Any]) -> dict[str, Any]:
        """The vendor's folder as it is named. Refused when the company has none like it."""
        company, name = key[:4] or value.get("company"), value.get("folder")
        if company not in folders.COMPANIES or not isinstance(name, str) or not name.strip():
            return value  # ``change`` says what is wrong
        names = self.stamper.vendor_folders(company, self.settings.load())
        same = [n for n in names if n.casefold() == " ".join(name.split()).casefold()]
        if names and not same:
            raise Refused(f"{company} has no vendor folder with that name.", "folder")
        return {**value, "folder": same[0]} if same else value

    # -- Record in SAP -------------------------------------------------------------------------
    def set_recorded(self, invoice_id: str, yes: bool = True) -> Act | None:
        """A person recorded the invoice in SAP, or says it is not recorded after all. AP writes
        down that they said so, nothing else. None: it did not count as recorded anyway."""
        invoice = self.invoice(invoice_id)
        if invoice.record is None:
            raise APError("not_ready", "The tracker has this invoice as recorded already.")
        if not invoice.number:  # nothing to know it by later
            raise APError("no_number", "The tracker has no invoice number for it. Enter it first.")
        with self._recording:
            acts = self.activity.load()
            have = recorded.waiting(acts, self.snapshot().invoices).get(invoice_id)
            if yes and have:  # a second click
                return next(act for act in acts if act.id == have.act)
            if not yes and not have:
                return None
            what, undo = recorded.said(invoice, yes), recorded.undo_of(invoice, yes)
            return self.activity.add(recorded.KIND, what, undo, must=True)

    def issue_folder(self, key: str) -> Path:
        """The folder a misplaced or missing PDF belongs in, to show it."""
        with self._lock:
            snap = self._snapshot
        issue = next((f for f in (snap.files if snap else ()) if f.key == key), None)
        if issue is None:
            raise APError("not_found", "AP does not know that file. Refresh, then try again.")
        path = Path(issue.correct_folder)
        if not (issue.correct_folder and path.is_dir() and self.folders.owns(path)):
            raise APError("not_found", "The folder was not found. Is OneDrive running?")
        if listing.VENDOR_FILES in path.name.lower():  # the vendor's own folder, when it is sure
            inv = next((i for i in snap.invoices if i.id == issue.invoice_id), None)
            if inv is not None:
                known = self.settings.load().vendor_folders
                own = path / known.get(inv.company, {}).get(inv.vendor, inv.vendor)
                if own.parent == path and own.is_dir():
                    return own
        return path

    # -- Stamp and Move ------------------------------------------------------------------------
    def _for_stamping(self) -> tuple[list[Invoice], Any]:
        with self._lock:
            snap = self._snapshot
        if snap is None:
            raise APError("not_ready", "AP is still reading the tracker. Try again in a moment.")
        return snap.invoices, self.settings.load()

    def stamp_look(self, ask: Ask) -> Stamping:
        return self.stamper.look(ask, *self._for_stamping())

    def stamp_pdfs(self) -> list[PdfChoice]:
        return self.stamper.pdf_names(*self._for_stamping())

    def stamp_folders(self, company: str) -> list[str]:
        return self.stamper.vendor_folders(company, self._for_stamping()[1])

    def stamp(self, ask: Ask, ids: list[str]) -> Done:
        done = self.stamper.run(ask, ids, *self._for_stamping())
        self._follow(done.moved)
        return done

    def _misplaced(self) -> tuple[list[Any], dict[str, str]]:
        snap = self.snapshot()
        with self._lock:
            return (snap.files if snap else []), dict(self._paths)

    def look_moves(self, into: dict[str, str]) -> list[MoveRow]:
        """What AP would do with each misplaced PDF. Changes nothing."""
        return self.stamper.look_moves(*self._misplaced(), into, *self._for_stamping())

    def move(self, ids: list[str], into: dict[str, str]) -> Done:
        """Move misplaced PDFs to where the tracker says they belong."""
        done = self.stamper.move(ids, *self._misplaced(), into, *self._for_stamping())
        self._follow(done.moved)
        return done

    def look_renames(self) -> list[RenameRow]:
        """What AP would name each misnamed PDF. Changes nothing."""
        invoices, _ = self._for_stamping()
        return self.stamper.look_renames(*self._misplaced(), invoices, [*map(Row.of, invoices)])

    def rename(self, key: str, agreed: str) -> Done:
        """Give one PDF the name the tracker has for it at this moment."""
        invoices, _ = self._for_stamping()
        source = self.folders.tracker(self.today())
        if source is None:
            raise APError("no_tracker", "The AP tracker was not found in its folder.")
        rows = [Row.read(r) for r in self.copies.rows_now(source)]
        done = self.stamper.rename(key, agreed, *self._misplaced(), invoices, rows)
        self._follow(done.moved)
        return done

    def _undo_stamps(self, saved: dict[str, Any]) -> None:
        self.stamper.undo(saved)
        base = self.folders.root.parent.parent
        self._follow({base / f["to"]: base / f["from"] for f in saved["files"]})

    def _follow(self, moved: dict[Path, Path]) -> None:
        """The PDFs on screen are found where they are now, before the next refresh."""
        places = {str(a): str(b) for a, b in moved.items() if a != b}
        with self._lock:
            self._paths = {k: places.get(v, v) for k, v in self._paths.items()}
            self._found = {}

    def _just_filed(self, acts: list[Act], read_at: datetime) -> set[str]:
        """PDFs AP filed lately: the tracker does not say so yet, which is no reason to list them
        as misplaced. And misplaced ones AP moved since the folders were read. Each is where AP's
        later moves and renames put it."""
        base, since = self.folders.root.parent.parent, self.now() - FILED
        filed: set[str] = set()
        for act in reversed(acts):  # oldest first
            if act.undone is not None or not act.undo:
                continue
            new = act.kind == "stamp" and act.at > since or act.kind == "move" and act.at >= read_at
            for f in act.undo.get("files", ()):
                if f["to"] != f["from"] and (new or f["from"] in filed):
                    filed.discard(f["from"])
                    filed.add(f["to"])
        return {str(base / f) for f in filed}

    # -- New Invoices --------------------------------------------------------------------------
    def read_emails(self) -> bool:
        """Reads what is new in the email folder, in the background. False: no folder is chosen,
        or it is being read already."""
        return self.desk.emails is not None and self.inbox.start(self.desk.emails)

    def new_invoices(self) -> NewInvoices:
        """The list as it is now, against the tracker and the exports of the last refresh."""
        with self._lock:
            read_from, known = self._read_from, self._known
        setup = self.settings.load()
        if known is not None and known.setup == setup:
            with using(setup):
                return self.desk.review(known)
        if read_from is None:
            raise APError("not_ready", "AP did not read the tracker yet. Refresh first.")
        from ap.engine.loading import load_exports, load_tracker  # pandas comes with it
        from ap.new_invoices import Known

        try:
            tracker, exports = load_tracker(read_from[0]), load_exports(read_from[1])
        except Exception as exc:
            raise APError("not_ready", self._reason(exc) or REFRESH_FAILED) from exc
        known = Known.of(tracker, exports, folders=self.desk.folders_to_save(), setup=setup)
        with self._lock:
            if self._read_from is read_from:
                self._known = known
        with using(setup):
            return self.desk.review(known)

    def save_new(self, item_id: str, name: str, company: str) -> SavedCopy:
        """Saves the PDF of one new invoice under the name and in the company the person saw."""
        item = next((i for i in self.new_invoices().items if i.id == item_id), None)
        if item is None:
            raise APError("not_found", "AP does not know that PDF. Refresh, then try again.")
        return self.desk.save(item, name, company)

    def _known_now(self) -> Any:
        with self._lock:
            known = self._known
        if known is None:
            self.new_invoices()  # makes it, or says that AP is not ready
        with self._lock:
            if self._known is None:  # a refresh ended in this moment
                raise APError("not_ready", "AP is reading the tracker. Try again in a moment.")
            return self._known

    def new_invoices_page(self) -> dict[str, Any]:
        """What New Invoices shows: the list, and the tracker's row of what was saved."""
        from ap.tracker_row import make_row, read_columns

        found = self.new_invoices()
        found.items = [i for i in found.items if i.state != "done"]
        known = self._known_now()
        rows: dict[str, Any] = {}
        problem = ""
        saved = [i for i in found.items if i.state == "enter"]
        if saved:
            with self._lock:
                read_from = self._read_from
            kept = {c.id: c for some in self.desk.store.copies().values() for c in some}
            try:
                assert read_from is not None
                columns = read_columns(read_from[0])
                for i in saved:
                    if copy := kept.get(i.saved[0].id):
                        rows[i.id] = make_row(copy.values, known, columns).model_dump(mode="json")
            except APError as exc:
                rows, problem = {}, exc.message
        return {
            "list": found.model_dump(mode="json"),
            "rows": rows,
            "row_problem": problem,
            "companies": [
                {"code": c, "name": known.companies.get(c, c)} for c in folders.COMPANIES
            ],
            "folders": {c: f"{c}, {p.name}" for c, p in self.desk.folders_to_save().items()},
        }

    def new_choices(self) -> dict[str, Any]:
        """The vendors, people, POs and PRs to select from."""
        from ap.tracker_row import choices

        return choices(self._known_now())

    def type_new(self, item_id: str, values: dict[str, Any]) -> None:
        """What a person entered in one or more fields; None puts back what AP found. Another
        vendor takes the ID that belonged to the one before with it."""
        if "vendor" in values and "vendor_id" not in values:
            values = {**values, "vendor_id": None}
        checked = {f: v if v is None else saving.typed_value(f, v) for f, v in values.items()}
        for field, value in checked.items():
            self.desk.type(item_id, field, value)

    def _email_of(self, pdf: str) -> Path:
        files = self.inbox.files_with(pdf)
        if self.desk.emails is None or not files:
            raise APError("not_found", "The email of this PDF is not in the folder any more.")
        return self._email(files[0])

    def _email(self, file: str) -> Path:
        """An email of the folder, to open it. Only names AP found there."""
        folder = self.desk.emails
        if folder is None or not self.inbox.has(file) or not (folder / file).is_file():
            raise APError("not_found", "The email is not in the folder any more.")
        return folder / file

    def email_path(self, *, file: str = "", pdf: str = "") -> Path:
        return self._email_of(pdf) if pdf else self._email(file)

    def new_pdf_place(self, pdf: str) -> Path:
        """Where to show a new invoice's PDF: the copy AP saved, or else its email."""
        copies = self.desk.store.copies().get(pdf, [])
        there = [p for c in copies if (p := self.folders.root.parent.parent / c.path).is_file()]
        return there[0] if there else self._email_of(pdf)

    def new_pdf(self, pdf: str) -> tuple[str, bytes]:
        """The PDF as it is in its email."""
        email = self._email_of(pdf)
        data = read_pdf_of(email.parent, email.name, pdf, self.sleep)
        return self.inbox.pdf_name(pdf), data

    # -- Accrual -------------------------------------------------------------------------------
    def _accrual_inputs(self) -> accrual_desk.Inputs:
        with self._lock:  # of one refresh
            read, workbook, snap = self._engine_read, self._workbook_marks, self._snapshot
        if read is None or snap is None:
            raise APError("not_ready", "AP did not read the tracker yet. Refresh first.")
        read = read.model_copy(update={"marks": self.marks.load(workbook)})
        new, notes = [], []
        if self.desk.emails is not None and self.desk.emails.is_dir():
            try:
                new = self.new_invoices().items
            except APError as exc:
                notes.append(f"The invoices of New Invoices are not here. {exc.message}")
        return accrual_desk.Inputs(
            read, recorded=recorded.waiting(self.activity.load(), snap.invoices), new=new,
            invoices=snap.invoices, warnings=notes,
        )

    def accrual(self, month: str) -> Accrual:
        """The month's accrual as it is now. The first time after a refresh it takes a while."""
        return self.accrual_page(month)[0]

    def accrual_page(self, month: str) -> tuple[Accrual, dict[str, Any]]:
        """And what the person chose in it."""
        try:
            return self.accruals.page(month, self._accrual_inputs())
        except APError:
            raise
        except OSError as exc:  # a refresh is replacing the copies at this moment
            log.warning("the accrual could not be made", exc_info=True)
            raise APError("not_ready", "AP is reading the tracker. Try again in a moment.") from exc

    def choose_accrual(
        self, month: str, invoice: str, change: dict[str, Any], about: dict[str, Any] | None = None
    ) -> Act | None:
        return self.accruals.choose(month, invoice, change, self._accrual_inputs(), about)

    # -- reminders -----------------------------------------------------------------------------
    def reminders(self) -> ReminderList:
        """The list as it is now: made fresh, so a tick or a send shows at once."""
        saved = self.reminder_store.load(self._rows_now())
        with using(self.settings.load()):
            out = build_list(self.snapshot(), saved, self.today(), self.now())
        return out.model_copy(update={"warnings": self.reminder_store.warnings})

    def set_ticks(self, ids: list[str], on: bool) -> None:
        snap = self.snapshot()
        done = [i.id for i in snap.invoices if i.stage in ("to_pay", "paid")] if snap else []
        self.reminder_store.set_ticks(
            ids, on, done, starts_unticked(snap), self._billed(), for_later(snap),
            self._rows_now(),
        )

    def assign_reminder(self, row_id: str, name: str) -> Act | None:
        """A person says who is asked about an invoice; no name: the tracker's requestor again."""
        now = self.reminders()
        rows = [*now.check, *(r for p in now.people for r in p.rows)]
        row = next((r for r in rows if r.id == row_id), None)
        if row is None:
            raise APError("not_found", "This invoice is no longer in Reminders.")
        says = said_now(self.snapshot()).get(row_id, "") if name else ""
        rows = self._rows_now()
        if name_key(self.reminder_store.load(rows).assigned.get(row_id, "")) == name_key(name):
            return None
        before = self.reminder_store.assign(row_id, name, says, vendor=rows.vendor(row_id))
        inv = self.invoice(row.invoice_id)
        text = f"Assigned {inv.vendor} {inv.number} to {name}" if name else (
            f"Removed the assignment of {inv.vendor} {inv.number}"
        )  # fmt: skip
        undo = {"do": "assign", "key": row_id, **before}
        return self.activity.add("assign", text, undo)

    # -- files -----------------------------------------------------------------------------------
    def invoice_and_twins(self, invoice_id: str) -> tuple[Invoice, list[Invoice]]:
        """The invoice, and every tracker row with its number and vendor in tracker order."""
        invoice = self.invoice(invoice_id)
        with self._lock:
            snap = self._snapshot
        assert snap is not None

        def who(i: Invoice) -> tuple[str, ...]:
            return tuple(excel.plain(v) for v in (i.number, i.vendor_id, i.vendor))

        twins = [i for i in snap.invoices if who(i) == who(invoice)]
        return invoice, sorted(twins, key=lambda i: i.row)

    def invoice(self, invoice_id: str) -> Invoice:
        with self._lock:
            snap = self._snapshot
        for i in snap.invoices if snap else ():
            if i.id == invoice_id:
                return i
        raise APError("not_found", "AP does not know that invoice. Refresh, then try again.")

    def pdf_path(self, file_id: str) -> Path:
        """The PDF an id stands for. Only ids AP handed out work, and only for a PDF inside the
        AP folders."""
        if file_id.startswith(PREFIX):
            path = self.stamper.path(file_id)
            if path is None:
                raise APError("not_found", "AP does not know that PDF. Look at the lines again.")
            return path
        with self._lock:
            listed = self._paths.get(file_id)
            found = self._found.get(file_id)
            snap = self._snapshot
        if listed is not None:
            path = Path(listed)
        elif found is not None and found.is_file():
            path = found
        elif file_id.startswith(LATER):
            inv = next(
                (i for i in (snap.invoices if snap else ()) if _later_id(i) == file_id), None
            )
            if inv is None:
                raise APError("not_found", "AP does not know that PDF. Refresh, then try again.")
            hit = listing.find_paid_pdf(
                self.folders, inv.company, inv.vendor, inv.number, inv.file_name
            )
            if hit is None:
                raise APError(
                    "pdf_missing", "AP did not find this invoice's PDF in the vendor folders."
                )
            path = hit
        else:
            raise APError("not_found", "AP does not know that PDF. Refresh, then try again.")
        if path.suffix.lower() != ".pdf" or not self.folders.owns(path):
            raise APError("not_allowed", "That file is not a PDF in the AP folders.")
        if not path.is_file():
            raise APError(
                "pdf_missing", "The PDF is not where it was. Someone may have moved it: refresh."
            )
        if file_id.startswith(LATER):
            with self._lock:
                self._found[file_id] = path
        return path

    def pdf(self, file_id: str) -> tuple[str, bytes]:
        if file_id.startswith(PREFIX) and (shown := self.stamper.shown(file_id)):
            return shown[0].name, shown[1]
        path = self.pdf_path(file_id)
        if path.stat().st_size > PDF_MAX:
            raise APError("too_large", "This PDF is too large to show here. Open it instead.")
        data, _ = read_steady(
            path,
            "The PDF",
            check=lambda b: b"%PDF" in b[:1024],
            waits=(0.3, 1.0),
            sleep=self.sleep,
        )
        return path.name, data


_FROM_REVIEW = ("changes", "prs", "split_prs", "files", "shared", "news")
