"""The tracker import plan, on synthetic tracker workbooks and a synthetic folder tree."""

from __future__ import annotations

import hashlib
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from tests.tracker_fixture import (
    HEADER,
    folder,
    make_row,
    put_pdf,
    write_tracker,
)

from ap.io import pdf_index
from ap.io.pdf_index import build_pdf_index
from ap.io.tracker import read_tracker
from ap.record import FlagCode, Status
from ap.rules import load_companies, load_matching, load_naming
from ap.tracker_import import formula_status, plan_import

COMPANIES = load_companies()
NAMING = load_naming()
PR_PO = load_matching().pr_po


def read(tmp_path: Path, rows, header=None):
    path = write_tracker(tmp_path / "t.xlsx", rows, header=header)
    return read_tracker(path, COMPANIES)


def make_plan(tmp_path: Path, rows, header=None):
    tracker = read(tmp_path, rows, header=header)
    pdfs = build_pdf_index(tmp_path / "sb", COMPANIES, sleep=lambda s: None)
    return plan_import(tracker, pdfs, COMPANIES, NAMING, PR_PO)


def one(tmp_path: Path, **fields):
    plan = make_plan(tmp_path, [make_row(**fields)])
    assert len(plan.invoices) == 1
    return plan.invoices[0]


def codes(invoice) -> list[FlagCode]:
    return [f.code for f in invoice.flags]


# -- status ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("typed", "status"),
    [
        ("Paid", Status.PAID),
        ("Pending", Status.PENDING),
        ("Recorded", Status.RECORDED),
        ("Ready", Status.READY),
        ("Ready to Record", Status.READY),
        ("N/A", Status.VOID),
        ("Review", Status.PENDING),
        ("  paid ", Status.PAID),
    ],
)
def test_every_tracker_status_maps(tmp_path, typed, status):
    assert one(tmp_path, status=typed, file_name="x").status is status


def test_review_is_pending_and_not_reviewed(tmp_path):
    inv = one(tmp_path, status="Review", reviewed_by=None, file_name="x")
    assert inv.status is Status.PENDING
    assert FlagCode.NOT_REVIEWED in codes(inv)
    assert FlagCode.STATUS_DIFFERS not in codes(inv)  # the formula says Review too


def test_blank_status_uses_the_formula_and_flags(tmp_path):
    inv = one(tmp_path, status=None, file_name="x")
    assert inv.status is Status.READY  # the default row: PO, GR Yes, reviewed
    flag = next(f for f in inv.flags if f.code is FlagCode.UNREADABLE)
    assert "Status" in (flag.note or "")


def test_unknown_status_is_kept_as_typed_and_flagged(tmp_path):
    inv = one(tmp_path, status="Whatever", file_name="x")
    assert inv.status is Status.READY
    assert inv.unread_cells["Status"] == "Whatever"
    assert FlagCode.UNREADABLE in codes(inv)


def test_difference_keeps_the_trackers_status_and_flags(tmp_path):
    inv = one(tmp_path, status="Pending", file_name="x")  # the formula gives Ready
    assert inv.status is Status.PENDING
    flag = next(f for f in inv.flags if f.code is FlagCode.STATUS_DIFFERS)
    assert flag.note == "tracker says Pending, its formula gives Ready"


def test_no_difference_when_ready_to_record_agrees(tmp_path):
    inv = one(tmp_path, status="Ready to Record", file_name="x")
    assert FlagCode.STATUS_DIFFERS not in codes(inv)


# -- the formula ----------------------------------------------------------------------------------


def formula(tmp_path: Path, **fields) -> str:
    return formula_status(read(tmp_path, [make_row(**fields)]).rows[0])


