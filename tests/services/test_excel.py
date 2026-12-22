"""Go to Cell, on a stand-in for Excel that breaks on anything but looking and selecting."""

from __future__ import annotations

import re
from contextlib import contextmanager
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from ap import excel
from ap.errors import APError
from ap.excel import ExcelBusy, Target, cell_text, go_to_cell, is_tracker
from ap.model import Invoice

FOLDER = Path("/home/someone/Made Up/Finance NA - General/1391 - US, Inc/Accounts Payable")
TRACKER = FOLDER / "2026 Accounts Payable.xlsx"
WEB = (
    "https://madeup.sharepoint.com/sites/Finance/Shared%20Documents/General/"
    "1391%20-%20US,%20Inc/Accounts%20Payable/2026%20Accounts%20Payable.xlsx"
)
HEAD = ["Date Received", "Vendor ID", "Vendor Name", "Invoice #", "PR/PO", "GR", "File Name"]
ROWS = [
    [46000.0, 900001.0, "Halden Fiber", 77120.0, 4599000001.0, "No", "a"],
    [46000.0, 900002.0, "Orchard Staffing", "0077", "N/A", "Yes", "b"],
    [46000.0, 900003.0, "Tessera Print", 77120.0, "N/A", "Yes", "c"],
    [46000.0, None, "Dana Whitlock", "EXP-1", "N/A", "N/A", "d"],
    [46000.0, 900004.0, "Nimbus  Cloud ", 5.0, "N/A", "Yes", "e"],
    [46000.0, 900004.0, "Nimbus Cloud", "5", "N/A", "Yes", "f"],
]


class Look:
    """An Excel object: reading what it has is fine, everything else is a failed test."""

    def __init__(self, **values):
        object.__setattr__(self, "_values", values)

    def __getattr__(self, name):
        if name in self._values:
            return self._values[name]
        raise AssertionError(f"Go to Cell touched {name}")

    def __setattr__(self, name, value):
        raise AssertionError(f"Go to Cell wrote {name}")


class Book:
    """One open workbook and the Excel it is in."""

    def __init__(self, full=WEB, rows=ROWS, head=HEAD, hidden=(), title=True, read_only=False):
        self.rows = ([["AP Invoices"] + [None] * (len(head) - 1)] if title else []) + [head, *rows]
        self.selected: list[str] = []
        self.busy = 0  # how many calls Excel turns away first
        self.calls = 0
        self.hidden = hidden
        width = len(head)
        used = Look(
            Row=1, Column=1, Rows=Look(Count=len(self.rows)), Columns=Look(Count=width)
        )
        sheet = Look(Name="AP Invoices", UsedRange=used, Range=self.range)
        other = Look(Name="AWS PO Tracker")
        self.app = Look(Goto=self.goto)
        sheets = Look(Count=2, Item=lambda i: [other, sheet][i - 1])
        self.com = Look(
            FullName=full, ReadOnly=read_only, Worksheets=sheets, Application=self.app
        )

    def ask(self):
        self.calls += 1
        if self.busy:
            self.busy -= 1
            raise ExcelBusy

    def range(self, address):
        self.ask()
        m = re.fullmatch(r"([A-Z]+)(\d+)(?::([A-Z]+)(\d+))?", address)
        c1, r1 = excel_col(m[1]), int(m[2])
        c2, r2 = (excel_col(m[3]), int(m[4])) if m[3] else (c1, r1)

        def at(r, c):
            row = self.rows[r - 1] if r <= len(self.rows) else []
            return row[c - 1] if c <= len(row) else None

        block = tuple(tuple(at(r, c) for c in range(c1, c2 + 1)) for r in range(r1, r2 + 1))
        value = block if len(block) > 1 or len(block[0]) > 1 else block[0][0]
        return Look(
            Value=value,
            address=address,
            EntireRow=Look(Hidden=r1 in self.hidden),
            EntireColumn=Look(Hidden=m[1] in self.hidden),
        )

    def goto(self, cell, scroll):
        self.ask()
        self.selected.append(cell.address)


def excel_col(letters):
    n = 0
    for ch in letters:
        n = n * 26 + ord(ch) - 64
    return n


class Door:
    def __init__(self, *books, protected=(), front=True, unsure=False):
        self.books, self._protected, self.front = books, list(protected), front
        self.unsure = unsure
        self.in_front = []

    @contextmanager
    def session(self):
        yield

    def workbooks(self):
        return [b.com for b in self.books]

    def protected(self):
        return self._protected

    def to_front(self, workbook):
        self.in_front.append(workbook)
        return self.front


