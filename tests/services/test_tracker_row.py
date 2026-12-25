"""New Invoices: the row that is copied for the tracker."""

from __future__ import annotations

import csv
import io
import zipfile

import openpyxl
import pytest
from openpyxl.worksheet.table import Table, TableFormula

from ap.demo.tracker import FORMULAS, HEADERS
from ap.errors import APError
from ap.new_invoices import Known
from ap.tracker_row import check_columns, excel_changes, make_row, read_columns

UP_TO_PAID_BY = HEADERS[: HEADERS.index("Paid By") + 1]


def tracker_file(path, names=HEADERS, formulas=FORMULAS):
    wb = openpyxl.Workbook()
    wb.active.append(list(names))
    wb.active.append([None] * len(names))
    end = openpyxl.utils.get_column_letter(len(names))
    table = Table(displayName="Invoices", ref=f"A1:{end}2")
    table._initialise_columns()
    for column, name in zip(table.tableColumns, names, strict=True):
        column.name = name
        if name in formulas:
            column.calculatedColumnFormula = TableFormula(attr_text="1+1")
    wb.active.add_table(table)
    wb.save(path)
    return path


def earlier(**kw):
    return {
        "Company": "1391 - US", "Vendor ID": 900001, "Vendor Name": "Halden Fiber",
        "Invoice #": "A", "Amount": 1, "PR/PO": "N/A", "GL": 640100, "WBS/Cost Center": "39110001",
        "Requestor": "Priya Nair", "Recorder": "Dana Whitlock", "Passthrough": "No",
        "_cc": "1391", "_ours": True, "_row": 3, "_status": "", **kw,
    }  # fmt: skip


def known(*rows):
    return Known(list(rows or [earlier()]), {}, {})


VALUES = {
    "company": "1391 - US", "vendor": "Halden Fiber", "vendor_id": "900001", "number": "HF-7",
    "invoice_date": "2026-12-01", "received": "2026-12-02", "currency": "USD", "amount": 1234.5,
    "tax": None, "gst": "", "qst": None, "prpo": "4599000001", "requestor": "Priya Nair",
    "description": "Splicing",
}  # fmt: skip


def row(values=None, some=None, names=HEADERS, formulas=FORMULAS):
    got = make_row({**VALUES, **(values or {})}, some or known(), check_columns(names, formulas))
    parsed = next(csv.reader(io.StringIO(got.text), delimiter="\t"))
    names = names[names.index("Date Received"): names.index("Paid By") + 1]
    assert len(parsed) == len(names)
    return got, dict(zip(names, parsed, strict=True))


# -- which columns ---------------------------------------------------------------------------------
def test_columns_come_from_the_table_and_stop_before_the_formulas(tmp_path):
    names = read_columns(tracker_file(tmp_path / "t.xlsx")).names
    assert names == UP_TO_PAID_BY and not set(names) & set(FORMULAS)


def test_an_added_or_moved_column_does_no_harm(tmp_path):
    names = [*HEADERS[:7], "New\nOne", *reversed(HEADERS[7:10]), *HEADERS[10:]]
    got = read_columns(tracker_file(tmp_path / "t.xlsx", names)).names
    assert got[7:11] == ["New One", "QST", "GST", "Tax"]
    _, cells = row({"gst": 5.0}, names=got + list(FORMULAS))
    assert cells["GST"] == "5.00" and cells["New One"] == ""


def test_a_formula_before_paid_by_stops_the_copy_and_is_named(tmp_path):
    path = tracker_file(tmp_path / "t.xlsx", formulas=("GR", *FORMULAS))
    with pytest.raises(APError, match="The column GR of the tracker is a formula"):
        read_columns(path)


@pytest.mark.parametrize(
    ("names", "said"),
    [
        ([n for n in HEADERS if n != "Paid By"], "no column named Paid By"),
        ([*HEADERS[:5], "Vendor Name", *HEADERS[5:]], "two columns named Vendor Name"),
        (["Paid By", *(n for n in HEADERS if n != "Paid By")], "is before Date Received"),
    ],
)
def test_columns_that_cannot_be_trusted(names, said):
    with pytest.raises(APError, match=said):
        check_columns(names, FORMULAS)


def test_a_value_without_its_column_stops_the_copy():
    names = [n for n in HEADERS if n != "Requestor"]
    with pytest.raises(APError, match="no column named Requestor"):
        row(names=names)


def test_no_table_or_no_workbook(tmp_path):
    openpyxl.Workbook().save(tmp_path / "plain.xlsx")
    (tmp_path / "bad.xlsx").write_bytes(b"not a workbook")
    for name in ("plain.xlsx", "bad.xlsx", "none.xlsx"):
        with pytest.raises(APError) as why:
            read_columns(tmp_path / name)
        assert why.value.code == "no_table"


