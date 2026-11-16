"""Validate Claude's answers: totals, dates, entity, vendor, duplicates (plan §4.1 #4).

Claude's answer is data, never trusted as it stands. Each check here is one
small pure function that takes plain data and returns flags (and sometimes a
value); none reads or writes a file. ``check_run.py`` strings them together.

A flag has a severity:

* ``note``  worth knowing; does not lower confidence
* ``flag``  a person should look; confidence is at most medium
* ``stop``  the invoice cannot be trusted or filed as it is; confidence is low

Flag texts are in plain words for an AP clerk. They never quote a remit-to
or anything that looks like bank details.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict

from apagent.aliases import AliasConflict, AliasPair
from apagent.answers import Confidence, ReadAnswer
from apagent.aws_map import Split, normalize_account, single_account, split_invoice
from apagent.exports import PoSummary
from apagent.invoice_number import compare
from apagent.io.tracker import AwsMapRead, TrackerRow
from apagent.money import Money, require_decimal
from apagent.posted import find_posted
from apagent.read import name_index, normalise
from apagent.rules import (
    AwsRules,
    BankRules,
    BillToRules,
    DateRules,
    TotalsRules,
    VendorRules,
)
from apagent.triage import Carrier
from apagent.vendor_items import VendorItem
from apagent.vendors import Vendor, _supplier_key

Severity = Literal["note", "flag", "stop"]
Status = Literal["new", "repeat", "known", "hold"]

MAX_NAMED = 3  # at most this many rows or documents are named in one flag


class Flag(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    code: str
    severity: Severity
    text: str  # plain words for an AP clerk


def _note(code: str, text: str) -> Flag:
    return Flag(code=code, severity="note", text=text)


def _flag(code: str, text: str) -> Flag:
    return Flag(code=code, severity="flag", text=text)


def _stop(code: str, text: str) -> Flag:
    return Flag(code=code, severity="stop", text=text)


class CheckedInvoice(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, arbitrary_types_allowed=True)

    sha256: str
    carriers: tuple[Carrier, ...]
    document_type: Literal["invoice", "credit_memo"]
    status: Status
    company: str | None  # four-digit code
    supplier_id: str | None
    # The tracker's most used spelling when the vendor is known, else as printed.
    vendor_name: str | None
    invoice_number: str | None  # as printed
    invoice_date: date | None
    currency: str | None
    currency_source: Literal["printed", "vendor history"] | None
    amount: Money | None  # signed: a credit memo is negative
    tax: Money | None  # signed like amount
    gst: Money | None
    qst: Money | None
    pr_po: str | None  # only set by the AWS map
    aws: Split | None
    printed_pos: tuple[str, ...]
    description: str
    service_period: str | None
    read_notes: str
    tracker_row: int | None  # set when status == "known"
    repeat_of: str | None  # sha256 of the earlier document when status == "repeat"
    flags: tuple[Flag, ...]
    confidence: Confidence


class ChecksReport(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    items: tuple[CheckedInvoice, ...]  # earliest email first
    learned: tuple[AliasPair, ...] = ()  # vendor short names new in this run
    alias_conflicts: tuple[AliasConflict, ...] = ()
    alias_problems: tuple[str, ...] = ()  # unreadable lines of the memory file


@dataclass(frozen=True)
class Prior:
    """What a later document needs to know about an earlier one of the same run."""

    sha256: str
    vendor_key: str | None
    supplier_id: str | None
    invoice_number: str | None
    abs_total: Decimal | None
    invoice_date: date | None
    remit_to: str | None
    sender_domains: frozenset[str]  # external domains of ALL its carriers
    repeat_of: str | None  # the first document of its group, if it is a repeat
    document_type: str = "invoice"
    printed_vendor: str | None = None  # the vendor name as printed


# --- helpers -----------------------------------------------------------------------------------


def fold(text: str) -> str:
    """``read.normalise`` after accents are taken off (Québec -> quebec)."""
    plain = "".join(
        ch for ch in unicodedata.normalize("NFKD", text) if not unicodedata.combining(ch)
    )
    return normalise(plain)


def _clean(value: Decimal) -> Decimal:
    """Zero is never negative: -0.00 becomes 0.00."""
    return abs(value) if value == 0 else value


def _neg_abs(value: Decimal) -> Decimal:
    return _clean(value) if value == 0 else -abs(value)


def _alnum(text: str) -> str:
    return "".join(ch for ch in text.upper() if ch.isalnum())


_DIGITS = frozenset("0123456789")


def _digits(text: str) -> str:
    return "".join(ch for ch in text if ch in _DIGITS)


MIN_NUMBER_CHARS = 3  # an invoice number shorter than this proves nothing in a text

_RUN = re.compile(r"[^\W_]+")
_SEP = r"[,.   ']"
# An amount: digits with optional thousands separators, then exactly two decimals
# after a dot or comma, with no further digit (or separator and digit) either side.
_AMOUNT = re.compile(
    rf"(?<![0-9])(?<![0-9]{_SEP})([0-9]{{1,3}}(?:{_SEP}[0-9]{{3}})+|[0-9]+)[.,]([0-9]{{2}})(?![0-9])"
)


def _runs(text: str) -> list[str]:
    """The runs of letters and digits, upper case: "INV-2025 142" -> INV, 2025, 142."""
    return _RUN.findall(text.upper())


def _consecutive(needle: Sequence[str], haystack: Sequence[str]) -> bool:
    n = len(needle)
    return n > 0 and any(list(haystack[i:i + n]) == list(needle)
                         for i in range(len(haystack) - n + 1))


def _amount_digits(text: str) -> set[str]:
    """The digits (decimals included) of every amount-shaped token of the text."""
    return {_digits(m.group(1)) + m.group(2) for m in _AMOUNT.finditer(text)}


def _join_names(names: Sequence[str]) -> str:
    shown = list(names[:MAX_NAMED])
    more = len(names) - len(shown)
    return ", ".join(shown) + (f" and {more} more" if more > 0 else "")


# --- 1. vendor -> supplier ID ------------------------------------------------------------------


def close_form(text: str, legal_words: Sequence[str]) -> str:
    """A name for close comparison: accents and punctuation gone, legal-form words
    dropped, spaces removed ("CNPAgro, Corp." and "CNP Agro" both give "cnpagro")."""
    drop = {fold(w) for w in legal_words}
    words = fold(text).split()
    while words and words[-1] in drop:  # only at the end: "Co Parts Ltd" keeps its "Co"
        words.pop()
    return "".join(words)


NAME_CUT = 60  # a printed name quoted in a flag text is cut to this many characters


def _cut(text: str) -> str:
    return text if len(text) <= NAME_CUT else text[:NAME_CUT]


MIN_CLOSE_CHARS = 4  # a close form shorter than this proves nothing
MIN_CONTAINED_CHARS = 5  # the shorter name, when one close form contains the other


def _names_close(a: str, b: str) -> bool:
    if not a or not b:
        return False
    if a == b:
        return True
    short, long = sorted((a, b), key=len)
    return len(short) >= MIN_CONTAINED_CHARS and short in long


def check_vendor(
    read_supplier_id: str | None,
    vendor_name: str | None,
    master: Mapping[str, Vendor],
    rules: VendorRules,
) -> tuple[str | None, tuple[Flag, ...]]:
    """The supplier ID from the PDF's text and/or the printed name.

    ``master`` is the vendor master as of the email. A name that fits several
    supplier IDs counts as no hit. The name candidate is the exact-name hit (b),
    else the close-name hit (c). An ID found only in the PDF's text (a) is
    accepted only when the printed name is close to one of that vendor's names.
    """
    from_text = _supplier_key(read_supplier_id) if read_supplier_id else None
    exact = close = None
    if vendor_name:
        ids = name_index(dict(master), 1).get(normalise(vendor_name), frozenset())
        if len(ids) == 1:
            exact = next(iter(ids))
        wanted = close_form(vendor_name, rules.legal_words)
        if len(wanted) >= MIN_CLOSE_CHARS:
            hits = {
                sid
                for sid, v in master.items()
                for n in v.names
                if len(close_form(n, rules.legal_words)) >= MIN_CLOSE_CHARS
                and close_form(n, rules.legal_words) == wanted
            }
            if len(hits) == 1:
                close = next(iter(hits))
    by_name = exact or close
    if by_name:
        if from_text and from_text != by_name:
            return None, (
                _stop(
                    "vendor_conflict",
                    "The vendor's name in the PDF text and the vendor name Claude read point "
                    "to two different supplier IDs; a person must decide which vendor it is.",
                ),
            )
        if exact is None:
            return by_name, (
                _note(
                    "vendor_close_name",
                    "The vendor was recognised by a close spelling of its name "
                    "(spacing, punctuation or a legal ending differs).",
                ),
            )
        return by_name, ()
    if from_text:
        known = master.get(from_text)
        if not vendor_name:
            return from_text, (
                _flag(
                    "vendor_from_text_only",
                    "The vendor comes only from its name in the PDF's text; no vendor "
                    "name was read from the invoice.",
                ),
            )
        if known is None:
            return from_text, (
                _flag(
                    "vendor_from_text_only",
                    "The vendor comes only from its name in the PDF's text, and it has no "
                    "earlier invoices to compare the printed name with.",
                ),
            )
        printed = close_form(vendor_name, rules.legal_words)
        partly: str | None = None
        for n in known.names:
            theirs = close_form(n, rules.legal_words)
            if printed and printed == theirs:
                return from_text, ()
            if partly is None and _names_close(printed, theirs):
                partly = n
        if partly is not None:
            return from_text, (
                _flag(
                    "vendor_name_partly",
                    f"The invoice names {_cut(vendor_name)}, the tracker has {_cut(partly)}: "
                    "the names only partly agree.",
                ),
            )
        return None, (
            _stop(
                "vendor_name_differs",
                f"The program found {_cut(known.names[0])} in the PDF's text, but the "
                f"invoice names {_cut(vendor_name)}.",
            ),
        )
    return None, (
        _flag(
            "vendor_new",
            "This vendor is not known in the tracker: a new vendor or a new spelling.",
        ),
    )


# --- 2. billed entity -> company ---------------------------------------------------------------


def _bill_to_match(
    bill_to: str | None, rules: BillToRules, legal_words: Sequence[str] = ()
) -> tuple[Literal["company", "other_group", "ambiguous", "unrecognised", "missing"], str | None]:
    if bill_to is None or not fold(bill_to):
        return "missing", None
    name = fold(bill_to)
    legal = {fold(w) for w in legal_words}

    def fits(prefix: str) -> bool:
        """The name is the prefix, or the prefix followed only by legal-form words."""
        prefix = fold(prefix)
        if not prefix:
            return False
        if name == prefix:
            return True
        if not name.startswith(prefix + " "):
            return False
        return all(w in legal for w in name[len(prefix):].split())

    if any(fits(p) for p in rules.other_group):  # checked first
        return "other_group", None
    best: tuple[int, str] | None = None  # (length, company)
    for code, prefixes in rules.company.items():
        for p in prefixes:
            if fits(p) and (best is None or len(fold(p)) > best[0]):
                best = (len(fold(p)), code)
    if best is not None:
        return "company", best[1]
    if any(name == fold(a) for a in rules.ambiguous):
        return "ambiguous", None
    return "unrecognised", None


def check_company(
    bill_to: str | None,
    history_companies: frozenset[str] | set[str],
    rules: BillToRules,
    legal_words: Sequence[str] = (),
) -> tuple[str | None, tuple[Flag, ...]]:
    """The company to file the invoice under, from the bill-to and the vendor's history.

    After a company's name only legal-form words (``legal_words``) may follow."""
    kind, named = _bill_to_match(bill_to, rules, legal_words)
    if kind == "other_group":
        return None, (
            _stop(
                "bill_to_other_group",
                "The invoice is billed to another company of the group, not to one of ours.",
            ),
        )
    flags: list[Flag] = []
    if kind == "unrecognised":
        flags.append(
            _flag(
                "bill_to_not_recognised",
                "The billed name on the invoice is not one the program knows.",
            )
        )
    history = sorted(history_companies)
    company: str | None
    if len(history) == 1:
        company = history[0]
        if named is not None and named != company:
            flags.append(
                _flag(
                    "company_bill_to_differs",
                    f"The vendor was always invoiced in {company}, but this invoice is billed "
                    f"to the name of {named}.",
                )
            )
        elif named is None:
            flags.append(
                _note(
                    "company_from_vendor_history",
                    f"The company {company} comes from the vendor's earlier invoices; the "
                    "billed name does not say.",
                )
            )
    elif len(history) > 1:
        if named is not None and named in history:
            company = named
            flags.append(
                _flag(
                    "company_vendor_in_several",
                    f"The vendor is invoiced in several companies ({', '.join(history)}); "
                    f"the billed name says {named}.",
                )
            )
        else:
            company = None
            flags.append(
                _stop(
                    "company_unclear",
                    f"The vendor is invoiced in several companies ({', '.join(history)}) and "
                    "the billed name does not settle which.",
                )
            )
    elif named is not None:
        company = named
        flags.append(
            _flag(
                "company_from_bill_to_only",
                f"The company {named} comes only from the billed name; the vendor has no "
                "earlier invoices to confirm it.",
            )
        )
    else:
        company = None
        flags.append(
            _stop(
                "company_unclear",
                "The company cannot be told: the billed name does not name one and the vendor "
                "has no earlier invoices.",
            )
        )
    return company, tuple(flags)


