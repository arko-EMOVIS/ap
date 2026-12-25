"""Invoices split across several people's POs: who still has to post which GR.

A cloud invoice is split by linked account (read on its PDF, or in the tracker's side sheet); any
other one by the amount per PO printed on it. Each person's share is set against the unused GR on
their POs, as ``claims`` shares it out.
"""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from dataclasses import dataclass, field

from .claims import ONLY_ONE, UNSURE, Used
from .context import Context, Item, Note, Split
from .lines import (
    NO_RECEPTOR,
    add_group,
    first_last,
    group_for,
    may_be_on,
    now_on,
    problems,
    rule_for,
    rules_for,
    say_given,
)
from .loading import WAITING
from .references import names
from .util import (
    CENT,
    as_date,
    cell_text,
    fmt,
    is_po,
    money,
    same_owner,
    tolerance,
    total,
    unique,
)

UNMAPPED = "UNMAPPED"


# -- the split of a cloud invoice --------------------
def split_from_sheet(sheet: dict | None, number: str, amount: float) -> Split | None:
    """The side sheet's month for this invoice: named above the column, or else the one month
    whose total equals the invoice."""
    if not sheet:
        return None
    col = sheet["by_invoice"].get(number)
    if col is None:
        hits = [j for j, t in sheet["total"].items() if abs(t - amount) < CENT]
        col = hits[0] if len(hits) == 1 else None
    if col is None:
        return None
    shares: dict[str, float] = defaultdict(float)
    no_po = 0.0
    for r in sheet["items"]:
        part = money(r[col])
        po = cell_text(r[sheet["po_col"]]).strip()
        if is_po(po):
            shares[po] = round(shares[po] + part, 2)
        else:
            no_po = round(no_po + part, 2)
    return Split(dict(shares), no_po, "sheet", cell_text(sheet["header"][col]))


