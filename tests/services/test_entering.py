"""Update Cell, on a stand-in for Excel that takes a value the way Excel does."""

from __future__ import annotations

import json
import re
from datetime import date, datetime

import pytest

from ap import excel
from ap.errors import APError
from ap.excel import ExcelBusy, NotConfirmed, Target, look, put

from .test_bridge import failed, make_api, refreshed  # noqa: F401 - a fixture
from .test_excel import FOLDER, TRACKER, WEB, Book, Door, Look, excel_col, invoice
from .test_excel import ROWS as DATED

ROWS = [[None, *r[1:]] for r in DATED]  # the day received has tests of its own


def typed(value):
    """What Excel makes of a value typed in an ordinary cell."""
    if value in ("", None):
        return None
    if isinstance(value, str):
        if value.startswith("'"):
            return value[1:]
        if re.fullmatch(r"\d+(\.\d+)?", value):
            return float(value)
        if re.fullmatch(r"\d{4}-\d\d-\d\d", value):
            return datetime.fromisoformat(value)
        if value.casefold() in ("true", "false"):
            return value.casefold() == "true"
    return float(value) if type(value) is int else value


class Sheet(Book):
    """A workbook that can be written, one cell at a time, through ``Desk.enter`` only."""

    def __init__(self, rows=ROWS, takes=typed, formula=(), merged=(), protect=False, **kw):
        super().__init__(rows=[list(r) for r in rows], **kw)
        self.takes, self.formula, self.merged, self.protect = takes, formula, merged, protect
        self.wrote = []
        self.com.Worksheets.Item(2)._values["ProtectContents"] = protect
        self.com._values["AutoSaveOn"] = True

    def range(self, address):
        got = super().range(address)
        if ":" in address:
            return got
        book, m = self, re.fullmatch(r"([A-Z]+)(\d+)", address)
        r, c = int(m[2]) - 1, excel_col(m[1]) - 1

        class Cell(Look):
            def __getattr__(self, name):
                if name in ("Value", "Value2"):
                    book.ask()
                    v = book.rows[r][c]
                    if name == "Value2" and isinstance(v, datetime):
                        v = float((v - datetime(1899, 12, 30)).days)
                    return v
                return super().__getattr__(name)

        fixed = {k: v for k, v in got._values.items() if k != "Value"}
        return Cell(**fixed, at=(r, c), Locked=True, HasFormula=address in self.formula,
                    MergeCells=address in self.merged)  # fmt: skip

    def cell(self, address):
        m = re.fullmatch(r"([A-Z]+)(\d+)", address)
        return self.rows[int(m[2]) - 1][excel_col(m[1]) - 1]


class Desk(Door):
    before = after = staticmethod(lambda book: None)

    def enter(self, cell, value, ready=lambda: None):
        book = self.books[0]
        self.before(book)
        book.ask()
        ready()
        r, c = cell.at
        book.wrote.append((cell.address, value))
        book.rows[r][c] = book.takes(value)
        self.after(book)


def clocked():
    now = [0.0]

    def sleep(s):
        now[0] += s

    return {"sleep": sleep, "clock": lambda: now[0]}


def do(door, field="GR", value="Yes", was="No", inv=None, **kw):
    return put(door, Target(TRACKER), inv or invoice(), field, was=was, value=value,
               **clocked(), **kw)  # fmt: skip


def refused(door, **kw):
    with pytest.raises(APError) as e:
        do(door, **kw)
    return e.value


def test_one_cell_is_entered_and_read_back():
    book = Sheet()
    was = [list(r) for r in book.rows]
    assert do(Desk(book)) == {"cell": "F3", "saves": True}
    assert book.wrote == [("F3", "Yes")] 
    was[2][5] = "Yes"
    assert book.rows == was  # nothing else
    # a number is a number, as when it is pasted
    do(Desk(book), field="PR/PO", value="4599000009", was=4599000001.0)
    assert book.cell("E3") == 4599000009.0
    do(Desk(book), field="PR/PO", value="4599000009/PR 2099000001", was=4599000009.0)
    assert book.cell("E3") == "4599000009/PR 2099000001"


def test_the_row_is_found_by_the_invoice_not_the_place():
    book = Sheet(rows=list(reversed(ROWS)))
    assert do(Desk(book))["cell"] == "F8" and book.cell("F8") == "Yes"


