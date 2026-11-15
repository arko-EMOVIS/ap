"""Run the "already posted" check over the tracker's rows (read-only).

Pure: takes tracker rows and the loaded Vendor Items, returns plain data for a
report; the command does the reading and printing. Nothing is written.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from apagent.io.tracker import TrackerRow
from apagent.match_run import OPEN_STATUSES
from apagent.posted import PostedFinding, find_posted
from apagent.vendor_items import VendorItem, VendorItems


class PostedRow(BaseModel):
    """A tracker row with at least one finding."""

    model_config = ConfigDict(frozen=True)

    row: int  # tracker row number
    company: str | None
    vendor_id: str | None
    vendor_name: str | None
    invoice_number: str | None
    amount: Decimal | None
    currency: str | None
    status: str | None
    is_open: bool  # not recorded in SAP yet according to the tracker
    findings: tuple[PostedFinding, ...]  # strongest first

    @property
    def strength(self) -> str:
        return self.findings[0].strength


class Counts(BaseModel):
    """Rows by their strongest finding."""

    model_config = ConfigDict(frozen=True)

    posted: int = 0
    probable: int = 0
    none: int = 0


class PostedRun(BaseModel):
    model_config = ConfigDict(frozen=True)

    # Date the oldest Vendor Items file was saved; None when there is no file
    # (then nothing was checked and ``checked`` is 0).
    saved: date | None
    rows: tuple[PostedRow, ...]  # only rows with a finding, in tracker order
    open: Counts  # tracker rows not yet recorded
    closed: Counts  # recorded, paid and other rows
    checked: int  # rows that had a company, vendor ID and invoice number
    skipped: tuple[int, ...]  # row numbers missing one of those three


def run_posted(rows: Sequence[TrackerRow], vendor_items: VendorItems) -> PostedRun:
    """The ``already posted`` check for every tracker row.

    ``vendor_items`` is what ``load_vendor_items`` returns. With no items
    nothing is checked: a missing export says nothing.
    """
    if not vendor_items.files:
        return PostedRun(saved=None, rows=(), open=Counts(), closed=Counts(), checked=0,
                         skipped=())
    by_supplier: dict[tuple[str, str], list[VendorItem]] = {}
    for item in vendor_items.items:
        by_supplier.setdefault((item.company, item.supplier_id.strip().lstrip("0")), []).append(
            item
        )
    found: list[PostedRow] = []
    skipped: list[int] = []
    tally = {True: [0, 0, 0], False: [0, 0, 0]}
    checked = 0
    for row in rows:
        company = (row.company or "").strip()
        vendor = (row.vendor_id or "").strip().lstrip("0")
        number = (row.invoice_number or "").strip()
        if not (company and vendor and number):
            skipped.append(row.row)
            continue
        checked += 1
        is_open = (row.status or "").strip().casefold() in OPEN_STATUSES
        findings = find_posted(
            company, vendor, number, row.amount, row.currency,
            by_supplier.get((company, vendor), ()),
        )
        slot = 2 if not findings else 0 if findings[0].strength == "posted" else 1
        tally[is_open][slot] += 1
        if findings:
            found.append(
                PostedRow(
                    row=row.row, company=row.company, vendor_id=row.vendor_id,
                    vendor_name=row.vendor_name, invoice_number=row.invoice_number,
                    amount=row.amount, currency=row.currency, status=row.status,
                    is_open=is_open, findings=findings,
                )
            )
    return PostedRun(
        saved=vendor_items.saved,
        rows=tuple(found),
        open=Counts(posted=tally[True][0], probable=tally[True][1], none=tally[True][2]),
        closed=Counts(posted=tally[False][0], probable=tally[False][1], none=tally[False][2]),
        checked=checked,
        skipped=tuple(skipped),
    )
