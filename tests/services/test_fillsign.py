"""Stamps on PDFs: what was there stays, and only the stamp is new."""

from __future__ import annotations

import pymupdf
import pytest

from ap import fillsign
from ap.fillsign import Place, Stamp, StampError, look, write

DOC, PAY, PAY2 = "5599000412", "1599000077", "1599000078"


def invoice(*, rotation=0, pages=1, top=90.0, xy=54.0, encrypted=False) -> bytes:
    doc = pymupdf.open()
    for n in range(pages):
        page = doc.new_page(width=612, height=792)
        page.insert_text((xy, top), f"Harbor Telecom  Invoice HT-90150  page {n + 1}", fontsize=14)
        page.insert_text((54, 400), "Total $1,962.40", fontsize=10)
        page.set_rotation(rotation)
    if encrypted:
        return doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="o", user_pw="u")
    return doc.tobytes()


def test_a_new_stamp_is_a_fill_and_sign_box_and_the_rest_stays(tmp_path):
    old = invoice(pages=3)
    new = write(old, (DOC, ""), tmp_path)
    assert new[: len(old)] == old  # so cutting it there is Undo
    seen = look(new)
    assert seen.stamp == Stamp((DOC, ""), box=True) and seen.pages == 3 and not seen.problem
    with pymupdf.open(stream=new) as doc:
        assert f"SAP {DOC}\nSAP" in doc[0].get_text()
        (box,) = fillsign._boxes(doc, doc[0])
        assert box.lines == [f"SAP {DOC}", "SAP "]  # with the space, as Acrobat leaves it
        words = doc.xref_get_key(box.xref, "ADBE_FillSign/Text")[1]
        assert words == str(fillsign.java_hash(f"SAP {DOC}\nSAP "))
    assert not list(tmp_path.iterdir())


def test_a_box_is_filled_in_step_by_step(tmp_path):
    data = invoice()
    for numbers in ((DOC, ""), (DOC, PAY), (DOC, PAY, PAY2)):
        longer = write(data, numbers, tmp_path)
        assert longer[: len(data)] == data and look(longer).stamp == Stamp(numbers, box=True)
        data = longer
    paid_first = write(invoice(), ("", PAY), tmp_path)
    assert look(write(paid_first, (DOC, PAY), tmp_path)).stamp.numbers == (DOC, PAY)


@pytest.mark.parametrize("rotation", [90, 180, 270])
def test_a_turned_page(tmp_path, rotation):
    new = write(invoice(rotation=rotation), (DOC, ""), tmp_path)
    assert look(write(new, (DOC, PAY), tmp_path)).stamp.numbers == (DOC, PAY)
    with pymupdf.open(stream=new) as doc:
        (box,) = fillsign._boxes(doc, doc[0])
        seen = fillsign._drawn(doc, box)
        assert seen.x0 < 10 and seen.y0 < 10 and seen.width > seen.height  # top left, upright


def test_it_goes_beside_a_letterhead_not_under_it(tmp_path):
    new = write(invoice(top=20, xy=5), (DOC, ""), tmp_path)
    with pymupdf.open(stream=new) as doc:
        seen = fillsign._drawn(doc, fillsign._boxes(doc, doc[0])[0])
    assert seen.y0 < 10 and seen.x0 > 200


def test_what_cannot_be_stamped_is_said(tmp_path):
    doc = pymupdf.open()
    doc.new_page().draw_rect(pymupdf.Rect(0, 0, 700, 900), fill=(0, 0, 0))
    old_kind = pymupdf.open(stream=invoice())
    old_kind[0].insert_text((6, 18), f"SAP {DOC}\nSAP", fontsize=12)
    for data, why in (
        (invoice(encrypted=True), "protected"),
        (b"%PDF-1.7 nonsense", "read|damaged|pages"),
        (invoice()[:-600], "damaged|read"),
        (doc.tobytes(), "no clear space"),
        (old_kind.tobytes(), "Fill & Sign"),
    ):
        with pytest.raises(StampError, match=why):
            write(data, (DOC, PAY), tmp_path)
    with pytest.raises(ValueError):
        write(invoice(), ("12) Tj", ""), tmp_path)


def test_a_wrong_result_is_never_returned(tmp_path, monkeypatch):
    fill = fillsign._add

    def also_draws(doc, page, *rest):
        page.insert_text((300, 500), "PAID")
        fill(doc, page, *rest)

    monkeypatch.setattr(fillsign, "_add", also_draws)
    with pytest.raises(StampError, match="check"):
        write(invoice(), (DOC, ""), tmp_path)


def test_pages_that_share_or_inherit_their_resources(tmp_path):
    """Two pages with one resource dictionary: the second page must not show the stamp."""
    doc = pymupdf.open(stream=invoice(pages=2))
    kind, value = doc.xref_get_key(doc[0].xref, "Resources")
    both = value if kind == "xref" else None
    if both is None:
        ref = doc.get_new_xref()
        doc.update_object(ref, value)
        both = f"{ref} 0 R"
    for page in doc:
        doc.xref_set_key(page.xref, "Resources", both)
    new = write(doc.tobytes(), (DOC, ""), tmp_path)
    parent = int(doc.xref_get_key(doc[0].xref, "Parent")[1].split()[0])
    doc.xref_set_key(parent, "Resources", both)
    for page in doc:
        doc.xref_set_key(page.xref, "Resources", "null")
    for data in (new, write(doc.tobytes(), (DOC, ""), tmp_path)):
        with pymupdf.open(stream=data) as got:
            assert "SAP" in got[0].get_text() and "SAP" not in got[1].get_text()


