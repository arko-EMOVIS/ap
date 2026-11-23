"""The record: an invoice, its lines, flags, documents and history (AP_Plan.md §5, §9.1).

These models are the contract shared by the store (``ap.io.store``), the tracker import, the
screens and *Make AP Spreadsheet*. They hold plain data and do no I/O.

- Money is ``Decimal`` (``ap.money.Money``: at most two places), never float.
- Dates are ``datetime.date``; moments (history, imports) are timezone-aware ``datetime``.
- The invoice-level spreadsheet fields (``pr_po``, ``requestor``, ``gl``, ``cost_center``,
  ``gr``…) are kept exactly as the AP spreadsheet shows them, so a checkpoint reproduces the
  tracker column by column. ``lines`` are the structured breakdown (one per PO or requestor)
  that flags and reminders work from (P4, P7).
- ``status`` is never typed by a person (hard rule 4). It is set by code: the tracker import
  (from the tracker's own Status formula) and, from P4, the flags engine. Void is a status:
  nothing is ever deleted. The store's ``set_status`` and ``NewInvoice.status`` are for code
  only and are never offered to the page (``ap.app.bridge``): a person cannot type Ready.
"""

from __future__ import annotations

import json
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from ap.money import Money


class Status(StrEnum):
    """The stage of an invoice (AP_Plan.md §5). The values are the words shown to people."""

    PENDING = "Pending"
    READY = "Ready to Record"
    RECORDED = "Recorded"
    PAID = "Paid"
    VOID = "Void"


class FlagCode(StrEnum):
    """Why an invoice needs a look. Stable codes; ``FLAG_LABELS`` holds the words shown."""

    # Worked out from the invoice and the SAP exports (P4, AP_Plan.md §5).
    VENDOR_NOT_SET_UP = "vendor_not_set_up"
    NO_PO = "no_po"
    PR_PENDING_APPROVAL = "pr_pending_approval"
    PO_PENDING_APPROVAL = "po_pending_approval"
    NO_GR = "no_gr"
    PARTIAL_GR = "partial_gr"
    PO_OVER_INVOICED = "po_over_invoiced"
    NEW_PO_NEEDED = "new_po_needed"
    # Added by a person, with a note.
    MANUAL = "manual"
    # From the tracker import (P2): something a person must check, never a guess.
    PDF_NOT_FOUND = "pdf_not_found"
    PDF_AMBIGUOUS = "pdf_ambiguous"
    UNREADABLE = "unreadable"
    STATUS_DIFFERS = "status_differs"
    NOT_REVIEWED = "not_reviewed"


FLAG_LABELS: dict[FlagCode, str] = {
    FlagCode.VENDOR_NOT_SET_UP: "Vendor Not Set Up",
    FlagCode.NO_PO: "No PO",
    FlagCode.PR_PENDING_APPROVAL: "PR Pending Approval",
    FlagCode.PO_PENDING_APPROVAL: "PO Pending Approval",
    FlagCode.NO_GR: "No GR",
    FlagCode.PARTIAL_GR: "Partial GR",
    FlagCode.PO_OVER_INVOICED: "PO Over-Invoiced",
    FlagCode.NEW_PO_NEEDED: "New PO Needed",
    FlagCode.MANUAL: "Manual Flag",
    FlagCode.PDF_NOT_FOUND: "PDF Not Found",
    FlagCode.PDF_AMBIGUOUS: "Several PDFs Match",
    FlagCode.UNREADABLE: "Could Not Read",
    FlagCode.STATUS_DIFFERS: "Status Differs From Tracker",
    FlagCode.NOT_REVIEWED: "Not Reviewed",
}


class HistoryAction(StrEnum):
    CREATED = "created"
    EDITED = "edited"
    STATUS = "status"
    LINES = "lines"
    FLAGS = "flags"
    DOCUMENT = "document"


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class InvoiceFields(_Model):
    """The AP spreadsheet's input columns, one field each (``TRACKER_COLUMNS``).

    Everything may be blank: an imported row is kept even when a cell is missing or could
    not be read (it then carries a flag). ``unread_cells`` keeps, by tracker header, the text
    of a cell that could not be read as its type, so nothing typed is lost and a checkpoint
    can write it back as it was.
    """

    date_received: date | None = None
    company: str | None = None  # four-digit code, e.g. "1391"
    vendor_id: str | None = None
    vendor_name: str | None = None
    invoice_number: str | None = None
    invoice_date: date | None = None
    currency: str | None = None
    tax: Money | None = None
    gst: Money | None = None
    qst: Money | None = None
    amount: Money | None = None
    description: str | None = None
    requestor: str | None = None
    pr_po: str | None = None  # as typed: "4500952118", "N/A", "No", "PR 2000…", "45…/45…"
    gr: str | None = None  # Yes, Partial, No, N/A
    gr_variance: Money | None = None
    follow_up_date: date | None = None
    follow_up_attempts: int | None = Field(default=None, ge=0)
    last_update: date | None = None
    recorder: str | None = None
    date_recorded: date | None = None
    notes: str | None = None
    gl: str | None = None
    cost_center: str | None = None  # the tracker's "WBS/Cost Center"
    service_period: str | None = None
    passthrough: str | None = None
    project: str | None = None
    passthrough_month: date | None = None
    payment_date: date | None = None
    paid_by: str | None = None
    reviewed_by: str | None = None
    sap_doc: str | None = None
    sap_payment: str | None = None
    unread_cells: dict[str, str] = Field(default_factory=dict)


