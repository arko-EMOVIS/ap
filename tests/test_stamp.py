"""The stamp: read, make, check, and decide (everything made up)."""

from __future__ import annotations

import hashlib
from datetime import date

import pymupdf
import pytest

from apagent.filing import ExistingFile
from apagent.io.tracker import TrackerRow
from apagent.rules import load_companies, load_naming
from apagent.stamp import (
    SeenFile,
    StampError,
    StampInfo,
    apply_stamp,
    is_signed,
    plan_stamps,
    read_stamp,
    seen_file,
    verify_stamp,
    wanted_paths,
)
from apagent.stamp_rules import default_stamp_rules, load_stamp_rules
from stamp_pdfs import (
    DOC,
    PAY,
    acrobat_like_pdf,
    annotated_pdf,
    black_pdf,
    encrypted_pdf,
    image_pdf,
    signed_pdf,
    text_pdf,
)

R = default_stamp_rules()
COMPANIES = load_companies()
NAMING = load_naming()


def info(doc: str | None = DOC, pay: str | None = None) -> StampInfo:
    return StampInfo(readable=True, sap_doc=doc, sap_payment=pay)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def lines_of(data: bytes) -> list[str]:
    d = pymupdf.open(stream=data, filetype="pdf")
    return [t.strip() for t in d[0].get_text().splitlines() if t.strip()]


def stamp(data: bytes, doc: str = DOC, pay: str | None = None) -> bytes:
    return apply_stamp(data, doc, pay, R)


# --- the rules file ---------------------------------------------------------------------


def test_rules_file_loads_and_has_arkos_layout() -> None:
    r = load_stamp_rules()
    assert (r.layout.left, r.layout.first_baseline) == (5.23639, 17.716)
    assert (r.layout.font_size, r.layout.line_height) == (12.0, 12.0)
    assert r.layout.color == (0.0, 0.0, 0.0)


# --- read_stamp --------------------------------------------------------------------------


def test_unstamped_pdf_reads_as_readable_with_no_numbers() -> None:
    assert read_stamp(text_pdf()) == StampInfo(readable=True)


@pytest.mark.parametrize(
    "data",
    [b"", b"not a pdf at all", text_pdf()[:600], encrypted_pdf()],
    ids=["zero bytes", "junk", "cut off", "encrypted"],
)
def test_unopenable_pdfs_are_not_readable(data: bytes) -> None:
    assert read_stamp(data) == StampInfo(readable=False)


def test_a_stamp_in_the_layout_of_arkos_skills_is_recognised() -> None:
    assert read_stamp(acrobat_like_pdf()) == info(DOC, None)
    assert read_stamp(acrobat_like_pdf(blank="SAP")) == info(DOC, None)
    assert read_stamp(acrobat_like_pdf(blank=f"SAP {PAY}")) == info(DOC, PAY)


def test_text_that_only_mentions_sap_is_not_a_stamp() -> None:
    data = text_pdf(corner="SAP Ariba order 12")
    assert read_stamp(data) == info(None, None)
    assert read_stamp(text_pdf(corner="Invoice SAP 5500000758 dated")) == info(None, None)


def test_a_signature_is_detected() -> None:
    assert is_signed(signed_pdf())
    assert not is_signed(text_pdf())
    assert not is_signed(b"junk")


# --- apply_stamp -------------------------------------------------------------------------


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_stamp_then_read_back_and_verify(rotation: int) -> None:
    before = text_pdf(pages=2, rotation=rotation)
    after = stamp(before)
    assert read_stamp(after) == info(DOC, None)
    assert verify_stamp(before, after, info(DOC, None), R) == ()
    assert read_stamp(before) == info(None, None)  # the input is not changed


