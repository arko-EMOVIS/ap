"""Rule matching: PR to PO, GR calculation, GR Variance (plan §4.1 #7).

M1 holds the GR calculation only (plan §3.2, §12.1 #5). It is the one place
that can say GR = Yes (CLAUDE.md hard rule 4). Sharing a PO's open GR across
several invoices, oldest first, is M2 and happens before this is called.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict

from apagent.money import require_money
from apagent.naming import excel_amount_text
from apagent.rules import GrTolerance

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
    reason: str


def open_gr(delivered: Decimal, invoiced: Decimal) -> Decimal:
    """Goods received and not yet invoiced on a PO: Delivered - Invoiced."""
    return require_money(delivered, "delivered") - require_money(invoiced, "invoiced")


def gr_check(net_amount: Decimal, open_gr: Decimal, tolerance: GrTolerance) -> GrResult:
    """Does the open GR cover the invoice's net amount?

    Yes      covered, or short by no more than the tolerance
    Partial  some GR is open, but short by more than the tolerance
    No       no GR is open
    Unclear  the net amount is zero or negative (credit memo): not a GR question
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
