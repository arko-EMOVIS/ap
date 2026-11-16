"""The reminder workbook's header reader, on made-up workbooks built at test time."""

from __future__ import annotations

import shutil
from pathlib import Path

import openpyxl
import pytest
from openpyxl.worksheet.table import Table

from apagent.config import Config, OutsideSandboxError
from apagent.io.reminder_book import ReminderBookError, read_paste_headers, reminder_book_path
from apagent.remind_rules import load_remind
from apagent.review_run import reminder_headers

RULES = load_remind()
PASTE = list(RULES.workbook.fallback_headers)
AFTER = ["Days", "Missing", "Email", "Status", "PDF", "Result", "Sent On"]


def make_book(path: Path, paste=None, *, sheet="Reminders", table="tblReminders",
              top=8) -> Path:
    paste = PASTE if paste is None else paste
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = sheet
    ws.cell(row=2, column=1, value="Mode")
    names = ["Skip", *paste, *AFTER]
    for c, name in enumerate(names, start=1):
        ws.cell(row=top, column=c, value=name)
    ws.cell(row=top + 1, column=2, value="made-up row")
    last = openpyxl.utils.get_column_letter(len(names))
    ws.add_table(Table(displayName=table, ref=f"A{top}:{last}{top + 1}"))
    other = wb.create_sheet("Directory")
    other.cell(row=1, column=1, value="Name")
    wb.save(path)
    return path


def test_the_paste_columns_are_the_tables_names_after_skip_up_to_the_last_one(tmp_path):
    path = make_book(tmp_path / "Reminders.xlsx")
    assert read_paste_headers(path, RULES.workbook) == tuple(PASTE)


def test_the_order_and_names_are_the_workbooks_own(tmp_path):
    odd = ["Vendor Name", "Date Received", "Invoice #", "Ship To", "# of Follow-Up Attempts"]
    path = make_book(tmp_path / "Reminders.xlsx", odd)
    assert read_paste_headers(path, RULES.workbook) == tuple(odd)


def test_an_xlsm_file_reads_the_same(tmp_path):
    xlsx = make_book(tmp_path / "Reminders.xlsx")
    xlsm = tmp_path / "AP Reminder Emails.xlsm"
    shutil.copyfile(xlsx, xlsm)
    assert read_paste_headers(xlsm, RULES.workbook) == tuple(PASTE)


def test_the_file_is_not_changed_by_reading(tmp_path):
    path = make_book(tmp_path / "Reminders.xlsx")
    before = (path.read_bytes(), path.stat().st_mtime_ns)
    read_paste_headers(path, RULES.workbook)
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before


@pytest.mark.parametrize("kwargs", [{"sheet": "Other"}, {"table": "tblOther"}])
def test_no_such_sheet_or_table_is_an_error(tmp_path, kwargs):
    path = make_book(tmp_path / "r.xlsx", **kwargs)
    with pytest.raises(ReminderBookError):
        read_paste_headers(path, RULES.workbook)


def test_a_table_without_the_last_column_is_an_error(tmp_path):
    path = make_book(tmp_path / "r.xlsx", ["Vendor Name", "Invoice #"])
    with pytest.raises(ReminderBookError, match="Follow-Up Attempts"):
        read_paste_headers(path, RULES.workbook)


def test_missing_empty_and_broken_files_are_errors_not_crashes(tmp_path):
    with pytest.raises(ReminderBookError):
        read_paste_headers(tmp_path / "none.xlsm", RULES.workbook)
    empty = tmp_path / "empty.xlsm"
    empty.write_bytes(b"")
    with pytest.raises(ReminderBookError, match="empty"):
        read_paste_headers(empty, RULES.workbook)
    broken = tmp_path / "broken.xlsm"
    broken.write_bytes(b"not a workbook")
    with pytest.raises(ReminderBookError):
        read_paste_headers(broken, RULES.workbook)


# --- the path and the fallback ---------------------------------------------------------------


