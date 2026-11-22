"""Business rules kept as data in ``rules/`` so Arko can change them."""

from __future__ import annotations

import re
import sys
import tomllib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ap.config import REPO_ROOT
from ap.money import ExactDecimal, Money


def rules_root() -> Path:
    """The ``rules/`` folder: in a PyInstaller bundle (``sys._MEIPASS``), or in the repo."""
    bundle = getattr(sys, "_MEIPASS", None)
    candidates = []
    if bundle:
        candidates.append(Path(bundle) / "rules")
    candidates.append(REPO_ROOT / "rules")
    for c in candidates:
        if c.is_dir():
            return c
    return candidates[-1]


RULES_DIR = rules_root()


class Folders(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    ap: str
    not_recorded: str
    awaiting_payment: str
    vendor_files: str


class Company(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    code: str
    folder: str
    tracker_label: str
    # Month folder under Vendor\YYYY for paid invoices.
    paid_month_folder: Literal["MM", "MM YYYY"]
    # True when this company's POs are raised without GST and QST, so the GR
    # is compared with the invoice amount less GST and QST.
    po_excludes_gst_qst: bool


class CompanyRules(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    folders: Folders
    company: tuple[Company, ...]

    def by_code(self, code: str) -> Company:
        for c in self.company:
            if c.code == code:
                return c
        raise KeyError(code)


def load_companies(path: Path | None = None) -> CompanyRules:
    with (path or RULES_DIR / "companies.toml").open("rb") as fh:
        return CompanyRules.model_validate(tomllib.load(fh))


class NamingRules(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    # Characters Windows does not allow in a file name, and what replaces them.
    forbidden: tuple[str, ...]
    replacement: str
    # Prefix in front of the amount, by Currency; default for anything else.
    currency_prefix: dict[str, str]
    default_currency_prefix: str

    @model_validator(mode="after")
    def _check(self) -> NamingRules:
        if any(len(ch) != 1 for ch in self.forbidden):
            raise ValueError("each forbidden entry must be a single character")
        used = self.replacement + self.default_currency_prefix + "".join(
            self.currency_prefix.values()
        )
        if not self.replacement or any(ch in self.forbidden for ch in used):
            raise ValueError("replacement and prefixes must not use a forbidden character")
        return self


class GrTolerance(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    # Plan §12.1 #5: a shortfall up to this % of the net amount, and never
    # more than the cap, still counts as GR = Yes.
    percent_of_net: ExactDecimal = Field(ge=0, le=100)
    cap: Money = Field(ge=0)


class PrPoRules(BaseModel):
    """How the tracker's PR/PO cell is read (rules/matching.toml)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    po_number: str
    pr_number: str
    separators: tuple[str, ...] = Field(min_length=1)
    not_needed: tuple[str, ...]
    none_yet: tuple[str, ...]

    @model_validator(mode="after")
    def _check(self) -> PrPoRules:
        for pattern in (self.po_number, self.pr_number):
            try:
                re.compile(pattern)
            except re.error as exc:
                raise ValueError(f"not a valid pattern: {pattern!r} ({exc})") from exc
        if any(not s for s in self.separators):
            raise ValueError("a separator is empty")
        return self


SortField = Literal["invoice_date", "date_received", "invoice_number"]


class SharingRules(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    # Which invoice on a shared PO gets the open GR first.
    oldest_first: tuple[SortField, ...] = Field(min_length=1)
    # Among invoices of the same date that the open GR cannot all cover, the
    # one whose amount equals the open GR to the cent gets it first.
    same_date_exact_amount: bool


class PoStatusRules(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    # "Status of document" values with which a PO may be matched; a PO with
    # any other status is left to a person.
    approved: tuple[str, ...] = Field(min_length=1)


class ShortlistRules(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    max_candidates: int = Field(ge=1, le=50)


class CreditMemoRules(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    # Material Documents movement types that count as a cancellation goods
    # receipt for a credit memo (with an amount below zero).
    cancellation_movement_types: tuple[str, ...] = Field(default=("102",), min_length=1)
    # A receipt supports a Yes only when it has a posting date not before the
    # credit memo's invoice date (Claude's reading, not confirmed by Arko).
    receipt_not_before_credit_memo: bool
    # An invoice and its credit memo on one PO may share one goods receipt for
    # the difference of the two (Arko, Nov 14, 2026; details Claude's reading).
    net_with_invoice: bool

    @model_validator(mode="after")
    def _check(self) -> CreditMemoRules:
        if any(not t.strip() for t in self.cancellation_movement_types):
            raise ValueError("a movement type is empty")
        return self


class MatchingRules(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    gr_tolerance: GrTolerance
    pr_po: PrPoRules
    sharing: SharingRules
    po_status: PoStatusRules
    shortlist: ShortlistRules
    credit_memo: CreditMemoRules


def load_naming(path: Path | None = None) -> NamingRules:
    with (path or RULES_DIR / "naming.toml").open("rb") as fh:
        return NamingRules.model_validate(tomllib.load(fh))


def load_matching(path: Path | None = None) -> MatchingRules:
    with (path or RULES_DIR / "matching.toml").open("rb") as fh:
        return MatchingRules.model_validate(tomllib.load(fh))


# The fields the export loaders read from each kind of file.
EXPORT_FIELDS: dict[str, frozenset[str]] = {
    "po_list": frozenset(
        "po_item receptor short_text net_value delivered invoiced to_deliver to_invoice "
        "delivery_date po status supplier_name company cost_center currency gl_account "
        "supplier_id wbs".split()
    ),
    "material_documents": frozenset(
        "po plant pos material_document reference posting_date movement_type amount "
        "currency".split()
    ),
    "requisitions": frozenset("pr_item po_item status plant company".split()),
    "minor_purchasing": frozenset("pr_item po_item status plant company".split()),
}


class ExportFile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    words: str = Field(min_length=1)  # the file name contains these, any capitals
    sheet: str
    columns: dict[str, str]  # field -> column header

    def check(self, kind: str) -> ExportFile:
        wanted = EXPORT_FIELDS[kind]
        if set(self.columns) != wanted:
            diff = sorted(set(self.columns) ^ wanted)
            raise ValueError(f"{kind}: columns missing or unknown: {diff}")
        return self


VENDOR_ITEM_FIELDS = frozenset(
    "company supplier_id document_number document_type reference text document_date "
    "posting_date clearing_date amount currency".split()
)


class VendorItemsFile(BaseModel):
    """The Vendor Items export: optional, one file per company, not part of the
    "exports are fresh" test (Decisions 22)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    words: str = Field(min_length=1)  # the file name contains these, any capitals
    sheet: str | None = None  # None = the first sheet
    columns: dict[str, str]  # field -> column header
    # Document types that are vendor invoices or credit memos (the rest are
    # payments, clearings and so on). In SAP an invoice is below zero and a
    # credit memo above zero.
    invoice_document_types: tuple[str, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _check(self) -> VendorItemsFile:
        if set(self.columns) != VENDOR_ITEM_FIELDS:
            diff = sorted(set(self.columns) ^ VENDOR_ITEM_FIELDS)
            raise ValueError(f"vendor_items: columns missing or unknown: {diff}")
        if any(not t.strip() for t in self.invoice_document_types):
            raise ValueError("a document type is empty")
        return self


class ExportRules(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    # Optional kind, deliberately not in ``kinds``: see VendorItemsFile.
    vendor_items: VendorItemsFile | None = None
    po_list: ExportFile
    material_documents: ExportFile
    requisitions: ExportFile
    minor_purchasing: ExportFile

    @model_validator(mode="after")
    def _check(self) -> ExportRules:
        for kind, spec in self.kinds.items():
            spec.check(kind)
        return self

    @property
    def kinds(self) -> dict[str, ExportFile]:
        return {name: getattr(self, name) for name in EXPORT_FIELDS}


def load_export_rules(path: Path | None = None) -> ExportRules:
    with (path or RULES_DIR / "exports.toml").open("rb") as fh:
        return ExportRules.model_validate(tomllib.load(fh))


KIND_NAMES = ("pdf", "image", "spreadsheet")


class CollectRules(BaseModel):
    """How emails are collected (rules/intake.toml)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    # Mail from these domains (and their subdomains) is internal.
    internal_domains: tuple[str, ...]
    # Outlook items that are not mail; counted and skipped.
    skip_message_classes: tuple[str, ...]
    max_embedded_depth: int = Field(ge=0, le=5)
    body_limit: int = Field(gt=0)
    # Attachment kind -> file extensions (lower case, with the dot).
    kinds: dict[str, tuple[str, ...]]

    @model_validator(mode="after")
    def _check(self) -> CollectRules:
        for kind, extensions in self.kinds.items():
            if kind not in KIND_NAMES:
                raise ValueError(f"unknown attachment kind {kind!r}; use one of {KIND_NAMES}")
            for ext in extensions:
                if len(ext) < 2 or not ext.startswith(".") or ext != ext.lower():
                    raise ValueError(f"extension must be lower case and start with a dot: {ext!r}")
        if any(not d.strip() for d in self.internal_domains):
            raise ValueError("an internal domain is empty")
        return self


class NumberStyle(BaseModel):
    """How one printing of the form writes 1234.56: with which separators."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    thousands: str
    decimal: str


class GoodsReceiptFormRules(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    # A PDF is the SAP goods-receipt form when its text holds every phrase.
    phrases: tuple[str, ...] = Field(min_length=1)

    # What the form reader (gr_form.py) relies on. The defaults are the labels
    # of the real form (profile of November 15, 2026), so a rules file that
    # lists only ``phrases`` still loads. Labels are compared after Unicode
    # normalisation, spaces collapsed and case ignored ("Nº" is "No").
    receipt_label: str = "Goods receipt:"
    date_label: str = "Date:"
    po_label: str = "Nº Order:"
    supplier_label: str = "Vendor code:"
    delivery_label: str = "Invoice delivery address:"  # marks the first page
    telephone_label: str = "Telephone:"  # the vendor block starts after its email line
    table_headers: tuple[str, ...] = ("PO./Pos.", "Quantity", "Description", "Unit price", "Amount")
    total_label: str = "Total amount to be invoiced"
    # Date separator -> the order of its parts: "dmy" or "mdy".
    date_styles: dict[str, str] = {".": "dmy", "/": "mdy"}
    # The forms print every number with exactly two decimals, in one of these
    # styles ("1,234.56" or "3.482,83"). A form must use one style throughout.
    number_styles: tuple[NumberStyle, ...] = (
        NumberStyle(thousands=",", decimal="."),
        NumberStyle(thousands=".", decimal=","),
    )
    receipt_pattern: str = r"[0-9]{10}"
    po_pattern: str = r"45[0-9]{8}"
    supplier_pattern: str = r"[0-9]{1,10}"
    currency_pattern: str = r"[A-Z]{3}"

    @model_validator(mode="after")
    def _check(self) -> GoodsReceiptFormRules:
        if any(not p.strip() for p in self.phrases):
            raise ValueError("a phrase is empty")
        labels = (
            self.receipt_label,
            self.date_label,
            self.po_label,
            self.supplier_label,
            self.delivery_label,
            self.telephone_label,
            self.total_label,
            *self.table_headers,
        )
        if any(not s.strip() for s in labels):
            raise ValueError("a label of the goods-receipt form is empty")
        if len(self.table_headers) < 2:
            raise ValueError("table_headers needs at least two headers")
        if not self.date_styles:
            raise ValueError("date_styles is empty")
        for sep, order in self.date_styles.items():
            if len(sep) != 1 or sep.isalnum():
                raise ValueError(f"date separator {sep!r} must be one punctuation character")
            if order not in ("dmy", "mdy"):
                raise ValueError(f"date order for {sep!r} must be 'dmy' or 'mdy', not {order!r}")
        if not self.number_styles:
            raise ValueError("number_styles is empty")
        for style in self.number_styles:
            marks = (style.thousands, style.decimal)
            if any(len(m) != 1 or m.isalnum() or m.isspace() for m in marks):
                raise ValueError(f"number separators {marks!r} must be one punctuation mark each")
            if style.thousands == style.decimal:
                raise ValueError("a number style needs two different separators")
        if len({(s.thousands, s.decimal) for s in self.number_styles}) != len(self.number_styles):
            raise ValueError("number_styles lists a style twice")
        for name in ("receipt_pattern", "po_pattern", "supplier_pattern", "currency_pattern"):
            try:
                re.compile(getattr(self, name))
            except re.error as exc:
                raise ValueError(f"{name} is not a valid pattern: {exc}") from exc
        return self


class TriageRules(BaseModel):
    """What a triage question holds (rules/intake.toml, [triage])."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    # The first page's text is cut after this many characters.
    first_page_chars: int = Field(default=1500, gt=0)
    # At most this many scanned documents are attached to one question.
    max_attached_pdfs: int = Field(default=6, gt=0)


class ReadRules(BaseModel):
    """What a read question holds (rules/intake.toml, [read])."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    # The email's text in the question is cut after this many characters.
    email_body_chars: int = Field(default=2000, gt=0)
    # At most this many earlier tracker rows of the recognised vendor are shown.
    max_examples: int = Field(default=3, ge=0)
    # Vendor names shorter than this (after normalising) are not looked for in the PDF.
    min_vendor_name_chars: int = Field(default=5, gt=0)


class IntakeRules(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    collect: CollectRules
    goods_receipt_form: GoodsReceiptFormRules
    # Older rule files without a [triage] section get the defaults above.
    triage: TriageRules = TriageRules()
    # Likewise for [read].
    read: ReadRules = ReadRules()


def load_intake(path: Path | None = None) -> IntakeRules:
    with (path or RULES_DIR / "intake.toml").open("rb") as fh:
        return IntakeRules.model_validate(tomllib.load(fh))


def load_triage_rules_text(path: Path | None = None) -> str:
    """The rules text that goes into every triage question (rules/triage.md)."""
    return (path or RULES_DIR / "triage.md").read_text(encoding="utf-8")


def load_read_rules_text(path: Path | None = None) -> str:
    """The rules text that goes into every read question (rules/read.md)."""
    return (path or RULES_DIR / "read.md").read_text(encoding="utf-8")


# --- the checks (plan §4.1 #4, rules/checks.toml) ----------------------------


class BillToRules(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    # company code -> the (lower case, no accents) names that mean that company
    company: dict[str, tuple[str, ...]]
    ambiguous: tuple[str, ...] = ()
    other_group: tuple[str, ...] = ()


class VendorRules(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    legal_words: tuple[str, ...]


class TotalsRules(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    qst_per_gst_min: ExactDecimal
    qst_per_gst_max: ExactDecimal
    gst_max_rate: ExactDecimal


class DateRules(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    max_days_after_email: int = Field(ge=0)
    max_days_before_email: int = Field(ge=0)


class DuplicateRules(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    near_days: int = Field(ge=0)


class BankRules(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    bank_change_phrases: tuple[str, ...]


class AwsRules(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    vendor_names: tuple[str, ...]


class CheckRules(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    vendor: VendorRules
    bill_to: BillToRules
    totals: TotalsRules
    dates: DateRules
    duplicates: DuplicateRules
    bank: BankRules
    aws: AwsRules


def load_checks(path: Path | None = None) -> CheckRules:
    with (path or RULES_DIR / "checks.toml").open("rb") as fh:
        return CheckRules.model_validate(tomllib.load(fh))
