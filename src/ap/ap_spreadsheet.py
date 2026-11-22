"""*Make AP Spreadsheet*: the rows and formulas of the workbook (AP_Plan.md §9.2).

No I/O. The workbook is laid out like the tracker: sheet *AP Invoices*, table ``APInvoices``,
one cell per ``TRACKER_COLUMNS`` header (A to AG), then the formula columns Age, Aging Range,
Status and File Name (AH to AK). ``ap.io.ap_spreadsheet_file`` writes it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ap.record import TRACKER_COLUMNS, TRACKER_FORMULA_COLUMNS, Invoice, Status
from ap.rules import CompanyRules, NamingRules

TABLE_NAME = "APInvoices"
SHEET_NAME = "AP Invoices"
HEADERS: tuple[str, ...] = (*TRACKER_COLUMNS.values(), *TRACKER_FORMULA_COLUMNS)  # A to AK


def ref(header: str) -> str:
    """This row's cell of a column, as a structured reference (``'#`` escapes a hash)."""
    return f"{TABLE_NAME}[[#This Row],[{header.replace('#', chr(39) + '#')}]]"


# Age and Aging Range: their real formulas are not documented (AP_Plan.md §9.2 names them
# only). This is Claude's reading, to be compared with the real tracker. Change them here.
AGE_FORMULA = f'=IF({ref("Date Received")}="","",TODAY()-{ref("Date Received")})'
AGING_RANGE_FORMULA = (
    f'=IF({ref("Age")}="","",IF({ref("Age")}<10,"0-9",IF({ref("Age")}<20,"10-19",'
    f'IF({ref("Age")}<30,"20-29","30+"))))'
)

# The §3.3 formula (AP_Automation_Plan.md), on one line.
STATUS_FORMULA = (
    f'=IF({ref("Paid By")}="N/A","N/A",'
    f'IF(AND({ref("Payment Date")}<>"",{ref("Paid By")}<>"",'
    f'OR({ref("SAP Payment #")}<>"",{ref("Reviewed By")}="Legacy")),"Paid",'
    f'IF(OR({ref("SAP Doc #")}<>"",'
    f'AND({ref("Reviewed By")}="Legacy",ISNUMBER({ref("Date Recorded")}))),"Recorded",'
    f'IF({ref("Reviewed By")}="","Review",'
    f'IF(AND({ref("Vendor ID")}<>"",{ref("Invoice #")}<>"",'
    f'OR({ref("PR/PO")}="N/A",AND({ref("PR/PO")}<>"No",{ref("PR/PO")}<>"",'
    f'{ref("GR")}="Yes"))),"Ready","Pending")))))'
)


def file_name_formula(naming: NamingRules) -> str:
    """The tracker's File Name formula; the amount prefix comes from ``rules/naming.toml``."""
    prefix = f'"{naming.default_currency_prefix}"'
    for currency, text in reversed(list(naming.currency_prefix.items())):
        prefix = f'IF({ref("Currency")}="{currency}","{text}",{prefix})'
    return (
        f'=IF(OR({ref("Vendor Name")}="",{ref("Invoice #")}="",{ref("Invoice Date")}="",'
        f'{ref("Amount")}=""),"MISSING INFORMATION",'
        f'{ref("Vendor Name")}&" Inv. "&{ref("Invoice #")}&" "&'
        f'TEXT({ref("Invoice Date")},"m-d-yyyy")&" "&{prefix}&'
        f'TEXT({ref("Amount")},"#,##0.00;(#,##0.00)"))'
    )


def formulas(naming: NamingRules) -> dict[str, str]:
    return {
        "Age": AGE_FORMULA,
        "Aging Range": AGING_RANGE_FORMULA,
        "Status": STATUS_FORMULA,
        "File Name": file_name_formula(naming),
    }


@dataclass(frozen=True)
class SpreadsheetRows:
    headers: tuple[str, ...]
    # One list per invoice (id order): a value per input header (A to AG); None is blank.
    rows: list[list[Any]]
    invoice_ids: list[int]
    # Void invoices whose Paid By is not "N/A": the Status formula shows them as something
    # else (the tracker marks a void with Paid By = N/A). The data is kept as it is.
    void_not_marked: list[int] = field(default_factory=list)
    void_ids: list[int] = field(default_factory=list)


def build_rows(invoices: list[Invoice], companies: CompanyRules) -> SpreadsheetRows:
    labels = {c.code: c.tracker_label for c in companies.company}
    rows: list[list[Any]] = []
    ids: list[int] = []
    void_ids: list[int] = []
    void_not_marked: list[int] = []
    for inv in sorted(invoices, key=lambda i: i.id):
        row: list[Any] = []
        for name, header in TRACKER_COLUMNS.items():
            value = getattr(inv, name)
            if value is None:
                value = inv.unread_cells.get(header) or None
            elif name == "company":
                value = labels.get(value, value)
            row.append(value)
        rows.append(row)
        ids.append(inv.id)
        if inv.status == Status.VOID:
            void_ids.append(inv.id)
            if (inv.paid_by or inv.unread_cells.get("Paid By")) != "N/A":
                void_not_marked.append(inv.id)
    return SpreadsheetRows(HEADERS, rows, ids, void_not_marked, void_ids)
