"""Accrual when something happens in between: a sorted tracker, another window, a refused export,
a locked file, a crash. What a person chose is never lost, moved to another invoice or silent."""

from __future__ import annotations

import csv
import io
import json
from datetime import date

import openpyxl
import pytest

from ap import accrual_table
from ap.accrual_desk import AccrualDesk, Inputs, _in_force
from ap.accrual_model import AccrualCoding
from ap.accrual_store import NAME
from ap.accrual_who import Invoices
from ap.activity import Activity
from ap.engine import review
from ap.errors import APError
from ap.io.safe import WriteArea
from ap.new_invoice_model import Field, NewInvoice

from ..engine.world import HALDEN, World
from .test_accrual import A, B, order
from .test_accrual_store import M, clock, folder  # noqa: F401
from .test_bridge_accrual import api, odd, ready, row, template  # noqa: F401


@pytest.fixture
def world(tmp_path):
    (tmp_path / "w").mkdir()
    return World(tmp_path / "w")


@pytest.fixture
def make(folder, clock):  # noqa: F811
    def one() -> AccrualDesk:
        """A window."""
        area = WriteArea(folder)
        activity = Activity(area, folder, folder / "Backups", now=clock)
        out = AccrualDesk(area, folder, folder / "Backups", activity, now=clock)
        activity.undoers["accrual"] = out.undo
        return out

    return one


@pytest.fixture
def desk(make):
    return make()


def now(world, *new) -> Inputs:
    read = world.input()
    return Inputs(read, invoices=review(read, lambda _: None).invoices, new=list(new))


def by(desk, inputs, **want):
    """The row with that company or amount."""
    (r,) = [
        r for r in desk.month(M, inputs).rows if all(getattr(r, k) == v for k, v in want.items())
    ]
    return r


# -- whose choice it is ------------------------------------------------------------------------
@pytest.mark.parametrize("what", ["sorted", "deleted"])
def test_a_choice_never_goes_to_another_company(desk, world, what):
    world.inv("77", 1000, cc=1391)
    world.inv("77", 1000, cc=1280)
    first = now(world)
    desk.choose(M, by(desk, first, company="1391").id, {"amount": 400}, first)
    world.invoices.reverse()
    if what == "deleted":
        world.invoices.pop()
    later = now(world)
    other = by(desk, later, company="1280")
    assert other.to_accrue == 1000
    if what == "sorted":
        assert by(desk, later, company="1391").to_accrue == 400
        assert "cannot tell" not in " ".join(other.notes)
    else:
        assert "cannot tell" in " ".join(other.notes) and other.match in ("Check", "No Match")


def test_two_rows_of_one_company_are_told_apart_by_the_amount(desk, world):
    world.inv("77", 1000)
    world.inv("77", 2000)
    first = now(world)
    desk.choose(M, by(desk, first, amount=1000).id, {"on": False}, first)
    world.invoices.reverse()
    later = now(world)
    assert not by(desk, later, amount=1000).on and by(desk, later, amount=2000).on
    world.invoices[1]["Amount"] = 1500  # and now nothing says which it was
    unsure = now(world)
    for amount in (1500, 2000):
        r = by(desk, unsure, amount=amount)
        assert r.on and "cannot tell" in " ".join(r.notes)
    desk.choose(M, by(desk, unsure, amount=2000).id, {"on": False}, unsure)  # chosen again
    assert "cannot tell" not in " ".join(by(desk, unsure, amount=2000).notes)
    assert not by(desk, unsure, amount=2000).on and by(desk, unsure, amount=1500).on
    # what was chosen for the first one is still named, there and above the table
    assert "cannot tell" in " ".join(by(desk, unsure, amount=1500).notes)
    assert any("cannot tell" in w for w in desk.month(M, unsure).warnings)


@pytest.mark.parametrize("both", [True, False])
def test_two_rows_alike_in_everything_and_one_is_deleted(desk, world, both):
    world.inv("77", 1000)
    world.inv("77", 1000)
    first = now(world)
    one, two = [r.id for r in desk.month(M, first).rows if r.number == "77"]
    if both:
        desk.choose(M, two, {"on": True}, first)  # AP itself counts the two once
    desk.choose(M, one, {"on": False}, first)
    rows = {r.id: r for r in desk.month(M, now(world)).rows}
    assert not rows[one].on and rows[two].on == both  # while both are there
    del world.invoices[0]
    later = now(world)
    r = by(desk, later, number="77")
    assert r.on and r.to_accrue == 1000 and "cannot tell" in " ".join(r.notes)
    assert len([w for w in desk.month(M, later).warnings if "cannot tell" in w]) == 1 + both


