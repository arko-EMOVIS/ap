"""Flags and Ready to Record, worked out from the invoice and the SAP exports (AP_Plan.md §5).

Pure: takes the record's invoices and a loaded ``ExportSet``, returns plain data. The GR
arithmetic is the M2 engine (``ap.match_rules.match_invoices``: PR to PO through the requisition
exports, each PO's open GR shared oldest invoice first, the tolerance, GR Variance, receipts in
the PO's currency, over-invoiced POs and new POs needed). This module only

- turns a record ``Invoice`` (its lines, else its PR/PO cell) into the engine's input;
- runs every open invoice (Pending, Ready to Record) in one go, so they share each PO's open GR;
- turns the engine's answer into the §5 flags, one per line or PO where it is about one; and
- says whether the invoice is Ready to Record.

**Ready to Record** (hard rule 4) only when every line has its PO approved and its GR in place
by the calculation (the engine's GR = Yes, nothing for review, no new PO needed), or the whole
invoice needs no PO; the vendor has an SAP vendor ID; no §5 flag is raised; and no flag a person
or the import raised (manual, PDF Not Found, Several PDFs Match, Could Not Read, Not Reviewed,
Status Differs) is still on it. Anything missing, unreadable or in doubt leaves the invoice
Pending with a flag and a note. Nothing is guessed.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from ap import match_rules
from ap.exports import ExportSet, MixedPoError, PoSummary, summarize_pos
from ap.match_rules import MatchResult, PoMatch, gr_amount, match_invoices, parse_pr_po
from ap.naming import excel_amount_text
from ap.record import FlagCode, FlagFields, Invoice, InvoiceLine, Status
from ap.rules import CompanyRules, MatchingRules

# The statuses the program works out; Recorded, Paid and Void are never touched.
OPEN = (Status.PENDING, Status.READY)
# The flags this module raises and clears. Every other flag (a person's, the import's) is kept
# as it is and blocks Ready to Record until a person clears it.
COMPUTED: frozenset[FlagCode] = frozenset({
    FlagCode.VENDOR_NOT_SET_UP, FlagCode.NO_PO, FlagCode.PR_PENDING_APPROVAL,
    FlagCode.PO_PENDING_APPROVAL, FlagCode.NO_GR, FlagCode.PARTIAL_GR,
    FlagCode.PO_OVER_INVOICED, FlagCode.NEW_PO_NEEDED,
})


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class InvoiceFlags(_Model):
    """What the program works out for one open invoice."""

    invoice_id: int
    ready: bool
    flags: tuple[FlagFields, ...]  # the §5 flags it raises now (``COMPUTED`` codes only)
    kept: tuple[FlagFields, ...]  # the person's and the import's flags, kept as they are
    reasons: tuple[str, ...]  # plain sentences: why Ready, or why not
    result: MatchResult | None  # the engine's answer; None when it could not be asked

    @property
    def status(self) -> Status:
        return Status.READY if self.ready else Status.PENDING

    @property
    def all_flags(self) -> tuple[FlagFields, ...]:
        """What ``Store.set_flags`` gets: the kept flags, then the worked-out ones."""
        return self.kept + self.flags


class FlagRun(_Model):
    fresh: bool  # the exports are complete, have no problems and are today's
    po_problem: str = ""  # a PO whose lines disagree: the PO list is not used at all
    results: dict[int, InvoiceFlags]  # by invoice id, open invoices only


def kept_flags(flags: Iterable[FlagFields]) -> tuple[FlagFields, ...]:
    """The flags the program never clears: a person's (``manual``) and the import's."""
    out: list[FlagFields] = []
    for f in flags:
        plain = FlagFields(code=f.code, note=f.note, manual=f.manual)
        if (f.manual or f.code not in COMPUTED) and plain not in out:
            out.append(plain)
    return tuple(out)


def amount_text(value: Decimal) -> str:
    """1,234.50 or (1,234.50), as the AP spreadsheet writes it."""
    return excel_amount_text(value)


def exact_text(value: Decimal) -> str:
    """An amount as it is, never rounded: 5.45, or 5.44565 for a tolerance (0.5% of net) that
    is not whole cents, so "short 5.46, more than the tolerance" never reads as 5.45 vs 5.45."""
    if value == value.quantize(Decimal("0.01")):
        return excel_amount_text(value)
    return f"{abs(value).normalize():,f}" if value >= 0 else f"({abs(value).normalize():,f})"


def _key(invoice_id: int) -> str:
    return f"inv{invoice_id}"


def _line_ref(line: InvoiceLine) -> str | None:
    """A line's PO, else its PR in the PR/PO cell's words; None when it has neither."""
    if line.po and line.po.strip():
        return line.po.strip()
    if line.pr and line.pr.strip():
        return ("Minor PR " if line.minor_pr else "PR ") + line.pr.strip()
    return None


class MatchInput(_Model):
    """The engine's input for one invoice, or why there is none."""

    invoice: match_rules.Invoice | None
    problems: tuple[str, ...] = ()  # sentences: why the engine cannot be asked at all
    bare_lines: tuple[int, ...] = ()  # line numbers with no PR or PO (and not No PO Needed)


