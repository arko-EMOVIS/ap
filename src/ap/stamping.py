"""Stamp and Move, done: stamp the PDFs a person ticked, move them, and take it all back.

What a person ticked is worked out again from the same pasted lines right before anything happens;
a PDF for which anything changed since they looked is left alone. Each PDF is an act of its own, so
it can be taken back by itself, however long ago. The acts are written down before the first PDF is
touched, so they are there even when AP stops halfway: taking one back looks at its PDF and puts
back what it finds changed.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ap import fillsign, moving, recorded, renaming
from ap.activity import Activity
from ap.errors import APError
from ap.folders import Folders
from ap.io.invoice_pdfs import InvoicePdfs, digest
from ap.io.safe import open_shared
from ap.model import (
    Act,
    FileIssue,
    Invoice,
    MoveRow,
    PayChoice,
    PayRow,
    PdfChoice,
    RenameRow,
    Setup,
    Stamping,
    StampRow,
)
from ap.sap_numbers import Found, Job, Payment, Plan, Planner, doubts_in

log = logging.getLogger(__name__)

PREFIX = "stamp-"  # a file id that shows the PDF with its stamp
PLAIN = "-plain"  # at its end: as it is now, to choose a spot on
Places = dict[str, fillsign.Place]  # by Job.key
BUSY = "AP is filing already. Wait until it is done."
FILING = ("stamp", "move", "rename")  # the acts that put a PDF somewhere else


@dataclass(frozen=True)
class Ask:
    """What the person pasted and chose."""

    text: str
    places: Places = field(default_factory=dict)
    company: str = ""  # of payments; empty: these are recorded invoices
    picks: dict[str, list[str]] = field(default_factory=dict)  # by payment, the ticked invoices
    pdfs: dict[str, str] = field(default_factory=dict)  # by StampRow.line, the PDF they selected
    into: dict[str, str] = field(default_factory=dict)  # by StampRow.vendor_key, the folder


@dataclass
class Done:
    acts: list[Act]
    ids: list[str]  # the rows that were done
    failed: list[str]  # "Harbor Telecom HT-90150: why"
    moved: dict[Path, Path]


class Stamper:
    def __init__(
        self,
        folders: Folders,
        activity: Activity,
        scratch: Path,
        *,
        sleep: Callable[[float], None],
    ) -> None:
        self.folders = folders
        self.activity = activity
        self.scratch = scratch
        self.sleep = sleep
        self.pdfs = InvoicePdfs(folders, sleep=sleep)
        self._base = folders.root.parent.parent  # what the paths in the history start from
        self._shown: dict[bool, dict[str, Job]] = {}  # for payments, and for recorded invoices
        self._look = {True: 0, False: 0}
        self._one = threading.Lock()

    def _jobs(self, ask: Ask, invoices: Iterable[Invoice], setup: Setup) -> Plan:
        planner = Planner(
            self.folders, invoices, setup, sleep=self.sleep, chosen=ask.pdfs, into=ask.into,
            used=self._used(),
        )
        if ask.company:
            plan = planner.pay(ask.text, ask.company, ask.picks)
            self._try_all(plan, ask)
            if doubts := doubts_in(plan):
                plan = planner.pay(ask.text, ask.company, ask.picks, doubts)
                self._try_all(plan, ask)
            return plan
        plan = planner.plan(ask.text)
        self._try_all(plan, ask)
        return plan

    def _used(self) -> dict[str, dict[str, Path]]:
        """By number: where each PDF is now that AP put it on, by the ids it had on the way."""
        out: dict[str, dict[str, Path]] = {}
        went: dict[Path, tuple[set[str], set[str]]] = {}  # where it is: its ids, its numbers
        for act in sorted(self.activity.load(), key=lambda a: a.at):
            if act.kind not in FILING or act.undone is not None or not act.undo:
                continue
            files = act.undo.get("files")
            for f in files if isinstance(files, list) else ():
                try:
                    old, new = self._place(f["from"]), self._place(f["to"])
                    has = f["has"] if isinstance(f.get("has"), list) else []
                except (APError, KeyError, TypeError, ValueError, AttributeError):
                    continue
                ids, numbers = went.pop(old, (set(), set()))
                ids |= {Found(p, "", "", None).id for p in (old, new)}
                numbers |= {
                    n for n in (f.get("sap"), f.get("paid"), *has) if n and isinstance(n, str)
                }
                went[new] = ids, numbers
        for path, (ids, numbers) in went.items():
            for n in numbers:
                out.setdefault(n, {}).update(dict.fromkeys(ids, path))
        return out

    def _try_all(self, plan: Plan, ask: Ask) -> None:
        for job in plan.jobs:
            if job.stamps and job.found and not job.stop:
                self._try(job, ask.places.get(job.key))

    def _try(self, job: Job, place: fillsign.Place | None) -> None:
        """Whether its stamp can be made, said before they press. A new one needs a spot: the
        person's, else one AP finds."""
        if job.new_box:
            job.place, job.placeable = place, True
        why = fillsign.problem(job.data, job.numbers, self.scratch, job.place)
        if why == fillsign.HIDDEN and not job.new_box:
            why = "Its new number would not show on that page. Fill it in in Acrobat."
        job.stop = f"{why} Place it manually." if why == fillsign.NO_SPOT else why

    def look(self, ask: Ask, invoices: Iterable[Invoice], setup: Setup) -> Stamping:
        kind = bool(ask.company)
        mine = self._look[kind] = self._look[kind] + 1
        plan = self._jobs(ask, invoices, setup)
        if mine == self._look[kind]:  # a slower, older look does not take the newer one's place
            self._shown[kind] = {j.id: j for j in plan.jobs if j.found}
        return Stamping(
            rows=[_row(j) for j in plan.jobs],
            unread=plan.unread,
            others=plan.others,
            payments=[self._payment(x) for x in plan.payments],
        )

    def _payment(self, x: Payment) -> PayRow:
        return PayRow(
            number=x.line.number,
            day=x.line.day,
            vendor=x.line.vendor,
            amount=x.line.amount,
            currency=x.line.currency,
            choices=[
                PayChoice(
                    id=r.id,
                    vendor=r.vendor,
                    number=r.number,
                    day=r.invoice_date,
                    amount=r.amount,
                    currency=r.currency,
                    recorded=r.id in x.recorded,
                    taken=x.taken.get(r.id, "") if x.taken.get(r.id) != x.line.number else "",
                    row=x.jobs[r.id].id if r.id in x.jobs else "",
                )
                for r in x.rows
            ],
            picked=[r.id for r in x.picked],
            touched=x.touched,
            total=x.total,
            state=x.state,
            hint=[r.id for r in x.hint],
            note=x.note,
            problem=x.problem,
        )

    # -- what a person can select instead ------------------------------------------------------
    def pdf_names(self, invoices: Iterable[Invoice], setup: Setup) -> list[PdfChoice]:
        """Every PDF in Pending and Recorded."""
        files = Planner(self.folders, invoices, setup, sleep=self.sleep).files
        return [
            PdfChoice(id=f.id, name=f.path.stem, folder=f"{f.company} {f.stage.title()}")
            for f in sorted(files, key=lambda f: f.path.name.casefold())
        ]

    def vendor_folders(self, company: str, setup: Setup) -> list[str]:
        return Planner(self.folders, [], setup, sleep=self.sleep).vendor_folders(company)

    # -- showing the PDF with its stamp --------------------------------------------------------
    def shown(self, file_id: str) -> tuple[Path, bytes] | None:
        """The PDF as it will be. When it cannot be stamped, as it is."""
        job = self._of(file_id)
        if job is None or job.found is None:
            return None
        data = job.data
        if job.stamps and not job.stop and not file_id.endswith(PLAIN):
            try:
                data = fillsign.write(data, job.numbers, self.scratch, job.place)
            except fillsign.StampError as exc:
                log.info("no preview: %s", exc.message)
        return job.found.path, data

    def _of(self, file_id: str) -> Job | None:
        key = file_id.removeprefix(PREFIX).removesuffix(PLAIN)
        return next((jobs[key] for jobs in list(self._shown.values()) if key in jobs), None)

    def path(self, file_id: str) -> Path | None:
        job = self._of(file_id)
        return job.found.path if job and job.found else None

    # -- doing it --------------------------------------------------------------------------------
    def run(self, ask: Ask, ids: list[str], invoices: Iterable[Invoice], setup: Setup) -> Done:
        if not self._one.acquire(blocking=False):
            raise APError("busy", BUSY)
        try:
            return self._run(ask, ids, invoices, setup)
        finally:
            self._one.release()

    def _run(self, ask, ids, invoices, setup) -> Done:
        jobs = {j.id: j for j in self._jobs(ask, invoices, setup).jobs}
        chosen = [jobs[i] for i in dict.fromkeys(ids) if i in jobs]
        chosen = [j for j in chosen if j.state in ("ready", "check")]
        failed: list[str] = []
        gone = len(set(ids)) - len(chosen)
        if gone:
            failed.append(f"{gone} changed since you looked, so AP left them alone.")
        ready: list[tuple[Job, bytes]] = []
        for job in chosen:
            try:
                new = job.data
                if job.stamps:
                    new = fillsign.write(job.data, job.numbers, self.scratch, job.place)
                ready.append((job, new))
            except APError as exc:
                failed.append(f"{job.vendor} {job.invoice}: {exc.message}")
        if not ready:
            return Done([], [], failed, {})

        return self._do(ready, "stamp", [_said(j) for j, _ in ready], failed)

    def _do(
        self, ready: list[tuple[Job, bytes]], kind: str, says: list[str], failed: list[str]
    ) -> Done:
        """Written down first, then done, one PDF at a time."""
        each = [
            (text, {"do": kind, "files": [self._saved(j, new)]})
            for (j, new), text in zip(ready, says, strict=True)
        ]
        acts = self.activity.add_all(kind, each, must=True)
        done: list[Job] = []
        kept: list[Act] = []
        moved: dict[Path, Path] = {}
        for (job, new), act, (text, undo) in zip(ready, acts, each, strict=True):
            on: list[Job] = []  # this one, once its stamp is on
            try:
                self._one_pdf(job, new, on)
            except (APError, OSError) as exc:
                log.warning("a PDF was not stamped", exc_info=True)
                why = exc.message if isinstance(exc, APError) else "it could not be saved."
                saved = undo["files"][0]
                saved.pop("open", None)
                if self._untouched(saved, bool(on)):
                    self.activity.amend(act, f"Not done: {text}", None)
                else:
                    saved |= {"sap": "", "paid": ""}  # not a PDF that is done
                    self.activity.amend(act, f"Not finished: {text}", undo)
                    why += " It may be half done: use Undo in History."
                failed.append(f"{job.vendor} {job.invoice}: {why}")
                continue
            done.append(job)
            kept.append(act)
            if job.ends_at != job.found.path:
                moved[job.found.path] = job.ends_at
        for act in kept:
            act.undo["files"][0].pop("open", None)
        self.activity.amend_all(kept)
        return Done(kept, [j.id for j in done], failed, moved)

    # -- misplaced PDFs ------------------------------------------------------------------------
    def _moves(self, issues, paths, into, invoices, setup) -> list[moving.Move]:
        planner = Planner(self.folders, invoices, setup, sleep=self.sleep)
        return moving.plan(planner, issues, paths, into)

    def look_moves(
        self,
        issues: Iterable[FileIssue],
        paths: dict[str, str],
        into: dict[str, str],
        invoices: Iterable[Invoice],
        setup: Setup,
    ) -> list[MoveRow]:
        return [m.row() for m in self._moves(issues, paths, into, invoices, setup)]

    def move(
        self,
        ids: list[str],
        issues: Iterable[FileIssue],
        paths: dict[str, str],
        into: dict[str, str],
        invoices: Iterable[Invoice],
        setup: Setup,
    ) -> Done:
        """Move the PDFs of these ``MoveRow.id``. What is not as the person saw it is left."""
        if not self._one.acquire(blocking=False):
            raise APError("busy", BUSY)
        try:
            some, gone = moving.chosen(self._moves(issues, paths, into, invoices, setup), ids)
            failed = [f"{gone} changed since you looked, so AP left them alone."] if gone else []
            if not some:
                return Done([], [], failed, {})
            ready = [(m.job, m.job.data) for m in some]
            return self._do(ready, "move", [moving.said(m) for m in some], failed)
        finally:
            self._one.release()

    # -- misnamed PDFs -------------------------------------------------------------------------
    def look_renames(
        self,
        issues: Iterable[FileIssue],
        paths: dict[str, str],
        invoices: Iterable[Invoice],
        rows: list[renaming.Row],
    ) -> list[RenameRow]:
        found = renaming.plan(self.folders, issues, paths, invoices, rows, sleep=self.sleep)
        return [r.row() for r in found]

    def rename(
        self,
        key: str,
        agreed: str,
        issues: Iterable[FileIssue],
        paths: dict[str, str],
        invoices: Iterable[Invoice],
        rows: list[renaming.Row],
    ) -> Done:
        """Give this issue's PDF the tracker's name. ``agreed``: the ``RenameRow.id`` they saw."""
        if not self._one.acquire(blocking=False):
            raise APError("busy", BUSY)
        try:
            mine = [i for i in issues if i.kind == "rename" and i.key == key]
            some = renaming.plan(self.folders, mine, paths, invoices, rows, sleep=self.sleep)
            if not some:
                raise APError("not_found", "AP does not know that PDF. Refresh, then try again.")
            one = some[0]
            if one.job.stop:
                raise APError("not_possible", one.job.stop)
            if one.id != agreed:
                raise APError("changed", "The PDF or the tracker changed since you looked, so AP "
                              "left it alone. Look at it again.")  # fmt: skip
            return self._do([(one.job, one.job.data)], "rename", [renaming.said(one)], [])
        finally:
            self._one.release()

    def settle(self, acts: Iterable[Act]) -> bool:
        """AP was closed or stopped while it filed: say what became of each PDF it had written
        down. True when something was settled."""
        waits = [a for a in acts if a.kind in FILING and a.undone is None and _open(a)]
        if not waits or not self._one.acquire(blocking=False):  # it is filing right now
            return False
        out: list[Act] = []
        try:
            for act in waits:
                f = {k: v for k, v in act.undo["files"][0].items() if k != "open"}
                try:
                    old, new = self._place(f["from"]), self._place(f["to"])
                    at_old, at_new = _digest_of(old), _digest_of(new)
                except (APError, OSError):
                    continue  # it cannot be read now: the next time
                text, undo = act.text, {**act.undo, "files": [f]}
                if at_new == f["after"]:
                    pass
                elif at_old == f["after"] != f["before"]:
                    f |= {"sap": "", "paid": ""}
                    text = f"Not finished: {text}"
                elif at_old is at_new is None and f["before"] == f["after"]:
                    text = f"Not finished: {text}"  # moved by hand since: it may have been done
                else:
                    text, undo = f"Not done: {text}", None
                out.append(act.model_copy(update={"text": text, "undo": undo}))
            if out:
                self.activity.amend_all(out)
        finally:
            self._one.release()
        return bool(out)

    def _one_pdf(self, job: Job, new: bytes, on: list[Job]) -> None:
        path = job.found.path
        if job.rename_to:
            self.pdfs.rename(path, job.rename_to, digest(new))
            return
        if job.stamps:
            self.pdfs.add_to(path, job.data, new)
            on.append(job)
        if job.target is None:
            return
        try:
            self.pdfs.move(path, job.target / path.name, digest(new))
        except (APError, OSError):
            if job.stamps:  # both or neither
                self.pdfs.take_off(path, digest(new), len(job.data), digest(job.data))
            raise

    def _untouched(self, f: dict[str, Any], stamped: bool) -> bool:
        """AP left nothing on it. When its stamp never went on, whatever is different now was
        somebody else; when it did, only when the PDF is surely as it was."""
        try:
            old, new = self._place(f["from"]), self._place(f["to"])
            if not stamped and f["before"] != f["after"]:
                return f["after"] not in (_digest_of(old), _digest_of(new))
            if f["before"] == f["after"]:  # only its place: another copy may hold the taken name
                return old.is_file()
            return _digest_of(old) == f["before"] and (
                new == old or _digest_of(new) not in (f["before"], f["after"])
            )
        except (APError, OSError):
            return False

    def _saved(self, job: Job, new: bytes) -> dict[str, Any]:
        path = job.found.path
        return {
            "from": path.relative_to(self._base).as_posix(),
            "to": job.ends_at.relative_to(self._base).as_posix(),
            "size": len(job.data),
            "before": digest(job.data),
            "after": digest(new),
            "invoice": job.row.id if job.row else "",
            "facts": recorded.facts(job.row) if job.row else None,
            # only a number that is new on it: a payment does not record the invoice
            "sap": "" if job.numbers[:1] == job.had[:1] else "".join(job.numbers[:1]),
            "has": [n for n in job.numbers if n],  # all that is on it now, whoever put it there
            "paid": job.payment.number if job.payment else "",
            "day": job.payment.day.isoformat() if job.payment else "",
            "open": True,  # until the PDF is done
        }

    # -- taking it back ----------------------------------------------------------------------------
    def undo(self, saved: dict[str, Any]) -> None:
        """Every PDF back in its old folder without the stamp. All are looked at first: when one
        is not as AP left it, none is touched."""
        if not self._one.acquire(blocking=False):
            raise APError("busy", BUSY)
        try:
            try:
                steps = [self._back(f) for f in saved["files"]]
            except APError as exc:
                later = self._later(saved) if exc.code == "changed" else None
                if later is None:
                    raise
                raise APError(
                    "changed", "AP changed this PDF again since, so nothing was undone. Undo this "
                    f"first: {later.text}.",
                ) from exc
            for step in steps:
                step()
        finally:
            self._one.release()

    def _later(self, saved: dict[str, Any]) -> Act | None:
        """The newest act that stands on this one: it changed the PDF where this one, or one
        after it, had left it."""
        acts = self.activity.load()
        at = next((n for n, a in enumerate(acts) if a.undo == saved and a.undone is None), 0)
        places, last = {f["to"] for f in saved["files"]}, None
        for act in reversed(acts[:at]):  # oldest first
            if act.kind not in FILING or act.undone is not None or not act.undo:
                continue
            for f in act.undo.get("files", ()):
                if f["from"] in places:
                    places = places - {f["from"]} | {f["to"]}
                    last = act
        return last

    def _back(self, f: dict[str, Any]) -> Callable[[], None]:
        old, new = self._place(f["from"]), self._place(f["to"])
        size, before, after = int(f["size"]), str(f["before"]), str(f["after"])
        at_old = _digest_of(old)
        at_new = at_old if new == old else _digest_of(new)
        if new != old and at_new == before != after and at_old is None:
            return lambda: None  # AP stamps before it moves: a person moved this one
        if new != old and at_new in (before, after):
            if at_old is not None and old.parent == new.parent:
                raise APError("taken", f"Another file is named {old.name} now. Rename that first.")
            if at_old is not None:
                raise APError("taken", f"Another {old.name} is in its old folder. Move that first.")
            here = at_new
        elif at_old in (before, after):
            here, new = at_old, old
        else:
            raise APError(
                "changed",
                f"{new.name} was changed or moved since, so nothing was undone. If you stamped it "
                "again, undo that first.",
            )

        def go() -> None:
            if new.name != old.name:
                self.pdfs.rename(new, old.name, here)
            elif new != old:
                self.pdfs.move(new, old)
            if here == after != before:
                self.pdfs.take_off(old, after, size, before)

        return go

    def _place(self, rel: str) -> Path:
        return self.pdfs.check(self._base / str(rel))


