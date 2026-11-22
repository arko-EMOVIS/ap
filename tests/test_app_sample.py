"""The made-up sample PDF and its browser-mock copy (synthetic only)."""

from __future__ import annotations

import base64
import re
from pathlib import Path

import pymupdf

from ap.app.sample import INVOICE_NO, MARKER, VENDOR, sample_pdf

MOCK_JS = Path(__file__).resolve().parents[1] / "ui" / "app" / "mock" / "sample-pdf.js"


def _check_pdf(data: bytes) -> None:
    assert data.startswith(b"%PDF-")
    doc = pymupdf.open(stream=data, filetype="pdf")
    try:
        assert doc.page_count == 2
        first = doc[0].get_text()
        for text in (MARKER, VENDOR, INVOICE_NO, "18,400.00"):
            assert text in first
        assert MARKER in doc[1].get_text()
        assert not doc.needs_pass
    finally:
        doc.close()


def test_sample_pdf_is_a_two_page_made_up_invoice():
    _check_pdf(sample_pdf())


def test_mock_js_holds_the_same_kind_of_pdf():
    text = MOCK_JS.read_text(encoding="utf-8")
    m = re.search(r'AP\.mockData\.samplePdf = "([A-Za-z0-9+/=]+)";', text)
    assert m, "sample-pdf.js should assign the base64 to AP.mockData.samplePdf"
    _check_pdf(base64.b64decode(m.group(1)))
