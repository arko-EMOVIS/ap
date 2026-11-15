"""Rule matching: PR to PO, GR calculation, GR Variance (plan §4.1 #7).

M1 holds the GR calculation only (plan §3.2, §12.1 #5). It is the one place
that can say GR = Yes (CLAUDE.md hard rule 4). Sharing a PO's open GR across
several invoices, oldest first, is M2 and happens before this is called.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from itertools import groupby
from typing import Any, Literal, NamedTuple

from pydantic import BaseModel, ConfigDict

from apagent.exports import GrLine, PoSummary, PrConversion
from apagent.money import Money, require_money
from apagent.naming import excel_amount_text
from apagent.rules import Company, CompanyRules, GrTolerance, MatchingRules, PrPoRules

GrCall = Literal["Yes", "Partial", "No", "Unclear"]


class GrResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    gr: GrCall
    # The tracker's GR Variance: None = leave blank; a negative amount is a
    # shortfall and shows as (18.40) in the column's number format.
    variance: Decimal | None
    net_amount: Decimal  # below zero for a credit memo
    # What is open for the call: the open GR; for a credit memo (credit_check)
    # the open cancellation, how far the PO is delivered below invoiced.
    open_gr: Decimal
    shortfall: Decimal
    tolerance: Decimal
    # True only for "short, but by no more than the tolerance" (a Yes with a variance).
    within_tolerance: bool
    # True when a person has to decide. For Partial: is the open GR really
    # meant for this invoice? If not, the answer is No (Arko, Nov 14, 2026).
    needs_review: bool
    reason: str


def gr_amount(
    company: Company, amount: Decimal, gst: Decimal | None, qst: Decimal | None
) -> Decimal:
    """The part of an invoice its PO / goods receipt has to cover.

    The full invoice amount, tax included; for a company whose POs are made
    without GST and QST (1320), the amount less GST and QST. Any other tax
    stays in (rules/companies.toml, Arko, Nov 14, 2026).
    """
    total = require_money(amount, "amount")
    if not company.po_excludes_gst_qst:
        return total
    for name, tax in (("gst", gst), ("qst", qst)):
        if tax is not None:
            total -= require_money(tax, name)
    return total


def open_gr(delivered: Decimal, invoiced: Decimal) -> Decimal:
    """Goods received and not yet invoiced on a PO: Delivered - Invoiced."""
    return require_money(delivered, "delivered") - require_money(invoiced, "invoiced")


def gr_check(net_amount: Decimal, open_gr: Decimal, tolerance: GrTolerance) -> GrResult:
    """Does the open GR cover the invoice's net amount?

    ``net_amount`` is the amount the GR has to cover: see ``gr_amount``.

    Yes      covered, or short by no more than the tolerance
    Partial  some GR is open, but short by more than the tolerance. This is a
             proposal for review: the code cannot know whether that GR is
             meant for this invoice; if it is not, the person sets No.
    No       no GR is open, or only a leftover no bigger than the tolerance
    Unclear  the amount is zero or negative: a credit memo is checked by
             ``credit_check`` instead (its cancellation goods receipt), never here

    The tolerance applies to each invoice on its own, also when several
    invoices draw on one PO (Arko, Nov 14, 2026).
    """
    net = require_money(net_amount, "net_amount")
    gr = require_money(open_gr, "open_gr")

    def result(call: GrCall, shortfall: Decimal, allowed: Decimal, reason: str) -> GrResult:
        return GrResult(
            gr=call,
            variance=-shortfall if shortfall > 0 else None,
            net_amount=net,
            open_gr=gr,
            shortfall=shortfall,
            tolerance=allowed,
            within_tolerance=call == "Yes" and shortfall > 0,
            # An over-invoiced PO usually means a manual adjustment in SAP:
            # still No, but a person looks at it (Arko, Nov 14, 2026).
            needs_review=call in ("Partial", "Unclear") or gr < 0,
            reason=reason,
        )

    if net <= 0:
        reason = "net amount is not positive (credit memo?)"
        return result("Unclear", Decimal(0), Decimal(0), reason)

    allowed = min(net * tolerance.percent_of_net / 100, tolerance.cap)
    # An over-invoiced PO (negative open GR) has nothing open; the invoice is
    # short by its whole net amount, not more.
    shortfall = max(net - max(gr, Decimal(0)), Decimal(0))

    if gr <= 0:
        # Nothing received can never be Yes, whatever the tolerance rule says.
        reason = "no open GR"
        if gr < 0:
            reason += f"; PO over-invoiced by {excel_amount_text(-gr)}"
        return result("No", shortfall, allowed, reason)
    if shortfall == 0:
        return result("Yes", shortfall, allowed, "open GR covers the net amount")
    if shortfall <= allowed:
        return result("Yes", shortfall, allowed, "open GR is short, within tolerance")
    if gr <= allowed:
        # A leftover of a few cents is not a goods receipt for this invoice.
        reason = f"no open GR to speak of (only {excel_amount_text(gr)} is open)"
        return result("No", shortfall, allowed, reason)
    return result("Partial", shortfall, allowed, "open GR is short by more than the tolerance")


def credit_check(
    net_amount: Decimal,
    fit_amount: Decimal | None,
    open_cancellation: Decimal,
    tolerance: GrTolerance,
    *,
    receipt_in_order: bool,
) -> GrResult:
    """Does a cancellation goods receipt cover a credit memo?

    The one place that can say GR = Yes for a credit memo (Arko, Nov 14,
    2026: a credit memo needs a cancellation goods receipt; no receipt = No).

    ``net_amount``         the amount to cover, below zero (see ``gr_amount``)
    ``fit_amount``         the cancellation receipt found to fit it, as a
                           positive amount; None when none fits
    ``open_cancellation``  how far the PO list shows the PO delivered below
                           invoiced, left for this credit memo

    With ``credit`` = -net and ``allowed`` the GR tolerance of the credit:

    Yes      the receipt is within ``allowed`` of the credit, and
             min(receipt, open cancellation) falls short of the credit by no
             more than ``allowed``
    No       no receipt (or one that does not fit the credit)
    Unclear  a receipt fits but the PO list does not show it as open (it may be
             a correction, or used by another credit memo); or the input is not
             a credit memo with a positive receipt. A person decides.

    ``receipt_in_order`` is False when the receipt is in doubt (its posting
    date, or a currency the PO list cannot check: see ``_doubt``). Then what
    would be a Yes is Unclear: the caller must say, so it cannot forget.

    Never Yes without a positive receipt and a positive open cancellation,
    whatever the tolerance in the rule file says.
    """
    net = require_money(net_amount, "net_amount")
    fit = None if fit_amount is None else require_money(fit_amount, "fit_amount")
    left = require_money(open_cancellation, "open_cancellation")

    def result(call: GrCall, shortfall: Decimal, allowed: Decimal, reason: str) -> GrResult:
        short = call == "Yes" and shortfall > 0
        return GrResult(
            gr=call, variance=-shortfall if short else None, net_amount=net, open_gr=left,
            shortfall=shortfall, tolerance=allowed, within_tolerance=short,
            needs_review=call == "Unclear", reason=reason,
        )

    if net >= 0:
        return result("Unclear", Decimal(0), Decimal(0), "not a credit memo")
    credit = -net
    allowed = min(credit * tolerance.percent_of_net / 100, tolerance.cap)
    if fit is None:
        return result("No", credit, allowed, "no cancellation goods receipt fits the credit")
    if fit <= 0:
        return result("Unclear", credit, allowed, "the cancellation receipt is not above zero")
    if abs(fit - credit) > allowed:
        return result("No", credit, allowed, "the cancellation receipt does not fit the credit")
    if left <= 0:
        return result("Unclear", credit, allowed, "nothing is delivered below invoiced on the PO")
    shortfall = max(credit - min(fit, left), Decimal(0))
    if shortfall <= allowed and receipt_in_order is not True:
        return result("Unclear", shortfall, allowed, "the cancellation receipt is in doubt")
    if shortfall <= allowed:
        return result("Yes", shortfall, allowed, "the cancellation receipt covers the credit")
    return result("Unclear", shortfall, allowed, "too little is delivered below invoiced")


def netted_check(
    invoice_amount: Decimal, credit: Decimal, gr_left: Decimal, tolerance: GrTolerance
) -> GrResult | None:
    """Is the open GR one goods receipt for an invoice less its credit memo?

    Arko, Nov 14, 2026: when an invoice and a credit memo are for the same PO,
    the person may post one goods receipt for the difference of the two
    instead of a cancellation. The only place that says Yes for such a pair;
    the invoice and the credit memo both carry this result.

    ``invoice_amount``  the invoice's amount on the PO (positive)
    ``credit``          the credit memo's amount to cover, made positive
    ``gr_left``         the open GR left for the invoice at its turn

    With ``net`` = invoice_amount - credit: the result of ``gr_check(net,
    gr_left)`` when that is a Yes AND the receipt is not for more than the net
    by more than the tolerance either (Claude's reading, not confirmed). None
    otherwise: when net, gr_left or credit is not above zero, or gr_left is
    further than the tolerance from net, whatever the rule file says; and
    when gr_left is no more than the invoice's own tolerance: a leftover is
    not a goods receipt for the pair (as in ``gr_check``).
    """
    amount = require_money(invoice_amount, "invoice_amount")
    back = require_money(credit, "credit")
    left = require_money(gr_left, "gr_left")
    if left <= min(amount * tolerance.percent_of_net / 100, tolerance.cap):
        return None
    return _netted_fit(amount, back, left, tolerance)


def _netted_fit(
    amount: Decimal, back: Decimal, left: Decimal, tolerance: GrTolerance
) -> GrResult | None:
    """``netted_check`` without the leftover rule: would the pair match at all?

    Used only to tell a person about a pair that was not netted; never a Yes
    on its own.
    """
    net = amount - back
    if back <= 0 or net <= 0 or left <= 0:
        return None
    allowed = min(net * tolerance.percent_of_net / 100, tolerance.cap)
    if abs(left - net) > allowed:
        return None
    result = gr_check(net, left, tolerance)
    return result if result.gr == "Yes" else None


def gr_note(result: GrResult, po: str) -> str:
    """Agent Notes text for a shortfall (plan §3.2); empty when there is none."""
    if result.shortfall <= 0:
        return ""
    percent = (result.shortfall / result.net_amount * 100).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    verdict = "within tolerance" if result.within_tolerance else "over tolerance"
    return f"GR short ${excel_amount_text(result.shortfall)} ({percent}%) on PO {po}, {verdict}"


# --- M2: the shapes the matching takes and returns ------------------------------


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class PrPoRef(_Model):
    """One number from the tracker's PR/PO cell."""

    kind: Literal["po", "pr", "minor_pr"]
    number: str


class PrPoCell(_Model):
    """The tracker's PR/PO cell, read by the rules in rules/matching.toml.

    refs          one or more PO / PR numbers
    not_needed    "N/A": no PO is needed
    none          "No" or empty: no PO yet
    unrecognised  something in the cell could not be read; ``refs`` holds what
                  could, ``unread`` the rest. Never guessed: a person decides.
    """

    state: Literal["refs", "not_needed", "none", "unrecognised"]
    refs: tuple[PrPoRef, ...] = ()
    unread: tuple[str, ...] = ()


class Invoice(_Model):
    """What the matching needs to know about one invoice (a tracker or review row)."""

    key: str  # the row's fixed id
    company: str  # company code
    vendor_id: str | None
    invoice_number: str
    invoice_date: date | None
    date_received: date | None
    currency: str | None
    amount: Money  # the invoice total, tax included
    gst: Money | None = None
    qst: Money | None = None
    pr_po: str | int | None  # the PR/PO cell as typed
    # The amount per PO when it is known (the AWS account map, or a split a
    # person entered); it must add up to what the POs have to cover.
    split: tuple[tuple[str, Money], ...] | None = None


# Why a row needs the exception step (plan §4.1 #8) or a person.
Problem = Literal[
    "no_po",  # nothing in PR/PO yet
    "pr_not_converted",  # a requisition that is not a PO yet
    "unrecognised_pr_po",  # the PR/PO cell could not be read
    "po_not_in_exports",  # the PO is not in today's PO list
    "other_company",  # the PO belongs to another company than the invoice
    "other_supplier",  # the PO belongs to another supplier, or the vendor ID is blank
    "currency_mismatch",  # invoice and PO currencies differ, or the invoice has none
    "po_not_approved",  # the PO's status in SAP is not one of the approved ones
    "split_unknown",  # several POs and no amount per PO
    "split_does_not_add_up",  # the amounts per PO do not add up to the invoice
    # A zero or negative amount the cancellation-receipt rule cannot settle:
    # zero, several POs, PO in doubt, or a receipt that fits but is in doubt.
    "credit_memo",
    "new_po_needed",  # the PO has no funds left for the full invoice
    "older_invoice_first",  # the open GR goes to an older invoice on the same PO
    "order_unknown",  # invoices of the same date share a GR that cannot cover them all
    "stale_exports",  # the exports are not today's: no GR call is made
]


class PoMatch(_Model):
    """One PO's part of an invoice."""

    po: str
    # The part of the invoice this PO has to cover; None when the split is unknown.
    amount: Decimal | None
    # None when no GR call could be made for this PO.
    gr: GrResult | None
    # The PO's open GR in the exports, before any invoice in this run draws on it.
    open_gr: Decimal | None
    # How much of it older invoices in this run take first, and which ones.
    taken_by_older: Decimal = Decimal(0)
    older_invoices: tuple[str, ...] = ()
    # What is left to invoice on the PO after older invoices; None = not known.
    funds_left: Decimal | None = None
    new_po_needed: bool = False
    # True when this invoice was put ahead of others of the same date because
    # its amount on this PO equals the open GR to the cent (_exact_amount_first).
    # It says who was offered the GR first, not that the invoice is a Yes: an
    # undated rival or a PO without funds can still make it Unclear.
    exact_gr_match: bool = False
    problems: tuple[Problem, ...] = ()


TrackerGr = Literal["Yes", "Partial", "No", "N/A", "Unclear"]


class MatchResult(_Model):
    """The rule matching's answer for one invoice (plan §4.1 #7).

    ``gr`` is what would go in the tracker's GR column; Unclear means the code
    makes no call. Only the calculation in ``gr_check`` can produce a Yes.
    """

    key: str
    gr: TrackerGr
    variance: Decimal | None  # GR Variance: negative = shortfall, None = blank
    net_amount: Decimal  # what the POs have to cover: see gr_amount
    needs_review: bool
    new_po_needed: bool
    problems: tuple[Problem, ...]
    reasons: tuple[str, ...]  # plain sentences for Agent Notes
    pos: tuple[PoMatch, ...]
    # Requisitions that have become POs: (PR number, PO number).
    pr_to_po: tuple[tuple[str, str], ...] = ()


# --- M2: reading the PR/PO cell ----------------------------------------------------

_PR_LABEL = re.compile(r"(minor\s*)?pr\s*(.*)", re.IGNORECASE | re.DOTALL)


def _is_one_of(text: str, values: Sequence[str]) -> bool:
    return text.casefold() in {v.strip().casefold() for v in values}


def _read_ref(part: str, rules: PrPoRules) -> PrPoRef | None:
    if re.fullmatch(rules.po_number, part):
        return PrPoRef(kind="po", number=part)
    if re.fullmatch(rules.pr_number, part):
        return PrPoRef(kind="pr", number=part)
    label = _PR_LABEL.fullmatch(part)
    if label and re.fullmatch(rules.pr_number, label.group(2)):
        return PrPoRef(kind="minor_pr" if label.group(1) else "pr", number=label.group(2))
    return None


def parse_pr_po(cell: str | int | None, rules: PrPoRules) -> PrPoCell:
    """Read the tracker's PR/PO cell by the rules in rules/matching.toml.

    Nothing is guessed: any part that is not a whole PO or requisition number
    is kept in ``unread`` and the cell is "unrecognised".
    """
    if cell is None:
        return PrPoCell(state="none")
    if isinstance(cell, bool) or not isinstance(cell, (str, int)):
        raise TypeError(f"PR/PO cell must be text or a whole number, got {type(cell).__name__}")
    text = str(cell).strip()
    if not text or _is_one_of(text, rules.none_yet):
        return PrPoCell(state="none")
    if _is_one_of(text, rules.not_needed):
        return PrPoCell(state="not_needed")
    separators = sorted(rules.separators, key=len, reverse=True)
    refs: list[PrPoRef] = []
    unread: list[str] = []
    for raw in re.split("|".join(map(re.escape, separators)), text):
        part = raw.strip()
        ref = _read_ref(part, rules)
        if ref is None:
            unread.append(part)
        elif ref not in refs:
            refs.append(ref)
    return PrPoCell(
        state="unrecognised" if unread else "refs", refs=tuple(refs), unread=tuple(unread)
    )


# --- M2: matching a run of invoices to POs -------------------------------------------


def _usd(amount: Decimal) -> str:
    return f"${excel_amount_text(amount)}"


def _take(amount: Decimal, left: Decimal) -> Decimal:
    """What a claim of ``amount`` takes from ``left``: never below 0, never more than is open."""
    return max(min(amount, max(left, Decimal(0))), Decimal(0))


def _supplier(value: str | None) -> str:
    return (value or "").strip().lstrip("0")


def _final(
    invoice: Invoice, net: Decimal, gr: TrackerGr, problems: tuple[Problem, ...], reason: str
) -> MatchResult:
    """A result that needs no PO and no sharing."""
    return MatchResult(
        key=invoice.key, gr=gr, variance=None, net_amount=net,
        needs_review=gr == "Unclear", new_po_needed=False,
        problems=problems, reasons=(reason,), pos=(),
    )


def _resolve(
    refs: Sequence[PrPoRef], company: str, conversions: Sequence[PrConversion]
) -> tuple[list[str], list[tuple[str, str]], list[str]]:
    """The POs of the cell, with each requisition replaced by the PO(s) it became."""
    pos: list[str] = []
    pr_to_po: list[tuple[str, str]] = []
    unconverted: list[str] = []
    for ref in refs:
        if ref.kind == "po":
            found = [ref.number]
        else:
            found = [c.po for c in conversions
                     if c.pr == ref.number and c.company == company and c.po is not None]
            waiting = any(c.pr == ref.number and c.company == company and c.po is None
                          for c in conversions)
            if not found or waiting:  # a requisition converted only in part is not done
                unconverted.append(ref.number)
            for po in dict.fromkeys(found):
                if (ref.number, po) not in pr_to_po:
                    pr_to_po.append((ref.number, po))
        pos.extend(po for po in found if po not in pos)
    return pos, pr_to_po, unconverted


def _amounts(
    invoice: Invoice, pos: list[str], net: Decimal, problems: list[Problem], reasons: list[str]
) -> dict[str, Decimal | None]:
    """The part of the invoice each PO has to cover; None where it is not known."""
    unknown: dict[str, Decimal | None] = dict.fromkeys(pos)
    split = invoice.split
    if split is not None:
        names = [po for po, _ in split]
        if sorted(names) == sorted(pos) and len(set(names)) == len(names) and (
            sum((a for _, a in split), Decimal(0)) == net
        ):
            return dict(split)
        problems.append("split_does_not_add_up")
        reasons.append(
            f"The amounts per PO do not fit: they must name each PO in PR/PO once "
            f"and add up to {_usd(net)}."
        )
        return unknown
    if len(pos) == 1:
        return {pos[0]: net}
    problems.append("split_unknown")
    reasons.append(
        f"The invoice names {len(pos)} POs ({', '.join(pos)}) but not how much goes on each."
    )
    return unknown


def _prepare(
    invoice: Invoice, net: Decimal, conversions: Sequence[PrConversion],
    rules: MatchingRules, fresh: bool,
) -> MatchResult | dict[str, Any]:
    """Everything about one invoice that does not depend on the other invoices."""
    cell = parse_pr_po(invoice.pr_po, rules.pr_po)
    if cell.state == "not_needed":
        return _final(invoice, net, "N/A", (), "PR/PO says no PO is needed.")
    if cell.state == "none":
        return _final(invoice, net, "No", ("no_po",), "There is no PO in PR/PO yet.")
    if not fresh:
        return _final(invoice, net, "Unclear", ("stale_exports",),
                      "The SAP exports are not today's, so no GR call was made.")
    problems: list[Problem] = []
    reasons: list[str] = []
    if cell.state == "unrecognised":
        problems.append("unrecognised_pr_po")
        reasons.append(f"Could not read this in PR/PO: {'; '.join(repr(u) for u in cell.unread)}.")
    pos, pr_to_po, unconverted = _resolve(cell.refs, invoice.company, conversions)
    reasons += [f"Requisition {pr} has become PO {po}." for pr, po in pr_to_po]
    if unconverted:
        problems.append("pr_not_converted")
        reasons.append(f"Requisition {', '.join(unconverted)} is not a PO yet.")
    if not pos:
        if cell.state == "unrecognised":
            return MatchResult(
                key=invoice.key, gr="Unclear", variance=None, net_amount=net,
                needs_review=True, new_po_needed=False, problems=tuple(problems),
                reasons=tuple(reasons), pos=(),
            )
        return MatchResult(
            key=invoice.key, gr="No", variance=None, net_amount=net, needs_review=False,
            new_po_needed=False, problems=("pr_not_converted",), reasons=tuple(reasons), pos=(),
        )
    amounts = _amounts(invoice, pos, net, problems, reasons)
    if cell.state == "unrecognised" or unconverted:
        amounts = dict.fromkeys(pos)  # the full cell is not known, so neither is any part
    credit = net <= 0
    # A credit memo on exactly one known PO is checked against the PO's
    # cancellation goods receipts (_credit_memos); any other stays for a person.
    credit_rule = (
        net < 0 and cell.state == "refs" and not unconverted and not problems
        and len(pos) == 1 and amounts[pos[0]] is not None
    )
    if credit and not credit_rule:
        problems.append("credit_memo")
        reasons.append(_credit_not_checked(net))
    return {
        "invoice": invoice, "net": net, "pos": pos, "amounts": amounts, "credit": credit,
        "credit_rule": credit_rule, "problems": problems, "reasons": reasons,
        "pr_to_po": tuple(pr_to_po),
    }


def _credit_not_checked(net: Decimal) -> str:
    if net == 0:
        return "The amount to cover is $0.00: there is nothing for a goods receipt to cover."
    return (
        f"The amount to cover is {_usd(net)}: a credit memo, which the code checks against a "
        f"cancellation goods receipt only when it names exactly one PO that is in order."
    )


def _age(invoice: Invoice, fields: Sequence[str]) -> tuple[Any, ...]:
    """Sort key, oldest first; a missing value sorts last; the row key breaks ties."""
    key: list[tuple[bool, Any]] = []
    for name in fields:
        value = getattr(invoice, name)
        key.append((value is None, "" if value is None else value))
    return (*key, invoice.key)


def _po_problems(
    invoice: Invoice, summary: PoSummary, rules: MatchingRules
) -> tuple[list[Problem], list[str]]:
    po = summary.po
    problems: list[Problem] = []
    reasons: list[str] = []
    if summary.company != invoice.company:
        problems.append("other_company")
        reasons.append(f"PO {po} belongs to company {summary.company}, "
                       f"the invoice to {invoice.company}.")
    vendor = _supplier(invoice.vendor_id)
    if not vendor or vendor != _supplier(summary.supplier_id):
        problems.append("other_supplier")
        reasons.append(f"PO {po} is for supplier {summary.supplier_id or '(blank)'}, "
                       f"the invoice's vendor ID is {invoice.vendor_id or '(blank)'}.")
    ours = (invoice.currency or "").strip().casefold()
    if summary.currency and ours != summary.currency.strip().casefold():
        problems.append("currency_mismatch")
        reasons.append(f"PO {po} is in {summary.currency}, "
                       f"the invoice in {invoice.currency or '(no currency)'}.")
    approved = {s.strip().casefold() for s in rules.po_status.approved}
    held = [s for s in summary.statuses if s.strip().casefold() not in approved]
    if held:
        problems.append("po_not_approved")
        reasons.append(f"PO {po} is not approved in SAP (status: {', '.join(held)}).")
    return problems, reasons


def _share(
    plans: Mapping[str, dict[str, Any]], pos: Mapping[str, PoSummary], rules: MatchingRules,
    waiting: dict[str, set[str]] | None = None,
) -> dict[tuple[str, str], tuple[PoMatch, list[str]]]:
    """Each PO's open GR and funds, handed to its invoices oldest first.

    ``waiting``, when given, receives per PO the invoices left waiting behind
    an exact-amount invoice (_exact_amount_first); nothing else uses it.
    """
    tol = rules.gr_tolerance
    claims: dict[str, list[str]] = {}
    for key, plan in plans.items():
        for po in plan["pos"]:
            claims.setdefault(po, []).append(key)
    parts: dict[tuple[str, str], tuple[PoMatch, list[str]]] = {}
    for po, keys in claims.items():
        summary = pos.get(po)
        if summary is None:
            for key in keys:
                amount = plans[key]["amounts"][po]
                match = PoMatch(po=po, amount=amount, gr=None, open_gr=None,
                                problems=("po_not_in_exports",))
                parts[(key, po)] = (match, [f"PO {po} is not in today's PO list."])
            continue
        if summary.po != po:
            raise ValueError(f"PO {po} is filed under the summary of PO {summary.po}")
        open_total = summary.open_gr
        gr_left, funds_left = open_total, summary.funds_left
        older: list[str] = []
        unserved: set[str] = set()  # claims that did not get all they asked for
        order = rules.sharing.oldest_first
        ordered = sorted(keys, key=lambda k: _age(plans[k]["invoice"], order))
        exact: dict[str, list[str]] = {}
        if rules.sharing.same_date_exact_amount:
            ordered, exact = _exact_amount_first(po, ordered, plans, summary, rules)
        behind_exact = {k for rivals in exact.values() for k in rivals}
        if waiting is not None:
            waiting[po] = set(behind_exact)
        for key in ordered:
            plan = plans[key]
            invoice: Invoice = plan["invoice"]
            amount: Decimal | None = plan["amounts"][po]
            taken = max(open_total, Decimal(0)) - max(gr_left, Decimal(0))
            problems, reasons = _po_problems(invoice, summary, rules)
            gr: GrResult | None = None
            new_po = False
            if not plan["credit"] and amount is not None and not problems:
                gr = gr_check(amount, gr_left, tol)
                if gr.shortfall > 0:
                    reasons.append(gr_note(gr, po) + ".")
                if gr.gr == "Unclear":
                    reasons.append(f"PO {po}: {gr.reason}.")
                if gr_left < 0:
                    reasons.append(
                        f"PO {po} is invoiced {_usd(-gr_left)} beyond what was delivered "
                        f"(a manual adjustment in SAP?). To be checked by a person."
                    )
                if amount > 0 and funds_left is not None:
                    allowed = min(amount * tol.percent_of_net / 100, tol.cap)
                    new_po = amount - max(funds_left, Decimal(0)) > allowed
                if new_po:
                    problems.append("new_po_needed")
                    reasons.append(
                        f"A new PO is needed: PO {po} has {_usd(funds_left)} left to invoice, "
                        f"the invoice needs {_usd(amount)} on it."
                    )
                # A rival waiting behind the exact invoice gets its own note
                # in _same_date_ties: that invoice is not an older one.
                if (
                    key not in behind_exact
                    and gr.gr != "Yes"
                    and gr_check(amount, open_total, tol).gr == "Yes"
                ):
                    problems.append("older_invoice_first")
                    reasons.append(
                        f"On its own the open GR on PO {po} would cover this invoice, but older "
                        f"invoice(s) {', '.join(older)} take {_usd(taken)} of it first."
                    )
            is_exact = key in exact
            if is_exact:
                # _exact_amount_first only picks an invoice the calculation
                # covers in full; anything else is a fault in the code.
                if gr is None or gr.gr != "Yes" or gr.shortfall != 0 or amount != gr_left:
                    raise AssertionError(f"exact-amount rule picked {key} on PO {po} wrongly")
                behind = ", ".join(plans[k]["invoice"].invoice_number for k in exact[key])
                reasons.append(
                    f"The open GR of {_usd(gr_left)} on PO {po} is exactly this invoice's "
                    f"amount, so it is offered to this invoice first; invoice(s) {behind} "
                    f"of the same date wait."
                )
            match = PoMatch(
                po=po, amount=amount, gr=gr, open_gr=open_total, taken_by_older=taken,
                older_invoices=tuple(older), funds_left=funds_left,
                new_po_needed=new_po, exact_gr_match=is_exact, problems=tuple(problems),
            )
            parts[(key, po)] = (match, reasons)
            # A credit memo takes nothing (its claim is not positive), but a
            # positive part of one still holds its share back.
            claim = plan["net"] if amount is None else amount
            took = _take(claim, gr_left)
            gr_left -= took
            if funds_left is not None:
                funds_left -= _take(claim, funds_left)
            if took > 0:
                older.append(invoice.invoice_number)
            if took < claim:
                unserved.add(key)
        _same_date_ties(po, ordered, plans, parts, order[0], unserved, exact)
    return parts


def _exact_amount_first(
    po: str, ordered: Sequence[str], plans: Mapping[str, dict[str, Any]],
    summary: PoSummary, rules: MatchingRules,
) -> tuple[list[str], dict[str, list[str]]]:
    """Put the invoice that is for exactly the open GR ahead of its same-date rivals.

    Background (Arko, Nov 14, 2026): on a bucket PO the receptor posts a goods
    receipt for exactly the invoice amount. So among invoices of one date that
    the open GR cannot all cover, the one whose amount equals the open GR to
    the cent is the one the receipt is for.

    A group is the invoices on this PO with the same value of the first
    ``oldest_first`` field. Its order is changed only when all of this holds:

    - the group has a date and at least two invoices;
    - in the usual order somebody in the group would go short without a Yes;
    - every invoice in the group is settled: its amount on this PO is known
      and, if it asks for anything, the PO fits it (the test for a GR call);
    - so is every older invoice on the PO: otherwise what is open when the
      group's turn comes is only assumed;
    - exactly one invoice's amount equals the GR that is open when the group's
      turn comes (after older invoices took theirs), to the cent, and that
      invoice is on this PO alone (the whole invoice, not a part of it);
    - nothing else explains the open GR as well: no rival is within its own
      tolerance of it, no rival equals the PO's whole open GR, and no set of
      rivals adds up to it.

    Returns the new order and, per invoice put first, the rivals left waiting.
    The Yes itself still comes from ``gr_check`` in ``_share``.
    """
    tol = rules.gr_tolerance
    field = rules.sharing.oldest_first[0]

    def claim(key: str) -> Decimal:
        amount = plans[key]["amounts"][po]
        return plans[key]["net"] if amount is None else amount

    def clean(key: str) -> bool:
        plan = plans[key]
        return (
            not plan["credit"]
            and plan["amounts"][po] is not None
            and not _po_problems(plan["invoice"], summary, rules)[0]
        )

    def settled(key: str) -> bool:
        """What the invoice takes from this PO's open GR is known."""
        amount = plans[key]["amounts"][po]
        return amount is not None and (amount <= 0 or clean(key))

    def only_explanation(winner: str, rivals: Sequence[str], start: Decimal) -> bool:
        if len(plans[winner]["pos"]) != 1:
            return False
        sums = {Decimal(0)}  # what sets of rivals can add up to, up to ``start``
        for rival in rivals:
            asked = claim(rival)
            if asked == summary.open_gr:
                return False
            if abs(asked - start) <= min(asked * tol.percent_of_net / 100, tol.cap):
                return False  # as good as equal: within the rival's own tolerance
            sums |= {s + asked for s in sums if s + asked <= start}
            if start in sums or len(sums) > 10_000:
                return False
        return True

    out: list[str] = []
    exact: dict[str, list[str]] = {}
    left = summary.open_gr
    certain = True  # no invoice so far has a share of the GR that is in doubt
    for when, members in groupby(ordered, key=lambda k: getattr(plans[k]["invoice"], field)):
        group = list(members)
        start = left
        all_served = True
        for key in group:
            asked = claim(key)
            if _take(asked, left) < asked and not (
                clean(key) and gr_check(asked, left, tol).gr == "Yes"
            ):
                all_served = False
            left -= _take(asked, left)
        asking = [k for k in group if claim(k) > 0]
        winners = [k for k in asking if claim(k) == start]
        if (
            when is not None
            and len(group) >= 2
            and not all_served
            and start > 0
            and len(winners) == 1
            and certain
            and all(settled(k) for k in group)
            and only_explanation(winners[0], [k for k in asking if k != winners[0]], start)
        ):
            winner = winners[0]
            exact[winner] = [k for k in asking if k != winner]
            group = [winner, *(k for k in group if k != winner)]
            left = start - _take(start, start)  # the winner takes all that is open
        certain = certain and all(settled(k) for k in group)
        out += group
    return out, exact


def _same_date_ties(
    po: str, ordered: Sequence[str], plans: Mapping[str, dict[str, Any]],
    parts: dict[tuple[str, str], tuple[PoMatch, list[str]]], field: str,
    unserved: set[str], exact: Mapping[str, Sequence[str]],
) -> None:
    """Oldest first only ranks invoices whose dates differ.

    When invoices of the same date (or with no date) share a PO whose open GR
    cannot cover them all, the code cannot know which one the goods receipt
    is for: none of them gets a Yes. A rival is any such invoice that did not
    get all it asked for on this PO, whether or not it has a GR call of its
    own (its cell may be unreadable, its split unknown, its PO in doubt).

    The exception is ``exact``: an invoice that is for exactly the open GR is
    not tied with the same-date rivals it was put ahead of. Nothing is left
    for those rivals: they are a plain No (Arko, Nov 14, 2026). An undated
    rival still ties the exact invoice, and then its same-date rivals with it.
    """
    when = {k: getattr(plans[k]["invoice"], field) for k in ordered}
    call = {k: m.gr.gr for k in ordered if (m := parts[(k, po)][0]).gr is not None}
    for winner, rivals in exact.items():
        number = plans[winner]["invoice"].invoice_number
        for rival in rivals:
            parts[(rival, po)][1].append(
                f"Invoice {number} of the same date is for exactly the open GR of PO {po}, "
                f"so the open GR is offered to it first; nothing is left for this invoice."
            )
    tied: dict[str, list[str]] = {}
    for yes in (k for k in ordered if call.get(k) == "Yes"):
        for short in (k for k in ordered if k in unserved and call.get(k) != "Yes"):
            if short in exact.get(yes, ()):
                continue
            if when[yes] is None or when[short] is None or when[yes] == when[short]:
                tied.setdefault(yes, []).append(short)
                tied.setdefault(short, []).append(yes)
    for winner, rivals in exact.items():
        if winner in tied:  # the exact invoice is in doubt after all: so are its rivals
            for rival in rivals:
                tied[winner].append(rival)
                tied.setdefault(rival, []).append(winner)
    for key, others in tied.items():
        match, reasons = parts[(key, po)]
        numbers = ", ".join(plans[o]["invoice"].invoice_number for o in dict.fromkeys(others))
        reasons.append(
            f"This invoice and invoice(s) {numbers} of the same date draw on the open GR of "
            f"PO {po}, which cannot cover them all: which one it is for is not known."
        )
        parts[(key, po)] = (
            match.model_copy(update={"problems": (*match.problems, "order_unknown")}), reasons
        )


# --- M2: credit memos and their cancellation goods receipts ----------------------------


class _Fit(NamedTuple):
    """Cancellation lines that fit one credit memo."""

    lines: frozenset[int]  # positions in the PO's sorted cancellation lines
    amount: Decimal  # their total, made positive
    posted: date | None
    count: int


# What the credit-memo step says for one credit memo: the call, the
# calculation (if any), extra problems and reasons.
_CreditCall = tuple[TrackerGr, GrResult | None, list[Problem], list[str]]


def _cancellations(
    po: str, summary: PoSummary, gr_lines: Sequence[GrLine], rules: MatchingRules
) -> list[GrLine]:
    """The PO's cancellation goods receipts, in a fixed order (input order never matters).

    A line in another currency than the PO's is left out. When the PO list
    gives no currency, lines of any currency are kept, but a fit that uses
    one with a currency is in doubt (``_doubt``): it can never give a Yes.
    """
    types = {t.strip().casefold() for t in rules.credit_memo.cancellation_movement_types}
    ours = (summary.currency or "").strip().casefold()
    found = [
        g for g in gr_lines
        if g.po == po and g.company == summary.company
        and g.movement_type.strip().casefold() in types and g.amount < 0
        and (not ours or (g.currency or "").strip().casefold() in ("", ours))
    ]
    return sorted(found, key=lambda g: (
        g.posting_date or date.min, g.material_document, g.item, g.pos or 0, g.amount,
        g.currency or "", g.reference,
    ))


def _fits(credit: Decimal, allowed: Decimal, lines: Sequence[GrLine]) -> list[_Fit]:
    """The ways the PO's cancellation lines can fit a credit, best first.

    One line equal to the credit to the cent comes before all the lines of one
    posting date that add up to the credit within ``allowed``; among either,
    the latest posting date first. A line with no posting date is in no group.
    """
    def order(fit: _Fit) -> tuple[Any, ...]:
        return (fit.posted is None, -(fit.posted.toordinal() if fit.posted else 0),
                sorted(fit.lines))

    singles = [_Fit(frozenset({i}), -g.amount, g.posting_date, 1)
               for i, g in enumerate(lines) if -g.amount == credit]
    days: dict[date, list[int]] = {}
    for i, g in enumerate(lines):
        if g.posting_date is not None:
            days.setdefault(g.posting_date, []).append(i)
    groups = []
    for day, found in days.items():
        total = -sum((lines[i].amount for i in found), Decimal(0))
        if abs(total - credit) <= allowed:
            groups.append(_Fit(frozenset(found), total, day, len(found)))
    seen = {f.lines for f in singles}
    return sorted(singles, key=order) + [g for g in sorted(groups, key=order)
                                         if g.lines not in seen]


def _assign(keys: Sequence[str], options: Mapping[str, Sequence[_Fit]]) -> dict[str, _Fit] | None:
    """A fit for each credit memo, no line serving two; None when there is none.

    Tries the best fits first, in the order of ``keys``. Gives up (None) after
    a bounded search: then nobody gets a Yes.
    """
    chosen: dict[str, _Fit] = {}
    used: set[int] = set()
    steps = 0

    def place(i: int) -> bool:
        nonlocal steps
        if i == len(keys):
            return True
        for fit in options[keys[i]]:
            steps += 1
            if steps > 10_000:
                return False
            if used & fit.lines:
                continue
            chosen[keys[i]] = fit
            used.update(fit.lines)
            if place(i + 1):
                return True
            used.difference_update(fit.lines)
            del chosen[keys[i]]
        return False

    return dict(chosen) if place(0) else None


def _receipt_text(fit: _Fit) -> str:
    when = f"posted {fit.posted.isoformat()}" if fit.posted else "with no posting date"
    if fit.count == 1:
        return f"a cancellation receipt of {_usd(fit.amount)} ({when})"
    return f"{fit.count} cancellation receipts of {_usd(fit.amount)} together ({when})"


def _doubt(
    fit: _Fit, lines: Sequence[GrLine], po: str, summary: PoSummary, invoice: Invoice,
    rules: MatchingRules,
) -> str | None:
    """Why a fit cannot support a Yes, as a reason sentence; None when it can.

    - The PO list gives no currency, and a line of the fit has one: there is
      nothing to check the receipt's currency against.
    - With ``receipt_not_before_credit_memo`` (Claude's reading, not confirmed
      by Arko): a line has no posting date, the credit memo has no invoice
      date, or a line was posted before the credit memo's date (it may belong
      to an earlier credit memo).
    """
    used = [lines[i] for i in sorted(fit.lines)]
    receipt = _receipt_text(fit)
    if not (summary.currency or "").strip() and any((g.currency or "").strip() for g in used):
        return (f"PO {po} has {receipt} that fits this credit memo, but the PO list gives no "
                f"currency to check the receipt against. To be checked by a person.")
    if not rules.credit_memo.receipt_not_before_credit_memo:
        return None
    if any(g.posting_date is None for g in used):
        return (f"PO {po} has {receipt} that fits this credit memo, but without a posting "
                f"date it cannot be told whether it came after this credit memo. To be checked "
                f"by a person.")
    if invoice.invoice_date is None:
        return (f"PO {po} has {receipt} that fits this credit memo, but the credit memo has no "
                f"invoice date to compare the receipt with. To be checked by a person.")
    first = min(g.posting_date for g in used if g.posting_date is not None)
    if first < invoice.invoice_date:
        return (f"PO {po} has {receipt}, before this credit memo's date "
                f"{invoice.invoice_date.isoformat()}: it may belong to an earlier credit memo. "
                f"To be checked by a person.")
    return None


def _credit_memos(
    plans: Mapping[str, dict[str, Any]], pos: Mapping[str, PoSummary],
    parts: Mapping[tuple[str, str], tuple[PoMatch, list[str]]],
    gr_lines: Sequence[GrLine], rules: MatchingRules,
    recorded: Mapping[str, tuple[Invoice, Decimal, list[str]]],
    taken_out: set[str] | None = None,
) -> dict[str, _CreditCall]:
    """The call for each credit memo on one known PO (Arko, Nov 14, 2026).

    ``recorded``: credit memos already recorded in SAP, as (invoice, amount to
    cover, the POs its PR/PO cell names). They take receipts before the open
    ones; an open credit memo whose fits they all took is No, and is added to
    ``taken_out`` when that is given.

    A credit memo needs a cancellation goods receipt on its PO; none that fits
    is No. One that fits is Yes only when the PO list still shows that much
    delivered below invoiced (``credit_check``). Credit memos on one PO share
    its cancellation lines (a line serves one credit memo) and its open
    cancellation (oldest first); anything not certain is Unclear for a person.
    Positive invoices are not touched.
    """
    tol = rules.gr_tolerance
    order = rules.sharing.oldest_first

    def age(k: str) -> tuple[Any, ...]:
        return _age(plans[k]["invoice"], order)

    out: dict[str, _CreditCall] = {}
    by_po: dict[str, list[str]] = {}
    for key, plan in plans.items():
        if plan["credit_rule"]:
            by_po.setdefault(plan["pos"][0], []).append(key)
    for po, keys in by_po.items():
        summary = pos.get(po)
        clean: list[str] = []
        for key in keys:
            if summary is None or parts[(key, po)][0].problems:
                # The PO is in doubt: as before the rule, a person decides.
                out[key] = ("Unclear", None, ["credit_memo"],
                            [_credit_not_checked(plans[key]["net"])])
            else:
                clean.append(key)
        if summary is None or not clean:
            continue
        # Other credits on the PO the rule cannot check may use the same receipt.
        blockers = sorted((
            k for k, p in plans.items()
            if po in p["pos"] and k not in clean
            and (p["credit"] or ((a := p["amounts"][po]) is not None and a < 0))
        ), key=age)
        lines = _cancellations(po, summary, gr_lines, rules)
        # Credit memos already recorded in SAP take their receipts first, each
        # its best fit still free, oldest first; no PO checks, no date guard,
        # nothing taken from the open cancellation (it is in Invoiced already).
        taken: dict[int, str] = {}  # line -> the recorded credit memo's number
        for rkey in sorted((k for k, r in recorded.items() if po in r[2]),
                           key=lambda k: _age(recorded[k][0], order)):
            rinvoice, rnet, _ = recorded[rkey]
            rcredit = -rnet
            for fit in _fits(rcredit, min(rcredit * tol.percent_of_net / 100, tol.cap), lines):
                if fit.lines.isdisjoint(taken):
                    taken.update(dict.fromkeys(fit.lines, rinvoice.invoice_number))
                    break
        options: dict[str, list[_Fit]] = {}
        doubt: dict[tuple[str, _Fit], str | None] = {}
        used_by_recorded: dict[str, str] = {}  # open credit memo -> No reason
        for key in clean:
            credit = -plans[key]["net"]
            every = _fits(credit, min(credit * tol.percent_of_net / 100, tol.cap), lines)
            found = [f for f in every if f.lines.isdisjoint(taken)]
            if every and not found:
                best = every[0]
                owners = sorted({taken[i] for i in best.lines if i in taken})
                whose = (f"the recorded credit memo {owners[0]}" if len(owners) == 1
                         else f"the recorded credit memos {', '.join(owners)}")
                used_by_recorded[key] = (f"PO {po} has {_receipt_text(best)}, but it belongs "
                                         f"to {whose}.")
            for fit in found:
                doubt[(key, fit)] = _doubt(fit, lines, po, summary, plans[key]["invoice"], rules)
            # A fit that can support a Yes is tried first; a doubtful one still
            # takes its lines (sort is stable: best first within each).
            options[key] = sorted(found, key=lambda f, k=key: doubt[(k, f)] is not None)
        open_total = summary.open_cancellation
        for key in clean:
            if options[key]:
                continue
            net = plans[key]["net"]
            if key in used_by_recorded:
                reason = used_by_recorded[key]
                if taken_out is not None:
                    taken_out.add(key)
            elif lines:
                many = "receipt" if len(lines) == 1 else "receipts"
                reason = (f"PO {po} has {len(lines)} cancellation {many}, "
                          f"none for {_usd(-net)}.")
            else:
                reason = (f"PO {po} has no cancellation goods receipt for this credit memo "
                          f"of {_usd(-net)}.")
            check = credit_check(net, None, open_total, tol, receipt_in_order=False)
            out[key] = ("No", check, [], [reason])
        fitting = sorted((k for k in clean if options[k]), key=age)
        if not fitting:
            continue
        assigned = None if blockers else _assign(fitting, options)
        checks: dict[str, GrResult] = {}
        doubtful: dict[str, str] = {}
        if assigned is not None:
            left = open_total
            for key in fitting:
                net = plans[key]["net"]
                why = doubt[(key, assigned[key])]
                if why is not None:
                    doubtful[key] = why
                checks[key] = credit_check(net, assigned[key].amount, left, tol,
                                           receipt_in_order=why is None)
                left -= _take(-net, left)
        if assigned is not None and all(c.gr == "Yes" for c in checks.values()):
            for key in fitting:
                check, fit = checks[key], assigned[key]
                reason = (f"PO {po} has {_receipt_text(fit)} for this credit memo, and the PO "
                          f"list shows it delivered below invoiced.")
                if check.shortfall > 0:
                    reason += (f" What is still open falls {_usd(check.shortfall)} short of the "
                               f"credit, within tolerance.")
                out[key] = ("Yes", check, [], [reason])
            continue
        numbers = {k: plans[k]["invoice"].invoice_number for k in plans}
        for key in fitting:
            others = [numbers[k] for k in fitting if k != key]
            best = (assigned or {}).get(key) or options[key][0]
            if blockers:
                names = ", ".join(numbers[k] for k in blockers)
                reason = (f"PO {po} has {_receipt_text(best)} that fits this credit memo, but "
                          f"credit(s) {names} on the same PO cannot be checked by the code and "
                          f"may be what the receipt is for. To be checked by a person.")
            elif assigned is None:
                reason = (f"This credit memo and credit memo(s) {', '.join(others)} on PO {po} "
                          f"need a cancellation receipt each, and the fitting receipts do not go "
                          f"round: which receipt is for which is not known. To be checked by a "
                          f"person.")
            elif key in doubtful:
                reason = doubtful[key]
            elif checks[key].gr == "Yes" and doubtful:
                names = ", ".join(numbers[k] for k in fitting if k in doubtful)
                reason = (f"PO {po} has {_receipt_text(best)} that fits this credit memo, but "
                          f"the receipt of credit memo(s) {names} on the same PO is in doubt, "
                          f"and they share the PO's cancellation receipts. To be checked by a "
                          f"person.")
            elif not others:
                reason = (f"PO {po} has {_receipt_text(best)} that fits this credit memo, but "
                          f"the PO list shows only {_usd(open_total)} delivered below invoiced: "
                          f"the receipt may be a correction or already used by an earlier credit "
                          f"memo. To be checked by a person.")
            else:
                need = sum((-plans[k]["net"] for k in fitting), Decimal(0))
                reason = (f"This credit memo and credit memo(s) {', '.join(others)} on PO {po} "
                          f"have fitting cancellation receipts, but need {_usd(need)} in all and "
                          f"the PO list shows only {_usd(open_total)} delivered below invoiced: "
                          f"which ones the receipts are for is not known. To be checked by a "
                          f"person.")
            out[key] = ("Unclear", checks.get(key), ["credit_memo"], [reason])
    return out


def _credit_result(
    plan: dict[str, Any], parts: Mapping[tuple[str, str], tuple[PoMatch, list[str]]],
    outcome: _CreditCall,
) -> MatchResult:
    """The result for a credit memo on one known PO; ``outcome`` is from _credit_memos."""
    invoice: Invoice = plan["invoice"]
    call, check, extra, why = outcome
    po = plan["pos"][0]
    match, po_reasons = parts[(invoice.key, po)]
    if call != "Yes" and check is not None and check.gr == "Yes":
        # Covered on its own, but in doubt next to other credit memos on the
        # PO: the PO's part must not say Yes inside an Unclear result.
        check = check.model_copy(update={
            "gr": "Unclear", "variance": None, "within_tolerance": False,
            "needs_review": True, "reason": "covered on its own, but shared with other credits",
        })
    match = match.model_copy(update={"gr": check})
    problems: list[Problem] = [*plan["problems"], *extra]
    problems += [p for p in match.problems if p not in problems]
    return MatchResult(
        key=invoice.key, gr=call,
        variance=check.variance if call == "Yes" and check is not None else None,
        net_amount=plan["net"], needs_review=call == "Unclear", new_po_needed=False,
        problems=tuple(dict.fromkeys(problems)),
        reasons=(*plan["reasons"], *why, *po_reasons), pos=(match,),
        pr_to_po=plan["pr_to_po"],
    )


# --- M2: one goods receipt for an invoice and its credit memo together -----------------


_Node = tuple[str, str]  # (invoice key, PO): an invoice's part on one PO


def _unique_pairs(
    edges: set[tuple[_Node, str]],
) -> tuple[dict[_Node, str], set[_Node], set[str]]:
    """The pairs where each side fits only the other; and the rest that fit something.

    Returns (invoice part -> credit memo, the invoice parts in doubt, the
    credit memos in doubt).
    """
    per_node = Counter(node for node, _ in edges)
    per_credit = Counter(credit for _, credit in edges)
    pairs = {node: credit for node, credit in edges
             if per_node[node] == 1 and per_credit[credit] == 1}
    paired = set(pairs.values())
    return (pairs, {node for node, _ in edges if node not in pairs},
            {credit for _, credit in edges if credit not in paired})


def _net_pairs(
    plans: Mapping[str, dict[str, Any]],
    parts: Mapping[tuple[str, str], tuple[PoMatch, list[str]]],
    credits: Mapping[str, _CreditCall], waiting: Mapping[str, set[str]],
    rules: MatchingRules, results: dict[str, MatchResult], taken_out: set[str],
) -> None:
    """Invoice and credit memo on one PO, one goods receipt for the two (Arko, Nov 14, 2026).

    Changes ``results`` only where it finds a pair; Claude's reading, not
    confirmed: only an invoice part the open GR does not cover (Partial or
    No, nothing in doubt about its turn) and a credit memo that is No by the
    cancellation rule; the open GR left at the invoice's turn must be the
    difference within the tolerance (``netted_check``), and the pairing must
    be the only one possible on the PO. Where more than one is possible,
    nothing changes but a note for a person. What the invoice took from the
    PO's GR is not changed, so no other invoice moves.

    A pair that would match is still not netted (only a note for a person,
    review flag on) when the open GR would cover the invoice part on its own
    (``older_invoice_first``); a credit on the PO cannot be checked by the
    cancellation rule; the credit memo's cancellation receipt went to a
    recorded credit memo; the open GR is only a leftover of the invoice
    (``netted_check``); or another invoice on the PO is within its tolerance of
    the GR left or of the PO's whole open GR.
    """
    tol = rules.gr_tolerance
    order = rules.sharing.oldest_first

    def number(key: str) -> str:
        return plans[key]["invoice"].invoice_number

    def age(key: str) -> tuple[Any, ...]:
        return _age(plans[key]["invoice"], order)

    def allowed_for(amount: Decimal) -> Decimal:
        return min(amount * tol.percent_of_net / 100, tol.cap)

    # Candidates, each with the reasons (if any) it must not be netted.
    invoice_parts: dict[str, list[tuple[str, Decimal, list[str], list[str]]]] = {}
    credit_memos: dict[str, list[tuple[str, list[str]]]] = {}
    for key, plan in plans.items():
        if plan["credit_rule"]:
            if credits[key][0] == "No" and results[key].gr == "No":
                whys = []
                if key in taken_out:
                    whys.append(f"the cancellation receipt that fits credit memo {number(key)} "
                                f"went to a recorded credit memo, so the receipt may be meant "
                                f"otherwise")
                credit_memos.setdefault(plan["pos"][0], []).append((key, whys))
            continue
        if plan["credit"] or plan["problems"]:
            continue
        for po in plan["pos"]:
            match = parts[(key, po)][0]
            amount = plan["amounts"][po]
            if (
                amount is None or amount <= 0 or match.gr is None or match.open_gr is None
                or match.gr.gr not in ("Partial", "No") or "order_unknown" in match.problems
                or match.exact_gr_match or key in waiting.get(po, set())
            ):
                continue
            left = max(match.open_gr, Decimal(0)) - match.taken_by_older
            if left <= 0:
                continue
            whys = []
            if "older_invoice_first" in match.problems:
                whys.append(f"on its own the open GR on PO {po} would cover invoice "
                            f"{number(key)}, so the receipt may be for that invoice alone")
            if left <= allowed_for(amount):
                whys.append(f"only {_usd(left)} is open for invoice {number(key)}: a "
                            f"leftover, not a goods receipt")
            whole = match.open_gr
            rivals = []
            for other, p in plans.items():
                if other == key or po not in p["pos"]:
                    continue
                claim = p["net"] if p["amounts"][po] is None else p["amounts"][po]
                if claim > 0 and (abs(claim - left) <= allowed_for(claim)
                                  or abs(claim - whole) <= allowed_for(claim)):
                    rivals.append(other)
            rivals.sort(key=age)
            if rivals:
                whys.append(f"invoice(s) {', '.join(number(r) for r in rivals)} on the same "
                            f"PO explain the receipt as well")
            invoice_parts.setdefault(po, []).append((key, left, whys, rivals))

    def blockers(po: str) -> list[str]:
        """Credits on the PO the cancellation rule cannot check (as in _credit_memos)."""
        return sorted((
            k for k, p in plans.items()
            if po in p["pos"]
            and (p["credit"] or ((a := p["amounts"][po]) is not None and a < 0))
            and not (p["credit_rule"] and not parts[(k, po)][0].problems)
        ), key=age)

    edges: set[tuple[_Node, str]] = set()
    found: dict[tuple[_Node, str], tuple[GrResult, Decimal]] = {}
    blocked: dict[tuple[_Node, str], tuple[list[str], list[str]]] = {}
    for po, candidates in invoice_parts.items():
        stop = blockers(po)
        po_whys = ([f"credit(s) {', '.join(number(k) for k in stop)} on the same PO cannot be "
                    f"checked by the code"] if stop else [])
        for key, left, part_whys, rivals in candidates:
            amount = plans[key]["amounts"][po]
            for credit_key, credit_whys in credit_memos.get(po, []):
                credit = -plans[credit_key]["net"]
                if _netted_fit(amount, credit, left, tol) is None:
                    continue  # the pair does not match the receipt at all
                whys = [*part_whys, *credit_whys, *po_whys]
                check = netted_check(amount, credit, left, tol)
                if whys or check is None:
                    # check is None here only for a leftover, already in whys.
                    blocked[((key, po), credit_key)] = (whys, rivals)
                else:
                    edges.add(((key, po), credit_key))
                    found[((key, po), credit_key)] = (check, left)
    pairs, odd_parts, odd_credits = _unique_pairs(edges)

    new_parts = dict(parts)
    netted: dict[str, dict[str, Decimal]] = {}
    for (key, po), credit_key in pairs.items():
        check, left = found[((key, po), credit_key)]
        match = parts[(key, po)][0]
        credit = -plans[credit_key]["net"]
        net = check.net_amount
        allowed = min(net * tol.percent_of_net / 100, tol.cap)
        # The credit memo gives the money back to the PO: the funds are
        # checked against the difference.
        new_po = match.funds_left is not None and net - max(match.funds_left, Decimal(0)) > allowed
        problems = tuple(p for p in match.problems
                         if p not in ("older_invoice_first", "new_po_needed"))
        reasons = [f"The open GR of {_usd(left)} on PO {po} is this invoice less credit memo "
                   f"{number(credit_key)} ({_usd(credit)}): one goods receipt for the two "
                   f"together."]
        if check.shortfall > 0:
            reasons.append(gr_note(check, po) + ".")
        if new_po:
            problems += ("new_po_needed",)
            reasons.append(f"A new PO is needed: PO {po} has {_usd(match.funds_left)} left to "
                           f"invoice, the invoice less the credit memo needs {_usd(net)} on it.")
        new_parts[(key, po)] = (
            match.model_copy(update={"gr": check, "new_po_needed": new_po, "problems": problems}),
            reasons,
        )
        netted.setdefault(key, {})[po] = credit
    for key, by_po in netted.items():
        results[key] = _result(plans[key], new_parts, tol, netted=by_po)
    for (key, po), credit_key in pairs.items():
        check = found[((key, po), credit_key)][0]
        memo = results[credit_key]
        if results[key].gr == "Yes":
            results[credit_key] = memo.model_copy(update={
                "gr": "Yes", "variance": None, "needs_review": False, "problems": (),
                "reasons": (*plans[credit_key]["reasons"],
                            f"No cancellation receipt, but the goods receipt on PO {po} is for "
                            f"invoice {number(key)} less this credit memo."),
                "pos": (memo.pos[0].model_copy(update={"gr": check}),),
            })
        else:
            results[credit_key] = memo.model_copy(update={
                "needs_review": True,
                "reasons": (*memo.reasons,
                            f"The goods receipt on PO {po} may be for invoice {number(key)} "
                            f"less this credit memo, but that invoice is not a Yes "
                            f"({results[key].gr}). To be checked by a person."),
            })
    # More than one pairing possible: no change but a note for a person.
    involved: dict[str, set[str]] = {}
    for (key, po), credit_key in edges:
        involved.setdefault(po, set()).update((key, credit_key))
    flagged: dict[str, list[str]] = {}
    for key, po in odd_parts:
        flagged.setdefault(key, []).append(po)
    for (_, po), credit_key in edges:
        if credit_key in odd_credits:
            flagged.setdefault(credit_key, []).append(po)
    notes: dict[str, list[str]] = {}
    for key, on in sorted(flagged.items()):
        for po in sorted(set(on)):
            others = sorted((k for k in involved[po] if k != key), key=age)
            notes.setdefault(key, []).append(
                f"More than one invoice and credit memo on PO {po} could share one goods "
                f"receipt (with {', '.join(number(k) for k in others)}): which go together "
                f"is not known. To be checked by a person.")
    # A pair that would match the receipt but is not netted: why, for a person.
    paired_parts = {key for key, _ in pairs}
    paired_credits = set(pairs.values())
    for ((key, po), credit_key), (whys, rivals) in sorted(
        blocked.items(), key=lambda e: (e[0][0][1], age(e[0][0][0]), age(e[0][1]))
    ):
        pair_text = f"Invoice {number(key)} less credit memo {number(credit_key)}"
        sentence = (f"{pair_text} would match the goods receipt on PO {po}, but "
                    f"{'; '.join(whys)}. To be checked by a person.")
        if key not in paired_parts:
            notes.setdefault(key, []).append(sentence)
        if credit_key not in paired_credits:
            notes.setdefault(credit_key, []).append(sentence)
        for rival in rivals:
            if rival not in paired_parts:
                notes.setdefault(rival, []).append(
                    f"{pair_text} would also match the goods receipt on PO {po}, as this "
                    f"invoice does: which one it is for is not known. To be checked by a "
                    f"person.")
    for key, added in notes.items():
        results[key] = results[key].model_copy(update={
            "needs_review": True,
            "reasons": (*results[key].reasons, *dict.fromkeys(added)),
        })


def _overall(calls: list[GrCall | None], new_po: bool, blocked: bool) -> TrackerGr:
    if blocked or not calls or None in calls or "Unclear" in calls:
        return "Unclear"
    if all(c == "Yes" for c in calls):
        return "Unclear" if new_po else "Yes"  # a PO without funds never gives a Yes
    if all(c == "No" for c in calls):
        return "No"
    return "Partial"


def _result(
    plan: dict[str, Any], parts: Mapping[tuple[str, str], tuple[PoMatch, list[str]]],
    tol: GrTolerance,
    *,
    netted: Mapping[str, Decimal] | None = None,
) -> MatchResult:
    """The invoice's overall result from its PO parts.

    ``netted``: per PO, the credit memo netted with this invoice's part there
    (_net_pairs). That part then counts with its amount less the credit, for
    the funds and for the invoice's tolerance. Empty = as before.
    """
    invoice: Invoice = plan["invoice"]
    netted = netted or {}
    problems: list[Problem] = list(plan["problems"])
    reasons: list[str] = list(plan["reasons"])
    matches: list[PoMatch] = []
    for po in plan["pos"]:
        match, po_reasons = parts[(invoice.key, po)]
        matches.append(match)
        problems += [p for p in match.problems if p not in problems]
        reasons += po_reasons
    new_po = any(m.new_po_needed for m in matches)
    effective = plan["net"] - sum(netted.values(), Decimal(0))
    allowed = min(effective * tol.percent_of_net / 100, tol.cap)
    # Funds, like the GR, may be short by the invoice's tolerance once, not
    # once per PO.
    lacking = sum(
        (max(m.amount - netted.get(m.po, Decimal(0)) - max(m.funds_left, Decimal(0)),
             Decimal(0)) for m in matches
         if m.gr is not None and m.amount is not None and m.amount > 0
         and m.funds_left is not None),
        Decimal(0),
    )
    if not new_po and plan["net"] > 0 and lacking > allowed:
        new_po = True
        problems.append("new_po_needed")
        reasons.append(
            f"A new PO is needed: over all its POs the invoice needs {_usd(lacking)} more "
            f"than is left to invoice on them."
        )
    calls = [m.gr.gr if m.gr else None for m in matches]
    tied = any("order_unknown" in m.problems for m in matches)
    gr = _overall(calls, new_po, blocked=bool(plan["problems"]) or tied)
    short = sum((m.gr.shortfall for m in matches if m.gr), Decimal(0))
    if gr == "Yes" and short > allowed:
        # The tolerance belongs to the invoice, not to each PO: parts that
        # each pass can still add up to more than the invoice may be short.
        gr = "Partial"
        reasons.append(
            f"Over all its POs the invoice is short {_usd(short)}, "
            f"more than the {_usd(allowed)} it may be."
        )
    variance = None
    if gr != "Unclear":
        parts_variance = [m.gr.variance for m in matches if m.gr and m.gr.variance is not None]
        variance = sum(parts_variance, Decimal(0)) if parts_variance else None
    return MatchResult(
        key=invoice.key, gr=gr, variance=variance, net_amount=plan["net"],
        needs_review=gr in ("Partial", "Unclear") or new_po or "older_invoice_first" in problems
        or any(m.gr is not None and m.gr.needs_review for m in matches),
        new_po_needed=new_po, problems=tuple(dict.fromkeys(problems)), reasons=tuple(reasons),
        pos=tuple(matches), pr_to_po=plan["pr_to_po"],
    )


def match_invoices(
    invoices: Sequence[Invoice],
    pos: Mapping[str, PoSummary],
    conversions: Sequence[PrConversion],
    companies: CompanyRules,
    rules: MatchingRules,
    *,
    exports_fresh: bool,
    gr_lines: Sequence[GrLine],
    recorded_credits: Sequence[Invoice],
) -> dict[str, MatchResult]:
    """Match a run's not-yet-recorded invoices to their POs (plan §4.1 #7).

    The invoices compete for the same POs: each PO's open GR and funds go to
    its invoices oldest first (rules/matching.toml [sharing]). Whatever is not
    certain comes out Unclear for a person; only ``gr_check`` can give a Yes.

    A credit memo on one known PO is checked against the PO's cancellation
    goods receipts in ``gr_lines`` (Material Documents; rules/matching.toml
    [credit_memo]); only ``credit_check`` can give it a Yes. ``gr_lines`` is
    required: leaving it out would quietly turn every credit memo into No.

    ``recorded_credits``: credit memos already recorded in SAP (tracker rows
    not in the open statuses). Their cancellation receipts are not there for
    the open ones. Required too, so no caller forgets them. Their keys must
    differ from the run's.

    With [credit_memo] net_with_invoice, an invoice and a credit memo on one
    PO whose single goods receipt is the difference of the two are Yes
    together (``netted_check``), when no other pairing is possible.
    """
    keys = [i.key for i in invoices]
    if len(set(keys)) != len(keys):
        raise ValueError("invoice keys must be unique in a run")
    results: dict[str, MatchResult] = {}
    plans: dict[str, dict[str, Any]] = {}
    for invoice in invoices:
        company = companies.by_code(invoice.company)
        net = gr_amount(company, invoice.amount, invoice.gst, invoice.qst)
        outcome = _prepare(invoice, net, conversions, rules, exports_fresh)
        if isinstance(outcome, MatchResult):
            results[invoice.key] = outcome
        else:
            plans[invoice.key] = outcome
    recorded = _recorded(recorded_credits, set(keys), conversions, companies, rules)
    waiting: dict[str, set[str]] = {}
    parts = _share(plans, pos, rules, waiting)
    taken_out: set[str] = set()
    credits = _credit_memos(plans, pos, parts, gr_lines, rules, recorded, taken_out)
    for key, plan in plans.items():
        if plan["credit_rule"]:
            results[key] = _credit_result(plan, parts, credits[key])
        else:
            results[key] = _result(plan, parts, rules.gr_tolerance)
    if rules.credit_memo.net_with_invoice:
        _net_pairs(plans, parts, credits, waiting, rules, results, taken_out)
    return {key: results[key] for key in keys}


def _recorded(
    credits: Sequence[Invoice], open_keys: set[str], conversions: Sequence[PrConversion],
    companies: CompanyRules, rules: MatchingRules,
) -> dict[str, tuple[Invoice, Decimal, list[str]]]:
    """Recorded credit memos as (invoice, amount to cover, the POs its PR/PO cell names).

    A cell that names several POs counts on each of them (cautious: it may
    have used a receipt on any). A cell that cannot be read in full counts on
    the POs that can be read.
    """
    keys = [c.key for c in credits]
    if len(set(keys)) != len(keys) or open_keys.intersection(keys):
        raise ValueError("recorded credit memo keys must be unique and not those of the run")
    out: dict[str, tuple[Invoice, Decimal, list[str]]] = {}
    for credit in credits:
        company = companies.by_code(credit.company)
        net = gr_amount(company, credit.amount, credit.gst, credit.qst)
        if net >= 0:
            raise ValueError(f"recorded credit memo {credit.key} has nothing to credit")
        cell = parse_pr_po(credit.pr_po, rules.pr_po)
        pos = _resolve(cell.refs, credit.company, conversions)[0] if cell.refs else []
        out[credit.key] = (credit, net, pos)
    return out
