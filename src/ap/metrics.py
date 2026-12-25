"""The Metrics screen's numbers, from the tracker's rows (``Review.invoices``).

Amounts of different currencies are never added together. A median is over whole days; a pair of
dates in the wrong order is a typing slip and is left out of it.
"""

from __future__ import annotations

import math
import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from statistics import median
from typing import Any

from ap.model import (
    DayPoint,
    DayStep,
    EarlyInvoice,
    Invoice,
    Metrics,
    Missing,
    Money2,
    MonthPoint,
    NamedCount,
    Period,
    PersonMetrics,
    PoFirst,
    PurchaseOrder,
    Share,
    SharedInvoice,
    Snapshot,
    StageTotal,
    Typical,
    VendorMetrics,
    Waiting,
)
from ap.progress import OPEN as OPEN_STAGES
from ap.progress import Posted, Watched, had_order, lacks_po, needs_po, to_check

CURRENCY_ORDER = ("USD", "CAD", "EUR", "GBP")
AGES = (("0 to 30 Days", 30), ("31 to 60 Days", 60), ("61 to 90 Days", 90), ("Over 90 Days", None))
NO_DATE = "No Date"
NOBODY = "Not Known"
NO_NAME = ("", "na", "no", "none", "tbd")  # what is written for nobody, as letters alone
MONTHS = 12
VENDORS = 15
HISTORY = 400
MISSING: dict[str, Missing] = {
    "vendor_setup": "VENDOR", "no_po": "PO", "approval": "PA", "waiting_gr": "GR",
}  # fmt: skip


def open_invoices(invoices: Iterable[Invoice]) -> list[Invoice]:
    return [i for i in invoices if i.stage in OPEN_STAGES]


def amounts(invoices: Iterable[Invoice | Waiting]) -> list[Money2]:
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
            oldest_days=_oldest(rows),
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
            oldest_days=_oldest(found),
        )
        for name, found in buckets.items()
    ]


def _age_place(days: int) -> int:
    return next(n for n, (_, top) in enumerate(AGES) if top is None or days <= top)


def _stage(stage: str, rows: list[Invoice]) -> StageTotal:
    ages = [0] * len(AGES)
    for i in rows:
        if i.days is not None:
            ages[_age_place(i.days)] += 1
    return StageTotal(
        stage=stage, count=len(rows), amounts=amounts(rows), ages=ages, oldest_days=_oldest(rows)
    )


def _oldest(rows: Iterable[Invoice | Waiting]) -> int | None:
    return max((i.days for i in rows if i.days is not None), default=None)


# -- who follows the process -----------------------------------------------------------------------
@dataclass(frozen=True)
class Part:
    """An invoice, or one person's part of a shared one."""

    invoice: Invoice
    name: str
    shares: tuple[Share, ...] = ()  # all of this person's groups on it
    waiting: Waiting | None = None


@dataclass(frozen=True)
class Facts:
    """What is known besides the tracker's rows."""

    today: date
    seen: Watched
    posted: dict[str, Posted]  # SAP's GR dates, by invoice

    def gr_day(self, i: Invoice) -> date | None:
        """When all of its GR was there. A GR that was there before AP looked has no known day,
        unless SAP's document tells it."""
        if i.stage not in ("ready", "to_pay", "paid") or not needs_po(i):
            return None
        x = self.seen.invoices.get(i.id)
        if x and x.posted:
            return x.posted
        if i.id in self.posted:
            return self.posted[i.id].last
        return self.seen.known(x.gr) if x and x.gr and x.gr > x.seen else None

    def gr_days(self, part: Part) -> int | None:
        """From the invoice to its GR. One posted before the invoice came took no days."""
        came, shares = part.invoice.received, part.shares
        if shares:
            days = [g.date for x in shares for g in x.grs if g.date and g.amount > 0]
            open_ = any(x.to_post > 0 or x.doubt for x in shares)
            done = None if open_ else max(days, default=None)
        else:
            done = self.gr_day(part.invoice)
        return max((done - came).days, 0) if done and came else None

    def po_days(self, i: Invoice) -> int | None:
        """How long the PO took, for one that came without a PR or PO."""
        x = self.seen.invoices.get(i.id)
        if self.seen.po_first(i) is not False or not x or not i.received:
            return None
        return self.until_po(i)

    def until_po(self, i: Invoice) -> int | None:
        x = self.seen.invoices.get(i.id)
        return _between(_arrived(i), self.seen.known(x.po)) if x else None