def test_the_stamp_is_where_arkos_stamps_are() -> None:
    after = stamp(text_pdf())
    page = pymupdf.open(stream=after, filetype="pdf")[0]
    spans = [s for b in page.get_text("dict")["blocks"] for ln in b["lines"] for s in ln["spans"]]
    top = [s for s in spans if s["text"].startswith("SAP")]
    assert [s["text"] for s in top] == [f"SAP {DOC}", "SAP "]
    assert top[0]["origin"] == pytest.approx((5.23639, 17.716), abs=0.01)
    assert top[1]["origin"][1] == pytest.approx(29.716, abs=0.01)
    assert top[0]["size"] == pytest.approx(12.0)
    assert top[0]["color"] == 0  # black


def test_the_second_line_is_filled_later() -> None:
    first = stamp(text_pdf(pages=2))
    second = stamp(first, DOC, PAY)
    assert read_stamp(second) == info(DOC, PAY)
    assert verify_stamp(first, second, info(DOC, PAY), R) == ()
    assert lines_of(second).count(f"SAP {DOC}") == 1


def test_both_lines_in_one_go() -> None:
    before = text_pdf()
    after = stamp(before, DOC, PAY)
    assert read_stamp(after) == info(DOC, PAY)
    assert verify_stamp(before, after, info(DOC, PAY), R) == ()


def test_the_blank_line_of_an_acrobat_stamp_is_filled() -> None:
    before = acrobat_like_pdf()
    after = stamp(before, DOC, PAY)
    assert read_stamp(after) == info(DOC, PAY)
    assert verify_stamp(before, after, info(DOC, PAY), R) == ()


def test_stamping_twice_changes_nothing_the_second_time() -> None:
    once = stamp(text_pdf())
    assert stamp(once) == once
    full = stamp(once, DOC, PAY)
    assert stamp(full, DOC, PAY) == full
    assert stamp(full, DOC, None) == full  # asking for less changes nothing either


def test_a_different_number_is_never_replaced() -> None:
    once = stamp(text_pdf())
    with pytest.raises(StampError, match="never replaced"):
        stamp(once, "5500000999")
    full = stamp(once, DOC, PAY)
    with pytest.raises(StampError, match="never replaced"):
        stamp(full, DOC, "1500000999")


def test_numbers_of_the_wrong_shape_are_refused() -> None:
    for doc, pay in (("12345", None), ("5500000", None), (DOC, "5500000387"), (DOC, "x")):
        with pytest.raises(StampError, match="shape"):
            stamp(text_pdf(), doc, pay)


@pytest.mark.parametrize(
    "data", [b"", b"junk", text_pdf()[:600], encrypted_pdf()],
    ids=["zero bytes", "junk", "cut off", "encrypted"],
)
def test_an_unopenable_pdf_is_refused(data: bytes) -> None:
    with pytest.raises(StampError):
        stamp(data)


def test_a_blank_sap_line_without_a_number_is_not_guessed_at() -> None:
    with pytest.raises(StampError, match="no SAP document number"):
        stamp(text_pdf(corner="SAP"))


def test_content_in_the_corner_moves_the_stamp_away() -> None:
    before = text_pdf(corner="Vendor Logo Name Here")
    after = stamp(before)
    assert read_stamp(after) == info(DOC, None)
    assert verify_stamp(before, after, info(DOC, None), R) == ()
    page = pymupdf.open(stream=after, filetype="pdf")[0]
    logo = page.search_for("Vendor Logo Name Here")[0]
    assert not any(logo.intersects(r) for r in page.search_for("SAP"))  # not over the logo


def test_a_scan_with_a_clear_corner_is_stamped_and_checked() -> None:
    before = image_pdf(pages=2)
    after = stamp(before)
    assert read_stamp(after) == info(DOC, None)
    assert verify_stamp(before, after, info(DOC, None), R) == ()


def test_no_clear_place_means_no_stamp() -> None:
    with pytest.raises(StampError, match="no clear place"):
        stamp(black_pdf())


def test_an_annotated_pdf_keeps_its_annotation() -> None:
    before = annotated_pdf()
    after = stamp(before)
    assert verify_stamp(before, after, info(DOC, None), R) == ()
    assert len(list(pymupdf.open(stream=after, filetype="pdf")[0].annots())) == 1