_PO_NUMBER = re.compile(r"(?<!\d)45\d{8}(?!\d)")


def po_numbers_in(printed: Sequence[str]) -> list[str]:
    """Every SAP PO number (ten digits, starting 45) in the printed texts, once, in order."""
    found: list[str] = []
    for text in printed:
        for m in _PO_NUMBER.findall(text):
            if m not in found:
                found.append(m)
    return found


def check_po_company(
    company: str | None,
    company_flags: tuple[Flag, ...],
    printed_pos: Sequence[str],
    supplier_id: str | None,
    pos: Mapping[str, PoSummary] | None,
    ours: Collection[str] | None = None,
) -> tuple[str | None, tuple[Flag, ...]]:
    """The PO's company decides the company (Decisions 26).

    Takes the result of ``check_company`` and returns the final company and company flags.
    A PO that is not in SAP's PO list changes nothing; neither does a bill-to that names
    another company of the group. ``ours`` limits which companies a PO may decide."""
    if not pos or any(f.code == "bill_to_other_group" for f in company_flags):
        return company, company_flags
    extra: list[Flag] = []
    decided: list[tuple[str, str]] = []  # (po, company)
    for po in po_numbers_in(printed_pos):
        summary = pos.get(po)
        if summary is None or (ours is not None and summary.company not in ours):
            continue
        if (supplier_id and summary.supplier_id
                and _supplier_key(summary.supplier_id) != _supplier_key(supplier_id)):
            extra.append(
                _flag(
                    "po_other_supplier",
                    f"PO {po} on the invoice belongs to another supplier in SAP, so it does "
                    "not decide the company.",
                )
            )
            continue
        decided.append((po, summary.company))
    if not decided:
        return company, company_flags + tuple(extra)

    kept = tuple(f for f in company_flags if not f.code.startswith("company_"))
    found = sorted({c for _, c in decided})
    if len(found) > 1:
        return None, kept + tuple(extra) + (
            _stop(
                "po_companies_differ",
                f"The POs on the invoice are in different companies ({', '.join(found)}); "
                "a person decides.",
            ),
        )
    chosen = found[0]
    notes = [
        _note(
            "company_from_po",
            f"The company {chosen} comes from PO {', '.join(po for po, _ in decided)} in "
            "SAP's PO list.",
        )
    ]
    if company is not None and company != chosen:
        notes.append(
            _note(
                "company_po_overrides",
                f"The billed name or the vendor's earlier invoices point to {company}; the PO "
                f"is in {chosen}, and the PO decides.",
            )
        )
    if not supplier_id:
        notes.append(
            _flag(
                "company_from_po_vendor_unknown",
                "The company comes from the PO, but the vendor is not known, so the PO could "
                "not be checked against the vendor.",
            )
        )
    return chosen, kept + tuple(extra) + tuple(notes)