@pytest.mark.parametrize(("kw", "code"), [
    ({"hidden": (3,)}, "hidden"), ({"hidden": ("F",)}, "hidden"),
    ({"read_only": True}, "read_only"),
    ({"protect": True}, "protected"), ({"formula": ("F3",)}, "formula"),
    ({"merged": ("F3",)}, "merged"),
])  # fmt: skip
def test_what_ap_does_not_touch(kw, code):
    book = Sheet(**kw)
    assert refused(Desk(book)).code == code and book.wrote == []
    with pytest.raises(APError):
        look(Desk(book), Target(TRACKER), invoice(), "GR", **clocked())


def test_nothing_is_entered_when_the_cell_holds_something_else():
    book = Sheet()
    assert refused(Desk(book), was="Partial").code == "cell_changed"
    assert refused(Desk(book), was=None).code == "cell_changed"
    book.rows[2][5] = -2146826246  # #N/A
    assert refused(Desk(book), was=-2146826246).code == "cell_error"
    assert book.wrote == []


@pytest.mark.parametrize("value", ["=1+1", "+1", "-1", "@x", "", " Yes", "'x", None, 5])
def test_a_formula_is_never_entered(value):
    book = Sheet()
    assert refused(Desk(book), value=value).code == "invalid_input" and book.wrote == []
    assert refused(Desk(book), field="File Name").code == "invalid_input"


def test_not_open_copy_or_twice():
    assert refused(Desk()).code == "tracker_not_open"
    copy = Sheet(full="/home/someone/Downloads/2026 Accounts Payable.xlsx")
    assert refused(Desk(copy)).code == "tracker_not_open" and copy.wrote == []
    two = Sheet(), Sheet(full=str(FOLDER / TRACKER.name))
    assert refused(Desk(*two)).code == "tracker_not_open"
    assert two[0].wrote == two[1].wrote == []


def test_busy_before_and_after():
    book = Sheet()
    book.busy = 4
    assert do(Desk(book))["cell"] == "F3"
    book = Sheet()
    book.busy = 10_000
    assert refused(Desk(book)).code == "excel_busy" and book.wrote == []
    # busy for a moment right after: it is asked again, never entered again
    book, door = Sheet(), Desk()
    door.books = (book,)
    door.after = lambda b: setattr(b, "busy", 3)
    assert do(door)["cell"] == "F3" and len(book.wrote) == 1
    # and for long: AP says that it does not know
    book, door.after = Sheet(), lambda b: setattr(b, "busy", 10_000)
    door.books = (book,)
    assert isinstance(refused(door), NotConfirmed) and len(book.wrote) == 1


def test_excel_broke_off_in_the_middle():
    """AP asks the cell what became of it, and says so when that fails too."""

    def gone(b):
        raise OSError("The remote procedure call failed")

    book, door = Sheet(), Desk()
    door.books, door.after = (book,), gone
    assert do(door)["cell"] == "F3" and len(book.wrote) == 1  # it did go in
    book, door.after, door.before = Sheet(), lambda b: None, gone
    door.books = (book,)
    assert refused(door).code == "not_taken" and book.cell("F3") == "No"

    def dead(b):
        b.busy = 10_000
        gone(b)

    book, door.after, door.before = Sheet(), dead, lambda b: None
    door.books = (book,)
    assert isinstance(refused(door), NotConfirmed) and len(book.wrote) == 1


def test_excel_turns_only_the_value_away():
    book, door = Sheet(), Desk()
    door.books = (book,)

    def no(b):
        raise excel.ExcelBusy

    door.before = no
    got = refused(door)
    assert got.code == "excel_busy" and "did not accept" in got.message and book.wrote == []


def test_the_row_must_be_the_one_ap_read():
    rows = [[datetime(2020, 1, 1), *r[1:]] for r in ROWS]
    book = Sheet(rows=rows)
    inv = invoice().model_copy(update={"received": date(2026, 12, 1)})
    assert refused(Desk(book), inv=inv).code == "row_changed" and book.wrote == []
    book.rows[2][0] = datetime(2026, 12, 1)
    assert do(Desk(book), inv=inv)["cell"] == "F3"


def test_an_invoice_the_open_tracker_has_twice_is_not_changed():
    book = Sheet(rows=[*ROWS, ROWS[0]])
    assert refused(Desk(book)).code == "not_unique" and book.wrote == []