def dark(rotation=0) -> bytes:
    """No clear space at the top: the skill's rule finds no spot."""
    doc = pymupdf.open()
    page = doc.new_page(width=612, height=792)
    page.draw_rect(pymupdf.Rect(0, 0, 612, 792), fill=(0.1, 0.2, 0.4), color=None)
    page.set_rotation(rotation)
    return doc.tobytes()


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_a_person_chooses_the_spot_and_white(tmp_path, rotation):
    data = dark(rotation)
    assert "no clear space" in fillsign.problem(data, (DOC, ""), tmp_path)
    with pytest.raises(StampError, match="no clear space"):
        write(data, (DOC, ""), tmp_path)
    new = write(data, (DOC, ""), tmp_path, Place(300, 500, white=True))
    assert new[: len(data)] == data and look(new).stamp == Stamp((DOC, ""), box=True)
    with pymupdf.open(stream=new) as doc:
        page = doc[0]
        wide, high = fillsign.size_of((DOC, ""))
        seen = fillsign._drawn(doc, fillsign._boxes(doc, page)[0])
        want = pymupdf.Rect(300, 500, 300 + wide, 500 + high)
        assert max(abs(p - q) for p, q in zip(seen, want, strict=True)) < 0.6
        pix = page.get_pixmap(clip=want, colorspace=pymupdf.csGRAY)
        assert max(pix.samples) > 240  # white
    paid = write(new, (DOC, PAY), tmp_path)  # filled in later: it stays white
    with pymupdf.open(stream=paid) as doc:
        box = fillsign._boxes(doc, doc[0])[0]
        assert b"1 1 1 rg" in doc.xref_stream(box.xref)
        assert box.lines == [f"SAP {DOC}", f"SAP {PAY}"]


def test_a_spot_over_the_edge_is_moved_inside(tmp_path):
    new = write(invoice(), (DOC, ""), tmp_path, Place(5000, 5000))
    with pymupdf.open(stream=new) as doc:
        seen = fillsign._drawn(doc, fillsign._boxes(doc, doc[0])[0])
        assert doc[0].rect.contains(seen) and seen.x1 > 600 and seen.y1 > 780


def test_a_stamp_nobody_can_see_is_refused(tmp_path):
    with pytest.raises(StampError, match="does not show there"):
        write(invoice(), (DOC, ""), tmp_path, Place(300, 600, white=True))


@pytest.mark.parametrize(
    ("stream", "color"),
    [("0 0 0 rg", "0 0 0"), ("1 1 1 rg\n", "1 1 1"), ("1 g", "1 1 1"), ("0 0.5 1 rg", "0 0.5 1"),
     ("0 0 0 1 k", "0 0 0"), ("", "0 0 0")],
)  # fmt: skip
def test_the_color_of_a_box(stream, color):
    assert fillsign._color(stream) == color


ODD = [
    {"CropBox": "[50 60 500 600]"},
    {"MediaBox": "[-100 -200 512 592]"},
    {"MediaBox": "[-100 -200 512 592]", "CropBox": "[-50 -100 400 500]"},
    {"UserUnit": "2"},
]


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
@pytest.mark.parametrize("keys", ODD)
def test_turned_pages_that_are_cropped_or_offset(tmp_path, keys, rotation):
    """PyMuPDF's own matrices are wrong for these."""
    doc = pymupdf.open()
    page = doc.new_page(width=612, height=792)
    page.insert_text((200, 400), "Total 100.00")
    for key, value in keys.items():
        doc.xref_set_key(page.xref, key, value)
    doc.xref_set_key(page.xref, "Rotate", str(rotation))
    data = doc.tobytes()
    assert fillsign.problem(data, (DOC, ""), tmp_path) == ""
    new = write(data, (DOC, ""), tmp_path, Place(150, 100))
    with pymupdf.open(stream=new) as doc:
        seen = fillsign._drawn(doc, fillsign._boxes(doc, doc[0])[0])
        assert abs(seen.x0 - 150) < 0.6 and abs(seen.y0 - 100) < 0.6 and seen.width > seen.height
    assert look(write(new, (DOC, PAY), tmp_path)).stamp.numbers == (DOC, PAY)


def test_a_payment_number_that_could_not_show_later_is_said_now(tmp_path):
    doc = pymupdf.open()
    page = doc.new_page(width=612, height=792)
    page.draw_rect(pymupdf.Rect(0, 0, 612, 30), fill=(0, 0, 0.3), color=None)
    data = doc.tobytes()
    place = Place(300, 16, white=True)  # its second line is on white paper
    write(data, (DOC, ""), tmp_path, place)
    assert "payment number would not show" in fillsign.problem(data, (DOC, ""), tmp_path, place)
    assert fillsign.problem(data, (DOC, ""), tmp_path, Place(300, 100)) == ""


def test_black_on_nearly_black_does_not_show(tmp_path):
    doc = pymupdf.open()
    page = doc.new_page(width=612, height=792)
    page.draw_rect(page.rect, fill=(0.02, 0.02, 0.02), color=None)
    with pytest.raises(StampError, match="does not show there"):
        write(doc.tobytes(), (DOC, ""), tmp_path, Place(300, 100))
