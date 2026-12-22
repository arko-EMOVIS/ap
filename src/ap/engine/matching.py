"""One run: finds each open invoice's POs, shares out their GR and value, and decides."""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from dataclasses import dataclass, field

from .candidates import Candidate, gr_suggestions
from .claims import NO_MATCH, gr_claims, is_monthly
from .context import Context, Item, Note, Split
from .decisions import Decision, decide
from .shared import split_cloud_invoices, split_from_sheet
from .util import CENT, as_date, cell_text, fmt, is_po, is_pr, money, tolerance, unique

WAITING = ("Pending", "Ready to Record")


@dataclass
class Match:
    ctx: Context
    items: dict[int, Item]
    decisions: list[Decision]
    gr_sugs: dict[int, list[Candidate]] = field(default_factory=dict)


def _use_pdf_split(ctx: Context, item: Item, lines: list[tuple[str, float, str]]) -> None:
    """The invoice prints an amount per PR or PO: use that instead of the tracker's cell."""
    shares: dict[str, float] = defaultdict(float)
    no_po, pos = 0.0, []
    for ref, amount, _ in lines:
        q = ctx.pr.get(ref) if is_pr(ref) else None
        if is_po(ref) or (q and len(q["pos"]) == 1 and not q["unconverted"]):
            po = ref if is_po(ref) else q["pos"][0]
            shares[po] = round(shares[po] + amount, 2)
            pos.append(po)
            if po != ref:
                item.notes.append(
                    Note(
                        "split",
                        f"The invoice line for PR {ref} ({fmt(amount)}) is now on PO {po}.",
                        po=po,
                    )
                )
        else:
            no_po = round(no_po + amount, 2)
            if is_pr(ref):
                item.prs.append((ref, q))
            else:
                item.notes.append(
                    Note(
                        "split",
                        f"The invoice line for {ref} ({fmt(amount)}) is not on a PR or PO number.",
                    )
                )
    pos = unique(pos)
    from_prs = {po for _, q in item.prs if q for po in q["pos"]}
    more = [x for x in pos if x not in item.pos]
    fewer = [x for x in item.pos if x not in pos and x not in from_prs]
    if more or fewer:
        said = [f"The invoice names PO {', '.join(more)}, the tracker does not."] if more else []
        if fewer:
            said.append(f"The tracker names PO {', '.join(fewer)}, the invoice does not.")
        item.notes.append(Note("split_differs", " ".join(said)))
    added = round(sum(a for _, a, _ in lines), 2)
    amount = money(item.row.get("Amount"))
    if abs(added - amount) > CENT and abs(added - item.row["_net"]) > CENT:
        item.notes.append(
            Note(
                "split_sum",
                f"The amounts per PO add up to {fmt(added)}, but the invoice is {fmt(amount)}.",
            )
        )
    item.pos = pos
    item.split = Split(dict(shares), no_po, "pdf")


def _resolve(ctx: Context, r: dict) -> Item:
    """The row's POs, from its cell or through its PRs."""
    cell = r["_cell"]
    item = Item(row=r, pos=list(cell.pos))
    for num in cell.prs:
        q = ctx.pr.get(num)
        item.prs.append((num, q))
        item.pos += [po for po in (q["pos"] if q else []) if po not in item.pos]
    item.typos = {bad: ctx.near_po_numbers(bad, r) for bad in cell.malformed}
    lines = ctx.splits.get(item.number, [])
    if lines and not any(not v or v == cell_text(r.get("Vendor ID")) for _, _, v in lines):
        lines = []  # read for another vendor's invoice with the same number
    if len(lines) > 1 and all(a is not None for _, a, _ in lines):
        _use_pdf_split(ctx, item, lines)
    elif lines:
        item.pdf_refs = [ref for ref, _, _ in lines]
    elif len(item.pos) > 1 and ctx.is_cloud(r):
        item.split = split_from_sheet(
            ctx.tracker.cloud, cell_text(r.get("Invoice #")), money(r.get("Amount"))
        )
    return item


