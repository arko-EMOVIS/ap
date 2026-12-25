"""One run: finds each open invoice's POs, shares out their GR and value, and decides."""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from dataclasses import dataclass, field, replace

from .candidates import Candidate, gr_suggestions
from .claims import (
    LEFT,
    MISFIT,
    MISTYPED,
    NO_COMPANY,
    NO_STATUS,
    TAKEN,
    UNKNOWN,
    UNSURE,
    Memo,
    Piece,
    Taker,
    is_monthly,
    share_out,
)
from .context import Context, Item, Note, Split
from .decisions import Decision, decide
from .lines import give_lines
from .notation import update_key
from .references import is_credit_for, is_placeholder, names, names_another, plain
from .shared import shared_period, split_cloud_invoices, split_from_sheet
from .util import (
    CENT,
    as_date,
    cell_text,
    fmt,
    is_po,
    is_pr,
    may_be_credit,
    money,
    no_amount,
    norm_words,
    odd_status,
    tolerance,
    total,
    unique,
    usage_month,
)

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
    before, item.pos = item.pos, unique(pos)
    item.split = Split(dict(shares), no_po, "pdf")
    given = give_lines(ctx, item, shared_period(item))
    pos, by = item.pos, "invoice, with the lines you gave away," if given else "invoice"
    from_prs = {po for _, q in item.prs if q for po in q["pos"]}
    more = [x for x in pos if x not in before]
    fewer = [x for x in before if x not in pos and x not in from_prs]
    if more or fewer:
        said = [f"The {by} names PO {', '.join(more)}, the tracker does not."] if more else []
        if fewer:
            said.append(f"The tracker names PO {', '.join(fewer)}, the {by} does not.")
        item.notes.append(Note("split_differs", " ".join(said)))


def _resolve(ctx: Context, r: dict) -> Item:
    """The row's POs, from its cell or through its PRs."""
    cell = r["_cell"]
    item = Item(row=r, pos=list(cell.pos))
    for num in cell.prs:
        q = ctx.pr.get(num)
        item.prs.append((num, q))
        item.pos += [po for po in (q["pos"] if q else []) if po not in item.pos]
    for bad in cell.malformed:
        near = ctx.near_po_numbers(bad, r)
        item.typos[bad] = [x for x in near if ctx.feedback.get((item.number, x)) is not False]
    for fixes in item.typos.values():  # the nearest real PO stands in, in the queue like any other
        if fixes and fixes[0] not in item.pos:
            item.pos.append(fixes[0])
            same = str(ctx.po[fixes[0]]["supplier"]) == cell_text(r.get("Vendor ID"))
            item.typo_guess |= not same or len(fixes) > 1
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
        if item.number not in ctx.cloud_docs:  # else its own accounts say whose each part is
            give_lines(ctx, item, shared_period(item))
    return item


def _give_back(p: dict, amount: float) -> float:
    """What is left of the PO with this credit. The part that SAP has invoiced above the PO's value
    comes first."""
    take = min(amount, p["over_value"])
    p["over_value"] = round(p["over_value"] - take, 2)
    return round(p["left"] + amount - take, 2)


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
            p["left"] = round(p["left"] - amount, 2) if amount > 0 else _give_back(p, -amount)
            if amount < 0:
                ctx.late_memos[po] = round(ctx.late_memos.get(po, 0.0) - amount, 2)
            if amount > 0:  # what a credit memo leaves is waiting for its reversal
                p["open_gr"] = round(max(p["open_gr"] - amount, 0), 2)
                ctx.late.setdefault(po, []).append((item.number, amount))
    if item.split:
        _may_have_used(ctx, item)
    ctx.recorded_since.append(f"{cell_text(item.row.get('Vendor Name'))} {item.number}".strip())


