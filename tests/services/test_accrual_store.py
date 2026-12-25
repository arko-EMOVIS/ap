"""The choices for the month's accrual: kept, never lost, and taken back from History."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta

import pytest

from ap.accrual import accrue
from ap.accrual_desk import AccrualDesk, Inputs, default_month, shifted, typed_coding
from ap.accrual_model import AccrualChoice, AccrualCoding
from ap.accrual_store import NAME, AccrualStore, Kept, Outdated, earlier
from ap.accrual_who import Who
from ap.activity import Activity
from ap.engine import review
from ap.errors import APError
from ap.io.safe import WriteArea

from ..engine.world import HALDEN, World
from .test_accrual import CC, GL, GL2, WBS, A, order

M = "2026-12"
ID = f"77|{HALDEN}"
NOW = datetime(2026, 12, 22, 9, 30, tzinfo=UTC)
CODE = AccrualCoding(gl=GL2, cost_center=CC)


class Clock:
    def __init__(self):
        self.at = NOW

    def __call__(self):
        self.at += timedelta(minutes=1)
        return self.at


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def folder(tmp_path):
    out = tmp_path / "data"
    out.mkdir()
    return out


@pytest.fixture
def make(folder, clock):
    def one() -> AccrualStore:
        return AccrualStore(WriteArea(folder), folder, folder / "Backups", now=clock)

    return one


def kept(clock, **choice) -> Kept:
    who = Who(id="77|1", company="1391", vendor_id="1", vendor="Halden", number="77", amount=10,
              currency="USD")  # fmt: skip
    return Kept(at=clock(), who=who, choice=AccrualChoice(amount_was=10, **choice))


def chosen(store, month=M) -> AccrualChoice:
    (one,) = store.load()[month].values()
    return one.choice


# -- the file ----------------------------------------------------------------------------------
def test_a_choice_is_read_again_by_another_window(make, clock):
    one, two = make(), make()
    one.put(M, "a", kept(clock, on=False))
    two.put(M, "b", kept(clock, amount=5))
    two.put("2026-11", "a", kept(clock, coding=CODE))
    got = one.load()
    assert got[M]["a"].choice.on is False and got[M]["b"].choice.amount == 5
    assert got["2026-11"]["a"].choice.coding == CODE


def test_a_file_that_cannot_be_read_is_set_aside_and_said(make, clock, folder):
    (folder / NAME).write_text("{ not json", encoding="utf-8")
    store = make()
    assert store.load() == {}
    store.put(M, "a", kept(clock, on=True))
    assert store.warnings
    assert any(p.read_text(encoding="utf-8") == "{ not json" for p in folder.rglob("*.json"))
    assert store.load()[M]["a"].choice.on is True


def test_an_entry_ap_does_not_understand_stays_in_the_file(make, clock, folder):
    odd = {"at": "2026-12-01T00:00:00Z", "choice": {"colour": "red"}}
    raw = {"version": 1, "later": 1, "months": {M: {"a": odd, "b": 7}, "x": {}}}
    (folder / NAME).write_text(json.dumps(raw), encoding="utf-8")
    store = make()
    assert store.load() == {M: {}}
    store.put(M, "c", kept(clock, on=True))
    now = json.loads((folder / NAME).read_text(encoding="utf-8"))
    assert now["months"][M]["a"] == odd and now["months"][M]["b"] == 7 and now["later"] == 1


def test_the_newer_of_a_conflict_copy_counts(make, clock, folder):
    store = make()
    early, old = kept(clock, on=True), kept(clock, amount=1)
    store.put(M, "a", early)
    store.put(M, "b", old)
    copy = json.loads((folder / NAME).read_text(encoding="utf-8"))
    copy["months"][M]["a"]["at"] = "2026-12-22T12:00:00Z"
    copy["months"][M]["a"]["choice"]["on"] = False
    copy["months"][M]["b"]["at"] = "2026-12-22T01:00:00Z"
    copy["months"][M]["b"]["choice"]["amount"] = 2
    copy["months"][M]["c"] = copy["months"][M]["b"]
    (folder / "ap-accrual-PC2.json").write_text(json.dumps(copy), encoding="utf-8")
    (folder / "ap-accrual-PC3.json").write_text("[]", encoding="utf-8")
    got = store.load()[M]
    assert got["a"].choice.on is False and got["b"].choice.amount == 1
    assert got["c"].choice.amount == 2
    # taken back here: the copy does not bring it back, though its clock was ahead
    store.put(M, "a", kept(clock))
    assert store.load()[M]["a"].empty


def test_a_change_is_refused_when_another_window_was_first(make, clock):
    store = make()
    store.put(M, "a", kept(clock, on=False))
    with pytest.raises(Outdated):
        store.put(M, "a", kept(clock), lambda now: now["a"].choice.on is True)
    assert store.load()[M]["a"].choice.on is False


def test_earlier_months_give_their_codings(make, clock):
    store = make()
    store.put("2026-11", "a", kept(clock, coding=CODE))
    store.put("2026-10", "a", kept(clock, coding=CODE, on=False))
    store.put("2026-11", "b", kept(clock, amount=3))
    store.put(M, "a", kept(clock, coding=CODE))
    some = {m: list(x.values()) for m, x in store.load().items()}
    (one,) = earlier(some, M)
    assert (one.month, one.number, one.amount, one.lines[0].coding) == ("2026-11", "77", 10, CODE)
    assert earlier(some, "2026-10") == []


# -- choosing, on the real calculation ------------------------------------------------------------
@pytest.fixture
def world(tmp_path):
    (tmp_path / "w").mkdir()
    w = World(tmp_path / "w")
    order(w, A, 1000.0, wbs=WBS)
    w.inv("77", 1000, A)
    return w


@pytest.fixture
def desk(folder, clock):
    area = WriteArea(folder)
    activity = Activity(area, folder, folder / "Backups", now=clock)
    out = AccrualDesk(area, folder, folder / "Backups", activity, now=clock)
    activity.undoers["accrual"] = out.undo
    return out


@pytest.fixture
def inputs(world):
    read = world.input()
    return Inputs(read, invoices=review(read, lambda _: None).invoices)


def row(desk, inputs, month=M):
    (r,) = [r for r in desk.month(month, inputs).rows if r.number == "77"]
    return r


def test_the_same_answer_as_the_calculation_and_one_matching(desk, inputs):
    plain = accrue(inputs.read, M)
    assert desk.month(M, inputs) == plain
    desk.choose(M, ID, {"on": False}, inputs)
    desk.choose(M, ID, {"amount": 400}, inputs)
    choices = {ID: chosen(desk.store)}
    assert desk.month(M, inputs) == accrue(inputs.read, M, choices)
    assert desk.matched == 1
    marked = Inputs(inputs.read.model_copy(update={"marks": {}, "today": date(2026, 12, 30)}),
                    invoices=inputs.invoices)  # fmt: skip
    desk.month(M, marked)
    assert desk.matched == 2


@pytest.mark.parametrize("change", [
    {"on": False}, {"amount": 400.5}, {"coding": {"gl": GL2, "cost": CC}},
    {"part": "invoice", "coding": {"gl": GL2, "wbs": "", "cost_center": CC}},
    {"lines": [{"amount": 600, "coding": {"gl": GL, "cost": WBS}},
               {"amount": 400, "coding": {"gl": GL2, "cost": CC}}]},
])  # fmt: skip
def test_every_choice_is_in_history_and_goes_back(desk, inputs, change):
    before = row(desk, inputs)
    act = desk.choose(M, ID, change, inputs)
    after = row(desk, inputs)
    assert after != before
    assert act.kind == "accrual" and act.text.startswith("Accrual December 2026, ")
    assert " 77: " in act.text
    assert desk.choose(M, ID, change, inputs) is None  # nothing new to say
    desk.activity.undo(act.id)
    assert row(desk, inputs) == before
    desk.undo(act.undo)  # a second time changes nothing


def test_undo_in_order_and_not_over_a_newer_one(desk, inputs):
    one = desk.choose(M, ID, {"amount": 400}, inputs)
    two = desk.choose(M, ID, {"on": False}, inputs)
    with pytest.raises(APError, match="newer one first"):
        desk.activity.undo(one.id)
    desk.activity.undo(two.id)
    assert row(desk, inputs).on and row(desk, inputs).to_accrue == 400
    desk.activity.undo(one.id)
    assert row(desk, inputs).to_accrue == 1000


def test_undo_keeps_what_another_window_chose_since(desk, inputs, make, clock):
    act = desk.choose(M, ID, {"amount": 400}, inputs)
    other = make()
    ((key, one),) = other.load()[M].items()
    other.put(M, key, one.model_copy(update={"choice": AccrualChoice(amount=7)}))
    with pytest.raises(APError, match="changed again"):
        desk.activity.undo(act.id)
    assert chosen(desk.store).amount == 7


def now(world) -> Inputs:
    read = world.input()
    return Inputs(read, invoices=review(read, lambda _: None).invoices)


def test_a_choice_keeps_what_the_row_said(desk, inputs):
    desk.choose(M, ID, {"amount": 400}, inputs)
    ((_, one),) = desk.store.load()[M].items()
    c, who, r = one.choice, one.who, row(desk, inputs)
    assert (c.amount_was, c.gr_was, c.currency_was, c.credits_was) == (
        r.amount, r.gr, r.currency, r.credits)  # fmt: skip
    assert (who.id, who.company, who.vendor_id, who.vendor, who.number, who.amount) == (
        r.id, r.company, r.vendor_id, r.vendor, r.number, r.amount)  # fmt: skip
    assert None not in (c.gr_was, c.credits_was, c.currency_was)


@pytest.mark.parametrize("change", [
    {"amount": 400}, {"lines": [{"amount": 600, "coding": {"gl": GL, "cost": WBS}},
                                {"amount": 400, "coding": {"gl": GL2, "cost": CC}}]},
])  # fmt: skip
def test_a_gr_after_a_typed_amount_is_check_until_a_person_looks(desk, inputs, world, change):
    desk.choose(M, ID, change, inputs)
    world.pos.clear()
    order(world, A, 1000.0, wbs=WBS, received=300.0)
    world.gr(A, 300.0)
    later = now(world)
    r = row(desk, later)
    assert (r.gr, r.to_accrue, r.match) == (300, 700, "Check")
    assert any("when you chose" in n for n in r.notes)
    desk.choose(M, ID, {"on": False}, later)  # a tick says nothing about the amount
    assert row(desk, later).match == "Check"
    act = desk.choose(M, ID, {"amount": 400}, later)  # the same amount, said again
    r = row(desk, later)
    assert (r.to_accrue, r.match) == (400, "Matched") and not any("chose" in n for n in r.notes)
    desk.activity.undo(act.id)
    assert row(desk, later).match == "Check"


def test_the_next_month_offers_the_coding(desk, inputs):
    desk.choose("2026-12", ID, {"coding": {"gl": GL2, "cost": CC}}, inputs)
    later = row(desk, inputs, "2027-01")
    assert CODE in [o.coding for o in later.lines[0].options]
    assert later.lines[0].coding.gl == GL  # the PO still decides


def test_a_split_has_to_add_up(desk, inputs):
    line = {"amount": 600, "coding": {"gl": GL, "cost": WBS}}
    with pytest.raises(APError, match=r"\$400.00 less"):
        desk.choose(M, ID, {"lines": [line]}, inputs)
    with pytest.raises(APError, match=r"\$200.00 more"):
        desk.choose(M, ID, {"lines": [line, line]}, inputs)
    assert desk.store.load() == {}


@pytest.mark.parametrize("change", [
    {"amount": "5"}, {"amount": float("nan")}, {"amount": True}, {"on": 1}, {"coding": 5},
    {"coding": {"gl": "", "cost": CC}}, {"coding": {"gl": "=1+1", "cost": ""}},
    {"coding": {"gl": GL, "cost": "a\tb"}}, {"coding": {"gl": GL, "other": "x"}},
    {"part": "nobody", "coding": None}, {"lines": {"a": 1}}, {"net": "invoice", "onto": "invoice"},
    {"what": 1}, {},
])  # fmt: skip
def test_what_is_not_a_choice_is_refused(desk, inputs, change):
    with pytest.raises(APError):
        desk.choose(M, ID, change, inputs)
    assert desk.store.load() == {}


def test_a_wrong_month_or_invoice_is_refused(desk, inputs):
    for month, one in (("2026-13", ID), ("x", ID), (M, "nobody")):
        with pytest.raises(APError):
            desk.choose(month, one, {"on": True}, inputs)


def test_the_choice_goes_along_when_the_vendor_gets_an_id(desk, inputs, make, clock):
    was = Who(id="77|", company="1391", vendor=inputs.invoices[0].vendor, number="77", amount=1000)
    make().put(M, "x", Kept(at=clock(), who=was, choice=AccrualChoice(amount=400)))
    assert row(desk, inputs).to_accrue == 400


def test_the_months():
    assert default_month(date(2027, 1, 10)) == "2026-12"
    assert default_month(date(2027, 1, 11)) == "2027-01"
    assert shifted("2026-01", -1) == "2025-12" and shifted("2026-12", 1) == "2027-01"
    assert typed_coding({"gl": GL, "cost": WBS}) == AccrualCoding(gl=GL, wbs=WBS)
    assert typed_coding({"gl": GL, "cost": CC}) == AccrualCoding(gl=GL, cost_center=CC)
