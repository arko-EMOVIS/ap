"""Rule matching: PR to PO, GR calculation, GR Variance (plan §4.1 #7).

M1 holds the GR calculation only (plan §3.2, §12.1 #5). It is the one place
that can say GR = Yes (CLAUDE.md hard rule 4). Sharing a PO's open GR across
several invoices, oldest first, is M2 and happens before this is called.
"""

from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict

from apagent.money import Money, require_money
from apagent.naming import excel_amount_text
from apagent.rules import Company, GrTolerance

GrCall = Literal["Yes", "Partial", "No", "Unclear"]


class GrResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    gr: GrCall
    # The tracker's GR Variance: None = leave blank; a negative amount is a
    # shortfall and shows as (18.40) in the column's number format.
    variance: Decimal | None
    net_amount: Decimal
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
    No       no GR is open
    Unclear  the amount is zero or negative (credit memo): not a GR question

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
            needs_review=call in ("Partial", "Unclear"),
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
    return result("Partial", shortfall, allowed, "open GR is short by more than the tolerance")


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
    "currency_mismatch",  # invoice and PO currencies differ
    "split_unknown",  # several POs and no amount per PO
    "split_does_not_add_up",  # the amounts per PO do not add up to the invoice
    "credit_memo",  # zero or negative amount
    "new_po_needed",  # the PO has no funds left for the full invoice
    "older_invoice_first",  # the open GR goes to an older invoice on the same PO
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