def test_sorted_between_the_look_and_the_click():
    book, door = Sheet(), Desk()
    door.books = (book,)
    real, seen = book.range, []

    def moves(address):
        got = real(address)
        if ":" not in address and not seen:
            seen.append(1)
            book.rows[2], book.rows[3] = book.rows[3], book.rows[2]
        return got

    book.com.Worksheets.Item(2)._values["Range"] = moves
    # the cell AP held is another invoice's by now: found again, then entered in the right one
    try:
        do(door)
    except APError as exc:
        assert exc.code == "cell_changed" and book.wrote == []
    else:
        assert book.rows[3][3] == 77120.0 and book.wrote == [("F4", "Yes")]


def test_a_value_excel_does_not_keep_is_put_back():
    book = Sheet(takes=lambda v: "Oui" if v == "Yes" else typed(v))
    assert refused(Desk(book)).code == "not_taken"
    assert book.cell("F3") == "No" and [w[1] for w in book.wrote] == ["Yes", "No"]
    book = Sheet(takes=lambda v: "Oui")
    assert isinstance(refused(Desk(book)), NotConfirmed)


@pytest.mark.parametrize("before", [None, "No", "0077", 4599000001.0, "4599000001/ ", True, "Yes "])
def test_back_is_exactly_what_was_there(before):
    rows = [list(r) for r in ROWS]
    rows[0][5] = before
    book = Sheet(rows=rows)
    do(Desk(book), was=before, value="Partial")
    do(Desk(book), was="Partial", value=before, back=True)
    assert book.cell("F3") == before and type(book.cell("F3")) is type(before)


def test_a_number_in_a_cell_formatted_as_text_goes_back_as_the_same_digits():
    rows = [list(r) for r in ROWS]
    book = Sheet(rows=rows, takes=lambda v: str(int(v)) if type(v) is float else v or None)
    do(Desk(book), field="PR/PO", was=4599000001.0, value="4599000009")
    do(Desk(book), field="PR/PO", was="4599000009", value=4599000001.0, back=True)
    assert book.cell("E3") == "4599000001"


def test_a_text_that_looks_like_a_formula_goes_back_as_text():
    rows = [list(r) for r in ROWS]
    rows[0][5] = "Yes"
    book = Sheet(rows=rows)
    do(Desk(book), was="Yes", value="-PA", back=True)
    assert book.wrote[0] == ("F3", "'-PA") and book.cell("F3") == "-PA"


def test_the_old_text_goes_back_with_its_zeros_after_a_value_excel_changed():
    rows = [list(r) for r in ROWS]
    rows[0][5] = "0077"
    book = Sheet(rows=rows, takes=lambda v: "Oui" if v == "Yes" else typed(v))
    assert refused(Desk(book), was="0077").code == "not_taken"
    assert book.cell("F3") == "0077"


HEAD_DATES = ["Date Received", "Vendor ID", "Vendor Name", "Invoice #", "PR/PO", "GR",
              "Date Recorded", "Payment Date"]  # fmt: skip


def test_a_date_goes_in_as_a_date():
    rows = [[*r[:6], None, None] for r in ROWS]
    book = Sheet(rows=rows, head=HEAD_DATES)
    do(Desk(book), field="Date Recorded", was=None, value="2026-12-28")
    assert book.cell("G3") == datetime(2026, 12, 28)
    # a column kept as text would hold a word, not a date
    book = Sheet(rows=rows, head=HEAD_DATES, takes=lambda v: v or None)
    got = refused(Desk(book), field="Date Recorded", was=None, value="2026-12-28")
    assert got.code == "not_taken" and book.cell("G3") is None


def test_excels_own_wrapper_writes_only_through_enter():
    class Com:
        Value = "No"

    com = Com()
    held = excel._Guarded(com)
    with pytest.raises(PermissionError):
        held.Value = "Yes"
    for name in ("Save", "Close", "Delete", "Formula", "ClearContents"):
        with pytest.raises(PermissionError):
            getattr(held, name)
    assert com.Value == "No"