def config(tmp_path: Path) -> Config:
    return Config.model_validate({"paths": {
        "sandbox_root": tmp_path / "sandbox", "automation": "Automation", "tracker": "t.xlsx"}})


def test_the_default_path_is_under_the_sandbox_root(tmp_path):
    cfg = config(tmp_path)
    path = reminder_book_path(cfg, RULES.workbook)
    assert path.is_relative_to(cfg.sandbox_root) and path.name == "AP Reminder Emails.xlsm"


@pytest.mark.parametrize("bad", ["..\\..\\elsewhere\\book.xlsm", "../outside.xlsm"])
def test_a_path_that_climbs_out_of_the_sandbox_is_refused(tmp_path, bad):
    rules = RULES.workbook.model_copy(update={"path": bad})
    with pytest.raises(OutsideSandboxError):
        reminder_book_path(config(tmp_path), rules)


def test_an_absolute_path_outside_the_sandbox_is_refused(tmp_path):
    rules = RULES.workbook.model_copy(update={"path": str(tmp_path / "elsewhere.xlsm")})
    with pytest.raises(OutsideSandboxError):
        reminder_book_path(config(tmp_path), rules)


def test_a_missing_workbook_falls_back_and_says_so(tmp_path):
    headers, items = reminder_headers(config(tmp_path), RULES)
    assert headers == RULES.workbook.fallback_headers and len(headers) == 17
    (item,) = items
    assert item.kind == "reminder_book_unreadable" and "could not be read" in item.text


def test_a_path_outside_the_sandbox_falls_back_and_says_so(tmp_path):
    rules = RULES.model_copy(update={
        "workbook": RULES.workbook.model_copy(update={"path": "..\\outside.xlsm"})})
    headers, items = reminder_headers(config(tmp_path), rules)
    assert headers == rules.workbook.fallback_headers
    assert "outside the sandbox" in items[0].text


def test_a_readable_workbook_gives_its_header_and_no_item(tmp_path):
    cfg = config(tmp_path)
    book = reminder_book_path(cfg, RULES.workbook)
    book.parent.mkdir(parents=True)
    odd = ["Vendor Name", "Invoice #", "# of Follow-Up Attempts"]
    make_book(book.with_suffix(".xlsx"), odd)
    book.with_suffix(".xlsx").rename(book)
    headers, items = reminder_headers(cfg, RULES)
    assert headers == tuple(odd)
    assert [i.kind for i in items] == ["reminder_book_layout_differs"]
    assert "follows the workbook" in items[0].text


def test_the_usual_layout_gives_no_item(tmp_path):
    cfg = config(tmp_path)
    book = reminder_book_path(cfg, RULES.workbook)
    book.parent.mkdir(parents=True)
    make_book(book.with_suffix(".xlsx"))
    book.with_suffix(".xlsx").rename(book)
    headers, items = reminder_headers(cfg, RULES)
    assert headers == tuple(PASTE) and items == []


def test_a_first_column_that_is_not_skip_is_refused(tmp_path):
    path = make_book(tmp_path / "r.xlsx", PASTE)
    wb = openpyxl.load_workbook(path)
    wb["Reminders"].cell(row=8, column=1, value="Vendor Name")
    wb.save(path)
    with pytest.raises(ReminderBookError, match="Skip"):
        read_paste_headers(path, RULES.workbook)


def test_a_skip_header_is_matched_ignoring_case_and_spaces(tmp_path):
    path = make_book(tmp_path / "r.xlsx", PASTE)
    wb = openpyxl.load_workbook(path)
    wb["Reminders"].cell(row=8, column=1, value="  SKIP ")
    wb.save(path)
    assert read_paste_headers(path, RULES.workbook) == tuple(PASTE)


def test_any_error_while_reading_is_a_reminder_book_error(tmp_path, monkeypatch):
    path = make_book(tmp_path / "r.xlsx")

    def boom(*a, **k):
        raise RuntimeError("odd")

    monkeypatch.setattr(openpyxl, "load_workbook", boom)
    with pytest.raises(ReminderBookError):
        read_paste_headers(path, RULES.workbook)
