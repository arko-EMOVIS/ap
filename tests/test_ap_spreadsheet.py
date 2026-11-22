"""*Make AP Spreadsheet*: rows, workbook layout, never overwriting, the CLI."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook

from ap.__main__ import main
from ap.ap_spreadsheet import HEADERS, STATUS_FORMULA
from ap.config import Config, OutsideSandboxError, Paths
from ap.io.ap_spreadsheet_file import write_ap_spreadsheet
from ap.io.store_sqlite import SQLiteStore
from ap.record import TRACKER_COLUMNS, TRACKER_FORMULA_COLUMNS, NewInvoice, Status
from ap.rules import load_companies, load_naming

NOW = datetime(2026, 11, 22, 14, 30)
D = Decimal


def _invoices(tmp_path: Path):
    store = SQLiteStore.open(tmp_path / "AP.sqlite")
    store.add_invoice(NewInvoice(
        date_received=date(2026, 11, 2), company="1391", vendor_id="V1",
        vendor_name="Ace Applications", invoice_number="5674",
        invoice_date=date(2026, 10, 30), currency="USD", tax=D("0.10"), amount=D("1234567.89"),
        description="Licences", pr_po="4500952118", gr="Yes", gr_variance=D("-18.40"),
        follow_up_attempts=2, recorder="Ann", reviewed_by="Legacy", paid_by="Bob",
        sap_doc="5500000758", notes="n", passthrough_month=date(2026, 10, 1),
        unread_cells={"Payment Date": "soon", "Amount": "ignored, amount is set"},
    ), by="t")
    store.add_invoice(NewInvoice(
        company="1320", vendor_name="Credit Co", invoice_number="CM-1", amount=D("-250.05"),
        currency="CAD", status=Status.VOID, unread_cells={"Invoice Date": "13/45/2026"},
    ), by="t")
    store.add_invoice(NewInvoice(
        company="1279", vendor_name="Void Marked", amount=D("5.00"), paid_by="N/A",
        status=Status.VOID,
    ), by="t")
    invoices = store.list_invoices()
    store.close()
    return invoices


def _write(tmp_path, invoices, **kw):
    return write_ap_spreadsheet(invoices, tmp_path / "out", load_companies(), load_naming(),
                                made_at=kw.pop("made_at", NOW), **kw)


def _sheet(path):
    wb = load_workbook(path)
    return wb["AP Invoices"]


def test_headers_are_the_trackers_a_to_ak(tmp_path):
    res = _write(tmp_path, _invoices(tmp_path))
    ws = _sheet(res.path)
    headers = [c.value for c in ws[2]]
    assert headers == [*TRACKER_COLUMNS.values(), *TRACKER_FORMULA_COLUMNS]
    assert len(headers) == 37 and ws.cell(row=2, column=37).coordinate == "AK2"
    assert ws["A1"].value == "AP Spreadsheet, made 2026-11-22 14:30 from AP"
    assert res.path.name == "AP Spreadsheet 2026-11-22 1430.xlsx"
    assert ws.freeze_panes == "A3"


def test_matches_a_tracker_laid_out_header_row(tmp_path):
    tracker = Workbook()
    t = tracker.active
    t.title = "AP Invoices"
    real = [
        "Date Received", "Company", "Vendor ID", "Vendor Name", "Invoice #", "Invoice Date",
        "Currency", "Tax", "GST", "QST", "Amount", "Description", "Requestor", "PR/PO", "GR",
        "GR Variance", "Follow-Up Date", "# of Follow-Up Attempts", "Last Update", "Recorder",
        "Date Recorded", "Notes", "GL", "WBS/Cost Center", "Service Period", "Passthrough",
        "Project", "Passthrough Month", "Payment Date", "Paid By", "Reviewed By", "SAP Doc #",
        "SAP Payment #", "Age", "Aging Range", "Status", "File Name",
    ]
    for i, h in enumerate(real, start=1):
        t.cell(row=2, column=i, value=h)
    ws = _sheet(_write(tmp_path, _invoices(tmp_path)).path)
    mine = {c.value: c.column_letter for c in ws[2]}
    theirs = {c.value: c.column_letter for c in t[2]}
    assert mine == theirs and theirs["Age"] == "AH" and theirs["File Name"] == "AK"


def test_values_round_trip_exactly(tmp_path):
    invoices = _invoices(tmp_path)
    ws = _sheet(_write(tmp_path, invoices).path)
    col = {c.value: c.column for c in ws[2]}

    def cell(row, header):
        return ws.cell(row=row, column=col[header]).value

    assert ws.max_row == 5  # one row per invoice
    assert Decimal(repr(cell(3, "Amount"))) == D("1234567.89")
    assert Decimal(repr(cell(3, "Tax"))) == D("0.10")
    assert Decimal(repr(cell(3, "GR Variance"))) == D("-18.40")
    assert Decimal(repr(cell(4, "Amount"))) == D("-250.05")
    assert cell(3, "Date Received") == datetime(2026, 11, 2)
    assert cell(3, "Invoice Date") == datetime(2026, 10, 30)
    assert cell(3, "Passthrough Month") == datetime(2026, 10, 1)
    assert cell(3, "Company") == "1391 - US"
    assert cell(4, "Company") == "1320 - Quebec"
    assert cell(5, "Company") == "1279 - Tech US"
    assert cell(3, "Vendor Name") == "Ace Applications"
    assert cell(3, "Invoice #") == "5674"
    assert cell(3, "# of Follow-Up Attempts") == 2
    assert cell(3, "SAP Doc #") == "5500000758"
    # unread text is written back only where the typed field is blank
    assert cell(3, "Payment Date") == "soon"
    assert cell(3, "Amount") != "ignored, amount is set"
    assert cell(4, "Invoice Date") == "13/45/2026"
    assert cell(4, "Recorder") is None
    assert ws.cell(row=3, column=col["Amount"]).number_format == "#,##0.00"
    assert ws.cell(row=3, column=col["Invoice Date"]).number_format == "m/d/yyyy"


def test_money_cents_survive_a_float_trip():
    for text in ("0.10", "1234567.89", "-0.01", "-250.05", "99999999999.99"):
        assert Decimal(repr(float(D(text)))) == D(text)


def test_table_validations_formats_and_formulas(tmp_path):
    ws = _sheet(_write(tmp_path, _invoices(tmp_path)).path)
    assert list(ws.tables) == ["APInvoices"]
    assert ws.tables["APInvoices"].ref == "A2:AK5"
    lists = {}
    for dv in ws.data_validations.dataValidation:
        for rng in str(dv.sqref).split():
            lists[rng] = (dv.formula1, dv.errorStyle)
    letter = {c.value: c.column_letter for c in ws[2]}
    for header in ("Company", "Currency", "PR/PO", "GR", "Service Period", "Passthrough",
                   "Project", "Recorder", "Paid By", "Reviewed By"):
        assert f"{letter[header]}3:{letter[header]}5" in lists, header
    assert "1391 - US" in lists["B3:B5"][0]
    assert lists["N3:N5"] == ('"N/A,No"', "warning")
    assert "Legacy" in lists[f"{letter['Reviewed By']}3:{letter['Reviewed By']}5"][0]
    paid = lists[f"{letter['Paid By']}3:{letter['Paid By']}5"][0]
    assert all(x in paid for x in ("Bob", "AUTOPAY", "Paid", "N/A"))
    assert ws["P3"].number_format == "#,##0.00;(#,##0.00)"
    cf = {str(rng.sqref): [r.formula for r in rng.rules] for rng in ws.conditional_formatting}
    assert cf == {"P3:P5": [["NOT(ISBLANK(P3))"]]}
    for header in TRACKER_FORMULA_COLUMNS:
        value = ws[f"{letter[header]}3"].value
        assert isinstance(value, str) and value.startswith("=")
    assert ws[f"{letter['Status']}3"].value == STATUS_FORMULA
    assert "APInvoices[[#This Row],[SAP Doc '#]]" in STATUS_FORMULA
    assert 'MISSING INFORMATION' in ws[f"{letter['File Name']}3"].value
    assert '"CAD$"' in ws[f"{letter['File Name']}3"].value
    assert HEADERS[-1] == "File Name"


def test_void_rows_are_listed(tmp_path):
    res = _write(tmp_path, _invoices(tmp_path))
    assert res.rows_written == 3
    assert res.void_rows == [2, 3]
    ws = _sheet(res.path)
    letter = {c.value: c.column_letter for c in ws[2] if c.value}
    # every void shows Paid By = N/A in the file, whatever it holds in the database
    assert [ws[f"{letter['Paid By']}{r}"].value for r in (4, 5)] == ["N/A", "N/A"]
    assert ws[f"{letter['Paid By']}3"].value == "Bob"
    assert _invoices(tmp_path)[1].paid_by is None  # the database is not changed


def test_no_invoices_still_a_valid_table(tmp_path):
    ws = _sheet(_write(tmp_path, []).path)
    assert ws.tables["APInvoices"].ref == "A2:AK3"
    assert [c.value for c in ws[2]][0] == "Date Received"


def test_never_overwrites(tmp_path):
    invoices = _invoices(tmp_path)
    first = _write(tmp_path, invoices)
    before = first.path.read_bytes()
    second = _write(tmp_path, invoices)
    third = _write(tmp_path, invoices)
    assert second.path.name == "AP Spreadsheet 2026-11-22 1430 (2).xlsx"
    assert third.path.name == "AP Spreadsheet 2026-11-22 1430 (3).xlsx"
    assert first.path.read_bytes() == before
    other = _write(tmp_path, invoices, made_at=datetime(2026, 11, 22, 14, 31))
    assert other.path.name == "AP Spreadsheet 2026-11-22 1431.xlsx"


def test_outside_the_sandbox_is_refused(tmp_path):
    root = tmp_path / "sandbox"
    root.mkdir()
    cfg = Config(paths=Paths(sandbox_root=root, automation="a", tracker="t.xlsx"))
    with pytest.raises(OutsideSandboxError):
        write_ap_spreadsheet([], tmp_path / "elsewhere", load_companies(), load_naming(),
                             made_at=NOW, guard=cfg.guard)
    assert not (tmp_path / "elsewhere").exists()
    res = write_ap_spreadsheet([], root / "a" / "AP App" / "Checkpoints", load_companies(),
                               load_naming(), made_at=NOW, guard=cfg.guard)
    assert res.path.is_file()


def _config(tmp_path):
    root = tmp_path / "AP Folders"
    (root / "a" / "_agent").mkdir(parents=True)
    db = tmp_path / "Local" / "AP.sqlite"
    cfg = tmp_path / "local.toml"
    cfg.write_text(
        "[paths]\n"
        f"sandbox_root = '{root}'\nautomation = 'a'\ntracker = 't.xlsx'\n"
        f"[store]\ndatabase = '{db}'\n",
        encoding="utf-8",
    )
    return cfg, root, db


def test_cli_writes_nothing_without_a_database(tmp_path, capsys):
    cfg, root, db = _config(tmp_path)
    assert main(["--config", str(cfg), "make-spreadsheet"]) == 0
    assert "No database yet" in capsys.readouterr().out
    assert not db.exists()
    assert not list(root.rglob("*.xlsx"))


def test_cli_makes_a_workbook_and_refuses_outside_folder(tmp_path, capsys):
    cfg, root, db = _config(tmp_path)
    store = SQLiteStore.open(db)
    store.add_invoice(NewInvoice(company="1391", vendor_name="X", amount=D("1.10")), by="t")
    store.close()
    assert main(["--config", str(cfg), "make-spreadsheet"]) == 0
    files = list((root / "a" / "AP App" / "Checkpoints").glob("AP Spreadsheet *.xlsx"))
    assert len(files) == 1
    assert "Rows written: 1" in capsys.readouterr().out
    assert main(["--config", str(cfg), "make-spreadsheet", "--folder",
                 str(tmp_path / "elsewhere")]) == 1
    assert "REFUSED" in capsys.readouterr().out
    assert not (tmp_path / "elsewhere").exists()


def test_cli_refuses_a_database_option_in_the_sandbox(tmp_path, capsys):
    from ap.__main__ import main

    root = tmp_path / "AP Folders"
    (root / "a" / "_agent").mkdir(parents=True)
    cfg = tmp_path / "local.toml"
    cfg.write_text(f"[paths]\nsandbox_root = '{root}'\nautomation = 'a'\ntracker = 't.xlsx'\n",
                   encoding="utf-8")
    target = root / "AP.sqlite"
    assert main(["--config", str(cfg), "make-spreadsheet", "--database", str(target)]) == 1
    assert "REFUSED" in capsys.readouterr().out
    assert not target.exists()


def test_aging_range_bands_are_standard():
    from ap.ap_spreadsheet import AGING_RANGE_FORMULA

    for band in ('"0-30"', '"31-60"', '"61-90"', '"90+"'):
        assert band in AGING_RANGE_FORMULA
    assert '"0-9"' not in AGING_RANGE_FORMULA
