"""The exact formats Claude's answers must have (plan §5, §4.2).

Three tasks: triage (what kind of email), read (the invoice's fields) and
exception (an opinion on an unclear PO match). An answer that does not fit
its format is rejected, never repaired (CLAUDE.md hard rule 4).

None of these formats has a GR field: Claude cannot say GR = Yes. PO
suggestions go to Agent Suggestion, never into PR/PO.

Some checks need facts from the question (the email's attachment names,
the shortlisted POs, the invoice's net amount). They are passed in as
validation context under the ``CTX_*`` keys; the question/answer protocol
does that with the question's own data.
"""

from __future__ import annotations

from datetime import date
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, model_validator

from apagent.money import Money, exact_decimal

CTX_ATTACHMENT_NAMES = "attachment_names"
CTX_CANDIDATE_POS = "candidate_pos"
CTX_NET_AMOUNT = "net_amount"

Text = Field(min_length=1, max_length=2000)


class _Answer(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)


class Confidence(StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


# --- Triage (plan §4.1 #2) ------------------------------------------------------


class EmailType(StrEnum):
    INVOICE = "invoice"
    CREDIT_MEMO = "credit_memo"
    STATEMENT = "statement"
    REMITTANCE = "remittance"
    PORTAL_LINK = "portal_link"
    BANK_DETAIL_CHANGE = "bank_detail_change"
    OTHER = "other"


class TriageAnswer(_Answer):
    email_type: EmailType
    confidence: Confidence
    reason: str = Text
    # Names of the attachments that are invoices or credit memos to read.
    invoice_attachments: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _check(self, info: ValidationInfo) -> TriageAnswer:
        billable = self.email_type in (EmailType.INVOICE, EmailType.CREDIT_MEMO)
        if self.invoice_attachments and not billable:
            raise ValueError(f"invoice_attachments given for a {self.email_type.value} email")
        if len(set(self.invoice_attachments)) != len(self.invoice_attachments):
            raise ValueError("an attachment is listed twice")
        known = (info.context or {}).get(CTX_ATTACHMENT_NAMES)
        if known is not None:
            unknown = [n for n in self.invoice_attachments if n not in known]
            if unknown:
                raise ValueError(f"not an attachment of this email: {unknown}")
        return self


# --- Read (plan §4.1 #3) ----------------------------------------------------------


class Currency(StrEnum):
    CAD = "CAD"
    EUR = "EUR"
    GBP = "GBP"
    USD = "USD"


class Read[T](_Answer):
    """One field read from the PDF: the value, how sure, and the page it is on.

    ``value`` is null when the document does not show the field.
    """

    value: T | None
    confidence: Confidence
    page: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def _check(self) -> Read[T]:
        if self.value is not None and self.page is None:
            raise ValueError("a value needs the page it was read from")
        if self.value is None and self.page is not None:
            raise ValueError("a page was given without a value")
        return self


Line = Field(min_length=1, max_length=500)


class ReadAnswer(_Answer):
    document_type: Literal["invoice", "credit_memo"]
    vendor_name: Read[str]
    invoice_number: Read[str]
    invoice_date: Read[date]
    currency: Read[Currency]
    # Amounts exactly as printed, as text ("13428.00"); the code applies the
    # credit-memo sign and checks that the parts add up.
    total: Read[Money]
    tax: Read[Money]
    gst: Read[Money]
    qst: Read[Money]
    billed_entity: Read[str]
    # Every PO or PR number printed on the document; empty if none.
    po_numbers: tuple[Read[str], ...] = ()
    service_period: Read[str]
    remit_to: Read[str]
    suggested_description: str = Line
    notes: str = Field(default="", max_length=2000)

    @model_validator(mode="after")
    def _check(self) -> ReadAnswer:
        if any(po.value is None for po in self.po_numbers):
            raise ValueError("po_numbers must not hold empty entries")
        for name in ("vendor_name", "invoice_number", "billed_entity"):
            if getattr(self, name).value == "":
                raise ValueError(f"{name} is empty text; use null when it is not shown")
        return self


# --- Exception (plan §4.1 #8) -------------------------------------------------------


class Allocation(_Answer):
    po: str = Field(min_length=1, max_length=40)
    amount: Money


class ExceptionAnswer(_Answer):
    # po: one PO from the shortlist. split: several. cannot_tell: needs a person.
    suggestion: Literal["po", "split", "cannot_tell"]
    allocations: tuple[Allocation, ...] = ()
    reasons: tuple[str, ...] = Field(min_length=1)
    note_for_reviewer: str = Field(default="", max_length=2000)
    confidence: Confidence

    @model_validator(mode="after")
    def _check(self, info: ValidationInfo) -> ExceptionAnswer:
        count = len(self.allocations)
        wanted = {"po": count == 1, "split": count >= 2, "cannot_tell": count == 0}
        if not wanted[self.suggestion]:
            raise ValueError(f"'{self.suggestion}' does not go with {count} allocation(s)")
        if any(not r for r in self.reasons):
            raise ValueError("a reason is empty")
        pos = [a.po for a in self.allocations]
        if len(set(pos)) != len(pos):
            raise ValueError("a PO is listed twice")
        if any(a.amount == 0 for a in self.allocations):
            raise ValueError("an allocation of zero")
        context = info.context or {}
        shortlist = context.get(CTX_CANDIDATE_POS)
        if shortlist is not None:
            outside = [po for po in pos if po not in shortlist]
            if outside:
                raise ValueError(f"not on the shortlist: {outside}")
        net = context.get(CTX_NET_AMOUNT)
        if net is not None and self.allocations:
            total = sum(a.amount for a in self.allocations)
            if total != exact_decimal(net):
                raise ValueError(f"allocations add up to {total}, the net amount is {net}")
        return self
