"""Write *Make AP Spreadsheet* as a new .xlsx file (AP_Plan.md §9.2).

Always a new, dated file: the name is claimed exclusively, so nothing is overwritten. The
workbook has the tracker's layout (sheet *AP Invoices*, title in row 1, headers in row 2, data
from row 3, table ``APInvoices`` over A to AK). Slicers and pivots are not made here (a file
library cannot create them).
"""

from __future__ import annotations

import io
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from openpyxl import Workbook
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.table import Table, TableStyleInfo

from ap.ap_spreadsheet import (
    HEADERS,
    SHEET_NAME,
    TABLE_NAME,
    SpreadsheetRows,
    build_rows,
    formulas,
)
from ap.record import TRACKER_FORMULA_COLUMNS, Invoice
from ap.rules import CompanyRules, NamingRules

MONEY_FORMAT = "#,##0.00"
VARIANCE_FORMAT = "#,##0.00;(#,##0.00)"
DATE_FORMAT = "m/d/yyyy"
MONEY_HEADERS = ("Tax", "GST", "QST", "Amount")
DATE_HEADERS = (
    "Date Received", "Invoice Date", "Follow-Up Date", "Last Update", "Date Recorded",
    "Payment Date", "Passthrough Month",
)
FIXED_LISTS = {
    "Currency": ["CAD", "EUR", "GBP", "USD"],
    "GR": ["Yes", "Partial", "No", "N/A"],
    "Service Period": ["Annual", "Multi-Year", "Other"],
    "Passthrough": ["Yes", "Verify", "No"],
    "Project": ["FTE", "CTIO"],
}
PR_PO_LIST = ["N/A", "No"]  # warning only: PO numbers are typed
LEGACY = "Legacy"
PAID_BY_EXTRAS = ["AUTOPAY", "Paid", "N/A"]
_GRAY = "D9D9D9"


@dataclass(frozen=True)
class SpreadsheetResult:
    path: Path
    rows_written: int
    void_rows: list[int]  # invoice ids of every Void invoice in the file
    void_not_marked: list[int]  # Void invoices whose Paid By is not "N/A" (shown as other)


def _list_formula(values: list[str]) -> str | None:
    """A typed dropdown list (at most 255 characters; names with a comma are left out)."""
    kept: list[str] = []
    for v in values:
        if "," in v or '"' in v:
            continue
        if len(",".join([*kept, v])) > 255:
            break
        kept.append(v)
    return f'"{",".join(kept)}"' if kept else None


def _distinct(invoices: list[Invoice], attr: str) -> list[str]:
    seen: dict[str, None] = {}
    for inv in invoices:
        v = getattr(inv, attr)
        if v and v.strip():
            seen.setdefault(v.strip())
    return sorted(seen, key=str.casefold)


def _cell_value(value):
    if isinstance(value, Decimal):
        return float(value)  # Money has at most two places, so the cents survive
    return value