def test_a_small_page_still_gets_a_stamp_inside_it() -> None:
    before = text_pdf(width=300, height=300)
    after = stamp(before)
    assert verify_stamp(before, after, info(DOC, None), R) == ()


# --- verify_stamp ------------------------------------------------------------------------


def good_pair() -> tuple[bytes, bytes]:
    before = text_pdf(pages=3)
    return before, stamp(before)


def test_verify_accepts_an_unchanged_file_for_the_numbers_it_has() -> None:
    _, after = good_pair()
    assert verify_stamp(after, after, info(DOC, None), R) == ()


def test_verify_catches_a_lost_page() -> None:
    before, after = good_pair()
    d = pymupdf.open(stream=after, filetype="pdf")
    d.delete_page(2)
    problems = verify_stamp(before, d.tobytes(), info(DOC, None), R)
    assert any("page count" in p for p in problems)


def test_verify_catches_a_changed_text() -> None:
    before, after = good_pair()
    d = pymupdf.open(stream=after, filetype="pdf")
    d[1].insert_text((100, 600), "an extra line", fontsize=12)
    problems = verify_stamp(before, d.tobytes(), info(DOC, None), R)
    assert any("page 2 gained" in p for p in problems)
    d = pymupdf.open(stream=after, filetype="pdf")
    d[1].add_redact_annot(pymupdf.Rect(90, 380, 400, 410))
    d[1].apply_redactions()
    problems = verify_stamp(before, d.tobytes(), info(DOC, None), R)
    assert any("page 2 lost" in p for p in problems)


def test_verify_catches_a_changed_amount_on_page_one() -> None:
    before = text_pdf()
    d = pymupdf.open()
    page = d.new_page(width=612, height=792)
    page.insert_text((100, 400), "Made-up invoice body, page 1", fontsize=12)
    page.insert_text((100, 430), "Total 900.00", fontsize=12)
    other = d.tobytes()
    after = stamp(other)
    problems = verify_stamp(before, after, info(DOC, None), R)
    assert any("lost" in p or "added to page 1" in p for p in problems)


def test_verify_catches_a_changed_image() -> None:
    before = image_pdf(pages=2)
    after = stamp(image_pdf(pages=2, mark=20))  # the picture differs
    problems = verify_stamp(before, after, info(DOC, None), R)
    assert any("looks different" in p for p in problems)


def test_verify_catches_a_changed_picture_on_a_later_page() -> None:
    before = image_pdf(pages=2)
    changed = pymupdf.open(stream=stamp(before), filetype="pdf")
    p = changed[1]
    p.draw_rect(pymupdf.Rect(300, 300, 400, 400), fill=(0, 0, 0))
    problems = verify_stamp(before, changed.tobytes(), info(DOC, None), R)
    assert any("page 2 looks different" in p for p in problems)


def test_verify_catches_a_stamp_in_the_wrong_place() -> None:
    before = text_pdf()
    d = pymupdf.open(stream=before, filetype="pdf")
    d[0].insert_text((5.23639, 500), f"SAP {DOC}", fontsize=12)
    d[0].insert_text((5.23639, 512), "SAP ", fontsize=12)
    problems = verify_stamp(before, d.tobytes(), info(DOC, None), R)
    assert any("not at the top" in p for p in problems)


def test_verify_catches_a_wrong_number_and_a_wrong_expectation() -> None:
    before, after = good_pair()
    assert verify_stamp(before, after, info("5500000999", None), R)
    assert verify_stamp(before, after, info(DOC, PAY), R)
    assert verify_stamp(before, before, info(DOC, None), R)  # nothing was stamped


def test_verify_catches_a_number_that_would_change() -> None:
    before = stamp(text_pdf())
    d = pymupdf.open(stream=text_pdf(), filetype="pdf")
    d[0].insert_text((5.23639, 17.716), "SAP 5500000999", fontsize=12)
    d[0].insert_text((5.23639, 29.716), "SAP ", fontsize=12)
    problems = verify_stamp(before, d.tobytes(), info("5500000999", None), R)
    assert any("would change" in p for p in problems)