# Field -> the AP spreadsheet's header, in the tracker's column order (A to AG; the formula
# columns Age, Aging Range, Status and File Name follow, see ``TRACKER_FORMULA_COLUMNS``).
TRACKER_COLUMNS: dict[str, str] = {
    "date_received": "Date Received",
    "company": "Company",
    "vendor_id": "Vendor ID",
    "vendor_name": "Vendor Name",
    "invoice_number": "Invoice #",
    "invoice_date": "Invoice Date",
    "currency": "Currency",
    "tax": "Tax",
    "gst": "GST",
    "qst": "QST",
    "amount": "Amount",
    "description": "Description",
    "requestor": "Requestor",
    "pr_po": "PR/PO",
    "gr": "GR",
    "gr_variance": "GR Variance",
    "follow_up_date": "Follow-Up Date",
    "follow_up_attempts": "# of Follow-Up Attempts",
    "last_update": "Last Update",
    "recorder": "Recorder",
    "date_recorded": "Date Recorded",
    "notes": "Notes",
    "gl": "GL",
    "cost_center": "WBS/Cost Center",
    "service_period": "Service Period",
    "passthrough": "Passthrough",
    "project": "Project",
    "passthrough_month": "Passthrough Month",
    "payment_date": "Payment Date",
    "paid_by": "Paid By",
    "reviewed_by": "Reviewed By",
    "sap_doc": "SAP Doc #",
    "sap_payment": "SAP Payment #",
}
TRACKER_FORMULA_COLUMNS: tuple[str, ...] = ("Age", "Aging Range", "Status", "File Name")

# Fields a person may change through ``Store.update_invoice`` (every spreadsheet field).
# ``status`` is not one of them: code sets it (hard rule 4).
EDITABLE_FIELDS: frozenset[str] = frozenset(TRACKER_COLUMNS) | {"unread_cells"}


class LineFields(_Model):
    """One line of an invoice: its own PO (or PR), amount and requestor (AP_Plan.md §5).

    ``amount`` is None when the invoice has not been split between its lines yet."""

    po: str | None = None
    pr: str | None = None
    minor_pr: bool = False
    no_po_needed: bool = False
    amount: Money | None = None
    requestor: str | None = None
    gl: str | None = None
    cost_center: str | None = None
    note: str | None = None


class InvoiceLine(LineFields):
    id: int
    line_no: int = Field(ge=1)


class FlagFields(_Model):
    code: FlagCode
    note: str | None = None
    manual: bool = False


class Flag(FlagFields):
    id: int
    raised_at: datetime
    raised_by: str


class DocumentFields(_Model):
    """A PDF of the invoice. ``path`` is relative to the AP root (the sandbox root until
    go-live), with ``/`` between the parts, so it reads the same on any machine."""

    path: str = Field(min_length=1)
    sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    size: int | None = Field(default=None, ge=0)
    role: Literal["invoice"] = "invoice"


class Document(DocumentFields):
    id: int
    added_at: datetime
    added_by: str


class NewInvoice(InvoiceFields):
    """What ``Store.add_invoice`` takes."""

    status: Status = Status.PENDING
    lines: tuple[LineFields, ...] = ()
    flags: tuple[FlagFields, ...] = ()
    documents: tuple[DocumentFields, ...] = ()
    import_id: int | None = None
    source_row: int | None = Field(default=None, ge=1)  # the tracker's Excel row


class Invoice(InvoiceFields):
    """An invoice as the store holds it now (current lines, flags and documents only)."""

    id: int
    status: Status
    lines: tuple[InvoiceLine, ...] = ()
    flags: tuple[Flag, ...] = ()
    documents: tuple[Document, ...] = ()
    import_id: int | None = None
    source_row: int | None = None
    created_at: datetime
    updated_at: datetime


class HistoryEntry(_Model):
    """One change to the record: who, when, field, old, new (CLAUDE.md, "Code conventions")."""

    id: int
    invoice_id: int
    at: datetime
    by: str
    action: HistoryAction
    field: str | None = None
    old: str | None = None
    new: str | None = None
    note: str | None = None


class NewImport(_Model):
    """One run of the tracker import, kept for the record."""

    source: str  # the tracker file's path as read
    source_modified: datetime | None = None
    source_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    rows_read: int = Field(ge=0)
    note: str | None = None


class ImportRecord(NewImport):
    id: int
    at: datetime
    by: str
    invoices_added: int = 0


def history_text(value: Any) -> str | None:
    """A value as written in the history: exact and readable, None for blank."""
    if value is None:
        return None
    if isinstance(value, StrEnum):
        return value.value
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, dict):
        return json.dumps(value, sort_keys=True, ensure_ascii=False) if value else None
    return str(value)


class AppRecord(_Model):
    """One entry in a screen's own append-only log (``Store.add_record``): the Directory's
    people, reminders sent, SAP export loads, settings and the like.

    Nothing is changed or deleted: a newer entry with the same ``(area, kind, key)`` replaces
    the older one for reading (``Store.records(..., latest_only=True)``), and the older ones stay
    as its history. ``data`` is JSON-safe (money and dates as text). ``invoice_id`` ties an entry
    to an invoice when it is about one (a reminder sent), so the invoice page can show it."""

    id: int
    area: str
    kind: str
    key: str
    data: dict[str, Any]
    invoice_id: int | None = None
    at: datetime
    by: str
    note: str | None = None
