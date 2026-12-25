"""Suggestions: PRs, POs and GRs that may belong to an invoice.

A suggestion needs evidence, never just "the same vendor with money left": the amount matches, the
number is printed on the invoice, or the invoice's words match the PO's text. POs idle for longer
than the settings say are left out unless the amount matches. Anything marked wrong is never
offered again, and nor is a number with a note.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field

from .claims import is_monthly
from .context import Context, Note
from .notation import candidate_notation
from .references import names, names_another
from .util import (
    CENT,
    as_date,
    cell_text,
    desc_overlap,
    fmt,
    fmt_date,
    is_po,
    is_pr,
    money,
    norm_words,
    person,
    same_person,
    same_vendor_name,
    tolerance,
)

USUAL_DAYS = 180  # the vendor's invoices that tell what its usual PO is
RECENT_GR_DAYS = 45
PRINTED = 99  # the score of a PO printed on the invoice itself


@dataclass
class Candidate:
    type: str  # "PO", "PR" or "GR" (a GR on another PO)
    ref: str
    score: int = 0
    status: str = ""
    usable: bool = False
    value: float = 0.0
    open_gr: float | None = None
    left: float | None = None
    text: str = ""
    vendor: str = ""
    receptor: str = ""
    amount_fit: bool = False
    words: set[str] = field(default_factory=set)
    pdf_words: set[str] = field(default_factory=set)
    used_up: bool = False
    confidence: str = "Low"
    usual: bool = False  # the PO of the vendor's usual invoice, for a credit memo
    why: list[str] = field(default_factory=list)  # short clauses, each a fact
    source: str = ""

    @property
    def notation(self) -> str:
        return candidate_notation(self.type, self.ref, self.status)

    @property
    def reason(self) -> str:
        return ", and ".join(self.why)

    @property
    def strong(self) -> bool:
        """Good enough to stand in the PR/PO cell, for a person to confirm."""
        return (
            self.usual
            or self.score >= PRINTED
            or self.confidence == "High"
            or (self.confidence == "Medium" and bool(self.amount_fit or self.pdf_words))
        )


def _cancelled(q: dict) -> bool:
    return all(s.lower() == "cancelled" for s in q["statuses"])


def replacements(ctx: Context, p: dict) -> list[dict]:
    """PRs, and the POs they became, that replace a PO on a closed WBS: same company, not on a
    closed WBS, with the same vendor or the same text. A total equal to what is left on the old PO
    counts most."""
    if p["po"] in ctx._replacements:
        return ctx._replacements[p["po"]]
    out = []
    left = max(p["left"], 0)
    name = norm_words(p["vendor"])
    for num, q in ctx.pr.items():
        if q["company"] != p["company"] or _cancelled(q) or ctx.closed(q["wbs"]):
            continue
        current = ctx.current(q["wbs"])
        if q["pos"] and not current:
            continue  # an old PR, converted long ago on an old WBS, replaces nothing
        same = (q["supplier"] is not None and q["supplier"] == p["supplier"]) or (
            q["vendor"] and same_vendor_name(q["vendor"], p["vendor"])
        )
        words = desc_overlap(q["text"], p["texts"])
        named = bool(name) and name[0] in q["text"].lower()
        if not (
            (same and (words or named))
            or len(words) >= 2
            or (current and (named or (words and not q["vendor"])))
        ):
            continue
        score = (3 if same else 0) + len(words) + (2 if current else 0)
        if left and abs(q["total"] - left) < CENT:
            score += 5
        pos = [x for x in q["pos"] if x in ctx.po and not ctx.closed(ctx.po[x]["wbs"])]
        out.append({"pr": num, "q": q, "score": score, "pos": pos})
    out.sort(key=lambda d: -d["score"])

    def noted(d: dict) -> str:
        return next((x for x in (d["pr"], *d["pos"][:1]) if x in ctx.noted), "")

    if out and (ref := noted(out[0])):
        ctx.noted_replacement[p["po"]] = ref
    out = [d for d in out if not noted(d)][:2]
    ctx._replacements[p["po"]] = out
    return out


def _belongs_elsewhere(ctx: Context, inv: str, ref: str, amount: float) -> bool:
    """Another invoice's cell names this number, and it was raised for that invoice's amount."""
    return any(k != inv and abs(amount - n) <= tolerance(n) for k, n in ctx.owned.get(ref, []))


def _po_candidates(ctx: Context, r: dict, net: float, exclude: set[str]) -> list[Candidate]:
    cc, vid, vname = r["_cc"], cell_text(r.get("Vendor ID")), r.get("Vendor Name")
    cur = cell_text(r.get("Currency")).upper()
    inv = cell_text(r.get("Invoice #")).strip()
    keywords = ctx.keywords.get(inv, "")
    words = f"{cell_text(r.get('Description'))} {keywords}"
    day = as_date(r.get("Invoice Date")) or ctx.today
    tol = tolerance(net)
    out = []
    for num, p in ctx.po.items():
        said = ctx.feedback.get((inv, num))
        if num in exclude or p["company"] != cc or (cur and p["currency"] != cur) or said is False:
            continue
        by_id = bool(vid) and (
            str(p["supplier"]) == vid or p["supplier"] in ctx.alias.get(vid, set())
        )
        if not (by_id or same_vendor_name(vname, p["vendor"])):
            continue
        if said is not True and _belongs_elsewhere(ctx, inv, num, p["N"]):
            continue
        open_gr = max(ctx.free_gr(num, r), 0)
        left = max(ctx.val_left.get(num, p["left"]), 0)
        # the PO's value counts only while the PO is untouched; a used PO must still have the room
        fresh = p["I"] <= CENT and not ctx.queue.get(num)
        gr_fit, left_fit = abs(open_gr - net) < CENT, abs(left - net) < CENT
        value_fit = fresh and abs(p["N"] - net) < CENT
        fit = net > 0 and (gr_fit or left_fit or value_fit)
        common = desc_overlap(words, p["texts"])
        pdf_common = desc_overlap(keywords, p["texts"])
        if not (fit or common or said):
            continue
        idle = (day - p["last_date"]).days if p["last_date"] else 0
        if not fit and not said and idle > ctx.setup.po_age_days:
            continue
        used_up = left <= CENT and open_gr <= CENT
        if not used_up and left + tol < net and not fit and not said and not pdf_common:
            continue  # not enough left, and only a word in common
        if used_up and not said:
            if pdf_common:  # the invoice belongs to this PO, but nothing is left: say so instead
                ctx.used_up.setdefault(inv, []).append((num, p["texts"], pdf_common))
            continue
        why, score = [], 0
        if said:
            score += 20
            why.append("you confirmed it")
        if gr_fit and net > 0:
            score += 5
            why.append("its unused GR equals the invoice")
        elif left_fit:
            score += 4
            why.append("what is left on it equals the invoice")
        elif value_fit:
            score += 4
            why.append("its value equals the invoice")
        if common:
            score += 2 * len(common) + 3 * len(pdf_common)
            why.append(_both_say(common, "PO"))
        if used_up:
            why.append("it is fully invoiced, so it needs an increase or a new PO")
        if by_id:
            score += 1
        else:
            why.append("it is the same vendor under another vendor ID")
        if left + tol < net:
            score -= 2
            why.append(f"it has only {fmt(left, cur)} left")
        c = Candidate(
            type="PO",
            ref=num,
            score=score,
            status=p["status"],
            usable=p["usable"],
            value=p["N"],
            open_gr=open_gr,
            left=left,
            text=p["texts"],
            vendor=p["vendor"],
            receptor=p["receptor"],
            amount_fit=bool(fit),
            words=common,
            pdf_words=pdf_common,
            used_up=used_up,
            why=why,
        )
        if ctx.closed(p["wbs"]):  # a closed WBS takes no invoices: point at the replacement
            reps = replacements(ctx, p)
            if not reps:
                ctx.leaves_out(ctx.noted_replacement.get(num, ""), r)
                continue
            _swap_for(ctx, c, reps[0])
            why.append(f"it replaces PO {num}, which is on a closed WBS")
            if ctx.feedback.get((inv, c.ref)) is False:
                continue
        out.append(c)
    return out


def _swap_for(ctx: Context, c: Candidate, rep: dict) -> None:
    if rep["pos"]:
        p = ctx.po[rep["pos"][0]]
        c.ref, c.status, c.usable, c.value = p["po"], p["status"], p["usable"], p["N"]
        c.open_gr, c.left, c.text = p["open_gr"], p["left"], p["texts"]
    else:
        q = rep["q"]
        c.type, c.ref, c.status, c.usable = "PR", rep["pr"], "/".join(q["statuses"]), False
        c.value, c.open_gr, c.left, c.text = q["total"], None, None, q["text"]


def _both_say(words: set[str], what: str) -> str:
    return f"the invoice and the {what} both say " + ", ".join(sorted(words)[:3])


def _pr_candidates(ctx: Context, r: dict, net: float) -> list[Candidate]:
    cc, vid, vname = r["_cc"], cell_text(r.get("Vendor ID")), r.get("Vendor Name")
    cur = cell_text(r.get("Currency")).upper()
    inv = cell_text(r.get("Invoice #")).strip()
    keywords = ctx.keywords.get(inv, "")
    words = f"{cell_text(r.get('Description'))} {keywords}"
    tol = tolerance(net)
    name = norm_words(vname)
    out = []
    for num, q in ctx.pr.items():
        said = ctx.feedback.get((inv, num))
        if q["company"] != cc or (cur and q["currency"] not in ("", cur)) or said is False:
            continue
        if _cancelled(q) or ctx.closed(q["wbs"]) or (q["pos"] and not q["unconverted"]):
            continue  # a fully converted PR is covered by its PO
        if said is not True and _belongs_elsewhere(ctx, inv, num, q["total"]):
            continue
        by_id = (
            bool(vid)
            and q["supplier"] is not None
            and (str(q["supplier"]) == vid or q["supplier"] in ctx.alias.get(vid, set()))
        )
        known = by_id or (bool(q["vendor"]) and same_vendor_name(vname, q["vendor"]))
        named = bool(name) and name[0] in q["text"].lower()
        fit = abs(q["total"] - net) <= tol or any(
            abs(money(x["Total value"]) - net) <= tol for x in q["unconverted"]
        )
        common = desc_overlap(words, q["text"])
        pdf_common = desc_overlap(keywords, q["text"])
        # a PR with no vendor yet: two words in common, or one name (written capitalised) read on
        # the PDF, when the PR is big enough and no other invoice's cell names it
        names = {
            w
            for w in pdf_common
            if re.search(
                rf"\b{re.escape(w[:1].upper() + w[1:])}\b|\b{re.escape(w.upper())}\b", keywords
            )
        }
        vendor_ok = (
            known
            or named
            or (
                not q["vendor"]
                and (
                    len(common) >= 2
                    or (
                        names
                        and q["total"] + tol >= net
                        and not any(k != inv for k, _ in ctx.owned.get(num, []))
                    )
                )
            )
        )
        if not said and not (vendor_ok and (fit or common)):
            continue
        why, score = [], 0
        if said:
            score += 20
            why.append("you confirmed it")
        if fit:
            score += 4
            why.append("its amount matches the invoice")
        if common:
            score += 2 * len(common)
            why.append(_both_say(common, "PR"))
        if named and not known:
            why.append("its text names the vendor")
        if same_person(r.get("Requestor"), q["created_by"]):
            score += 1
            why.append("the requestor raised it")
        out.append(
            Candidate(
                type="PR",
                ref=num,
                score=score,
                status="/".join(q["statuses"]),
                value=q["total"],
                text=q["text"],
                vendor=q["vendor"],
                receptor=q["created_by"],
                source=q["source"],
                amount_fit=fit,
                words=common,
                pdf_words=pdf_common,
                why=why,
            )
        )
    return out


def candidate_search(ctx: Context, r: dict, net: float, exclude=()) -> list[Candidate]:
    """The three best PRs or POs for an invoice with no reference, or not enough of one."""
    out = _po_candidates(ctx, r, net, set(exclude)) + _pr_candidates(ctx, r, net)
    for c in out:
        if c.score >= 20 or (c.amount_fit and c.words):
            c.confidence = "High"
        elif c.amount_fit or len(c.words) >= 2 or c.pdf_words:
            c.confidence = "Medium"
    out = [
        c for c in out
        if c.ref not in ctx.noted or (c.confidence != "Low" and not ctx.leaves_out(c.ref, r))
    ]  # fmt: skip
    out.sort(key=lambda c: -c.score)
    return out[:3]


def names_none(ctx: Context, r: dict, net: float) -> bool:
    """A credit memo that names no invoice: not by its number, and not on its PDF."""
    number = cell_text(r.get("Invoice #")).strip()
    if net >= 0 or (ctx.cloud_docs.get(number) or {}).get("original") or ctx.names_invoice(r):
        return False
    read, key = ctx.keywords.get(number, ""), ctx.vendor_key(r)
    return not any(
        x["_net"] > 0 and names(read, cell_text(x.get("Invoice #")).strip())
        for x in ctx.tracker.rows
        if read and ctx.vendor_key(x) == key
    )


def usual_po(ctx: Context, r: dict) -> list[Candidate]:
    """The PO of such a credit memo: the one a person confirmed, or else the one that the vendor's
    invoices of the last six months are on, when that is one PO for a recurring service (Arko, Dec
    2026). Nothing when they are on several, or when some need no PO or have only a PR."""
    number = cell_text(r.get("Invoice #")).strip()
    said = [c for c in candidate_search(ctx, r, r["_net"]) if ctx.feedback.get((number, c.ref))]
    if said:
        return said
    day, key = as_date(r.get("Invoice Date")) or ctx.today, ctx.vendor_key(r)
    recent, used = [], set()
    for x in ctx.tracker.rows:
        if x["_net"] <= CENT or x["_cc"] != r["_cc"] or ctx.vendor_key(x) != key:
            continue
        when = as_date(x.get("Invoice Date")) or as_date(x.get("Date Received")) or day
        if (day - when).days > USUAL_DAYS or x["_cell"].kind in ("none", "other"):
            continue
        cell = x["_cell"]
        recent.append(x)
        refs = set(cell.pos)
        for pr in cell.prs:
            refs |= set((ctx.pr.get(pr) or {}).get("pos") or [""])
        used |= refs or {""}
    po = next(iter(used)) if len(used) == 1 else ""
    p = ctx.po.get(po)
    if not p or not ctx.fits(po, r) or ctx.closed(p["wbs"]):
        return []
    if ctx.feedback.get((number, po)) is False:
        return []
    if p["last_date"] and (day - p["last_date"]).days > ctx.setup.po_age_days:
        return []
    recorded = ctx.tracker.recorded_on.get(po, [])
    if not (ctx.monthly.get(po) or is_monthly(p["texts"], recent, recorded)):
        return []
    if ctx.leaves_out(po, r):
        return []
    return [
        Candidate(
            type="PO",
            ref=po,
            status=p["status"],
            usable=p["usable"],
            value=p["N"],
            open_gr=max(ctx.free_gr(po, r), 0),
            left=max(ctx.val_left.get(po, p["left"]), 0),
            text=p["texts"],
            vendor=p["vendor"],
            receptor=p["receptor"],
            confidence="Medium",
            usual=True,
            why=["the usual invoice from this vendor is on this PO"],
        )
    ]


def gr_suggestions(
    ctx: Context, r: dict, pos: list[str], net: float, flags: list[str]
) -> list[Candidate]:
    """GRs that may belong to this invoice: one on its own PO that equals this invoice but went to
    an older one, or a recent one on another PO of the vendor that no invoice uses."""
    out = []
    vid, vname = cell_text(r.get("Vendor ID")), cell_text(r.get("Vendor Name"))
    inv = cell_text(r.get("Invoice #"))
    cur = (cell_text(r.get("Currency")) or "USD").upper()
    tol = tolerance(net)
    refused = ctx.feedback.get((inv, pos[0])) is False if pos else False
    if len(pos) == 1 and pos[0] in ctx.po and "Older invoice first" in flags and not refused:
        p = ctx.po[pos[0]]
        takers = [n for k, n in ctx.queue.get(pos[0], []) if k != r["_row"]]
        fits_other = any(abs(p["open_gr"] - n) <= tolerance(n) for n in takers)
        named = any(names_another(x.reference, inv) for x in ctx.unused(pos[0]))
        if p["open_gr"] > CENT and abs(p["open_gr"] - net) <= tol and not fits_other and not named:
            out.append(
                Candidate(
                    type="GR",
                    ref=pos[0],
                    status=p["status"],
                    value=p["open_gr"],
                    text=p["texts"],
                    usable=p["usable"],
                    vendor=p["vendor"],
                    receptor=p["receptor"],
                    amount_fit=True,
                    confidence="Medium",
                    source="own",
                    why=[
                        "the unused GR on this PO equals this invoice, not the older one it went to"
                    ],
                )
            )
    since = ctx.today - dt.timedelta(days=RECENT_GR_DAYS)
    for po in sorted(ctx.ex.receipts):
        p = ctx.po.get(po)
        if not p or po in pos or ctx.queue.get(po):
            continue
        if p["company"] != r["_cc"] or p["currency"] != cur or ctx.closed(p["wbs"]):
            continue
        got = [
            x
            for x in ctx.ex.receipts[po]
            if x.date
            and x.date >= since
            and x.amount > 0
            and any(p.receipt is x and p.left > CENT for p in ctx.unused(po))
            and not names_another(x.reference, inv)
        ]
        if not got:
            continue
        if not (str(p["supplier"]) == vid or same_vendor_name(vname, p["vendor"])):
            continue
        if p["open_gr"] <= CENT or ctx.feedback.get((inv, po)) is False:
            continue
        if p["last_date"] and (ctx.today - p["last_date"]).days > ctx.setup.po_age_days:
            continue
        spare = ctx.free_gr(po, r)
        if spare <= CENT:
            continue
        fit = abs(spare - net) <= tol
        words = desc_overlap(cell_text(r.get("Description")), p["texts"])
        if (not fit and not words) or ctx.leaves_out(po, r):
            continue
        when = max(x.date for x in got)
        why = [
            f"{person(got[-1].user) or 'someone'} posted it on {fmt_date(when)}, on another PO "
            "of this vendor that no invoice in the tracker uses"
        ]
        why.append("it equals the invoice" if fit else _both_say(words, "PO"))
        out.append(
            Candidate(
                type="GR",
                ref=po,
                status=p["status"],
                value=spare,
                left=max(p["left"], 0),
                text=p["texts"],
                usable=p["usable"],
                vendor=p["vendor"],
                receptor=p["receptor"],
                amount_fit=fit,
                words=words,
                confidence="High" if fit else "Medium",
                why=why,
                source="other",
            )
        )
    out.sort(key=lambda c: c.confidence != "High")
    return out[:3]


def describe_ref(ctx: Context, ref: str, r: dict) -> tuple[Note, str | None]:
    """What SAP says about a number printed on the invoice, and the PO to use, if there is one."""
    cur = cell_text(r.get("Currency")).upper() or "USD"
    says = f"The invoice PDF shows PO {ref}"
    if ref in ctx.noted:
        says = f"The invoice PDF shows {'PO' if is_po(ref) else 'PR'} {ref}"
        return Note("pdf", f"{says}. {ctx.why_left_out(ref)}", po=ref), None
    if is_po(ref):
        p = ctx.po.get(ref)
        if not p:
            return Note("pdf", f"{says}, which is not in today's PO list.", po=ref), None
        if ctx.closed(p["wbs"]):  # never offered, even when it is printed on the invoice
            reps = replacements(ctx, p)
            if reps and reps[0]["pos"]:
                then = f"Its replacement is PO {reps[0]['pos'][0]}."
            elif reps:
                then = f"Its replacement is PR {reps[0]['pr']}."
            else:
                then = "It needs a new PR."
            return Note("pdf", f"{says}, but it is on a closed WBS. {then}", po=ref), None
        probs, _ = ctx.po_checks(ref, r)
        if probs:
            why = " ".join(n.text for n in probs)
            return Note("pdf", f"{says}, but it does not fit: {why}", po=ref), None
        left = max(ctx.val_left.get(ref, p["left"]), 0)
        open_gr = max(ctx.free_gr(ref, r), 0)
        if left <= CENT and open_gr <= CENT:
            text = f"{says}, which is fully invoiced. A new PR or PO is needed."
            return Note("pdf", text, po=ref), None
        text = f"{says}: {fmt(left, cur)} left on it, {fmt(open_gr, cur)} of unused GR."
        return Note("pdf", text, po=ref), ref
    if is_pr(ref):
        q = ctx.pr.get(ref)
        says = f"The invoice PDF shows PR {ref}"
        if not q:
            return Note("pdf", f"{says}, which is in neither requisition export."), None
        if q["pos"]:
            told = [describe_ref(ctx, po, r) for po in q["pos"]]
            note, use = next((t for t in told if t[1]), told[0])
            then = note.text.replace("The invoice PDF shows PO", "That is now PO", 1)
            return Note("pdf", f"{says}. {then}", po=note.po), use
        return Note("pdf", f"{says} ({'/'.join(q['statuses'])}, {fmt(q['total'], cur)})."), None
    return Note(
        "pdf",
        f"The invoice PDF shows {ref}, which is not a PR or PO number. It may be the vendor's own.",
    ), None
