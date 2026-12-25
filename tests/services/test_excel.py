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


class Row:
    def __init__(self, book, row):
        self._book, self._row = book, row

    @property
    def Hidden(self):
        return self._row in self._book.hidden or self._row in self._book.filtered


class Book:
    """One open workbook and the Excel it is in."""

    def __init__(self, full=WEB, rows=ROWS, head=HEAD, hidden=(), title=True, read_only=False):
        self.rows = ([["AP Invoices"] + [None] * (len(head) - 1)] if title else []) + [head, *rows]
        self.selected: list[str] = []
        self.busy = 0  # how many calls Excel turns away first
        self.calls = 0
        self.hidden = hidden
        self.filtered = ()  # the rows a filter hides
        self.cleared = 0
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
            EntireRow=Row(self, r1),
            EntireColumn=Look(Hidden=m[1] in self.hidden),
        )

    def clear_filter(self):
        on, self.filtered = bool(self.filtered), ()
        self.cleared += on
        return on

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

    def clear_filter(self, cell):
        return any(b.clear_filter() for b in self.books)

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


def test_a_heading_with_a_stray_space_is_found():
    head = [h.replace("PR/PO", "PR/\nPO").replace(" ", "\u00a0 ") for h in HEAD]
    book = Book(head=head)
    assert go(Door(book), field="PR/PO")["cell"] == "E3"