# --- 3. sign and totals ------------------------------------------------------------------------


@dataclass(frozen=True)
class Totals:
    amount: Decimal | None
    tax: Decimal | None
    gst: Decimal | None
    qst: Decimal | None
    flags: tuple[Flag, ...]


def check_totals(
    document_type: Literal["invoice", "credit_memo"],
    total: Decimal | None,
    tax: Decimal | None,
    gst: Decimal | None,
    qst: Decimal | None,
    charges: Sequence[Decimal],
    rules: TotalsRules,
) -> Totals:
    """The signed amounts, and what is wrong with the totals. Amounts must be Decimal."""
    for name, value in (("total", total), ("tax", tax), ("gst", gst), ("qst", qst)):
        if value is not None:
            require_decimal(value, name)
    for c in charges:
        require_decimal(c, "account charge")
    # "-0.00" is 0.00
    total = None if total is None else _clean(total)
    tax = None if tax is None else _clean(tax)
    gst = None if gst is None else _clean(gst)
    qst = None if qst is None else _clean(qst)
    flags: list[Flag] = []
    if total is None:
        return Totals(None, None, None, None, (_stop("total_missing", "No total was read."),))

    if document_type == "credit_memo":
        amount = _neg_abs(total)
        if total > 0:
            flags.append(
                _note(
                    "credit_sign_applied",
                    "The credit memo's total is printed as a positive number; it is entered "
                    "as a negative amount.",
                )
            )
        sign = _neg_abs
    else:
        amount = total
        if total < 0:
            flags.append(
                _stop(
                    "negative_invoice",
                    "An invoice with a negative total: it may be a credit memo.",
                )
            )

        def sign(x: Decimal) -> Decimal:
            return x

    if total == 0:
        flags.append(_flag("zero_total", "The total is zero."))
    s_tax = None if tax is None else sign(tax)
    s_gst = None if gst is None else sign(gst)
    s_qst = None if qst is None else sign(qst)

    parts = [x for x in (tax, gst, qst) if x is not None]
    if sum((abs(x) for x in parts), Decimal(0)) > abs(total):
        flags.append(_stop("taxes_exceed_total", "The taxes add up to more than the total."))
    non_zero = [(n, x) for n, x in (("tax", tax), ("gst", gst), ("qst", qst))
                if x is not None and x != 0]
    for i, (_, a) in enumerate(non_zero):
        if any(a == b for _, b in non_zero[i + 1:]):
            flags.append(
                _flag("tax_twice", "The same tax amount is shown twice (tax, GST or QST).")
            )
            break
    if gst is not None and qst is not None and gst != 0 and qst != 0:
        ratio = abs(qst) / abs(gst)
        if not rules.qst_per_gst_min <= ratio <= rules.qst_per_gst_max:
            flags.append(
                _flag(
                    "gst_qst_ratio",
                    "QST is not about twice the GST, as it should be on a Quebec invoice.",
                )
            )
    if s_gst is not None and s_gst != 0:
        net = amount - (s_tax or Decimal(0)) - s_gst - (s_qst or Decimal(0))
        if abs(s_gst) > rules.gst_max_rate * abs(net):
            flags.append(
                _flag("gst_too_high", "The GST is more than 5% of the amount before tax.")
            )
    if charges and sum(charges, Decimal(0)) != total:
        flags.append(
            _stop(
                "account_charges_sum",
                "The charges per account do not add up to the invoice total.",
            )
        )
    return Totals(amount, s_tax, s_gst, s_qst, tuple(flags))


