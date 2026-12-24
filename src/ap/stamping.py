"""SAP Numbers, done: stamp the PDFs a person ticked, move them, and take it all back.

What a person ticked is worked out again from the same pasted lines right before anything happens;
a PDF for which anything changed since they looked is left alone. The act is written down before
the first PDF is touched, so Undo is there even when AP stops halfway: it looks at every PDF and
puts back what it finds changed.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ap import fillsign, recorded
from ap.activity import Activity
from ap.errors import APError
from ap.folders import Folders
from ap.io.invoice_pdfs import InvoicePdfs, digest
from ap.io.safe import open_shared
from ap.model import Act, Invoice, Setup, Stamping, StampRow
from ap.sap_numbers import Job, Planner

log = logging.getLogger(__name__)

PREFIX = "stamp-"  # a file id that shows the PDF with its stamp
PLAIN = "-plain"  # at its end: as it is now, to choose a spot on
Places = dict[str, fillsign.Place]  # by Job.key
BUSY = "AP is stamping already. Wait until it is done."


@dataclass
class Done:
    act: Act | None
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
        self._shown: dict[str, Job] = {}
        self._look = 0
        self._one = threading.Lock()

    def _jobs(self, text: str, invoices: Iterable[Invoice], setup: Setup, places: Places | None):
        plan = Planner(self.folders, invoices, setup, sleep=self.sleep).plan(text)
        for job in plan.jobs:
            if job.stamps and job.found and not job.stop:
                self._try(job, (places or {}).get(job.key))
        return plan

    def _try(self, job: Job, place: fillsign.Place | None) -> None:
        """Whether its stamp can be made, said before they press. A new one needs a spot: the
        person's, else one AP finds."""
        if job.new_box:
            job.place, job.placeable = place, True
        why = fillsign.problem(job.data, job.numbers, self.scratch, job.place)
        if why == fillsign.HIDDEN and not job.new_box:
            why = "Its new number would not show on that page. Fill it in in Acrobat."
        job.stop = f"{why} Pick a spot." if why == fillsign.NO_SPOT else why

    def look(
        self,
        text: str,
        invoices: Iterable[Invoice],
        setup: Setup,
        places: Places | None = None,
    ) -> Stamping:
        mine = self._look = self._look + 1
        plan = self._jobs(text, invoices, setup, places)
        if mine == self._look:  # a slower, older look does not take the newer one's place
            self._shown = {j.id: j for j in plan.jobs if j.found}
        return Stamping(rows=[_row(j) for j in plan.jobs], unread=plan.unread)

    # -- showing the PDF with its stamp --------------------------------------------------------
    def shown(self, file_id: str) -> tuple[Path, bytes] | None:
        """The PDF as it will be. When it cannot be stamped, as it is."""
        job = self._shown.get(file_id.removeprefix(PREFIX).removesuffix(PLAIN))
        if job is None or job.found is None:
            return None
        data = job.data
        if job.stamps and not job.stop and not file_id.endswith(PLAIN):
            try:
                data = fillsign.write(data, job.numbers, self.scratch, job.place)
            except fillsign.StampError as exc:
                log.info("no preview: %s", exc.message)
        return job.found.path, data

    def path(self, file_id: str) -> Path | None:
        job = self._shown.get(file_id.removeprefix(PREFIX).removesuffix(PLAIN))
        return job.found.path if job and job.found else None

    # -- doing it --------------------------------------------------------------------------------
    def run(
        self,
        text: str,
        ids: list[str],
        invoices: Iterable[Invoice],
        setup: Setup,
        places: Places | None = None,
    ) -> Done:
        if not self._one.acquire(blocking=False):
            raise APError("busy", BUSY)
        try:
            return self._run(text, ids, invoices, setup, places)
        finally:
            self._one.release()

    def _run(self, text, ids, invoices, setup, places) -> Done:
        jobs = {j.id: j for j in self._jobs(text, invoices, setup, places).jobs}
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
            return Done(None, [], failed, {})

        files = {j.id: self._saved(j, new) for j, new in ready}
        act = self.activity.add("stamp", _said(ready), _undo(files.values()), must=True)
        done: list[tuple[Job, bytes]] = []
        half: list[Job] = []
        moved: dict[Path, Path] = {}
        for job, new in ready:
            on: list[Job] = []  # this one, once its stamp is on
            try:
                self._one_pdf(job, new, on)
            except (APError, OSError) as exc:
                log.warning("a PDF was not stamped", exc_info=True)
                why = exc.message if isinstance(exc, APError) else "it could not be saved."
                if self._untouched(files[job.id], bool(on)):
                    del files[job.id]  # Undo has nothing to do with it
                else:
                    half.append(job)
                    files[job.id]["sap"] = ""  # not a PDF that is done
                    why += " Its stamp may still be on it: use Undo in History."
                failed.append(f"{job.vendor} {job.invoice}: {why}")
                continue
            done.append((job, new))
            if job.target:
                moved[job.found.path] = job.target / job.found.path.name
        if len(done) < len(ready):
            text = _said(done) if done else "" if half else "Tried to stamp, nothing changed"
            if half:
                text += f"{'; ' if done else ''}{len(half)} not finished"
            act = self.activity.amend(act, text, _undo(files.values()) if files else None)
        return Done(act if done else None, [j.id for j, _ in done], failed, moved)

    def _one_pdf(self, job: Job, new: bytes, on: list[Job]) -> None:
        path = job.found.path
        if job.stamps:
            self.pdfs.add_to(path, job.data, new)
            on.append(job)
        if job.target is None:
            return
        try:
            self.pdfs.move(path, job.target / path.name)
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
            return _digest_of(old) == f["before"] and (
                new == old or _digest_of(new) not in (f["before"], f["after"])
            )
        except (APError, OSError):
            return False

    def _saved(self, job: Job, new: bytes) -> dict[str, Any]:
        path = job.found.path
        target = job.target / path.name if job.target else path
        return {
            "from": path.relative_to(self._base).as_posix(),
            "to": target.relative_to(self._base).as_posix(),
            "size": len(job.data),
            "before": digest(job.data),
            "after": digest(new),
            "invoice": job.row.id if job.row else "",
            "facts": recorded.facts(job.row) if job.row else None,
            "sap": next((n for n in job.numbers if n and not n.startswith("15")), ""),
        }

    # -- taking it back ----------------------------------------------------------------------------
    def undo(self, saved: dict[str, Any]) -> None:
        """Every PDF back in its old folder without the stamp. All are looked at first: when one
        is not as AP left it, none is touched."""
        if not self._one.acquire(blocking=False):
            raise APError("busy", BUSY)
        try:
            steps = [self._back(f) for f in saved["files"]]
            for step in steps:
                step()
        finally:
            self._one.release()

    def _back(self, f: dict[str, Any]) -> Callable[[], None]:
        old, new = self._place(f["from"]), self._place(f["to"])
        size, before, after = int(f["size"]), str(f["before"]), str(f["after"])
        at_old = _digest_of(old)
        at_new = at_old if new == old else _digest_of(new)
        if new != old and at_new == before != after and at_old is None:
            return lambda: None  # AP stamps before it moves: a person moved this one
        if new != old and at_new in (before, after):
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
            if new != old:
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


def _undo(files: Iterable[dict[str, Any]]) -> dict[str, Any]:
    return {"do": "stamp", "files": list(files)}


def _said(jobs: list[tuple[Job, bytes]]) -> str:
    """ "Stamped and moved 6 PDFs for 1391, SAP 5599000412 to 5599000417" """
    stamped = any(j.stamps for j, _ in jobs)
    moved = any(j.target for j, _ in jobs)
    verb = "Stamped and moved" if stamped and moved else "Stamped" if stamped else "Moved"
    codes = ", ".join(sorted({j.company for j, _ in jobs}))
    if len(jobs) == 1:
        job = jobs[0][0]
        return f"{verb} {job.vendor} {job.invoice}, SAP {', '.join(job.given)}"
    numbers = sorted({n for j, _ in jobs for n in j.given})
    span = numbers[0] if len(numbers) == 1 else f"{numbers[0]} to {numbers[-1]}"
    return f"{verb} {len(jobs)} PDFs for {codes}, SAP {span}"


def _row(job: Job) -> StampRow:
    can_place = job.new_box and (not job.stop or job.placeable)
    return StampRow(
        id=job.id,
        state=job.state,
        given=job.given,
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
    )
