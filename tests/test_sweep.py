"""The sweep: every PDF's folder must match its row's status."""

from datetime import date
from decimal import Decimal

import pytest

from apagent.filing import ExistingFile
from apagent.io.tracker import TrackerRow
from apagent.naming import safe_name
from apagent.rules import load_companies, load_naming
from apagent.sweep import sweep
from apagent.sweep_rules import load_sweep_rules

COMPANIES = load_companies()
NAMING = load_naming()
RULES = load_sweep_rules()
F = COMPANIES.folders


def base(code="1391"):
    return f"{COMPANIES.by_code(code).folder}/{F.ap}"


def row(n, status, vendor="Acme & Sons (US), Inc", number="1", company="1391",
        invoice_date=date(2026, 3, 4), reviewed_by=None, file_name=None):
    name = file_name or f"{vendor} Inv. {number} 3-4-2026 $10.00"
    return TrackerRow(row=n, company=company, vendor_name=vendor, invoice_number=number,
                      status=status, file_name=name, invoice_date=invoice_date,
                      amount=Decimal("10"), reviewed_by=reviewed_by)


def pdf(r, key, company=None, sub="", ext=".pdf", name=None):
    company = company or r.company
    name = name or safe_name(r.file_name, NAMING) + ext
    folder = getattr(F, key)
    path = f"{base(company)}/{folder}/{sub + '/' if sub else ''}{name}"
    return ExistingFile(company=company, folder=key, name=name, path=path)


def run(rows, files, waiting=()):
    return sweep(rows, files, COMPANIES, NAMING, RULES, waiting)


def kinds(rep):
    return [i.kind for i in rep.items]


@pytest.mark.parametrize("status,key", [
    ("Review", "not_recorded"), ("pending", "not_recorded"), (" READY ", "not_recorded"),
    ("Ready to Record", "not_recorded"), ("Recorded", "awaiting_payment"),
])
def test_right_folder_is_quiet(status, key):
    r = row(2, status)
    rep = run([r], [pdf(r, key)])
    assert rep.items == () and rep.in_place == 1


def test_1280_recorded_card_purchase_in_its_vendor_folder_is_counted_not_reported():
    # Arko, November 16, 2026: 1280's card purchases are filed under their own vendor
    # as soon as they are recorded.
    r = row(5, "Recorded", company="1280")
    rep = run([r], [pdf(r, "vendor_files", sub="Acme/2026/03")])
    assert rep.items == () and rep.in_place == 1 and rep.recorded_in_vendor_files == 1


def test_recorded_in_vendor_files_is_still_reported_for_other_companies():
    r = row(5, "Recorded", company="1391")
    rep = run([r], [pdf(r, "vendor_files", sub="Acme/2026/03 2026")])
    assert kinds(rep) == ["file_out_of_place"] and rep.recorded_in_vendor_files == 0


def test_1280_recorded_in_not_recorded_is_still_reported():
    r = row(5, "Recorded", company="1280")
    rep = run([r], [pdf(r, "not_recorded")])
    assert kinds(rep) == ["file_out_of_place"]


def test_paid_in_right_month_folder_is_quiet():
    r = row(2, "Paid")
    rep = run([r], [pdf(r, "vendor_files", sub="Acme/2026/03 2026")])
    assert rep.items == () and rep.in_place == 1


@pytest.mark.parametrize("status,key,belongs", [
    ("Review", "awaiting_payment", F.not_recorded),
    ("Recorded", "not_recorded", F.awaiting_payment),
    ("Paid", "awaiting_payment", F.vendor_files),
    ("Ready", "vendor_files", F.not_recorded),
])
def test_file_out_of_place_says_where_it_is_and_where_it_belongs(status, key, belongs):
    r = row(7, status)
    rep = run([r], [pdf(r, key, sub="Acme/2026/03 2026" if key == "vendor_files" else "")])
    (item,) = rep.items
    assert item.kind == "file_out_of_place" and item.source == "sweep"
    assert item.tracker_row == 7 and belongs in item.text and getattr(F, key) in item.text
    assert item.path and item.company == "1391"


def test_na_is_left_alone_everywhere():
    r = row(2, "N/A")
    assert run([r], []).items == ()
    assert run([r], [pdf(r, "vendor_files", sub="A/2026/03 2026")]).items == ()
    rep = run([r], [pdf(r, "not_recorded")])
    assert rep.items == () and rep.rows_left_alone == 1


def test_file_without_row_only_in_not_recorded_and_awaiting():
    other = row(2, "Review", vendor="Someone Else")
    stray = row(9, "Review", vendor="Stray 'Quoted', Ltd")
    files = [pdf(stray, "not_recorded"), pdf(stray, "awaiting_payment"),
             pdf(stray, "vendor_files", sub="X/2026/03 2026")]
    rep = run([other], files)
    assert sorted(kinds(rep)) == ["file_without_row", "file_without_row", "row_without_file"]
    assert rep.vendor_files_without_row == 1