def _may_have_used(ctx: Context, item: Item) -> None:
    """The POs that an invoice recorded since the exports may have used as well: those its given
    lines may be on, one that its cell has and its split does not (as after an Undo), and for a
    cloud account with no PO each of them. Nothing when the GRs that name it prove its split."""
    may, split = dict(item.may_use), item.split
    shares, cell = split.shares, item.row["_cell"].pos
    loose = max(split.no_po, 0) if split.source != "pdf" else 0.0
    more = [po for po in cell if po not in shares and po not in may]
    if more or loose > CENT:  # any of its lines may have been there
        may = {po: 0.0 for po in shares} | may
        may |= {po: total(max(a, 0) for a in shares.values()) for po in more}
        may = {po: round(a + loose, 2) for po, a in may.items()}
    if loose <= CENT and _proven(ctx, item, unique([*shares, *cell, *may])):
        return
    for po, amount in may.items():
        ctx.may_late.setdefault(po, []).append((item.number, max(amount, 0)))


def _proven(ctx: Context, item: Item, pos: list[str]) -> bool:
    """The GRs that name the invoice, and no other, are its split to the cent."""
    for po in pos:
        mine = [x for x in ctx.ex.receipts.get(po, []) if names(x.reference, item.number)]
        if any(names_another(x.reference, item.number) for x in mine):
            return False
        if abs(total(x.amount for x in mine) - item.split.shares.get(po, 0.0)) >= CENT:
            return False
    return True


def _doubt(ctx: Context, takers: list[Taker]) -> None:
    """On a PO whose GR a recorded invoice may have used, only a GR that names an invoice is sure,
    and only while there is enough other GR for the recorded one: with another split of that one,
    the answer would be another."""
    for t in takers:
        if gap := next((x for x in t.pos if x in ctx.gaps), None):
            t.unsure = True
            ctx.doubts[t.row, gap] = ctx.gaps[gap]
            t.say(UNSURE, ctx.gaps[gap])
            continue
        po = next((x for x in t.pos if x in ctx.doubted), None)
        named = total(u.amount for u in t.got if names(u.piece.reference, t.number))
        if po in ctx.all_doubted:
            named = 0.0
        if po and t.need - named > max(tolerance(t.need), CENT):
            t.unsure = True
            ctx.doubts[t.row, po] = (
                f"Invoice {ctx.doubted[po]} was recorded after the exports, and AP cannot tell "
                f"how much of the GR on PO {po} it used. Check it in SAP."
            )
            t.say(UNSURE, ctx.doubts[t.row, po])


def _credit_memos(ctx: Context, items: dict[int, Item]) -> list[tuple[Item, list[Item], bool]]:
    """The credit memos on a PO that also has the vendor's invoices, with the invoices each may be
    for, the oldest first: the one whose number it carries (True), or all of them. One that names
    an invoice that is not waiting on this PO is for none. The ones that name one come first."""
    out = []
    for number, item in items.items():
        r = item.row
        if r["_net"] >= 0 or len(item.pos) != 1 or item.netted_with or item.booked:
            continue
        mates = [
            v
            for k, v in items.items()
            if k != number
            and v.row["_net"] > 0
            and v.pos == item.pos
            and v.waits_on
            and not v.twin
            and ctx.same_vendor(v.row, r)
        ]
        named = [v for v in mates if is_credit_for(item.number, v.number)]
        if named:
            mates = named
        elif ctx.names_invoice(r):
            continue
        if mates:
            out.append((item, sorted(mates, key=lambda v: _order(v)[1:]), bool(named)))
    # in an order of their own, so that sorting the tracker changes no answer
    return sorted(out, key=lambda x: (not x[2], _order(x[0]), x[0].row["_net"]))