class Hands:
    """The keyboard on a stand-in for Excel. ``into`` takes what is pasted, typed or deleted."""

    AP, EXCEL = 11, 22

    def __init__(self, into, comes=True, down=0):
        self.into, self.comes, self.down = into, comes, down
        self.window, self.clip, self.did, self.cells = self.AP, None, [], True

    def front(self):
        return self.window

    def bring(self, hwnd):
        if self.comes or hwnd == self.AP:
            self.window = hwnd
        return self.window == hwnd

    def in_cells(self, hwnd):
        return self.cells

    def held(self):
        self.down -= 1
        return self.down >= 0

    def copy(self, text):
        self.clip = text

    def paste(self):
        self.did.append("paste")
        self.into(self.clip)

    def delete(self):
        self.did.append("delete")
        self.into("")

    def write(self, text):
        self.did.append(text)
        self.into(text)


class Grid:
    """An Excel with one tab: what is selected, and one cell's content that comes ``late``."""

    def __init__(self, value="No", late=0, takes=typed):
        self.value, self.late, self.takes, self.new = value, late, takes, []
        grid = self

        class Cell(Look):
            def __getattr__(self, name):
                if name == "Value2":
                    return grid.read()
                return super().__getattr__(name)

        self.app = Look(Goto=self.goto)
        book = Look(FullName=WEB, Windows=Look(Item=lambda n: Look(Hwnd=Hands.EXCEL)))
        self.sheet = Look(Name="AP Invoices", Parent=book)
        self.cell = Cell(Address="$F$3", Worksheet=self.sheet, Application=self.app)
        self.goes_to, self.tabs = self.cell, 1

    def goto(self, cell, scroll):
        tabs = Look(SelectedSheets=Look(Count=self.tabs))
        self.app._values.update(ActiveWindow=tabs, ActiveCell=self.goes_to, Selection=self.goes_to)

    def into(self, text):
        self.new = [self.takes(text)]

    def read(self):
        if self.new:
            self.late -= 1
            if self.late == -1:
                raise ExcelBusy
            if self.late < -1:
                self.value = self.new.pop()
        return self.value


def enter(grid, keys, value):
    excel.type_in(keys, grid.cell, value, **clocked())


def test_a_value_is_pasted_and_ap_is_in_front_again():
    grid = Grid(late=5)
    keys = Hands(grid.into, down=3)  # the keys of Ctrl+Enter are still down
    enter(grid, keys, "Yes")
    assert (grid.value, keys.did, keys.window) == ("Yes", ["paste"], Hands.AP)
    enter(grid, keys, 4599000001.0)
    assert (grid.value, keys.clip) == (4599000001.0, "4599000001")
    enter(grid, keys, "")
    assert grid.value is None and keys.did[-1] == "delete"
    enter(grid, keys, "'0077")  # pasted, the apostrophe would be part of the text
    assert grid.value == "0077" and keys.did[-1] == "'0077" and keys.clip == "4599000001"


@pytest.mark.parametrize("wrong", [
    "front", "keys", "cell", "tab", "book", "several", "grouped", "comment",
])  # fmt: skip
def test_no_key_is_pressed_when_something_is_not_as_expected(wrong):
    grid = Grid()
    keys = Hands(grid.into, comes=wrong != "front", down=10**6 if wrong == "keys" else 0)
    grid.tabs, keys.cells = 1 + (wrong == "grouped"), wrong != "comment"
    book = Look(FullName=WEB + "x") if wrong == "book" else grid.sheet.Parent
    tab = Look(Name="Other" if wrong == "tab" else "AP Invoices", Parent=book)
    place = {"cell": "$F$4", "several": "$F$3:$F$9"}.get(wrong, "$F$3")
    if wrong in ("cell", "tab", "book", "several"):
        grid.goes_to = Look(Address=place, Worksheet=tab)
    with pytest.raises(excel.NotTyped):
        enter(grid, keys, "Yes")
    assert keys.did == [] and grid.value == "No" and keys.window == Hands.AP


def test_someone_clicks_another_window_at_the_last_moment():
    grid = Grid()
    keys = Hands(grid.into)
    keys.copy = lambda text: setattr(keys, "window", 33)
    with pytest.raises(excel.NotTyped):
        enter(grid, keys, "Yes")
    assert keys.did == [] and keys.window == 33  # and AP does not pull them away from it


def test_a_paste_excel_ignores_is_not_called_done():
    grid = Grid(takes=lambda text: "No")
    with pytest.raises(excel.KeySent):
        enter(grid, Hands(grid.into), "Yes")


