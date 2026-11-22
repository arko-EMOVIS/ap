"""Turn a read tracker into the first record (AP_Plan.md §5, §9.1): the import plan.

Pure: takes what ``ap.io.tracker.read_tracker`` and ``ap.io.pdf_index.build_pdf_index``
returned and gives back plain data (``NewInvoice`` per tracker row, in row order, and a report).
It reads no file and writes nothing. Nothing is guessed: a cell that cannot be read is kept as
typed in ``unread_cells`` and flagged; a tracker status that disagrees with the tracker's own
formula (``AP_Automation_Plan.md`` §3.3) keeps the tracker's value and is flagged.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from ap.io.pdf_index import PdfEntry
from ap.io.tracker import TrackerRead, TrackerRow, norm_header
from ap.match_rules import parse_pr_po
from ap.naming import MISSING_INFORMATION, UnsafeNameError, safe_name
from ap.record import (
    TRACKER_COLUMNS,
    TRACKER_FORMULA_COLUMNS,
    DocumentFields,
    FlagCode,
    FlagFields,
    InvoiceFields,
    LineFields,
    NewInvoice,
    Status,
)
from ap.rules import CompanyRules, NamingRules, PrPoRules

# Columns the reader has a field for (TrackerRow attribute) and how the planned field is typed.
Kind = Literal["text", "date", "money", "int"]
_EXTRA: dict[str, Kind] = {
    "last_update": "date",
    "notes": "text",
    "gl": "text",
    "cost_center": "text",
    "service_period": "text",
    "passthrough": "text",
    "project": "text",
    "passthrough_month": "date",
}

BLANK_STATUS = "(blank)"

# The tracker's own words for Status (compared case-insensitively) -> the word in the
# tracker's formula it stands for, and our status.
_WORDS: dict[str, tuple[str, Status]] = {
    "paid": ("Paid", Status.PAID),
    "pending": ("Pending", Status.PENDING),
    "recorded": ("Recorded", Status.RECORDED),
    "ready": ("Ready", Status.READY),
    "ready to record": ("Ready", Status.READY),
    "n/a": ("N/A", Status.VOID),
    "review": ("Review", Status.PENDING),
}
_FORMULA_STATUS: dict[str, Status] = {
    "Paid": Status.PAID,
    "Recorded": Status.RECORDED,
    "Ready": Status.READY,
    "Pending": Status.PENDING,
    "Review": Status.PENDING,
    "N/A": Status.VOID,
}


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class UnreadCell(_Model):
    row: int
    column: str
    problem: str  # names the column, never the value


class ImportReport(_Model):
    rows_read: int
    invoices_planned: int
    by_status: dict[str, int]  # our status (the word shown to people) -> invoices
    tracker_status: dict[str, int]  # the tracker's own Status as typed ("(blank)" if empty)
    tracker_status_mapped: dict[str, int]  # the same, in our statuses; "(blank)" or the
    # typed word when it is not one of the tracker's known words
    status_differences: int
    by_flag: dict[str, int]  # flag code -> invoices carrying it
    missing_columns: tuple[str, ...]
    extra_columns: tuple[str, ...] = ()  # tracker headers the record has no field for
    unread: tuple[UnreadCell, ...]

    @property
    def counts_equal(self) -> bool:
        """Our counts by status equal the tracker's own (mapped), and every row became an
        invoice."""
        return (
            self.rows_read == self.invoices_planned
            and {k: v for k, v in self.by_status.items() if v}
            == {k: v for k, v in self.tracker_status_mapped.items() if v}
        )


class ImportPlan(_Model):
    invoices: tuple[NewInvoice, ...]
    report: ImportReport


# -- the tracker's Status formula (AP_Automation_Plan.md §3.3) -----------------------------------


def _blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _same(value: Any, wanted: str) -> bool:
    """Excel's ``=``: text compared without regard to case."""
    return isinstance(value, str) and value.strip().casefold() == wanted.casefold()


def _is_number(value: Any) -> bool:
    return isinstance(value, date | int | Decimal) and not isinstance(value, bool)


