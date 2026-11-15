"""The "already posted" check (Decisions 22 and 24; plan §4.1 #4).

Is this invoice already in SAP's vendor subledger? A hit is a flag for a
person, never a decision; a miss says nothing (SAP and the tracker write
numbers differently, so no match proves nothing). Pure logic on plain data;
``vendor_items.py`` holds the model and ``io/export_files.py`` reads the file.

Rules:

* Only items of the same company and supplier ID count. A blank supplier ID
  or invoice number gives no finding.
* **posted** (strong): the invoice number is the same as the item's
  Reference, or as the number after "Inv." in its Text, and the amount in
  document currency is the same to the cent (the currency too, where both
  are known).
* **probable** (weak): the same number with another amount (not when the
  number only matched in part), or a probable number match (one the tail of
  the other, ``invoice_number.compare``) with the same amount.
* A number found in the Text may make a strong match only when the
  Reference is blank, is itself the same number, or is a 16-character cut
  that the invoice number starts with. Next to a full, different Reference
  a Text hit is at most probable. Only what follows "Inv." counts for a
  strong match; a word elsewhere in the text is at most probable.
* SAP cuts Reference at 16 characters. A Reference of 16 characters may be
  the start of a longer number: when the invoice number is longer and starts
  with it, that is only ever *probable*, unless the Text holds the full
  number and it is the same. A Text that names another longer number
  excludes the item. A 16-character number equal to a 16-character Reference
  is strong only when the Text confirms it and shows no longer number.
* An invoice that SAP also holds with the exactly opposite amount under the
  same number may have been reversed: at most probable.
* An amount of zero on both sides proves nothing: at most probable.

Amounts are the tracker's way: an invoice above zero, a credit memo below.
SAP has them the other way round, so an item's amount is turned around
before it is compared (``vendor_items.tracker_amount``).
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict

from apagent.invoice_number import Match, compare, normalise
from apagent.vendor_items import VendorItem, tracker_amount

# SAP's Reference field holds this many characters (Decisions 24).
REFERENCE_CUT = 16

Strength = Literal["posted", "probable"]

_RANK = {"different": 0, "probable": 1, "same": 2}
_MARKER = re.compile(
    r"\binv(?:oice)?\b\.?\s*(?:(?:no|nr)\b\.?|number\b|#)?\s*:?\s*(.+)$", re.I
)
_TOKEN_EDGES = ".,;:()[]{}\"'"
# 3,750.00 / 750.00 / 1,200: an amount, not an invoice number.
_AMOUNT_WORD = re.compile(r"^-?(?:\d{1,3}(?:,\d{3})+|\d+)?(?:\.\d{1,2})?$")
_CUT_NOTE = f"the reference has {REFERENCE_CUT} characters, the length SAP cuts it at"


class PostedFinding(BaseModel):
    model_config = ConfigDict(frozen=True)

    strength: Strength
    reason: str  # plain words
    document_number: str  # SAP document number
    document_type: str
    posting_date: date | None
    clearing_date: date | None  # None = still open
    amount: Decimal  # the item's amount as SAP holds it (invoice below zero)
    currency: str | None
    reference: str  # as in SAP


def _text_numbers(text: str | None) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """(numbers after "Inv.", other words with a digit), as written.

    After the marker: what follows it as a whole and its first word. Without
    a marker, every word that holds a digit and is not an amount (a word is
    taken whole: an amount is never split at its comma).
    """
    text = (text or "").strip()
    marker = _MARKER.search(text)
    if marker:
        rest = marker.group(1).strip().strip(_TOKEN_EDGES)
        first = rest.split()[0].strip(_TOKEN_EDGES) if rest.split() else ""
        marked = tuple(dict.fromkeys(c for c in (rest, first) if normalise(c)))
        return marked, ()
    loose = []
    for word in text.split():
        word = word.strip(_TOKEN_EDGES)
        if (
            any(ch.isdigit() for ch in word)
            and not _AMOUNT_WORD.fullmatch(word.strip(_TOKEN_EDGES))
            and normalise(word)
        ):
            loose.append(word)
    return (), tuple(dict.fromkeys(loose))


def numbers_in_text(text: str | None) -> tuple[str, ...]:
    """Invoice numbers that may sit in a free-text field, as written."""
    marked, loose = _text_numbers(text)
    return marked + loose


def _best(*matches: Match) -> Match:
    return max(matches, key=_RANK.__getitem__)


def _extends(longer: str, shorter: str) -> bool:
    return len(longer) > len(shorter) and longer.startswith(shorter)


def _number_match(number: str, item: VendorItem) -> tuple[Match, str]:
    """How the invoice number matches the item, with a plain-words note.

    "same" is strong-capable; "probable" is weak. Everything that is not a
    plain match of the Reference (or the number after "Inv." under the rules
    in the module docstring) is "probable" at most.
    """
    wanted = normalise(number)
    ref_norm = normalise(item.reference)
    blank = not ref_norm
    length = item.reference_length if item.reference_length is not None else len(item.reference)
    cut = length == REFERENCE_CUT and not blank
    marked, loose = _text_numbers(item.text)
    from_marked: Match = _best("different", *(compare(number, c) for c in marked))
    text_same = from_marked == "same"
    loose_same = any(normalise(c) == wanted for c in loose)
    longer_in_text = cut and any(_extends(normalise(c), ref_norm) for c in marked)
    from_ref = compare(number, item.reference)

    if from_ref == "same":
        if not cut:
            return "same", "the number is the reference"
        if text_same and not longer_in_text:
            return "same", "the number is the reference and the text confirms it"
        return "probable", f"{_CUT_NOTE}, and the text does not confirm the number"
    if cut and _extends(wanted, ref_norm):
        if text_same:
            return "same", "the full number is in the text"
        if longer_in_text:
            return "different", ""  # the text names another invoice of this reference
        return "probable", _CUT_NOTE
    if text_same:
        if blank:
            return "same", "the number is in the text"
        return "probable", "the number is in the text, but the reference is another number"
    if loose_same:
        return "probable", "the number is one word of the text"
    if "probable" in (from_ref, from_marked):
        return "probable", "the numbers match in part"
    return "different", ""


def _same_amount(amount: Decimal | None, currency: str | None, item: VendorItem) -> bool:
    if amount is None:
        return False
    if currency and item.currency and currency.strip().upper() != item.currency:
        return False
    return tracker_amount(item) == amount


def _currency_fits(a: VendorItem, b: VendorItem) -> bool:
    return not (a.currency and b.currency and a.currency != b.currency)


def find_posted(
    company: str | None,
    supplier_id: str | None,
    invoice_number: str | None,
    amount: Decimal | None,
    currency: str | None,
    items: Iterable[VendorItem],
) -> tuple[PostedFinding, ...]:
    """What SAP already holds for this invoice, strongest first.

    ``amount`` is the tracker's: an invoice above zero, a credit memo below.
    An amount that is not known can never make a finding strong.
    """
    company = (company or "").strip()
    supplier = (supplier_id or "").strip().lstrip("0")
    if not company or not supplier or not normalise(invoice_number):
        return ()
    assert invoice_number is not None
    matched: list[tuple[VendorItem, Match, str]] = []
    for item in items:
        if item.company != company or item.supplier_id.strip().lstrip("0") != supplier:
            continue
        match, note = _number_match(invoice_number, item)
        if match != "different":
            matched.append((item, match, note))
    same = [m[0] for m in matched if m[1] == "same"]
    found: list[PostedFinding] = []
    for item, match, note in matched:
        same_amount = _same_amount(amount, currency, item)
        reversed_too = match == "same" and any(
            other is not item
            and other.amount == -item.amount
            and item.amount != 0
            and _currency_fits(item, other)
            for other in same
        )
        if match == "same" and same_amount:
            strength: Strength = "posted"
            reason = f"same invoice number and amount ({note})"
            if reversed_too:
                strength = "probable"
                reason = (
                    f"same invoice number and amount ({note}), but SAP also holds the "
                    "opposite amount under this number: it may have been reversed"
                )
            elif item.amount == 0:
                strength = "probable"
                reason = f"same invoice number ({note}), but the amount is zero"
        elif match == "same":
            strength = "probable"
            reason = f"same invoice number ({note}) but another amount or currency"
            if reversed_too:
                reason += "; SAP also holds the opposite amount: it may have been reversed"
        elif same_amount:
            strength = "probable"
            reason = f"same amount and a number that may be the same ({note})"
        else:
            continue
        found.append(
            PostedFinding(
                strength=strength,
                reason=reason,
                document_number=item.document_number,
                document_type=item.document_type,
                posting_date=item.posting_date,
                clearing_date=item.clearing_date,
                amount=item.amount,
                currency=item.currency,
                reference=item.reference,
            )
        )
    found.sort(
        key=lambda f: (f.strength != "posted", f.posting_date or date.min, f.document_number)
    )
    return tuple(found)