def _net_credits(
    ctx: Context, memos: list[tuple[Item, list[Item], bool]], to: dict[int, int]
) -> dict[int, float]:
    """A credit memo is recorded with one invoice, and that one's GR only has to cover the net:
    the one it names, or else the one in ``to`` (memo row: invoice row), or the oldest on a monthly
    PO. On another PO nobody knows whose it is, and it lowers none. Returns the credit by row.
    Called again, it starts over."""
    credit: dict[int, float] = defaultdict(float)
    for item, mates, _ in memos:
        item.in_need = 0.0
        for m in mates:
            m.nameless_credit = 0.0
            m.credit_mates = [r for r in m.credit_mates if r is not item.row]
            m.guess_mates = [r for r in m.guess_mates if r is not item.row]
            m.open_memos = [r for r in m.open_memos if r is not item.row]
    order = {row: n for n, row in enumerate(to)}
    placed = sorted(memos, key=lambda x: (not x[2], order.get(x[0].row["_row"], len(order))))
    for item, mates, named in placed:
        item.names_none = (
            not named and item.row["_row"] not in to and not ctx.monthly.get(item.pos[0], False)
        )
        if item.names_none:
            item.netted_with = None
            for m in mates:
                m.open_memos.append(item.row)
            continue
        if not named:
            mates = sorted(mates, key=lambda m: m.row["_row"] != to.get(item.row["_row"]))
        item.netted_with, item.guessed = mates[0].row, not named
        rest = -item.row["_net"]
        for m in mates:  # what is more than the invoice comes off the next one
            take = round(min(rest, m.row["_net"] - credit[m.row["_row"]]), 2)
            if take <= CENT:
                continue
            credit[m.row["_row"]] = round(credit[m.row["_row"]] + take, 2)
            if not named:
                m.nameless_credit = round(m.nameless_credit + take, 2)
                m.guess_mates.append(item.row)
            m.credit_mates.append(item.row)
            rest = round(rest - take, 2)
            if named and not m.split:  # a split invoice's shares keep their amount
                item.in_need = round(item.in_need + take, 2)
            if rest <= CENT:
                break
    return dict(credit)


def _lines(ctx: Context, memos: list[tuple[Item, list[Item], bool]]) -> dict[int, dict]:
    """The rows that a nameless credit memo may be for, with their place in the line. Not when an
    invoice prints its amounts per PO: its GR has to cover those."""
    out: dict[int, dict] = {}
    for item, mates, named in memos:
        rows = [item.row, *(m.row for m in mates)]
        vendor = next(filter(None, (cell_text(r.get("Vendor ID")) for r in rows)), "-")
        for turn, m in enumerate(mates if not named else ()):
            line = out.setdefault(m.row["_row"], {"open_credit": True, "maybe": ()})
            memo = (item.row["_row"], -item.row["_net"])
            line["maybe"] += (memo,)
            if any(x.split for x in mates):
                continue
            line |= {"lender": vendor, "turn": turn, "oldest": ctx.monthly.get(item.pos[0], False)}
            line["memos"] = (*line.get("memos", ()), memo)
    return out


def _memo_room(ctx: Context, items: dict[int, Item]) -> dict[str, float]:
    """What the waiting credit memos give back to their PO: once, for every invoice on it, whichever
    one they are for. Not the part that already makes the need of the invoice they name smaller."""
    room: dict[str, float] = defaultdict(float)
    for item in items.values():
        net = item.row["_net"]
        if net >= 0 or len(item.pos) != 1 or not item.waits_on or no_amount(item.row):
            continue
        if item.in_cloud:  # it is in its invoice's split
            continue
        back = round(-net - item.in_need, 2)
        if back > CENT:
            room[item.pos[0]] = round(room[item.pos[0]] + back, 2)
    return dict(room)


def _order(item: Item):
    """Ready to Record first (a person already matched it), then the oldest invoice. One whose PO
    is only a guess, or that is entered a second time, never goes before the others."""
    r = item.row
    return (
        r["_status"] != "Ready to Record",
        item.twin is not None,
        item.typo_guess,
        as_date(r.get("Invoice Date")) or dt.date.max,
        as_date(r.get("Date Received")) or dt.date.max,
        cell_text(r.get("Invoice #")),
    )


