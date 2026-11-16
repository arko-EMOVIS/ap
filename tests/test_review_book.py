"""Writing the review workbook to .xlsx and reading it back. Made-up data only."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal as D
from pathlib import Path

import openpyxl
import pytest

from apagent.io.review_book import (
    ReviewFileExistsError,
    ReviewFolderMissingError,
    run_file_name,
    write_review,
)
from apagent.review_sheet import Column, ReviewBook, Sheet
from review_fixtures import PO1, RULES, book, item, po

WHEN = datetime(2026, 11, 16, 9, 30)
FORMATS = RULES.formats


def snapshot(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def small(rows, columns=None):
    cols = columns or (Column(header="Vendor Name"),)
    return ReviewBook(sheets=(Sheet(name="New Rows", columns=tuple(cols), rows=tuple(rows)),))


def read_back(path: Path):
    wb = openpyxl.load_workbook(path)
    return wb


def test_file_name_has_the_run_date_and_time():
    assert run_file_name(Path("AP Review.xlsx"), WHEN) == "AP Review 2026-11-16 0930.xlsx"


def test_writes_a_new_file_next_to_the_configured_path(tmp_path):
    path = write_review(small([("x",)]), FORMATS, tmp_path / "AP Review.xlsx", WHEN)
    assert path == tmp_path / "AP Review 2026-11-16 0930.xlsx"
    assert [p.name for p in tmp_path.iterdir()] == [path.name]


def test_refuses_to_overwrite_and_leaves_the_file_alone(tmp_path):
    configured = tmp_path / "AP Review.xlsx"
    first = write_review(small([("one",)]), FORMATS, configured, WHEN)
    before = first.read_bytes()
    with pytest.raises(ReviewFileExistsError):
        write_review(small([("two",)]), FORMATS, configured, WHEN)
    assert first.read_bytes() == before
    assert len(list(tmp_path.iterdir())) == 1
    # a later minute is a new file
    write_review(small([("two",)]), FORMATS, configured, datetime(2026, 11, 16, 9, 31))
    assert len(list(tmp_path.iterdir())) == 2


def test_writes_nothing_outside_the_folder_it_was_given(tmp_path):
    outer = tmp_path / "outer"
    inner = outer / "inner"
    inner.mkdir(parents=True)
    (outer / "keep.txt").write_text("keep")
    (tmp_path / "sibling").mkdir()
    (tmp_path / "sibling" / "other.txt").write_text("other")
    before = snapshot(tmp_path)
    path = write_review(small([("x",)]), FORMATS, inner / "AP Review.xlsx", WHEN)
    after = snapshot(tmp_path)
    assert set(after) - set(before) == {path.relative_to(tmp_path).as_posix()}
    assert all(after[k] == v for k, v in before.items())
    assert path.parent == inner


def test_a_missing_folder_is_not_made(tmp_path):
    with pytest.raises(ReviewFolderMissingError):
        write_review(small([("x",)]), FORMATS, tmp_path / "nope" / "AP Review.xlsx", WHEN)
    assert not (tmp_path / "nope").exists()


def test_a_name_with_folders_in_it_cannot_leave_the_folder(tmp_path):
    inner = tmp_path / "inner"
    inner.mkdir()
    path = write_review(small([("x",)]), FORMATS, inner / ".." / "AP Review.xlsx", WHEN)
    assert path.resolve().parent == tmp_path.resolve()  # the configured folder, as given


@pytest.mark.parametrize("text", [
    "=1+1", "=HYPERLINK(\"http://x\",\"y\")", "+5", "-5", "@SUM(A1)", "two\nlines", "  lead",
    "000123", "123456789012345678", "1E5",
])
def test_text_comes_back_as_the_same_plain_text(tmp_path, text):
    path = write_review(small([(text,)]), FORMATS, tmp_path / "AP Review.xlsx", WHEN)
    ws = read_back(path)["New Rows"]
    cell = ws["A2"]
    assert cell.value == text and cell.data_type == "s"


def test_real_review_book_round_trips(tmp_path):
    b = book([item(vendor="=cmd|' /C calc'!A0", description="Line one\nLine two",
                   amount=D("1234.50"))], [po(delivered="1000.00")])
    path = write_review(b, FORMATS, tmp_path / "AP Review.xlsx", WHEN)
    wb = read_back(path)
    assert wb.sheetnames == [s.name for s in b.sheets]
    for sheet in b.sheets:
        ws = wb[sheet.name]
        heads = [c.value for c in ws[1]]
        assert heads == [c.header for c in sheet.columns]
        for r, row in enumerate(sheet.rows, start=2):
            for c, value in enumerate(row, start=1):
                got = ws.cell(row=r, column=c).value
                if value is None:
                    assert got is None
                elif sheet.columns[c - 1].kind == "id" and str(value).isdigit() and (
                    not str(value).startswith("0")
                ):
                    assert got == int(value)  # the tracker holds these as numbers
                elif isinstance(value, D):
                    assert D(str(got)) == value
                elif isinstance(value, date):
                    assert got.date() == value
                else:
                    assert got == value
    ws = wb["New Rows"]
    heads = [c.value for c in ws[1]]
    assert ws.cell(row=2, column=heads.index("Vendor Name") + 1).data_type == "s"


def test_formats_header_filter_and_widths(tmp_path):
    cols = (Column(header="Invoice Date", kind="date"), Column(header="Amount", kind="money"),
            Column(header="GR Variance", kind="money", gray=True),
            Column(header="Description", kind="text", wide=True),
            Column(header="Pct", kind="percent"), Column(header="Row", kind="int"))
    rows = [(date(2026, 11, 2), D("-1234.5"), D("-0.20"), "a\nb", D("1.25"), 7),
            (None, D("5"), None, None, None, None)]
    path = write_review(small(rows, cols), FORMATS, tmp_path / "AP Review.xlsx", WHEN)
    ws = read_back(path)["New Rows"]
    assert ws["A1"].font.bold and ws.freeze_panes == "A2" and ws.auto_filter.ref == "A1:F3"
    assert ws["A2"].number_format == "m/d/yyyy"
    assert ws["B2"].number_format == "#,##0.00;(#,##0.00)" and ws["B2"].value == -1234.5
    assert ws["C2"].fill.start_color.rgb.endswith("D9D9D9")
    assert ws["C3"].fill.fill_type is None  # gray only when filled
    assert ws["D2"].alignment.wrap_text
    assert ws["E2"].number_format == '0.00"%"' and ws["F2"].number_format == "0"
    assert ws.column_dimensions["D"].width > ws.column_dimensions["A"].width


def test_leading_zero_ids_survive_in_a_real_book(tmp_path):
    it = item(supplier_id="000123", number="00045", printed_pos=(PO1,))
    b = book([it], [po(supplier_id="000123")])
    path = write_review(b, FORMATS, tmp_path / "AP Review.xlsx", WHEN)
    ws = read_back(path)["New Rows"]
    heads = [c.value for c in ws[1]]
    assert ws.cell(row=2, column=heads.index("Vendor ID") + 1).value == "000123"
    assert ws.cell(row=2, column=heads.index("Invoice #") + 1).value == "00045"
    assert ws.cell(row=2, column=heads.index("PR/PO") + 1).value == int(PO1)


def test_control_characters_are_dropped_not_fatal(tmp_path):
    path = write_review(small([("a\x00b\x07c",)]), FORMATS, tmp_path / "AP Review.xlsx", WHEN)
    assert read_back(path)["New Rows"]["A2"].value == "abc"


def test_a_row_of_the_wrong_length_is_refused_and_writes_nothing(tmp_path):
    with pytest.raises(ValueError):
        write_review(small([("a", "b")]), FORMATS, tmp_path / "AP Review.xlsx", WHEN)
    assert list(tmp_path.iterdir()) == []


def test_a_sheet_note_is_written_under_the_header(tmp_path):
    book_ = ReviewBook(sheets=(Sheet(name="Chase List", columns=(Column(header="A"),), rows=(),
                                     note="built later"),))
    path = write_review(book_, FORMATS, tmp_path / "AP Review.xlsx", WHEN)
    ws = read_back(path)["Chase List"]
    assert ws["A1"].value == "A" and ws["A2"].value == "built later"


def test_empty_cells_have_no_number_format_and_ids_are_numbers_when_plain(tmp_path):
    cols = (Column(header="Vendor ID", kind="id"), Column(header="Invoice #"),
            Column(header="PR/PO", kind="id"), Column(header="Old", kind="text"))
    rows = [("100200", "100200", "4500000001", D("-0.2")),
            ("000123", "007", "4500000001 / 4500000002", None),
            (None, None, "No", None)]
    path = write_review(small(rows, cols), FORMATS, tmp_path / "AP Review.xlsx", WHEN)
    ws = read_back(path)["New Rows"]
    assert ws["A2"].value == 100200 and ws["A2"].data_type == "n"
    assert ws["B2"].value == "100200" and ws["B2"].data_type == "s"  # Invoice # stays text
    assert ws["C2"].value == 4500000001
    assert ws["A3"].value == "000123" and ws["C3"].value == "4500000001 / 4500000002"
    assert ws["C4"].value == "No"
    assert ws["A4"].number_format == "General" and ws["B4"].number_format == "General"
    assert ws["D2"].number_format == "#,##0.00;(#,##0.00)" and ws["D2"].value == -0.2
