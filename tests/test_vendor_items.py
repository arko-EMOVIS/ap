"""Loading the Vendor Items export. Made-up data only."""

import os
from datetime import date, datetime
from decimal import Decimal as D

from openpyxl import Workbook

from apagent.io.export_files import find_vendor_items_files, load_exports, load_vendor_items
from apagent.rules import ExportRules, load_companies, load_export_rules

RULES = load_export_rules()
COMPANIES = load_companies()

BASE = {
    "Company Code": "1391",
    "Supplier": "100200",
    "Vendor Description": "Acme Ltd",
    "Posting Date": datetime(2026, 10, 5),
    "Reference": "INV-1001",
    "Document Number": "5500000001",
    "Document Type": "RE",
    "Document Date": datetime(2026, 10, 1),
    "Text": "Acme Inv. INV-1001",
    "Amount in Doc. Curr.": -500.0,
    "Document Currency": "usd",
    "Amount in Local Currency": -500.0,
    "Local Currency": "USD",
    "Clearing Date": "",
    "Clearing Document": "",
    "Payment Date": datetime(2026, 11, 5),
    "Entry Date": datetime(2026, 10, 5),
    "User Name": "x",
}


def write_book(path, rows, sheet="Data", drop=()):
    wb = Workbook()
    ws = wb.active
    ws.title = sheet
    headers = [h for h in BASE if h not in drop]
    ws.append(headers)
    for over in rows:
        row = BASE | over
        ws.append([row[h] for h in headers])
    wb.save(path)


def test_rules_declare_the_kind_but_not_as_part_of_the_four():
    assert RULES.vendor_items is not None
    assert "vendor_items" not in RULES.kinds
    assert RULES.vendor_items.invoice_document_types == ("RE", "FF", "FM", "PN")


def test_rules_without_the_kind_load_nothing(tmp_path):
    rules = ExportRules.model_validate(
        RULES.model_dump(exclude={"vendor_items"}) | {"vendor_items": None}
    )
    write_book(tmp_path / "1391 Vendor Items 1.xlsx", [{}])
    assert find_vendor_items_files(tmp_path, rules) == []
    assert load_vendor_items(tmp_path, rules, COMPANIES).items == ()


def test_find_takes_the_newest_file_of_each_company(tmp_path):
    names = [
        "1391 Vendor Items 11-13-2026.xlsx",
        "1391 vendor items 11-14-2026.xlsx",
        "1320 Vendor Items 11-12-2026.xlsx",
        "~$1320 Vendor Items 11-14-2026.xlsx",
        "1391 GL 11-14-2026.xlsx",
        "Vendor Items notes.txt",
    ]
    for i, name in enumerate(names):
        p = tmp_path / name
        p.write_bytes(b"x")
        os.utime(p, (1_000_000 + i * 100, 1_000_000 + i * 100))
    got = find_vendor_items_files(tmp_path, RULES)
    assert [p.name for p in got] == ["1320 Vendor Items 11-12-2026.xlsx",
                                     "1391 vendor items 11-14-2026.xlsx"]
    assert find_vendor_items_files(tmp_path / "missing", RULES) == []


def test_four_export_files_do_not_include_vendor_items(tmp_path):
    write_book(tmp_path / "1391 Vendor Items 1.xlsx", [{}])
    result = load_exports(tmp_path, RULES, COMPANIES)
    assert result.files == ()
    assert not result.is_fresh(date.today())


def test_load_reads_invoices_and_credit_memos_only(tmp_path):
    folder = tmp_path / "Exports & more"
    folder.mkdir()
    path = folder / "1391 Vendor Items 11-14-2026.xlsx"
    write_book(path, [
        {},  # invoice
        {"Document Number": "5500000002", "Amount in Doc. Curr.": 75.5,
         "Reference": "CM-1", "Clearing Date": datetime(2026, 11, 10)},  # credit memo
        {"Document Number": "1500000001", "Document Type": "KZ", "Amount in Doc. Curr.": 500.0},
        {"Document Number": "5500000003", "Company Code": "9999"},
        {"Document Number": "5500000004", "Amount in Doc. Curr.": -13409.6, "Reference": ""},
        {"Document Number": "5500000005", "Amount in Doc. Curr.": -1.005},
        {"Document Number": ""},
    ])
    before = path.read_bytes()
    out = load_vendor_items(folder, RULES, COMPANIES)
    assert path.read_bytes() == before
    assert [i.document_number for i in out.items] == ["5500000001", "5500000002", "5500000004"]
    first, credit, third = out.items
    assert first.amount == D("-500.00") and first.currency == "USD"
    assert first.clearing_date is None and first.posting_date == date(2026, 10, 5)
    assert first.reference == "INV-1001" and first.document_type == "RE"
    assert credit.amount == D("75.50") and credit.clearing_date == date(2026, 11, 10)
    assert third.amount == D("-13409.60") and third.reference == ""
    (report,) = out.files
    assert (report.rows_read, report.other_companies, report.other_types) == (7, 1, 1)
    assert report.rows_kept == 3  # the two rejected rows are not counted
    assert len(report.rejected) == 2
    assert any("Amount in Doc. Curr." in r for r in report.rejected)
    assert any("document_number" in r for r in report.rejected)
    assert out.saved == date.today()
    assert out.problems == ()


def test_reference_length_is_kept_before_trimming(tmp_path):
    cut = "VCG-EMV-2025-10 "  # SAP's 16-character cut ended on a space
    write_book(tmp_path / "1391 Vendor Items 1.xlsx", [{"Reference": cut}])
    (item,) = load_vendor_items(tmp_path, RULES, COMPANIES).items
    assert item.reference == "VCG-EMV-2025-10" and item.reference_length == 16


def test_duplicate_rows_are_dropped(tmp_path):
    write_book(tmp_path / "1391 Vendor Items 1.xlsx", [{}, {}])
    out = load_vendor_items(tmp_path, RULES, COMPANIES)
    assert len(out.items) == 1 and out.files[0].duplicates_dropped == 1


def test_missing_column_is_a_problem_and_the_file_is_skipped(tmp_path):
    write_book(tmp_path / "1391 Vendor Items 1.xlsx", [{}], drop=("Reference",))
    write_book(tmp_path / "1320 Vendor Items 1.xlsx", [{"Company Code": "1320"}])
    out = load_vendor_items(tmp_path, RULES, COMPANIES)
    assert [i.company for i in out.items] == ["1320"]
    assert any("'Reference' not found" in p for p in out.problems)


def test_no_file_and_busy_file_are_not_errors(tmp_path):
    out = load_vendor_items(tmp_path, RULES, COMPANIES)
    assert out.items == () and out.files == () and out.problems == () and out.saved is None
    (tmp_path / "1391 Vendor Items 1.xlsx").write_bytes(b"")
    out = load_vendor_items(tmp_path, RULES, COMPANIES)
    assert out.items == () and any("could not be read" in p for p in out.problems)