@pytest.mark.parametrize(
    ("fields", "word"),
    [
        ({"paid_by": "N/A"}, "N/A"),
        ({"paid_by": "n/a", "payment_date": date(2026, 10, 5)}, "N/A"),
        ({"paid_by": "Ann", "payment_date": date(2026, 10, 5), "sap_payment": "1500000001"},
         "Paid"),
        ({"paid_by": "Ann", "payment_date": date(2026, 10, 5), "reviewed_by": "Legacy"}, "Paid"),
        ({"paid_by": "Ann", "payment_date": date(2026, 10, 5), "sap_doc": "5500000001"},
         "Recorded"),  # paid but no payment number and not Legacy: only recorded
        ({"paid_by": "Ann", "sap_payment": "1500000001", "sap_doc": "5500000001"}, "Recorded"),
        ({"sap_doc": "5500000001"}, "Recorded"),
        ({"reviewed_by": "Legacy", "date_recorded": date(2026, 9, 1)}, "Recorded"),
        ({"reviewed_by": "Legacy", "date_recorded": "sometime"}, "Ready"),
        ({"reviewed_by": None}, "Review"),
        ({"reviewed_by": None, "sap_doc": "5500000001"}, "Recorded"),
        ({"pr_po": "N/A", "gr": None}, "Ready"),
        ({"pr_po": "4500952118", "gr": "Yes"}, "Ready"),
        ({"pr_po": "4500952118", "gr": "yes"}, "Ready"),
        ({"pr_po": "4500952118", "gr": "No"}, "Pending"),
        ({"pr_po": "4500952118", "gr": "Partial"}, "Pending"),
        ({"pr_po": "No", "gr": "Yes"}, "Pending"),
        ({"pr_po": None, "gr": "Yes"}, "Pending"),
        ({"vendor_id": None}, "Pending"),
        ({"invoice_number": None}, "Pending"),
    ],
)
def test_formula_status(tmp_path, fields, word):
    assert formula(tmp_path, **fields) == word


# -- PR/PO and lines ------------------------------------------------------------------------------


def test_single_po_line_carries_amount_requestor_gl_and_cost_center(tmp_path):
    inv = one(tmp_path, pr_po="4500952118", gl="6100", cost_center="CC-9", file_name="x")
    (line,) = inv.lines
    assert (line.po, line.pr, line.minor_pr, line.no_po_needed) == (
        "4500952118", None, False, False)
    assert line.amount == Decimal("100.50")
    assert (line.requestor, line.gl, line.cost_center) == ("Pat Lee", "6100", "CC-9")
    assert inv.pr_po == "4500952118"


def test_na_is_one_line_no_po_needed(tmp_path):
    inv = one(tmp_path, pr_po="N/A", file_name="x")
    (line,) = inv.lines
    assert line.no_po_needed is True and line.po is None
    assert inv.pr_po == "N/A"


@pytest.mark.parametrize("cell", ["No", "no", None])
def test_no_or_blank_has_no_lines(tmp_path, cell):
    inv = one(tmp_path, pr_po=cell, file_name="x")
    assert inv.lines == ()
    assert inv.pr_po == cell


def test_pr_and_minor_pr(tmp_path):
    pr = one(tmp_path, pr_po="PR 2000123456", file_name="x")
    assert (pr.lines[0].pr, pr.lines[0].minor_pr, pr.lines[0].po) == ("2000123456", False, None)
    minor = one(tmp_path, pr_po="Minor PR 2000123456", file_name="x")
    assert (minor.lines[0].pr, minor.lines[0].minor_pr) == ("2000123456", True)


@pytest.mark.parametrize("cell", [
    "4500000001/4500000002", "4500000001, 4500000002", "4500000001 - 4500000002",
])
def test_several_numbers_are_several_unsplit_lines(tmp_path, cell):
    inv = one(tmp_path, pr_po=cell, file_name="x")
    assert [line.po for line in inv.lines] == ["4500000001", "4500000002"]
    assert all(line.amount is None for line in inv.lines)
    assert all(line.requestor == "Pat Lee" for line in inv.lines)
    assert inv.pr_po == cell  # exactly as typed
    assert FlagCode.UNREADABLE not in codes(inv)


def test_unrecognised_pr_po_keeps_the_cell_and_flags(tmp_path):
    inv = one(tmp_path, pr_po="4500000001 pending", file_name="x")
    assert inv.pr_po == "4500000001 pending"
    assert inv.lines == ()
    flag = next(f for f in inv.flags if f.code is FlagCode.UNREADABLE)
    assert "PR/PO" in (flag.note or "")


def test_credit_memo_keeps_its_negative_amount(tmp_path):
    inv = one(tmp_path, amount=-250.0, file_name="x")
    assert inv.amount == Decimal("-250.00")
    assert inv.lines[0].amount == Decimal("-250.00")


# -- cells ----------------------------------------------------------------------------------------