def test_a_deleted_row_that_comes_back_has_its_choice(desk, world):
    world.inv("77", 1000, cc=1391)
    world.inv("77", 1000, cc=1280)
    first = now(world)
    desk.choose(M, by(desk, first, company="1391").id, {"amount": 400}, first)
    gone = world.invoices.pop(0)
    without = now(world)
    act = desk.choose(M, by(desk, without, company="1280").id, {"on": False}, without)
    world.invoices.insert(0, gone)
    again = now(world)
    assert by(desk, again, company="1391").to_accrue == 400
    assert not by(desk, again, company="1280").on
    desk.activity.undo(act.id)
    assert by(desk, again, company="1280").on
    assert by(desk, again, company="1391").to_accrue == 400


def test_the_other_one_of_two_does_not_get_the_choice_of_a_deleted_row(desk, world):
    world.inv("77", 1000)
    world.inv("77", 2000)
    first = now(world)
    desk.choose(M, by(desk, first, amount=1000).id, {"on": False}, first)
    del world.invoices[0]
    r = by(desk, now(world), amount=2000)
    assert r.on and "cannot tell" in " ".join(r.notes)


def test_a_click_on_a_row_that_is_another_invoice_by_now_is_refused(desk, world):
    world.inv("77", 1000, cc=1391)
    world.inv("77", 1000, cc=1280)
    seen = by(desk, now(world), company="1391")
    world.invoices.reverse()
    about = {"company": seen.company, "number": seen.number, "amount": seen.amount}
    with pytest.raises(APError, match="tracker changed"):
        desk.choose(M, seen.id, {"on": False}, now(world), about)
    assert desk.store.load() == {}


def said(desk, inputs, *words) -> bool:
    return any(all(w in x for w in words) for x in desk.month(M, inputs).warnings)


@pytest.mark.parametrize("gone", [0, 1])
def test_two_alike_rows_on_different_pos(desk, world, gone):
    order(world, A, 1000.0)
    order(world, B, 1000.0)
    world.inv("77", 1000, A)
    world.inv("77", 1000, B)
    first = now(world)
    mine = by(desk, first, prpo=str([A, B][gone]))
    desk.choose(M, mine.id, {"on": False}, first)
    del world.invoices[gone]
    later = now(world)
    r = by(desk, later, number="77")
    assert r.on and r.match == "Check" and "cannot tell" in " ".join(r.notes)
    assert said(desk, later, "77", "left out")
    act = desk.choose(M, r.id, {"on": False}, later)  # chosen again: that ends it
    assert not by(desk, later, number="77").on and not said(desk, later, "left out")
    desk.activity.undo(act.id)
    assert by(desk, later, number="77").on and said(desk, later, "77", "left out")


@pytest.mark.parametrize("change, words", [
    ({"on": False}, "left out"), ({"on": True}, "included"), ({"amount": 400}, "amount $400.00"),
    ({"coding": {"gl": "604000", "cost": "12790100"}}, "coding 604000 / 12790100"),
])  # fmt: skip
@pytest.mark.parametrize("cell, value", [("Invoice #", "78"), ("Vendor Name", "Orchard Staffing")])
def test_every_choice_that_fits_no_invoice_is_named(desk, world, change, words, cell, value):
    world.inv("77", 1000)
    world.invoices[0]["Vendor ID"] = None
    first = now(world)
    act = desk.choose(M, by(desk, first, amount=1000).id, change, first)
    assert not said(desk, first, "not used")
    world.invoices[0][cell] = value
    later = now(world)
    assert said(desk, later, "Halden Fiber 77", words)
    assert by(desk, later, amount=1000).to_accrue == 1000
    desk.activity.undo(act.id)
    assert not said(desk, later, "not used")


