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
from ap.listing import STAGE_NAMES, VENDOR_FILES, alnum, stem
from ap.model import FileIssue, Invoice, MoveRow
from ap.sap_numbers import (
    PAID,
    PENDING,
    RECORDED,
    Found,
    Job,
    Planner,
    _list,
    _look,
    equal_vendor,
    named,
    same_vendor,
)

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
    issues = list(issues)
    same_key: dict[str, list[str]] = defaultdict(list)
    for i in issues:
        if i.kind == "move":
            same_key[i.key].append(i.file_id)
    misnamed = {i.file_id for i in issues if i.kind == "rename"}
    for issue in issues:
        row, path = rows.get(issue.invoice_id), paths.get(issue.file_id)
        if issue.kind != "move" or row is None or path is None:
            continue
        move = _one(planner, issue, row, Path(path), into.get(issue.key))
        if len(pdfs := same_key[issue.key]) > 1:  # the page knows an issue only by its key
            many = len(set(pdfs))
            move.job.stop = (
                f"{many} PDFs of this invoice are in the wrong folder. Compare them and move the "
                "right one manually."
                if many > 1
                else "This invoice is in the tracker more than once, so its folder is not certain."
            )
        if issue.file_id in misnamed and not any("PDF’s name" in c for c in move.checks):
            move.checks.append("The PDF’s name differs from the tracker.")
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
    move.checks += _differs(row, path, strict=stage == PAID)
    if issue.title == "Check the Vendor Folder":
        move.checks.append("Only the vendor folder’s name looks different. It may be right.")
    number, paid = (*job.had, "")[0], [n for n in job.had[1:] if n]
    move.checks += number_checks(stage, job.had)
    if stage == PAID and not (number and paid):
        what = "payment number" if number else "invoice number"
        move.checks.append(f"It has no SAP {what} on it yet. To add it, use Invoices first.")
    elif stage == PAID and "" in job.had:
        move.checks.append("A SAP line on it is blank, so it looks partly paid.")
    return move


def number_checks(stage: str, had: tuple[str, ...]) -> list[str]:
    """The numbers on the PDF say more than the tracker does."""
    number, paid = (*had, "")[0], [n for n in had[1:] if n]
    if stage == PENDING and number:
        return [f"SAP number {number} is on it, so it may be recorded already."]
    if stage == RECORDED and paid:
        return [f"SAP number {paid[0]} is on it, so it may be paid already."]
    return []


def _differs(row: Invoice, path: Path, strict: bool) -> list[str]:
    """What the PDF's name says otherwise than the tracker: it may be another invoice's PDF.
    ``strict``: its name also chooses the vendor's folder."""
    says = named(path.name)
    if row.file_name and alnum(stem(path.name)) == alnum(stem(row.file_name)):
        if not strict or says is None or equal_vendor(says.vendor, row.vendor):
            return []
    if says is None:
        return ["The PDF’s name cannot be compared with the tracker."]
    off = []
    if not (equal_vendor if strict else same_vendor)(says.vendor, row.vendor):
        off.append(f"vendor {says.vendor}")
    if alnum(says.number) != alnum(row.number):
        off.append(f"invoice {says.number}")
    if row.invoice_date and says.day != row.invoice_date:
        off.append(f"date {says.day:%m/%d/%Y}")
    if says.amount is not None and row.amount is not None:
        if abs(says.amount - abs(row.amount)) > 0.005:
            off.append(f"amount {says.amount:,.2f}")
    return [f"The PDF’s name differs from the tracker: {', '.join(off)}."] if off else []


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
