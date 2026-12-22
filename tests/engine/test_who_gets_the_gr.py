"""Three rules on who gets a GR that is not clearly for one invoice."""

from __future__ import annotations

import datetime as dt
from itertools import permutations

import pytest

from ap.model import Mark

from .test_sure_yes import grs
from .world import HALDEN, change, invoice

PO, PO2 = 4500111222, 4500111333
AUG, SEP, OCT = (dt.date(2026, m, 1) for m in (8, 9, 10))
NOV, DEC = dt.date(2026, 11, 1), dt.date(2026, 12, 1)
YES, MAYBE = ("Yes", True), ("Yes", False)


# -- the only invoice waiting, and a GR bigger than it --------------------
def test_a_bigger_gr_for_the_only_invoice_is_a_suggestion(world):
    world.po(PO, 50000, 5000)
    world.gr(PO, 5000)
    row = world.inv("A-7001", 1000, str(PO))
    rev = world.run()
    assert grs(rev) == {row: MAYBE}
    assert "This is the only invoice waiting on the PO" in change(rev, "GR").why
    assert invoice(rev, "A-7001").stage != "ready"


@pytest.mark.parametrize(
    ("amount", "ref", "answer"),
    [
        (5000, "A-7001", YES),  # it names the invoice
        (1000, "", YES),
        (1004, "", YES),  # within the tolerance
        (1006, "", MAYBE),
        (996, "", YES),
        (400, "", ("Partial", True)),
    ],
)
def test_a_gr_that_fits_or_names_the_only_invoice_is_unchanged(world, amount, ref, answer):
    world.po(PO, 50000, amount)
    world.gr(PO, amount, ref=ref)
    row = world.inv("A-7001", 1000, str(PO))
    assert grs(world.run()) == {row: answer}


# -- a credit memo that names no invoice --------------------
NAMELESS = "The credit memo does not say which invoice it is for."


@pytest.mark.parametrize("ref", ["", "A-7001"])
def test_a_yes_that_needs_a_nameless_credit_memo_is_a_suggestion(world, ref):
    world.po(PO, 50000, 900)
    world.gr(PO, 900, ref=ref)
    row = world.inv("A-7001", 1000, str(PO), date=NOV)
    world.inv("CR 9000", -100, str(PO), date=DEC)
    rev = world.run()
    assert grs(rev) == {row: MAYBE}
    assert NAMELESS in change(rev, "GR", row).why


def test_a_credit_memo_that_names_its_invoice_stays_sure(world):
    world.po(PO, 50000, 900)
    world.gr(PO, 900)
    row = world.inv("A-7001", 1000, str(PO), date=NOV)
    world.inv("A-7001-CR", -100, str(PO), date=DEC)
    assert grs(world.run()) == {row: YES}


@pytest.mark.parametrize("ref", ["", "A-7001"])
def test_a_nameless_credit_memo_does_not_weaken_a_gr_for_all_of_it(world, ref):
    world.po(PO, 50000, 1000)
    world.gr(PO, 1000, ref=ref)
    row = world.inv("A-7001", 1000, str(PO), date=NOV)
    world.inv("CR 9000", -100, str(PO), date=DEC)
    assert grs(world.run()) == {row: YES}


def test_a_nameless_credit_memo_makes_no_new_rival(world):
    world.po(PO, 50000, 1900)
    world.gr(PO, 1000)
    world.gr(PO, 900, day=NOV)
    a = world.inv("A-7001", 1000, str(PO), date=OCT)
    b = world.inv("B-8002", 900, str(PO), date=NOV)
    world.inv("CR 9000", -100, str(PO), date=DEC)
    assert grs(world.run()) == {a: YES, b: YES}


def test_a_bigger_gr_is_not_blamed_on_the_credit_memo(world):
    world.po(PO, 50000, 5000)
    world.gr(PO, 5000)
    row = world.inv("A-7001", 1000, str(PO), date=NOV)
    world.inv("CR 9000", -100, str(PO), date=DEC)
    rev = world.run()
    assert grs(rev) == {row: MAYBE}
    assert NAMELESS not in change(rev, "GR", row).why