def _find_twins(ctx: Context, items: dict[int, Item]) -> None:
    """The same vendor and invoice number again, recorded or waiting, whatever its amount and PO:
    maybe entered twice. The first one is the recorded one, then as they wait. Numbers that people
    make up ("LEASE-01-2020") repeat on purpose, so there the amount and the PO have to agree too.
    A pair marked "Not a Duplicate" is two invoices."""
    by_name = {}
    for r in ctx.tracker.rows:
        if cell_text(r.get("Vendor ID")):
            by_name.setdefault(_name(r), cell_text(r.get("Vendor ID")))
    groups: dict[tuple, list[tuple[tuple, int]]] = defaultdict(list)
    vendors: dict[tuple, set[str]] = defaultdict(set)
    for r in ctx.tracker.rows:
        item, number = items.get(r["_row"]), cell_text(r.get("Invoice #")).strip()
        if r["_net"] <= 0 or not plain(number):
            continue
        vendor = cell_text(r.get("Vendor ID")) or by_name.get(_name(r)) or _name(r)
        key: tuple = (vendor, plain(number))
        if is_placeholder(number):
            pos = item.pos if item else r["_cell"].pos
            if not pos:
                continue
            key += (r["_net"], tuple(sorted(pos)))
        if item:
            when = (1, *_order(item))
        else:
            when = (0,) if r["_status"] == "Recorded" else (2,)
        groups[key].append((when, r["_row"]))
        vendors[key] |= {vendor.casefold(), " ".join(str(r.get("Vendor Name")).split()).casefold()}
    for key, found in groups.items():
        if len(found) < 2 or any(
            n >= len(found) and v.casefold() in vendors[key] and plain(number) == key[1]
            for number, v, n in ctx.not_duplicates
        ):
            continue
        found.sort()
        for _, row in found[1:]:
            if row in items:
                items[row].twin = found[0][1]


def _name(r: dict) -> str:
    return " ".join(norm_words(r.get("Vendor Name")))


def _takers(ctx: Context, items: list[Item], credit: dict[int, float], lines) -> list[Taker]:
    """Every invoice that waits for GR, one entry per PO when its split is known."""
    out = []
    for item in items:
        r, row = item.row, item.row["_row"]
        known = item.waits_on
        if not known or item.netted_with or r["_net"] <= 0:
            continue
        base = {
            "row": row,
            "number": item.number,
            "ready": r["_status"] == "Ready to Record",
            "twin": item.twin,
            "date": None if item.typo_guess else as_date(r.get("Invoice Date")),
            "refused": update_key(item.number, cell_text(r.get("Vendor ID")), "GR", "Yes")
            in ctx.wrong,
        }
        if item.split:
            month = usage_month(shared_period(item))
            for po, need in item.split.shares.items():
                if po in known and need > CENT:
                    share = {"need": round(need, 2), "shared": True, "month": month}
                    out.append(Taker(pos=[po], **share, **base))
        else:
            less = credit.get(row, 0.0)
            need = round(r["_net"] - less, 2)
            base |= lines.get(row, {})
            out.append(
                Taker(pos=known, need=need, credit=less, nameless=item.nameless_credit, **base)
            )
    return out


def _linked(ctx: Context, takers: list[Taker]) -> list[list[str]]:
    """POs whose GR has to be shared out together, because an invoice waits on several."""
    group: dict[str, list[str]] = {}
    for t in takers:
        mine = unique(po for x in t.pos for po in group.get(x, [x]))
        for po in mine:
            group[po] = mine
    return [list(g) for g in {tuple(g) for g in group.values()}]


def _unshown(ctx: Context, pos: list[str]) -> float:
    """How much more the tracker has recorded on these POs than SAP's list has invoiced."""
    if any(r["_cell"].pos != [po] for po in pos for r in ctx.tracker.recorded_on.get(po, [])):
        return 0.0  # how much of an invoice on several POs is on this one is not known
    recorded = total(r["_net"] for po in pos for r in ctx.tracker.recorded_on.get(po, []))
    recorded -= total(-r["_net"] for r in ctx.booked_rows if r["_cell"].pos[0] in pos)
    twice = sum(ctx.opened(po).seen for po in pos)  # taken off with those recorded since
    return round(recorded - sum(ctx.po[po]["I"] for po in pos) - twice, 2)


