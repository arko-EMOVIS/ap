"""The answer for one invoice: its PR/PO and GR as SAP has them, in the tracker's notation, what
was found on the way, and what happens next."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .candidates import (
    PRINTED,
    Candidate,
    candidate_search,
    describe_ref,
    names_none,
    replacements,
    usual_po,
)
from .claims import LEANS, NO_MATCH, OTHER
from .context import Context, Item, Note
from .loading import VENDOR_SETUP
from .references import names_another
from .util import (
    CENT,
    as_date,
    cell_text,
    desc_overlap,
    fmt,
    fmt_date,
    money,
    no_amount,
    odd_amount,
    person,
    same_person,
    same_vendor_name,
    tolerance,
    unique,
)

# notes about room and GR that mean nothing once the PO is on a closed WBS
_OPEN_WBS_ONLY = {
    "running_low",
    "used_up",
    "short_po",
    "nothing_left",
    "no_gr",
    "partial_gr",
    "covered",
}
_WBS_DROPS = {
    "No GR",
    "Partial GR",
    "Older invoice first",
    "PO Running Low",
    "PO Used Up",
    "New PO Needed",
}


NO_AMOUNT = "Amount missing in the tracker"
ODD_TAX = "Tax not readable"
NAMES_NONE = "Credit memo names no invoice"
BOOKED = "GR not Yes but recorded"
NEEDS_MEMO = "Needs a credit memo"
NOTED_REPLACEMENT = "Replacement has a note"
LEFT_OVER = "GR may be from a credit memo"


@dataclass
class Step:
    """What happens next. ``kind``: ok, update, vendor, sap, wait, chase or check."""

    what: str
    kind: str
    who: str = ""


@dataclass
class Decision:
    item: Item
    prpo: str  # the PR/PO cell as it should read
    gr: str  # Yes, Partial, No or N/A
    notes: list[Note] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)
    chase: list[str] = field(default_factory=list)
    confidence: str = "High"
    open_gr: float | None = None
    variance: float | None = None
    left_after: float | None = None
    pos: list[str] = field(default_factory=list)
    candidates: list[Candidate] = field(default_factory=list)
    prpo_changed: bool = False
    gr_changed: bool = False
    room_unsure: bool = False  # nobody knows whether the PO has the room
    gr_unsure: bool = False  # the GR may be another invoice's: a person has to say
    noted: bool = False  # a number with a note was in the answer, so it is not ready
    guess: bool = False  # the answer rests on a suggestion that a person has to confirm
    gr_people: list[str] = field(default_factory=list)
    gr_short: list[str] = field(default_factory=list)  # those whose own PO cannot take their GR
    step: Step = field(default_factory=lambda: Step("", "ok"))

    def __post_init__(self) -> None:
        r = self.item.row
        self.flags = unique(f for f in self.flags if f)
        if self.no_vendor:  # nothing can be recorded for a vendor that is not in SAP
            self.flags = [f for f in self.flags if f != "Ready to Record"]
        self.chase = unique(c.strip() for c in self.chase if c and c.strip())
        self.now_prpo = cell_text(r.get("PR/PO"))
        self.now_gr = cell_text(r.get("GR"))
        self.prpo_changed = _same_form(self.now_prpo) != _same_form(self.prpo)
        now = (self.now_gr or "No").strip() or "No"
        # a GR of N/A stays when a person set it on an invoice with no PO
        self.gr_changed = now.lower() != (self.gr or "No").lower() and not (
            now == "N/A" and self.prpo in ("N/A", "")
        )

    row = property(lambda self: self.item.row["_row"])
    status = property(lambda self: self.item.row["_status"])
    no_vendor = property(lambda self: self.status == VENDOR_SETUP)
    net = property(lambda self: self.item.row["_net"])
    invoice = property(lambda self: cell_text(self.item.row.get("Invoice #")))
    vendor = property(lambda self: cell_text(self.item.row.get("Vendor Name")))
    vendor_id = property(lambda self: cell_text(self.item.row.get("Vendor ID")))
    currency = property(lambda self: (cell_text(self.item.row.get("Currency")) or "USD").upper())
    requestor = property(
        lambda self: person(cell_text(self.item.row.get("Requestor")).split(",")[0])
    )  # noqa: E501

    @property
    def is_pending(self) -> bool:
        """Pending, or that but for its vendor: its PR, PO and GR are looked for."""
        return self.status == "Pending" or self.no_vendor and not self.item.row["_matched"]

    def note(self, *kinds: str) -> Note | None:
        return next((n for k in kinds for n in self.notes if n.kind == k), None)


def _same_form(s) -> str:
    return re.sub(r"\s+", "", str(s or "")).replace(",", "/").upper()


def _or(items: list[str]) -> str:
    return " or ".join(items)


class _Working:
    """What ``decide`` builds up while it goes through an invoice's PRs and POs."""

    def __init__(self, ctx: Context, item: Item):
        self.ctx, self.item = ctx, item
        self.row = item.row
        self.cell = item.row["_cell"]
        self.net = item.row["_net"]
        self.cur = cell_text(item.row.get("Currency")).upper() or "USD"
        self.requestor = cell_text(item.row.get("Requestor"))
        self.notes: list[Note] = list(item.notes)
        self.flags: list[str] = []
        self.chase: list[str] = []
        self.confidence = "High"
        self.candidates: list[Candidate] = []

    def say(self, kind: str, text: str, **more) -> None:
        self.notes.append(Note(kind, text, **more))

    def has(self, kind: str) -> bool:
        return any(n.kind == kind for n in self.notes)

    def money(self, x: float) -> str:
        return fmt(x, self.cur)

    def pack(self, prpo: str, gr: str, **more) -> Decision:
        return Decision(
            self.item,
            prpo,
            gr,
            self.notes,
            self.flags,
            self.chase,
            self.confidence,
            candidates=self.candidates,
            **more,
        )


