"""The AP tracker: title in row 1, headers in row 2, the table ``APInvoices``, and the cloud
account sheet. The real Status, Age, Aging Range and File Name columns are formulas; openpyxl
cannot store their results, so they are written here as the values Excel would show."""

from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableFormula, TableStyleInfo

from ap.demo.model import COMPANIES, RECORDER, World, status_of

HEADERS = [
    "Date Received", "Company", "Vendor ID", "Vendor Name", "Invoice #", "Invoice Date",
    "Currency", "Tax", "GST", "QST", "Amount", "Description", "Requestor", "PR/PO", "GR",
    "Follow-Up Date", "# of Follow-Up Attempts", "Last Update", "Recorder", "Date Recorded",
    "Notes", "GL", "WBS/Cost Center", "Service Period", "Passthrough", "Project",
    "Passthrough Month", "Payment Date", "Paid By", "Age", "Aging Range", "Status", "File Name",
]
FORMULAS = ("Age", "Aging Range", "Status", "File Name")
WIDTHS = [17, 17, 12, 35, 23, 15, 12, 12, 13, 12, 15, 70, 20, 59, 7, 17, 25, 14, 15, 17, 27, 10,
          22, 19, 14, 10, 21, 16, 14, 7, 14, 15, 78]
ACCOUNTING = '_("$"* #,##0.00_);_("$"* \\(#,##0.00\\);_("$"* "-"??_);_(@_)'
DATE = "mm-dd-yy"


def _aging(age: int) -> str:
    if age <= 30:
        return "0-30 days"
    if age <= 60:
        return "31-60 days"
    return "61-90 days" if age <= 90 else "90+ days"


def _number(value: str | int):
    """Digits are stored as numbers, as Excel does when they are typed in."""
    if isinstance(value, str) and value.isdigit():
        return int(value)
    return value


def write_tracker(w: World, path: Path) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "AP Invoices"
    ws.append(["Accounts Payable - Invoices"])
    ws["A1"].font = Font(size=14, bold=True)
    ws.append(HEADERS)
    for cell in ws[2]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="000000")
        cell.alignment = Alignment(wrap_text=True, vertical="center")
    w.rows.sort(key=lambda r: (r.received, r.vendor, str(r.number)))
    for i, r in enumerate(w.rows, 3):
        r.row = i
        age = None if r.paid else (w.today - r.invoice_date).days
        ws.append([
            r.received, COMPANIES[r.company][1], r.vendor_id, r.vendor, _number(r.number),
            r.invoice_date, r.currency, r.tax, r.gst, r.qst, r.amount, r.description, r.requestor,
            _number(r.prpo), r.gr, None, None, r.last_update, RECORDER, r.recorded,
            r.notes or None, r.gl, r.cost, None, "No", None, None, r.paid, r.paid_by or None,
            age, None if age is None else _aging(age), status_of(r), r.file_name,
        ])
        for col in (1, 6, 16, 18, 20, 28):
            ws.cell(i, col).number_format = DATE
        for col in (8, 9, 10, 11):
            ws.cell(i, col).number_format = ACCOUNTING
        ws.cell(i, 5).number_format = "0"
    for i, width in enumerate(WIDTHS, 1):
        ws.column_dimensions[get_column_letter(i)].width = width
    ws.freeze_panes = "F3"
    table = Table(displayName="APInvoices", ref=f"A2:AG{ws.max_row}")
    table.tableStyleInfo = TableStyleInfo(name="TableStyleLight15", showRowStripes=True)
    table._initialise_columns()
    for column, name in zip(table.tableColumns, HEADERS, strict=True):
        column.name = name
        if name in FORMULAS:  # the table knows them, though the cells hold values
            column.calculatedColumnFormula = TableFormula(
                attr_text="APInvoices[[#This Row],[Paid By]]"
            )
    ws.add_table(table)
    _cloud_sheet(w, wb.create_sheet("AWS PO Tracker"))
    wb.save(path)


def _cloud_sheet(w: World, ws) -> None:
    sheet = w.aws_sheet
    top = [f"AWS Account #{sheet['account']} - Invoices", None, None]
    head = ["Item", "Owner", "PO"]
    for i, month in enumerate(sheet["months"]):
        top += [f"Inv. {sheet['invoices'][i]}", None]
        head += [month, "GR" if i == 0 else f"GR{i + 1}"]
    ws.append(top)
    ws.append(head)
    for item, owner, po, before, now in sheet["rows"]:
        ws.append([item, owner, po, before, "Yes", now, None])
    ws.append(["Total", None, None, round(sum(r[3] for r in sheet["rows"]), 2), None,
               round(sum(r[4] for r in sheet["rows"]), 2), None])
    for row in ws.iter_rows(min_row=3, min_col=4):
        for cell in row:
            cell.number_format = ACCOUNTING
    ws.column_dimensions["A"].width = 44
    ws.column_dimensions["B"].width = 20