def match_input(inv: Invoice, companies: CompanyRules, rules: MatchingRules) -> MatchInput:
    """The engine's view of a record invoice.

    With lines, the lines decide: every line No PO Needed is "N/A"; otherwise their POs and
    PRs, joined as the PR/PO cell would hold them, and (several POs, every line with an amount)
    the amount per PO. Without lines, the PR/PO cell as typed. A line's amount is the part of
    the invoice its PO has to cover, so with several POs the amounts must add up to that
    (``gr_amount``: for 1320, the amount less GST and QST); if they do not, the engine says so.
    """
    problems: list[str] = []
    if not (inv.company or "").strip():
        problems.append("the invoice has no company")
    else:
        try:
            companies.by_code(inv.company or "")
        except KeyError:
            problems.append(f"company {inv.company} is not one AP works for")
    if inv.amount is None:
        problems.append("the invoice has no amount")
    pr_po: str | None = inv.pr_po
    split: tuple[tuple[str, Decimal], ...] | None = None
    bare: list[int] = []
    if inv.lines:
        lines = sorted(inv.lines, key=lambda ln: ln.line_no)
        not_needed = [ln for ln in lines if ln.no_po_needed]
        with_ref = [ln for ln in lines if not ln.no_po_needed and _line_ref(ln)]
        bare = [ln.line_no for ln in lines if not ln.no_po_needed and not _line_ref(ln)]
        if len(not_needed) == len(lines):
            pr_po = "N/A"
        elif not_needed:
            problems.append(
                "some lines need no PO and others have one; AP does not work out the GR of such "
                "an invoice yet, so a person checks it")
        elif not with_ref:
            pr_po = None
        else:
            refs = list(dict.fromkeys(_line_ref(ln) or "" for ln in with_ref))
            pr_po = " / ".join(refs)
            only_pos = all(ln.po and ln.po.strip() for ln in with_ref)
            if len(refs) > 1 and only_pos and not bare and all(
                    ln.amount is not None for ln in with_ref):
                per_po: dict[str, Decimal] = {}
                for ln in with_ref:
                    po = (ln.po or "").strip()
                    per_po[po] = per_po.get(po, Decimal(0)) + (ln.amount or Decimal(0))
                split = tuple(per_po.items())
    if problems:
        return MatchInput(invoice=None, problems=tuple(problems), bare_lines=tuple(bare))
    assert inv.amount is not None and inv.company is not None
    return MatchInput(
        invoice=match_rules.Invoice(
            key=_key(inv.id), company=inv.company.strip(), vendor_id=inv.vendor_id,
            invoice_number=inv.invoice_number or f"(no number, #{inv.id})",
            invoice_date=inv.invoice_date, date_received=inv.date_received,
            currency=inv.currency, amount=inv.amount, gst=inv.gst, qst=inv.qst,
            pr_po=pr_po, split=split,
        ),
        bare_lines=tuple(bare),
    )


_FIRST = date(1900, 1, 1)  # sorts a recorded claimant ahead of every open invoice


def _refs(inv: Invoice) -> str | None:
    """The PR/PO cell of an invoice's PO and PR lines (No PO Needed lines left out), else its
    PR/PO cell."""
    if not inv.lines:
        return inv.pr_po
    refs = [r for r in (_line_ref(ln) for ln in sorted(inv.lines, key=lambda ln: ln.line_no)
                        if not ln.no_po_needed) if r]
    return " / ".join(dict.fromkeys(refs)) or None


