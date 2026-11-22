"""Read-only reader for the AP tracker spreadsheet.

The tracker is never written (CLAUDE.md hard rule 3): it is opened read-only,
formulas are read as their saved values, and the file is closed again.
Columns are found by header name, because the live tracker and the sandbox
copy do not have the same column order. A cell that cannot be read becomes
None with a note in the row's ``problems``; it never stops the read.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import openpyxl
from pydantic import BaseModel, ConfigDict

from ap.io.files import FileBusyError
from ap.money import money_from_cell
from ap.rules import CompanyRules

SHEET = "AP Invoices"
HEADER_SCAN_ROWS = 10

# field -> (header, kind); kind is text, id, date, money or company.
_COLUMNS: dict[str, tuple[str, str]] = {
    "date_received": ("Date Received", "date"),
    "company": ("Company", "company"),
    "vendor_id": ("Vendor ID", "id"),
    "vendor_name": ("Vendor Name", "text"),
    "invoice_number": ("Invoice #", "id"),
    "invoice_date": ("Invoice Date", "date"),
    "currency": ("Currency", "currency"),
    "tax": ("Tax", "money"),
    "gst": ("GST", "money"),
    "qst": ("QST", "money"),
    "amount": ("Amount", "money"),
    "description": ("Description", "text"),
    "requestor": ("Requestor", "text"),
    "pr_po": ("PR/PO", "id"),
    "gr": ("GR", "text"),
    "gr_variance": ("GR Variance", "money"),
    "follow_up_date": ("Follow-Up Date", "date"),
    "follow_up_attempts": ("# of Follow-Up Attempts", "int"),
    "recorder": ("Recorder", "text"),
    "date_recorded": ("Date Recorded", "date"),
    "payment_date": ("Payment Date", "date"),
    "paid_by": ("Paid By", "text"),
    "reviewed_by": ("Reviewed By", "text"),
    "sap_doc": ("SAP Doc #", "id"),
    "sap_payment": ("SAP Payment #", "id"),
    "status": ("Status", "text"),
    "file_name": ("File Name", "text"),
}

def known_headers() -> list[str]:
    """The headers of the columns this reader has a field for."""
    return [header for header, _ in _COLUMNS.values()]


_REQUIRED = (
    "Date Received", "Company", "Vendor ID", "Vendor Name", "Invoice #", "Invoice Date",
    "Currency", "Amount", "PR/PO", "GR", "Status",
)


class TrackerError(Exception):
    """The workbook is not a tracker this reader can use."""


class TrackerRow(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    row: int  # Excel row number
    date_received: date | None = None
    company: str | None = None  # four-digit code; None if the label is not one of ours
    company_label: str | None = None  # as typed, trimmed
    vendor_id: str | None = None
    vendor_name: str | None = None
    invoice_number: str | None = None
    invoice_date: date | None = None
    currency: str | None = None
    tax: Decimal | None = None
    gst: Decimal | None = None
    qst: Decimal | None = None
    amount: Decimal | None = None
    description: str | None = None
    requestor: str | None = None
    pr_po: str | None = None
    gr: str | None = None
    gr_variance: Decimal | None = None
    follow_up_date: date | None = None
    follow_up_attempts: int | None = None
    recorder: str | None = None
    date_recorded: date | None = None
    payment_date: date | None = None
    paid_by: str | None = None
    reviewed_by: str | None = None
    sap_doc: str | None = None
    sap_payment: str | None = None
    status: str | None = None
    file_name: str | None = None
    problems: tuple[str, ...] = ()  # names the column, never the value
    # Every cell of the row by its trimmed header, left to right, as plain values (text,
    # Decimal, date, int or None). The chase list copies a column it has no field for.
    cells: tuple[tuple[str, Any], ...] = ()

    def value(self, header: str) -> Any:
        """The cell under ``header`` (case and spacing ignored); None when there is none.

        A row built without ``cells`` falls back to the field of a known column."""
        wanted = norm_header(header)
        for name, cell in self.cells:
            if norm_header(name) == wanted:
                return cell
        for field, (name, _) in _COLUMNS.items():
            if norm_header(name) == wanted:
                return self.company_label if field == "company" else getattr(self, field)
        return None


class TrackerRead(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    rows: tuple[TrackerRow, ...]
    missing_columns: tuple[str, ...]  # optional headers not present
    modified: datetime
    # Every header of the header row, trimmed, left to right (a blank header is "").
    # The review workbook takes the order of the tracker's columns from here.
    headers: tuple[str, ...] = ()


def norm_header(header: str) -> str:
    """A header as compared: trimmed, spaces collapsed, case ignored."""
    return " ".join(header.split()).casefold()


def _blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _text(value: Any) -> str | None:
    """Trimmed text; a whole number becomes its digits (100200.0 -> "100200")."""
    if _blank(value):
        return None
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _date(value: Any) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    raise ValueError("not a date")


def _money(value: Any) -> Decimal:
    try:
        return money_from_cell(value)
    except ValueError:
        if isinstance(value, int | float) and not isinstance(value, bool):
            raise ValueError("not an amount in whole cents") from None
        raise ValueError("not an amount") from None


def _count(value: Any) -> int:
    if isinstance(value, bool):
        raise ValueError("not a whole number")
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    raise ValueError("not a whole number")


def _plain(value: Any) -> Any:
    """A cell as a plain value for ``TrackerRow.cells``."""
    if _blank(value):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, float):
        return int(value) if value.is_integer() else Decimal(str(value))
    if isinstance(value, int | Decimal | date):
        return value
    return str(value).strip()


def _company_code(label: str, companies: CompanyRules) -> str | None:
    wanted = label.casefold()
    for c in companies.company:
        if c.tracker_label.casefold() == wanted:
            return c.code
    for c in companies.company:
        if label.startswith(c.code):
            return c.code
    return None


def _convert(row_no: int, values: dict[str, Any], companies: CompanyRules,
             cells: tuple[tuple[str, Any], ...] = ()) -> TrackerRow:
    out: dict[str, Any] = {"row": row_no}
    problems: list[str] = []
    for field, raw in values.items():
        header, kind = _COLUMNS[field]
        if _blank(raw):
            continue
        try:
            if kind == "date":
                out[field] = _date(raw)
            elif kind == "int":
                out[field] = _count(raw)
            elif kind == "money":
                out[field] = _money(raw)
            elif kind == "currency":
                out[field] = _text(raw).upper()  # type: ignore[union-attr]
            elif kind == "company":
                label = _text(raw)
                out["company_label"] = label
                out["company"] = _company_code(label or "", companies)
            else:
                if isinstance(raw, date):  # a datetime too: a date typed where text belongs
                    raise ValueError("a date where text belongs")
                out[field] = _text(raw)
        except ValueError as exc:
            problems.append(f"{header}: {exc}")
    return TrackerRow(**out, problems=tuple(problems), cells=cells)


def _find_header(rows: list[tuple[Any, ...]]) -> tuple[int, dict[str, int]]:
    for i, cells in enumerate(rows):
        names = [str(c).strip().casefold() if c is not None else "" for c in cells]
        if "vendor name" in names and "invoice #" in names:
            wanted = {header.casefold(): header for header, _ in _COLUMNS.values()}
            found: dict[str, int] = {}
            for col, name in enumerate(names):
                if name in wanted:
                    if wanted[name] in found:
                        raise TrackerError(f"the header {wanted[name]!r} appears twice")
                    found[wanted[name]] = col
            return i, found
    raise TrackerError("no header row found (looking for 'Vendor Name' and 'Invoice #')")


def _read(
    path: Path, companies: CompanyRules, sheet: str
) -> tuple[list[TrackerRow], list[str], list[str]]:
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        if sheet not in wb.sheetnames:
            raise TrackerError(f"no sheet named {sheet!r}")
        ws = wb[sheet]
        all_rows = [tuple(r) for r in ws.iter_rows(values_only=True)]
    finally:
        wb.close()
    head, cols = _find_header(all_rows[:HEADER_SCAN_ROWS])
    missing_required = [h for h in _REQUIRED if h not in cols]
    if missing_required:
        raise TrackerError(f"required column(s) missing: {', '.join(missing_required)}")
    header_names = ["" if c is None else str(c).strip() for c in all_rows[head]]
    rows: list[TrackerRow] = []
    for i in range(head + 1, len(all_rows)):
        cells = all_rows[i]
        values = {
            field: cells[cols[header]] if cols[header] < len(cells) else None
            for field, (header, _) in _COLUMNS.items()
            if header in cols
        }
        if all(_blank(v) for v in values.values()):
            continue
        cells_by_header = tuple(
            (name, _plain(cells[col] if col < len(cells) else None))
            for col, name in enumerate(header_names) if name
        )
        rows.append(_convert(i + 1, values, companies, cells_by_header))
    missing = [h for h, _ in _COLUMNS.values() if h not in cols]
    headers = list(header_names)
    while headers and not headers[-1]:
        headers.pop()
    return rows, missing, headers


def read_tracker(
    path: Path,
    companies: CompanyRules,
    *,
    sheet: str = SHEET,
    retries: int = 3,
    sleep: Callable[[float], None] = time.sleep,
) -> TrackerRead:
    """Read the tracker's rows. Only reads; the file is never changed."""
    attempts = max(retries, 1)
    for attempt in range(attempts):
        try:
            stat = path.stat()
            if stat.st_size == 0:
                raise FileBusyError(f"empty file (not synced yet?): {path}")
            rows, missing, headers = _read(path, companies, sheet)
            return TrackerRead(
                rows=tuple(rows),
                missing_columns=tuple(missing),
                modified=datetime.fromtimestamp(stat.st_mtime),
                headers=tuple(headers),
            )
        except PermissionError:
            if attempt + 1 < attempts:
                sleep(0.5 * (attempt + 1))
    raise FileBusyError(str(path))


