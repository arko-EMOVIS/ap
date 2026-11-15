"""Read a PDF from memory (plan §4.1 #1). Read-only: nothing is written or saved."""

from __future__ import annotations

from apagent.collect import PdfFacts


def read_pdf(data: bytes) -> PdfFacts:
    """Page count and the text of each page. Never raises."""
    import pymupdf

    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception:
        return PdfFacts(state="damaged", pages=0, pages_without_text=0)
    try:
        if doc.needs_pass:
            return PdfFacts(state="encrypted", pages=0, pages_without_text=0)
        if doc.page_count < 1:
            return PdfFacts(state="damaged", pages=0, pages_without_text=0)
        texts = tuple(page.get_text() for page in doc)
    except Exception:
        return PdfFacts(state="damaged", pages=0, pages_without_text=0)
    finally:
        doc.close()
    return PdfFacts(
        state="ok",
        pages=len(texts),
        pages_without_text=sum(1 for t in texts if not t.strip()),
        page_texts=texts,
    )
