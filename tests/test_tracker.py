"""The tracker reader, on small synthetic workbooks built at test time."""

from __future__ import annotations

import os
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import openpyxl
import pytest

from apagent.io import tracker as tracker_mod
from apagent.io.files import FileBusyError
from apagent.io.tracker import TrackerError, read_tracker
from apagent.rules import load_companies

COMPANIES = load_companies()

FULL_HEADER = [
    "Date Received", "Company", "Vendor ID", "Vendor Name", "Invoice #", "Invoice Date",
    "Currency", "Tax", "GST", "QST", "Amount", "Description", "Requestor", "PR/PO", "GR",
    "GR Variance", "Follow-Up Date", "# of Follow-Up Attempts", "Last Update", "Recorder",
    "Date Recorded", "Notes", "GL", "WBS/Cost Center", "Service Period", "Passthrough",
    "Project", "Passthrough Month", "Payment Date", "Paid By", "Reviewed By", "SAP Doc #",
    "SAP Payment #", "Age", "Aging Range", "Status", "File Name",
]
REQUIRED = [
    "Date Received", "Company", "Vendor ID", "Vendor Name", "Invoice #", "Invoice Date",
    "Currency", "Amount", "PR/PO", "GR", "Status",
]


def make(path: Path, header: list[str], rows: list[dict], *, title_rows: int = 1,
         sheet: str = "AP Invoices") -> Path:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = sheet
    for i in range(title_rows):
        ws.cell(row=i + 1, column=1, value="Made-up title")
    hr = title_rows + 1
    for c, name in enumerate(header, start=1):
        ws.cell(row=hr, column=c, value=name)
    for r, data in enumerate(rows, start=hr + 1):
        for name, value in data.items():
            if value is not None:
                ws.cell(row=r, column=header.index(name) + 1, value=value)
    wb.save(path)
    return path


def one(tmp_path: Path, **cells):
    path = make(tmp_path / "t.xlsx", FULL_HEADER, [cells])
    result = read_tracker(path, COMPANIES)
    assert len(result.rows) == 1
    return result.rows[0]


def test_header_in_row_2_below_title(tmp_path):
    path = make(tmp_path / "t.xlsx", FULL_HEADER, [{"Vendor Name": "Acme", "Invoice #": "A1"}])
    result = read_tracker(path, COMPANIES)
    assert result.rows[0].row == 3
    assert result.rows[0].vendor_name == "Acme"
    assert result.missing_columns == ()
    assert isinstance(result.modified, datetime)


def test_header_in_row_1(tmp_path):
    path = make(tmp_path / "t.xlsx", FULL_HEADER, [{"Vendor Name": "Acme"}], title_rows=0)
    assert read_tracker(path, COMPANIES).rows[0].row == 2


def test_shuffled_columns_and_unknown_column(tmp_path):
    header = ["Zebra Notes", *reversed(FULL_HEADER)]
    path = make(tmp_path / "t.xlsx", header, [
        {"Vendor Name": "Acme", "Amount": 12.5, "Zebra Notes": "x", "Invoice #": "A1"},
    ])
    row = read_tracker(path, COMPANIES).rows[0]
    assert (row.vendor_name, row.amount, row.invoice_number) == ("Acme", Decimal("12.50"), "A1")


def test_optional_headers_missing(tmp_path):
    optional = ["GR Variance", "Reviewed By", "SAP Doc #", "SAP Payment #", "Requestor"]
    header = [h for h in FULL_HEADER if h not in optional]
    path = make(tmp_path / "t.xlsx", header, [{"Vendor Name": "Acme"}])
    result = read_tracker(path, COMPANIES)
    assert set(result.missing_columns) == set(optional)
    row = result.rows[0]
    assert row.gr_variance is None and row.reviewed_by is None and row.requestor is None
    assert row.sap_doc is None and row.sap_payment is None


def test_required_header_missing(tmp_path):
    header = [h for h in FULL_HEADER if h != "Currency"]
    path = make(tmp_path / "t.xlsx", header, [{"Vendor Name": "Acme"}])
    with pytest.raises(TrackerError, match="Currency"):
        read_tracker(path, COMPANIES)


def test_duplicate_header(tmp_path):
    path = make(tmp_path / "t.xlsx", [*FULL_HEADER, "Amount"], [{"Vendor Name": "Acme"}])
    with pytest.raises(TrackerError, match="Amount"):
        read_tracker(path, COMPANIES)