def formula_status(row: TrackerRow) -> str:
    """The word the tracker's Status formula gives for this row: Paid, Recorded, Ready,
    Pending, Review or N/A. Works from the cells as the reader trimmed them, so it is slightly
    more lenient than Excel (a cell of spaces counts as blank); that only affects the
    Status Differs flag."""
    v = row.value
    if _same(v("Paid By"), "N/A"):
        return "N/A"
    if (
        not _blank(v("Payment Date"))
        and not _blank(v("Paid By"))
        and (not _blank(v("SAP Payment #")) or _same(v("Reviewed By"), "Legacy"))
    ):
        return "Paid"
    if not _blank(v("SAP Doc #")) or (
        _same(v("Reviewed By"), "Legacy") and _is_number(v("Date Recorded"))
    ):
        return "Recorded"
    if _blank(v("Reviewed By")):
        return "Review"
    pr_po, gr = v("PR/PO"), v("GR")
    has_po_or_na = _same(pr_po, "N/A") or (
        not _blank(pr_po) and not _same(pr_po, "No") and _same(gr, "Yes")
    )
    if not _blank(v("Vendor ID")) and not _blank(v("Invoice #")) and has_po_or_na:
        return "Ready"
    return "Pending"


# -- reading the cells ---------------------------------------------------------------------------


def _text_of(value: Any) -> str:
    return format(value, "f") if isinstance(value, Decimal) else str(value)


def _convert_extra(kind: Kind, value: Any) -> Any:
    """A cell of a column the reader has no field for. Raises ValueError if unreadable."""
    if _blank(value):
        return None
    if kind == "date":
        if isinstance(value, date):
            return value
        raise ValueError("not a date")
    if isinstance(value, date):
        raise ValueError("a date where text belongs")
    return _text_of(value)


def _problem_columns(row: TrackerRow) -> dict[str, str]:
    out: dict[str, str] = {}
    for problem in row.problems:
        header, _, reason = problem.partition(": ")
        out[header] = reason or "could not be read"
    return out


def _fields(row: TrackerRow) -> tuple[dict[str, Any], dict[str, str], dict[str, str]]:
    """(field values, unread_cells, problems by column) for one row."""
    problems = _problem_columns(row)
    values: dict[str, Any] = {}
    unread: dict[str, str] = {}

    def keep(header: str, reason: str) -> None:
        raw = row.value(header)
        unread[header] = "" if raw is None else _text_of(raw)
        problems[header] = reason

    for field, header in TRACKER_COLUMNS.items():
        if field == "company":
            if row.company is not None:
                values[field] = row.company
            elif row.company_label is not None:
                unread[header] = row.company_label
                problems[header] = "not one of the four companies"
            else:
                problems[header] = "blank"
            continue
        if field in _EXTRA:
            try:
                values[field] = _convert_extra(_EXTRA[field], row.value(header))
            except ValueError as exc:
                keep(header, str(exc))
            continue
        if header in problems:
            keep(header, problems[header])
            continue
        value = getattr(row, field)
        if field == "follow_up_attempts" and value is not None and value < 0:
            keep(header, "not a whole number")
            continue
        values[field] = value
    return values, unread, problems


# -- lines ---------------------------------------------------------------------------------------


def _lines(row: TrackerRow, fields: Mapping[str, Any], rules: PrPoRules) -> tuple[
    tuple[LineFields, ...], bool
]:
    """(lines, part of the PR/PO cell was not readable)."""
    cell = parse_pr_po(fields.get("pr_po"), rules)
    common = {
        "requestor": fields.get("requestor"),
        "gl": fields.get("gl"),
        "cost_center": fields.get("cost_center"),
    }
    if cell.state == "not_needed":
        parts: list[dict[str, Any]] = [{"no_po_needed": True}]
    else:
        parts = []
        for ref in cell.refs:
            if ref.kind == "po":
                parts.append({"po": ref.number})
            else:
                parts.append({"pr": ref.number, "minor_pr": ref.kind == "minor_pr"})
    amount = fields.get("amount") if len(parts) == 1 else None
    lines = tuple(LineFields(**part, amount=amount, **common) for part in parts)
    return lines, cell.state == "unrecognised"