def split_cloud_invoices(ctx: Context, items: dict[int, Item]) -> None:
    """Splits each open cloud invoice by linked account, as its PDF does, and takes its credit
    memos off the account they name."""
    docs = ctx.cloud_docs
    groups = ctx.setup.cloud_groups
    cloud_ids = set(ctx.setup.cloud_vendor_ids)
    cloud = [i for i in items.values() if cell_text(i.row.get("Vendor ID")) in cloud_ids]
    by_number = {i.number: i for i in reversed(cloud)}  # the first row, when there are two
    if not docs or not cloud:
        return
    group_of = {a: g.key for g in groups for a in g.accounts}
    for item in cloud:
        number = item.number
        doc = docs.get(number)
        if not doc or doc.get("credit"):
            continue
        credits = [
            c
            for c in docs.values()
            if c.get("credit") and c.get("original") == number and c["number"] not in ctx.in_sap
        ]
        lines, billed, unknown = [], defaultdict(float), []
        owners = {g.key: (g.po, ctx.owner_for(g.po, g.owner)) for g in groups}
        for d in [doc, *credits]:
            for account, x in d["lines"].items():
                was = key = group_of.get(account)
                rule = rule_for(ctx, item, rules_for(ctx, item, account, str(x["id"] or "")))
                if rule:
                    key = group_for(rule, now_on(ctx, rule.po), owners)
                label = account if d is doc else f"{account}, credit memo {d['number']}"
                lines.append(
                    {
                        "item": label,
                        "account": x["id"],
                        "page": x["page"],
                        "amount": x["amount"],
                        "group": key or UNMAPPED,
                        "rule": rule,
                        "was": was,
                        "from_po": owners[was][0] if was else "",
                    }
                )
                po = lines[-1]["from_po"]
                may_be_on(ctx, item, lines[-1], po, account, str(x["id"] or ""))
                if key:
                    billed[key] = round(billed[key] + x["amount"], 2)
                else:
                    unknown.append(account)
        given = {x["group"]: x["rule"] for x in lines if x["rule"] and x["group"] not in owners}
        not_extra = {x.po for x in groups} | {now_on(ctx, x.po) for x in given.values()}
        naming = [x for _, _, x in ctx.ex.references if x.company and names(x.reference, number)]
        shares: dict[str, float] = defaultdict(float)
        found, taken = {}, defaultdict(float)
        for g in groups:
            if g.key not in billed:
                continue
            p = ctx.po.get(g.po)
            owner = ctx.owner_for(g.po, g.owner)
            pos = [g.po]
            # the owner may post part of it on another cloud PO of theirs: that PO belongs too
            for other in unique(x.po for x in naming):
                q = ctx.po.get(other)
                if not p or not q or other in not_extra:
                    continue
                if str(q["supplier"]) in cloud_ids and same_owner(
                    q["receptor"].split(",")[0], p["receptor"].split(",")[0]
                ):
                    pos.append(other)
            left, each = billed[g.key], {}
            for other in pos[1:]:  # each GR counts once, also when one person has two groups
                got = total(x.amount for x in naming if x.po == other) - taken[other]
                take = round(min(max(got, 0), left), 2)
                if take > CENT:
                    taken[other] = round(taken[other] + take, 2)
                    shares[other] = round(shares[other] + take, 2)
                    left, each[other] = round(left - take, 2), take
            pos = [g.po, *each]
            each[g.po] = left
            shares[g.po] = round(shares[g.po] + left, 2)
            found[g.key] = {"owner": owner, "pos": pos, "coding": g.coding or ctx.coding(g.po)}
            found[g.key]["each"] = each
            extra = [x for x in pos[1:] if x not in item.pos]
            if extra:
                item.notes.append(
                    Note(
                        "cloud_extra_po",
                        f"{owner} posted a GR naming this invoice "
                        f"on PO {', '.join(extra)}, so that PO belongs in the PR/PO "
                        "cell too.",
                        po=extra[0],
                        who=owner,
                    )
                )
        no_po = total(x["amount"] for x in lines if x["group"] == UNMAPPED)
        on_pr = 0.0
        for key, rule in given.items():
            ref = now_on(ctx, rule.po)
            add_group(ctx, found, key, rule, ref)
            found[key]["each"] = {ref: billed[key]}
            if is_po(ref):
                shares[ref] = round(shares[ref] + billed[key], 2)
            else:
                on_pr = round(on_pr + billed[key], 2)
        say_given(ctx, item, lines)
        unknown = sorted(set(unknown))
        if unknown:
            item.notes.append(
                Note(
                    "cloud_unknown",
                    f"No PO is known for the cloud account "
                    f"{', '.join(unknown)} ({fmt(no_po)}). Find its PO and owner, "
                    "then add it in Settings, Matching.",
                )
            )
        if credits:
            named = ", ".join(f"{c['number']} ({fmt(c['total'])})" for c in credits)
            item.notes.append(
                Note(
                    "cloud_credit",
                    f"Credit memo {named} is taken off the share of "
                    "the account it names. Pay the invoice less the credit, and "
                    "tell the vendor.",
                )
            )
        order = [po for po in item.pos if po in shares]
        order += [po for po in shares if po not in order]
        item.pos = order
        item.split = Split({po: shares[po] for po in order}, round(no_po + on_pr, 2), "cloud_pdf")
        item.split.credits = total(-c["total"] for c in credits)
        item.split.ties = bool(doc.get("ties"))
        item.multi = {"lines": lines, "groups": found, "period": doc.get("period") or ""}
    for item in cloud:
        doc = docs.get(item.number)
        mate = by_number.get(doc.get("original")) if doc and doc.get("credit") else None
        if mate and item.number not in ctx.in_sap:
            item.in_cloud = True
            item.netted_with = mate.row
            mate.credit_mates.append(item.row)


# -- who owes what --------------------
@dataclass
class Part:
    """One person's part of one invoice."""

    item: Item
    billed: float
    lines: list[dict]
    period: str
    each: dict[str, float] = field(default_factory=dict)  # what it has on each PO
    notes: list[str] = field(default_factory=list)  # why a GR may not be this one's
    unassigned: list[dict] = field(default_factory=list)  # the invoice's lines with no PO
    moved: bool = False  # a rule put a line in or took one out
    existing: float = 0.0
    over: float = 0.0
    to_post: float = 0.0
    grs: list[Used] = field(default_factory=list)

    @property
    def date(self) -> dt.date | None:
        return as_date(self.item.row.get("Invoice Date"))

    @property
    def short(self) -> float:
        return round(self.billed - self.existing, 2)


