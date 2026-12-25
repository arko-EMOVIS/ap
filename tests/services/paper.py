"""Made-up invoice PDFs for the tests: text at the places given."""

from __future__ import annotations

import pymupdf

Text = tuple[float, float, str]


def lines(text: str, top: float = 60) -> list[Text]:
    """One line under the other. Two spaces or more start a new column, 150 points further."""
    out = []
    for n, line in enumerate(text.strip("\n").split("\n")):
        for column, cell in enumerate(line.split("  ")):
            if cell.strip():
                out.append((54 + 150 * column, top + 18 * n, cell.strip()))
    return out


def pdf(*pages: str | list[Text], turn: int = 0, password: str = "") -> bytes:
    """Each page as text (see ``lines``) or as placed texts. An empty one is a scan."""
    doc = pymupdf.open()
    for content in pages:
        page = doc.new_page(width=612, height=792)
        for x, y, text in lines(content) if isinstance(content, str) else content:
            page.insert_text((x, y), text, fontname="helv", fontsize=10)
        page.set_rotation(turn)
    kw = {"encryption": pymupdf.PDF_ENCRYPT_AES_256, "user_pw": password} if password else {}
    return doc.tobytes(no_new_id=True, **kw)
