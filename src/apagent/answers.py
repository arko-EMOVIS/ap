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
    # Added from the inbox profile (November 15, 2026; DATA_PROFILE.md):
    # a forwarded SAP goods-receipt email, usually with the invoice beside it
    GOODS_RECEIPT = "goods_receipt"
    # a vendor chasing payment, often with a copy of the invoice
    REMINDER = "reminder"
    # the AP team's own outgoing mail (chase lists with invoices re-attached)
    AP_OUTGOING = "ap_outgoing"
    OTHER = "other"


# The kinds of email that can bring an invoice or credit memo to read. A
# statement can come with its invoices, a reminder with a copy of the unpaid
# one, a goods-receipt forward with the invoice it is for. The AP team's own
# outgoing mail only re-attaches invoices it already has: nothing to read.
CAN_CARRY_INVOICES = frozenset(
    {
        EmailType.INVOICE,
        EmailType.CREDIT_MEMO,
        EmailType.STATEMENT,
        EmailType.REMINDER,
        EmailType.GOODS_RECEIPT,
    }
)


class TriageAnswer(_Answer):
    email_type: EmailType
    confidence: Confidence
    reason: str = Text
    # The attachments that are invoices or credit memos to read, by the label
    # the question lists them under (unique within the email, see collect).
    invoice_attachments: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _check(self, info: ValidationInfo) -> TriageAnswer:
        billable = self.email_type in CAN_CARRY_INVOICES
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


class AccountCharge(_Answer):
    """What one account is charged on an invoice that covers several accounts.

    An AWS invoice for a paying account lists the charges of each linked
    account; each account has its own PO. One entry per account, with that
    account's total as printed and the page it is on.
    """

    account: str = Field(min_length=1, max_length=60)
    amount: Money
    page: int = Field(ge=1)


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
    # The customer account number printed on the invoice, if any. AWS bills
    # one invoice per account, and the account decides the PO (the tracker's
    # AWS PO Tracker sheet); the code looks it up, Claude only reads it.
    account_number: Read[str]
    # Only when the document itself splits its total by account; else empty.
    # The code checks that the parts add up to the total; Claude does not.
    account_charges: tuple[AccountCharge, ...] = ()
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
        # "1111-2222-3333" and "111122223333" are the same account.
        accounts = [
            "".join(ch for ch in c.account.lower() if ch.isalnum()) or c.account
            for c in self.account_charges
        ]
        if len(set(accounts)) != len(accounts):
            raise ValueError("an account is listed twice in account_charges")
        for name in ("vendor_name", "invoice_number", "billed_entity", "account_number"):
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
