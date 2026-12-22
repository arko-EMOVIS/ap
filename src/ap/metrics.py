"""The Metrics screen's numbers, from the tracker's rows (``Review.invoices``).

Amounts of different currencies are never added together. A median is over whole days; a pair of
dates in the wrong order is a typing slip and is left out of it.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Iterable
from datetime import date
from statistics import median
from typing import Any

from ap.model import DayPoint, Invoice, Metrics, Money2, MonthPoint, NamedCount, StageTotal

OPEN_STAGES = ("no_po", "approval", "waiting_gr", "ready", "to_pay")
CURRENCY_ORDER = ("USD", "CAD", "EUR", "GBP")
AGES = (("0 to 30 Days", 30), ("31 to 60 Days", 60), ("61 to 90 Days", 90), ("Over 90 Days", None))
NO_DATE = "No Date"
NOBODY = "Not Known"
MONTHS = 12
VENDORS = 15
HISTORY = 400


def open_invoices(invoices: Iterable[Invoice]) -> list[Invoice]:
    return [i for i in invoices if i.stage in OPEN_STAGES]


def amounts(invoices: Iterable[Invoice]) -> list[Money2]:
    """One total per currency, the usual currencies first."""
    totals: dict[str, float] = defaultdict(float)
    for i in invoices:
        if math.isfinite(i.amount):
            totals[i.currency or "?"] = round(totals[i.currency or "?"] + i.amount, 2)

    def place(cur: str) -> tuple[int, str]:
        known = cur in CURRENCY_ORDER
        return (CURRENCY_ORDER.index(cur) if known else len(CURRENCY_ORDER), cur)

    return [Money2(currency=c, amount=totals[c]) for c in sorted(totals, key=place)]


def month_of(day: date) -> str:
    return f"{day.year}-{day.month:02d}"


def last_months(today: date, count: int = MONTHS) -> list[str]:
    n = today.year * 12 + today.month - 1
    return [f"{m // 12}-{m % 12 + 1:02d}" for m in range(n - count + 1, n + 1)]


def _median_days(pairs: Iterable[tuple[date | None, date | None]]) -> float | None:
    days = [(end - start).days for start, end in pairs if start and end and end >= start]
    return round(float(median(days)), 1) if days else None


def _arrived(i: Invoice) -> date | None:
    return i.received or i.invoice_date


def months(invoices: list[Invoice], today: date) -> list[MonthPoint]:
    out = []
    for month in last_months(today):
        recorded = [i for i in invoices if i.date_recorded and month_of(i.date_recorded) == month]
        paid = [i for i in invoices if i.payment_date and month_of(i.payment_date) == month]
        arrived = [d for i in invoices if (d := _arrived(i)) and month_of(d) == month]
        out.append(
            MonthPoint(
                month=month,
                received=len(arrived),
                recorded=len(recorded),
                paid=len(paid),
                days_to_record=_median_days((_arrived(i), i.date_recorded) for i in recorded),
                days_to_pay=_median_days((_arrived(i), i.payment_date) for i in paid),
            )
        )
    return out


def _named(groups: dict[str, list[Invoice]]) -> list[NamedCount]:
    out = [
        NamedCount(
            name=name,
            count=len(rows),
            amounts=amounts(rows),
            oldest_days=max((i.days for i in rows if i.days is not None), default=None),
        )
        for name, rows in groups.items()
    ]
    return sorted(out, key=lambda n: (-n.count, -(n.oldest_days or 0), n.name.lower()))


def _group(rows: Iterable[Invoice], name) -> dict[str, list[Invoice]]:
    """Rows by name; the same name in other capitals or spacing is one name."""
    shown: dict[str, str] = {}
    out: dict[str, list[Invoice]] = defaultdict(list)
    for i in rows:
        text = " ".join(str(name(i) or "").split()) or NOBODY
        out[shown.setdefault(text.casefold(), text)].append(i)
    return out


def _aging(rows: list[Invoice]) -> list[NamedCount]:
    buckets: dict[str, list[Invoice]] = {name: [] for name, _ in AGES}
    for i in rows:
        if i.days is None:
            buckets.setdefault(NO_DATE, []).append(i)
            continue
        buckets[next(n for n, top in AGES if top is None or i.days <= top)].append(i)
    return [
        NamedCount(
            name=name,
            count=len(found),
            amounts=amounts(found),
            oldest_days=max((i.days for i in found if i.days is not None), default=None),
        )
        for name, found in buckets.items()
    ]


def make_metrics(invoices: list[Invoice], today: date, days: Iterable[Any] = ()) -> Metrics:
    counted = [i for i in invoices if i.stage != "na"]
    still_open = open_invoices(counted)
    return Metrics(
        stages=[
            StageTotal(stage=s, count=len(rows), amounts=amounts(rows))
            for s in OPEN_STAGES
            for rows in [[i for i in still_open if i.stage == s]]
        ],
        months=months(counted, today),
        aging=_aging(still_open),
        people=_named(_group(still_open, lambda i: i.waiting_on)),
        vendors=_named(_group(still_open, lambda i: i.vendor))[:VENDORS],
        history=history_points(days),
    )


def day_entry(invoices: list[Invoice], held: list[str], today: date) -> dict[str, Any]:
    """Today's line in ``ap-history.json``."""
    rows = open_invoices(invoices)
    return {
        "day": today.isoformat(),
        "open": len(rows),
        "by_stage": {s: sum(i.stage == s for i in rows) for s in OPEN_STAGES},
        "held": sorted(held),
    }


def history_points(days: Iterable[Any]) -> list[DayPoint]:
    """The saved days, oldest first, one per day. A line that makes no sense is left out."""
    out: dict[date, DayPoint] = {}
    for d in days:
        try:
            point = DayPoint(
                day=d["day"], open=int(d["open"]), by_stage=dict(d.get("by_stage") or {})
            )
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        out[point.day] = point
    return [out[k] for k in sorted(out)][-HISTORY:]
