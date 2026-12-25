"""A person's word on whose a line of a shared invoice is (``ap-lines.json``).

One rule gives one line, whole, to a person and their PO. The ``ap-matching`` skill has the same
rules (``rule_for`` and ``give_lines`` there), so change both.
"""

from __future__ import annotations

import re
import unicodedata

from ap.model import LineRule

from .context import Context, Item, Note
from .loading import WAITING
from .util import CENT, as_date, cell_text, fmt, is_po, total, unique

NO_RECEPTOR = "No receptor in SAP"

_MONTH = (
    r"(?:jan(?:uary|vier)?|feb(?:ruary)?|fev(?:rier)?|mar(?:ch|s)?|apr(?:il)?|avr(?:il)?|may|mai"
    r"|june?|juin|july?|juil(?:let)?|aug(?:ust)?|aout|sept?(?:ember|embre)?|oct(?:ober|obre)?"
    r"|nov(?:ember|embre)?|dec(?:ember|embre)?)\b\.?"
)
_NUMBER = r"\d[\d.,]*"
_HOUR = r"(?:hours?|hrs?|h|heures?)"
_UNIT = (
    rf"(?:{_HOUR}|days?|(?<=\s)d|jours?|j|weeks?|wks?|semaines?|months?|mois"
    r"|units?|unites?|pcs?|pieces?)"
)
# hours, days, a quantity or a date; a number alone can be a site, so it is none of them
_MEASURE = re.compile(
    rf"{_NUMBER}\s*h\s*\d\d\b|{_NUMBER}\s*{_UNIT}\b"
    rf"|\b(?:qty|quantity|qte|x)[\s.:]*{_NUMBER}|{_NUMBER}\s*x\b"
    r"|\b20\d\d[-/.]\d{1,2}(?:[-/.]\d{1,2})?\b|\b\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}\b"
    r"|\b\d{1,2}[-/.]20\d\d\b|\b20\d\d\b"
    rf"|\b{_MONTH}\s*\d+|\b\d+\s*{_MONTH}"
)
_AROUND = re.compile(
    rf"{_MONTH}|{_NUMBER}|\b(?:at|to|and|of|per|a|au|du|et|usd|cad|{_HOUR})\b"
    r"|[\s.,:;/@*&+$–—-]"
)


def line_name(name) -> str:
    """The line's name to compare: without case, accents, spaces, and what changes every month,
    the hours, days, quantity or date in brackets. "(Boston)" stays: it tells two lines apart."""
    text = unicodedata.normalize("NFKD", str(name or ""))
    text = "".join(c for c in text if not unicodedata.combining(c)).casefold()

    def bracket(m: re.Match) -> str:
        left, found = _MEASURE.subn(" ", m[1])
        return " " if found and not _AROUND.sub("", left) else m[0]

    end = r"(?=\s*(?:[(\[][^()\[\]]*[)\]]\s*)*$)"  # only what the name ends with
    short = "".join(re.sub(r"[(\[]([^()\[\]]*)[)\]]" + end, bracket, text).split())
    return short or "".join(text.split())


def same_text(a, b) -> bool:
    return "".join(str(a or "").split()).casefold() == "".join(str(b or "").split()).casefold()


def rules_for(
    ctx: Context, item: Item, name: str, account: str = "", on: str = "", undone: bool = False
) -> list[LineRule]:
    """Every rule about this line, the one that counts last: one for this invoice before one from
    now on, then the newest. An account number in the rule decides, else the line's name
    (``line_name``). ``on``: the line's PO, when the invoice has its name on several. ``undone``:
    also the ones that were taken back."""
    rules = [*ctx.line_rules, *(ctx.undone_rules if undone else [])]

    def fits(x: LineRule) -> bool:
        if x.vendor_id.strip() != cell_text(item.row.get("Vendor ID")):
            return False
        if x.account.strip():
            if not same_text(x.account, account):
                return False
        elif line_name(x.item) != line_name(name):
            return False
        if on and x.from_po and now_on(ctx, x.from_po) != on:
            return False
        if x.invoice.strip():
            return x.invoice.strip() == item.number
        day = as_date(item.row.get("Invoice Date"))
        return x.since is not None and day is not None and day >= x.since

    found = [(bool(x.invoice.strip()), x.at.timestamp(), k, x)
             for k, x in enumerate(rules) if fits(x)]  # fmt: skip
    return [x[3] for x in sorted(found, key=lambda x: x[:3])]


