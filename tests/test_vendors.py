"""The vendor list and past POs, from synthetic tracker rows."""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal

from apagent.io.tracker import TrackerRow
from apagent.match_exceptions import PastUse
from apagent.vendors import past_pos, to_invoice, vendor_master


def row(n, **kw):
    return TrackerRow(row=n, **kw)


def read_cell(cell):
    return re.findall(r"45\d{8}", cell or "")


def test_vendor_master_names_counts_companies():
    rows = [
        row(3, vendor_id="100200", vendor_name="Acme Ltd", company="1391"),
        row(4, vendor_id="100200", vendor_name="ACME LTD", company="1391"),
        row(5, vendor_id="100200", vendor_name="Acme Ltd ", company="1320"),
        row(6, vendor_id="100200", vendor_name="Acme Limited", company="1279"),
        row(7, vendor_id="100200", vendor_name="Acme Ltd", company=None),
        row(8, vendor_id=None, vendor_name="No Id Co", company="1391"),
        row(9, vendor_id="555", vendor_name=None, company="1391"),
    ]
    master = vendor_master(rows)
    assert set(master) == {"100200"}
    v = master["100200"]
    assert v.supplier_id == "100200"
    assert v.names == ("Acme Ltd", "Acme Limited")  # 4 vs 1; most common spelling kept
    assert v.companies == ("1279", "1320", "1391")
    assert v.invoices == 5


def test_vendor_master_leading_zeros_and_name_ties():
    rows = [
        row(3, vendor_id="0042", vendor_name="Beta"),
        row(4, vendor_id="42", vendor_name="Alpha"),
    ]
    v = vendor_master(rows)["42"]
    assert v.names == ("Alpha", "Beta")
    assert v.invoices == 2


def test_past_pos_counts_order_and_last_used():
    rows = [
        row(3, company="1391", vendor_id="0100", pr_po="4500000002",
            invoice_date=date(2026, 1, 5)),
        row(4, company="1391", vendor_id="100", pr_po="4500000001 / 4500000002",
            invoice_date=date(2026, 3, 1)),
        row(5, company="1391", vendor_id="100", pr_po="4500000001",
            invoice_date=None, date_received=date(2026, 2, 1)),
        row(6, company="1391", vendor_id="100", pr_po="4500000003"),
        row(7, company="1391", vendor_id="100", pr_po="N/A"),
        row(8, company="1320", vendor_id="100", pr_po="4500000009",
            invoice_date=date(2026, 4, 1)),
        row(9, company=None, vendor_id="100", pr_po="4500000004"),
        row(10, company="1391", vendor_id=None, pr_po="4500000005"),
    ]
    got = past_pos(rows, read_cell)
    assert set(got) == {("1391", "100"), ("1320", "100")}
    assert got[("1391", "100")] == (
        PastUse(po="4500000001", times=2, last_used=date(2026, 3, 1)),
        PastUse(po="4500000002", times=2, last_used=date(2026, 3, 1)),
        PastUse(po="4500000003", times=1, last_used=None),
    )
    assert got[("1320", "100")] == (PastUse(po="4500000009", times=1, last_used=date(2026, 4, 1)),)


def test_to_invoice_maps_fields():
    r = row(12, company="1320", vendor_id="100200", invoice_number="A-1",
            invoice_date=date(2026, 5, 1), date_received=date(2026, 5, 2), currency="CAD",
            amount=Decimal("114.98"), gst=Decimal("5.00"), qst=Decimal("9.98"),
            pr_po="4500000001")
    inv = to_invoice(r)
    assert inv is not None
    assert inv.key == "row12" and inv.company == "1320" and inv.vendor_id == "100200"
    assert inv.invoice_number == "A-1" and inv.currency == "CAD"
    assert inv.invoice_date == date(2026, 5, 1) and inv.date_received == date(2026, 5, 2)
    assert inv.amount == Decimal("114.98")
    assert (inv.gst, inv.qst) == (Decimal("5.00"), Decimal("9.98"))
    assert inv.pr_po == "4500000001" and inv.split is None


def test_to_invoice_blank_number_and_none_cases():
    inv = to_invoice(row(3, company="1391", amount=Decimal("-10.00")))
    assert inv is not None and inv.invoice_number == "" and inv.pr_po is None
    assert to_invoice(row(4, company=None, amount=Decimal("10.00"))) is None
    assert to_invoice(row(5, company="1391", amount=None)) is None
