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
SHORT, NONE = ("Partial", False), ("No", False)  # may be more with a credit memo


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


# -- the review of these rules: each case in every order of its rows --------------------
def every_order(tmp_path, build, look):
    """What ``look`` sees, for each order of the invoices that ``build`` enters."""
    from .world import World

    seen = []
    count = len(_built(World, tmp_path, "0", build).invoices)
    for k, order in enumerate(permutations(range(count))):
        world = _built(World, tmp_path, str(k + 1), build)
        world.invoices = [world.invoices[n] for n in order]
        seen.append(look(world.run()))
    assert all(x == seen[0] for x in seen)
    return seen[0]


def _built(make, tmp_path, name, build):
    (tmp_path / name).mkdir()
    world = make(tmp_path / name)
    build(world)
    return world


def answers(rev):
    number = {i.row: i.number for i in rev.invoices}
    return {number[r]: a for r, a in grs(rev).items()}


def why(number):
    def look(rev):
        rows = [i.row for i in rev.invoices if i.number == number]
        return next((c.why for c in rev.changes if c.row in rows and c.field == "GR"), "")

    return look


def findings(rev, number):
    return " ".join(invoice(rev, number).findings)


def docs(rev):
    """The amounts of the GRs that count for each invoice."""
    number = {i.row: i.number for i in rev.invoices}
    found = {number[c.row]: [x.sap for x in c.checks if x.label == "Amount"] for c in rev.changes}
    return {n: x for n, x in found.items() if x}


def base(world, *, a="No", **more):
    lease(world)
    world.gr(PO, 1000, ref="B-2002")
    world.inv("A-1001", 1000, str(PO), a, date=NOV, **more)
    world.inv("B-2002", 1000, str(PO), date=DEC)


def test_accepting_the_older_invoice_does_not_turn_it_around(tmp_path):
    def look(rev):
        a, b = invoice(rev, "A-1001"), invoice(rev, "B-2002")
        said = "it counts for A-1001, which is older and Ready to Record" in " ".join(b.findings)
        return answers(rev), a.stage, b.stage, said

    want = ({}, "ready", "waiting_gr", True)
    assert every_order(tmp_path, lambda w: base(w, a="Yes"), look) == want


@pytest.mark.parametrize("third", [700, None])
def test_a_third_invoice_does_not_turn_an_accepted_one_around(tmp_path, third):
    def build(world):
        base(world, a="Yes")
        world.inv("C-3003", third, str(PO), date=DEC)

    assert every_order(tmp_path, build, answers) == {}


def test_a_ready_row_without_a_date_is_not_older(world):
    base(world, a="Yes")
    world.invoices[1]["Invoice Date"] = None
    assert answers(world.run())["B-2002"] == YES


@pytest.mark.parametrize("shown", [False, True])
@pytest.mark.parametrize("recorded", [dt.date(2026, 12, 15), dt.date(2026, 12, 18)])
def test_the_gr_of_a_recorded_older_invoice_is_not_used_again(tmp_path, shown, recorded):
    def build(world):
        base(world, a="Yes", recorded=recorded)
        if shown:
            world.pos[0] |= {"Invoiced amount": 2000, "Amount to invoice": 48000}

    assert every_order(tmp_path, build, answers).get("B-2002") != YES


def test_the_next_gr_after_the_older_one_is_recorded(world):
    base(world, a="Yes", recorded=dt.date(2026, 12, 15))
    world.gr(PO, 1000, ref="C-3003", day=dt.date(2026, 12, 17))
    world.inv("C-3003", 1000, str(PO), date=dt.date(2026, 12, 10))
    world.pos[0] |= {
        "Delivered amount": 3000,
        "Invoiced amount": 2000,
        "Amount to invoice": 48000,
        "Amount to deliver": 47000,
    }
    rev = world.run()
    assert answers(rev) == {"B-2002": MAYBE}  # by the new GR, not by the one that A used
    assert "names C-3003" in why("B-2002")(rev)


def test_a_held_suggestion_says_where_the_gr_goes(world):
    base(world)
    world.suggestions = []
    rev = world.run()
    a, b = invoice(rev, "A-1001"), invoice(rev, "B-2002")
    assert answers(rev) == {}
    assert a.next_step == "Check which invoice the GR is for"
    assert "will be suggested for A-1001 at Claude's next run" in " ".join(b.findings)


