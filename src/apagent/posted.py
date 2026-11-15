"""The "already posted" check (Decisions 22 and 24; plan §4.1 #4).

Is this invoice already in SAP's vendor subledger? A hit is a flag for a
person, never a decision; a miss says nothing (SAP and the tracker write
numbers differently, so no match proves nothing). Pure logic on plain data;
``vendor_items.py`` holds the model and ``io/export_files.py`` reads the file.

Rules:

* Only items of the same company and supplier ID count. A blank supplier ID
  or invoice number gives no finding.
* **posted** (strong): the invoice number is the same as the item's
  Reference, or as a number found in its Text, and the amount in document
  currency is the same to the cent (the currency too, where both are known).
* **probable** (weak): the same number with another amount, or a probable
  number match (one the tail of the other, ``invoice_number.compare``) with
  the same amount.
* SAP cuts Reference at 16 characters. A Reference of exactly 16 characters
  may be the start of a longer number, so when the invoice number is longer
  and starts with it, that is only ever *probable*, unless the Text holds
  the full number and it is the same. Two real invoices of one vendor can
  share one cut Reference and one amount: both come out as candidates.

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
_MARKER = re.compile(r"\binv(?:oice)?\b\.?\s*(?:no\.?|nr\.?|number|#)?\s*[:#-]?\s*(.+)$", re.I)
_TOKEN_EDGES = ".,;:()[]{}\"'"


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


def numbers_in_text(text: str | None) -> tuple[str, ...]:
    """Invoice numbers that may sit in a free-text field, as written.

    What follows "Inv." (or "Invoice", "Invoice no."), and every word of the
    text that holds a digit. A number is compared whole, never as a piece of
    a longer one.
    """
    text = (text or "").strip()
    found: list[str] = []
    marker = _MARKER.search(text)
    if marker:
        found.append(marker.group(1).strip())
    for word in re.split(r"[\s,;]+", text):
        word = word.strip(_TOKEN_EDGES)
        if any(ch.isdigit() for ch in word):
            found.append(word)
    return tuple(dict.fromkeys(f for f in found if normalise(f)))


def _best(*matches: Match) -> Match:
    return max(matches, key=_RANK.__getitem__)


def _extends(longer: str, shorter: str) -> bool:
    return len(longer) > len(shorter) and longer.startswith(shorter)


def _number_match(number: str, item: VendorItem) -> tuple[Match, str]:
    """How the invoice number matches the item, with a plain-words note."""
    wanted = normalise(number)
    ref = item.reference.strip()
    ref_norm = normalise(ref)
    candidates = numbers_in_text(item.text)
    from_text: Match = _best("different", *(compare(number, c) for c in candidates))
    from_ref = compare(number, ref)
    note = ""
    if len(ref) == REFERENCE_CUT and ref_norm:
        # SAP may have cut the number short: the Text can hold the rest.
        text_names_another = from_text != "same" and any(
            _extends(normalise(c), ref_norm) for c in candidates
        )
        if from_ref != "same" and _extends(wanted, ref_norm):
            # A full number in the text that is not ours says this item is
            # another invoice of the same cut reference: nothing to flag.
            from_ref = "different" if text_names_another else "probable"
            note = f"the reference has {REFERENCE_CUT} characters, the length SAP cuts it at"
        elif from_ref == "same" and text_names_another:
            # The number equals the cut reference, but the text shows a longer one.
            from_ref = "probable"
            note = (
                f"the reference has {REFERENCE_CUT} characters, the length SAP cuts it at, "
                "and the text shows a longer number"
            )
    if from_ref == "same":
        return "same", "the number is the reference"
    if from_text == "same":
        return "same", "the number is in the text"
    if from_ref == "probable" or from_text == "probable":
        return "probable", note or "the numbers match in part"
    return "different", ""


def _same_amount(amount: Decimal | None, currency: str | None, item: VendorItem) -> bool:
    if amount is None:
        return False
    if currency and item.currency and currency.strip().upper() != item.currency:
        return False
    return tracker_amount(item) == amount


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
    found: list[PostedFinding] = []
    for item in items:
        if item.company != company or item.supplier_id.strip().lstrip("0") != supplier:
            continue
        match, note = _number_match(invoice_number, item)
        if match == "different":
            continue
        same_amount = _same_amount(amount, currency, item)
        if match == "same" and same_amount:
            strength: Strength = "posted"
            reason = f"same invoice number and amount ({note})"
        elif match == "same":
            strength = "probable"
            reason = f"same invoice number ({note}) but another amount or currency"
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
