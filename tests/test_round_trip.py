"""P2's done test on made-up data: tracker -> import -> Make AP Spreadsheet gives back the
tracker's values, column by column, read by header (HANDOFF.md P2).

IDs (Vendor ID, Invoice #, PR/PO, SAP numbers) are kept as text in the record, so a number
typed in the tracker comes back as the same digits in text; they are compared as text.
The formula columns (Age, Aging Range, Status, File Name) are formulas in the new workbook and
are not compared here (they are checked by opening the file in Excel or LibreOffice).
"""

from __future__ import annotations

import argparse
from datetime import date, datetime
from decimal import Decimal

import openpyxl
from tests.tracker_fixture import make_row, put_pdf, write_config, write_tracker

from ap import cli_import
from ap.config import load_config
from ap.io.ap_spreadsheet_file import write_ap_spreadsheet
from ap.io.store_sqlite import SQLiteStore
from ap.record import TRACKER_COLUMNS
from ap.rules import load_companies, load_naming

_IDS = {"Vendor ID", "Invoice #", "PR/PO", "SAP Doc #", "SAP Payment #"}


def _rows(path):
    ws = openpyxl.load_workbook(path, data_only=True)["AP Invoices"]
    header = [c.value for c in ws[2]]
    out = []
    for cells in ws.iter_rows(min_row=3, values_only=True):
        if all(v is None for v in cells):
            continue
        out.append(dict(zip(header, cells, strict=False)))
    return out


def _norm(header, value):
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if header in _IDS:
        if isinstance(value, float) and value.is_integer():
            value = int(value)
        return str(value).strip()
    if isinstance(value, float | int) and not isinstance(value, bool):
        return Decimal(repr(value)).quantize(Decimal("0.01")) if isinstance(value, float) \
            else value
    return value.strip() if isinstance(value, str) else value


def test_tracker_import_spreadsheet_round_trip(tmp_path):
    root, cfg_path = write_config(tmp_path)
    put_pdf(root, "1391", "full")
    full = make_row(
        invoice_number="INV-0042", vendor_id=100200, file_name="full", tax=0.0,
        description="Made-up services, October", requestor="Pat Lee", gr="Yes",
        gr_variance=-18.4, follow_up_date=date(2026, 10, 20), follow_up_attempts=2,
        last_update=date(2026, 10, 21), recorder="Sam Ng", date_recorded=date(2026, 10, 22),
        notes="Asked Pat; GR done", gl="600100", cost_center="CC-1391-01",
        service_period="Annual", passthrough="No", project="FTE",
        passthrough_month=date(2026, 10, 1), payment_date=date(2026, 11, 5), paid_by="Ann",
        reviewed_by="Legacy", sap_doc=5500000123, sap_payment="1500000456", status="Paid",
    )
    rows = [
        full,
        make_row(invoice_number="CM-7", amount=-250.05, status="Ready"),
        make_row(invoice_number="Q-1", company="1320", currency="CAD", amount=1149.75,
                 gst=50.0, qst=99.75, pr_po="4500000001/4500000002", gr="No",
                 status="Pending"),
        make_row(invoice_number="0007", pr_po="N/A", gr="N/A", status="Ready"),
        make_row(invoice_number="9", pr_po="No", gr=None, status="Pending"),
        make_row(invoice_number="V-1", paid_by="N/A", status="N/A"),
    ]
    tracker = write_tracker(root / "tracker.xlsx", rows)
    db = tmp_path / "db" / "AP.sqlite"
    ns = argparse.Namespace(config=cfg_path, database=db, write=True, list=False)
    assert cli_import.run(ns) == 0

    cfg = load_config(cfg_path)
    store = SQLiteStore.open(db)
    invoices = store.list_invoices()
    store.close()
    result = write_ap_spreadsheet(invoices, cfg.automation_dir / "AP App" / "Checkpoints",
                                  load_companies(), load_naming(), guard=cfg.guard)

    before, after = _rows(tracker), _rows(result.path)
    headers = set(TRACKER_COLUMNS.values())
    filled = sum(v is not None for r in before for h, v in r.items() if h in headers)
    assert filled >= 80, filled
    assert len(before) == len(after) == len(rows)
    for old, new in zip(before, after, strict=True):
        for header in TRACKER_COLUMNS.values():
            assert _norm(header, new.get(header)) == _norm(header, old.get(header)), (
                f"{header}: tracker {old.get(header)!r}, spreadsheet {new.get(header)!r}"
            )
