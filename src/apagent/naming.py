"""Build the PDF file name exactly as the tracker's File Name formula (plan §12.1 #4).

The tracker's formula (docs/DATA_PROFILE.md, Tracker profile):

    Vendor Name & " Inv. " & Invoice # & " " & TEXT(Invoice Date,"m-d-yyyy")
    & " " & prefix & TEXT(Amount,"#,##0.00;(#,##0.00)")

with prefix ``CAD$``, ``€``, ``£``, otherwise ``$``, and ``MISSING INFORMATION``
when any of the four fields is blank. ``tracker_file_name`` reproduces that
text; ``pdf_file_name`` is the name on disk: the same text with characters
Windows forbids replaced by a hyphen, plus ``.pdf``.
"""

from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from apagent.money import require_decimal
from apagent.rules import NamingRules

MISSING_INFORMATION = "MISSING INFORMATION"


class MissingInformationError(ValueError):
    """Vendor, invoice number, invoice date or amount is blank: no name can be built."""


class UnsafeNameError(ValueError):
    """The name holds a character that cannot be in a file name and has no agreed replacement."""


def excel_amount_text(amount: Decimal) -> str:
    """Excel's ``TEXT(amount, "#,##0.00;(#,##0.00)")``: 1,234.50 or (1,234.50)."""
    require_decimal(amount, "amount")
    # Excel rounds halves away from zero and picks the section by the sign.
    rounded = abs(amount).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    text = f"{rounded:,.2f}"
    return f"({text})" if amount < 0 else text


def excel_date_text(day: date) -> str:
    """Excel's ``TEXT(date, "m-d-yyyy")``: no leading zeros."""
    return f"{day.month}-{day.day}-{day.year:04d}"


def currency_prefix(currency: str | None, rules: NamingRules) -> str:
    # Excel's "=" ignores case but not spaces.
    wanted = (currency or "").upper()
    for code, prefix in rules.currency_prefix.items():
        if code.upper() == wanted:
            return prefix
    return rules.default_currency_prefix


def tracker_file_name(
    vendor_name: str | None,
    invoice_number: str | int | None,
    invoice_date: date | None,
    currency: str | None,
    amount: Decimal | None,
    rules: NamingRules,
) -> str:
    """The tracker's File Name value for these fields, character for character."""
    if amount is not None:
        require_decimal(amount, "amount")
    if vendor_name in (None, "") or invoice_number in (None, "") or None in (invoice_date, amount):
        return MISSING_INFORMATION
    return (
        f"{vendor_name} Inv. {invoice_number} {excel_date_text(invoice_date)} "
        f"{currency_prefix(currency, rules)}{excel_amount_text(amount)}"
    )


def safe_name(name: str, rules: NamingRules) -> str:
    """Replace the characters Windows forbids in file names (rules/naming.toml)."""
    bad = sorted({ch for ch in name if ord(ch) < 32 or ord(ch) == 127})
    if bad:
        raise UnsafeNameError(f"control character {bad[0]!r} in name {name!r}")
    return "".join(rules.replacement if ch in rules.forbidden else ch for ch in name)


def pdf_file_name(
    vendor_name: str | None,
    invoice_number: str | int | None,
    invoice_date: date | None,
    currency: str | None,
    amount: Decimal | None,
    rules: NamingRules,
) -> str:
    """The PDF's name on disk. Raises instead of naming a file MISSING INFORMATION."""
    name = tracker_file_name(vendor_name, invoice_number, invoice_date, currency, amount, rules)
    if name == MISSING_INFORMATION:
        raise MissingInformationError("vendor, invoice number, invoice date or amount is blank")
    return safe_name(name, rules) + ".pdf"
