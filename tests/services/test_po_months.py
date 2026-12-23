"""A PO by month: what it says is only what the dates and amounts show."""

from __future__ import annotations

from datetime import date

from ap.model import GrDoc, PurchaseOrder, PurchaseRequest, Queued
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


def test_a_few_cents_do_not_cost_a_month_and_what_is_left_is_told_apart():
    rows = [bill(n, n, 1000.02) for n in range(9, 13)]
    assert by_month(po(1999.98), rows, TODAY).covers == 2
    for left in (0, 900):  # the page tells the two apart by what is left
        m = by_month(po(left), rows, TODAY)
        assert (m.covers, m.last) == (0, "2026-12")


def test_no_forecast_when_it_is_not_clear_what_is_left():
    rows = [bill(n, n) for n in range(8, 12)] + [bill(12, 12, stage="waiting_gr")]
    last = rows[-1].id
    taken = [Queued(invoice_id=last, amount=1000)]
    assert by_month(po(3000, taken), rows, TODAY).covers == 3
    too_big = [Queued(invoice_id=last, amount=1000, fits=False)]
    for unclear in (
        po(3000),  # the waiting invoice is not taken off
        po(500, too_big),
        po(-500, taken),
        po(3000, taken, lane="closed_wbs"),
        po(3000, taken, usable=False, lane="approval"),
    ):
        m = by_month(unclear, rows, TODAY)
        assert len(m.months) == 5 and m.usual is None and m.covers is None


def test_several_bills_a_month():
    weekly = [bill(m * 10 + k, m) for m in (9, 10, 11) for k in range(4)]
    assert by_month(po(5000), weekly, TODAY).covers == 1
    for so_far in (1, 4):  # the newest month may have more to come
        rows = weekly + [bill(200 + k, 12) for k in range(so_far)]
        assert by_month(po(5000), rows, TODAY).usual is None


def test_billed_in_advance():
    ahead = inv(50, "paid", invoice_date=date(2027, 1, 1), net=1000.0, po_numbers=[PO])
    rows = [bill(n, n) for n in range(9, 13)]
    m = by_month(po(2000), [*rows, ahead], TODAY)
    assert (m.months[-1].month, m.covers, m.last) == ("2027-01", 2, "2027-03")
    # December's bill may still come, and would take one of them
    assert by_month(po(2000), [*rows[:3], ahead], TODAY).usual is None
    slip = ahead.model_copy(update={"invoice_date": date(2028, 1, 1)})
    assert by_month(po(2000), [*rows, slip], TODAY) is None


def test_a_new_price():
    rows = [bill(n, n) for n in range(7, 11)] + [bill(11, 11, 1450), bill(12, 12, 1450)]
    assert by_month(po(8700), rows, TODAY).usual is None
    assert by_month(po(8700), rows[:5], TODAY).usual is None
    a_little = [bill(n, n) for n in range(8, 12)] + [bill(12, 12, 1100)]
    assert by_month(po(2000), a_little, TODAY).covers == 1


def test_cancelled_and_repeated_rows_do_not_count():
    rows = [bill(n, n) for n in range(9, 13)]
    na = bill(40, 12, stage="na")
    twice = rows[-1].model_copy(update={"id": rows[-1].id + "|2"})
    m = by_month(po(0), [*rows, na, twice], TODAY)
    assert m.months[-1].amount == 1000 and len(m.months[-1].invoice_ids) == 1


def test_no_gap_is_claimed_when_an_invoice_has_no_date():
    rows = [bill(n, n) for n in (9, 10, 12)]
    lost = inv(41, "paid", net=1000.0, po_numbers=[PO], invoice_date=None, received=None)
    assert by_month(po(0), [*rows, lost], TODAY) is None
    pr = PurchaseRequest.model_construct(number="2099000001", po=PO)
    by_pr = bill(42, 11, pos=("2099000001",))
    m = by_month(po(0), [*rows, by_pr], TODAY, [pr])
    assert "none" not in [x.state for x in m.months]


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

    def gr(amount, of=""):
        return GrDoc(doc="1", date=TODAY, amount=amount, currency="USD", counts_for=of)

    def amounts(*grs):
        return [x.amount for x in by_month(po(10, grs=grs), rows, TODAY).months]

    first, second = rows[0].id, rows[1].id
    assert amounts(gr(1200, first), gr(1300, second)) == [1200, 1300, 1000]
    assert amounts(gr(2500, first)) == [None, None, 1000]  # one GR may be for both
    assert amounts(gr(1200, first), gr(800), gr(1300, second)) == [None, None, 1000]


def test_a_credit_memo_comes_off_its_month_and_a_long_history_is_cut():
    rows = [bill(n, n - 6) for n in range(1, 19)] + [bill(30, 12, -200.0)]
    m = by_month(po(0), rows, TODAY)
    assert len(m.months) == 12 and m.months[0].month == "2026-01"
    assert m.months[-1].amount == 800 and m.usual == 1000


def test_a_credit_memo_after_the_newest_invoice_shows():
    rows = [bill(n, n) for n in (9, 10, 11)] + [bill(30, 12, -1000.0)]
    m = by_month(po(1000), rows, TODAY)
    assert (m.months[-1].month, m.months[-1].amount, m.usual) == ("2026-12", -1000, None)


def test_no_forecast_when_last_month_was_not_billed():
    rows = [bill(n, n) for n in (8, 9, 10)]
    assert by_month(po(1000), rows, TODAY).usual is None
    assert by_month(po(1000), [*rows, bill(11, 11)], TODAY).last == "2026-12"