@pytest.mark.parametrize("text", ["PR 2099000001", "4599000001/ ", "4599000001-PA", "2026-12-28"])
def test_what_excel_could_split_is_typed(text):
    grid = Grid(takes=lambda t: t)
    keys = Hands(grid.into)
    enter(grid, keys, text)
    assert keys.did == [text] and keys.clip is None and grid.value == text


def test_changed_or_sorted_while_excel_comes_to_the_front():
    grid = Grid()
    keys = Hands(grid.into)

    def moved():
        raise excel.NotTyped("moved")

    with pytest.raises(excel.NotTyped):
        excel.type_in(keys, grid.cell, "Yes", moved, **clocked())
    keys.copy = lambda text: setattr(grid, "value", "Partial")
    with pytest.raises(excel.NotTyped):
        enter(grid, keys, "Yes")
    assert keys.did == [] and grid.value == "Partial"

    book = Sheet()
    door = Desk(book)
    door.before = lambda book: book.rows[2].__setitem__(5, "Partial")
    assert refused(door).code == "not_typed" and book.wrote == [] and book.cell("F3") == "Partial"


def test_a_paste_that_is_late_is_not_called_unchanged():
    book, door = Sheet(), Desk()
    door.books = [book]

    def late(book):
        book.rows[2][5] = "No"
        raise excel.KeySent

    door.after = late
    assert isinstance(refused(door), NotConfirmed)


def test_nothing_typed_is_said_and_a_cell_with_lines_is_left():
    book, door = Sheet(), Desk()
    door.books = [book]

    def no(book):
        raise excel.NotTyped(excel.NO_FRONT)

    door.before = no
    got = refused(door)
    assert got.code == "not_typed" and book.cell("F3") == "No"
    lines = Sheet()
    lines.rows[2][5] = "No\nask"
    assert refused(Desk(lines), was="No\nask").code == "several_lines" and lines.wrote == []


def test_not_put_back_is_not_confirmed():
    """Excel made something else of the value, and then did not come to the front again."""
    book = Sheet(takes=lambda value: "other")
    door = Desk(book)

    def second(book):
        if book.wrote:
            raise excel.NotTyped(excel.NO_FRONT)

    door.before = second
    assert isinstance(refused(door), NotConfirmed)


# -- the whole way: from Today's list to the cell, the mark, the history and back -----------------


def world(make_api):  # noqa: F811
    book = Sheet(full=WEB)
    desk = Desk(book)
    api = make_api(door=lambda: desk)
    snap = refreshed(api)
    change = next(c for c in snap["changes"] if c["field"] == "GR")
    assert change["invoice_id"] == "77120|900001"
    book.rows[2][5] = change["now"]
    return api, book, desk, change


def acts(api):
    return api.activity()["acts"]


def test_update_marks_it_done_and_undo_takes_both_back(make_api):  # noqa: F811
    api, book, _, c = world(make_api)
    got = api.update_cell(c["key"])
    assert (got["cell"], got["already"], got["mark"]["status"]) == ("F3", False, "done")
    assert book.cell("F3") == c["to"]
    act = acts(api)[0]
    assert act["id"] == got["act"] and act["kind"] == "cell"
    assert act["text"].startswith("Updated F3: Halden Fiber 77120, GR ")
    assert c["key"] in api.snapshot()["snapshot"]["marks"]
    assert "undone" in api.undo_act(got["act"])["act"]
    assert book.cell("F3") == c["now"]
    assert c["key"] not in api.snapshot()["snapshot"]["marks"]
    # and again, and a second Undo changes nothing more
    n = len(book.wrote)
    api.undo_act(got["act"])
    assert len(book.wrote) == n
    json.dumps(got)


def test_a_value_that_is_there_already_is_only_marked(make_api):  # noqa: F811
    api, book, _, c = world(make_api)
    book.rows[2][5] = c["to"].upper()
    got = api.update_cell(c["key"])
    assert got["already"] and got["mark"]["status"] == "done" and book.wrote == []
    assert acts(api)[0]["kind"] == "done"