def test_every_column_is_filled_including_those_the_reader_has_no_field_for(tmp_path):
    inv = one(
        tmp_path,
        tax=1.25, gst=2.5, qst=3.75, description="Widgets", gr_variance=0.5,
        follow_up_date=date(2026, 10, 9), follow_up_attempts=2,
        last_update=date(2026, 10, 2), recorder="Rae", date_recorded=date(2026, 10, 3),
        notes="call vendor", gl=6000, cost_center="WBS-1", service_period="Oct 2026",
        passthrough="Yes", project="Alpha", passthrough_month=date(2026, 10, 1),
        payment_date=date(2026, 10, 20), paid_by="Ann", reviewed_by="Sam Ng",
        sap_doc="5500000001", sap_payment="1500000001", file_name="x",
    )
    assert inv.company == "1391"
    assert (inv.vendor_id, inv.vendor_name, inv.invoice_number) == (
        "100200", "Acme Supplies", "A-1")
    assert (inv.tax, inv.gst, inv.qst) == (Decimal("1.25"), Decimal("2.50"), Decimal("3.75"))
    assert inv.gr_variance == Decimal("0.50") and inv.follow_up_attempts == 2
    assert inv.last_update == date(2026, 10, 2)
    assert (inv.notes, inv.gl, inv.cost_center) == ("call vendor", "6000", "WBS-1")
    assert (inv.service_period, inv.passthrough, inv.project) == ("Oct 2026", "Yes", "Alpha")
    assert inv.passthrough_month == date(2026, 10, 1)
    assert (inv.recorder, inv.date_recorded) == ("Rae", date(2026, 10, 3))
    assert (inv.payment_date, inv.paid_by, inv.reviewed_by) == (
        date(2026, 10, 20), "Ann", "Sam Ng")
    assert (inv.sap_doc, inv.sap_payment) == ("5500000001", "1500000001")
    assert inv.unread_cells == {}


def test_unreadable_cells_are_kept_as_typed_and_flagged_by_column(tmp_path):
    inv = one(
        tmp_path, amount="about a hundred", invoice_date="yesterday",
        passthrough_month="Oct", last_update="n/a", follow_up_attempts="many",
        file_name="x",
    )
    assert inv.amount is None and inv.invoice_date is None
    assert inv.passthrough_month is None and inv.last_update is None
    assert inv.follow_up_attempts is None
    assert inv.unread_cells == {
        "Amount": "about a hundred", "Invoice Date": "yesterday", "Passthrough Month": "Oct",
        "Last Update": "n/a", "# of Follow-Up Attempts": "many",
    }
    notes = [f.note or "" for f in inv.flags if f.code is FlagCode.UNREADABLE]
    assert len(notes) == 5
    for column in inv.unread_cells:
        assert any(n.startswith(column) for n in notes)
    for typed in inv.unread_cells.values():
        assert not any(typed in n for n in notes)  # the value is never in a note


def test_negative_follow_up_attempts_is_unreadable_not_a_crash(tmp_path):
    inv = one(tmp_path, follow_up_attempts=-1, file_name="x")
    assert inv.follow_up_attempts is None
    assert inv.unread_cells["# of Follow-Up Attempts"] == "-1"


def test_unknown_company_label(tmp_path):
    inv = one(tmp_path, company="9999 - Mars", file_name="x")
    assert inv.company is None
    assert inv.unread_cells["Company"] == "9999 - Mars"
    flag = next(f for f in inv.flags if f.code is FlagCode.UNREADABLE)
    assert flag.note.startswith("Company") and "Mars" not in flag.note


def test_every_company_label_gives_its_code(tmp_path):
    rows = [make_row(company=c.code, invoice_number=c.code) for c in COMPANIES.company]
    plan = make_plan(tmp_path, rows)
    assert [i.company for i in plan.invoices] == [c.code for c in COMPANIES.company]


def test_rows_come_in_row_order_with_excel_row_numbers(tmp_path):
    rows = [make_row(invoice_number=f"N{i}") for i in range(3)]
    plan = make_plan(tmp_path, rows)
    assert [i.invoice_number for i in plan.invoices] == ["N0", "N1", "N2"]
    assert [i.source_row for i in plan.invoices] == [3, 4, 5]


def test_shuffled_columns_give_the_same_plan(tmp_path):
    rows = [make_row(file_name="x", pr_po="4500000001/4500000002", notes="n", gl=60)]
    straight = make_plan(tmp_path, rows)
    shuffled = make_plan(tmp_path, rows, header=list(reversed(HEADER)))
    assert shuffled.invoices == straight.invoices


def test_missing_optional_columns_are_reported(tmp_path):
    header = [h for h in HEADER if h not in ("Notes", "GL", "Last Update")]
    plan = make_plan(tmp_path, [make_row(file_name="x")], header=header)
    assert {"Notes", "GL", "Last Update"} <= set(plan.report.missing_columns)
    assert plan.invoices[0].notes is None


# -- PDFs -----------------------------------------------------------------------------------------

NAME = "Acme Supplies Inv. A-1 9-28-2026 $100.50"