# --- 4. dates ----------------------------------------------------------------------------------


def check_dates(
    invoice_date: date | None, email_date: date | None, rules: DateRules
) -> tuple[Flag, ...]:
    flags: list[Flag] = []
    if invoice_date is None:
        flags.append(_stop("date_missing", "No invoice date was read."))
    if email_date is None:
        flags.append(_note("email_date_unknown", "The date the email was sent is not known."))
    if invoice_date is not None and email_date is not None:
        days = (invoice_date - email_date).days
        if days > rules.max_days_after_email:
            flags.append(
                _flag(
                    "date_after_email",
                    f"The invoice is dated {days} days after the email was sent.",
                )
            )
        if -days > rules.max_days_before_email:
            flags.append(
                _flag(
                    "date_old",
                    f"The invoice is dated {-days} days before the email was sent.",
                )
            )
    return tuple(flags)


# --- 5. the PDF's text -------------------------------------------------------------------------


def answer_pages(answer: ReadAnswer) -> dict[str, int]:
    """Every page Claude cited, by field name (only fields that have a value)."""
    found: dict[str, int] = {}
    for name in (
        "vendor_name", "invoice_number", "invoice_date", "currency", "total", "tax", "gst",
        "qst", "billed_entity", "account_number", "service_period", "remit_to",
    ):
        read = getattr(answer, name)
        if read.value is not None and read.page is not None:
            found[name] = read.page
    for i, po in enumerate(answer.po_numbers, start=1):
        if po.page is not None:
            found[f"po_numbers[{i}]"] = po.page
    for i, c in enumerate(answer.account_charges, start=1):
        found[f"account_charges[{i}]"] = c.page
    return found