def test_file_in_other_company_only():
    r = row(2, "Review", company="1279")
    f = pdf(r, "not_recorded", company="1391")
    rep = run([r], [f])
    assert "file_in_other_company" in kinds(rep)
    item = next(i for i in rep.items if i.kind == "file_in_other_company")
    assert item.company == "1391" and "1279" in item.text
    # the other company's row is also without a file
    assert "row_without_file" in kinds(rep)
    # when the file's own company has a row too, it is just a file with a row
    mine = row(3, "Review", company="1391", file_name=r.file_name)
    assert "file_in_other_company" not in kinds(run([r, mine], [f]))


def test_file_in_two_places_names_both():
    r = row(2, "Review")
    rep = run([r], [pdf(r, "not_recorded"), pdf(r, "awaiting_payment")])
    (item,) = rep.items
    assert item.kind == "file_in_two_places"
    assert F.not_recorded in item.text and F.awaiting_payment in item.text


def test_row_without_file_only_for_open_statuses():
    rows = [row(2, "Review", number="1"), row(3, "Ready to Record", number="2"),
            row(4, "Recorded", number="3"), row(5, "Paid", number="4")]
    rep = run(rows, [])
    assert [i.tracker_row for i in rep.items] == [2, 3]
    assert set(kinds(rep)) == {"row_without_file"}
    assert rep.closed_rows_without_file == 2


@pytest.mark.parametrize("sub", ["Acme/2026", "Acme/2026/3 2026", "Acme/2025/03 2026",
                                 "Acme/2026/03", "Acme/2026/04 2026"])
def test_paid_in_wrong_month_folder(sub):
    r = row(2, "Paid")
    rep = run([r], [pdf(r, "vendor_files", sub=sub)])
    assert kinds(rep) == ["paid_month_folder"]
    assert "2026/03 2026" in rep.items[0].text


def test_paid_month_folder_style_for_1280_is_mm():
    r = row(2, "Paid", company="1280")
    assert run([r], [pdf(r, "vendor_files", sub="Acme/2026/03")]).items == ()
    assert kinds(run([r], [pdf(r, "vendor_files", sub="Acme/2026/03 2026")])) == [
        "paid_month_folder"]


def test_legacy_paid_rows_are_only_counted():
    r = row(2, "Paid", reviewed_by=" legacy ")
    rep = run([r], [pdf(r, "vendor_files", sub="Acme/misc")])
    assert rep.items == () and rep.paid_month_not_checked_legacy == 1


def test_paid_without_invoice_date_is_counted_not_reported():
    r = row(2, "Paid", invoice_date=None)
    rep = run([r], [pdf(r, "vendor_files", sub="Acme/misc")])
    assert rep.items == () and rep.paid_month_not_checked_no_date == 1


def test_waiting_for_its_move_is_counted():
    r = row(2, "Recorded")
    f = pdf(r, "not_recorded")
    rep = run([r], [f], waiting=[f.path])
    assert rep.items == () and rep.waiting == 1
    assert kinds(run([r], [f])) == ["file_out_of_place"]


def test_two_rows_with_the_same_file_name_do_not_crash_or_double_report():
    r1, r2 = row(2, "Review"), row(30, "Review")
    assert run([r1, r2], [pdf(r1, "awaiting_payment")]).count("file_out_of_place") == 1
    assert kinds(run([r1, r2], [])) == ["row_without_file"]
    assert run([r1, r2], [pdf(r1, "not_recorded")]).items == ()


def test_names_with_odd_characters_and_pdf_in_capitals():
    r = row(2, "Review", vendor="Müller & Söhne (Pty), O'Neil", number="12/34")
    f = pdf(r, "not_recorded", ext=".PDF")
    assert "/" not in f.name
    assert run([r], [f]).items == ()
    lower = f.model_copy(update={"name": f.name.lower(), "path": f.path.lower()})
    assert run([r], [lower]).items == ()


def test_rows_that_cannot_be_matched_are_counted_not_fatal():
    rows = [row(2, "Review", file_name="  "), row(3, "Mystery"),
            TrackerRow(row=4, company=None, status="Review", file_name="x")]
    rep = run(rows, [])
    assert rep.items == () and rep.rows_unusable == 2 and rep.rows_unknown_status == 1


def test_sweep_is_pure():
    r = row(2, "Review")
    files = [pdf(r, "awaiting_payment")]
    a, b = run([r], files), run([r], files)
    assert a == b


def test_same_file_name_with_different_statuses_is_one_item_not_a_silent_pass():
    r1, r3 = row(2, "Review"), row(31, "Recorded", file_name=row(2, "Review").file_name)
    for files in ([pdf(r1, "awaiting_payment")], [pdf(r1, "not_recorded")], []):
        rep = run([r1, r3], files)
        assert kinds(rep) == ["duplicate_file_name"]
        assert "2" in rep.items[0].text and "31" in rep.items[0].text
    rep = run([r1, r3], [pdf(r1, "awaiting_payment")])
    assert F.awaiting_payment in rep.items[0].text
