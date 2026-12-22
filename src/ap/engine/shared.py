"""Invoices split across several people's POs: who still has to post which GR.

A cloud invoice is split by linked account (read on its PDF, or in the tracker's side sheet); any
other one by the amount per PO printed on it. Each person's share is set against the unused GR on
their POs. A GR counts for the invoice its reference names (or whose month it names), then for the
invoice it equals, then for the oldest invoice.
"""

from __future__ import annotations

import datetime as dt
import re
from collections import defaultdict
from dataclasses import dataclass, field

from .context import Context, Item, Note, Split
from .loading import Receipt
from .util import (
    CENT,
    as_date,
    cell_text,
    fmt,
    is_po,
    money,
    norm_ref,
    same_owner,
    tolerance,
    total,
    unique,
    usage_month,
)

# What is left of a GR after its invoice carries over to the next one only when it is at least a
# tenth of that one; a smaller rest is a round amount posted a little over the bill.
CARRY = 0.10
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
    by_number = {
        i.number: i for i in items.values() if cell_text(i.row.get("Vendor ID")) in cloud_ids
    }
    if not docs or not by_number:
        return
    group_of = {a: g.key for g in groups for a in g.accounts}
    for number, item in by_number.items():
        doc = docs.get(number)
        if not doc or doc.get("credit"):
            continue
        credits = [c for c in docs.values() if c.get("credit") and c.get("original") == number]
        lines, billed, unknown = [], defaultdict(float), []
        for d in [doc, *credits]:
            for account, x in d["lines"].items():
                key = group_of.get(account)
                label = account if d is doc else f"{account}, credit memo {d['number']}"
                lines.append(
                    {
                        "item": label,
                        "account": x["id"],
                        "page": x["page"],
                        "amount": x["amount"],
                        "group": key or UNMAPPED,
                    }
                )
                if key:
                    billed[key] = round(billed[key] + x["amount"], 2)
                else:
                    unknown.append(account)
        naming = [x for _, norm, x in ctx.ex.references if x.company and number in norm]
        shares: dict[str, float] = defaultdict(float)
        found = {}
        for g in groups:
            if g.key not in billed:
                continue
            p = ctx.po.get(g.po)
            owner = ctx.owner_for(g.po, g.owner)
            pos = [g.po]
            # the owner may post part of it on another cloud PO of theirs: that PO belongs too
            for other in unique(x.po for x in naming):
                q = ctx.po.get(other)
                if not p or not q or other in {x.po for x in groups}:
                    continue
                if str(q["supplier"]) in cloud_ids and same_owner(
                    q["receptor"].split(",")[0], p["receptor"].split(",")[0]
                ):
                    pos.append(other)
            left = billed[g.key]
            for other in pos[1:]:
                got = total(x.amount for x in naming if x.po == other)
                take = round(min(max(got, 0), left), 2)
                if take > CENT:
                    shares[other] = round(shares[other] + take, 2)
                    left = round(left - take, 2)
            shares[g.po] = round(shares[g.po] + left, 2)
            found[g.key] = {"owner": owner, "pos": pos, "coding": g.coding or ctx.coding(g.po)}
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
        unknown = sorted(set(unknown))
        if unknown:
            item.notes.append(
                Note(
                    "cloud_unknown",
                    f"No PO is known for the cloud account "
                    f"{', '.join(unknown)} ({fmt(no_po)}). Find its PO and owner, "
                    "then add it to the setup.",
                )
            )
        if not doc.get("ties"):
            item.notes.append(
                Note(
                    "cloud_sum",
                    "The linked accounts on the PDF do not add up to "
                    "the invoice total. Check the PDF.",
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
        item.split = Split({po: shares[po] for po in order}, no_po, "cloud_pdf")
        item.multi = {"lines": lines, "groups": found, "period": doc.get("period") or ""}
    for number, item in by_number.items():
        doc = docs.get(number)
        mate = by_number.get(doc.get("original")) if doc and doc.get("credit") else None
        if mate:
            item.netted_with = mate.row
            mate.credit_mates.append(item.row)


# -- which GR documents are still unused --------------------------------------------------------
@dataclass
class Piece:
    """What is still unused of one GR line."""

    receipt: Receipt
    amount: float
    full: float


def open_pieces(ctx: Context, po: str, skip: set[int] = frozenset()) -> list[Piece]:
    """The GRs that make up what a PO has received and not invoiced: the newest ones, because SAP
    invoices use up the oldest first. A reversal cancels the receipts before it. ``skip`` holds
    the ids of lines already known to cancel each other."""
    p = ctx.po.get(po)
    need = round(max(p["D"] - p["I"], 0), 2) if p else 0.0
    out, reversed_ = [], 0.0
    if need <= CENT:
        return out
    for x in newest_first(ctx.ex.receipts.get(po, [])):
        if id(x) in skip:
            continue
        if x.amount < 0:
            reversed_ -= x.amount
            continue
        cancel = min(reversed_, x.amount)
        reversed_ -= cancel
        amount = x.amount - cancel
        if amount <= CENT:
            continue
        take = round(min(amount, need), 2)
        out.append(Piece(x, take, round(amount, 2)))
        need = round(need - take, 2)
        if need <= CENT:
            break
    return out


def newest_first(rows: list[Receipt]) -> list[Receipt]:
    return sorted(rows, key=lambda x: (x.date or dt.date.min, x.doc), reverse=True)


# -- who owes what --------------------
@dataclass
class Used:
    """A GR, or a part of one, that counts for an invoice."""

    piece: Piece
    amount: float
    how: str  # "reference", "amount" or "oldest first"


NO_RECEPTOR = "No receptor in SAP"


@dataclass
class Part:
    """One person's part of one invoice."""

    item: Item
    billed: float
    lines: list[dict]
    month: int | None
    period: str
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

    @property
    def owed(self) -> float:
        return total(x.to_post for x in self.parts)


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
                    }
                )
        r = item.row
        period = cell_text(r.get("Service Period")) or cell_text(r.get("Description"))
    if len(groups) < 2 and len({g["owner"] for g in groups.values()}) < 2:
        return None
    return lines, groups, period