def _claimant(inv: Invoice, key: str, companies: CompanyRules, *, first: bool
              ) -> match_rules.Invoice | None:
    """An invoice that takes part in the sharing of its POs' open GR only to hold back its
    claim (its own answer is not used): the whole invoice amount on each of its POs (the
    cautious side). ``first``: it goes before every open invoice (it is already recorded).
    None when it has no company AP knows or no amount above zero."""
    if inv.amount is None or not (inv.company or "").strip():
        return None
    code = (inv.company or "").strip()
    try:
        company = companies.by_code(code)
    except KeyError:
        return None
    if gr_amount(company, inv.amount, inv.gst, inv.qst) <= 0:
        return None
    return match_rules.Invoice(
        key=key, company=code, vendor_id=inv.vendor_id,
        invoice_number=inv.invoice_number or f"(no number, #{inv.id})",
        invoice_date=_FIRST if first else inv.invoice_date,
        date_received=_FIRST if first else inv.date_received,
        currency=inv.currency, amount=inv.amount, gst=inv.gst, qst=inv.qst, pr_po=_refs(inv),
    )


def _named_pos(inv: Invoice, rules: MatchingRules, exports: ExportSet) -> set[str]:
    """The POs an invoice names, with each requisition's PO(s) from the exports."""
    try:
        cell = parse_pr_po(_refs(inv), rules.pr_po)
    except TypeError:
        return set()
    out: set[str] = set()
    for ref in cell.refs:
        if ref.kind == "po":
            out.add(ref.number)
        else:
            out |= {c.po for c in exports.conversions if c.pr == ref.number and c.po}
    return out


def _recorded_credit(inv: Invoice, companies: CompanyRules) -> match_rules.Invoice | None:
    """A credit memo already recorded in SAP, whose cancellation receipt is used up."""
    if inv.status not in (Status.RECORDED, Status.PAID) or inv.amount is None or not inv.company:
        return None
    try:
        company = companies.by_code(inv.company)
    except KeyError:
        return None
    if gr_amount(company, inv.amount, inv.gst, inv.qst) >= 0:
        return None
    return match_rules.Invoice(
        key=f"rec{inv.id}", company=inv.company, vendor_id=inv.vendor_id,
        invoice_number=inv.invoice_number or f"(no number, #{inv.id})",
        invoice_date=inv.invoice_date, date_received=inv.date_received, currency=inv.currency,
        amount=inv.amount, gst=inv.gst, qst=inv.qst, pr_po=inv.pr_po,
    )


class _Flags:
    """The §5 flags of one invoice, without duplicates, in the order raised."""

    def __init__(self) -> None:
        self.items: list[FlagFields] = []

    def add(self, code: FlagCode, note: str) -> None:
        flag = FlagFields(code=code, note=note)
        if flag not in self.items:
            self.items.append(flag)

    def has(self, code: FlagCode) -> bool:
        return any(f.code == code for f in self.items)


def _po_flags(m: PoMatch, net: Decimal, pos: Mapping[str, PoSummary], out: _Flags,
              vendor_known: bool) -> None:
    """The flags of one PO's part of an invoice."""
    po = m.po
    probs = set(m.problems)
    if "po_not_in_exports" in probs:
        out.add(FlagCode.NO_GR, f"PO {po} is not in the PO list, so its GR cannot be checked.")
        return
    summary = pos.get(po)
    if "po_not_approved" in probs:
        held = ", ".join(summary.statuses) if summary and summary.statuses else "not approved"
        out.add(FlagCode.PO_PENDING_APPROVAL, f"PO {po}: not approved in SAP ({held}).")
    # Below zero on a credit memo's PO is its cancellation receipt, not an over-invoiced PO.
    if net > 0 and m.open_gr is not None and m.open_gr < 0:
        out.add(FlagCode.PO_OVER_INVOICED,
                f"PO {po} is invoiced {amount_text(-m.open_gr)} beyond what was delivered.")
    for problem, words in (
        ("other_company", "belongs to another company than the invoice"),
        ("other_supplier", "is for another supplier than the invoice's vendor ID"),
        ("currency_mismatch", "is in another currency than the invoice"),
    ):
        if problem == "other_supplier" and not vendor_known:
            continue  # Vendor Not Set Up already says it: the invoice has no vendor ID
        if problem in probs:
            out.add(FlagCode.NO_GR, f"PO {po} {words}, so its GR cannot be checked.")
    if "order_unknown" in probs:
        out.add(FlagCode.NO_GR,
                f"PO {po}: invoices of the same date share an open GR that cannot cover them "
                f"all; a person decides which goes first.")
    if m.new_po_needed:
        left = amount_text(max(m.funds_left or Decimal(0), Decimal(0)))
        need = amount_text(m.amount) if m.amount is not None else "more"
        out.add(FlagCode.NEW_PO_NEEDED,
                f"PO {po} has {left} left to invoice; this invoice needs {need} on it.")
    gr = m.gr
    if gr is None or gr.gr == "Yes":
        return
    if net < 0:  # a credit memo: checked against a cancellation goods receipt
        out.add(FlagCode.NO_GR, f"PO {po}: {gr.reason}.")
        return
    older = (f", of which older invoices take {amount_text(m.taken_by_older)} first"
             if m.taken_by_older > 0 else "")
    total = amount_text(m.open_gr) if m.open_gr is not None else amount_text(gr.open_gr)
    need = amount_text(gr.net_amount)
    if gr.gr == "Partial":
        out.add(FlagCode.PARTIAL_GR,
                f"PO {po}: open GR {total}{older}; it covers part of {need}, short "
                f"{amount_text(gr.shortfall)}, more than the tolerance of "
                f"{exact_text(gr.tolerance)}.")
    elif gr.gr == "No":
        out.add(FlagCode.NO_GR, f"PO {po}: open GR {total}{older}; nothing is left for {need}.")
    else:
        out.add(FlagCode.NO_GR, f"PO {po}: {gr.reason}.")