def check_pdf_text(
    invoice_number: str | None,
    number_page: int | None,
    total: Decimal | None,
    total_page: int | None,
    pages_cited: Mapping[str, int],
    page_texts: Sequence[str] | None,
) -> tuple[Flag, ...]:
    """Is what Claude read really in the PDF's text? ``page_texts`` None = PDF not opened."""
    if page_texts is None:
        return (
            _flag(
                "pdf_unavailable",
                "The PDF could not be opened, so what Claude read was not checked "
                "against its text.",
            ),
        )
    flags: list[Flag] = []
    count = len(page_texts)
    outside = sorted(name for name, page in pages_cited.items() if page > count or page < 1)
    if outside:
        flags.append(
            _stop(
                "page_out_of_range",
                f"Claude cited a page the PDF does not have ({count} pages) for: "
                f"{', '.join(outside)}.",
            )
        )

    def cited(page: int | None) -> str | None:
        return page_texts[page - 1] if page is not None and 1 <= page <= count else None

    if invoice_number is not None:
        wanted = _alnum(invoice_number)
        wanted_runs = _runs(invoice_number)
        on_page = cited(number_page)

        def whole(text: str) -> bool:
            return _consecutive(wanted_runs, _runs(text))

        if len(wanted) < MIN_NUMBER_CHARS:
            flags.append(
                _flag(
                    "number_too_short",
                    "The invoice number is too short to be checked against the PDF's text.",
                )
            )
        elif on_page is not None and whole(on_page):
            pass
        elif on_page is not None and wanted in _alnum(on_page):
            flags.append(
                _flag(
                    "number_loosely_in_text",
                    "The invoice number is in the PDF's text only in pieces (spaces or "
                    "punctuation differ): check it.",
                )
            )
        elif any(whole(t) for i, t in enumerate(page_texts, start=1) if i != number_page):
            flags.append(
                _note(
                    "number_on_other_page",
                    "The invoice number is in the PDF, but not on the page Claude cited.",
                )
            )
        elif on_page is not None and not _alnum(on_page):
            flags.append(
                _flag(
                    "number_not_verifiable",
                    "The page with the invoice number is a scan (no text): the number "
                    "could not be checked.",
                )
            )
        else:
            flags.append(
                _stop(
                    "number_not_in_text",
                    "The invoice number Claude read is not in the PDF's text.",
                )
            )
    if total is not None and total != 0:
        wanted_digits = _digits(f"{abs(total):.2f}")
        on_page = cited(total_page)
        if on_page is not None and wanted_digits in _amount_digits(on_page):
            pass
        elif any(wanted_digits in _amount_digits(t) for t in page_texts):
            pass
        elif on_page is not None and not _alnum(on_page):
            flags.append(
                _note(
                    "total_not_verifiable",
                    "The page with the total is a scan (no text): the total could not be "
                    "checked.",
                )
            )
        else:
            flags.append(
                _flag("total_not_in_text", "The total Claude read is not in the PDF's text.")
            )
    return tuple(flags)


# --- 6. currency -------------------------------------------------------------------------------


def check_currency(
    printed: str | None, history_currencies: frozenset[str] | set[str]
) -> tuple[str | None, Literal["printed", "vendor history"] | None, tuple[Flag, ...]]:
    history = {c.strip().upper() for c in history_currencies if c and c.strip()}
    if printed:
        flags: tuple[Flag, ...] = ()
        if len(history) == 1 and printed not in history:
            flags = (
                _flag(
                    "currency_differs_from_history",
                    f"The invoice is in {printed}, but the vendor's earlier invoices are "
                    f"in {next(iter(history))}.",
                ),
            )
        return printed, "printed", flags
    if len(history) == 1:
        currency = next(iter(history))
        return (
            currency,
            "vendor history",
            (
                _note(
                    "currency_from_history",
                    f"No currency is printed; {currency} is the vendor's usual currency.",
                ),
            ),
        )
    return (
        None,
        None,
        (_flag("currency_unknown", "No currency is printed and none can be assumed."),),
    )