def _other_readings(ctx: Context, pos: list[str]) -> list[tuple[list[Piece], str]]:
    """The other ways to read the GR on these POs, each with the reason in words."""
    out = []
    for kind in (LEFT, TAKEN):
        on = [po for po in pos if kind in ctx.opened(po).others]
        if not on:
            continue
        where = f"PO {', '.join(on)}"
        if kind == TAKEN:
            why = (
                f"An invoice that is recorded on {where} may have used a GR that names one that "
                "waits. Check in SAP which GR is still open for this one."
            )
        else:
            named = unique(m.number for po in on for m in ctx.opened(po).left)
            named = named or unique(m.number for po in on for m in ctx.booked[po] if not m.seen)
            what = "Credit memo" if len(named) == 1 else "Credit memos"
            more = f" and {len(named) - 3} more" if len(named) > 3 else ""
            be = "is" if len(named) == 1 else "are"
            why = (
                f"{what} {', '.join(named[:3])}{more} on {where} {be} recorded, but the GR is not "
                "reversed. This GR may be what is left of that: check that it is for this one."
            )
        read = (ctx.opened(po).others.get(kind, ctx.unused(po)) for po in pos)
        out.append(([replace(p) for pieces in read for p in pieces], why))
    return out


def _find_monthly(ctx: Context, items: dict[int, Item], takers: list[Taker]) -> None:
    """Which of the POs that invoices wait on are for a monthly service."""
    on_po: dict[str, list[dict]] = defaultdict(list)
    cloud: set[str] = set()
    for t in takers:
        for po in t.pos:
            on_po[po].append(items[t.row].row)
        if t.shared and items[t.row].split.source != "pdf":
            cloud |= set(t.pos)
    for po, rows in on_po.items():
        recorded = ctx.tracker.recorded_on.get(po, [])
        ctx.monthly[po] = po in cloud or is_monthly(ctx.po[po]["texts"], rows, recorded)


def _not_matched(ctx: Context) -> dict[str, str]:
    """The POs of the invoices that are not looked at, but may be what a GR is for or may have used
    it: the company or the status cannot be read, or it is recorded since the exports with no
    readable amount."""
    out = {}
    for r in ctx.tracker.rows:
        late = ctx.is_late(r)
        odd = bool(odd_status(r)) and not ctx.is_old(r)
        if not (late or odd or r["_status"] in WAITING):
            continue
        why = UNKNOWN if late and no_amount(r) else ""
        why = NO_STATUS if odd else why if r["_ours"] else NO_COMPANY
        if why:
            cell = r["_cell"]
            from_prs = [po for num in cell.prs if num in ctx.pr for po in ctx.pr[num]["pos"]]
            out |= {po: why for po in [*cell.pos, *from_prs]}
    return out