def decide(ctx: Context, item: Item) -> Decision:
    w = _Working(ctx, item)
    if no_amount(w.row):  # nothing to match, and not zero either
        if odd_amount(w.row):
            w.say("no_amount", "The tracker has no amount for this invoice, or it is text.")
            w.flags.append(NO_AMOUNT)
        else:
            w.say("no_amount", "AP cannot read this invoice's GST or QST in the tracker.")
            w.flags.append(ODD_TAX)
        now = cell_text(w.row.get("PR/PO")), cell_text(w.row.get("GR"))
        return w.pack(*now, pos=item.pos)
    for c in item.guess_mates:
        w.say(
            "credit_guess",
            f"AP's best guess is that credit memo {cell_text(c.get('Invoice #'))} at "
            f"{w.money(c['_net'])} is for this invoice, and then the GR only has to cover the net. "
            "The credit memo does not name its invoice: check it.",
        )
    if mates := [c for c in item.credit_mates if not any(c is g for g in item.guess_mates)]:
        named = ", ".join(f"{cell_text(c.get('Invoice #'))} at {w.money(c['_net'])}" for c in mates)
        w.say(
            "credit_mates",
            f"Record it together with credit memo {named}. The GR only has to cover the net.",
        )
    for c in item.open_memos:
        w.say(
            "credit_open",
            f"Credit memo {cell_text(c.get('Invoice #'))} at {w.money(c['_net'])} is on the same "
            "PO but does not name its invoice, so it is not taken off this one.",
        )
    if item.twin:
        w.flags.append("Entered twice")
    printed = None  # a PO printed on the invoice that can take it
    for ref in item.pdf_refs:
        if ref in item.pos or ref in w.cell.prs:
            w.say("pdf_same", f"The invoice PDF shows {ref}, the same as the tracker.", ref=ref)
            continue
        note, use = describe_ref(ctx, ref, w.row)
        w.notes.append(note)
        if ctx.feedback.get((item.number, use)) is not False:
            printed = printed or use
    if w.cell.kind == "na":
        w.notes = [Note("no_po_needed", "No PO is needed (N/A).")]
        return w.pack("N/A", cell_text(w.row.get("GR")) or "N/A")
    if item.booked:
        return _booked(w)
    if w.cell.kind in ("none", "other"):
        return _without_reference(w, printed)
    return _with_reference(w)


# -- no PR or PO in the tracker --------------------
def _printed_candidate(ctx: Context, po: str, r: dict) -> Candidate:
    p = ctx.po[po]
    return Candidate(
        type="PO",
        ref=po,
        score=PRINTED,
        status=p["status"],
        usable=p["usable"],
        value=p["N"],
        open_gr=max(ctx.free_gr(po, r), 0),
        left=max(ctx.val_left.get(po, p["left"]), 0),
        text=p["texts"],
        vendor=p["vendor"],
        receptor=p["receptor"],
        confidence="High",
        why=["it is printed on the invoice"],
    )


def _without_reference(w: _Working, printed: str | None) -> Decision:
    ctx, r, net = w.ctx, w.row, w.net
    if w.cell.kind == "other":
        w.say(
            "not_a_number",
            f"The PR/PO cell says {w.cell.raw.strip()}, which is not a PR or PO number.",
        )
    history = ctx.vendor_history(r)
    w.item.names_none = memo = names_none(ctx, r, net)
    w.candidates = usual_po(ctx, r) if memo else candidate_search(ctx, r, net)
    if printed:  # the invoice itself names a PO that can take it: that one first
        others = [] if memo else [c for c in w.candidates if c.ref != printed]
        w.candidates = [_printed_candidate(ctx, printed, r), *others]
    for po, _, words in unique_by_po(ctx.used_up.get(w.item.number, [])):
        w.say(
            "used_up_match",
            f"The invoice looks like PO {po} (both say "
            f"{', '.join(sorted(words)[:3])}), but that PO is fully invoiced. A new PR or PO is "
            "needed.",
            po=po,
        )
    top = w.candidates[0] if w.candidates else None
    if top and top.strong and top.type == "PO" and top.used_up:
        w.say(
            "possible",
            f"The invoice fits PO {top.ref}, but that PO is fully invoiced: it needs "
            "an increase or a new PR or PO.",
            po=top.ref,
        )
        prpo, gr = top.ref + "/ ", "No"
        w.flags.append("New PO Needed")
        w.chase.append(w.requestor)
        w.confidence = top.confidence
    elif top and top.strong:
        gr = "No"
        w.say(
            "possible",
            f"Possible {top.type} {top.ref}: {top.reason}. Check that it is for this "
            f"{'credit memo' if memo else 'invoice'}.",
            po=top.ref,
        )
        if top.type == "PO":
            prpo = top.ref + ("" if top.usable else "-PA")
            free = ctx.free_gr(top.ref, r)
            if top.usable and free + tolerance(net) >= net > 0:
                gr = "Yes"
                w.say(
                    "possible_gr",
                    f"PO {top.ref} has {w.money(free)} of unused GR, enough for the "
                    "invoice if this is its PO.",
                    po=top.ref,
                )
            w.chase.append(top.receptor if gr == "No" and top.usable else w.requestor)
        else:
            prpo = f"PR {top.ref}"
            w.chase.append(top.receptor or w.requestor)
        w.confidence = top.confidence
        w.flags.append("PO on invoice" if top.score >= PRINTED else "Possible PR/PO found")
    else:
        prpo, gr = "No", "No"
        if memo:
            w.say(
                "nothing",
                "This credit memo does not name its invoice, and AP cannot tell which PO it "
                "belongs to.",
            )
        elif top:
            w.confidence = "Medium" if top.confidence != "Low" else "High"
            if top.confidence != "Low":
                w.say(
                    "lead",
                    f"No clear PR or PO. The closest is {top.type} {top.ref}: {top.reason}.",
                    po=top.ref,
                )
            else:
                w.say("nothing", "No clear PR or PO was found in SAP.")
        elif any(
            p["company"] == r["_cc"]
            and (
                str(p["supplier"]) == cell_text(r.get("Vendor ID"))
                or same_vendor_name(r.get("Vendor Name"), p["vendor"])
            )
            for p in ctx.po.values()
        ):
            w.say("nothing", "No open PR or PO of this vendor fits the invoice.")
        else:
            w.say("nothing", "SAP has no PR or PO for this vendor.")
        w.flags.append("No PO")
        w.chase.append(w.requestor)
    for note in ctx.elsewhere_notes(r, set()):
        w.notes.append(note)
        w.flags.append("GR on wrong PO")
    if history:
        w.notes.append(history)
        if history.kind == "history_na" and prpo == "No":
            w.say("maybe_na", "If this one needs no PO either, the PR/PO cell should say N/A.")
    if prpo == "No" and cell_text(r.get("PR/PO")).strip() == "":
        prpo = ""  # blank stays blank
    d = w.pack(prpo, gr)
    d.guess = "Possible PR/PO found" in d.flags or "PO on invoice" in d.flags
    return d