def test_verify_catches_a_changed_page_size_or_rotation() -> None:
    before, after = good_pair()
    d = pymupdf.open(stream=after, filetype="pdf")
    d[2].set_rotation(90)
    assert any("size or rotation" in p for p in verify_stamp(before, d.tobytes(), info(), R))
    d = pymupdf.open(stream=after, filetype="pdf")
    d[2].set_cropbox(pymupdf.Rect(0, 0, 500, 500))
    assert any("size or rotation" in p for p in verify_stamp(before, d.tobytes(), info(), R))


def test_verify_catches_a_lost_annotation() -> None:
    before = annotated_pdf()
    d = pymupdf.open(stream=stamp(before), filetype="pdf")
    d[0].delete_annot(next(iter(d[0].annots())))
    problems = verify_stamp(before, d.tobytes(), info(), R)
    assert any("annotations" in p for p in problems)


def test_verify_catches_something_drawn_beside_the_stamp() -> None:
    before, after = good_pair()
    d = pymupdf.open(stream=after, filetype="pdf")
    d[0].draw_rect(pymupdf.Rect(300, 100, 400, 200), fill=(1, 0, 0))
    problems = verify_stamp(before, d.tobytes(), info(), R)
    assert any("page 1 looks different" in p for p in problems)


def test_verify_catches_a_stamp_over_existing_text() -> None:
    before = text_pdf(corner="Vendor Logo")
    d = pymupdf.open(stream=before, filetype="pdf")
    d[0].insert_text((5.23639, 17.716), f"SAP {DOC}", fontsize=12)
    d[0].insert_text((5.23639, 29.716), "SAP ", fontsize=12)
    problems = verify_stamp(before, d.tobytes(), info(), R)
    assert any("overlaps" in p or "already drawn" in p for p in problems)


def test_verify_reports_files_that_cannot_be_opened() -> None:
    _, after = good_pair()
    assert verify_stamp(b"junk", after, info(), R)
    assert verify_stamp(text_pdf(), b"junk", info(), R)
    assert verify_stamp(text_pdf(), encrypted_pdf(), info(), R)


# --- plan_stamps -------------------------------------------------------------------------

NAME = "Acme Ltd Inv. 1001 1-5-2026 $100.00"
FOLDER = f"{COMPANIES.by_code('1391').folder}/{COMPANIES.folders.ap}"


def row(n: int = 5, **kw) -> TrackerRow:
    base = dict(row=n, company="1391", file_name=NAME, sap_doc=DOC, status="Recorded")
    base.update(kw)
    return TrackerRow(**base)


def paid(**kw) -> TrackerRow:
    base = dict(sap_payment=PAY, payment_date=date(2026, 2, 1), paid_by="AS", status="Paid")
    base.update(kw)
    return row(**base)


def ef(folder: str = "awaiting_payment", name: str = NAME + ".pdf", company: str = "1391",
       sub: str = "") -> ExistingFile:
    key = {
        "not_recorded": COMPANIES.folders.not_recorded,
        "awaiting_payment": COMPANIES.folders.awaiting_payment,
        "vendor_files": COMPANIES.folders.vendor_files,
    }[folder]
    base = f"{COMPANIES.by_code(company).folder}/{COMPANIES.folders.ap}/{key}"
    path = f"{base}/{sub}{name}"
    return ExistingFile(company=company, folder=folder, path=path, name=name)  # type: ignore[arg-type]


def seen(f: ExistingFile, data: bytes) -> dict[str, SeenFile]:
    return {f.path: seen_file(f.path, data)}


def plan(rows, files, stamps):
    return plan_stamps(rows, files, stamps, COMPANIES, NAMING, R)


def kinds(p) -> list[str]:
    return [i.kind for i in p.items]