def test_a_held_suggestion_of_another_kind_does_not_ask_for_a_gr(world):
    world.po(PO, 50000, 5000)
    world.gr(PO, 5000)
    world.inv("A-1001", 1000, str(PO))
    world.po(PO2, 50000, 700)
    world.gr(PO2, 700)
    world.inv("B-2002", 700, str(PO2), cur=None)
    world.suggestions = []
    rev = world.run()
    assert invoice(rev, "A-1001").next_step == "Check which invoice the GR is for"
    assert invoice(rev, "B-2002").next_step == "Enter the currency in the tracker"


@pytest.mark.parametrize("credit", ["X-CR", "A-1001-CR", None])
def test_a_third_invoice_does_not_weaken_two_clear_ones(tmp_path, credit):
    def build(world):
        world.po(PO, 50000, 1900)
        world.gr(PO, 1000, day=NOV)
        world.gr(PO, 900, day=DEC)
        world.inv("A-1001", 1000, str(PO), date=OCT)
        world.inv("B-2002", 900, str(PO), date=NOV)
        world.inv("C-3003", 500, str(PO), date=DEC)
        if credit:
            world.inv(credit, -100, str(PO), date=DEC)

    look = every_order(tmp_path, build, lambda rev: (answers(rev), docs(rev)))
    assert look[0] == {"A-1001": YES, "B-2002": YES}
    assert look[1] == {"A-1001": ["$1,000.00"], "B-2002": ["$900.00"]}


def test_a_named_credit_memo_still_makes_one_gr_unclear(world):
    world.po(PO, 50000, 900)
    world.gr(PO, 900)
    world.inv("A-1001", 1000, str(PO), date=OCT)
    world.inv("B-2002", 900, str(PO), date=NOV)
    world.inv("A-1001-CR", -100, str(PO), date=DEC)
    assert set(answers(world.run()).values()) == {MAYBE}


def test_a_monthly_invoice_keeps_the_gr_of_its_full_amount(tmp_path):
    def build(world):
        world.po(PO, 50000, 1500, text="Monthly lease")
        world.gr(PO, 500, day=NOV)
        world.gr(PO, 1000, day=DEC)
        world.inv("A-1001", 1000, str(PO), date=OCT)
        world.inv("B-2002", 1000, str(PO), date=NOV)
        world.inv("X-CR", -500, str(PO), date=DEC)

    said, shown = every_order(tmp_path, build, lambda rev: (answers(rev), docs(rev)))
    assert said["A-1001"] == YES and shown["A-1001"] == ["$1,000.00"]


@pytest.mark.parametrize("ref", ["A-1001", ""])
def test_a_credit_memo_as_big_as_the_invoice(tmp_path, ref):
    def build(world):
        world.po(PO, 50000, 500)
        world.gr(PO, 500, ref=ref)
        world.inv("A-1001", 500, str(PO), date=OCT)
        world.inv("X-CR", -500, str(PO), date=DEC)

    assert every_order(tmp_path, build, answers) == {"A-1001": YES}


@pytest.mark.parametrize("blank", [{"cur": None}, {"vendor": None, "name": "Zebra Pumps"}])
def test_two_doubts_are_both_told(world, blank):
    lease(world)
    world.gr(PO, 1000, ref="B-2002")
    world.inv("A-1001", 1000, str(PO), date=NOV, **blank)
    world.inv("B-2002", 1000, str(PO), date=DEC)
    said = why("A-1001")(world.run())
    assert "The tracker has no" in said and "The GR names B-2002" in said


def test_a_nameless_credit_memo_does_not_make_the_months_differ(tmp_path):
    def build(world):
        base(world)
        world.inv("X-CR", -100, str(PO), date=DEC)

    said, text = every_order(tmp_path, build, lambda rev: (answers(rev), why("A-1001")(rev)))
    assert said == {"A-1001": MAYBE}
    assert "same amount every month" in text and NAMELESS not in text