def _take_recorded_since(ctx: Context, item: Item) -> None:
    """Recorded after the exports were made: SAP's list still shows its GR as unused, so take it
    off the PO as SAP has by now."""
    if item.netted_with is not None:
        return  # already deducted inside its invoice's split
    if item.split:
        shares = dict(item.split.shares)
    else:
        shares, need = {}, item.row["_net"]
        for po in [x for x in item.pos if x in ctx.po]:
            p = ctx.po[po]
            take = need if po == item.pos[-1] else min(need, max(p["D"] - p["I"], 0))
            shares[po] = round(take, 2)
            need = round(need - take, 2)
            if abs(need) <= CENT:
                break
    for po, amount in shares.items():
        p = ctx.po.get(po)
        if p and abs(amount) > CENT:
            p["I"] = round(p["I"] + amount, 2)
            p["open_gr"] = round(max(p["open_gr"] - amount, 0), 2)
            p["left"] = round(p["left"] - amount, 2)
    ctx.recorded_since.append(f"{cell_text(item.row.get('Vendor Name'))} {item.number}".strip())


def _net_credits(items: dict[int, Item]) -> tuple[dict[str, float], dict[str, float]]:
    """A credit memo on a PO that also has the vendor's invoices is recorded with them: the GR
    only has to cover the net. Returns the credit and the invoices' total, by PO."""
    credit: dict[str, float] = defaultdict(float)
    gross: dict[str, float] = {}
    for number, item in items.items():
        r = item.row
        if r["_net"] >= 0 or len(item.pos) != 1:
            continue
        vid = cell_text(r.get("Vendor ID"))
        mates = [
            v
            for k, v in items.items()
            if k != number
            and v.row["_net"] > 0
            and v.pos == item.pos
            and cell_text(v.row.get("Vendor ID")) == vid
        ]
        if mates:
            oldest = min(mates, key=lambda v: as_date(v.row.get("Invoice Date")) or dt.date.max)
            item.netted_with = oldest.row
            for m in mates:
                m.credit_mates.append(r)
            po = item.pos[0]
            credit[po] += -r["_net"]
            gross[po] = round(sum(m.row["_net"] for m in mates), 2)
    return dict(credit), gross


def _order(item: Item):
    """Ready to Record first (a person already matched it), then the oldest invoice."""
    r = item.row
    return (
        r["_status"] != "Ready to Record",
        as_date(r.get("Invoice Date")) or dt.date.max,
        as_date(r.get("Date Received")) or dt.date.max,
        cell_text(r.get("Invoice #")),
    )