def test_a_row_without_a_number_keeps_its_choice_only_when_nothing_changed(desk, world):
    world.inv(None, 100)
    first = now(world)
    desk.choose(M, by(desk, first, amount=100).id, {"on": False}, first)
    desk.choose(M, by(desk, first, amount=100).id, {"coding": {"gl": "604000", "cost": ""}}, first)
    world.inv("5", 30)
    world.invoices.reverse()
    assert not by(desk, now(world), amount=100).on
    world.invoices[1]["Invoice #"] = "77"
    world.inv(None, 250)
    later = now(world)
    r = by(desk, later, amount=250)
    assert r.on and r.lines[0].coding is None
    assert said(desk, later, "without an invoice number", "$100.00", "left out", "coding 604000")


def test_the_next_month_offers_only_the_coding_that_counts(desk, world, make):
    world.inv("77", 1000)
    inputs = now(world)
    one = by(desk, inputs, number="77").id
    desk.choose(M, one, {"coding": {"gl": "604000", "cost": "12790100"}}, inputs)
    ((_, old),) = desk.store.load()[M].items()
    new = old.choice.model_copy(update={"coding": AccrualCoding(gl="616000", wbs="1391-1")})
    desk.store.put(M, "other", old.model_copy(update={"choice": new}))  # by another window
    (r,) = [r for r in desk.month("2027-01", inputs).rows if r.number == "77"]
    offered = [o.coding.gl for o in r.lines[0].options]
    assert "616000" in offered and "604000" not in offered
    for there in (inputs.invoices, []):  # also when a new year's tracker does not have it
        kept = desk.store.load()
        (x,) = _in_force(kept[M], Invoices(there))
        assert x.choice.coding.gl == "616000"


def saved(number="77") -> NewInvoice:
    """In New Invoices, saved, not in the tracker."""
    values = {"company": "1391 - US", "vendor": "Halden Fiber", "number": number,
              "invoice_date": "2026-12-01", "currency": "USD", "amount": 1000.0}  # fmt: skip
    return NewInvoice(id="abc", pdf_name="a.pdf", state="enter",
                      **{k: Field(value=v, origin="typed") for k, v in values.items()})  # fmt: skip


@pytest.mark.parametrize("change", ["restored", "typed"])
def test_an_old_choice_does_not_come_back(desk, world, change):
    waiting = now(world, saved())
    desk.choose(M, "new|abc", {"amount": 400}, waiting)
    world.inv("77", 1000)
    world.invoices[0]["Vendor ID"] = None
    listed = now(world)
    r = by(desk, listed, number="77")
    assert r.to_accrue == 400
    want = 1000 if change == "restored" else 500
    act = desk.choose(M, r.id, {"amount": None if change == "restored" else 500}, listed)
    assert by(desk, listed, number="77").to_accrue == want
    world.invoices[0]["Vendor ID"] = HALDEN
    later = now(world)
    assert by(desk, later, number="77").id != r.id
    assert by(desk, later, number="77").to_accrue == want
    desk.activity.undo(act.id)  # it works, though the id is another one
    assert by(desk, later, number="77").to_accrue == 400


# -- two windows -------------------------------------------------------------------------------
def test_a_save_keeps_what_another_window_saved_meanwhile(make, world):
    world.inv("77", 1000)
    inputs = now(world)
    a, b = make(), make()
    one = by(a, inputs, number="77").id
    real, calls = a._month, []

    def slow(*args, **kw):
        out = real(*args, **kw)
        if not calls:
            calls.append(1)
            b.choose(M, one, {"amount": 400}, inputs)  # while A is calculating
        return out

    a._month = slow
    act = a.choose(M, one, {"on": False}, inputs)
    r = by(b, inputs, number="77")
    assert (r.to_accrue, r.on) == (400, False)
    a.activity.undo(act.id)
    r = by(b, inputs, number="77")
    assert (r.to_accrue, r.on) == (400, True)


# -- the files ---------------------------------------------------------------------------------
def test_a_crash_before_history_leaves_a_choice_that_can_be_changed(make, world):
    world.inv("77", 1000)
    inputs = now(world)
    a = make()
    one = by(a, inputs, number="77").id

    def crash(*_, **__):
        raise KeyboardInterrupt

    a.activity.add = crash
    with pytest.raises(KeyboardInterrupt):
        a.choose(M, one, {"amount": 400}, inputs)
    b = make()
    assert by(b, inputs, number="77").to_accrue == 400 and b.activity.load() == []
    act = b.choose(M, one, {"amount": None}, inputs)
    assert by(b, inputs, number="77").to_accrue == 1000
    b.activity.undo(act.id)
    assert by(b, inputs, number="77").to_accrue == 400