@pytest.mark.parametrize(("credit", "answer"), [("CR 9000", MAYBE), ("A-7001-CR", YES)])
def test_a_batch_that_needs_the_credit_memo(world, credit, answer):
    world.po(PO, 50000, 1400)
    world.gr(PO, 1400)
    a = world.inv("A-7001", 1000, str(PO), date=OCT)
    b = world.inv("B-8002", 500, str(PO), date=NOV)
    world.inv(credit, -100, str(PO), date=DEC)
    rev = world.run()
    assert grs(rev) == {a: answer, b: answer}
    assert (NAMELESS in change(rev, "GR", b).why) == (answer == MAYBE)


def test_a_batch_before_the_credit_memo_stays_sure(world):
    world.po(PO, 50000, 1500)
    world.gr(PO, 1500)
    a = world.inv("A-7001", 1000, str(PO), date=OCT)
    b = world.inv("B-8002", 500, str(PO), date=NOV)
    world.inv("CR 9000", -100, str(PO), date=DEC)
    assert grs(world.run()) == {a: YES, b: YES}


def test_a_ready_row_with_a_nameless_credit_memo_is_left_alone(world):
    world.po(PO, 50000, 900)
    world.gr(PO, 900)
    world.inv("A-7001", 1000, str(PO), "Yes", date=NOV)
    world.inv("CR 9000", -100, str(PO), date=DEC)
    rev = world.run()
    assert grs(rev) == {} and invoice(rev, "A-7001").stage == "ready"


# -- a monthly PO, and a GR that names the newer of two equal invoices --------------------
def lease(world, *, text="Monthly lease", paid=(1000,), received=1000, po=PO):
    world.po(po, 50000, received + sum(paid), sum(paid), text=text)
    for k, amount in enumerate(paid):
        world.gr(po, amount, day=AUG, ref=f"R-90{k}1")
        world.inv(f"R-90{k}1", amount, str(po), "Yes", date=AUG, recorded=SEP)


def test_the_same_amount_every_month_goes_to_the_oldest(world):
    lease(world)
    world.gr(PO, 1000, ref="B-8002")
    old = world.inv("A-7001", 1000, str(PO), date=NOV)
    world.inv("B-8002", 1000, str(PO), date=DEC)
    rev = world.run()
    assert grs(rev) == {old: MAYBE}
    why = change(rev, "GR", old).why
    assert "names B-8002" in why and "same amount every month" in why
    new = invoice(rev, "B-8002")
    assert "Older Invoice First" in new.flags and new.stage == "waiting_gr"
    assert "GR Names Another Invoice" not in new.flags


def test_where_the_gr_went_is_said_on_the_invoice_it_names(world):
    lease(world)
    world.gr(PO, 1000, ref="B-8002")
    world.inv("A-7001", 1000, str(PO), date=NOV)
    new = world.inv("B-8002", 1000, str(PO), "Yes?", date=DEC)
    assert "suggested for A-7001" in change(world.run(), "GR", new).why


@pytest.mark.parametrize("old, new, paid", [
    (1000, 1000, ()),  # no earlier invoice to compare with
    (1000, 1000, (1000, 1100)),  # one earlier invoice differs
    (1010, 1000, (1000,)),
    (1000, 1010, (1010,)),
])  # fmt: skip
def test_amounts_that_differ_leave_the_gr_with_the_invoice_it_names(world, old, new, paid):
    lease(world, paid=paid, received=new)
    world.gr(PO, new, ref="B-8002")
    world.inv("A-7001", old, str(PO), date=NOV)
    row = world.inv("B-8002", new, str(PO), date=DEC)
    assert grs(world.run()) == {row: YES}


def test_a_third_waiting_invoice_that_differs_leaves_it_too(world):
    lease(world)
    world.gr(PO, 1000, ref="B-8002")
    world.inv("A-7001", 1000, str(PO), date=NOV)
    row = world.inv("B-8002", 1000, str(PO), date=DEC)
    world.inv("C-9003", 700, str(PO), date=DEC)
    assert grs(world.run()) == {row: YES}