def _share_out(ctx: Context, items: dict[int, Item]) -> None:
    """Gives each invoice its GR and value, PO by PO."""
    credit, gross = _net_credits(items)
    ctx.credit_on_po = credit

    on_po: dict[str, list[dict]] = defaultdict(list)
    for item in items.values():
        if len(item.pos) == 1 and item.pos[0] in ctx.po and item.row["_net"] > 0 and not item.split:
            on_po[item.pos[0]].append(item.row)
    claims: dict[tuple[int, str], float] = {}
    notes: dict[tuple[int, str], tuple[str, str]] = {}
    for po, rows in on_po.items():
        ctx.monthly[po] = is_monthly(ctx, po, rows)
        if not ctx.monthly[po]:
            ready = [r for r in rows if r["_status"] == "Ready to Record"]
            waiting = [r for r in rows if r["_status"] != "Ready to Record"]
            got, said = gr_claims(ctx, po, ready, waiting)
            claims |= {(k, po): v for k, v in got.items()}
            notes |= {(k, po): v for k, v in said.items()}

    gr_left = {k: p["open_gr"] for k, p in ctx.po.items()}
    val_left = {k: p["left"] for k, p in ctx.po.items()}
    over_left = {k: p["over_inv"] for k, p in ctx.po.items()}
    for po, amount in credit.items():
        if po not in gr_left:
            continue
        tol = tolerance(max(gross[po] - amount, 0))  # one tolerance for the whole batch
        val_left[po] = round(val_left[po] + amount + tol, 2)
        if gr_left[po] > tolerance(amount):  # only when something was received
            gr_left[po] = round(gr_left[po] + amount + tol, 2)

    queue: dict[str, list[tuple[int, float]]] = defaultdict(list)
    for item in sorted(items.values(), key=_order):
        r, net = item.row, item.row["_net"]
        row = r["_row"]
        known = [po for po in item.pos if po in ctx.po]
        if not known or item.netted_with:
            continue
        if net < 0:  # a credit memo needs a GR reversal: SAP invoiced more than was received
            po = known[0]
            take = min(-net, max(over_left[po], 0))
            over_left[po] = round(over_left[po] - take, 2)
            item.alloc[po] = {"need": -net, "room": round(take, 2), "credit": True}
            queue[po].append((row, net))
            continue
        if item.split:
            shares = item.split.shares
        elif len(known) == 1:
            shares = {known[0]: net}
        else:  # no split known: judge on what the POs have together, in the order listed
            item.pool = {
                "gr": round(sum(max(gr_left[po], 0) for po in known), 2),
                "value": round(sum(max(val_left[po], 0) for po in known), 2),
                "per_po": {po: (max(gr_left[po], 0), max(val_left[po], 0)) for po in known},
            }
            gr_need = val_need = net
            for po in known:
                g = min(gr_need, max(gr_left[po], 0))
                v = min(val_need, max(val_left[po], 0))
                gr_left[po], val_left[po] = round(gr_left[po] - g, 2), round(val_left[po] - v, 2)
                gr_need, val_need = round(gr_need - g, 2), round(val_need - v, 2)
                item.alloc[po] = {"need": round(v, 2), "gr": round(g, 2), "credit": False}
                queue[po].append((row, round(v, 2)))
            if val_need > CENT:
                val_left[known[-1]] = round(val_left[known[-1]] - val_need, 2)
            continue
        for po, need in shares.items():
            if po not in ctx.po:
                continue
            gr_here, val_here = max(gr_left[po], 0), max(val_left[po], 0)
            if (row, po) in claims and r["_status"] != "Ready to Record":
                gr_here = min(claims[(row, po)], gr_here)
            if (row, po) in notes:
                kind, text = notes[(row, po)]
                item.notes.append(Note(kind, text, po=po))
                item.unmatched_gr |= kind == NO_MATCH
            item.alloc[po] = {
                "need": round(need, 2),
                "gr_before": gr_here,
                "val_before": val_here,
                "gr": round(min(need, gr_here), 2),
                "credit": False,
            }
            gr_left[po] = round(gr_left[po] - min(need, gr_here), 2)
            val_left[po] = round(val_left[po] - need, 2)
            queue[po].append((row, need))
    ctx.gr_left, ctx.val_left, ctx.queue = gr_left, val_left, dict(queue)


def match(ctx: Context) -> Match:
    dates = [d for d in ctx.ex.file_dates.values() if d]
    exports_day = max(dates) if dates else ctx.today
    items: dict[int, Item] = {}
    late = set()
    for r in ctx.tracker.rows:
        if not r["_ours"]:
            continue
        recorded = as_date(r.get("Date Recorded"))
        is_late = r["_status"] == "Recorded" and recorded is not None and recorded >= exports_day
        if r["_status"] in WAITING or is_late:
            items[r["_row"]] = _resolve(ctx, r)
            if is_late:
                late.add(r["_row"])
    split_cloud_invoices(ctx, items)
    for row in sorted(late):
        _take_recorded_since(ctx, items.pop(row))

    _share_out(ctx, items)
    owned: dict[str, list[tuple[str, float]]] = defaultdict(list)
    for item in items.values():
        cell = item.row["_cell"]
        for ref in cell.pos + cell.prs:
            owned[ref].append((item.number, item.row["_net"]))
    ctx.owned = dict(owned)

    decisions = [decide(ctx, item) for item in items.values()]
    sugs = {}
    for d in decisions:
        if d.status == "Pending" and d.gr != "Yes" and d.net > 0:
            sugs[d.row] = gr_suggestions(ctx, d.item.row, d.pos, d.net, d.flags)
    return Match(ctx, items, decisions, sugs)