def test_a_cell_someone_else_changed_is_left(make_api):  # noqa: F811
    api, book, _, c = world(make_api)
    book.rows[2][5] = "Ask Dana"
    answer = api.update_cell(c["key"])
    assert failed(answer) == "cell_changed" and "Ask Dana" in answer["error"]["message"]
    assert book.wrote == [] and acts(api) == [] and not api.snapshot()["snapshot"]["marks"]


def test_only_what_ap_has_on_its_list(make_api):  # noqa: F811
    api, book, _, c = world(make_api)
    assert failed(api.update_cell(c["key"] + "X")) == "not_found"
    assert failed(api.update_cell("77120|900001|GR|=1+1")) == "not_found"
    assert failed(api.update_date("77120|900001", "Date Recorded")) == "not_found"
    assert failed(api.update_date("77120|900001", "GR")) == "invalid_input"
    assert book.wrote == []


def test_no_history_no_update(make_api, monkeypatch):  # noqa: F811
    api, book, _, c = world(make_api)

    def full(change):
        raise OSError("disk full")

    monkeypatch.setattr(api._current().activity.doc, "update", full)
    assert failed(api.update_cell(c["key"])) == "not_saved" and book.wrote == []


def test_not_confirmed_keeps_its_undo_and_is_not_done(make_api):  # noqa: F811
    api, book, desk, c = world(make_api)
    desk.after = lambda b: setattr(b, "busy", 10_000)
    api._sleep = api._current().enterer.sleep = lambda s: None
    monotonic = iter(range(10_000))
    excel_clock = excel.time.monotonic
    try:
        excel.put.__kwdefaults__["clock"] = lambda: next(monotonic)
        assert failed(api.update_cell(c["key"])) == "not_confirmed"
    finally:
        excel.put.__kwdefaults__["clock"] = excel_clock
    book.busy, desk.after = 0, lambda b: None
    act = acts(api)[0]
    assert act["text"].startswith("Not confirmed: F3") and act["undo"]
    assert not api.snapshot()["snapshot"]["marks"]
    api.undo_act(act["id"])
    assert book.cell("F3") == c["now"]


def test_refused_is_in_the_history_without_undo(make_api):  # noqa: F811
    api, book, desk, c = world(make_api)
    book.takes = lambda v: "Oui" if v == c["to"] else typed(v)
    assert failed(api.update_cell(c["key"])) == "not_taken"
    assert acts(api)[0]["text"].startswith("Not updated: ") and acts(api)[0]["undo"] is None
    assert book.cell("F3") == c["now"]


def test_undo_leaves_what_a_person_wrote_since(make_api):  # noqa: F811
    api, book, desk, c = world(make_api)
    act = api.update_cell(c["key"])["act"]
    book.rows[2][5] = "N/A"
    assert failed(api.undo_act(act)) == "cell_changed" and book.cell("F3") == "N/A"
    assert c["key"] in api.snapshot()["snapshot"]["marks"]
    # closed without saving: the old value is there again, so only the mark goes
    book.rows[2][5] = c["now"]
    n = len(book.wrote)
    api.undo_act(act)
    assert len(book.wrote) == n and not api.snapshot()["snapshot"]["marks"]


def test_undo_waits_for_the_tracker(make_api):  # noqa: F811
    api, book, desk, c = world(make_api)
    act = api.update_cell(c["key"])["act"]
    desk.books = ()
    assert failed(api.undo_act(act)) == "tracker_not_open"
    desk.books = (book,)
    assert api.undo_act(act)["act"]["undone"]


def test_putting_the_mark_back_by_hand_keeps_the_way_back_to_the_cell(make_api):  # noqa: F811
    api, book, desk, c = world(make_api)
    act = api.update_cell(c["key"])["act"]
    api.clear_mark(c["key"])
    assert acts(api)[0]["undone"] is None
    api.undo_act(act)
    assert book.cell("F3") == c["now"]




def swap(api, invoices):
    ws = api._current()
    ws._snapshot = ws._snapshot.model_copy(update={"invoices": invoices})


def test_an_invoice_the_tracker_has_twice_is_entered_by_hand(make_api):  # noqa: F811
    api, book, _, c = world(make_api)
    was = list(api._current()._snapshot.invoices)
    one = next(i for i in was if i.id == c["invoice_id"])
    swap(api, [*was, one.model_copy(update={"id": one.id + "|2", "row": one.row + 1})])
    assert failed(api.update_cell(c["key"])) == "not_unique"
    assert book.wrote == [] and acts(api) == []