def _share_out(ctx: Context, items: dict[int, Item]) -> None:
    """Gives each invoice its GR and value, PO by PO."""
    for item in items.values():
        # a PO of another vendor or currency is no place to wait, unless a person matched it
        sure = item.row["_status"] == "Ready to Record"
        item.waits_on = [po for po in item.pos if po in ctx.po and (sure or ctx.fits(po, item.row))]
        if item.booked:
            item.waits_on = []
    _find_twins(ctx, items)
    queue_order = sorted(items.values(), key=_order)
    _find_monthly(ctx, items, _takers(ctx, queue_order, {}, {}))
    memos = _credit_memos(ctx, items)
    credit = _net_credits(ctx, memos, {})
    takers = _takers(ctx, queue_order, credit, _lines(ctx, memos))
    # others on a PO that are in no line, but may be what a GR is for
    unknown = {
        po: MISFIT for i in items.values() if not i.booked for po in i.pos if po not in i.waits_on
    }
    unknown |= {
        po: MISTYPED
        for i in items.values()
        if not i.booked
        for po in i.pos
        if po in ctx.po and po not in i.waits_on and ctx.same_vendor_as(po, i.row)
    }
    unknown |= {po: UNKNOWN for i in items.values() if no_amount(i.row) for po in i.pos}
    unknown |= _not_matched(ctx)
    to: dict[int, int] = {}  # the nameless credit memos that fit an invoice exactly
    for pos in sorted(_linked(ctx, takers)):
        mine = [t for t in takers if t.pos[0] in pos]
        pieces = [p for po in pos for p in ctx.unused(po)]
        cur = ctx.po[pos[0]]["currency"]
        to |= share_out(
            mine,
            pieces,
            all(ctx.monthly[po] for po in pos),
            # the strictest one: another vendor's invoice says the least
            min((unknown[po] for po in pos if po in unknown), key=MISFIT.__eq__, default=""),
            lambda x, cur=cur: fmt(x, cur),
            [
                r["_net"]
                for po in pos
                for r in ctx.tracker.recorded_on.get(po, [])
                if r["_net"] > CENT
            ],
            _unshown(ctx, pos),
            _other_readings(ctx, pos),
        )
    if to:
        credit = _net_credits(ctx, memos, to)
    _doubt(ctx, takers)
    ctx.takers = takers
    by_row: dict[int, list[Taker]] = defaultdict(list)
    for t in takers:
        by_row[t.row].append(t)
        item = items[t.row]
        item.notes += [Note(kind, text, po=po) for kind, text, po in t.notes]
        item.unmatched_gr |= t.unmatched
        item.unsure_gr |= t.unsure
        item.unsure_yes |= t.unsure_yes
        item.open_credit |= t.open_credit
        item.given_to = t.given_to or item.given_to

    val_left = {k: p["left"] for k, p in ctx.po.items()}
    ctx.memo_room = _memo_room(ctx, items)
    for po, back in ctx.memo_room.items():
        if po in val_left:
            val_left[po] = _give_back(ctx.po[po], back)
    over_left = {k: p["over_inv"] for k, p in ctx.po.items()}
    queue: dict[str, list[tuple[int, float]]] = defaultdict(list)
    first_on: dict[tuple[int, str], float] = defaultdict(float)
    for r in ctx.tracker.rows:
        if r["_status"] == "Recorded" and len(r["_cell"].pos) == 1:
            first_on[r["_row"], r["_cell"].pos[0]] = r["_net"]
    for item in queue_order:
        r, net = item.row, item.row["_net"]
        row = r["_row"]
        known = item.waits_on
        if not known or item.netted_with or item.names_none or no_amount(r):
            continue
        # an invoice entered twice uses the PO once: this row has the room the first one had
        room = val_left
        if item.twin:
            room = {po: total([val_left[po], first_on[item.twin, po]]) for po in known}
        if net < 0:  # a credit memo needs a GR reversal: SAP invoiced more than was received
            po = known[0]
            take = min(-net, max(over_left[po], 0))
            over_left[po] = round(over_left[po] - take, 2)
            item.alloc[po] = {"need": -net, "room": round(take, 2), "credit": True}
            queue[po].append((row, net))
            continue
        got: dict[str, float] = defaultdict(float)
        for t in by_row[row]:
            for u in t.got:
                got[u.piece.po] = round(got[u.piece.po] + u.amount, 2)
        if not item.split and len(known) > 1:  # no split: what the POs have together, in order
            t = by_row[row][0] if by_row[row] else None
            left = dict(room)
            item.pool = {
                "gr": t.has if t else 0.0,
                "value": round(sum(max(room[po], 0) for po in known), 2),
                "per_po": {po: (got[po], max(room[po], 0)) for po in known},
                "maybe": total(min(ctx.maybe_room.get(po, 0.0), max(room[po], 0)) for po in known),
                "batch": bool(t and t.short_in_batch),
            }
            val_need = net
            for po in known:
                v = min(val_need, max(left[po], 0))
                left[po] = round(left[po] - v, 2)
                val_need = round(val_need - v, 2)
                item.alloc[po] = {"need": round(v, 2), "gr": got[po], "credit": False}
                if not item.twin:
                    queue[po].append((row, round(v, 2)))
            left[known[-1]] = round(left[known[-1]] - max(val_need, 0), 2)
            if not item.twin:
                first_on |= {(row, po): round(val_left[po] - left[po], 2) for po in known}
                val_left = left
            continue
        shares = item.split.shares if item.split else {known[0]: net}
        for po, amount in shares.items():
            if po not in known:
                continue
            less = 0.0 if item.split else credit.get(row, 0.0)
            need = round(amount - less, 2)
            # what a nameless credit memo gives back is in the PO's room already
            guess = 0.0 if item.split else item.nameless_credit
            takes = round(need + guess, 2)  # of the PO's room
            item.alloc[po] = {
                "need": need,
                "gr_before": got[po],
                "takes": takes,
                # below 0: the ones before took more. That is no matter to one that takes nothing
                "val_before": room[po] if takes > CENT else max(room[po], 0),
                "gr": got[po],
                "credit": False,
                "less": less,
                "whole": any(t.whole for t in by_row[row] if po in t.pos),
                "batch": any(t.short_in_batch for t in by_row[row] if po in t.pos),
            }
            if not item.twin:
                first_on[row, po] = takes
                val_left[po] = round(val_left[po] - takes, 2)
                queue[po].append((row, amount))
    ctx.gr_left = {po: total(p.left for p in ps) for po, ps in ctx.pieces.items()}
    ctx.val_left, ctx.queue = val_left, dict(queue)


