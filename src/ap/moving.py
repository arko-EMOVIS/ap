"""File Issues, Move: a misplaced PDF goes to the folder the tracker says, when a person clicks.

``plan`` only reads. Each misplaced PDF is one ``Move``. Whatever is not certain is a check, which
the button for all of them leaves out; a person can still move that one by itself. The moving, the
history and Undo are the stamper's (``ap.stamping``).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from ap.errors import APError
from ap.io.invoice_pdfs import LONGEST, digest
from ap.io.safe import read_steady
from ap.listing import STAGE_NAMES, VENDOR_FILES
from ap.model import FileIssue, Invoice, MoveRow
from ap.sap_numbers import PAID, PENDING, RECORDED, Found, Job, Planner, _list, _look, named

WORDS = {PENDING: "Pending", RECORDED: "Recorded", PAID: "Paid"}


@dataclass
class Move:
    issue: FileIssue
    job: Job
    into_key: str = ""  # a vendor's folder can be selected for it
    checks: list[str] = field(default_factory=list)

    @property
    def id(self) -> str:
        """The same only while everything about it is: what the person saw is what is done."""
        job = self.job
        parts = [self.issue.key, str(job.found and job.found.path), digest(job.data)]
        parts += [str(job.target or ""), job.stop, *self.checks]
        return digest("\n".join(parts).encode("utf-8", "surrogatepass"))[:24]

    def row(self) -> MoveRow:
        return MoveRow(
            key=self.issue.key,
            id=self.id,
            state="blocked" if self.job.stop else "check" if self.checks else "ready",
            company=self.job.company,
            goes=self.job.goes,
            why=[self.job.stop] if self.job.stop else [*self.checks, *self.job.notes],
            folders=bool(self.into_key),
        )


def _stage(issue: FileIssue) -> str:
    """Where the tracker says it belongs: "1391, Awaiting Payment"."""
    text = issue.correct.split("\n")[0].lower()
    if STAGE_NAMES[0] in text:
        return PENDING
    if STAGE_NAMES[1] in text:
        return RECORDED
    return PAID if VENDOR_FILES in text else ""


def plan(
    planner: Planner,
    issues: Iterable[FileIssue],
    paths: dict[str, str],
    into: dict[str, str],
) -> list[Move]:
    """``paths``: by file id, where each PDF is. ``into``: by issue, the vendor folder a person
    selected."""
    rows = {i.id: i for i in planner.invoices}
    users: dict[str, list[Invoice]] = defaultdict(list)
    for i in planner.invoices:
        if i.file_id:
            users[i.file_id].append(i)
    out = []
    for issue in issues:
        row, path = rows.get(issue.invoice_id), paths.get(issue.file_id)
        if issue.kind != "move" or row is None or path is None:
            continue
        move = _one(planner, issue, row, Path(path), into.get(issue.key))
        for other in users[issue.file_id]:
            if other.id != row.id:
                move.checks.append(f"{other.vendor} {other.number} uses this PDF too.")
        out.append(move)
    return out


def _one(planner: Planner, issue: FileIssue, row: Invoice, path: Path, into: str | None) -> Move:
    stage = _stage(issue)
    job = Job(row.vendor, row.number, row.amount, row.currency, row.company, row.id, row=row)
    # as if it were in the right company already: where it goes from there
    job.found = Found(path, row.company, stage, named(path.name))
    move = Move(issue, job)
    try:
        if not stage or row.company not in planner.companies:
            raise APError("folder", "The correct folder was not found.")
        job.data, _ = read_steady(
            path, "The PDF", waits=(0.3, 1.0), sleep=planner.sleep,
            check=lambda b: b"%PDF" in b[:1024],
        )  # fmt: skip
        job.had = job.numbers = _look(job.data).stamp.numbers
        if stage == PAID:
            if into is not None:
                planner.into[job.key] = into
            planner._to_vendor(job)
            move.into_key = issue.key if job.to_vendor else ""
            move.checks += job.checks
        else:
            name = STAGE_NAMES[0] if stage == PENDING else STAGE_NAMES[1]
            fits = [d for d in _list(planner.companies[row.company]) if name in d.name.lower()]
            job.goes = f"{row.company} {WORDS[stage]}"
            if len(fits) != 1:
                raise APError("folder", f"The {job.goes} folder was not found.")
            job.target = fits[0]
        if job.stop:
            return move
        target = job.target / path.name
        if target == path:
            job.stop = "The PDF is in this folder already."
        elif target.exists():
            job.stop = f"A PDF with this name is in {job.goes} already."
        elif len(str(target)) > LONGEST:
            job.stop = "The path would be too long for Windows. Move it manually."
    except APError as exc:
        job.stop = exc.message
        return move
    number, paid = (*job.had, "")[0], [n for n in job.had[1:] if n]
    if stage == PENDING and number:
        move.checks.append(f"SAP number {number} is on it, so it may be recorded already.")
    if stage == RECORDED and paid:
        move.checks.append(f"SAP number {paid[0]} is on it, so it may be paid already.")
    if stage == PAID and not (number and paid):
        what = "payment number" if number else "invoice number"
        move.checks.append(f"It has no SAP {what} on it yet. To add it, use Invoices first.")
    return move


def said(move: Move) -> str:
    return f"Moved {move.job.vendor} {move.job.invoice} to {move.job.goes}"


def chosen(moves: list[Move], ids: Iterable[str]) -> tuple[list[Move], int]:
    """The ones to do, each PDF once, and how many are not as the person saw them any more."""
    want, by_id = dict.fromkeys(ids), {m.id: m for m in moves if not m.job.stop}
    found = [by_id[i] for i in want if i in by_id]
    once: dict[Path, Move] = {}
    for m in found:
        once.setdefault(m.job.found.path, m)
    return list(once.values()), len(want) - len(found)


