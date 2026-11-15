"""The Vendor Items export (SAP vendor subledger) as plain data.

Used only for the "already posted" check (``posted.py``, Decisions 22). The
export is optional: a missing file is not an error and is not part of the
"exports are fresh" test. Amounts are in the document currency, exact cents.
Nothing here does I/O; ``io/export_files.py`` reads the files.

In SAP an invoice is below zero and a credit memo above zero.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from apagent.exports import _Bad, _Cells, _model
from apagent.io.tables import Table
from apagent.money import Money
from apagent.rules import CompanyRules, VendorItemsFile


class VendorItem(BaseModel):
    """One invoice or credit-memo posting of a vendor."""

    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)

    company: str = Field(min_length=1, max_length=40)
    supplier_id: str = ""
    document_number: str = Field(min_length=1, max_length=40)
    document_type: str = ""
    reference: str = ""  # the vendor's invoice number as SAP holds it (cut at 16 characters)
    # Length of the Reference before its spaces were trimmed: SAP's cut can end
    # on a space. None = not known (the trimmed length is used).
    reference_length: int | None = None
    text: str = ""  # free text, usually "<vendor> Inv. <number>"
    document_date: date | None = None
    posting_date: date | None = None
    clearing_date: date | None = None  # None while the item is open
    amount: Money  # in the document currency; below zero = invoice
    currency: str | None = None


class VendorItemsFileReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    file_name: str
    modified: datetime
    rows_read: int
    other_companies: int
    other_types: int  # payments, clearings and so on: not invoices
    duplicates_dropped: int
    rows_kept: int  # invoices and credit memos of our companies
    rejected: tuple[str, ...]  # "row 17: <column> ..."; row = sheet row


class VendorItems(BaseModel):
    model_config = ConfigDict(frozen=True)

    items: tuple[VendorItem, ...] = ()
    files: tuple[VendorItemsFileReport, ...] = ()
    problems: tuple[str, ...] = ()

    @property
    def saved(self) -> date | None:
        """The date of the oldest file: how old the check's data may be.
        None when there is no file."""
        return min((f.modified.date() for f in self.files), default=None)


def _raw_length(raw: Any, trimmed: str) -> int:
    return len(raw) if isinstance(raw, str) else len(trimmed)


def build_vendor_items(
    tables: Mapping[str, Table], spec: VendorItemsFile, companies: CompanyRules
) -> VendorItems:
    """One table per file (keyed by file name). A column that is missing is a
    problem for that file, which is then skipped; a bad row is rejected."""
    ours = {c.code for c in companies.company}
    types = {t.strip() for t in spec.invoice_document_types}
    items: list[VendorItem] = []
    reports: list[VendorItemsFileReport] = []
    problems: list[str] = []
    for name, table in tables.items():
        missing = [h for h in spec.columns.values() if h not in table.headers]
        for header in missing:
            problems.append(f"Vendor Items file {name}: column {header!r} not found")
        if missing:
            continue
        index = {h: i for i, h in enumerate(table.headers)}
        other = other_types = dupes = kept = 0
        rejected: list[str] = []
        seen: set[tuple[Any, ...]] = set()
        for n, row in enumerate(table.rows, start=2):
            c = _Cells(spec, index, row)  # type: ignore[arg-type]
            if c.text("company") not in ours:
                other += 1
            elif c.text("document_type") not in types:
                other_types += 1
            elif row in seen:
                dupes += 1
            else:
                seen.add(row)
                try:
                    items.append(
                        _model(
                            VendorItem,
                            company=c.text("company"),
                            supplier_id=c.text("supplier_id"),
                            document_number=c.text("document_number"),
                            document_type=c.text("document_type"),
                            reference=c.text("reference"),
                            reference_length=_raw_length(c.raw("reference"), c.text("reference")),
                            text=c.text("text"),
                            document_date=c.day("document_date"),
                            posting_date=c.day("posting_date"),
                            clearing_date=c.day("clearing_date"),
                            amount=c.money("amount", required=True),
                            currency=c.text("currency").upper() or None,
                        )
                    )
                    kept += 1
                except _Bad as exc:
                    rejected.append(f"row {n}: {exc}")
        reports.append(
            VendorItemsFileReport(
                file_name=table.name,
                modified=table.modified,
                rows_read=len(table.rows),
                other_companies=other,
                other_types=other_types,
                duplicates_dropped=dupes,
                rows_kept=kept,
                rejected=tuple(rejected),
            )
        )
    return VendorItems(items=tuple(items), files=tuple(reports), problems=tuple(problems))


def tracker_amount(item: VendorItem) -> Decimal:
    """The item's amount the way the tracker writes it: an invoice above zero,
    a credit memo below zero (SAP has them the other way round)."""
    return -item.amount