def _apply_grs(ctx: Context, ledger: Ledger) -> None:
    rest = []
    for piece in [x for po in ledger.pos for x in open_pieces(ctx, po)]:
        ref = norm_ref(piece.receipt.reference)
        target = next(
            (x for x in ledger.parts if len(inv := norm_ref(x.item.number)) >= 5 and inv in ref),
            None,
        )
        if target is None and ref and not re.search(r"\d{6,}", ref):
            month = usage_month(piece.receipt.reference)
            hits = [x for x in ledger.parts if month and x.month == month]
            target = hits[0] if len(hits) == 1 else None
        if target is None:
            rest.append(piece)
            continue
        target.existing = round(target.existing + piece.amount, 2)
        target.grs.append(Used(piece, piece.amount, "reference"))
    pool = []
    for piece in rest:
        same = next(
            (x for x in ledger.parts if abs(x.billed - piece.amount) <= CENT and x.existing < CENT),
            None,
        )
        if same:
            same.existing = round(same.existing + piece.amount, 2)
            same.grs.append(Used(piece, piece.amount, "amount"))
        else:
            pool.append(piece)
    for piece in sorted(pool, key=lambda x: x.receipt.date or dt.date.min):
        amount = piece.amount
        for i, x in enumerate(ledger.parts):
            if x.short <= tolerance(x.billed):
                continue
            take = round(min(amount, x.short), 2)
            x.existing = round(x.existing + take, 2)
            x.grs.append(Used(piece, take, "oldest first"))
            amount = round(amount - take, 2)
            if amount <= CENT:
                break
            later = next(
                (y for y in ledger.parts[i + 1 :] if y.billed - y.existing > tolerance(y.billed)),
                None,
            )
            if not later or amount < CARRY * (later.billed - later.existing):
                x.over = round(x.over + amount, 2)
                break
    for x in ledger.parts:
        if x.existing > x.billed + tolerance(x.billed):
            x.over = round(x.over + x.existing - x.billed, 2)
            _trim(x, x.existing - x.billed)
            x.existing = x.billed
        x.to_post = x.short if x.short > tolerance(x.billed) else 0.0


def _trim(part: Part, extra: float) -> None:
    """Takes what is over the bill off the last GRs, so the ones shown add up to the bill."""
    for used in reversed(part.grs):
        cut = min(used.amount, extra)
        used.amount = round(used.amount - cut, 2)
        extra = round(extra - cut, 2)
        if extra <= CENT:
            break


def _room(ctx: Context, ledger: Ledger) -> None:
    known = [ctx.po[po] for po in ledger.pos if po in ctx.po]
    ledger.room = total(max(p["N"] - p["D"], 0) for p in known if p["usable"])
    ledger.blocked = [p["po"] for p in known if not p["usable"]]
    ledger.missing = [po for po in ledger.pos if po not in ctx.po]
    gap = ledger.owed - ledger.room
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
        if not q["unconverted"] or str(q["supplier"] or "") != ledger.vendor_id:
            continue
        status = "/".join(q["statuses"])
        if same_owner(q["created_by"], ledger.owner) and "cancel" not in status.lower():
            ledger.coming_refs.append(num)
            ledger.coming.append(f"PR {num} ({fmt(q['total'], q['currency'])})")


def shared_ledgers(ctx: Context, items: dict[int, Item]) -> list[Ledger]:
    ledgers: dict[tuple[str, str], Ledger] = {}
    for item in items.values():
        r = item.row
        if r["_net"] <= 0 or item.netted_with or r["_status"] not in ("Pending", "Ready to Record"):
            continue
        found = _parts_of(ctx, item)
        if not found:
            continue
        lines, groups, period = found
        vid = cell_text(r.get("Vendor ID"))
        for key, g in groups.items():
            ledger = ledgers.setdefault(
                (vid, key),
                Ledger(
                    vid,
                    cell_text(r.get("Vendor Name")),
                    key,
                    g["owner"],
                    g["coding"],
                    (cell_text(r.get("Currency")) or "USD").upper(),
                ),
            )
            ledger.pos += [po for po in g["pos"] if po not in ledger.pos]
            mine = [x for x in lines if x["group"] == key]
            ledger.parts.append(
                Part(item, total(x["amount"] for x in mine), mine, usage_month(period), period)
            )
    for ledger in ledgers.values():
        ledger.parts.sort(key=lambda x: (x.date or dt.date.max, x.item.number))
        _apply_grs(ctx, ledger)
        _room(ctx, ledger)
        for x in ledger.parts:
            for g in ctx.grs_elsewhere(x.item.row, set(ledger.pos) | set(x.item.pos)):
                if same_owner(g["by"], ledger.owner):
                    ledger.misposted.append(g | {"row": x.item.row["_row"]})
    return list(ledgers.values())
