from __future__ import annotations

import io
import os
import zipfile
from datetime import date, datetime

import openpyxl
import pytest
from openpyxl.styles import PatternFill

from ap import export
from ap.errors import APError
from ap.export import VIEWS, build, clean_name, make_export, save, saved_before
from ap.model import (
    Change,
    FileIssue,
    Mark,
    PurchaseOrder,
    PurchaseRequest,
    RunInfo,
    Share,
    SharedInvoice,
    ShareLine,
    Snapshot,
)

from .conftest import KEY, TODAY
from .test_metrics import inv

NOW = datetime(2026, 12, 22, 9, 5)
EVIL = "=HYPERLINK(\"http://x\",\"y\")"


@pytest.fixture
def snap() -> Snapshot:
    i = inv(
        77120, "waiting_gr", -1200.5, "CAD", vendor=EVIL, notes="-5+3\x07", requestor="@me",
        invoice_date=date(2026, 12, 1), days=20, waiting_on="+Elena",
    )  # fmt: skip
    change = dict(
        invoice_id=i.id, field="GR", column="O", row=5, now="No", to="Yes", title="t", why="w",
        next="n", sure=True, confidence="High",
    )  # fmt: skip
    po = PurchaseOrder(
        number="4599000001", company="1391", vendor="V", vendor_id="1", status="Approved",
        usable=True, currency="USD", text="", owner="Priya Nair", value=10, received=5,
        invoiced=1, open_gr=4, left=9, left_after=-3, lane="short",
    )  # fmt: skip
    pr = PurchaseRequest(
        number="2099000001", company="1391", vendor="V", status="Approved", approved=True,
        to_convert=True, currency="EUR", text="", owner="", value=7,
    )  # fmt: skip
    share = Share(
        key="k", person="Priya Nair", group="g", pos=["1", "2"], billed=9, existing_gr=4,
        to_post=5, room=1, grs=[], lines=[ShareLine(item="line", amount=9, page=2)],
    )  # fmt: skip
    from ap.metrics import make_metrics

    issue = FileIssue(
        key="f", invoice_id=i.id, kind="move", severity="high", title="Wrong Folder", found="a",
        correct="b", what_to_do="Move it",
    )  # fmt: skip
    paid = inv(1, "paid")
    return Snapshot(
        run=RunInfo(today=TODAY, refreshed_at=NOW),
        invoices=[i, paid],
        changes=[Change(key=KEY, **change), Change(key="b", **change)],
        pos=[po], prs=[pr], files=[issue],
        shared=[SharedInvoice(invoice_id=i.id, currency="USD", total=9, shares=[share])],
        metrics=make_metrics([i, paid], TODAY, [{"day": "2026-12-22", "open": 1}]),
        marks={KEY: Mark(status="wrong", note="=1+1", at=NOW)},
    )  # fmt: skip


def made(snap, view, ids=None) -> bytes:
    return build(make_export(snap, view, ids).sheets)


def opened(data: bytes):
    return openpyxl.load_workbook(io.BytesIO(data))


@pytest.mark.parametrize("view", list(VIEWS))
def test_every_view(snap, view):
    data = made(snap, view)
    tables = set()
    for ws in opened(data):
        assert ws.freeze_panes == "A2" and len(ws.tables) == 1
        table = next(iter(ws.tables.values()))
        tables.add(table.displayName)
        assert table.ref.startswith("A1:") and table.tableStyleInfo.showRowStripes
        heads = [c.value for c in ws[1]]
        assert all(heads) and len(set(heads)) == len(heads)
        assert ws["A1"].fill.fgColor.rgb == "00000000" and ws["A1"].font.color.rgb == "00FFFFFF"
        for row in ws.iter_rows():
            assert all(c.data_type != "f" for c in row)
    assert len(tables) == len(opened(data).sheetnames)


def test_all_screens_in_one_workbook(snap):
    book = opened(made(snap, "all"))
    assert book.sheetnames == [
        "Today", "Purchase Orders", "Purchase Requests", "Files", "Shared Invoices", "Lines",
        "Open Invoices",
    ]  # fmt: skip


def test_text_stays_text_and_numbers_are_numbers(snap):
    ws = opened(made(snap, "invoices")).active
    assert ws.max_row == 2  # the paid one only when asked for
    row = {h.value: c for h, c in zip(ws[1], ws[2], strict=True)}
    assert row["Vendor"].value == EVIL and row["Vendor"].data_type == "s"
    assert row["Vendor"].quotePrefix and row["Notes"].value == "-5+3"
    assert row["Amount"].value == -1200.5 and row["Amount"].number_format.startswith('"CAD$"')
    assert row["Invoice Date"].value == datetime(2026, 12, 1) and row["Days"].value == 20
    assert row["Invoice Date"].number_format == "mm-dd-yy"