def test_a_locked_file_saves_nothing_and_says_so(make, world, folder, monkeypatch):  # noqa: F811
    world.inv("77", 1000)
    inputs = now(world)
    a = make()
    one = by(a, inputs, number="77").id
    a.choose(M, one, {"amount": 400}, inputs)
    before = (folder / NAME).read_bytes()
    monkeypatch.setattr(a.store.doc.area, "sleep", lambda _: None)

    def locked(*_, **__):
        raise PermissionError(13, "in use")

    monkeypatch.setattr("ap.io.safe.os.replace", locked)
    with pytest.raises(APError, match="nothing was saved|not saved"):
        a.choose(M, one, {"on": False}, inputs)
    monkeypatch.undo()
    assert (folder / NAME).read_bytes() == before
    r = by(a, inputs, number="77")
    assert (r.on, r.to_accrue) == (True, 400) and len(a.activity.load()) == 1


# -- through the bridge --------------------------------------------------------------------------
def test_refused_exports_are_never_used(ready):  # noqa: F811
    ws = ready._current()
    was = ready.accrual()["accrual"]
    path = next(p for p in ready.home.rglob("*.xlsx") if "purchase order list" in p.name.lower())
    wb = openpyxl.load_workbook(path)
    sheet = wb.worksheets[0]
    sheet.delete_rows(5, sheet.max_row)
    wb.save(path)
    ready.refresh()
    ws.wait(90)
    with pytest.raises(APError, match="were not used"):
        ws.refresh_now()
    ws.accruals._made = None  # worked out again, as after a mark
    assert ready.accrual()["accrual"]["totals"] == was["totals"]
    ws._known = None  # New Invoices reads the same copies, as after a change in Settings
    ws.new_invoices()
    assert len(ws._known.po) > 10


def test_the_tracker_of_a_failed_refresh_is_not_used_either(ready):  # noqa: F811
    ws = ready._current()
    was = ready.accrual()["accrual"]
    tracker = ws.folders.tracker(date(2026, 12, 22))
    wb = openpyxl.load_workbook(tracker)
    wb["AP Invoices"].delete_rows(6, 40)
    wb.save(tracker)
    for p in ready.home.rglob("*.xlsx"):
        if "material documents" in p.name.lower():
            p.write_bytes(b"not a workbook")
    ready.refresh()
    ws.wait(90)
    ws.accruals._made = None
    assert ready.accrual()["accrual"]["rows"] == was["rows"]


def test_what_was_saved_is_said_as_saved_when_the_month_fails(ready, monkeypatch):  # noqa: F811
    one = row(ready.accrual(), "HF34544")
    ws = ready._current()

    def fails(*_):
        raise APError("not_ready", "AP is reading the tracker. Try again in a moment.")

    with monkeypatch.context() as m:
        m.setattr(ws, "accrual_page", fails)
        got = ready.choose_accrual(M, one["id"], {"on": False})
    assert got["act"] and "accrual" not in got
    assert not row(ready.accrual(), "HF34544")["on"]


# -- the copy ----------------------------------------------------------------------------------
@pytest.mark.parametrize("text", ['"Halden" Ltd', '5" pipe', '"', 'a\t"b"\r\nc', '="x"'])
def test_a_quote_never_swallows_the_next_cells(text):
    month = odd()
    month.rows[0].vendor = text
    copied = accrual_table.as_text(accrual_table.table(month))
    lines = list(csv.reader(io.StringIO(copied), "excel-tab"))
    assert len(lines) == 2 and len(lines[1]) == 14
    want = " ".join(text.split())
    assert lines[1][2] == (f"'{want}" if want[0] == "=" else want)
    assert lines[1][3] == "10-2026"


def test_the_file_says_whose_choice_it_is(desk, world, folder):  # noqa: F811
    world.inv("77", 1000)
    inputs = now(world)
    act = desk.choose(M, by(desk, inputs, number="77").id, {"amount": 400}, inputs)
    desk.activity.undo(act.id)
    ((_, one),) = json.loads((folder / NAME).read_text(encoding="utf-8"))["months"][M].items()
    assert one["choice"] == {} and one["who"]["number"] == "77"
    assert (one["who"]["company"], one["who"]["vendor"]) == ("1391", "Halden Fiber")