def unique_by_po(rows):
    seen: dict[str, tuple] = {}
    for x in rows:
        seen.setdefault(x[0], x)
    return seen.values()


def _booked(w: _Working) -> Decision:
    """A credit memo with a Date Recorded and a GR that is not Yes. It is recorded, so AP asks for
    nothing and changes nothing: a person looks at the tracker's cell."""
    gr = cell_text(w.row.get("GR")).strip()
    w.say(
        "booked",
        f"This credit memo has a Date Recorded ({fmt_date(w.row.get('Date Recorded'))}), but its "
        f"GR is {gr or 'blank'}, not Yes. AP counts it as recorded. Check it in SAP and correct "
        "the tracker.",
    )
    w.flags.append(BOOKED)
    return w.pack(cell_text(w.row.get("PR/PO")), cell_text(w.row.get("GR")), pos=w.item.pos)


# -- a PR or PO in the tracker --------------------
def _with_reference(w: _Working) -> Decision:
    ctx, item, r, net, cur = w.ctx, w.item, w.row, w.net, w.cur
    guess = _fix_typos(w)
    pr_parts = _check_prs(w)
    guess |= bool(item.pr_swap)

    # each PO on its own share
    po_parts: list[str] = []
    results: list[str] = []
    replaced: dict[str, str] = {}
    blocked = used_by_other = False
    covered = short_total = 0.0
    pool = item.pool
    several = len([po for po in item.pos if po in ctx.po]) > 1 or bool(item.split)
    new_po_needed = w.cell.needs_more and not _now_enough(w)
    for po in item.pos:
        p = ctx.po.get(po)
        if not p:
            _not_in_list(w, po, results)
            po_parts.append(po)
            blocked = True
            continue
        probs, warns = ctx.po_checks(po, r)
        if probs:
            w.notes += probs
            w.flags.append("PO check failed")
            blocked = True
            w.confidence = "Low"
            w.candidates = candidate_search(ctx, r, net, exclude={po})
            if w.candidates and w.candidates[0].confidence != "Low":
                c = w.candidates[0]
                w.say("lead", f"{c.type} {c.ref} may be the right one: {c.reason}.", po=c.ref)
        w.notes += warns
        if warns:
            w.flags.append("Supplier ID differs")
        po_parts.append(po + ("" if p["usable"] else "-PA"))
        if ctx.closed(p["wbs"]):
            _replace_closed(w, po, replaced)
        elif p["closed_lines"]:
            lines = p["closed_lines"]
            w.say(
                "partly_closed",
                f"Line {', '.join(map(str, lines))} of PO {po} is on a closed WBS, so its GR and "
                "its room do not count.",
                po=po,
            )
        if not p["usable"]:
            w.say(
                "not_approved",
                f"PO {po} is waiting for approval, so no GR can be posted on it yet.",
                po=po,
            )
            w.flags.append("PO Pending Approval")
            w.chase.append(w.requestor)
        elif po in w.cell.pa:
            w.say("approved", f"PO {po} is approved now, so -PA comes off.", po=po)
        if item.netted_with:
            mate = item.netted_with
            number = cell_text(mate.get("Invoice #"))
            if item.guessed:
                w.say(
                    "credit_guess",
                    f"AP's best guess is that this credit memo is for invoice {number}: "
                    f"{w.money(round(mate['_net'] + net, 2))} net. It does not name its invoice: "
                    "check it.",
                    po=po,
                    ref=number,
                )
                results.append("Same as invoice")
                w.flags.append(NAMES_NONE)
                continue
            w.say(
                "netted",
                f"This credit memo is recorded together with invoice {number}: "
                f"{w.money(round(mate['_net'] + net, 2))} net.",
                po=po,
                ref=number,
            )
            results.append("Same as invoice")
            w.flags.append("Netted with invoice")
            continue
        if item.names_none:
            w.say(
                "credit_open",
                "This credit memo does not name its invoice, and AP cannot tell which invoice on "
                f"PO {po} it is for.",
                po=po,
            )
            results.append("Same as invoice")
            w.flags.append(NAMES_NONE)
            continue
        a = item.alloc.get(po)
        if not a or pool:
            continue
        if a["credit"]:
            covered += a["room"]
            results.append(_credit_memo(w, p, a))
            continue
        if several and abs(a["need"]) <= CENT:
            continue  # nothing of the invoice is on this PO, so it has no say
        if not p["usable"]:
            results.append("No")
            continue
        need, has, room, takes = a["need"], a["gr_before"], a["val_before"], a["takes"]
        if room <= tolerance(takes) and not several and takes > 0:
            used_by_other = True
            w.say(
                "nothing_left",
                f"PO {po} has nothing left for this invoice: older or ready "
                "invoices use it up. It needs its own PR or PO, or an increase.",
                po=po,
            )
            w.flags.append("New PO Needed")
            w.chase.append(w.requestor)
            results.append("No")
            continue
        to_cover = need
        sure_room = room - ctx.maybe_room.get(po, 0.0)
        fits = takes <= room + tolerance(takes)
        if sure_room < room and sure_room + tolerance(takes) < takes:
            if fits or sure_room <= max(tolerance(takes), CENT):  # else it is short either way
                _maybe_no_room(w, po, sure_room)
        if takes > room + tolerance(takes):
            new_po_needed = True
            room = max(room, 0)  # what the ones before took too much is theirs to ask for
            memo = ", with what its credit memo gives back," if po in ctx.memo_room else ""
            w.say(
                "short_po",
                f"PO {po} has only {fmt(room, cur)} left{memo} for {fmt(takes, cur)}, so "
                f"{fmt(round(takes - room, 2), cur)} needs another PR or PO.",
                po=po,
            )
            w.flags.append("New PO Needed")
            w.chase.append(w.requestor)
            to_cover = max(round(room - (takes - need), 2), 0)
        covered += min(has, to_cover)
        short = round(max(to_cover - has, 0), 2)
        tol = tolerance(to_cover)
        if need <= CENT < has and a["whole"]:  # the credit memo is as much as the invoice
            results.append("Yes")
            w.say("covered", f"The {fmt(has, cur)} of unused GR on PO {po} covers it.", po=po)
        elif to_cover <= CENT:
            results.append("No")
        elif a["batch"] and to_cover == need:  # a little short on all of it together
            results.append("Yes")
        elif has <= CENT or (has <= tol and short > tol):
            results.append("No")
            _why_no_gr(w, p)
        elif short <= tol:
            results.append("Yes")
            if short > 0:
                short_total += short
                w.say(
                    "covered",
                    f"The {fmt(has, cur)} of unused GR on PO {po} covers it. It is "
                    f"{fmt(short, cur)} short, within the tolerance.",
                    po=po,
                )
            else:
                what = "it" if to_cover == need else "what the PO can still take"
                w.say(
                    "covered",
                    f"The {fmt(has, cur)} of unused GR on PO {po} covers {what}.",
                    po=po,
                )
        else:
            results.append("Partial")
            short_total += short
            less = ", which is the invoice less its credit memo" if a["less"] else ""
            w.say(
                "partial_gr",
                f"{fmt(has, cur)} of unused GR on PO {po} counts for the {fmt(to_cover, cur)} "
                f"needed{less}, so {fmt(short, cur)} is missing.",
                po=po,
            )
            w.chase.append(p["receptor"])

    for note in ctx.elsewhere_notes(r, set(item.pos)):
        w.notes.append(note)
        w.flags.append("GR on wrong PO")
        w.chase.append(note.who)

    if pool:
        answer, short = _pooled(w, pool)
        results.append(answer)
        covered = min(pool["gr"], net)
        less = pool["value"] - pool["maybe"]
        if less + tolerance(net) < net <= pool["value"] + tolerance(net):
            _maybe_no_room(w, next(po for po in item.pos if po in ctx.maybe_room), less)
        if answer == "Partial":
            short_total = short
        new_po_needed |= pool["value"] + tolerance(net) < net
    if item.split:
        _say_split(w)
        if item.split.no_po > tolerance(net):
            new_po_needed = True
            w.flags.append("Part has no PO yet")

    # -- the GR answer
    judged = [x for x in results if x != "Same as invoice"]
    if "Same as invoice" in results:
        gr = cell_text(r.get("GR")).strip() or "No"  # judged with its invoice
    elif not judged:
        gr = "No"
    elif all(x == "Yes" for x in judged) and not new_po_needed:
        gr = "Yes"
    elif several and covered <= tolerance(net) and not pool:
        gr = "No"
    elif any(x in ("Yes", "Partial") for x in judged):
        gr = "Partial"
    else:
        gr = "No"
    if blocked and gr == "Yes":
        gr, w.confidence = "Partial", "Low"
    if item.split and not _split_adds_up(w, short_total) and gr == "Yes":
        gr = "Partial"
    unsure_gr = gr in ("Yes", "Partial") and _unsure_about_gr(w, gr, bool(real_pos(ctx, item)))
    taken_back = gr == "No" and cell_text(r.get("GR")).strip() == "Yes"
    if item.open_credit and (gr == "Partial" or taken_back):
        unsure_gr = True
        w.say(
            "claim_unsure",
            "A credit memo on the PO does not say which invoice it is for. Check that it is not "
            "for this one.",
        )
    if gr == "No" and cell_text(r.get("GR")).strip() in ("Yes", "Partial"):
        unsure_gr = unsure_gr or bool(ctx.doubt_on(r["_row"]))
    if several and gr == "Partial" and not pool:
        w.say(
            "covered_part",
            f"The unused GR covers {fmt(round(covered, 2), cur)} of "
            f"{fmt(net, cur)} across the POs.",
        )
    variance = -round(short_total, 2) if short_total > CENT and gr in ("Yes", "Partial") else None
    if item.unmatched_gr:
        w.flags.append("Unmatched GR on PO")
    if any(n.kind == OTHER for n in w.notes):
        w.flags.append("GR names another invoice")
    if item.unmatched_gr or unsure_gr:
        if w.confidence == "High":
            w.confidence = "Medium"
    if cell_text(r.get("GR")).strip().upper() == "N/A" and item.pos:
        w.say("gr_na", "The GR column says N/A, but an invoice with a PO needs Yes, Partial or No.")
        w.flags.append("GR N/A with a PO")

    real = [po for po in item.pos if po in ctx.po]
    left_after = round(sum(max(ctx.val_left.get(po, 0), 0) for po in real), 2) if real else None
    if len(real) == 1 and ctx.po[real[0]]["usable"] and not new_po_needed and not used_by_other:
        _running_low(w, real[0])

    # -- a closed WBS takes no invoices: show the replacement, and no GR counts
    closed = bool(replaced) or "Replacement PR needed" in w.flags
    if closed:
        po_parts = [replaced.get(x.replace("-PA", ""), x) for x in po_parts]
        gr, new_po_needed, variance = "No", False, None
        w.flags = [f for f in w.flags if f not in _WBS_DROPS]
        w.notes = [n for n in w.notes if n.kind not in _OPEN_WBS_ONLY]

    prpo = _notation(w, po_parts, pr_parts, used_by_other, new_po_needed, several)
    if closed:
        pass
    elif gr == "Yes" and not new_po_needed and not blocked and _needs_a_guess(w):
        w.flags.append(NEEDS_MEMO)
    elif gr == "Yes" and not new_po_needed and not blocked and w.has(LEANS):
        w.flags.append(LEFT_OVER)
    elif gr == "Yes" and not new_po_needed and not blocked:
        w.flags.append("Ready to Record")
    elif gr == "Partial":
        w.flags.append("Partial GR")
    elif (
        real
        and not blocked
        and not used_by_other
        and "PO Pending Approval" not in w.flags
        and "Same as invoice" not in results
    ):
        w.flags.append("No GR")
    d = w.pack(
        prpo,
        gr,
        open_gr=round(covered, 2) if real else None,
        variance=variance,
        left_after=left_after,
        pos=item.pos,
    )
    d.guess = guess
    d.room_unsure = w.has("room_unsure")
    d.gr_unsure = (unsure_gr or item.guessed or d.room_unsure) and not closed
    return d