def _find_booked(ctx: Context, items: dict[int, Item], late: set[int]) -> None:
    """The credit memos with a Date Recorded, also when the row is not Recorded because its GR
    cell is not Yes. SAP's list has the ones from before the exports: they give nothing back again.
    The ones since then are treated like every row recorded since. On the day itself nobody
    knows."""
    for r in ctx.tracker.rows:
        day = as_date(r.get("Date Recorded"))
        old = r["_status"] == "Recorded" and ctx.is_old(r)
        if day and not old and r["_status"] != "N/A" and no_amount(r) and may_be_credit(r):
            number = cell_text(r.get("Invoice #")).strip()
            prs = [po for x in r["_cell"].prs if x in ctx.pr for po in ctx.pr[x]["pos"]]
            for po in [*r["_cell"].pos, *prs]:
                why = (
                    f"{number or 'A row with no number'} (row {r['_row']}) is recorded on PO {po} "
                    "and may be a credit memo, but AP cannot read its amount in the tracker. "
                    "Check the PO in SAP."
                )
                ctx.gaps.setdefault(po, why)
                ctx.gap_rows.append((po, r))
        if r["_net"] >= 0 or not day or r["_status"] == "N/A" or no_amount(r):
            continue
        item = items.get(r["_row"])
        if day < ctx.exports_day:
            ctx.in_sap.add(cell_text(r.get("Invoice #")).strip())
        if item and r["_row"] not in late:
            item.booked = True
            if day >= ctx.exports_day:
                late.add(r["_row"])
            if len(r["_cell"].pos) == 1:
                ctx.booked_rows.append(r)
        seen = None if day == ctx.exports_day else day < ctx.exports_day
        when = as_date(r.get("Invoice Date"))
        for po in item.pos if item else r["_cell"].pos:
            memo = Memo(cell_text(r.get("Invoice #")), -r["_net"], when, day, seen)
            ctx.booked.setdefault(po, []).append(memo)
        if day == ctx.exports_day and item:
            for po in item.pos[-1:]:
                ctx.maybe_room[po] = round(ctx.maybe_room.get(po, 0.0) - r["_net"], 2)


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
    ctx.late_rows = late
    ctx.exports_day = exports_day
    _find_booked(ctx, items, late)
    split_cloud_invoices(ctx, items)
    for row in sorted(late):
        item = items[row] if items[row].booked else items.pop(row)
        if not no_amount(item.row):
            _take_recorded_since(ctx, item)

    _share_out(ctx, items)
    owned: dict[str, list[tuple[str, float]]] = defaultdict(list)
    for item in items.values():
        cell = item.row["_cell"]
        for ref in cell.pos + cell.prs:
            owned[ref].append((item.number, item.row["_net"]))
    ctx.owned = dict(owned)

    decisions = [decide(ctx, item) for item in items.values()]
    for d in decisions:  # what a credit memo left on the PO is not known, so nothing there is sure
        for po in [x for x in d.pos if x in ctx.gaps][:1]:
            d.notes.append(Note("room_unsure", ctx.gaps[po], po=po))
            d.room_unsure = d.gr_unsure = True
    sugs = {}
    for d in decisions:
        if d.status == "Pending" and d.gr != "Yes" and d.net > 0 and not no_amount(d.item.row):
            sugs[d.row] = gr_suggestions(ctx, d.item.row, d.pos, d.net, d.flags)
    return Match(ctx, items, decisions, sugs)
