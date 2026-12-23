"""A PO month by month: what was invoiced in each, and about how many more months it covers.

SAP's exports name no service month. A month here is the month of the invoice's date (the day it was
received when that is blank), so a bill for October that is dated November 1 stands in November.
Nothing here decides a match: it only shows what the engine and the tracker already say.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from datetime import date
from statistics import median

from ap.engine.util import tolerance
from ap.model import Invoice, PoMonth, PoMonths, PurchaseOrder

RECENT = 6  # how many of its last months tell what a usual one is
ENOUGH = 3  # fewer months than this prove no rhythm
SHOWN = 12


def _index(month: str) -> int:
    return int(month[:4]) * 12 + int(month[5:7]) - 1


def _name(index: int) -> str:
    return f"{index // 12}-{index % 12 + 1:02d}"


def _part(p: PurchaseOrder, i: Invoice, waiting: dict[str, float]) -> float | None:
    """What of this invoice is on this PO. None: it is on several and nothing says how much."""
    if i.id in waiting:
        return waiting[i.id]
    if len(i.po_numbers) == 1:
        return i.net
    grs = [g.amount for g in p.grs if g.counts_for == i.id]
    return round(sum(grs), 2) if grs else None


def _state(rows: list[Invoice]) -> str:
    still = [i for i in rows if i.stage not in ("to_pay", "paid", "na")]
    if not rows:
        return "none"
    if not still:
        return "recorded"
    return "ready" if all(i.stage == "ready" for i in still) else "waiting"


def by_month(p: PurchaseOrder, invoices: Iterable[Invoice], today: date) -> PoMonths | None:
    """None when there is nothing to show by month: one month only, or two currencies."""
    waiting = {q.invoice_id: q.amount for q in p.queue}
    on_it = [i for i in invoices if p.number in i.po_numbers or i.id in waiting]
    if any(i.currency != p.currency for i in on_it):
        return None
    rows: dict[int, list[Invoice]] = defaultdict(list)
    for i in on_it:
        day = i.invoice_date or i.received
        if day and day <= today:  # a date still to come is a typing slip
            rows[day.year * 12 + day.month - 1].append(i)
    active = sorted(m for m, found in rows.items() if any(i.net > 0 for i in found))
    if len(active) < 2:
        return None

    out, sums = [], {}
    for m in range(max(active[0], active[-1] - SHOWN + 1), active[-1] + 1):
        found = rows.get(m, [])
        amounts = [_part(p, i, waiting) for i in found]
        sums[m] = None if None in amounts else round(sum(a or 0 for a in amounts), 2)
        out.append(
            PoMonth(
                month=_name(m),
                amount=sums[m],
                state=_state(found),
                invoice_ids=[i.id for i in found],
            )
        )
    usual = _usual(active, sums, today)
    if usual is None:
        # without a rhythm a month with no invoice means nothing
        return PoMonths(months=out)
    covers = 0
    if p.left_after > 0 and p.lane != "closed_wbs":
        covers = int((p.left_after + tolerance(usual)) // usual)
    return PoMonths(months=out, usual=usual, covers=covers, last=_name(active[-1] + covers))


def _usual(active: list[int], sums: dict[int, float | None], today: date) -> float | None:
    """A usual month's amount, when this PO is billed about every month for about the same."""
    recent = [m for m in active if m in sums][-RECENT:]
    known = [a for m in recent if (a := sums[m]) is not None and a > 0]
    if len(known) < ENOUGH or len(known) < len(recent) - 1:
        return None
    gaps = recent[-1] - recent[0] + 1 - len(recent)
    now = today.year * 12 + today.month - 1
    if gaps > 1 or now - recent[-1] > 2:
        return None
    usual = round(float(median(known)), 2)
    odd = sum(not usual / 2 <= a <= usual * 1.5 for a in known)
    return usual if odd <= 1 else None