def real_pos(ctx: Context, item: Item) -> list[str]:
    return [po for po in item.pos if po in ctx.po]


def _maybe_no_room(w: _Working, po: str, room: float) -> None:
    w.say(
        "room_unsure",
        f"A credit memo on PO {po} was recorded on the day of the SAP exports, and AP cannot tell "
        f"whether SAP's list has it already. Then only {w.money(max(round(room, 2), 0))} is left. "
        "Check the PO in SAP.",
        po=po,
    )


def _needs_a_guess(w: _Working) -> bool:
    """The tracker says Yes already, and the GR is only enough with a credit memo that does not
    name this invoice."""
    item = w.item
    a = item.alloc.get(item.pos[0]) if len(item.pos) == 1 else None
    if not w.row["_matched"] or not a or a["credit"] or not item.guess_mates:
        return False
    if a["takes"] - a["gr_before"] <= tolerance(a["takes"]):
        return False
    memo = cell_text(item.guess_mates[0].get("Invoice #"))
    w.say(
        "needs_memo",
        f"The GR is {w.money(a['gr_before'])}, which is only enough with that credit memo.",
        ref=memo,
    )
    return True


def _now_enough(w: _Working) -> bool:
    """The cell says "PO/ ", but its one PO has the room and the GR for all of it now."""
    item, a = w.item, w.item.alloc.get(w.item.pos[0]) if len(w.item.pos) == 1 else None
    return bool(
        a
        and not item.split
        and not item.prs
        and not a["credit"]
        and a["takes"] <= a["val_before"] + CENT
        and a["need"] <= a["gr_before"] + tolerance(a["need"])
    )