# ---------------------------------------------------------------------------
# The AWS PO Tracker sheet: the team's map from AWS account to PO.
# ---------------------------------------------------------------------------

AWS_SHEET = "AWS PO Tracker"
_AWS_ITEM = "Item"
_AWS_PO = "PO"
_AWS_OWNER = "Owner"
_AWS_ACCOUNT_IN_ITEM = re.compile(r"\(([0-9][0-9 \-]*)\)\s*$")
_ACCOUNT_GROUP = re.compile(r"\(\s*[0-9][0-9 \-]*\)")
# The program's usual PO form: 10 digits starting with 45. 4.5e9 typed into a
# cell reads as 4500000000.0, which is not taken as a PO.
_PO_NUMBER = re.compile(r"45(?!0{8}$)[0-9]{8}")
_PR_NUMBER = re.compile(r"PR\s*([0-9]+)", re.IGNORECASE)


class AwsMapUnavailableError(TrackerError):
    """The AWS map cannot be read (no sheet, or a needed column is missing)."""


class AwsMapRow(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    row: int  # Excel row number
    account: str  # the digits inside the parentheses of Item, as typed (not yet validated)
    item: str  # the account's name as typed
    owner: str | None = None
    po: str | None = None  # a purchase order number
    pr: str | None = None  # the cell held "PR <number>": a requisition, not a PO yet
    problems: tuple[str, ...] = ()  # names the column, never the value


class AwsMapRead(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    rows: tuple[AwsMapRow, ...]
    unreadable_rows: tuple[int, ...]  # data rows with content but no account number
    modified: datetime


def _aws_header(rows: list[tuple[Any, ...]]) -> tuple[int, dict[str, int]]:
    for i, cells in enumerate(rows):
        names = [str(c).strip().casefold() if c is not None else "" for c in cells]
        if "item" in names and "po" in names:
            found: dict[str, int] = {}
            for col, name in enumerate(names):
                for header in (_AWS_ITEM, _AWS_PO, _AWS_OWNER):
                    if name == header.casefold():
                        if header in found:
                            raise AwsMapUnavailableError(f"the header {header!r} appears twice")
                        found[header] = col
            return i, found
    raise AwsMapUnavailableError("no header row found (looking for 'Item' and 'PO')")


def _aws_read(path: Path, sheet: str) -> tuple[list[AwsMapRow], list[int]]:
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        if sheet not in wb.sheetnames:
            raise AwsMapUnavailableError(f"no sheet named {sheet!r}")
        all_rows = [tuple(r) for r in wb[sheet].iter_rows(values_only=True)]
    finally:
        wb.close()
    head, cols = _aws_header(all_rows[:HEADER_SCAN_ROWS])

    def cell(cells: tuple[Any, ...], header: str) -> Any:
        col = cols.get(header)
        return cells[col] if col is not None and col < len(cells) else None

    rows: list[AwsMapRow] = []
    unreadable: list[int] = []
    for i in range(head + 1, len(all_rows)):
        cells = all_rows[i]
        item = _text(cell(cells, _AWS_ITEM))
        owner = _text(cell(cells, _AWS_OWNER))
        po_raw = _text(cell(cells, _AWS_PO))
        if item is None and owner is None and po_raw is None:
            continue
        match = _AWS_ACCOUNT_IN_ITEM.search(item or "")
        if match is not None and len(_ACCOUNT_GROUP.findall(item or "")) > 1:
            unreadable.append(i + 1)  # more than one account number: which one?
            continue
        if match is None:
            # The "Total" row has no account and is skipped; any other row
            # with content but no account number is reported.
            if (item or "").casefold() != "total" or owner is not None or po_raw is not None:
                unreadable.append(i + 1)
            continue
        po = pr = None
        problems: list[str] = []
        if po_raw is not None:
            pr_match = _PR_NUMBER.fullmatch(po_raw)
            if _PO_NUMBER.fullmatch(po_raw):
                po = po_raw
            elif pr_match:
                pr = pr_match.group(1)
            else:
                problems.append(f"{_AWS_PO}: neither a PO number nor 'PR <number>'")
        rows.append(
            AwsMapRow(
                row=i + 1,
                account=match.group(1).strip(),
                item=(item or "")[: match.start()].strip(),
                owner=owner,
                po=po,
                pr=pr,
                problems=tuple(problems),
            )
        )
    return rows, unreadable


def read_aws_map(
    path: Path,
    *,
    sheet: str = AWS_SHEET,
    retries: int = 3,
    sleep: Callable[[float], None] = time.sleep,
) -> AwsMapRead:
    """Read the AWS account to PO map. Only reads; the file is never changed.

    A missing sheet or column raises ``AwsMapUnavailableError``: the caller
    then treats every AWS row as Unclear.
    """
    attempts = max(retries, 1)
    for attempt in range(attempts):
        try:
            stat = path.stat()
            if stat.st_size == 0:
                raise FileBusyError(f"empty file (not synced yet?): {path}")
            rows, unreadable = _aws_read(path, sheet)
            return AwsMapRead(
                rows=tuple(rows),
                unreadable_rows=tuple(unreadable),
                modified=datetime.fromtimestamp(stat.st_mtime),
            )
        except PermissionError:
            if attempt + 1 < attempts:
                sleep(0.5 * (attempt + 1))
    raise FileBusyError(str(path))