def test_ids_choose_and_order(snap):
    ws = opened(made(snap, "invoices", ["1|1", "77120|1", "gone|1"])).active
    assert [ws.cell(r, 5).value for r in (2, 3)] == ["1", "77120"]
    ws = opened(made(snap, "today", [KEY])).active
    assert ws.max_row == 2 and [c.value for c in ws[2]][-2:] == ["Dismissed", "=1+1"]
    ws = opened(made(snap, "today", [])).active
    assert ws.max_row == 1 and ws.tables  # nothing on the list: an empty table


def test_no_such_view(snap):
    with pytest.raises(APError):
        make_export(snap, "payroll", None)


@pytest.mark.parametrize(
    ("typed", "kept"),
    [
        ("Open Invoices", "Open Invoices.xlsx"),
        ("  Q4.XLSX ", "Q4.xlsx"),
        ("a<b>:c|d?*", "a-b--c-d--.xlsx"),
        ("..\\..\\2026/x", "-..-2026-x.xlsx"),
        ("~$lock. . .", "lock.xlsx"),
        ("tab\there\x00", "tabhere.xlsx"),
        ("x" * 300, "x" * 120 + ".xlsx"),
    ],
)
def test_the_name_is_made_safe(typed, kept):
    assert clean_name(typed) == kept


@pytest.mark.parametrize("typed", ["", "  ", "...", ".xlsx", "///", "CON", "nul.old", "Com1.xlsx"])
def test_a_name_windows_does_not_take(typed):
    with pytest.raises(APError):
        clean_name(typed)


def refusal(path) -> str:
    with pytest.raises(APError) as no:
        saved_before(path)
    return no.value.code


def test_only_an_untouched_export_is_replaced(snap, tmp_path):
    path = tmp_path / "Today.xlsx"
    data = made(snap, "today")
    assert saved_before(path) is None
    save(path, data)
    assert saved_before(path) is not None and path.read_bytes() == data

    # OneDrive adds parts of its own when it syncs a workbook: still untouched
    with zipfile.ZipFile(path, "a") as parts:
        parts.writestr("customXml/item1.xml", "<x/>")
    assert saved_before(path) is not None
    save(path, data)
    # a colored row, nothing typed: a person's work too
    book = openpyxl.load_workbook(path)
    book.active["A2"].fill = PatternFill("solid", start_color="FFFF00")
    book.save(path)
    assert refusal(path) == "changed"
    # something typed into it: kept
    book.active["M2"] = "call them"
    book.save(path)
    assert refusal(path) == "changed"
    with pytest.raises(APError):
        save(path, data)
    assert openpyxl.load_workbook(path).active["M2"].value == "call them"
    assert [p.name for p in tmp_path.iterdir()] == ["Today.xlsx"]


def test_another_workbook_is_never_replaced(snap, tmp_path):
    theirs = tmp_path / "Theirs.xlsx"
    openpyxl.Workbook().save(theirs)
    junk = tmp_path / "Junk.xlsx"
    junk.write_bytes(b"not a workbook")
    (tmp_path / "Folder.xlsx").mkdir()
    for path in (theirs, junk, tmp_path / "Folder.xlsx"):
        assert refusal(path) == "not_ours"
    before = theirs.read_bytes()
    with pytest.raises(APError):
        save(theirs, made(snap, "today"))
    assert theirs.read_bytes() == before
    for name in ("2026 Accounts Payable.xlsx", "AP Matching.xlsx"):
        assert refusal(tmp_path / name) == "not_allowed"
    assert not list(tmp_path.glob("*.tmp"))


def test_a_file_open_in_excel_stays_as_it_was(snap, tmp_path, monkeypatch):
    path = tmp_path / "Today.xlsx"
    save(path, made(snap, "today"))
    before = path.read_bytes()

    def held(src, dst):
        raise PermissionError(13, "in use")

    monkeypatch.setattr(os, "replace", held)
    with pytest.raises(APError, match="Close it in Excel"):
        save(path, made(snap, "today", [KEY]), sleep=lambda s: None)
    assert path.read_bytes() == before
    assert [p.name for p in tmp_path.iterdir()] == ["Today.xlsx"]


def test_a_folder_that_cannot_be_reached_says_so(snap, tmp_path):
    with pytest.raises(APError, match="could not save there"):
        save(tmp_path / "gone" / "Today.xlsx", made(snap, "today"))


def test_a_file_saved_during_the_check_is_kept(snap, tmp_path, monkeypatch):
    path = tmp_path / "Today.xlsx"
    save(path, made(snap, "today"))
    real = export.digest

    def slow(data):
        found = real(data)
        path.write_bytes(b"theirs")
        os.utime(path, (1, 1))
        return found

    monkeypatch.setattr(export, "digest", slow)
    with pytest.raises(APError):
        save(path, made(snap, "today"), sleep=lambda s: None)
    assert path.read_bytes() == b"theirs"