def typical(days: Iterable[int | None]) -> Typical:
    known = [d for d in days if d is not None]
    return Typical(days=round(float(median(known)), 1) if known else None, of=len(known))


def _between(start: date | None, end: date | None) -> int | None:
    return (end - start).days if start and end and end >= start else None


def person_name(text: str) -> str:
    """One way to write a name: "Last, First" becomes "First Last". Empty when it is nobody."""
    name = " ".join(text.split())
    last, comma, first = name.partition(",")
    if comma and "," not in first and last.strip() and first.strip():
        name = f"{first.strip()} {last.strip()}"
    return "" if re.sub(r"[\W_]", "", name).casefold() in NO_NAME else name


def _missing(i: Invoice) -> Waiting | None:
    what = MISSING.get(i.stage)
    if what is None or i.amount < 0:
        return None
    why = "" if what == "VENDOR" else to_check(i)
    return Waiting(
        invoice_id=i.id,
        missing="check" if why else what,
        why=why,
        amount=i.amount,
        currency=i.currency,
        days=i.days,
    )


def _share_waits(i: Invoice, shares: list[Share], known: Snapshot) -> Waiting | None:
    """What one person still has to do on a shared invoice: one line, however many groups they
    have on it. With several things missing, it is the one nearest to done."""
    from ap.reminders import share_missing

    owed: dict[str, float] = defaultdict(float)
    for x in shares:
        if x.to_post > 0:
            owed["check" if x.doubt else share_missing(x, known)[0]] += x.to_post
    what = next((k for k in ("check", "GR", "PA", "PO") if k in owed), None)
    if what is None or i.stage not in MISSING:
        return None
    return Waiting(
        invoice_id=i.id,
        missing=what,
        why="GR to Check" if what == "check" else "",
        amount=owed[what],
        currency=i.currency,
        days=i.days,
    )


def parts(
    invoices: list[Invoice], shared: Iterable[SharedInvoice], pos: Iterable[PurchaseOrder]
) -> tuple[list[Part], int]:
    """Every invoice by the person it is about, a shared one by the owners of its lines; and how
    many open ones have nobody to put them on. Credit memos are left out."""
    # here, not at the top: reminders needs duplicates, which needs this module
    from ap.reminders import NO_OWNER, _several

    known = Snapshot.model_construct(pos=list(pos))
    by_id = {s.invoice_id: s for s in shared}
    out, unnamed = [], 0
    for i in invoices:
        if i.amount < 0:
            continue
        owners: dict[str, list[Share]] = defaultdict(list)
        # its vendor is one thing to ask one person: no part of it is asked for yet
        split = i.id in by_id and i.stage != "vendor_setup"
        for x in by_id[i.id].shares if split else []:
            if x.person != NO_OWNER and (name := person_name(x.person)):
                owners[name.casefold()].append(x)
        for mine in owners.values():
            name = person_name(mine[0].person)
            out.append(Part(i, name, tuple(mine), _share_waits(i, mine, known)))
        if owners:
            continue
        name = "" if _several(i.requestor) else person_name(i.requestor)
        if name:
            out.append(Part(i, name, waiting=_missing(i)))
        elif i.stage in OPEN_STAGES:
            unnamed += 1
    return out, unnamed


def _person(name: str, rows: list[Part], since: date, facts: Facts) -> PersonMetrics:
    recent = [p for p in rows if (d := _arrived(p.invoice)) and d >= since]
    whole = [p.invoice for p in recent if not p.shares and needs_po(p.invoice)]
    first = [x for i in whole if (x := facts.seen.po_first(i)) is not None]
    waiting = sorted((p.waiting for p in rows if p.waiting), key=lambda w: -(w.days or 0))
    no_po = [w for w in waiting if w.missing == "PO"]
    no_gr = [w for w in waiting if w.missing == "GR"]
    early = [i for i in whole if not lacks_po(i) and facts.seen.came_early(i)]
    early.sort(key=lambda i: _arrived(i) or since, reverse=True)
    return PersonMetrics(
        name=name,
        invoices=len({p.invoice.id for p in recent}),
        po_first=PoFirst(yes=sum(first), of=len(first)),
        to_po=typical(facts.po_days(i) for i in whole),
        to_gr=typical(facts.gr_days(p) for p in recent),
        to_record=typical(
            _between(_arrived(i), i.date_recorded)
            for i in {p.invoice.id: p.invoice for p in recent}.values()
        ),
        no_po=len(no_po),
        no_po_amounts=amounts(no_po),
        no_gr=len(no_gr),
        no_gr_amounts=amounts(no_gr),
        oldest_days=_oldest(w for w in waiting if w.missing != "check"),
        waiting=waiting,
        early=[EarlyInvoice(invoice_id=i.id, days=facts.until_po(i)) for i in early],
    )