# --- 7. duplicates -----------------------------------------------------------------------------


def _near(a: date | None, b: date | None, days: int) -> bool:
    return a is not None and b is not None and abs((a - b).days) <= days


def _same_amount_flags(
    same_date: Sequence[str], other_date: Sequence[str], what: str
) -> list[Flag]:
    flags: list[Flag] = []
    if same_date:
        flags.append(
            _flag(
                "same_amount_same_date",
                f"The same amount and invoice date as {what} {_join_names(same_date)}, "
                "under another invoice number.",
            )
        )
    if other_date:
        flags.append(
            _note(
                "same_amount_near_date",
                f"The same amount and a nearby invoice date as {what} "
                f"{_join_names(other_date)}, under another invoice number.",
            )
        )
    return flags


def check_tracker_duplicates(
    supplier_id: str | None,
    invoice_number: str | None,
    amount: Decimal | None,
    invoice_date: date | None,
    rows: Sequence[TrackerRow],
    near_days: int,
) -> tuple[tuple[Flag, ...], int | None]:
    """Compare with the tracker rows that count (``rows``: all of them, as of the email).

    Returns the flags and the tracker row number of the first row of this supplier with
    the same number. A row of another (or no) supplier with the same number and the same
    absolute amount is only flagged: the invoice may sit under another vendor spelling.
    """
    def is_mine(r: TrackerRow) -> bool:
        return bool(supplier_id and r.vendor_id and _supplier_key(r.vendor_id) == supplier_id)

    mine = [r for r in rows if is_mine(r)]
    elsewhere = [
        r
        for r in sorted(rows, key=lambda r: r.row)
        if not is_mine(r)
        and amount is not None
        and r.amount is not None
        and abs(r.amount) == abs(amount)
        and compare(invoice_number, r.invoice_number) == "same"
    ]
    other_vendor = (
        _flag(
            "tracker_same_number_other_vendor",
            "The same invoice number and amount are in the tracker under another vendor: "
            + _join_names([f"row {r.row}" for r in elsewhere])
            + ".",
        ),
    ) if elsewhere else ()
    if supplier_id is None:
        return other_vendor, None
    same: list[TrackerRow] = []
    probable: list[TrackerRow] = []
    same_date: list[str] = []
    other_date: list[str] = []
    for r in sorted(mine, key=lambda r: r.row):
        match = compare(invoice_number, r.invoice_number)
        if match == "same":
            same.append(r)
        elif match == "probable":
            probable.append(r)
        elif (
            amount is not None
            and r.amount is not None
            and abs(r.amount) == abs(amount)
            and _near(invoice_date, r.invoice_date, near_days)
        ):
            (same_date if r.invoice_date == invoice_date else other_date).append(
                f"row {r.row}"
            )

    def name(r: TrackerRow) -> str:
        return f"row {r.row} (status: {r.status or 'none'})"

    flags: list[Flag] = []
    if same:
        flags.append(
            _stop(
                "duplicate_tracker",
                "This invoice number is already in the tracker: "
                f"{_join_names([name(r) for r in same])}.",
            )
        )
    if probable:
        flags.append(
            _flag(
                "duplicate_tracker_probable",
                "An invoice number that may be the same is in the tracker: "
                f"{_join_names([name(r) for r in probable])}.",
            )
        )
    flags += _same_amount_flags(same_date, other_date, "tracker")
    return tuple(flags) + other_vendor, (same[0].row if same else None)


def check_document_duplicates(
    vendor_key: str | None,
    invoice_number: str | None,
    amount: Decimal | None,
    invoice_date: date | None,
    priors: Sequence[Prior],
    near_days: int,
    document_type: str = "invoice",
) -> tuple[tuple[Flag, ...], str | None]:
    """Compare with the earlier documents of this run. Returns the flags and the
    first document of the group when this one repeats an earlier one (the same document
    type: an invoice and a credit memo under one number are never a repeat)."""
    if vendor_key is None:
        return (), None
    total = None if amount is None else abs(amount)
    repeat_root: str | None = None
    same_same: list[str] = []
    same_other: list[str] = []
    probable: list[str] = []
    same_date: list[str] = []
    other_date: list[str] = []
    other_type: list[str] = []
    other_vendor: list[str] = []
    for p in priors:
        label = f"document {p.sha256[:12]}"
        if p.vendor_key != vendor_key:
            if (
                total is not None
                and p.abs_total == total
                and compare(invoice_number, p.invoice_number) == "same"
            ):
                other_vendor.append(f"{_cut(p.printed_vendor or '(no vendor name)')}, {label}")
            continue
        match = compare(invoice_number, p.invoice_number)
        if match == "same" and p.document_type != document_type:
            other_type.append(label)
        elif match == "same":
            if total is not None and p.abs_total == total:
                same_same.append(label)
                if repeat_root is None:
                    repeat_root = p.repeat_of or p.sha256
            else:
                same_other.append(label)
        elif match == "probable":
            probable.append(label)
        elif total is not None and p.abs_total == total and _near(
            invoice_date, p.invoice_date, near_days
        ):
            (same_date if p.invoice_date == invoice_date else other_date).append(label)
    flags: list[Flag] = []
    if other_type:
        flags.append(
            _stop(
                "same_number_other_type",
                "An invoice and a credit memo under one number: "
                f"{_join_names(other_type)}.",
            )
        )
    if other_vendor:
        flags.append(
            _flag(
                "same_number_other_vendor",
                "The same invoice number and total under another vendor name: "
                f"{_join_names(other_vendor)}.",
            )
        )
    if same_same:
        flags.append(
            _note("duplicate_document", "The same invoice in another PDF: "
                  f"{_join_names(same_same)}.")
        )
    if same_other:
        flags.append(
            _stop(
                "same_number_other_amount",
                "The same invoice number with another total in "
                f"{_join_names(same_other)}: it may be a corrected invoice.",
            )
        )
    if probable:
        flags.append(
            _flag(
                "duplicate_document_probable",
                "An invoice number that may be the same in another PDF: "
                f"{_join_names(probable)}.",
            )
        )
    flags += _same_amount_flags(same_date, other_date, "another PDF,")
    return tuple(flags), repeat_root