# -- documents -----------------------------------------------------------------------------------


def _stem(name: str) -> str:
    name = name.strip().casefold()
    return name[:-4] if name.endswith(".pdf") else name


def _index_by_name(pdfs: Sequence[PdfEntry]) -> dict[tuple[str, str], list[PdfEntry]]:
    out: dict[tuple[str, str], list[PdfEntry]] = defaultdict(list)
    seen: set[str] = set()
    for pdf in pdfs:
        if pdf.path in seen:
            continue
        seen.add(pdf.path)
        out[(pdf.company, _stem(pdf.name))].append(pdf)
    return out


def _document(pdf: PdfEntry) -> DocumentFields:
    return DocumentFields(path=pdf.path, sha256=pdf.sha256, size=pdf.size)


def _flag(code: FlagCode, note: str) -> FlagFields:
    return FlagFields(code=code, note=note)


def _join(rows: Sequence[int]) -> str:
    if len(rows) == 2:
        return f"{rows[0]} and {rows[1]}"
    return ", ".join(map(str, rows[:-1])) + f" and {rows[-1]}"


def _missing_columns(tracker: TrackerRead) -> tuple[str, ...]:
    """Spreadsheet columns the tracker lacks: the reader's list plus those it has no field for."""
    present = {norm_header(h) for h in tracker.headers}
    missing = list(tracker.missing_columns)
    for header in TRACKER_COLUMNS.values():
        if norm_header(header) not in present and header not in missing:
            missing.append(header)
    return tuple(missing)


def _extra_columns(tracker: TrackerRead) -> tuple[str, ...]:
    known = {norm_header(h) for h in (*TRACKER_COLUMNS.values(), *TRACKER_FORMULA_COLUMNS)}
    return tuple(h for h in tracker.headers if h.strip() and norm_header(h) not in known)


# -- the plan ------------------------------------------------------------------------------------


