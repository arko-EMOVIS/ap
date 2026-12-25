from __future__ import annotations

from datetime import date

from ap.metrics import day_entry, history_points, last_months, make_metrics
from ap.model import Invoice

TODAY = date(2026, 12, 22)


def inv(n: int, stage: str, amount: float = 100, currency: str = "USD", **kw) -> Invoice:
    base = dict(
        id=f"{n}|1", row=n, company="1391", vendor_id="1", vendor="Halden Fiber", number=str(n),
        invoice_date=None, received=None, currency=currency, amount=amount, net=amount,
        requestor="", description="", prpo="", gr="", stage=stage,
    )  # fmt: skip
    return Invoice.model_validate(base | kw)


def test_stages_and_currencies_apart():
    m = make_metrics(
        [
            inv(1, "ready", 0.1), inv(2, "ready", 0.2), inv(3, "ready", 50, "CAD"),
            inv(4, "ready", -20, "CAD"), inv(5, "to_pay", 5, "EUR"), inv(6, "paid"), inv(7, "na"),
        ],
        TODAY,
    )  # fmt: skip
    ready = next(s for s in m.stages if s.stage == "ready")
    assert ready.count == 4
    assert [(a.currency, a.amount) for a in ready.amounts] == [("USD", 0.3), ("CAD", 30.0)]
    assert [s.stage for s in m.stages][1:] == ["no_po", "approval", "waiting_gr", "ready", "to_pay"]
    assert m.stages[0].stage == "vendor_setup"
    assert m.stages[0].count == 0 and m.stages[0].amounts == []


def test_months():
    assert last_months(TODAY)[0] == "2026-01" and last_months(TODAY)[-1] == "2026-12"
    assert last_months(date(2026, 2, 1), 3) == ["2025-12", "2026-01", "2026-02"]
    d = date
    rows = [
        inv(1, "paid", received=d(2026, 11, 1), date_recorded=d(2026, 11, 5),
            payment_date=d(2026, 12, 1)),
        inv(2, "to_pay", received=d(2026, 11, 3), date_recorded=d(2026, 11, 13)),
        inv(3, "to_pay", invoice_date=d(2026, 10, 31), date_recorded=d(2026, 11, 30)),
        inv(4, "to_pay", received=d(2026, 11, 20), date_recorded=d(2026, 11, 2)),  # a slip
        inv(5, "waiting_gr"),
        inv(6, "na", received=d(2026, 11, 1), date_recorded=d(2026, 11, 1)),
    ]  # fmt: skip
    by = {p.month: p for p in make_metrics(rows, TODAY).months}
    nov = by["2026-11"]
    assert (nov.received, nov.recorded, nov.paid) == (3, 4, 0)
    assert nov.days_to_record == 10.0 and nov.days_to_pay is None  # 4, 10 and 30 days
    assert by["2026-12"].days_to_pay == 30.0 and by["2026-10"].received == 1


def test_aging_people_and_vendors():
    rows = [
        inv(1, "ready", days=0, waiting_on="You"), inv(2, "ready", days=30, waiting_on="you "),
        inv(3, "no_po", days=31, waiting_on="Priya Nair", vendor="Tessera Print"),
        inv(4, "no_po", days=91), inv(5, "no_po"), inv(6, "paid", days=400, waiting_on="Nobody"),
    ]  # fmt: skip
    m = make_metrics(rows, TODAY)
    assert [(a.name, a.count) for a in m.aging] == [
        ("0 to 30 Days", 2), ("31 to 60 Days", 1), ("61 to 90 Days", 0), ("Over 90 Days", 1),
        ("No Date", 1),
    ]  # fmt: skip
    assert [(p.name, p.count, p.oldest_days) for p in m.people] == [
        ("Not Known", 2, 91), ("You", 2, 30), ("Priya Nair", 1, 31),
    ]  # fmt: skip
    assert [(v.name, v.count) for v in m.vendors] == [("Halden Fiber", 4), ("Tessera Print", 1)]


def test_nothing_at_all():
    m = make_metrics([], TODAY)
    assert len(m.months) == 12 and sum(a.count for a in m.aging) == 0 and m.people == []


def test_history():
    today = day_entry([inv(1, "ready"), inv(2, "paid")], ["b", "a"], TODAY)
    assert today["open"] == 1 and today["by_stage"]["ready"] == 1 and today["held"] == ["a", "b"]
    days = [today, {"day": "2026-12-01", "open": 5}, {"day": "x", "open": 1}, 7, {"open": 2}]
    assert [(p.day.day, p.open) for p in history_points(days)] == [(1, 5), (22, 1)]