def test_a_table_of_something_else_is_passed_over(tmp_path):
    path = tracker_file(tmp_path / "t.xlsx")
    with zipfile.ZipFile(path, "a") as book:
        book.writestr("xl/tables/table0.xml", b"<table/>")
    assert read_columns(path).names == UP_TO_PAID_BY


# -- the values ------------------------------------------------------------------------------------
def test_the_row():
    got, cells = row()
    assert {k: v for k, v in cells.items() if v} == {
        "Date Received": "12/02/2026", "Company": "1391 - US", "Vendor ID": "900001",
        "Vendor Name": "Halden Fiber", "Invoice #": "HF-7", "Invoice Date": "12/01/2026",
        "Currency": "USD", "Amount": "1234.50", "Description": "Splicing",
        "Requestor": "Priya Nair", "PR/PO": "4599000001", "GR": "No", "Recorder": "Dana Whitlock",
        "Passthrough": "No",
    }  # fmt: skip
    assert got.number == "" and got.notes == []
    assert [c.heading for c in got.cells] == [n for n in UP_TO_PAID_BY if cells[n]]


@pytest.mark.parametrize(
    ("prpo", "cell", "gr", "gl"),
    [("No", "No", "No", ""), ("N/A", "N/A", "N/A", "640100"), ("n/a", "N/A", "N/A", "640100"),
     ("", "", "No", ""), (None, "", "No", ""), ("PR 2099000001", "PR 2099000001", "No", "")],
)  # fmt: skip
def test_pr_po_and_gr(prpo, cell, gr, gl):
    got, cells = row({"prpo": prpo})
    assert (cells["PR/PO"], cells["GR"], cells["GL"]) == (cell, gr, gl)
    assert cells["WBS/Cost Center"] == ("39110001" if gl else "")
    assert {c.heading for c in got.cells if c.note} == (
        {"GL", "WBS/Cost Center"} if gl else set()
    )


def test_the_coding_stays_empty_when_earlier_invoices_differ():
    some = known(earlier(), earlier(GL=640200), earlier(_cc="1279", Company="1279 - Tech US"))
    _, cells = row({"prpo": "N/A"}, some)
    assert cells["GL"] == "" and cells["WBS/Cost Center"] == "39110001"


def test_passthrough_is_not_said_when_the_vendor_had_one():
    some = known(earlier(Passthrough="Yes"), earlier())
    got, cells = row(some=some)
    assert cells["Passthrough"] == "" and "passthrough" in got.notes[0]
    _, cells = row({"company": "1279 - Tech US"}, some)  # only 1391 has them
    assert cells["Passthrough"] == "No"


def test_the_recorder_is_the_one_of_the_newest_rows():
    some = known(*[earlier(Recorder="Before Me")] * 40, *[earlier()] * 20, earlier(Recorder=""),
                 earlier(Recorder="Somebody Else"))  # fmt: skip
    assert row(some=some)[1]["Recorder"] == "Dana Whitlock"
    assert row(some=known(earlier(Recorder="")))[1]["Recorder"] == ""


def test_nothing_in_a_value_makes_another_cell_a_line_or_a_formula():
    got, cells = row({"vendor": 'A\tB\n"C"', "description": '"=1+1"', "requestor": "@now",
                      "vendor_id": "-5", "number": "=HYPERLINK(1)", "amount": -85.5})  # fmt: skip
    assert "\n" not in got.text and got.text.count("\t") == len(UP_TO_PAID_BY) - 1
    assert cells["Vendor Name"] == 'A B "C"' and cells["Description"] == '"=1+1"'
    assert cells["Requestor"] == "'@now" and cells["Vendor ID"] == "'-5"
    assert cells["Invoice #"] == "" and got.number == "=HYPERLINK(1)"
    assert cells["Amount"] == "-85.50"


@pytest.mark.parametrize(
    "text",
    "10-2026 0042 1-2 12/1 3-15 2026-12 12-2026 1.50 1,234 12E5 1E10 5% $5 (5) DEC-26 26-DEC Mar5 "
    "March-2026 1:30 2:30PM 1-2-26 12/1/2026 TRUE =A1 +5 -5 @a 'x 1234567890123456 0 5.0 .5 "
    "2026/12/1".split(),
)
def test_numbers_excel_would_change(text):
    if text == "0":
        assert not excel_changes(text)
    else:
        assert excel_changes(text), text
        assert row({"number": text})[0].number == text
        assert row({"number": text})[1]["Invoice #"] == ""


@pytest.mark.parametrize(
    "text",
    "HF-7 77120 123456789012345 INV0042 10-2026-A 2026-0117 45-123 1391-55 A1 MARS-7 7-7-7-7 "
    "99-88 13-13 E12".split(),
)
def test_numbers_excel_leaves_alone(text):
    assert not excel_changes(text)
    assert row({"number": text})[1]["Invoice #"] == text
