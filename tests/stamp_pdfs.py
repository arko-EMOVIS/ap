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
    # Stretched over the whole page: with its proportions kept, the square image would
    # leave white bands at the top and bottom, and the top band is a clear place.
    p.insert_image(p.rect, pixmap=pix, keep_proportion=False)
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


def owner_pdf() -> bytes:
    """Protected by an owner password only: anyone can open and read it."""
    d = pymupdf.open()
    d.new_page(width=612, height=792).insert_text((100, 400), "owner only", fontsize=12)
    return d.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_128, owner_pw="owner", user_pw="",
                     permissions=pymupdf.PDF_PERM_PRINT)


def revised_pdf(folder) -> bytes:
    """A PDF that already has an added revision (it was saved incrementally before)."""
    path = folder / "rev.pdf"
    d = pymupdf.open()
    d.new_page(width=612, height=792).insert_text((100, 400), "first revision", fontsize=12)
    d.save(str(path))
    d = pymupdf.open(str(path))
    d[0].insert_text((100, 500), "second revision", fontsize=12)
    d.saveIncr()
    d.close()
    return path.read_bytes()


def lazily_repaired_pdf() -> bytes:
    """One wrong offset in the cross-reference table: MuPDF notices only when it reads
    the page, and then repairs the file quietly."""
    import re

    d = pymupdf.open()
    p = d.new_page(width=612, height=792)
    p.insert_text((100, 400), "damaged made-up body", fontsize=12)
    data = bytearray(d.tobytes(garbage=0, no_new_id=True))
    at = data.rfind(b"\nxref\n")
    entries = list(re.finditer(rb"(\d{10}) 00000 n", bytes(data[at:])))
    entry = entries[p.get_contents()[0] - 1]
    old = int(entry.group(1))
    data[at + entry.start(1) : at + entry.end(1)] = b"%010d" % (old + 7)
    return bytes(data)


def perms_pdf() -> bytes:
    d = pymupdf.open()
    d.new_page().insert_text((100, 400), "certified", fontsize=12)
    d.xref_set_key(d.pdf_catalog(), "Perms", "<</DocMDP 99 0 R>>")
    return d.tobytes()


def note_stamp_pdf(kind: str = "note") -> bytes:
    """A stamp made as a comment, which a text reader cannot see as page text."""
    d = pymupdf.open()
    p = d.new_page(width=612, height=792)
    p.insert_text((100, 400), "Made-up invoice body", fontsize=12)
    if kind == "note":
        p.add_text_annot((10, 10), f"SAP {DOC}\rSAP")
    elif kind == "freetext":
        a = p.add_freetext_annot(pymupdf.Rect(4, 4, 110, 34), f"SAP {DOC}\nSAP", fontsize=12,
                                 fontname="helv", fill_color=(1, 1, 1))
        a.update()
    else:
        a = p.add_stamp_annot(pymupdf.Rect(4, 4, 150, 40), stamp=0)
        a.set_info(content=f"SAP {DOC}")
        a.update()
    return d.tobytes()