def _attention(p: PersonMetrics) -> tuple:
    """Most invoices without a PO now, then most missing a GR, then the oldest one waiting."""
    return (-p.no_po, -p.no_gr, -(p.oldest_days or 0), -p.invoices, p.name.casefold())


def _people(rows: list[Part], since: date, facts: Facts) -> list[PersonMetrics]:
    shown: dict[str, str] = {}
    groups: dict[str, list[Part]] = defaultdict(list)
    for p in rows:
        groups[shown.setdefault(p.name.casefold(), p.name)].append(p)
    found = [_person(name, mine, since, facts) for name, mine in groups.items()]
    return sorted((p for p in found if p.invoices or p.waiting), key=_attention)


def _vendors(invoices: list[Invoice], since: date, facts: Facts) -> list[VendorMetrics]:
    out = []
    for name, rows in _group((i for i in invoices if i.amount >= 0), lambda i: i.vendor).items():
        recent = [i for i in rows if (d := _arrived(i)) and d >= since]
        still = open_invoices(rows)
        if not recent and not still:
            continue
        out.append(
            VendorMetrics(
                name=name,
                invoices=len(recent),
                early=sum(
                    needs_po(i) and (had_order(i) == "no" or facts.seen.came_early(i))
                    for i in recent
                ),
                open=len(still),
                open_amounts=amounts(still),
                no_po=sum(had_order(i) == "no" for i in still),
                oldest_days=_oldest(still),
            )
        )
    return sorted(out, key=lambda v: (-v.early, -v.open, -v.invoices, v.name.casefold()))


def _steps(invoices: list[Invoice], since: date, facts: Facts) -> list[DayStep]:
    rows = [i for i in invoices if i.amount >= 0 and (d := _arrived(i)) and d >= since]
    steps = {
        "po": (facts.po_days(i) for i in rows if needs_po(i)),
        "gr": (facts.gr_days(Part(i, "")) for i in rows),
        "gr_record": (_between(facts.gr_day(i), i.date_recorded) for i in rows),
        "record": (_between(_arrived(i), i.date_recorded) for i in rows),
        "pay": (_between(i.date_recorded, i.payment_date) for i in rows),
    }
    return [DayStep(key=key, typical=typical(days)) for key, days in steps.items()]


def _year_ago(today: date) -> date:
    leap = today.month == 2 and today.day == 29
    return today.replace(year=today.year - 1, day=28 if leap else today.day) + timedelta(days=1)


def _periods(invoices: list[Invoice], rows: list[Part], today: date, facts: Facts) -> list[Period]:
    three = date.fromisoformat(f"{last_months(today, 3)[0]}-01")
    return [
        Period(
            key=key,
            label=label,
            since=since,
            people=_people(rows, since, facts),
            everyone=_person("Everyone", rows, since, facts).model_copy(
                update={"waiting": [], "early": []}
            ),
            vendors=_vendors(invoices, since, facts),
            steps=_steps(invoices, since, facts),
        )
        for key, label, since in (
            ("12", "Last 12 Months", _year_ago(today)),
            ("year", "This Year", date(today.year, 1, 1)),
            ("3", "Last 3 Months", three),
        )
    ]


def make_metrics(
    invoices: list[Invoice],
    today: date,
    days: Iterable[Any] = (),
    seen: Watched | None = None,
    posted: dict[str, Posted] | None = None,
    shared: Iterable[SharedInvoice] = (),
    pos: Iterable[PurchaseOrder] = (),
) -> Metrics:
    counted = [i for i in invoices if i.stage != "na"]
    still_open = open_invoices(counted)
    facts = Facts(today, (seen or Watched()).about(invoices), posted or {})
    rows, unnamed = parts(counted, shared, pos)
    return Metrics(
        watched_since=facts.seen.start,
        periods=_periods(counted, rows, today, facts),
        unnamed=unnamed,
        stages=[_stage(s, [i for i in still_open if i.stage == s]) for s in OPEN_STAGES],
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
