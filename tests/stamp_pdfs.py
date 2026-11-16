"""Made-up PDFs for the stamp tests. Nothing here is a real document."""

from __future__ import annotations

import pymupdf

DOC = "5500000758"
PAY = "1500000387"


def text_pdf(pages: int = 1, rotation: int = 0, corner: str | None = None,
             width: float = 612, height: float = 792) -> bytes:
    d = pymupdf.open()
    for i in range(pages):
        p = d.new_page(width=width, height=height)
        p.insert_text((100, 400), f"Made-up invoice body, page {i + 1}", fontsize=12)
        p.insert_text((100, 430), f"Total {i + 1}00.00", fontsize=12)
        if corner and i == 0:
            p.insert_text((6, 18), corner, fontsize=12)
    if rotation:
        d[0].set_rotation(rotation)
    return d.tobytes()


def image_pdf(pages: int = 1, mark: int = 0) -> bytes:
    """A scan-like PDF: each page is one picture and has no text."""
    d = pymupdf.open()
    for _ in range(pages):
        p = d.new_page(width=612, height=792)
        pix = pymupdf.Pixmap(pymupdf.csGRAY, pymupdf.IRect(0, 0, 306, 396), False)
        pix.set_rect(pix.irect, (255,))
        pix.set_rect(pymupdf.IRect(60, 150 + mark, 240, 190 + mark), (40,))
        p.insert_image(p.rect, pixmap=pix)
    return d.tobytes()


def black_pdf() -> bytes:
    """A page that is dark everywhere: there is no clear place for a stamp."""
    d = pymupdf.open()
    p = d.new_page(width=612, height=792)
    pix = pymupdf.Pixmap(pymupdf.csGRAY, pymupdf.IRect(0, 0, 100, 100), False)
    pix.set_rect(pix.irect, (0,))
    p.insert_image(p.rect, pixmap=pix)
    return d.tobytes()


def annotated_pdf() -> bytes:
    d = pymupdf.open()
    p = d.new_page(width=612, height=792)
    p.insert_text((100, 400), "Made-up invoice body", fontsize=12)
    p.add_text_annot((300, 300), "a note")
    return d.tobytes()


def encrypted_pdf() -> bytes:
    d = pymupdf.open()
    d.new_page().insert_text((100, 400), "secret", fontsize=12)
    return d.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="u", owner_pw="o")


def signed_pdf() -> bytes:
    d = pymupdf.open()
    d.new_page().insert_text((100, 400), "signed", fontsize=12)
    d.xref_set_key(d.pdf_catalog(), "AcroForm", "<</SigFlags 3/Fields[]>>")
    return d.tobytes()


def acrobat_like_pdf(doc: str = DOC, blank: str = "SAP ", extra: str | None = None) -> bytes:
    """What Arko's skills leave: "SAP <doc>" and a blank "SAP " line, as separate bits of
    text in the corner (each line is its own piece of text, as in a Fill & Sign box)."""
    d = pymupdf.open()
    p = d.new_page(width=612, height=792)
    p.insert_text((100, 400), "Made-up invoice body", fontsize=12)
    p.insert_text((5.23639, 17.716), f"SAP {doc}", fontsize=12, fontname="helv")
    p.insert_text((5.23639, 29.716), blank, fontsize=12, fontname="helv")
    if extra:
        p.insert_text((5.23639, 41.716), extra, fontsize=12, fontname="helv")
    return d.tobytes()