def _flags_for(inv: Invoice, given: MatchInput, result: MatchResult | None,
               pos: Mapping[str, PoSummary], rules: MatchingRules) -> _Flags:
    out = _Flags()
    if not (inv.vendor_id or "").strip():
        out.add(FlagCode.VENDOR_NOT_SET_UP, "There is no SAP vendor ID on the invoice.")
    for n in given.bare_lines:
        out.add(FlagCode.NO_PO, f"Line {n} has no PR or PO and is not marked No PO Needed.")
    if result is None:
        out.add(FlagCode.NO_GR, "The GR could not be worked out: "
                + "; ".join(given.problems) + ".")
        return out
    probs = set(result.problems)
    if "no_po" in probs:
        out.add(FlagCode.NO_PO, "No PR or PO is given, and the invoice is not marked "
                                "No PO Needed.")
    if "unrecognised_pr_po" in probs:
        cell = parse_pr_po(given.invoice.pr_po if given.invoice else None, rules.pr_po)
        unread = "; ".join(cell.unread) if cell.unread else "part of it"
        out.add(FlagCode.NO_PO, f"Could not read this in PR/PO: {unread}.")
    if "pr_not_converted" in probs:
        # one flag per requisition, its number first in the note (Reminders chases each one)
        prefix, suffix = "Requisition ", " is not a PO yet."
        words = [r for r in result.reasons if r.startswith(prefix) and r.endswith(suffix)]
        prs = [p.strip() for w in words for p in w[len(prefix):-len(suffix)].split(",")]
        for pr in prs or ["(number not known)"]:
            out.add(FlagCode.PR_PENDING_APPROVAL, f"PR {pr}: not a PO yet.")
    for m in result.pos:
        _po_flags(m, result.net_amount, pos, out, bool((inv.vendor_id or "").strip()))
    if "new_po_needed" in probs and not out.has(FlagCode.NEW_PO_NEEDED):
        out.add(FlagCode.NEW_PO_NEEDED,
                "Over all its POs the invoice needs more than is left to invoice on them.")
    if probs & {"split_unknown", "split_does_not_add_up"}:
        out.add(FlagCode.NO_GR, "The amount on each PO is not known or does not add up to the "
                                "invoice, so the GR cannot be checked. Set the lines on Match.")
    if "credit_memo" in probs:
        out.add(FlagCode.NO_GR, "A credit memo the code cannot check against a cancellation "
                                "goods receipt; a person checks it.")
    if "stale_exports" in probs:
        out.add(FlagCode.NO_GR, "The SAP exports are not today's, so the GR was not worked "
                                "out.")
    if result.gr == "Partial" and not (out.has(FlagCode.PARTIAL_GR) or out.has(FlagCode.NO_GR)):
        out.add(FlagCode.PARTIAL_GR, "Over all its POs the invoice is short more than its "
                                     "tolerance.")
    return out


def _ready(inv: Invoice, given: MatchInput, result: MatchResult | None, flags: _Flags,
           kept: Sequence[FlagFields]) -> bool:
    if result is None or given.invoice is None or flags.items or kept:
        return False
    if not (inv.vendor_id or "").strip():
        return False
    if result.problems or result.needs_review or result.new_po_needed:
        return False
    if result.gr == "N/A":
        return True
    # GR = Yes comes only from the engine's calculation (gr_check / credit_check).
    return result.gr == "Yes" and bool(result.pos) and all(
        m.gr is not None and m.gr.gr == "Yes" and not m.problems for m in result.pos)