def _split_adds_up(w: _Working, short: float) -> bool:
    """The shares, the part with no PO and what is short may miss one tolerance together."""
    split, net = w.item.split, w.net
    gap = split.gap(w.row)
    if abs(gap) > tolerance(net) or not split.ties:
        added = round(sum(split.shares.values()) + split.no_po + split.credits, 2)
        if split.ties:
            text = (
                f"The amounts per PO add up to {w.money(added)}, but the invoice is "
                f"{w.money(money(w.row.get('Amount')))}, so GR is at most Partial."
            )
        else:
            text = (
                "The lines read on the PDF do not add up to its total, so GR is at most Partial. "
                "Check the PDF."
            )
        w.say("split_sum", text)
        w.flags.append("Split does not add up")
        return False
    missing = round(max(gap, 0) + max(split.no_po, 0) + short, 2)
    if missing > max(tolerance(net), CENT):
        if short <= CENT or missing > short + CENT or len(split.shares) > 1:
            w.say(
                "split_short",
                f"All together {w.money(missing)} of the invoice has no GR yet, which is more "
                "than the tolerance.",
            )
        return False
    return True


def _unsure_about_gr(w: _Working, gr: str, on_po: bool) -> bool:
    """The amounts fit, but something SAP needs is blank or could be another invoice's: then the
    GR is a suggestion, with the reason."""
    unsure = w.item.unsure_gr or (gr == "Yes" and w.item.unsure_yes)
    if not on_po:
        return unsure
    p = w.ctx.po[real_pos(w.ctx, w.item)[0]]
    if not cell_text(w.row.get("Currency")).strip():
        w.say(
            "unsure_currency",
            f"The tracker has no currency for this invoice, and PO {p['po']} is in "
            f"{p['currency']}. Check that the invoice is too.",
            po=p["po"],
        )
        unsure = True
    if w.has("supplier_name"):
        w.say(
            "unsure_vendor",
            f"The tracker has no vendor ID for this invoice, and PO {p['po']} is for "
            f"{p['vendor']}. Check that it is this vendor.",
            po=p["po"],
        )
        unsure = True
    return unsure


def _fix_typos(w: _Working) -> bool:
    """A mistyped PO number: the nearest real one stands in. True when that is only a guess."""
    ctx, item = w.ctx, w.item
    guess = False
    for bad, fixes in item.typos.items():
        w.flags.append("PO number looks wrong")
        if not fixes:
            w.say("typo", f"{bad} is not a PO number, and no close match was found.")
            w.confidence = "Medium"
            continue
        w.say("typo", f"{bad} is not a PO number. It looks like {_or(fixes)}.", po=fixes[0])
        po = fixes[0]
        same = str(ctx.po[po]["supplier"]) == cell_text(w.row.get("Vendor ID"))
        w.confidence = "High" if same else "Medium"
        guess |= not same or len(fixes) > 1
    return guess