def test_pdf_found_gives_a_document_with_relative_path_hash_and_size(tmp_path):
    root = tmp_path / "sb"
    data = b"%PDF-1.4 one\n"
    put_pdf(root, "1391", NAME, data=data)
    inv = one(tmp_path, file_name=NAME)
    (doc,) = inv.documents
    assert doc.path == (
        f"{COMPANIES.by_code('1391').folder}/{COMPANIES.folders.ap}/"
        f"{COMPANIES.folders.not_recorded}/{NAME}.pdf"
    )
    assert doc.sha256 == hashlib.sha256(data).hexdigest() and doc.size == len(data)
    assert FlagCode.PDF_NOT_FOUND not in codes(inv)


def test_pdf_found_in_awaiting_payment_new_folders_and_vendor_files_tree(tmp_path):
    root = tmp_path / "sb"
    put_pdf(root, "1391", "one", key="awaiting_payment")
    put_pdf(root, "1391", "two", name="1 To Record")
    put_pdf(root, "1391", "three", name="2 Awaiting Payment")
    put_pdf(root, "1391", "four", key="vendor_files", sub="Acme/2026/10 2026")
    rows = [make_row(invoice_number=n, file_name=n) for n in ("one", "two", "three", "four")]
    plan = make_plan(tmp_path, rows)
    assert all(len(i.documents) == 1 for i in plan.invoices)
    assert plan.invoices[3].documents[0].path.endswith("Acme/2026/10 2026/four.pdf")


def test_name_compared_ignoring_case_and_the_pdf_extension(tmp_path):
    root = tmp_path / "sb"
    put_pdf(root, "1391", "Acme Inv. 1")
    inv = one(tmp_path, file_name="ACME INV. 1.PDF")
    assert len(inv.documents) == 1


def test_pdf_not_found_is_flagged_except_for_void_rows(tmp_path):
    plan = make_plan(tmp_path, [
        make_row(file_name="missing", invoice_number="a"),
        make_row(file_name="missing too", status="N/A", paid_by="N/A", invoice_number="b"),
        make_row(file_name=None, invoice_number="c"),
    ])
    first, void, blank = plan.invoices
    assert FlagCode.PDF_NOT_FOUND in codes(first) and first.documents == ()
    assert void.status is Status.VOID and FlagCode.PDF_NOT_FOUND not in codes(void)
    assert FlagCode.PDF_NOT_FOUND in codes(blank)


def test_the_other_companys_pdf_is_not_a_match(tmp_path):
    put_pdf(tmp_path / "sb", "1279", "shared name")
    inv = one(tmp_path, company="1391", file_name="shared name")
    assert inv.documents == () and FlagCode.PDF_NOT_FOUND in codes(inv)


def test_several_pdfs_flag_ambiguous_with_the_count_and_link_none(tmp_path):
    root = tmp_path / "sb"
    put_pdf(root, "1391", "dup")
    put_pdf(root, "1391", "dup", key="vendor_files", sub="Acme")
    put_pdf(root, "1391", "dup", key="awaiting_payment")
    inv = one(tmp_path, file_name="dup")
    assert inv.documents == ()
    flag = next(f for f in inv.flags if f.code is FlagCode.PDF_AMBIGUOUS)
    assert "3" in flag.note


def test_same_pdf_on_several_rows_links_none_and_flags_all(tmp_path):
    put_pdf(tmp_path / "sb", "1391", "A-B Inv")
    plan = make_plan(tmp_path, [
        make_row(file_name="A/B Inv", invoice_number="a"),  # same name once made safe
        make_row(file_name="A-B Inv", invoice_number="b"),
        make_row(file_name="a-b inv", invoice_number="c"),  # a true duplicate row
    ])
    for inv in plan.invoices:
        assert inv.documents == ()
        flag = next(f for f in inv.flags if f.code is FlagCode.PDF_AMBIGUOUS)
        assert flag.note == "the same PDF matches rows 3, 4 and 5"


@pytest.mark.parametrize("typed", ["MISSING INFORMATION", "missing information.pdf"])
def test_missing_information_file_name_is_never_matched(tmp_path, typed):
    put_pdf(tmp_path / "sb", "1391", "MISSING INFORMATION")
    inv = one(tmp_path, file_name=typed)
    assert inv.documents == ()
    assert FlagCode.PDF_NOT_FOUND in codes(inv)


def test_a_date_in_a_text_or_id_column_is_unreadable(tmp_path):
    inv = one(
        tmp_path, invoice_number=date(2026, 3, 4), notes=date(2026, 3, 5), gl=date(2026, 3, 6),
        pr_po=date(2026, 3, 7), sap_doc=date(2026, 3, 8), file_name="x",
    )
    assert inv.invoice_number is None and inv.notes is None and inv.gl is None
    assert inv.pr_po is None and inv.sap_doc is None
    assert inv.unread_cells == {
        "Invoice #": "2026-03-04", "Notes": "2026-03-05", "GL": "2026-03-06",
        "PR/PO": "2026-03-07", "SAP Doc #": "2026-03-08",
    }
    notes = [f.note or "" for f in inv.flags if f.code is FlagCode.UNREADABLE]
    assert len(notes) == 5 and not any("2026" in n for n in notes)