def invoice(number="77120", vendor_id="900001", vendor="Halden Fiber") -> Invoice:
    return Invoice(
        id=f"{number}|{vendor_id}", row=99, company="1391", vendor_id=vendor_id, vendor=vendor,
        number=number, invoice_date=None, received=None, currency="USD", amount=1, net=1,
        requestor="", description="", prpo="", gr="", stage="ready",
    )  # fmt: skip


def go(door, inv=None, field="GR", **kw):
    clock = [0.0]

    def sleep(s):
        clock[0] += s

    return go_to_cell(
        door, kw.pop("target", Target(TRACKER)), inv or invoice(), field,
        sleep=sleep, clock=lambda: clock[0],
    )  # fmt: skip


def code(*args, **kw) -> tuple[str, str]:
    with pytest.raises(APError) as e:
        go(*args, **kw)
    return e.value.code, e.value.message


def test_the_cell_is_selected():
    book = Book()
    door = Door(Book(full=str(FOLDER / "Other.xlsx")), book)
    got = go(door)
    assert got == {
        "ok": True, "cell": "F3", "hidden": False, "message": "Cell F3 is selected.",
    }  # fmt: skip
    assert book.selected == ["F3"] and door.in_front == [book.com]
    assert book.calls <= 8  # blocks, not cell by cell
    assert go(door, field="PR/PO")["cell"] == "E3"
    assert go(door, field="FILE")["cell"] == "G3" and go(door, field="GRREQ")["cell"] == "F3"


def test_the_row_is_found_after_a_sort_and_moved_columns():
    head = ["GR", "Invoice #", "PR/PO", "Vendor Name", "Vendor ID"]
    rows = [["No", r[3], r[4], r[2], r[1]] for r in reversed(ROWS)]
    book = Book(head=head, rows=rows, title=False)
    assert go(Door(book))["cell"] == "A7"


def test_same_number_from_another_vendor():
    book = Book()
    assert go(Door(book), invoice("77120", "900003", "Tessera Print"))["cell"] == "F5"
    got = code(Door(book), invoice("77120", "900009", "Quill & Marrow LLP"))
    assert got[0] == "row_not_found" and "another vendor" in got[1]
    # the vendor ID fits and the name does not: not sure enough
    assert code(Door(book), invoice("77120", "900001", "Tessera Print"))[0] == "row_not_found"
    assert book.selected == ["F5"]


def test_numbers_stored_as_text_and_text_as_numbers():
    assert go(Door(Book()), invoice("0077", "900002", "Orchard Staffing"))["cell"] == "F4"
    assert code(Door(Book()), invoice("77", "900002", "Orchard Staffing"))[0] == "row_not_found"
    assert go(Door(Book()), invoice("EXP-1", "", "Dana Whitlock"))["cell"] == "F6"


def test_twice_in_the_tracker_selects_nothing():
    book = Book()
    got = code(Door(book), invoice("5", "900004", "Nimbus Cloud"))
    assert got[0] == "not_unique" and "rows 7, 8" in got[1] and book.selected == []


def test_a_filter_that_hides_the_row_is_said_and_left():
    got = go(Door(Book(hidden=(3,))))
    assert got["hidden"] and "a filter hides row 3" in got["message"]
    assert go(Door(Book(hidden=("F",))))["message"].endswith("its column is hidden.")


def test_busy_for_a_moment_and_for_long():
    book = Book()
    book.busy = 4
    assert go(Door(book))["cell"] == "F3"
    book.busy = 10_000
    assert code(Door(book)) == ("excel_busy", excel.BUSY)
    # an Excel that did not answer may be the one with the tracker
    assert code(Door(unsure=True)) == ("excel_busy", excel.BUSY)
    assert go(Door(Book(), unsure=True))["ok"]


def test_not_open():
    assert code(Door()) == ("tracker_not_open", excel.NOT_OPEN)
    got = code(Door(protected=["2026 Accounts Payable.xlsx"]))
    assert got == ("tracker_not_open", excel.PROTECTED)
    copy = Book(full="/home/someone/Downloads/2026 Accounts Payable.xlsx")
    got = code(Door(copy))
    assert got[0] == "tracker_not_open" and "A copy" in got[1] and copy.selected == []