def test_no_header_row(tmp_path):
    path = make(tmp_path / "t.xlsx", ["Foo", "Bar"], [{"Foo": 1}])
    with pytest.raises(TrackerError, match="header"):
        read_tracker(path, COMPANIES)


def test_missing_sheet(tmp_path):
    path = make(tmp_path / "t.xlsx", FULL_HEADER, [{"Vendor Name": "Acme"}], sheet="Other")
    with pytest.raises(TrackerError, match="AP Invoices"):
        read_tracker(path, COMPANIES)


@pytest.mark.parametrize(
    ("typed", "code", "label"),
    [
        ("1391 - US", "1391", "1391 - US"),
        ("  1391 - us ", "1391", "1391 - us"),
        ("1391", "1391", "1391"),
        ("1320 - Quebec", "1320", "1320 - Quebec"),
        ("9999 - Elsewhere", None, "9999 - Elsewhere"),
    ],
)
def test_company_labels(tmp_path, typed, code, label):
    row = one(tmp_path, **{"Company": typed})
    assert (row.company, row.company_label) == (code, label)


@pytest.mark.parametrize(
    ("typed", "expected"),
    [(100200, "100200"), (100200.0, "100200"), (" V-77 ", "V-77"), (None, None), ("  ", None)],
)
def test_vendor_id(tmp_path, typed, expected):
    row = one(tmp_path, **{"Vendor Name": "Acme", "Vendor ID": typed})
    assert row.vendor_id == expected


def test_pr_po_number_and_text(tmp_path):
    assert one(tmp_path, **{"PR/PO": 4500012345}).pr_po == "4500012345"
    typed = one(tmp_path, **{"PR/PO": "  4500012345 / 4500012346 "})
    assert typed.pr_po == "4500012345 / 4500012346"


def test_invoice_number_as_number(tmp_path):
    assert one(tmp_path, **{"Invoice #": 5674}).invoice_number == "5674"
    assert one(tmp_path, **{"Invoice #": 5674.0}).invoice_number == "5674"


def test_currency_and_gr_text(tmp_path):
    row = one(tmp_path, **{"Currency": " usd ", "GR": "No ", "Status": "Open"})
    assert (row.currency, row.gr, row.status) == ("USD", "No", "Open")


def test_amounts(tmp_path):
    row = one(tmp_path, **{"Amount": 13409.6, "Tax": 0.0, "GST": 5.25, "QST": None,
                           "GR Variance": -1.5})
    assert row.amount == Decimal("13409.60")
    assert row.tax == Decimal("0.00") and row.gst == Decimal("5.25") and row.qst is None
    assert row.gr_variance == Decimal("-1.50")
    assert row.problems == ()


def test_credit_memo_negative(tmp_path):
    assert one(tmp_path, **{"Amount": -250.0}).amount == Decimal("-250.00")


def test_three_decimal_amount_flagged(tmp_path):
    row = one(tmp_path, **{"Amount": 10.123, "Vendor Name": "Acme"})
    assert row.amount is None
    assert row.problems == ("Amount: not an amount in whole cents",)
    assert row.vendor_name == "Acme"


def test_text_amount_flagged(tmp_path):
    row = one(tmp_path, **{"Amount": "see invoice", "GST": "n/a"})
    assert row.amount is None and row.gst is None
    assert set(row.problems) == {"Amount: not an amount", "GST: not an amount"}


def test_dates(tmp_path):
    row = one(tmp_path, **{"Date Received": datetime(2026, 11, 3, 8, 30),
                           "Invoice Date": datetime(2026, 10, 30),
                           "Date Recorded": "yesterday"})
    assert row.date_received == date(2026, 11, 3)
    assert row.invoice_date == date(2026, 10, 30)
    assert row.date_recorded is None
    assert row.problems == ("Date Recorded: not a date",)


def test_blank_rows_skipped_and_row_numbers(tmp_path):
    path = make(tmp_path / "t.xlsx", FULL_HEADER, [
        {"Vendor Name": "First"}, {}, {"Description": "  "}, {"Vendor Name": "Second"}, {},
    ])
    rows = read_tracker(path, COMPANIES).rows
    assert [(r.row, r.vendor_name) for r in rows] == [(3, "First"), (6, "Second")]


