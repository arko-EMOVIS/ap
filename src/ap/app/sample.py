"""Made-up invoice PDFs: the two-page sample for the viewer and the tests, and ``invoice_pdf``
for demo mode (``ap.app.demo``).

Nothing in them is real: the vendor, the numbers and the amounts are invented, and every page
says so in large type. They have real text (not an image), so search and selection can be tried.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from functools import lru_cache

import pymupdf as fitz

MARKER = "Made-up invoice for testing - not real"
VENDOR = "Sample Vendor Ltd."
INVOICE_NO = "INV-0001"

_LINES = [
    ("Monthly support, October 2026", "1", "12,000.00"),
    ("On-site visit", "2", "6,400.00"),
    ("Tax", "", "0.00"),
]


def _text(page: fitz.Page, x: float, y: float, text: str, size: float = 10,
          bold: bool = False, colour: tuple[float, float, float] = (0, 0, 0)) -> None:
    page.insert_text((x, y), text, fontsize=size, fontname="hebo" if bold else "helv",
                     color=colour)


def _right(page: fitz.Page, x: float, y: float, text: str, size: float = 10,
           bold: bool = False) -> None:
    width = fitz.get_text_length(text, fontname="hebo" if bold else "helv", fontsize=size)
    _text(page, x - width, y, text, size, bold)


@lru_cache(maxsize=1)
def sample_pdf() -> bytes:
    """The made-up invoice as PDF bytes (letter size, two pages)."""
    doc = fitz.open()
    doc.set_metadata({"title": f"{VENDOR} {INVOICE_NO} (made up)", "author": "AP sample",
                      "subject": MARKER})
    page = doc.new_page(width=612, height=792)
    _text(page, 54, 72, VENDOR, 22, bold=True)
    _text(page, 54, 92, "1 Example Street, Nowhere, ZZ 00000")
    _text(page, 54, 112, MARKER, 12, bold=True, colour=(0.75, 0, 0.2))
    for i, (label, value) in enumerate([("Invoice", INVOICE_NO), ("Date", "November 2, 2026"),
                                        ("PO", "4500000001"), ("Terms", "Net 30")]):
        _text(page, 380, 72 + i * 16, label, 10, colour=(0.35, 0.35, 0.35))
        _text(page, 450, 72 + i * 16, value, 10, bold=True)
    _text(page, 54, 170, "Bill To", 10, bold=True)
    _text(page, 54, 186, "Sample Company D (1391)")
    _text(page, 54, 200, "Accounts Payable")

    y = 250
    _text(page, 54, y, "Description", 10, bold=True)
    _right(page, 430, y, "Qty", 10, bold=True)
    _right(page, 558, y, "Amount", 10, bold=True)
    page.draw_line((54, y + 8), (558, y + 8), color=(0.6, 0.6, 0.6), width=0.6)
    for desc, qty, amount in _LINES:
        y += 26
        _text(page, 54, y, desc)
        _right(page, 430, y, qty)
        _right(page, 558, y, amount)
        page.draw_line((54, y + 9), (558, y + 9), color=(0.85, 0.85, 0.85), width=0.4)
    y += 40
    _right(page, 470, y, "Total Due (USD)", 12, bold=True)
    _right(page, 558, y, "$18,400.00", 12, bold=True)
    _text(page, 54, 740, f"{MARKER}. Page 1 of 2.", 8, colour=(0.4, 0.4, 0.4))

    page = doc.new_page(width=612, height=792)
    _text(page, 54, 72, "Remittance Details", 16, bold=True)
    _text(page, 54, 100, "Please quote invoice INV-0001 with your payment.")
    _text(page, 54, 118, "Bank: Example Bank of Nowhere (made up). No real account is shown.")
    _text(page, 54, 136, f"{MARKER}.", 12, bold=True, colour=(0.75, 0, 0.2))
    _text(page, 54, 740, f"{MARKER}. Page 2 of 2.", 8, colour=(0.4, 0.4, 0.4))
    data = doc.tobytes(garbage=3, deflate=True)
    doc.close()
    return data


def _money_text(amount: Decimal) -> str:
    text = f"{abs(amount):,.2f}"
    return f"({text})" if amount < 0 else text


def invoice_pdf(
    *,
    vendor: str,
    invoice_no: str,
    invoice_date: date,
    amount: Decimal,
    currency: str = "USD",
    po: str | None = None,
    lines: Sequence[tuple[str, Decimal]] | None = None,
    bill_to: str = "Sample Company",
) -> bytes:
    """A made-up one-page invoice with these details, as PDF bytes. Every page says it is made
    up. ``lines`` are (description, amount); one line for the whole amount when left out.
    The same arguments give the same bytes."""
    if not isinstance(amount, Decimal):
        raise TypeError("amount must be a Decimal")
    rows = list(lines) if lines else [("Services as agreed", amount)]
    doc = fitz.open()
    doc.set_metadata({"title": f"{vendor} {invoice_no} (made up)", "author": "AP demo",
                      "subject": MARKER, "creationDate": "", "modDate": ""})
    page = doc.new_page(width=612, height=792)
    _text(page, 54, 72, vendor, 20, bold=True)
    _text(page, 54, 92, "1 Example Street, Nowhere, ZZ 00000")
    _text(page, 54, 112, MARKER, 12, bold=True, colour=(0.75, 0, 0.2))
    facts = [("Credit Memo" if amount < 0 else "Invoice", invoice_no),
             ("Date", f"{invoice_date:%B} {invoice_date.day}, {invoice_date.year}")]
    if po:
        facts.append(("PO", po))
    facts.append(("Terms", "Net 30"))
    for i, (label, value) in enumerate(facts):
        _text(page, 360, 72 + i * 16, label, 10, colour=(0.35, 0.35, 0.35))
        _text(page, 440, 72 + i * 16, value, 10, bold=True)
    _text(page, 54, 170, "Bill To", 10, bold=True)
    _text(page, 54, 186, bill_to)
    _text(page, 54, 200, "Accounts Payable")
    y = 250
    _text(page, 54, y, "Description", 10, bold=True)
    _right(page, 558, y, "Amount", 10, bold=True)
    page.draw_line((54, y + 8), (558, y + 8), color=(0.6, 0.6, 0.6), width=0.6)
    for desc, value in rows:
        y += 26
        _text(page, 54, y, desc)
        _right(page, 558, y, _money_text(value))
        page.draw_line((54, y + 9), (558, y + 9), color=(0.85, 0.85, 0.85), width=0.4)
    y += 40
    _right(page, 470, y, f"Total Due ({currency})", 12, bold=True)
    _right(page, 558, y, _money_text(amount), 12, bold=True)
    _text(page, 54, 740, f"{MARKER}. Page 1 of 1.", 8, colour=(0.4, 0.4, 0.4))
    data = doc.tobytes(garbage=3, deflate=True, no_new_id=True)
    doc.close()
    return data