def test_the_writable_one_of_two():
    ours, theirs = Book(), Book(read_only=True)
    go(Door(theirs, ours))
    assert ours.selected and not theirs.selected
    assert go(Door(theirs))["ok"]


def test_a_tracker_without_the_tab_or_columns():
    assert "column “GR”" in code(Door(Book(head=[h.replace("GR", "Goods") for h in HEAD])))[1]
    assert "header row" in code(Door(Book(head=["a"] * 7)))[1]
    assert "no invoices" in code(Door(Book(rows=[])))[1]
    assert code(Door(Book()), field="Amount")[0] == "invalid_input"


def test_one_row_only():
    assert go(Door(Book(rows=ROWS[:1])))["cell"] == "F3"


def test_which_workbook_is_the_tracker():
    here = Target(TRACKER)
    assert is_tracker(WEB, here) and is_tracker(WEB + "?web=1", here)
    assert is_tracker(str(TRACKER).upper(), here)
    windows = "C:\\Users\\x\\Made Up\\1391 - US, Inc\\Accounts Payable\\2026 Accounts Payable.xlsx"
    assert not is_tracker(windows, here)
    assert not is_tracker(WEB.replace("1391%20-", "1279%20-"), here)
    assert not is_tracker(WEB.replace("Accounts%20Payable/2026", "Old/2026"), here)
    assert not is_tracker(WEB.replace("2026%20Acc", "2025%20Acc"), here)
    assert not is_tracker("", here) and not is_tracker("Book1", here)
    assert not is_tracker(WEB, Target(TRACKER, demo=True))
    assert is_tracker(str(TRACKER), Target(TRACKER, demo=True))


def test_cell_text():
    when = datetime(2026, 11, 1, tzinfo=UTC)
    assert [cell_text(v) for v in (77120.0, 7.5, None, " a ", when, date(2026, 1, 2), 3)] == [
        "77120", "7.5", "", "a", "2026-11-01 00:00:00", "2026-01-02", "3",
    ]  # fmt: skip
    assert [excel.column_letter(n) for n in (1, 26, 27, 52, 703)] == ["A", "Z", "AA", "AZ", "AAA"]


# -- the guard around the real Excel ---------------------------------------------------------------


class ComError(Exception):
    def __init__(self, hresult, info=None):
        super().__init__(hresult)
        self.hresult, self.excepinfo = hresult, info


def signed(code_):
    return code_ - (1 << 32)


@pytest.mark.parametrize(
    "exc",
    [
        ComError(signed(0x80010001)),
        ComError(signed(0x8001010A)),
        ComError(signed(0x800AC472)),
        ComError(signed(0x80020009), (0, "Excel", "no", None, 0, signed(0x800A03EC))),
        AttributeError("<unknown>.Workbooks"),
    ],
)
def test_not_now_errors(exc):
    class Raw:
        @property
        def Workbooks(self):  # noqa: N802
            raise exc

    with pytest.raises(ExcelBusy):
        _ = excel._Guarded(Raw()).Workbooks


def test_other_errors_are_not_busy():
    assert not excel.busy_error(ComError(signed(0x80004005)))
    assert not excel.busy_error(ValueError())


def test_the_guard_refuses_every_change():
    class Raw:
        def __init__(self):
            self.done = []

        def __getattr__(self, name):
            return lambda *a: self.done.append(name)

    raw = Raw()
    guarded = excel._Guarded(raw)
    for name in ("Save", "SaveAs", "Close", "Quit", "AutoFilter", "ClearContents", "Delete",
                 "Select", "Activate", "ShowAllData", "Calculate", "Run"):  # fmt: skip
        with pytest.raises(PermissionError):
            getattr(guarded, name)
    for name in ("Value", "Hidden", "Visible", "Formula"):
        with pytest.raises(PermissionError):
            setattr(guarded, name, 1)
    assert raw.done == []


def test_the_search_works_through_the_guard():
    """``go_to`` uses nothing the guard refuses."""
    book = Book()
    book.com = excel._Guarded(book.com)
    raw_goto = book.goto

    def goto(cell, scroll):
        assert isinstance(cell, Look)  # Excel gets its own object back, not the wrapper
        raw_goto(cell, scroll)

    object.__getattribute__(book.app, "_values")["Goto"] = goto
    assert go(Door(book))["cell"] == "F3"


def test_elsewhere_than_windows(monkeypatch):
    monkeypatch.setattr(excel.sys, "platform", "linux")
    with pytest.raises(APError) as e:
        excel.default_door()
    assert e.value.code == "not_available"
