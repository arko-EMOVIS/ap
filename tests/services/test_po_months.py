"""A PO by month: what it says is only what the dates and amounts show."""

from __future__ import annotations

from datetime import date

from ap.model import GrDoc, PurchaseOrder, Queued
from ap.po_months import by_month

from .test_metrics import inv

TODAY = date(2026, 12, 23)
PO = "4599000001"


def po(left_after, queue=(), grs=(), **other):
    of = {"number": PO, "company": "1391", "vendor": "Juniper Software", "vendor_id": "1"}
    of |= {"status": "Approved", "usable": True, "currency": "USD", "text": "", "owner": ""}
    of |= dict.fromkeys(("value", "received", "invoiced", "open_gr", "left"), 0)
    of |= {"left_after": left_after, "lane": "ok", "queue": list(queue), "grs": list(grs)}
    return PurchaseOrder(**(of | other))


def bill(n, month, amount=1000.0, stage="paid", pos=(PO,), **other):
    year = 2026 if month > 0 else 2025
    day = date(year, (month - 1) % 12 + 1, 5)
    return inv(n, stage, invoice_date=day, net=amount, amount=amount, po_numbers=list(pos), **other)


def test_a_monthly_po_says_how_many_months_it_still_covers():
    rows = [bill(n, n) for n in range(8, 12)] + [bill(12, 12, stage="waiting_gr")]
    m = by_month(po(2500, [Queued(invoice_id=rows[-1].id, amount=1000)]), rows, TODAY)
    assert [(x.month, x.amount, x.state) for x in m.months][-2:] == [
        ("2026-11", 1000, "recorded"),
        ("2026-12", 1000, "waiting"),
    ]
    assert (m.usual, m.covers, m.last) == (1000, 2, "2027-02")


def test_a_few_cents_do_not_cost_a_month_and_nothing_left_is_no_month():
    rows = [bill(n, n, 1000.02) for n in range(9, 13)]
    assert by_month(po(1999.98), rows, TODAY).covers == 2
    for none in (po(0), po(-500), po(5000, lane="closed_wbs")):
        m = by_month(none, rows, TODAY)
        assert (m.covers, m.last) == (0, "2026-12")


def test_a_month_without_an_invoice_shows():
    m = by_month(po(0), [bill(n, n) for n in (8, 9, 11, 12)], TODAY)
    assert [x.month for x in m.months if x.state == "none"] == ["2026-10"]
    assert m.usual == 1000


def test_no_rhythm_no_forecast():
    now_and_then = [bill(1, 2), bill(2, 6), bill(3, 12)]
    uneven = [bill(1, 9, 100), bill(2, 10, 5000), bill(3, 11, 900), bill(4, 12, 40)]
    two = [bill(1, 11), bill(2, 12)]
    stopped = [bill(n, n) for n in range(4, 9)]
    for rows in (now_and_then, uneven, two, stopped):
        m = by_month(po(9000), rows, TODAY)
        assert m.usual is None and m.covers is None and m.last == ""


def test_nothing_to_show():
    assert by_month(po(10), [], TODAY) is None
    assert by_month(po(10), [bill(1, 12)], TODAY) is None
    cad = [bill(1, 11), bill(2, 12, currency="CAD")]
    assert by_month(po(10), cad, TODAY) is None


def test_an_invoice_on_several_pos_counts_only_for_its_part():
    both = (PO, "4599000002")
    rows = [bill(1, 10, 9000, pos=both), bill(2, 11, 9000, pos=both), bill(3, 12)]
    gr = GrDoc(doc="1", date=TODAY, amount=1200, currency="USD", counts_for=rows[0].id)
    m = by_month(po(10, grs=[gr]), rows, TODAY)
    assert [x.amount for x in m.months] == [1200, None, 1000]


def test_a_credit_memo_comes_off_its_month_and_a_long_history_is_cut():
    rows = [bill(n, n - 6) for n in range(1, 19)] + [bill(30, 12, -200.0)]
    m = by_month(po(0), rows, TODAY)
    assert len(m.months) == 12 and m.months[0].month == "2026-01"
    assert m.months[-1].amount == 800 and m.usual == 1000