def test_an_amount_within_the_tolerance_is_the_same(world):
    lease(world, paid=(1003,))
    world.gr(PO, 1000, ref="B-8002")
    old = world.inv("A-7001", 1002, str(PO), date=NOV)
    world.inv("B-8002", 1000, str(PO), date=DEC)
    assert grs(world.run()) == {old: MAYBE}


def test_a_po_that_is_not_monthly_keeps_the_name(world):
    lease(world, text="Fiber parts")
    world.gr(PO, 1000, ref="B-8002")
    world.inv("A-7001", 1000, str(PO), date=NOV)
    row = world.inv("B-8002", 1000, str(PO), date=DEC)
    assert grs(world.run()) == {row: YES}


@pytest.mark.parametrize("ref", ["A-7001", ""])
def test_enough_grs_leave_each_invoice_its_own(world, ref):
    lease(world, received=2000)
    world.gr(PO, 1000, ref="B-8002", day=NOV)
    world.gr(PO, 1000, ref=ref, day=DEC)
    a = world.inv("A-7001", 1000, str(PO), date=NOV)
    b = world.inv("B-8002", 1000, str(PO), date=DEC)
    assert grs(world.run()) == {a: YES, b: YES}


def test_one_short_of_enough_takes_only_the_newest(world):
    lease(world, received=2000)
    world.gr(PO, 1000, ref="B-8002")
    world.gr(PO, 1000, ref="C-9003")
    a = world.inv("A-7001", 1000, str(PO), date=OCT)
    b = world.inv("B-8002", 1000, str(PO), date=NOV)
    world.inv("C-9003", 1000, str(PO), date=DEC)
    assert grs(world.run()) == {a: MAYBE, b: YES}


@pytest.mark.parametrize("dates", [(NOV, NOV), (None, DEC), (DEC, NOV)])
def test_only_an_invoice_that_is_surely_older_gets_it(world, dates):
    lease(world)
    world.gr(PO, 1000, ref="B-8002")
    world.inv("A-7001", 1000, str(PO), date=dates[0])
    row = world.inv("B-8002", 1000, str(PO), date=dates[1])
    assert grs(world.run()) == {row: YES}


def test_an_older_suggestion_marked_wrong_gives_the_gr_back(world):
    lease(world)
    world.gr(PO, 1000, ref="B-8002")
    old = world.inv("A-7001", 1000, str(PO), date=OCT)
    row = world.inv("B-8002", 1000, str(PO), date=DEC)
    first = world.run()
    assert grs(first) == {old: MAYBE}
    world.marks[change(first, "GR", old).key] = Mark(status="wrong", at=dt.datetime(2026, 12, 17))
    assert grs(world.run()) == {row: YES}
    world.inv("A-7002", 1000, str(PO), date=NOV)  # nor is it offered to the next one
    assert grs(world.run()) == {row: YES}


def test_a_ready_row_keeps_the_gr_that_names_it(world):
    lease(world)
    world.gr(PO, 1000, ref="B-8002")
    world.inv("A-7001", 1000, str(PO), date=NOV)
    world.inv("B-8002", 1000, str(PO), "Yes", date=DEC)
    rev = world.run()
    assert grs(rev) == {} and invoice(rev, "B-8002").stage == "ready"


def test_a_gr_that_names_a_recorded_invoice_is_as_before(world):
    lease(world)
    world.gr(PO, 1000, ref="R-9001", day=NOV)
    row = world.inv("A-7001", 1000, str(PO), date=NOV)
    assert grs(world.run()) == {row: MAYBE}


def test_the_order_of_the_rows_does_not_matter(tmp_path):
    from .world import World

    rows = [("A-7001", OCT), ("B-8002", NOV), ("C-9003", DEC)]
    seen = set()
    for k, order in enumerate(permutations(rows)):
        (tmp_path / str(k)).mkdir()
        world = World(tmp_path / str(k))
        lease(world)
        world.gr(PO, 1000, ref="C-9003")
        named = {world.inv(n, 1000, str(PO), date=d, vendor=HALDEN): n for n, d in order}
        seen.add(tuple(sorted((named[r], a) for r, a in grs(world.run()).items())))
    assert seen == {(("A-7001", MAYBE),)}
