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
    # The export's "Amount to invoice": what is left on the PO line. None
    # when the export does not say.
    to_invoice: Money | None = None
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
    material_document: str = ""
    posting_date: date | None = None
    amount: Money
    # Holds an invoice number on only about 29% of lines (plan §2.3).
    reference: str = ""


class PrConversion(_Row):
    """A requisition and the PO it became (Requisition to Procurement, Minor Purchasing)."""

    company: str = Number
    pr: str = Number
    # None while the requisition has not been turned into a PO.
    po: str | None = None
    minor: bool = False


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
    lines: tuple[PoLine, ...]

    @property
    def open_gr(self) -> Decimal:
        """Goods received and not yet invoiced: Delivered - Invoiced, over all lines.

        A line invoiced beyond its deliveries lowers the PO's total, which is
        the cautious side: it can only make a GR = Yes less likely.
        """
        return self.delivered - self.invoiced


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
        for name in ("company", "supplier_id", "currency"):
            values = {getattr(r, name) for r in rows}
            if len(values) > 1:
                raise MixedPoError(f"PO {po}: lines disagree on {name}: {sorted(map(str, values))}")
        unknown = any(r.to_invoice is None for r in rows)
        out[po] = PoSummary(
            company=first.company,
            po=po,
            supplier_id=first.supplier_id,
            currency=first.currency,
            delivered=sum((r.delivered for r in rows), Decimal(0)),
            invoiced=sum((r.invoiced for r in rows), Decimal(0)),
            to_invoice=None if unknown else sum((r.to_invoice for r in rows), Decimal(0)),
            lines=tuple(rows),
        )
    return out
