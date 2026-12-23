"""A PO month by month: what was invoiced in each, and about how many more months it covers.

SAP's exports name no service month. A month here is the month of the invoice's date (the day it was
received when that is blank), so a bill for October that is dated November 1 stands in November.
Nothing here decides a match: it only shows what the engine and the tracker already say.

How many months are left is only said when all of it is clear, since it misleads easily: see
``_usual`` and ``_clear``.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from datetime import date
from statistics import median

from ap.engine.util import tolerance
from ap.model import Invoice, PoMonth, PoMonths, PurchaseOrder, PurchaseRequest

RECENT = 6  # how many of its last months tell what a usual one is
ENOUGH = 3  # fewer months than this prove no rhythm
SHOWN = 12
NEAR = 0.2  # a usual month is within this of the median
DONE = ("to_pay", "paid")


def _index(month: date) -> int:
    return month.year * 12 + month.month - 1


def _name(index: int) -> str:
    return f"{index // 12}-{index % 12 + 1:02d}"


def _day(i: Invoice) -> date | None:
    return i.invoice_date or i.received


def _once(rows: list[Invoice], waiting: dict[str, float]) -> list[Invoice]:
    """The same invoice entered twice counts once: the row that the engine took off the PO."""
    out: dict[tuple[str, str], Invoice] = {}
    for i in rows:
        key = (i.vendor_id or i.vendor.casefold(), i.number.strip().casefold() or i.id)
        if key not in out or (i.id in waiting and out[key].id not in waiting):
            out[key] = i
    return list(out.values())


def _gr_parts(p: PurchaseOrder, rows: list[Invoice], waiting: dict[str, float]) -> dict[str, float]:
    """What the recorded invoices on several POs took from this one, by their GRs. Nothing
    when a GR here is not known to be for an invoice, or one of them has none: then a sum may be
    only a part."""
    shared = [i.id for i in rows if len(i.po_numbers) > 1 and i.id not in waiting]
    loose = any(not g.counts_for and g.counts_label != "Reversed" for g in p.grs)
    sums = {k: round(sum(g.amount for g in p.grs if g.counts_for == k), 2) for k in shared}
    return {} if loose or any(v <= 0 for v in sums.values()) else sums


def _state(rows: list[Invoice]) -> str:
    still = [i for i in rows if i.stage not in DONE]
    if not rows:
        return "none"
    if not still:
        return "recorded"
    return "ready" if all(i.stage == "ready" for i in still) else "waiting"


def by_month(
    p: PurchaseOrder, invoices: Iterable[Invoice], today: date, prs: Iterable[PurchaseRequest] = ()
) -> PoMonths | None:
    """None when there is nothing sure to show by month: one month only, two currencies, or an
    invoice whose date is missing or cannot be right."""
    waiting = {q.invoice_id: q.amount for q in p.queue}
    names = {p.number} | {r.number for r in prs if r.po == p.number}
    on_it = [
        i
        for i in invoices
        if i.stage != "na" and (i.id in waiting or not names.isdisjoint(i.po_numbers))
    ]
    on_it = _once(on_it, waiting)
    now = _index(today)
    days = [_day(i) for i in on_it]
    # one month ahead is a bill in advance; later than that is a typing slip
    if any(d is None or _index(d) > now + 1 for d in days):
        return None
    if any(i.currency != p.currency for i in on_it):
        return None
    rows: dict[int, list[Invoice]] = defaultdict(list)
    for i, d in zip(on_it, days, strict=True):
        rows[_index(d)].append(i)
    active = sorted(m for m, found in rows.items() if any(i.net > 0 for i in found))
    if len(active) < 2:
        return None

    parts = _gr_parts(p, on_it, waiting)

    def part(i: Invoice) -> float | None:
        if i.id in waiting:
            return waiting[i.id]
        return i.net if len(i.po_numbers) == 1 else parts.get(i.id)

    out, sums, end = [], {}, max(rows)
    for m in range(max(active[0], end - SHOWN + 1), end + 1):
        found = rows.get(m, [])
        amounts = [part(i) for i in found]
        sums[m] = None if None in amounts else round(sum(a or 0 for a in amounts), 2)
        out.append(
            PoMonth(
                month=_name(m),
                amount=sums[m],
                state=_state(found),
                invoice_ids=[i.id for i in found],
            )
        )
    recent = [m for m in active if m in sums][-RECENT:]
    usual = _usual(recent, sums, now) if end == active[-1] else None
    if usual is None or not _clear(p, on_it, waiting):
        return PoMonths(months=out)
    # several bills a month: nobody knows if the newest month has them all
    if end >= now and any(sum(i.net > 0 for i in rows[m]) > 1 for m in recent):
        return PoMonths(months=out)
    covers = int((p.left_after + tolerance(usual)) // usual)
    # a month in between without an invoice: its bill may still come, and takes one of them
    if covers and recent[-1] - recent[0] + 1 > len(recent):
        return PoMonths(months=out)
    return PoMonths(months=out, usual=usual, covers=covers, last=_name(end + covers))


def _clear(p: PurchaseOrder, on_it: list[Invoice], waiting: dict[str, float]) -> bool:
    """What is left on the PO is known and can be used: every invoice still open is taken off it,
    and all of them fit."""
    if not p.usable or p.lane == "closed_wbs" or p.left_after < 0:
        return False
    if not all(q.fits for q in p.queue):
        return False
    return all(i.id in waiting for i in on_it if i.stage not in DONE and i.net >= 0)


def _usual(recent: list[int], sums: dict[int, float | None], now: int) -> float | None:
    """A usual month's amount, when this PO is billed about every month for about the same. The
    newest month has to be a usual one: else the price changed, or more bills are to come."""
    known = [a for m in recent if (a := sums[m]) is not None and a > 0]
    if len(known) < ENOUGH or len(known) < len(recent) - 1:
        return None
    if recent[-1] - recent[0] + 1 - len(recent) > 1 or now - recent[-1] > 1:
        return None
    middle, newest = float(median(known)), sums[recent[-1]] or 0

    def near(a: float) -> bool:
        return abs(a - middle) <= NEAR * middle

    if not near(newest) or sum(not near(a) for a in known) > 1:
        return None
    return round(max(middle, newest), 2)
