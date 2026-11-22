"""A made-up two-page invoice PDF for the viewer demo and the tests.

Nothing in it is real: the vendor, the numbers and the amounts are invented, and the page
says so in large type. It has real text (not an image), so search and selection can be tried.
"""

from __future__ import annotations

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