def plan_import(
    tracker: TrackerRead,
    pdfs: Sequence[PdfEntry],
    companies: CompanyRules,
    naming: NamingRules,
    pr_po: PrPoRules,
) -> ImportPlan:
    """One ``NewInvoice`` per tracker row, in row order, and the report. No I/O."""
    by_name = _index_by_name(pdfs)
    drafts: list[dict[str, Any]] = []
    unread_report: list[UnreadCell] = []
    tracker_counts: Counter[str] = Counter()
    mapped_counts: Counter[str] = Counter()
    differences = 0

    for row in tracker.rows:
        values, unread, problems = _fields(row)
        flags: list[FlagFields] = []
        for header, reason in problems.items():
            note = f"{header}: could not be read ({reason})"
            if reason == "blank":
                note = f"{header}: blank"
            flags.append(_flag(FlagCode.UNREADABLE, note))
            unread_report.append(UnreadCell(row=row.row, column=header, problem=reason))

        # Status.
        typed = row.status
        computed = formula_status(row)
        tracker_counts[typed if typed else BLANK_STATUS] += 1
        known = _WORDS.get((typed or "").strip().casefold())
        if known is None:
            status = _FORMULA_STATUS[computed]
            mapped_counts[typed if typed else BLANK_STATUS] += 1
            flags.append(_flag(FlagCode.UNREADABLE, "Status: blank or not a status the tracker "
                               f"uses; the formula's reading ({computed}) is used"))
            unread_report.append(UnreadCell(
                row=row.row, column="Status",
                problem="blank" if not typed else "not a known status"))
            word = computed
            if typed:
                unread["Status"] = typed
        else:
            word, status = known
            mapped_counts[status.value] += 1
            if word != computed:
                differences += 1
                flags.append(_flag(
                    FlagCode.STATUS_DIFFERS,
                    f"tracker says {typed}, its formula gives {computed}"))
        if word == "Review":
            flags.append(_flag(FlagCode.NOT_REVIEWED, "Reviewed By is blank in the tracker"))

        # Lines.
        lines, unrecognised = _lines(row, values, pr_po)
        if unrecognised:
            flags.append(_flag(FlagCode.UNREADABLE,
                               "PR/PO: part of the cell is not a PO or PR number"))
            unread_report.append(UnreadCell(row=row.row, column="PR/PO",
                                            problem="part of the cell is not a PO or PR number"))

        drafts.append({
            "row": row.row, "values": values, "unread": unread, "status": status,
            "flags": flags, "lines": lines, "file_name": row.file_name,
            "company": row.company,
        })

    # Documents: match by (company, name without .pdf), as the sweep compares them.
    matched: dict[int, list[PdfEntry]] = {}
    claims: dict[str, list[int]] = defaultdict(list)
    for d in drafts:
        if d["status"] is Status.VOID:
            continue
        file_name = d["file_name"]
        if (
            not d["company"]
            or not file_name
            or not file_name.strip()
            or _stem(file_name) == MISSING_INFORMATION.casefold()
        ):
            d["flags"].append(_flag(
                FlagCode.PDF_NOT_FOUND,
                "no company, or no usable File Name (blank or MISSING INFORMATION), to look for"))
            continue
        try:
            key = (d["company"], _stem(safe_name(file_name, naming)))
        except UnsafeNameError:
            d["flags"].append(_flag(FlagCode.UNREADABLE,
                                    "File Name: has a character a file name cannot hold"))
            unread_report.append(UnreadCell(row=d["row"], column="File Name",
                                            problem="has a character a file name cannot hold"))
            continue
        found = by_name.get(key, [])
        if not found:
            d["flags"].append(_flag(FlagCode.PDF_NOT_FOUND,
                                    "no PDF of that name in the company's AP folders"))
        elif len(found) > 1:
            d["flags"].append(_flag(FlagCode.PDF_AMBIGUOUS, f"{len(found)} PDFs have that name"))
        else:
            matched[d["row"]] = found
            claims[found[0].path].append(d["row"])

    for d in drafts:
        pdf_list = matched.get(d["row"])
        if not pdf_list:
            continue
        pdf = pdf_list[0]
        rows = claims[pdf.path]
        if len(rows) > 1:  # which row owns it is for a person: no row gets the document
            d["flags"].append(_flag(
                FlagCode.PDF_AMBIGUOUS, f"the same PDF matches rows {_join(rows)}"))
            continue
        d["documents"] = (_document(pdf),)
        if pdf.unreadable:
            d["flags"].append(_flag(
                FlagCode.UNREADABLE,
                f"PDF: the file is {pdf.unreadable}, so it was linked without its hash"))
            unread_report.append(UnreadCell(row=d["row"], column="PDF", problem=pdf.unreadable))

    invoices: list[NewInvoice] = []
    for d in drafts:
        invoices.append(NewInvoice(
            **InvoiceFields(**d["values"], unread_cells=d["unread"]).model_dump(),
            status=d["status"],
            lines=d["lines"],
            flags=tuple(d["flags"]),
            documents=d.get("documents", ()),
            source_row=d["row"],
        ))

    by_status = Counter(i.status.value for i in invoices)
    by_flag = Counter(code.value for i in invoices for code in {f.code for f in i.flags})
    report = ImportReport(
        rows_read=len(tracker.rows),
        invoices_planned=len(invoices),
        by_status=dict(by_status),
        tracker_status=dict(tracker_counts),
        tracker_status_mapped=dict(mapped_counts),
        status_differences=differences,
        by_flag=dict(sorted(by_flag.items())),
        missing_columns=_missing_columns(tracker),
        extra_columns=_extra_columns(tracker),
        unread=tuple(unread_report),
    )
    return ImportPlan(invoices=tuple(invoices), report=report)


__all__ = [
    "BLANK_STATUS", "ImportPlan", "ImportReport", "UnreadCell", "formula_status", "plan_import",
]