def rule_for(ctx: Context, item: Item, rules: list[LineRule]) -> LineRule | None:
    """The one of ``rules_for`` that counts. A recorded invoice only follows one that its own
    PR/PO cell shows; which split it was recorded with stays a guess (``may_be_on``)."""
    if not waiting(item):
        cell = cell_text(item.row.get("PR/PO"))
        rules = [x for x in rules if x.po in cell or now_on(ctx, x.po) in cell]
    return rules[-1] if rules else None


def waiting(item: Item) -> bool:
    return item.row["_status"] in WAITING


def may_be_on(
    ctx: Context, item: Item, x: dict, was: str, name: str, account: str = "", on: str = ""
) -> None:
    """A line of an invoice recorded since the exports: nobody knows which rule counted then. So
    it may have used the GR of its own PO and of every PO a rule names, also an undone one."""
    if waiting(item):
        return
    rules = rules_for(ctx, item, name, account, on, undone=True)
    refs = unique([was, *(now_on(ctx, r.po) for r in rules)])
    now = now_on(ctx, x["rule"].po) if x["rule"] else was
    for po in filter(is_po, refs if len(refs) > 1 else []):
        item.may_use[po] = round(item.may_use.get(po, 0.0) + (x["amount"] if po != now else 0), 2)


def now_on(ctx: Context, ref: str) -> str:
    """The PO a PR became, when that is one PO; else the number itself."""
    q = ctx.pr.get(ref)
    return q["pos"][0] if q and len(q["pos"]) == 1 and not q["unconverted"] else ref


def first_last(person: str) -> str:
    words = person.upper().split()
    return " ".join(unique([words[0], words[-1]])) if words else ""


def _spelled(ctx: Context, person: str, ref: str) -> str:
    """The name as SAP's PO or the tracker has it, when that is the same person."""
    known = [ctx.owner_for(ref), *ctx.people]
    return next((n for n in known if first_last(n) == first_last(person)), " ".join(person.split()))


def group_for(rule: LineRule, ref: str, known: dict[str, tuple[str, str]]) -> str:
    """The group the line joins: that person's own on the PO, else a new one. ``known``: each
    group's (PO, owner)."""
    for key, (po, owner) in known.items():
        if po == ref and first_last(owner) == first_last(rule.person):
            return key
    return f"{ref} {first_last(rule.person)}"


def add_group(ctx: Context, groups: dict, key: str, rule: LineRule, ref: str) -> None:
    groups.setdefault(
        key,
        {
            "owner": _spelled(ctx, rule.person, ref),
            "pos": [ref],
            "coding": ctx.coding(ref),
            "each": {},
            "given": True,
        },
    )


def say_given(ctx: Context, item: Item, lines: list[dict]) -> None:
    """A finding on the invoice, and the POs that more than one person may now be on."""
    for x in lines:
        rule = x.get("rule")
        if not rule:
            continue
        ref = now_on(ctx, rule.po)
        ctx.given_pos.add(ref)
        ctx.given_on.setdefault(item.row["_row"], set()).add(ref)
        item.notes.append(
            Note(
                "line_given",
                f"You gave {x['item']} ({fmt(x['amount'])}) to {rule.person} on "
                f"{'PO' if is_po(ref) else 'PR'} {ref}.",
                po=ref if is_po(ref) else "",
                who=rule.person,
            )
        )
        if not is_po(ref) and ref not in [num for num, _ in item.prs]:
            item.prs.append((ref, ctx.pr.get(ref)))


def became(ref: str, pos: list[str]) -> str:
    if len(pos) == 1:
        return f"PR {ref} became PO {pos[0]}, but not all of it yet. Choose the PO instead."
    return f"PR {ref} became POs {', '.join(pos[:-1])} and {pos[-1]}. Choose one."


def problems(ctx: Context, item: Item, ref: str) -> list[str]:
    """Why the PO or PR a person named may not do, in words. That it is full, waiting for approval
    or not in the PO list is said for every share."""
    if not is_po(ref):
        if ref not in ctx.pr:
            return [f"PR {ref} is in neither requisition export. Check the number."]
        if pos := ctx.pr[ref]["pos"]:
            return [became(ref, pos)]
        return [f"PR {ref} is not a PO yet, so no GR can be posted on it yet."]
    p = ctx.po.get(ref)
    if not p:
        return []
    out = [n.text for n in ctx.po_checks(ref, item.row)[0]]
    if ctx.closed(p["wbs"]):
        out.append(f"PO {ref} is on a closed WBS, so it takes no more invoices.")
    return out