def test_undo_never_picks_another_row(make_api):  # noqa: F811
    api, book, _, c = world(make_api)
    act = api.update_cell(c["key"])["act"]
    was = list(api._current()._snapshot.invoices)
    one = next(i for i in was if i.id == c["invoice_id"])
    rest = [i for i in was if i is not one]
    n = len(book.wrote)
    for change in ({"amount": one.amount + 1}, {"received": None}, {"invoice_date": None}):
        swap(api, [*rest, one.model_copy(update=change)])
        assert failed(api.undo_act(act)) == "not_unique"
    swap(api, [*was, one.model_copy(update={"id": one.id + "|2"})])
    assert failed(api.undo_act(act)) == "not_unique"
    swap(api, rest)
    assert failed(api.undo_act(act)) == "not_unique"
    assert len(book.wrote) == n and acts(api)[0]["undone"] is None
    swap(api, was)
    assert api.undo_act(act)["act"]["undone"]


def test_undo_finishes_when_the_change_was_dismissed_since(make_api):  # noqa: F811
    api, book, _, c = world(make_api)
    act = api.update_cell(c["key"])["act"]
    api.clear_mark(c["key"])
    api.set_mark(c["key"], "wrong", "")
    assert api.undo_act(act)["act"]["undone"] and book.cell("F3") == c["now"]
    assert api.snapshot()["snapshot"]["marks"][c["key"]]["status"] == "wrong"


def test_one_that_hangs_does_not_hold_the_next(make_api, monkeypatch):  # noqa: F811
    api, book, _, c = world(make_api)
    ws = api._current()
    real = ws._entering

    class Held:
        def acquire(self, timeout):
            return False

    ws._entering = Held()
    assert failed(api.update_cell(c["key"])) == "excel_busy" and book.wrote == []
    ws._entering = real


def test_words_in_a_date_cell_are_said_as_they_are():
    from ap.entering import _shown

    assert _shown("2026-Q4 run", "Payment Date") == "2026-Q4 run"


def test_what_the_person_said_while_excel_hung_stands(make_api):  # noqa: F811
    api, book, desk, c = world(make_api)
    marks = api._current().marks

    def dismiss(b):
        marks.set(c["key"], "wrong", "not ours", "", None)

    desk.after = dismiss  # during the write: the cell is updated, the mark is theirs
    got = api.update_cell(c["key"])
    assert (got["mark"]["status"], got["mark"]["note"]) == ("wrong", "not ours")
    assert book.cell("F3") == c["to"]
    desk.after = lambda b: None
    assert api.undo_act(got["act"])["act"]["undone"] and book.cell("F3") == c["now"]
    assert marks.load()[c["key"]].note == "not ours"


def test_dismissed_or_too_late_just_before_the_write(make_api, monkeypatch):  # noqa: F811
    api, book, desk, c = world(make_api)
    ws, real = api._current(), excel.find_spot
    now = [0.0]
    monkeypatch.setattr(ws, "clock", lambda: now[0])

    def slow(*a, **k):
        now[0] += 60
        return real(*a, **k)

    monkeypatch.setattr(excel, "find_spot", slow)
    assert failed(api.update_cell(c["key"])) == "excel_busy" and book.wrote == []

    def dismissed(*a, **k):
        ws.marks.set(c["key"], "wrong", "x", "", None)
        return real(*a, **k)

    monkeypatch.setattr(excel, "find_spot", dismissed)
    assert failed(api.update_cell(c["key"])) == "changed" and book.wrote == []


def test_half_a_cent_is_not_another_amount():
    head = ["Amount", "Vendor ID", "Vendor Name", "Invoice #", "PR/PO", "GR", "File Name"]
    rows = [[2.675, *r[1:]] for r in ROWS]
    one = invoice().model_copy(update={"amount": 2.67})
    assert do(Desk(Sheet(rows=rows, head=head)), inv=one)["cell"] == "F3"
    other = one.model_copy(update={"amount": 2.60})
    assert refused(Desk(Sheet(rows=rows, head=head)), inv=other).code == "row_changed"


def test_digits_that_came_back_as_text_are_back():
    assert excel.is_back("4599000001", 4599000001.0)
    assert not excel.is_back("77", "0077") and not excel.is_back("", 5.0)