@dataclass
class Ledger:
    """One person's PO group, across all the vendor's waiting shared invoices."""

    vendor_id: str
    vendor: str
    key: str
    owner: str
    coding: str
    currency: str
    pos: list[str] = field(default_factory=list)
    parts: list[Part] = field(default_factory=list)
    room: float = 0.0
    short: float = 0.0
    low: bool = False
    blocked: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    coming: list[str] = field(default_factory=list)  # PRs and POs on the way, in words
    coming_refs: list[str] = field(default_factory=list)
    misposted: list[dict] = field(default_factory=list)
    given: bool = False  # only a person's rule put them on this PO

    @property
    def owed(self) -> float:
        return total(x.to_post for x in self.parts)


def shared_period(item: Item) -> str:
    """The usage period, as the PDF or the tracker writes it."""
    if item.multi:
        return item.multi["period"]
    r = item.row
    return cell_text(r.get("Service Period")) or cell_text(r.get("Description"))


def _parts_of(ctx: Context, item: Item):
    """(lines, groups, period) of an invoice that several POs share, or None."""
    split = item.split
    if not split:
        return None
    if item.multi:
        lines, groups, period = (item.multi[k] for k in ("lines", "groups", "period"))
    else:
        shares = {po: a for po, a in split.shares.items() if abs(a) > CENT}
        if len(shares) < 2:
            return None
        known = ctx.items.get(item.number) or []
        lines, groups = [], {}
        for po, amount in shares.items():
            groups[po] = {
                "owner": ctx.owner_for(po) or NO_RECEPTOR,
                "pos": [po],
                "coding": ctx.coding(po),
            }
            mine = [x for x in known if x.get("ref") == po]
            for x in mine or [{"item": f"Share on PO {po}", "page": None, "amount": amount}]:
                lines.append(
                    {
                        "item": x["item"] or f"PO {po}",
                        "account": "",
                        "page": x["page"],
                        "amount": x["amount"],
                        "group": po,
                        "from_po": po,
                    }
                )
        period = shared_period(item)
    if len(groups) < 2 and not any(x.get("rule") for x in lines):
        return None
    return lines, groups, period


def _posted_by(user: str, owner: str, owners: list[str]) -> bool:
    """This owner posted it: the same first and last name, or the same last name when no one on
    the PO fits better."""
    best = [n for n in owners if first_last(n) == first_last(user)]
    return first_last(owner) == first_last(user) if best else same_owner(user, owner)


def _take_grs(
    ctx: Context, ledger: Ledger, left: dict[int, list[Used]], owners: dict[str, list] | None
) -> None:
    """The GR each part has, from the same ledger as the invoices' own answers. ``left``: what a
    PO's GR still has for the other groups on it. ``owners`` (by PO): only what the person posted,
    on a PO that a line was given to, so it does not count for someone else there."""
    own = owners is not None
    for x in ledger.parts:
        row = x.item.row["_row"]
        for t in ctx.takers:
            if t.row != row or not t.shared or t.pos[0] not in ledger.pos:
                continue
            if own and t.pos[0] not in ctx.given_pos:
                continue
            mine = min(x.each.get(t.pos[0], 0.0) if x.each else t.need, t.need)
            whole = mine > t.need - CENT
            mine = round(mine - total(u.amount for u in x.grs if u.piece.po == t.pos[0]), 2)
            for u in left.setdefault(id(t), [Used(u.piece, u.amount, u.how) for u in t.got]):
                if own and not (
                    u.piece.receipt
                    and _posted_by(u.piece.receipt.user, ledger.owner, owners[t.pos[0]])
                ):
                    continue
                amount = u.amount if whole and not own else round(min(u.amount, mine), 2)
                if amount > CENT:
                    x.grs.append(Used(u.piece, amount, u.how))
                    u.amount, mine = round(u.amount - amount, 2), round(mine - amount, 2)
            if own:
                continue
            if whole:
                x.over = round(x.over + t.over, 2)
            if t.unsure or t.unsure_yes:
                x.notes += [text for kind, text, _ in t.notes if kind in (UNSURE, ONLY_ONE)]
        if own:
            continue
        x.existing = total(u.amount for u in x.grs)
        if x.existing > x.billed:
            x.over = round(x.over + x.existing - x.billed, 2)
            x.existing = x.billed
        x.to_post = x.short if x.short > tolerance(x.billed) else 0.0