def test_all_of_the_open_gr_with_a_part_of_a_line_is_not_sure(tmp_path):
    def build(world):
        world.po(PO, 50000, 2500, 1500)
        world.gr(PO, 1000, day=OCT, ref="A-7777")
        world.gr(PO, 700, day=NOV)
        world.gr(PO, 800, day=DEC)
        world.inv("R-9000", 1500, str(PO), "Yes", date=OCT, recorded=DEC)
        world.inv("C-3001", 1000, str(PO), date=NOV)

    assert every_order(tmp_path, build, answers).get("C-3001") != YES


def test_the_rest_of_one_large_gr_stays_sure(world):
    world.po(PO, 50000, 5000, 4000)
    world.gr(PO, 5000, day=OCT)
    world.inv("R-9000", 4000, str(PO), "Yes", date=OCT, recorded=DEC)
    world.inv("C-3001", 1000, str(PO), date=NOV)
    assert answers(world.run()) == {"C-3001": YES}


# -- a monthly PO, one invoice waiting, a bigger GR --------------------
@pytest.mark.parametrize(
    ("amounts", "ref", "answer"),
    [
        ((3000,), "", YES),
        ((2010,), "", YES),
        ((2500,), "", MAYBE),
        ((1100,), "", MAYBE),
        ((2500,), "A-1001", YES),
        ((1000, 700), "", YES),  # one GR is the invoice
        ((1004,), "", YES),
        ((600,), "", ("Partial", True)),
    ],
)
def test_a_bigger_gr_on_a_monthly_po(world, amounts, ref, answer):
    world.po(PO, 50000, sum(amounts), text="Monthly lease")
    for a in amounts:
        world.gr(PO, a, ref=ref)
    world.inv("A-1001", 1000, str(PO))
    assert answers(world.run()) == {"A-1001": answer}


def test_a_yes_that_is_short_without_the_nameless_credit_memo(tmp_path):
    """Without the credit, A gets the rest from a GR that is as much as B."""

    def build(world):
        world.po(PO, 50000, 1900, text="Monthly lease")
        world.gr(PO, 900, day=NOV, ref="A-1001")
        world.gr(PO, 1000, day=DEC)
        world.inv("A-1001", 1000, str(PO), date=OCT)
        world.inv("B-2002", 1000, str(PO), date=NOV)
        world.inv("X-CR", -100, str(PO), date=DEC)

    said, text = every_order(tmp_path, build, lambda rev: (answers(rev), why("A-1001")(rev)))
    assert said == {"A-1001": MAYBE, "B-2002": MAYBE} and NAMELESS in text


@pytest.mark.parametrize("ref", ["B-2002", ""])
@pytest.mark.parametrize("text", ["Fiber parts", "Monthly lease"])
def test_a_nameless_credit_memo_goes_to_the_invoice_that_needs_it(tmp_path, ref, text):
    def build(world):
        world.po(PO, 50000, 1400, text=text)
        world.gr(PO, 500, day=NOV, ref="A-1001")
        world.gr(PO, 900, day=DEC, ref=ref)
        world.inv("A-1001", 500, str(PO), date=OCT)
        world.inv("B-2002", 1000, str(PO), date=NOV)
        world.inv("X-CR", -100, str(PO), date=DEC)

    said, a, b, cr = every_order(
        tmp_path,
        build,
        lambda rev: (
            answers(rev),
            findings(rev, "A-1001"),
            why("B-2002")(rev) + findings(rev, "B-2002"),
            findings(rev, "X-CR"),
        ),
    )
    assert said == {"A-1001": YES, "B-2002": MAYBE}
    assert NAMELESS in b and "X-CR" in b and "X-CR" not in a
    assert "B-2002" in cr


@pytest.mark.parametrize("first", ["Yes", "No"])
def test_a_yes_in_the_tracker_that_needs_the_nameless_credit_memo_stays(world, first):
    world.po(PO, 50000, 1400)
    world.gr(PO, 500, day=NOV, ref="A-1001")
    world.gr(PO, 900, day=DEC, ref="B-2002")
    world.inv("A-1001", 500, str(PO), first, date=OCT)
    world.inv("B-2002", 1000, str(PO), "Yes", date=NOV)
    world.inv("X-CR", -100, str(PO), date=DEC)
    assert answers(world.run()) == ({} if first == "Yes" else {"A-1001": YES})


