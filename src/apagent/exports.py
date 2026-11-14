"""SAP exports as plain data (plan §4.1 #6).

M2, first piece: the shapes the matching works on. The loaders that read the
real PO list, Material Documents, Requisition to Procurement and Minor
Purchasing files come once the exports are in the sandbox; they turn each
file into these models and do the filtering (four companies only, exact
duplicates dropped, freshness).

Amounts are in the PO's own currency. Nothing here does I/O.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from apagent.money import Money

Number = Field(min_length=1, max_length=40)


class _Row(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)


class PoLine(_Row):
    """One line of the PO list."""

    company: str = Number  # company code, for example "1391"
    po: str = Number
    item: str = ""
    supplier_id: str = ""
    supplier_name: str = ""
    short_text: str = ""  # cut off at 40 characters in SAP: a hint, not a key
    # None until the export has a currency column (plan §12.1 #16).
    currency: str | None = None
    delivered: Money  # value of goods received
    invoiced: Money  # value already invoiced in SAP
    # The export's "Net Order Value": what was ordered. None when not given.
    net_value: Money | None = None
    # The export's "Amount to invoice" and "Amount to deliver". Shown to the
    # reviewer only: on lines that can be invoiced without a goods receipt
    # "Amount to invoice" is more than Delivered - Invoiced (DATA_PROFILE.md).
    to_invoice: Money | None = None
    to_deliver: Money | None = None
    status: str = ""  # the export's "Status of document"
    delivery_date: date | None = None
    receptor: str = ""
    cost_center: str = ""
    gl_account: str = ""
    wbs: str = ""


class GrLine(_Row):
    """One goods-receipt line of Material Documents."""

    company: str = Number
    po: str = Number
    item: str = ""
    # The export's "Pos.": seems to be the PO item divided by 10; not relied on.
    pos: int | None = None
    material_document: str = ""
    posting_date: date | None = None
    movement_type: str = ""  # 101 = goods receipt, 102 = its reversal (negative)
    amount: Money  # in the document currency
    currency: str | None = None
    # Holds an invoice number on only about 29% of lines (plan §2.3).
    reference: str = ""


class PrConversion(_Row):
    """A requisition and the PO it became (Requisition to Procurement, Minor Purchasing)."""

    company: str = Number
    pr: str = Number
    # None while the requisition has not been turned into a PO.
    po: str | None = None
    minor: bool = False
    status: str = ""  # the export's "Status of document", e.g. Cancelled


class PoSummary(_Row):
    """All lines of one PO added up. The matching works per PO, not per line."""

    company: str
    po: str
    supplier_id: str
    currency: str | None
    delivered: Decimal
    invoiced: Decimal
    # None when any line's amount to invoice is unknown.
    to_invoice: Decimal | None
    # What was ordered; None when any line's net order value is unknown.
    net_value: Decimal | None = None
    # None when any line's amount to deliver is unknown.
    to_deliver: Decimal | None = None
    statuses: tuple[str, ...] = ()  # the distinct line statuses, in line order
    lines: tuple[PoLine, ...]

    @property
    def funds_left(self) -> Decimal | None:
        """What can still be invoiced on the PO; None = not known.

        Ordered - Invoiced, and the export's own "Amount to invoice"; the lower
        of the two when both are known.
        """
        known = [] if self.net_value is None else [self.net_value - self.invoiced]
        if self.to_invoice is not None:
            known.append(self.to_invoice)
        return min(known) if known else None

    @property
    def open_gr(self) -> Decimal:
        """Goods received and not yet invoiced, over all lines.

        Delivered - Invoiced (plan §12.1 #5). When the export also gives the
        amounts still to invoice and to deliver, their difference is the same
        figure seen from the other side (Arko, Nov 14, 2026); where SAP's two
        views disagree the lower one counts. A line invoiced beyond its
        deliveries lowers the total. Both are the cautious side: they can only
        make a GR = Yes less likely.
        """
        received = self.delivered - self.invoiced
        if self.to_invoice is None or self.to_deliver is None:
            return received
        return min(received, self.to_invoice - self.to_deliver)


class MixedPoError(ValueError):
    """The lines of one PO disagree on company, supplier or currency."""


def summarize_pos(lines: Iterable[PoLine]) -> dict[str, PoSummary]:
    """Group PO lines by PO number. Raises MixedPoError if a PO's lines disagree."""
    grouped: dict[str, list[PoLine]] = {}
    for line in lines:
        grouped.setdefault(line.po, []).append(line)
    out: dict[str, PoSummary] = {}
    for po, rows in grouped.items():
        first = rows[0]
        items = [r.item for r in rows if r.item]
        if len(set(items)) != len(items):
            # The loader drops exact duplicates; a line counted twice would
            # double the PO's goods receipts.
            raise MixedPoError(f"PO {po}: an item appears more than once")
        for name in ("company", "supplier_id", "currency"):
            values = {getattr(r, name) for r in rows}
            if len(values) > 1:
                raise MixedPoError(f"PO {po}: lines disagree on {name}: {sorted(map(str, values))}")
        unknown = any(r.to_invoice is None for r in rows)
        no_net = any(r.net_value is None for r in rows)
        no_deliver = any(r.to_deliver is None for r in rows)
        out[po] = PoSummary(
            company=first.company,
            po=po,
            supplier_id=first.supplier_id,
            currency=first.currency,
            delivered=sum((r.delivered for r in rows), Decimal(0)),
            invoiced=sum((r.invoiced for r in rows), Decimal(0)),
            to_invoice=None if unknown else sum((r.to_invoice for r in rows), Decimal(0)),
            net_value=None if no_net else sum((r.net_value for r in rows), Decimal(0)),
            to_deliver=None if no_deliver else sum((r.to_deliver for r in rows), Decimal(0)),
            statuses=tuple(dict.fromkeys(r.status for r in rows if r.status)),
            lines=tuple(rows),
        )
    return out