def test_an_unstamped_recorded_invoice_gets_an_invoice_stamp_job() -> None:
    f, data = ef(), text_pdf()
    p = plan([row()], [f], seen(f, data))
    assert p.items == () and len(p.jobs) == 1
    job = p.jobs[0]
    assert (job.kind, job.path, job.sap_doc, job.sap_payment) == ("invoice", f.path, DOC, None)
    assert job.sha256 == sha(data) and job.tracker_row == 5 and job.company == "1391"


def test_the_file_is_found_by_its_safe_name_in_any_capitals_in_its_own_company() -> None:
    name = "Acme/Ltd Inv. 7 1-5-2026 $1.00"
    f = ef(name="acme-ltd inv. 7 1-5-2026 $1.00.PDF", folder="not_recorded")
    p = plan([row(file_name=name)], [f], seen(f, text_pdf()))
    assert len(p.jobs) == 1 and p.items == ()


def test_a_paid_row_with_an_invoice_stamp_gets_a_payment_job() -> None:
    f = ef()
    data = stamp(text_pdf())
    p = plan([paid()], [f], seen(f, data))
    assert [(j.kind, j.sap_payment) for j in p.jobs] == [("payment", PAY)]


def test_a_paid_row_with_no_stamp_gets_both_lines_in_one_job() -> None:
    f = ef()
    p = plan([paid()], [f], seen(f, text_pdf()))
    assert [(j.kind, j.sap_doc, j.sap_payment) for j in p.jobs] == [("payment", DOC, PAY)]


def test_a_payment_number_without_date_or_payer_is_not_stamped_yet() -> None:
    f = ef()
    r = row(sap_payment=PAY, status="Paid")
    p = plan([r], [f], seen(f, text_pdf()))
    assert [(j.kind, j.sap_payment) for j in p.jobs] == [("invoice", None)]


def test_already_stamped_with_the_same_numbers_is_counted_and_left_alone() -> None:
    f = ef()
    p = plan([row()], [f], seen(f, stamp(text_pdf())))
    assert (p.jobs, p.items, p.already) == ((), (), 1)
    f2 = ef(name="Other Inv. 2 1-1-2026 $2.00.pdf")
    both = {**seen(f, stamp(text_pdf(), DOC, PAY)), **seen(f2, stamp(text_pdf(), DOC, PAY))}
    p = plan([paid(), paid(row=6, file_name="Other Inv. 2 1-1-2026 $2.00")], [f, f2], both)
    assert (p.jobs, p.items, p.already) == ((), (), 2)


def test_a_pdf_ahead_of_the_tracker_is_left_alone() -> None:
    f = ef()
    p = plan([row()], [f], seen(f, stamp(text_pdf(), DOC, PAY)))
    assert (p.jobs, p.items, p.already) == ((), (), 1)


def test_legacy_rows_without_an_sap_doc_are_never_stamped() -> None:
    f = ef()
    p = plan([row(sap_doc=None, status="Paid"), row(6, sap_doc="  ")], [f], seen(f, text_pdf()))
    assert (p.jobs, p.items, p.not_applicable) == ((), (), 2)


def test_numbers_of_the_wrong_shape_make_an_item() -> None:
    f = ef()
    s = seen(f, text_pdf())
    assert kinds(plan([row(sap_doc="12345")], [f], s)) == ["stamp_bad_number"]
    assert kinds(plan([row(sap_doc="4500000758")], [f], s)) == ["stamp_bad_number"]
    assert kinds(plan([paid(sap_payment="5500000387")], [f], s)) == ["stamp_bad_number"]
    assert plan([row(sap_doc="12345")], [f], s).jobs == ()


def test_a_different_number_on_the_pdf_makes_an_item_and_no_job() -> None:
    f = ef()
    p = plan([row()], [f], seen(f, stamp(text_pdf(), "5500000999")))
    assert kinds(p) == ["stamp_other_number"] and p.jobs == ()
    p = plan([paid()], [f], seen(f, stamp(text_pdf(), DOC, "1500000999")))
    assert kinds(p) == ["stamp_other_payment"] and p.jobs == ()