def _reasons(ready: bool, result: MatchResult | None, flags: _Flags,
             kept: Sequence[FlagFields]) -> tuple[str, ...]:
    out: list[str] = []
    if ready and result is not None:
        if result.gr == "N/A":
            out.append("No PO is needed, and nothing else is in the way.")
        else:
            out.append("Every PO is approved and its GR is in place by the calculation.")
    out += [f.note or "" for f in flags.items]
    if kept:
        out.append("Waiting for a person to clear: "
                   + ", ".join(sorted({f.code.value for f in kept})) + ".")
    if result is not None:
        out += [r for r in result.reasons if r not in out]
    return tuple(r for r in out if r)


def work_out(
    invoices: Sequence[Invoice],
    exports: ExportSet,
    companies: CompanyRules,
    rules: MatchingRules,
    today: date,
) -> FlagRun:
    """Flags and Ready to Record for every open invoice in ``invoices`` (the whole record, so
    recorded credit memos count too). Invoices of other statuses are not in the answer."""
    fresh = exports.is_fresh(today)
    po_problem = ""
    pos: dict[str, PoSummary] = {}
    if fresh:
        try:
            pos = summarize_pos(exports.po_lines)
        except MixedPoError as exc:
            pos, fresh, po_problem = {}, False, str(exc)
    open_invoices = [i for i in invoices if i.status in OPEN]
    given = {i.id: match_input(i, companies, rules) for i in open_invoices}
    asked = [g.invoice for g in given.values() if g.invoice is not None]
    # Invoices that hold back GR without an answer of their own (GR review, Nov 24, 2026):
    # - an open invoice the engine cannot be asked about still claims its POs (as M2's
    #   unknown amounts do); one that cannot even be a claimant (no amount, unknown company)
    #   blocks Ready on every other invoice of its POs;
    # - an invoice recorded on or after the exports' date (or with no date recorded) is not in
    #   SAP's Invoiced yet: it takes its GR first.
    blocked: dict[str, list[tuple[int, str]]] = {}
    for inv in open_invoices:
        if given[inv.id].invoice is not None:
            continue
        claim = _claimant(inv, f"hold{inv.id}", companies, first=False)
        if claim is not None:
            asked.append(claim)
            continue
        who = f"{inv.vendor_name or 'Unknown Vendor'} Inv. {inv.invoice_number or inv.id}"
        for po in _named_pos(inv, rules, exports):
            blocked.setdefault(po, []).append((inv.id, who))
    for inv in invoices:
        if inv.status not in (Status.RECORDED, Status.PAID):
            continue
        if (exports.as_of is not None and inv.date_recorded is not None
                and inv.date_recorded < exports.as_of):
            continue  # already in the export's Invoiced amount
        claim = _claimant(inv, f"after{inv.id}", companies, first=True)
        if claim is not None:
            asked.append(claim)
    credits = [c for c in (_recorded_credit(i, companies) for i in invoices) if c is not None]
    answers = match_invoices(
        asked, pos, exports.conversions, companies, rules, exports_fresh=fresh,
        gr_lines=exports.gr_lines if fresh else (), recorded_credits=credits if fresh else (),
    ) if asked else {}
    results: dict[int, InvoiceFlags] = {}
    for inv in open_invoices:
        g = given[inv.id]
        result = answers.get(_key(inv.id)) if g.invoice is not None else None
        flags = _flags_for(inv, g, result, pos, rules)
        for m in result.pos if result is not None else ():
            for other, who in blocked.get(m.po, []):
                if other != inv.id:
                    flags.add(FlagCode.NO_GR, f"PO {m.po}: {who} on the same PO cannot be "
                                              f"worked out, so how much of its open GR is "
                                              f"left is not known.")
        kept = kept_flags(inv.flags)
        ready = _ready(inv, g, result, flags, kept)
        if not ready and not flags.items and not kept:
            first = result.reasons[0] if result and result.reasons else "no reason was given"
            flags.add(FlagCode.NO_GR, f"The GR is not in place by the calculation: {first}")
        results[inv.id] = InvoiceFlags(
            invoice_id=inv.id, ready=ready, flags=tuple(flags.items), kept=kept,
            reasons=_reasons(ready, result, flags, kept), result=result,
        )
    return FlagRun(fresh=fresh, po_problem=po_problem, results=results)