def _check_prs(w: _Working) -> list[str]:
    """Each PR in the cell: did it become a PO, and if not, what is it waiting for."""
    _ctx, item, net, cur = w.ctx, w.item, w.net, w.cur
    parts = []
    for num, q in item.prs:
        if q is None:
            w.say("pr_missing", f"PR {num} is in neither requisition export. Check the number.")
            w.flags.append("PR not in exports")
            parts.append(f"PR {num}")
            w.confidence = "Low"
            continue
        if q["company"] != w.row["_cc"]:
            w.say(
                "pr_company",
                f"PR {num} is in company {q['company']}, but the invoice is in {w.row['_cc']}.",
            )
            w.flags.append("PR in another company")
            w.confidence = "Low"
        if q["pos"] and not q["unconverted"]:
            w.say(
                "pr_became", f"PR {num} became PO {', '.join(q['pos'])}.", po=q["pos"][0], ref=num
            )
            if any(num in g["pos"] for g in (item.multi or {"groups": {}})["groups"].values()):
                parts.append(f"PR {num}")  # a line was given to it, and which PO is not known
            continue
        if q["pos"]:
            n = len(q["unconverted"])
            w.say(
                "pr_partly",
                f"Part of PR {num} became PO {', '.join(q['pos'])}; {n} "
                f"{'line is' if n == 1 else 'lines are'} not a PO yet.",
                ref=num,
            )
        statuses = [s.lower() for s in q["statuses"]]
        total = fmt(q["total"], q["currency"] or cur)
        if all(s == "cancelled" for s in statuses):
            w.say("pr_cancelled", f"PR {num} is cancelled in SAP.", ref=num)
            w.flags.append("PR cancelled")
            w.chase.append(w.requestor)
        elif any(s.startswith("awaiting") for s in statuses):
            w.say("pr_waiting", f"PR {num} ({total}) is waiting for approval.", ref=num)
            w.flags.append("PR Pending Approval")
        elif "hold" in statuses:
            w.say("pr_waiting", f"PR {num} is on hold in SAP.", ref=num)
            w.flags.append("PR on Hold")
        else:
            by_hand = q["source"].startswith("Requisition")
            w.say(
                "pr_convert",
                f"PR {num} is approved but not a PO yet. "
                + (
                    "It is converted by hand once its vendor is assigned."
                    if by_hand
                    else "A Minor Purchasing PR converts on its own, so check it in SAP."
                ),
                ref=num,
            )
            w.flags.append("PR approved, no PO yet")
        if q["total"] and not item.pos:
            if q["total"] + tolerance(net) < net:
                w.say(
                    "pr_total",
                    f"PR {num} is {total}, less than the invoice ({fmt(net, cur)}).",
                    ref=num,
                )
            elif abs(q["total"] - net) > tolerance(net):
                w.say(
                    "pr_total",
                    f"PR {num} is {total} and the invoice {fmt(net, cur)}. The PR "
                    "may cover several invoices.",
                    ref=num,
                )
            if abs(q["total"] - net) > CENT:
                _exact_pr(w, num, q)
        parts.append(f"PR {item.pr_swap.get(num, num)}")
        mine = not q["created_by"] or same_person(w.requestor, q["created_by"])
        w.chase.append(w.requestor if mine else q["created_by"].title())
    return parts


def _exact_pr(w: _Working, num: str, q: dict) -> None:
    """The PR does not match the invoice, but another one like it does to the cent."""
    for other, x in w.ctx.pr.items():
        if other == num or x["company"] != q["company"] or abs(x["total"] - w.net) >= CENT:
            continue
        if all(s.lower() == "cancelled" for s in x["statuses"]):
            continue
        if (
            (x["supplier"] is not None and x["supplier"] == q["supplier"])
            or (x["vendor"] and q["vendor"] and same_vendor_name(x["vendor"], q["vendor"]))
            or desc_overlap(x["text"], q["text"])
        ):
            w.say(
                "pr_swap",
                f"PR {other} equals the invoice to the cent, PR {num} does not. "
                f"Check whether the tracker should say PR {other}.",
                ref=other,
            )
            w.flags.append("PR number may be wrong")
            w.confidence = "Medium"
            w.item.pr_swap[num] = other
            return


def _not_in_list(w: _Working, po: str, results: list[str]) -> None:
    """SAP's PO list has a saved filter, so a PO that is not in it may still exist: GRs in Material
    Documents prove it. Recent ones make the GR Partial, never No."""
    ctx, r = w.ctx, w.row
    got = [x for x in ctx.ex.receipts.get(po, []) if x.date]
    near = [x for x in ctx.near_po_numbers(po, r) if not ctx.stops(x, r)]
    text = f"PO {po} is not in today's PO list"
    if got:
        text += (
            f", but it has GRs (the last on {fmt_date(max(x.date for x in got))}). The "
            "list's filter probably leaves it out: add its year."
        )
    else:
        text += ", and it has no GR. Check the number."
    if near:
        text += f" It may be {_or(near)}."
    w.say("po_missing", text, po=po)
    w.flags.append("PO not in exports")
    if got:
        recent = round(sum(x.amount for x in got if (ctx.today - x.date).days <= 45), 2)
        now = cell_text(r.get("GR")).strip()
        if recent > CENT:
            results.append("Partial")
            w.say(
                "recent_gr",
                f"{w.money(recent)} of GR was posted on it in the last 45 days, so "
                "GR is Partial until the PO is in the list.",
                po=po,
            )
        elif now in ("Yes", "Partial"):
            results.append(now)  # nothing new to go on: the tracker stays
    w.confidence = "Low"
    alt = [c for c in candidate_search(ctx, r, w.net) if c.confidence != "Low"]
    if alt:
        c = alt[0]
        w.say("lead", f"{c.type} {c.ref} may be the current one: {c.reason}.", po=c.ref)
        w.candidates = alt


def _replace_closed(w: _Working, po: str, replaced: dict[str, str]) -> None:
    ctx = w.ctx
    w.flags.append("PO on closed WBS")
    w.chase.append(w.requestor)
    reps = replacements(ctx, ctx.po[po])
    says = f"PO {po} is on a closed WBS"
    if not reps:
        text = f"{says} and must be replaced. No replacement PR was found yet."
        w.say("closed", text, po=po)
        w.flags.append("Replacement PR needed")
    elif reps[0]["pos"]:
        new = ctx.po[reps[0]["pos"][0]]
        replaced[po] = new["po"] + ("" if new["usable"] else "-PA")
        w.say(
            "closed",
            f"{says}. PR {reps[0]['pr']} replaced it and is now PO {new['po']}"
            f"{'' if new['usable'] else ', waiting for approval'}.",
            po=po,
            ref=reps[0]["pr"],
        )
        ready = "Replacement PO ready" if new["usable"] else "Replacement PO pending approval"
        w.flags.append(ready)
    else:
        q = reps[0]["q"]
        replaced[po] = f"PR {reps[0]['pr']}"
        w.say(
            "closed",
            f"{says}. PR {reps[0]['pr']} ({fmt(q['total'], q['currency'] or w.cur)}) "
            "replaces it and is not a PO yet.",
            po=po,
            ref=reps[0]["pr"],
        )
        w.flags.append("Replacement PR pending")


