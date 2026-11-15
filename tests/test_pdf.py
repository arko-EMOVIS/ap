"""Reading a PDF from memory (all PDFs here are made in the test)."""

import pymupdf

from apagent.io.pdf import read_pdf


def make_pdf(pages: list[str], password: str | None = None) -> bytes:
    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page()
        if text:
            page.insert_text((72, 72), text)
    if password:
        data = doc.tobytes(
            encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw=password, owner_pw=password
        )
    else:
        data = doc.tobytes()
    doc.close()
    return data


def test_text_pdf():
    facts = read_pdf(make_pdf(["first page", "second page"]))
    assert facts.state == "ok"
    assert facts.pages == 2
    assert facts.pages_without_text == 0
    assert "first page" in facts.page_texts[0]
    assert "second page" in facts.page_texts[1]


def test_one_blank_page_counts_as_without_text():
    facts = read_pdf(make_pdf(["some text", ""]))
    assert (facts.state, facts.pages, facts.pages_without_text) == ("ok", 2, 1)


def test_encrypted_pdf():
    facts = read_pdf(make_pdf(["secret"], password="pw"))
    assert (facts.state, facts.pages, facts.pages_without_text) == ("encrypted", 0, 0)
    assert facts.page_texts == ()


def test_junk_bytes_are_damaged():
    assert read_pdf(b"this is not a pdf at all").state == "damaged"


def test_empty_bytes_are_damaged():
    assert read_pdf(b"").state == "damaged"


def test_page_texts_are_not_dumped():
    assert "page_texts" not in read_pdf(make_pdf(["x"])).model_dump()