def _lines(ctx: Context, item: Item) -> list[dict]:
    """The lines of an invoice split by PO, as Shared Invoices names them. What the named lines of
    a PO leave out of its share is a line too, so that nothing is lost."""
    known = [x | {"on": now_on(ctx, x.get("ref"))} for x in ctx.items.get(item.number) or []]
    prs = {num for num, _ in item.prs}
    out = []

    def add(name, page, amount, on):
        out.append({"item": name, "account": "", "page": page, "amount": amount, "on": on})

    for po, amount in item.split.shares.items():
        whole = f"Share on PO {po}"
        mine = [] if rules_for(ctx, item, whole) else [x for x in known if x["on"] == po]
        for x in mine:
            add(x["item"] or f"PO {po}", x["page"], x["amount"], po)
        rest = round(amount - total(x["amount"] for x in mine), 2)
        if abs(rest) > CENT:
            add(f"Rest of PO {po}" if mine else whole, None, rest, po)
    for x in known:
        if x["on"] in prs and x["on"] not in item.split.shares:
            add(x["item"], x["page"], x["amount"], x["on"])
    return out


def _may_be_whole(ctx: Context, item: Item, lines: list[dict]) -> None:
    """The same for a share that a rule moved as a whole and now is seen by its lines, or the
    other way round."""
    known = ctx.items.get(item.number) or []
    for po, amount in item.split.shares.items():
        whole = f"Share on PO {po}"
        as_one = next((x for x in lines if x["item"] == whole), None)
        if not as_one:
            may_be_on(ctx, item, {"amount": amount, "rule": None}, po, whole)
        for x in known if as_one else []:
            if now_on(ctx, x.get("ref") or "") == po:
                line = {"amount": x["amount"], "rule": as_one["rule"]}
                may_be_on(ctx, item, line, po, x["item"] or f"PO {po}")


def give_lines(ctx: Context, item: Item, period: str) -> bool:
    """Moves the lines of an invoice split by PO (consultants) that a rule gives to someone else.
    False when no rule is about it, and then nothing changed."""
    split = item.split
    if not split or not (ctx.line_rules or (ctx.undone_rules and not waiting(item))):
        return False
    lines = _lines(ctx, item)
    for x in lines:
        same = {y["on"] for y in lines if line_name(y["item"]) == line_name(x["item"])}
        on = x["on"] if len(same) > 1 else ""
        x["rule"] = rule_for(ctx, item, rules_for(ctx, item, x["item"], on=on))
        x["was"] = x["from_po"] = x["on"]
        may_be_on(ctx, item, x, x["on"], x["item"], on=on)
    _may_be_whole(ctx, item, lines)
    given = [x for x in lines if x["rule"]]
    if not given:
        return False
    shares, no_po = dict(split.shares), split.no_po
    for x in given:
        ref = now_on(ctx, x["rule"].po)
        if x["on"] in split.shares:
            shares[x["on"]] = round(shares[x["on"]] - x["amount"], 2)
        else:
            no_po = round(no_po - x["amount"], 2)
        if is_po(ref):
            shares[ref] = round(shares.get(ref, 0.0) + x["amount"], 2)
        else:
            no_po = round(no_po + x["amount"], 2)
    left = {x["on"] for x in lines if not x["rule"]} | {now_on(ctx, x["rule"].po) for x in given}
    gone = {x["on"] for x in given} - left
    for num, _ in item.prs:  # part of the PR's amount may have no name on the invoice
        read = total(a or 0 for ref, a, _ in ctx.splits.get(item.number, []) if ref == num)
        if abs(read - total(x["amount"] for x in given if x["on"] == num)) > CENT:
            gone.discard(num)
    item.prs = [(num, q) for num, q in item.prs if num not in gone]
    split.shares = {po: a for po, a in shares.items() if po not in gone}
    split.no_po = no_po
    now = [ref for x in given if is_po(ref := now_on(ctx, x["rule"].po))]
    item.pos = unique([po for po in item.pos if po not in gone] + now)

    groups: dict[str, dict] = {}
    owners = {po: (po, ctx.owner_for(po) or NO_RECEPTOR) for po in split.shares}
    for x in lines:
        if x["rule"]:
            ref = now_on(ctx, x["rule"].po)
            key = group_for(x["rule"], ref, owners)
            if key not in owners:
                add_group(ctx, groups, key, x["rule"], ref)
        else:
            key = ref = x["on"]
        if key in owners:
            new = {"owner": owners[key][1], "pos": [key], "coding": ctx.coding(key), "each": {}}
            groups.setdefault(key, new)
        elif not x["rule"]:
            continue  # on a PR that is not a PO yet: in no one's share, as before
        x["group"] = key
        each = groups[key]["each"]
        each[ref] = round(each.get(ref, 0.0) + x["amount"], 2)
    item.multi = {
        "lines": [x for x in lines if "group" in x], "groups": groups, "period": period,
    }  # fmt: skip
    say_given(ctx, item, lines)
    return True