def _digest_of(path: Path) -> str | None:
    try:
        with open_shared(path) as fh:
            return digest(fh.read())
    except (FileNotFoundError, NotADirectoryError):
        return None
    except OSError as exc:
        raise APError("file_busy", f"{path.name} is open somewhere. Close it first.") from exc


def _open(act: Act) -> bool:
    files = (act.undo or {}).get("files") or ()
    return len(files) == 1 and isinstance(files[0], dict) and bool(files[0].get("open"))


def _said(job: Job) -> str:
    """ "Filed Harbor Telecom HT-90150, SAP 5599000412" """
    both = job.stamps and job.target
    verb = "Filed" if both else "Stamped" if job.stamps else "Moved"
    return f"{verb} {job.vendor} {job.invoice}, SAP {', '.join(job.given)}"


def _row(job: Job) -> StampRow:
    can_place = job.new_box and (not job.stop or job.placeable)
    return StampRow(
        id=job.id,
        state=job.state,
        given=job.given,
        doubt=job.doubt,
        lines=[] if job.stop and not can_place else fillsign.lines_of(job.numbers),
        vendor=job.vendor,
        invoice=job.invoice,
        amount=job.amount,
        currency=job.currency,
        invoice_id=job.invoice_id,
        name=job.found.path.name if job.found else "",
        file_id=PREFIX + job.id if job.found else "",
        goes=job.goes,
        moves=job.target is not None,
        why=[job.stop] if job.stop else [*job.checks, *job.notes],
        key=job.key if can_place else "",
        can_place=can_place,
        placed=job.place is not None,
        white=job.place is not None and job.place.white,
        size=fillsign.size_of(job.numbers) if can_place else None,
        line=job.line if job.state != "done" else "",
        company=job.found.company if job.found else job.company,
        vendor_key=job.key if job.to_vendor and job.state != "done" else "",
    )