def _room(ctx: Context, ledger: Ledger, used: dict[str, float]) -> None:
    """``used``: what others will post on a PO that a line was given to. It has its room once."""
    known = [ctx.po[po] for po in ledger.pos if po in ctx.po]
    room = {p["po"]: max(ctx.room_to_post(p) - used[p["po"]], 0) for p in known if p["usable"]}
    ledger.room = total(room.values())
    # what they can post on POs of their own does not need the ones they share
    owed = max(ledger.owed - total(v for po, v in room.items() if po not in ctx.given_pos), 0)
    for po in [x for x in room if x in ctx.given_pos]:
        take = round(min(owed, room[po]), 2)
        used[po], owed = round(used[po] + take, 2), round(owed - take, 2)
    ledger.blocked = [p["po"] for p in known if not p["usable"]]
    ledger.missing = [po for po in ledger.pos if is_po(po) and po not in ctx.po]
    gap = ledger.owed - ledger.room if any(map(is_po, ledger.pos)) else 0.0  # a PR has no room yet
    ledger.short = round(gap, 2) if gap > CENT else 0.0
    last = ledger.parts[-1].billed
    ledger.low = not ledger.short and last > 0 and ledger.room - ledger.owed < last
    # a PR or PO on the way for the same owner and vendor may already solve a shortfall
    for po, p in ctx.po.items():
        if po in ledger.pos or str(p["supplier"]) != ledger.vendor_id or p["usable"]:
            continue
        if same_owner(p["receptor"].split(",")[0], ledger.owner):
            ledger.coming_refs.append(po)
            ledger.coming.append(f"PO {po}, waiting for approval ({fmt(p['N'], p['currency'])})")
    for num, q in ctx.pr.items():
        if not q["unconverted"] or not q["supplier"] or str(q["supplier"]) != ledger.vendor_id:
            continue
        status = "/".join(q["statuses"])
        if same_owner(q["created_by"], ledger.owner) and "cancel" not in status.lower():
            ledger.coming_refs.append(num)
            ledger.coming.append(f"PR {num} ({fmt(q['total'], q['currency'])})")


def shared_ledgers(ctx: Context, items: dict[int, Item]) -> list[Ledger]:
    ledgers: dict[tuple[str, str], Ledger] = {}
    for item in items.values():
        r = item.row
        if r["_net"] <= 0 or item.netted_with or r["_status"] not in WAITING:
            continue
        if item.twin:  # an invoice entered twice asks for its GR once
            continue
        found = _parts_of(ctx, item)
        if not found:
            continue
        lines, groups, period = found
        vid = cell_text(r.get("Vendor ID"))
        for key, g in groups.items():
            ledger = ledgers.setdefault(
                (ctx.vendor_key(r), key),  # two vendors with no ID are not one
                Ledger(
                    vid,
                    cell_text(r.get("Vendor Name")),
                    key,
                    g["owner"],
                    g["coding"],
                    (cell_text(r.get("Currency")) or "USD").upper(),
                    given=bool(g.get("given")),
                ),
            )
            ledger.pos += [po for po in g["pos"] if po not in ledger.pos]
            mine = [x for x in lines if x["group"] == key]
            part = Part(item, total(x["amount"] for x in mine), mine, period, g.get("each") or {})
            part.unassigned = [x for x in lines if x["group"] == UNMAPPED]
            for ref in unique(now_on(ctx, x["rule"].po) for x in mine if x.get("rule")):
                part.notes += problems(ctx, item, ref)
            part.moved = any(x.get("rule") and key in (x["group"], x["was"]) for x in lines)
            ledger.parts.append(part)
    left: dict[int, list[Used]] = {}
    used: dict[str, float] = defaultdict(float)
    order = sorted(ledgers.values(), key=lambda x: x.given)  # who had the PO first goes first
    owners = {po: [x.owner for x in order if po in x.pos] for x in order for po in x.pos}
    for ledger in order:
        ledger.parts.sort(key=lambda x: (x.date or dt.date.max, x.item.number))
        if ctx.given_pos:
            _take_grs(ctx, ledger, left, owners)
    for ledger in order:
        _take_grs(ctx, ledger, left, None)
        _room(ctx, ledger, used)
        for x in ledger.parts:
            for g in ctx.grs_elsewhere(x.item.row, set(ledger.pos) | set(x.item.pos)):
                if same_owner(g["by"], ledger.owner):
                    ledger.misposted.append(g | {"row": x.item.row["_row"]})
    return list(ledgers.values())