def test_a_gr_smaller_than_an_invoice_that_its_own_credit_memo_cancels(tmp_path):
    """Another credit memo that names no invoice does not make the GR of 400 enough for 500."""

    def build(world):
        world.po(PO, 50000, 400)
        world.gr(PO, 400, day=NOV, ref="A-1001")
        world.inv("A-1001", 500, str(PO), date=OCT)
        world.inv("A-1001-CR", -500, str(PO), date=DEC)
        world.inv("X-CR", -500, str(PO), date=DEC)

    assert every_order(tmp_path, build, answers) == {}


def test_a_gr_for_the_invoice_less_its_own_credit_memo_stays_sure(tmp_path):
    def build(world):
        world.po(PO, 50000, 500)
        world.gr(PO, 500, day=NOV, ref="A-1001")
        world.inv("A-1001", 1000, str(PO), date=OCT)
        world.inv("A-1001-CR", -500, str(PO), date=DEC)
        world.inv("X-CR", -500, str(PO), date=DEC)

    assert every_order(tmp_path, build, answers) == {"A-1001": YES}


def test_moving_a_nameless_credit_memo_makes_no_other_yes_sure(tmp_path):
    """B equals what A leaves of the 1,100 only when the credit is not A's."""

    def build(world):
        world.po(PO, 50000, 3700)
        world.gr(PO, 1800, day=OCT, ref="A-1001")
        world.gr(PO, 1100, day=NOV)
        world.gr(PO, 800, day=DEC)
        world.inv("A-1001", 1900, str(PO), "Yes", date=OCT)
        world.inv("B-2002", 1000, str(PO), date=NOV)
        world.inv("C-3003", 900, str(PO), date=DEC)
        world.inv("X-CR", -50, str(PO), date=DEC)

    assert every_order(tmp_path, build, answers).get("B-2002") != YES


def test_a_nameless_credit_memo_as_big_as_the_newer_invoice_does_not_move(tmp_path):
    def build(world):
        world.po(PO, 50000, 1300)
        world.gr(PO, 900, day=NOV, ref="A-1001")
        world.gr(PO, 400, day=DEC, ref="B-2002")
        world.inv("A-1001", 900, str(PO), date=OCT)
        world.inv("B-2002", 500, str(PO), date=NOV)
        world.inv("X-CR", -600, str(PO), date=DEC)

    assert every_order(tmp_path, build, answers) == {"A-1001": YES, "B-2002": SHORT}


def test_a_nameless_credit_memo_stays_with_the_older_one_that_needs_it(tmp_path):
    def build(world):
        world.po(PO, 50000, 1300)
        world.gr(PO, 400, day=NOV, ref="A-1001")
        world.gr(PO, 900, day=DEC, ref="B-2002")
        world.inv("A-1001", 500, str(PO), date=OCT)
        world.inv("B-2002", 1000, str(PO), date=NOV)
        world.inv("X-CR", -100, str(PO), date=DEC)

    assert every_order(tmp_path, build, answers) == {"A-1001": MAYBE, "B-2002": SHORT}


def test_a_nameless_credit_memo_that_completes_no_invoice_stays_with_the_oldest(tmp_path):
    def build(world):
        world.po(PO, 50000, 1000)
        world.gr(PO, 500, day=NOV, ref="A-1001")
        world.gr(PO, 500, day=DEC, ref="B-2002")
        world.inv("A-1001", 500, str(PO), date=OCT)
        world.inv("B-2002", 1000, str(PO), date=NOV)
        world.inv("X-CR", -100, str(PO), date=DEC)

    said, a = every_order(tmp_path, build, lambda rev: (answers(rev), findings(rev, "A-1001")))
    assert said == {"A-1001": YES, "B-2002": SHORT} and "X-CR" in a


def credits(world, invoices, received, memos, po=PO):
    """Invoices (number, amount, GR in the tracker), GRs (amount, reference) and credit memos."""
    world.po(po, 50000, sum(a for a, _ in received))
    for n, (amount, ref) in enumerate(received):
        world.gr(po, amount, day=NOV + dt.timedelta(n), ref=ref)
    for n, (number, amount, gr) in enumerate(invoices):
        world.inv(number, amount, str(po), gr, date=AUG + dt.timedelta(n))
    for number, amount in memos:
        world.inv(number, -amount, str(po), date=DEC)