def _credit_memo(w: _Working, p: dict, a: dict) -> str:
    """A credit memo on its own needs a GR reversal: SAP invoiced more than was received."""
    need, room, po = a["need"], a["room"], p["po"]
    if room + tolerance(need) >= need:
        when = as_date(w.row.get("Invoice Date"))
        back = [x.date for x in p["receipts"] if x.movement == 102 and x.date]
        after = [d for d in back if when and d >= when]
        text = f"The GR reversal for this credit memo is on PO {po}"
        if after:
            text += f", posted {fmt_date(after[-1])}."
        elif back:
            text += f", posted {fmt_date(back[-1])}. That is before the credit memo: check it."
        else:
            text += ", but no reversal shows in Material Documents: check it."
        w.say("credit_ok", text, po=po)
        return "Yes"
    w.chase.append(p["receptor"])
    if room > CENT:
        w.say(
            "credit_part", f"Only {w.money(room)} of {w.money(need)} is reversed on PO {po}.", po=po
        )
        return "Partial"
    w.say(
        "credit_none", f"This credit memo needs a GR reversal of {w.money(need)} on PO {po}.", po=po
    )
    return "No"


def _why_no_gr(w: _Working, p: dict) -> None:
    po = p["po"]
    if p["over_inv"] > CENT and p["open_gr"] <= CENT:
        w.say(
            "over_invoiced",
            f"PO {po} is invoiced {w.money(p['over_inv'])} more than it received.",
            po=po,
        )
        w.flags.append("PO Over-Invoiced")
    elif w.has("claim_given"):
        w.flags.append("Older invoice first")
    elif any(n.kind in (OTHER, NO_MATCH) and n.po == po for n in w.notes):
        pass  # said already whose it is, or that it is not known
    elif p["open_gr"] > CENT:
        refs = unique(
            u.piece.reference
            for t in w.ctx.takers
            for u in t.got
            if u.piece.po == po and names_another(u.piece.reference, w.item.number)
        )
        named = f" (reference {', '.join(refs[:3])})" if refs else ""
        w.say(
            "older_first",
            f"PO {po} has {w.money(p['open_gr'])} of unused GR, but it counts for "
            f"other invoices on the PO{named}.",
            po=po,
        )
        w.flags.append("Older invoice first")
    else:
        last = f" The last GR was on {fmt_date(p['last_gr'])}." if p["last_gr"] else ""
        text = f"PO {po} has no unused GR.{last}" if last else f"PO {po} has no GR yet."
        w.say("no_gr", text, po=po)
    w.chase.append(p["receptor"])


def _pooled(w: _Working, pool: dict) -> tuple[str, float]:
    """Several POs and no amount per PO: judged on what they have together."""
    net = w.net
    w.say(
        "pooled",
        "The amount per PO is not known, so the POs are judged together. Check the "
        "split on the invoice.",
    )
    for po, (gr, value) in pool["per_po"].items():
        text = f"PO {po}: {w.money(gr)} of unused GR for this invoice, {w.money(value)} left."
        w.say("pooled_po", text, po=po)
    if pool["value"] + tolerance(net) < net:
        w.say(
            "short_po",
            f"The POs together have only {w.money(pool['value'])} left for "
            f"{w.money(net)}. Another PR or PO is needed.",
        )
        w.flags.append("New PO Needed")
    short = round(max(net - pool["gr"], 0), 2)
    if pool["gr"] <= tolerance(net):
        answer = "No"
    elif short <= tolerance(net) or pool["batch"]:
        answer = "Yes"
        w.say(
            "covered", f"The POs have {w.money(pool['gr'])} of unused GR together, which covers it."
        )
    else:
        answer = "Partial"
        w.say(
            "partial_gr",
            f"The POs have {w.money(pool['gr'])} of unused GR together for "
            f"{w.money(net)}, so {w.money(short)} is missing.",
        )
    w.chase.append(w.requestor)
    if w.confidence == "High":
        w.confidence = "Medium"
    return answer, short


def _say_split(w: _Working) -> None:
    split = w.item.split
    where = {
        "pdf": "the invoice PDF",
        "cloud_pdf": "the invoice PDF, less its credit memos",
        "sheet": f"the tracker's AWS PO Tracker sheet ({split.label})",
    }[split.source]
    each = ", ".join(f"{w.money(a)} on PO {po}" for po, a in split.shares.items())
    rest = f". {w.money(split.no_po)} has no PO yet" if split.no_po else ""
    w.say("split_from", f"Split from {where}: {each}{rest}.")