def test_extra_columns_are_reported_and_blank_headers_ignored(tmp_path):
    header = [*HEADER, "Zebra", "Agent Notes", ""]
    plan = make_plan(tmp_path, [make_row(file_name="x")], header=header)
    assert plan.report.extra_columns == ("Zebra", "Agent Notes")
    assert make_plan(tmp_path, [make_row(file_name="x")]).report.extra_columns == ()


def test_locked_pdf_is_linked_without_hash_and_flagged(tmp_path, monkeypatch):
    put_pdf(tmp_path / "sb", "1391", "locked one")
    put_pdf(tmp_path / "sb", "1391", "fine one", data=b"%PDF fine\n")
    real = pdf_index._sha256_of

    def fake(path):
        if "locked" in path.name:
            raise PermissionError("in use")
        return real(path)

    monkeypatch.setattr(pdf_index, "_sha256_of", fake)
    plan = make_plan(tmp_path, [
        make_row(file_name="locked one", invoice_number="a"),
        make_row(file_name="fine one", invoice_number="b"),
    ])
    locked, fine = plan.invoices
    assert locked.documents[0].sha256 is None and locked.documents[0].size is None
    assert FlagCode.UNREADABLE in codes(locked)
    assert fine.documents[0].sha256 is not None and FlagCode.UNREADABLE not in codes(fine)


def test_locked_pdf_is_retried_before_it_is_given_up(tmp_path, monkeypatch):
    put_pdf(tmp_path / "sb", "1391", "x")
    calls = []
    sleeps = []

    def fake(path):
        calls.append(path)
        raise PermissionError("in use")

    monkeypatch.setattr(pdf_index, "_sha256_of", fake)
    entries = build_pdf_index(tmp_path / "sb", COMPANIES, retries=3, sleep=sleeps.append)
    assert len(calls) == 3 and len(sleeps) == 2
    assert entries[0].unreadable == "locked"


def test_empty_pdf_is_unreadable_and_flagged(tmp_path):
    put_pdf(tmp_path / "sb", "1391", "empty one", data=b"")
    inv = one(tmp_path, file_name="empty one")
    assert inv.documents[0].size == 0 and inv.documents[0].sha256 is None
    flag = next(f for f in inv.flags if f.code is FlagCode.UNREADABLE)
    assert "empty" in flag.note


def test_index_skips_folders_that_are_not_there_and_non_pdfs(tmp_path):
    root = tmp_path / "sb"
    folder(root, "1391")
    (folder(root, "1391") / "notes.txt").write_text("x")
    assert build_pdf_index(root, COMPANIES) == ()


# -- the report -----------------------------------------------------------------------------------


def test_report_counts(tmp_path):
    put_pdf(tmp_path / "sb", "1391", "p1")
    rows = [
        make_row(status="Ready", invoice_number="1", file_name="p1"),
        make_row(status="Pending", invoice_number="2", file_name="gone"),  # differs
        make_row(status="Paid", invoice_number="3", file_name="gone", paid_by="A",
                 payment_date=date(2026, 10, 1), sap_payment="1500000001"),
        make_row(status="Review", reviewed_by=None, invoice_number="4", file_name="gone"),
        make_row(status=None, invoice_number="5", file_name="gone", amount="bad"),
    ]
    plan = make_plan(tmp_path, rows)
    r = plan.report
    assert (r.rows_read, r.invoices_planned) == (5, 5)
    assert r.by_status == {"Ready to Record": 2, "Pending": 2, "Paid": 1}
    assert r.tracker_status == {"Ready": 1, "Pending": 1, "Paid": 1, "Review": 1, "(blank)": 1}
    assert r.status_differences == 1
    assert r.by_flag["pdf_not_found"] == 4
    assert r.by_flag["status_differs"] == 1 and r.by_flag["not_reviewed"] == 1
    assert [(u.row, u.column) for u in r.unread] == [(7, "Amount"), (7, "Status")]
    assert not r.counts_equal  # the blank Status is not in the tracker's own counts


def test_counts_equal_when_every_status_maps_and_every_row_is_planned(tmp_path):
    rows = [make_row(status="Ready", invoice_number="1"),
            make_row(status="Review", reviewed_by=None, invoice_number="2")]
    assert make_plan(tmp_path, rows).report.counts_equal