A, B, C = "A-1001", "B-2002", "C-3003"


@pytest.mark.parametrize(
    ("invoices", "received", "memos", "said"),
    [
        (  # the 500 is B's, but C wants it
            [(A, 1000, "Yes"), (B, 500, "No"), (C, 800, "Yes")],
            [(1000, A), (500, "")],
            [("X-CR", 400)],
            {B: MAYBE, C: NONE},
        ),
        (  # the 600 is A less the credit memo
            [(A, 1000, "No"), (B, 800, "Yes")],
            [(600, "")],
            [("X-CR", 400)],
            {A: MAYBE, B: NONE},
        ),
        (  # each credit memo with the invoice it fits
            [(A, 600, "No"), (B, 1000, "No"), (C, 1100, "No")],
            [(600, A), (950, B), (1070, "")],
            [("X-CR", 50), ("Y-CR", 30)],
            {A: YES, B: MAYBE, C: MAYBE},
        ),
        (  # the two fit A and C, but B wants one
            [(A, 1000, "No"), (B, 900, "Yes"), (C, 800, "No")],
            [(1000, ""), (780, "")],
            [("B-2002-CR", 50), ("X-CR", 20)],
            {A: MAYBE, B: NONE, C: MAYBE},
        ),
        (
            [(A, 1000, "Yes"), (B, 2000, "Yes")],
            [(900, A), (1800, B)],
            [("X-CR", 100), ("Y-CR", 200)],
            {},
        ),
        (
            [(A, 1000, "No"), (B, 2000, "No")],
            [(900, A), (1800, B)],
            [("X-CR", 100), ("Y-CR", 200)],
            {A: MAYBE, B: MAYBE},
        ),
        (  # it fits both: the older one has it, and the other's Yes is not taken back as sure
            [(A, 500, "No"), (B, 1000, "Yes")],
            [(400, A), (900, B)],
            [("X-CR", 100)],
            {A: MAYBE, B: SHORT},
        ),
        (  # more than it is short: it stays with the oldest
            [(A, 500, "No"), (B, 1000, "No")],
            [(500, A), (700, B)],
            [("X-CR", 400)],
            {A: YES, B: SHORT},
        ),
        (  # no GR at all, and the credit memo is as much as the invoice
            [(A, 600, "Yes"), (B, 500, "No")],
            [],
            [("X-CR", 600)],
            {A: NONE},
        ),
        (  # the 800 is as much as B, but A wants it
            [(A, 2000, "Yes"), (B, 800, "No"), (C, 10000, "No")],
            [(800, ""), (9000, "")],
            [("X-CR", 100), ("Y-CR", 100)],
            {B: MAYBE, C: SHORT},
        ),
        (  # it names A and covers all of it
            [(A, 800, "No"), (B, 500, "No")],
            [(900, A)],
            [("X-CR", 100)],
            {A: YES},
        ),
        (  # nobody else wants it: sure without the credit memo
            [(A, 800, "No"), (B, 500, "No")],
            [(800, "")],
            [("X-CR", 100)],
            {A: YES},
        ),
    ],
)
def test_whose_a_nameless_credit_memo_is(tmp_path, invoices, received, memos, said):
    def build(world):
        credits(world, invoices, received, memos)

    assert every_order(tmp_path, build, answers) == said


def test_nameless_credit_memos_on_two_linked_pos(world):
    credits(world, [(A, 500, "No"), (B, 1000, "No")], [(500, A), (900, B)], [("X-CR", 100)])
    other = [("C-3003", 500, "No"), ("D-4004", 1000, "No")]
    credits(world, other, [(500, "C-3003"), (950, "D-4004")], [("Y-CR", 50)], PO2)
    world.inv("E-5005", 700, f"{PO}/{PO2}", date=DEC)
    assert answers(world.run()) == {A: YES, B: MAYBE, "C-3003": YES, "D-4004": MAYBE}
