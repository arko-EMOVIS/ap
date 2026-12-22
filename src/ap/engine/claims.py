"""Which waiting invoice an unused GR belongs to.

On monthly services a GR for one month may pay another month's invoice, so the oldest invoice
takes it. Any other GR belongs to one delivery: it counts only for the invoice it names or equals.
"""

from __future__ import annotations

import datetime as dt
import re
from collections import defaultdict

from .context import Context
from .util import CENT, as_date, cell_text, fmt, fmt_date, money, norm_ref, tolerance

_MONTHLY = re.compile(
    r"\b(month|monthly|rent|lease|hosting|licen[cs]e|subscription|maintenance|support|"
    r"aws|cloud|retainer|recurring|annual|consult)",
    re.I,
)
_PERIOD = re.compile(r"\d{1,2}/\d{1,2}/\d{2,4}\s*(to|-|–)\s*\d{1,2}/\d{1,2}/\d{2,4}|\bWE\s+\d")

# a claim's kind says how sure the match is
REFERENCE, EQUAL, BATCH, ONLY_ONE, NO_MATCH = (
    "claim_reference",
    "claim_equal",
    "claim_batch",
    "claim_only_one",
    "claim_no_match",
)


def is_monthly(ctx: Context, po: str, rows: list[dict]) -> bool:
    """The PO's text or an invoice's description says so, the description has a service period, or
    the PO has three or more recorded invoices within 15% of each other."""
    if _MONTHLY.search(ctx.po[po]["texts"]):
        return True
    said = [cell_text(r.get("Description")) for r in rows]
    if any(_PERIOD.search(t) or _MONTHLY.search(t) for t in said):
        return True
    amounts = sorted(money(r.get("Amount")) for r in ctx.tracker.recorded_on.get(po, []))
    return len(amounts) >= 3 and amounts[0] > 0 and amounts[-1] <= amounts[0] * 1.15


def gr_claims(ctx: Context, po: str, ready: list[dict], waiting: list[dict]):
    """For a PO that is not monthly: {row: amount} and {row: (kind, sentence)}."""
    p = ctx.po[po]
    cur = p["currency"]
    claims: dict[int, float] = {}
    notes: dict[int, tuple[str, str]] = {}
    pool = round(p["open_gr"] - sum(max(r["_net"], 0) for r in ready), 2)
    if pool <= CENT or not waiting:
        return claims, notes
    left = list(waiting)

    # 1. a GR whose reference names the invoice
    on_po = [(norm, x) for _, norm, x in ctx.ex.references if x.po == po]
    for r in waiting:
        inv = norm_ref(r.get("Invoice #"))
        hit = [x.amount for norm, x in on_po if inv in norm] if len(inv) >= 4 else []
        if hit:
            amount = round(min(sum(hit), pool), 2)
            claims[r["_row"]] = amount
            pool = round(pool - amount, 2)
            left.remove(r)
            notes[r["_row"]] = (REFERENCE, f"A GR on PO {po} names this invoice.")

    # 2. all the unused GR, or one day's GR, equals one invoice
    if pool > CENT and left:
        exact = [r for r in left if abs(r["_net"] - pool) <= tolerance(r["_net"])]
        if len(exact) == 1:
            r = exact[0]
            claims[r["_row"]] = pool
            notes[r["_row"]] = (EQUAL, f"The unused GR on PO {po} equals this invoice.")
            left.remove(r)
            pool = 0.0
        else:
            days: dict[dt.date | None, float] = defaultdict(float)
            for x in p["receipts"]:
                days[x.date] += x.amount
            for r in sorted(left, key=lambda r: as_date(r.get("Invoice Date")) or dt.date.max):
                net = r["_net"]
                same = [
                    d
                    for d, a in days.items()
                    if abs(a - net) <= tolerance(net) and a <= pool + CENT
                ]
                if same:
                    amount = round(days.pop(same[-1]), 2)
                    claims[r["_row"]] = amount
                    pool = round(pool - amount, 2)
                    left.remove(r)
                    text = f"The GR posted {fmt_date(same[-1])} on PO {po} equals this invoice."
                    notes[r["_row"]] = (EQUAL, text)

    # 3. one GR for every invoice still waiting on the PO
    if pool > CENT and len(left) > 1:
        gross = round(sum(max(r["_net"], 0) for r in left), 2)
        net_all = round(sum(r["_net"] for r in left) - ctx.credit_on_po.get(po, 0), 2)
        if net_all - tolerance(net_all) <= pool <= gross + tolerance(gross):
            text = f"One GR of {fmt(pool, cur)} on PO {po} covers all {len(left)} invoices waiting."
            if net_all < gross and pool > net_all + tolerance(net_all):
                text += (
                    f" It is {fmt(pool - net_all, cur)} more than the invoices less the credit "
                    "memo, so part of the GR may need cancelling."
                )
            for r in left:
                claims[r["_row"]] = max(r["_net"], 0)
                notes[r["_row"]] = (BATCH, text)
            return claims, notes

    # 4. one invoice left waiting: probably its GR, for a person to confirm
    if pool > CENT and len(left) == 1:
        only, credit = left[0], ctx.credit_on_po.get(po, 0)
        due = round(only["_net"] - credit, 2)
        if credit > CENT and abs(due - pool) <= tolerance(due):  # the GR covers the net
            claims[only["_row"]] = only["_net"]
            text = f"The unused GR on PO {po} equals this invoice less its credit memo."
            notes[only["_row"]] = (EQUAL, text)
            return claims, notes
        claims[only["_row"]] = pool
        text = (
            f"PO {po} has {fmt(pool, cur)} of unused GR, which is not this invoice's amount. "
            "This is the only invoice waiting on the PO: check that the GR is for it."
        )
        notes[only["_row"]] = (ONLY_ONE, text)
    elif pool > CENT:
        text = (
            f"PO {po} has {fmt(pool, cur)} of unused GR that matches none of the {len(left)} "
            "invoices waiting on it. Check which one it is for."
        )
        for r in left:
            claims[r["_row"]] = 0.0
            notes[r["_row"]] = (NO_MATCH, text)
    else:  # every GR has its invoice, so an older one waiting on the PO does not take it
        for r in left:
            claims[r["_row"]] = 0.0
    return claims, notes