def _running_low(w: _Working, po: str) -> None:
    """Room for one or fewer more invoices like this one, on a PO that has had others."""
    net, queue = w.net, w.ctx.queue.get(po, [])
    if net <= 0:
        return
    at = next((i for i, (k, _) in enumerate(queue) if k == w.row["_row"]), None)
    later = sum(n for _, n in queue[at + 1 :]) if at is not None else 0
    left = round(w.ctx.val_left.get(po, 0) + later, 2)  # right after this invoice
    if w.ctx.po[po]["I"] <= CENT and len(queue) <= 1:
        return
    if left <= tolerance(net):
        w.say("used_up", f"This invoice uses up PO {po}.", po=po)
        w.flags.append("PO Used Up")
    elif left < 2 * net - tolerance(net):
        n = int((left + tolerance(net)) // net)
        room = "less than one more invoice" if n == 0 else "about 1 more invoice"
        w.say(
            "running_low",
            f"PO {po} is running low: {w.money(left)} left after this invoice, "
            f"room for {room} like it.",
            po=po,
        )
        w.flags.append("PO Running Low")


def _notation(w: _Working, po_parts, pr_parts, used_by_other, new_po_needed, several) -> str:
    """The PR/PO cell as the AP team writes it. "PO/ " says that the PO is not enough."""
    if used_by_other and not pr_parts:
        _look_for_rest(w)
        return "/".join(po_parts) + "/ "
    parts = po_parts + pr_parts
    if not parts:
        return w.cell.raw
    out = (", " if len(po_parts) > 2 else "/").join(parts)
    if new_po_needed and not pr_parts:
        _look_for_rest(w)
        if not several:
            out += "/ "
    return out


def _look_for_rest(w: _Working) -> None:
    found = candidate_search(w.ctx, w.row, w.net, exclude=set(w.item.pos))
    found = [c for c in found if c.confidence != "Low"]
    if found:
        c = found[0]
        w.say("lead", f"For the rest, {c.type} {c.ref} may fit: {c.reason}.", po=c.ref)
        w.candidates = found


# -- what happens next --------------------
def next_step(d: Decision) -> Step:
    f = set(d.flags)
    asked = d.requestor
    if d.no_vendor:
        return Step("Vendor needs to be set up in SAP", "vendor", asked)
    if NO_AMOUNT in f:
        return Step("Enter the amount in the tracker", "update")
    if ODD_TAX in f:
        return Step("Correct the GST or QST in the tracker", "update")
    who = person(d.chase[0]) if d.chase else asked
    if asked and who and asked.split()[-1].lower() == who.split()[-1].lower():
        who = asked  # the same person, spelled another way in SAP
    if "GR on wrong PO" in f:
        note = d.note("gr_wrong_po")
        poster = note.who if note else who
        for n in cell_text(d.item.row.get("Requestor")).split(","):
            if poster and n.strip() and n.split()[-1].lower() == poster.split()[-1].lower():
                poster = n.strip()
        return Step("Move the GR to the right PO", "sap", poster)
    if BOOKED in f:
        return Step("Check the GR in the tracker, it has a Date Recorded", "check", "You")
    if NEEDS_MEMO in f:
        memo = d.note("needs_memo").ref
        what = f"Check that credit memo {memo} is for this invoice before recording it"
        return Step(what, "check", asked)
    if LEFT_OVER in f:
        return Step(
            "Check in SAP that the GR is for this invoice before recording it", "check", asked
        )
    if NAMES_NONE in f and (note := d.note("credit_guess")):
        return Step(f"Check that the credit memo is for invoice {note.ref}", "check", asked)
    if NAMES_NONE in f:
        return Step("Find out which invoice the credit memo is for", "check", asked)
    if "Netted with invoice" in f:
        note = d.note("netted")
        return Step(
            f"Record it with invoice {note.ref}" if note else "Record it with its invoice", "ok"
        )
    if NOTED_REPLACEMENT in f:
        return Step("Check the note on the replacement of this PO", "check", "You")
    if "Replacement PR needed" in f:
        return Step("Raise a replacement PR, the PO is on a closed WBS", "chase", asked)
    if "Replacement PR pending" in f:
        return Step("Get the replacement PR approved", "wait", asked)
    if "Replacement PO pending approval" in f:
        return Step("Get the replacement PO approved", "wait", asked)
    if "Replacement PO ready" in f:
        return Step("Post the GR on the replacement PO", "chase", asked)
    if "PO number looks wrong" in f or "PR number may be wrong" in f:
        return Step("Correct the PR/PO number in the tracker", "update")
    if d.room_unsure and "New PO Needed" not in f and d.gr == "Yes":
        return Step("Check the room on the PO in SAP", "check", asked)
    if d.gr_unsure and d.gr == "Yes" and d.status != "Ready to Record":
        if d.item.twin:
            return Step("Check that it is not entered twice", "check", asked)
        if d.note("unsure_currency"):
            return Step("Enter the currency in the tracker", "update")
        return Step("Check which invoice the GR is for", "check", who)
    if d.gr == "Yes" and "New PO Needed" not in f:
        return Step("Ready to record in SAP", "ok")
    if "Split does not add up" in f:
        return Step("Check the amounts per PO on the invoice", "check", asked)
    others = [n for n in d.gr_people if n not in d.gr_short]
    if d.gr_short and others and "New PO Needed" in f:  # only some of them need a new PO
        what = f"New PR or PO for {', '.join(d.gr_short)}, GR from {', '.join(others)}"
        return Step(f"{what}, see Shared Invoices", "chase", ", ".join(d.gr_people))
    if d.gr_people:
        what = (
            "Raise a new PR or PO"
            if "New PO Needed" in f
            else "Post the rest of the GR"
            if d.gr == "Partial"
            else "Post the GR"
        )
        return Step(f"{what}, see Shared Invoices", "chase", ", ".join(d.gr_people))
    if "PO Pending Approval" in f:
        return Step("Get the PO approved", "wait", asked)
    if "PR Pending Approval" in f or "PR on Hold" in f:
        return Step("Get the PR approved", "wait", asked)
    if "PR approved, no PO yet" in f:
        return Step("Convert the PR to a PO", "wait", asked)
    if "PR cancelled" in f:
        return Step("Raise a new PR, this one is cancelled", "chase", asked)
    if "New PO Needed" in f or "Part has no PO yet" in f:
        return Step("Raise a new PR or PO", "chase", asked)
    if "PO on invoice" in f or "Possible PR/PO found" in f:
        return Step(f"Confirm {_worded(d.prpo)}", "check", asked)
    if "No PO" in f and d.item.names_none:
        return Step("Find out which PO the credit memo is for", "check", asked)
    if "No PO" in f:
        return Step("Get a PR or PO", "chase", asked)
    if "Unmatched GR on PO" in f:
        return Step("Check which invoice the GR is for", "check", who)
    if "PO not in exports" in f or "PO check failed" in f:
        return Step("Check the PO in SAP", "check", asked)
    if d.gr == "Partial":
        return Step("Post the rest of the GR", "chase", who)
    if d.prpo == "N/A":
        return Step("Ready to record, no PO needed", "ok")
    return Step("Post the GR", "chase", who)


def _worded(prpo: str) -> str:
    return prpo if prpo.upper().startswith("PR") else f"PO {prpo}"
