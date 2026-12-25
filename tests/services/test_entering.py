"""Update Cell, on a stand-in for Excel that takes a value the way Excel does."""

from __future__ import annotations

import json
import re
from datetime import datetime

import pytest

from ap import excel
from ap.errors import APError
from ap.excel import NotConfirmed, Target, look, put

from .test_bridge import failed, make_api, refreshed  # noqa: F401 - a fixture
from .test_excel import FOLDER, ROWS, TRACKER, WEB, Book, Door, Look, excel_col, invoice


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

    def enter(self, cell, value):
        book = self.books[0]
        self.before(book)
        book.ask()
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
    assert book.wrote == [("F3", "Yes")] and book.selected == ["F3"]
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
    book, door = Sheet(), Desk()
    door.books = (book,)

    def gone(b):
        raise OSError("The remote procedure call failed")

    door.after = gone
    assert isinstance(refused(door), NotConfirmed) and len(book.wrote) == 1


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
    excel.ComDoor().enter(held, "Yes")
    assert com.Value == "Yes"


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