def test_the_cell_is_selected():
    book = Book()
    door = Door(Book(full=str(FOLDER / "Other.xlsx")), book)
    got = go(door)
    assert got == {
        "ok": True, "cell": "F3", "hidden": False, "cleared": False,
        "message": "Cell F3 is selected.",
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


def test_a_filter_that_hides_the_row_is_cleared():
    book = Book()
    book.filtered = (3, 4)
    got = go(Door(book))
    assert got["ok"] and not got["hidden"] and book.selected == ["F3"] and book.cleared == 1
    assert got["cleared"]
    assert got["message"] == "Cell F3 is selected. AP cleared the filter."


def test_a_cleared_filter_is_said_after_a_busy_moment_and_with_an_error():
    book = Book()
    book.filtered = (3,)
    first = book.clear_filter

    def then_busy(times):
        def clear():
            book.busy = times
            return first()

        return clear

    book.clear_filter = then_busy(1)
    assert go(Door(book))["message"] == "Cell F3 is selected. AP cleared the filter."
    book.filtered, book.clear_filter = (3,), then_busy(999)
    assert code(Door(book))[1].endswith("AP cleared the filter.")


def test_a_filter_that_does_not_hide_the_row_stays():
    book = Book()
    book.filtered = (4,)
    assert go(Door(book))["message"] == "Cell F3 is selected." and book.cleared == 0
    # nor is it touched when no row is chosen
    book.filtered = (7, 8)
    code(Door(book), invoice("5", "900004", "Nimbus Cloud"))
    assert book.cleared == 0


def test_a_row_somebody_hid_by_hand_is_said():
    got = go(Door(Book(hidden=(3,))))
    assert got["hidden"] and got["message"] == "Cell F3 is selected, but row 3 is hidden."
    assert go(Door(Book(hidden=("F",))))["message"].endswith("its column is hidden.")


def com_error(code):
    exc = RuntimeError()
    exc.hresult = code
    return exc


class Filter:
    def __init__(self, on=True, refuses=False):
        self.FilterMode, self.refuses, self.shown = on, refuses, 0
        self.error = com_error(0x800A03EC)  # what a protected sheet answers

    def ShowAllData(self):
        if self.refuses:
            raise self.error
        self.shown += 1


def test_only_the_tables_own_filter_is_cleared():
    table, sheet = Filter(), Filter()
    inside = Look(ListObject=Look(AutoFilter=table), Worksheet=Look(AutoFilter=sheet))
    assert excel.clear_filter(excel._Guarded(inside)) and (table.shown, sheet.shown) == (1, 0)
    outside = Look(ListObject=None, Worksheet=Look(AutoFilter=sheet))
    assert excel.clear_filter(outside) and sheet.shown == 1
    busy = Filter(refuses=True)
    busy.error = com_error(0x80010001)
    with pytest.raises(ExcelBusy):
        excel.clear_filter(Look(ListObject=Look(AutoFilter=busy)))
    for f in (None, Filter(on=False), Filter(refuses=True)):
        assert not excel.clear_filter(Look(ListObject=Look(AutoFilter=f)))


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


def test_two_open_trackers_select_nothing():
    ours, theirs = Book(), Book(full=str(TRACKER))
    got = code(Door(theirs, ours))
    assert got[0] == "tracker_not_open" and "more than once" in got[1]
    assert str(TRACKER) in got[1] and "Accounts Payable/2026 Accounts Payable.xlsx" in got[1]
    assert ours.selected == theirs.selected == []


def test_a_read_only_tracker_is_said():
    got = go(Door(Book(read_only=True)))
    assert got["ok"] and "read-only" in got["message"]
    assert "read-only" not in go(Door(Book()))["message"]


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
    # a copy under another company folder, or none, and one in somebody's own OneDrive
    assert not is_tracker(WEB.replace("1391%20-%20US,%20Inc", "1391%20-%20Backup"), here)
    assert not is_tracker(WEB.replace("1391%20-%20US,%20Inc", "Backup"), here)
    mine = "https://madeup-my.sharepoint.com/personal/x/Documents/Copy/1391%20-%20US,%20Inc/"
    mine += "Accounts%20Payable/2026%20Accounts%20Payable.xlsx"
    assert not is_tracker(mine, here)
    own = Path("/home/x/OneDrive - Made Up/Copy/1391 - US, Inc/Accounts Payable")
    assert is_tracker(mine, Target(own / TRACKER.name))
    assert not is_tracker(mine.replace("/Copy", "/Old"), Target(own / TRACKER.name))
    assert not is_tracker("", here) and not is_tracker("Book1", here)
    assert not is_tracker(WEB, Target(TRACKER, demo=True))
    assert is_tracker(str(TRACKER), Target(TRACKER, demo=True))


def test_cell_text():
    when = datetime(2026, 11, 1, tzinfo=UTC)
    assert [cell_text(v) for v in (77120.0, 7.5, None, " a ", when, date(2026, 1, 2), 3)] == [
        "77120", "7.5", "", "a", "2026-11-01 00:00:00", "2026-01-02", "3",
    ]  # fmt: skip
    assert [excel.column_letter(n) for n in (1, 26, 27, 52, 703)] == ["A", "Z", "AA", "AZ", "AAA"]


# -- the same invoice twice ------------------------------------------------------------------------

HEAD2 = ["Date Received", "Vendor ID", "Vendor Name", "Invoice #", "PR/PO", "GR", "File Name",
         "Invoice Date", "Amount"]  # fmt: skip
D1, D2 = datetime(2026, 12, 1), datetime(2026, 12, 5)


def twin(n, amount=10, day=D1, prpo="N/A", file="f"):
    return invoice().model_copy(update={
        "id": "77120|900001" + (f"|{n}" if n > 1 else ""), "row": 2 + n, "amount": amount,
        "invoice_date": day.date(), "received": D2.date(), "prpo": prpo, "file_name": file,
    })  # fmt: skip


def line(amount=10, day=D1, prpo="N/A", file="f"):
    return [D2, 900001.0, "Halden Fiber", 77120.0, prpo, "No", file, day, amount]


def go_twin(lines, twins, which):
    book = Book(head=HEAD2, rows=lines)
    got = go_to_cell(Door(book), Target(TRACKER), twins[which], "GR", twins, sleep=lambda s: None)
    return got["cell"], book


def refused(lines, twins, which):
    book = Book(head=HEAD2, rows=lines)
    with pytest.raises(APError) as e:
        go_to_cell(Door(book), Target(TRACKER), twins[which], "GR", twins, sleep=lambda s: None)
    assert book.selected == []
    return e.value.code, e.value.message


def test_twins_are_told_apart_by_amount_and_dates_wherever_they_are():
    twins = [twin(1, 10), twin(2, 12.5), twin(3, 10, D2)]
    lines = [line(10, D2), line(12.5), line(10)]
    assert [go_twin(lines, twins, n)[0] for n in range(3)] == ["F5", "F4", "F3"]


def test_twins_with_the_same_amount_by_what_else_differs_then_by_order():
    twins = [twin(1, prpo="4599000001"), twin(2, prpo="4599000002")]
    lines = [line(prpo=4599000002.0), line(prpo=4599000001.0)]
    assert [go_twin(lines, twins, n)[0] for n in (0, 1)] == ["F4", "F3"]
    twins, lines = [twin(1), twin(2)], [line(), line()]
    assert [go_twin(lines, twins, n)[0] for n in (0, 1)] == ["F3", "F4"]


def test_twins_that_cannot_be_told_apart_select_nothing():
    alike = [twin(1), twin(2)]
    # one more row was added; one was changed since AP read them; one is gone
    got = refused([line(), line(), line()], alike, 1)
    assert got[0] == "not_unique" and "rows 3, 4, 5" in got[1]
    assert refused([line(), line(prpo="4599000009")], alike, 0)[0] == "not_unique"
    assert refused([line(), line(99)], alike, 0)[0] == "not_unique"
    got = refused([line()], alike, 1)
    assert got[0] == "row_not_found" and "row 3" in got[1]


# -- letting go of Excel ---------------------------------------------------------------------------


@pytest.mark.parametrize("problem", ["busy", "not found", "broken"])
def test_excels_objects_are_gone_when_com_closes(problem):
    """An error keeps the variables of the calls it went through; Excel's objects must not
    outlive the session."""
    import gc
    import weakref

    alive = []

    class Holder:
        FullName, ReadOnly = WEB, False

        @property
        def Worksheets(self):  # noqa: N802
            if problem == "busy":
                raise ExcelBusy
            if problem == "not found":
                raise APError("row_not_found", "No.")
            raise RuntimeError("COM")

    class Fresh(Door):
        @contextmanager
        def session(self):
            try:
                yield
            finally:
                gc.collect()
                alive.append(self.ref() is not None)

        def workbooks(self):
            book = Holder()
            self.ref = weakref.ref(book)
            return [book]

    want = {"busy": "excel_busy", "not found": "row_not_found", "broken": "not_available"}
    assert code(Fresh())[0] == want[problem]
    assert alive == [False]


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