def check_posted(
    company: str | None,
    supplier_id: str | None,
    invoice_number: str | None,
    amount: Decimal | None,
    currency: str | None,
    items: Sequence[VendorItem],
) -> tuple[Flag, ...]:
    """Is it already in SAP's vendor subledger? Nothing found says nothing."""
    found = find_posted(company, supplier_id, invoice_number, amount, currency, items)

    def name(f) -> str:
        when = f.posting_date.isoformat() if f.posting_date else "no posting date"
        return f"SAP document {f.document_number} (posted {when})"

    flags: list[Flag] = []
    posted = [f for f in found if f.strength == "posted"]
    probable = [f for f in found if f.strength == "probable"]
    if posted:
        flags.append(
            _stop(
                "posted_in_sap",
                "SAP already holds this invoice: " + _join_names([name(f) for f in posted]) + ".",
            )
        )
    if probable:
        flags.append(
            _flag(
                "posted_in_sap_probable",
                "SAP may already hold this invoice: "
                + _join_names([name(f) for f in probable])
                + ".",
            )
        )
    return tuple(flags)


# --- 8. remit-to and bank wording --------------------------------------------------------------


def check_remit_to(
    remit_to: str | None, supplier_id: str | None, priors: Sequence[Prior]
) -> tuple[Flag, ...]:
    """Does the remit-to match the vendor's last earlier invoice of this run?
    Never quotes the remit-to."""
    if remit_to is None or not fold(remit_to):
        return (_note("remit_to_missing", "No remit-to was read."),)
    last = None
    if supplier_id is not None:
        for p in priors:
            if p.supplier_id == supplier_id and p.remit_to and fold(p.remit_to):
                last = p
    if last is None:
        return (
            _note(
                "remit_to_first",
                "No earlier invoice of this vendor to compare the remit-to with.",
            ),
        )
    assert last.remit_to is not None
    a, b = fold(remit_to), fold(last.remit_to)
    if a == b or a in b or b in a:
        return ()
    return (
        _flag(
            "remit_to_changed",
            "The remit-to differs from the vendor's earlier invoice "
            f"{last.invoice_number or last.sha256[:12]}.",
        ),
    )


def check_bank_wording(texts: Sequence[str | None], rules: BankRules) -> tuple[Flag, ...]:
    joined = " ".join(fold(t) for t in texts if t)
    for phrase in rules.bank_change_phrases:
        p = fold(phrase)
        if p and p in joined:
            return (
                _flag(
                    "bank_change_wording",
                    "The invoice speaks of changed bank details: check with the vendor by "
                    "phone before paying.",
                ),
            )
    return ()


# --- 9. sender domain --------------------------------------------------------------------------


def check_sender(
    sender_domain: str | None,
    internal: bool | None,
    supplier_id: str | None,
    priors: Sequence[Prior],
) -> tuple[Flag, ...]:
    """The first email's sender against the vendor's earlier senders in this run."""
    if sender_domain is None or internal is None:
        return (_flag("sender_unknown", "The email that brought it could not be looked at."),)
    if internal:
        return (
            _note(
                "sender_internal",
                "The email came from inside the company (a forward), so the vendor's "
                "own address is not shown.",
            ),
        )
    domain = sender_domain.strip().lower()
    history: set[str] = set()
    if supplier_id is not None:
        for p in priors:
            if p.supplier_id == supplier_id:
                history |= p.sender_domains
    if not history:
        return (
            _note(
                "sender_domain_first",
                "No earlier email of this vendor to compare the sender's domain with.",
            ),
        )
    if domain in history:
        return ()
    return (
        _flag(
            "sender_domain_new",
            f"The email came from a domain not seen before for this vendor ({domain}).",
        ),
    )


# --- 10. AWS -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class AwsResult:
    is_aws: bool
    aws: Split | None
    pr_po: str | None
    flags: tuple[Flag, ...]