def test_found_twice_makes_an_item() -> None:
    a, b = ef("awaiting_payment"), ef("not_recorded")
    s = {**seen(a, text_pdf()), **seen(b, text_pdf())}
    p = plan([row()], [a, b], s)
    assert kinds(p) == ["stamp_found_twice"] and p.jobs == ()
    c = ef("awaiting_payment", sub="old/")
    p = plan([row()], [a, c], {**seen(a, text_pdf()), **seen(c, text_pdf())})
    assert kinds(p) == ["stamp_found_twice"]


def test_only_in_vendors_files_is_not_stamped_there() -> None:
    f = ef("vendor_files", sub="Acme/2026/")
    p = plan([paid()], [f], seen(f, text_pdf()))
    assert kinds(p) == ["stamp_only_in_vendor_files"] and p.jobs == ()
    p = plan([paid()], [f], seen(f, stamp(text_pdf(), DOC, PAY)))
    assert (p.items, p.jobs, p.already) == ((), (), 1)


def test_a_file_in_another_company_makes_an_item() -> None:
    f = ef(company="1279")
    p = plan([row()], [f], seen(f, text_pdf()))
    assert kinds(p) == ["stamp_other_company"] and p.jobs == ()


def test_a_missing_file_makes_an_item() -> None:
    assert kinds(plan([row()], [], {})) == ["stamp_not_found"]


@pytest.mark.parametrize(
    ("data", "kind"),
    [(b"", "stamp_unreadable"), (text_pdf()[:600], "stamp_unreadable"),
     (encrypted_pdf(), "stamp_unreadable"), (signed_pdf(), "stamp_signed")],
    ids=["zero bytes", "cut off", "encrypted", "signed"],
)
def test_pdfs_that_must_not_be_touched_make_an_item(data: bytes, kind: str) -> None:
    f = ef()
    p = plan([row()], [f], seen(f, data))
    assert kinds(p) == [kind] and p.jobs == ()


def test_a_pdf_that_was_not_read_makes_an_item() -> None:
    assert kinds(plan([row()], [ef()], {})) == ["stamp_not_read"]


def test_two_rows_with_one_file_name_make_items_and_no_job() -> None:
    f = ef()
    p = plan([row(5), row(6, sap_doc="5500000800")], [f], seen(f, text_pdf()))
    assert kinds(p) == ["stamp_name_shared", "stamp_name_shared"] and p.jobs == ()
    # a legacy row sharing the name makes it unclear too
    p = plan([row(5), row(6, sap_doc=None)], [f], seen(f, text_pdf()))
    assert kinds(p) == ["stamp_name_shared"]


def test_odd_rows_make_items() -> None:
    f = ef()
    s = seen(f, text_pdf())
    assert kinds(plan([row(status="Pending")], [f], s)) == ["stamp_status"]
    assert kinds(plan([row(company=None)], [f], s)) == ["stamp_no_company"]
    assert kinds(plan([row(file_name=None)], [f], s)) == ["stamp_no_name"]
    assert kinds(plan([row(file_name="a\x01b")], [f], s)) == ["stamp_no_name"]


def test_items_are_for_you_items_about_the_row() -> None:
    p = plan([row(9, sap_doc="12345")], [ef()], {})
    it = p.items[0]
    assert (it.source, it.company, it.tracker_row, it.subject) == ("stamp", "1391", 9, NAME)
    assert it.text.endswith("Nothing was stamped.")


def test_wanted_paths_names_only_the_files_of_rows_with_a_number() -> None:
    a = ef()
    b = ef(name="Other Inv. 2 1-1-2026 $2.00.pdf")
    c = ef(name="Unrelated Inv. 3 1-1-2026 $2.00.pdf")
    rows = [row(), row(6, file_name="Other Inv. 2 1-1-2026 $2.00", sap_doc=None)]
    assert wanted_paths(rows, [a, b, c], COMPANIES, NAMING) == (a.path,)
