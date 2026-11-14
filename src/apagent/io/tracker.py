"""Read-only reader for the AP tracker spreadsheet.

The tracker is never written (CLAUDE.md hard rule 3): it is opened read-only,
formulas are read as their saved values, and the file is closed again.
Columns are found by header name, because the live tracker and the sandbox
copy do not have the same column order. A cell that cannot be read becomes
None with a note in the row's ``problems``; it never stops the read.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import openpyxl
from pydantic import BaseModel, ConfigDict

from apagent.io.files import FileBusyError
from apagent.money import money_from_cell
from apagent.rules import CompanyRules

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


class TrackerRead(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    rows: tuple[TrackerRow, ...]
    missing_columns: tuple[str, ...]  # optional headers not present
    modified: datetime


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


def _company_code(label: str, companies: CompanyRules) -> str | None:
    wanted = label.casefold()
    for c in companies.company:
        if c.tracker_label.casefold() == wanted:
            return c.code
    for c in companies.company:
        if label.startswith(c.code):
            return c.code
    return None


def _convert(row_no: int, values: dict[str, Any], companies: CompanyRules) -> TrackerRow:
    out: dict[str, Any] = {"row": row_no}
    problems: list[str] = []
    for field, raw in values.items():
        header, kind = _COLUMNS[field]
        if _blank(raw):
            continue
        try:
            if kind == "date":
                out[field] = _date(raw)
            elif kind == "money":
                out[field] = _money(raw)
            elif kind == "currency":
                out[field] = _text(raw).upper()  # type: ignore[union-attr]
            elif kind == "company":
                label = _text(raw)
                out["company_label"] = label
                out["company"] = _company_code(label or "", companies)
            else:
                out[field] = _text(raw)
        except ValueError as exc:
            problems.append(f"{header}: {exc}")
    return TrackerRow(**out, problems=tuple(problems))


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


def _read(path: Path, companies: CompanyRules, sheet: str) -> tuple[list[TrackerRow], list[str]]:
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
        rows.append(_convert(i + 1, values, companies))
    missing = [h for h, _ in _COLUMNS.values() if h not in cols]
    return rows, missing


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
            rows, missing = _read(path, companies, sheet)
            return TrackerRead(
                rows=tuple(rows),
                missing_columns=tuple(missing),
                modified=datetime.fromtimestamp(stat.st_mtime),
            )
        except PermissionError:
            if attempt + 1 < attempts:
                sleep(0.5 * (attempt + 1))
    raise FileBusyError(str(path))