_NOT_12 = "an account whose number is not 12 digits"
_TWELVE = re.compile(r"(?<![0-9])[0-9]{12}(?![0-9])")


def account_digits(text: str) -> str:
    """"ctio_dev (738232691632)" -> "738232691632": the one run of exactly 12 digits.
    Any other text (none, or several such runs) is passed on unchanged."""
    runs = _TWELVE.findall(text)
    return runs[0] if len(runs) == 1 else text


def check_aws(
    vendor_names: Sequence[str | None],
    charges: Sequence[tuple[str, Decimal]],
    account_number: str | None,
    total: Decimal | None,
    rules: AwsRules,
    aws_map: AwsMapRead | None,
    document_type: str = "invoice",
) -> AwsResult:
    """An AWS invoice gets its PO(s) from the account map; nothing is guessed.

    A credit memo printed positive is split with its total and every charge negated, so
    the per-PO amounts carry the sign of the amount. Flag texts never quote an account
    text that is not a 12-digit number (it could be anything, even bank data)."""
    names = [fold(n) for n in vendor_names if n]
    aws_vendor = any(fold(v) and fold(v) in n for v in rules.vendor_names for n in names)
    if not (charges or aws_vendor):
        return AwsResult(False, None, None, ())
    extra: list[Flag] = []
    if charges and not aws_vendor:
        extra.append(
            _flag(
                "account_charges_not_aws",
                "The invoice lists charges per account but the vendor is not a known AWS "
                "vendor; it was treated as an AWS invoice.",
            )
        )
    if aws_map is None:
        return AwsResult(
            True, None, None,
            (*extra, _stop("aws_map_unavailable", "The AWS account map could not be read.")),
        )
    if total is None:
        return AwsResult(
            True, None, None,
            (*extra, _stop("aws_unclear", "The AWS invoice has no total, so it cannot be split.")),
        )
    negate = document_type == "credit_memo" and total > 0
    if negate:
        total = -total
    # Two texts that give the same 12 digits stay two charges for the same
    # account: split_invoice reports that as a duplicate (unclear), never sums them.
    accounts = [account_digits(a).strip() for a, _ in charges]
    if charges:
        split = split_invoice(
            [(a, -m if negate else m) for a, (_, m) in zip(accounts, charges, strict=True)],
            total, aws_map,
        )
    elif account_number:
        accounts = [account_digits(account_number).strip()]
        split = single_account(accounts[0], total, aws_map)
    else:
        return AwsResult(
            True, None, None,
            (*extra, _stop("aws_no_account", "An AWS invoice with no account number and no "
                           "charges per account.")),
        )

    def clean(text: str) -> str:
        for raw in sorted({a for a in accounts if a and normalize_account(a) is None},
                          key=len, reverse=True):
            text = text.replace(f"account {raw}", _NOT_12)  # that is how aws_map names it
        return text

    notes = tuple(_note("aws_note", clean(n)) for n in split.notes)
    if split.state == "unclear":
        reasons = "; ".join(clean(r) for r in split.reasons)
        return AwsResult(
            True, split, None,
            (*extra, _stop("aws_unclear", "The AWS split is unclear: " + reasons), *notes),
        )
    pr_po = " / ".join(p.po for p in split.per_po) or None
    return AwsResult(True, split, pr_po, (*extra, *notes))


# --- 11. status and 12. confidence -------------------------------------------------------------


def check_status(
    tracker_row: int | None,
    repeat_of: str | None,
    missing: Sequence[str],
) -> tuple[Status, tuple[Flag, ...]]:
    """known wins, then repeat, then hold when something needed is missing, else new."""
    if tracker_row is not None:
        return "known", ()
    if repeat_of is not None:
        return "repeat", ()
    if missing:
        return "hold", (
            _stop("cannot_be_filed", f"Cannot be named and filed: missing {', '.join(missing)}."),
        )
    return "new", ()


_ORDER = {Confidence.LOW: 0, Confidence.MEDIUM: 1, Confidence.HIGH: 2}


def lowest_read_confidence(answer: ReadAnswer) -> Confidence:
    fields = (answer.vendor_name, answer.invoice_number, answer.invoice_date, answer.total)
    return min((f.confidence for f in fields), key=_ORDER.__getitem__)


def check_confidence(base: Confidence, flags: Sequence[Flag]) -> Confidence:
    """Any stop makes it low; any flag at most medium; notes change nothing."""
    if any(f.severity == "stop" for f in flags):
        return Confidence.LOW
    if any(f.severity == "flag" for f in flags):
        return min(base, Confidence.MEDIUM, key=_ORDER.__getitem__)
    return base


__all__ = [
    "AwsResult", "CheckedInvoice", "ChecksReport", "Flag", "Prior",
    "Severity", "Status", "Totals", "check_aws", "check_bank_wording", "check_company",
    "check_confidence", "check_currency", "check_dates", "check_document_duplicates",
    "check_pdf_text", "check_posted", "check_remit_to", "check_sender", "check_status",
    "check_totals", "check_tracker_duplicates", "check_vendor", "close_form", "fold",
    "lowest_read_confidence", "answer_pages",
]