def build_workbook(
    invoices: list[Invoice],
    companies: CompanyRules,
    naming: NamingRules,
    made_at: datetime,
) -> tuple[Workbook, SpreadsheetResult]:
    data: SpreadsheetRows = build_rows(invoices, companies)
    wb = Workbook()
    ws = wb.active
    ws.title = SHEET_NAME
    ws["A1"] = f"AP Spreadsheet, made {made_at:%Y-%m-%d %H:%M} from AP"
    ws["A1"].font = Font(bold=True)
    for col, header in enumerate(HEADERS, start=1):
        ws.cell(row=2, column=col, value=header)
    col_of = {h: i for i, h in enumerate(HEADERS, start=1)}
    formula_by_header = formulas(naming)

    for r, row in enumerate(data.rows, start=3):
        for c, value in enumerate(row, start=1):
            if value is not None:
                ws.cell(row=r, column=c, value=_cell_value(value))
        for header in TRACKER_FORMULA_COLUMNS:
            ws.cell(row=r, column=col_of[header], value=formula_by_header[header])
    # An Excel table needs a data row: with no invoices there is one empty row.
    first, last = 3, max(3, 2 + len(data.rows))
    for r in range(first, last + 1):
        for header in (*MONEY_HEADERS, "GR Variance", *DATE_HEADERS, "Age"):
            ws.cell(row=r, column=col_of[header]).number_format = (
                MONEY_FORMAT if header in MONEY_HEADERS
                else VARIANCE_FORMAT if header == "GR Variance"
                else "0" if header == "Age"
                else DATE_FORMAT
            )
    ws.freeze_panes = "A3"
    table = Table(displayName=TABLE_NAME, ref=f"A2:{get_column_letter(len(HEADERS))}{last}")
    table.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True)
    ws.add_table(table)

    def validate(header: str, values: list[str], *, warning: bool = False) -> None:
        formula = _list_formula(values)
        if formula is None:
            return
        dv = DataValidation(type="list", formula1=formula, allow_blank=True,
                            errorStyle="warning" if warning else "stop")
        dv.showErrorMessage = True
        letter = get_column_letter(col_of[header])
        dv.add(f"{letter}{first}:{letter}{last}")
        ws.add_data_validation(dv)

    validate("Company", [c.tracker_label for c in companies.company])
    for header, values in FIXED_LISTS.items():
        validate(header, values)
    validate("PR/PO", PR_PO_LIST, warning=True)
    # Names: the distinct ones present, plus the fixed extras. A warning, so a new name can
    # still be typed.
    recorders = _distinct(invoices, "recorder")
    reviewers = _distinct(invoices, "reviewed_by")
    paid_by = _distinct(invoices, "paid_by")
    validate("Recorder", recorders, warning=True)
    validate("Reviewed By", sorted({*recorders, *reviewers, LEGACY}, key=str.casefold),
             warning=True)
    validate("Paid By", [*[p for p in paid_by if p not in PAID_BY_EXTRAS], *PAID_BY_EXTRAS],
             warning=True)

    letter = get_column_letter(col_of["GR Variance"])
    ws.conditional_formatting.add(
        f"{letter}{first}:{letter}{last}",
        FormulaRule(formula=[f"NOT(ISBLANK({letter}{first}))"],
                    fill=PatternFill(bgColor=_GRAY, fill_type="solid")),
    )
    for header in HEADERS:
        ws.column_dimensions[get_column_letter(col_of[header])].width = max(12, len(header) + 4)
    ws.column_dimensions[get_column_letter(col_of["File Name"])].width = 60
    result = SpreadsheetResult(Path(), len(data.rows), data.void_ids, data.void_not_marked)
    return wb, result


def _claim(folder: Path, made_at: datetime):
    """Open a new file for writing; never an existing one. Returns (handle, path)."""
    stem = f"AP Spreadsheet {made_at:%Y-%m-%d %H%M}"
    n = 1
    while True:
        name = f"{stem}.xlsx" if n == 1 else f"{stem} ({n}).xlsx"
        path = folder / name
        try:
            return path.open("xb"), path
        except FileExistsError:
            n += 1


def write_ap_spreadsheet(
    invoices: list[Invoice],
    folder: Path,
    companies: CompanyRules,
    naming: NamingRules,
    *,
    made_at: datetime | None = None,
    guard: Callable[[Path], Path] | None = None,
) -> SpreadsheetResult:
    """Write a new ``AP Spreadsheet YYYY-MM-DD HHMM.xlsx`` into ``folder`` (made if needed).

    ``guard`` (``Config.guard``) is applied to the folder and to the file; it raises when a
    path leaves the sandbox. A name already taken gets " (2)", " (3)"."""
    made_at = made_at or datetime.now()
    folder = Path(guard(folder) if guard else folder)
    wb, result = build_workbook(invoices, companies, naming, made_at)
    buf = io.BytesIO()
    wb.save(buf)  # built in memory first: a failure leaves no half file
    folder.mkdir(parents=True, exist_ok=True)
    handle, path = _claim(folder, made_at)
    with handle:
        handle.write(buf.getvalue())
    return SpreadsheetResult(path, result.rows_written, result.void_rows,
                             result.void_not_marked)