def test_file_unchanged_after_reading(tmp_path):
    path = make(tmp_path / "t.xlsx", FULL_HEADER, [{"Vendor Name": "Acme", "Amount": 1.0}])
    os.utime(path, (1_700_000_000, 1_700_000_000))
    before = (path.read_bytes(), path.stat().st_mtime_ns)
    read_tracker(path, COMPANIES)
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before
    assert sorted(p.name for p in tmp_path.iterdir()) == ["t.xlsx"]


def test_zero_byte_file_is_busy(tmp_path):
    path = tmp_path / "t.xlsx"
    path.write_bytes(b"")
    with pytest.raises(FileBusyError):
        read_tracker(path, COMPANIES)


def test_permission_error_retried_then_busy(tmp_path, monkeypatch):
    path = make(tmp_path / "t.xlsx", FULL_HEADER, [{"Vendor Name": "Acme"}])
    calls = []

    def locked(*args, **kwargs):
        calls.append(1)
        raise PermissionError("locked")

    monkeypatch.setattr(tracker_mod.openpyxl, "load_workbook", locked)
    naps = []
    with pytest.raises(FileBusyError):
        read_tracker(path, COMPANIES, sleep=naps.append)
    assert len(calls) == 3 and len(naps) == 2


def test_permission_error_then_success(tmp_path, monkeypatch):
    path = make(tmp_path / "t.xlsx", FULL_HEADER, [{"Vendor Name": "Acme"}])
    real = openpyxl.load_workbook
    state = {"n": 0}

    def flaky(*args, **kwargs):
        state["n"] += 1
        if state["n"] == 1:
            raise PermissionError("locked")
        return real(*args, **kwargs)

    monkeypatch.setattr(tracker_mod.openpyxl, "load_workbook", flaky)
    result = read_tracker(path, COMPANIES, sleep=lambda s: None)
    assert result.rows[0].vendor_name == "Acme"


def test_headers_are_kept_in_sheet_order(tmp_path):
    header = ["Notes", *FULL_HEADER, "Age"]
    path = make(tmp_path / "h.xlsx", header, [{"Vendor Name": "Acme", "Invoice #": "1"}])
    result = read_tracker(path, COMPANIES)
    assert result.headers == tuple(header)


def test_headers_trim_and_stop_before_trailing_blanks(tmp_path):
    header = [" Vendor Name ", "Invoice #", "Date Received", "Company", "Vendor ID",
              "Invoice Date", "Currency", "Amount", "PR/PO", "GR", "Status"]
    path = make(tmp_path / "h.xlsx", header, [])
    result = read_tracker(path, COMPANIES)
    assert result.headers[0] == "Vendor Name" and result.headers[-1] == "Status"


def test_follow_up_columns_are_read(tmp_path):
    row = one(tmp_path, **{"Follow-Up Date": datetime(2026, 11, 10, 0, 0),
                           "# of Follow-Up Attempts": 2.0})
    assert row.follow_up_date == date(2026, 11, 10)
    assert row.follow_up_attempts == 2 and not row.problems


@pytest.mark.parametrize("typed", ["soon", 1.5, True])
def test_a_bad_follow_up_cell_is_a_problem_not_a_crash(tmp_path, typed):
    row = one(tmp_path, **{"# of Follow-Up Attempts": typed, "Follow-Up Date": "yesterday"})
    assert row.follow_up_attempts is None and row.follow_up_date is None
    assert any("Follow-Up Date" in p for p in row.problems)
    assert any("# of Follow-Up Attempts" in p for p in row.problems)


def test_cells_hold_every_column_by_trimmed_header(tmp_path):
    header = [*FULL_HEADER, "  Remarks ", "Extra Col"]
    path = make(tmp_path / "t.xlsx", header,
                [{"Vendor Name": "Acme", "Invoice #": "A1", "  Remarks ": " call back ",
                  "Extra Col": 12.5, "Date Received": datetime(2026, 11, 2)}])
    row = read_tracker(path, COMPANIES).rows[0]
    cells = dict(row.cells)
    assert cells["Remarks"] == "call back" and cells["Extra Col"] == Decimal("12.5")
    assert cells["Date Received"] == date(2026, 11, 2) and cells["Company"] is None
    assert row.value("  remarks ") == "call back" and row.value("Nothing") is None
