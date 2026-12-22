"""A credit memo that names no invoice: which PO it is on, and which invoice it is for."""

from __future__ import annotations

import datetime as dt

import pytest

from .test_sure_yes import grs
from .test_who_gets_the_gr import MAYBE, NAMELESS, SHORT, YES, answers, findings
from .world import ORCHARD, change, invoice

PO, PO2 = 4500111222, 4500111333
JAN, AUG, OCT, NOV, DEC = (dt.date(2026, m, 1) for m in (1, 8, 10, 11, 12))
CANNOT_TELL = "does not name its invoice, and AP cannot tell which PO it belongs to"
USUAL = "the usual invoice from this vendor is on this PO"


# -- no PO in its cell --------------------
def rent(world, *, text="Monthly lease", po=PO, day=OCT, last=NOV, **more):
    """A PO with one recorded and one pending invoice, and a GR for the first."""
    world.po(po, 50000, 1000, 1000, text=text, **more)
    world.gr(po, 1000, day=last)
    world.inv(f"R-{po % 1000}1", 1000, str(po), "Yes", date=day, recorded=NOV)
    world.inv(f"R-{po % 1000}2", 1000, str(po), date=max(day, NOV))


def nothing(rev, number="CM 88"):
    found = invoice(rev, number)
    row = found.row
    assert not [c for c in rev.changes if c.row == row]
    assert CANNOT_TELL in findings(rev, number)
    assert found.next_step == "Find out which PO the credit memo is for"
    assert found.stage == "no_po"
    return True


@pytest.mark.parametrize("cell", ["No", None, "TBD"])
def test_the_po_of_the_usual_recurring_invoice_is_suggested(world, cell):
    rent(world)
    row = world.inv("CM 88", -200, cell, date=DEC)
    rev = world.run()
    c = change(rev, "PR/PO", row)
    assert (c.to, c.sure, c.title) == (str(PO), False, "Possible PO")
    assert USUAL in c.why and "for this credit memo" in c.why
    assert invoice(rev, "CM 88").next_step == f"Confirm PO {PO}"
    assert not [x for x in rev.changes if x.row == row and x.sure]


def test_a_po_that_waits_for_approval_is_written_so(world):
    rent(world, status="Awaiting approval")
    row = world.inv("CM 88", -200, "No", date=DEC)
    assert change(world.run(), "PR/PO", row).to == f"{PO}-PA"


def test_three_invoices_of_about_the_same_amount_are_recurring(world):
    world.po(PO, 50000, 3000, 3000)
    world.gr(PO, 3000, day=NOV)
    for n in range(3):
        world.inv(f"R-900{n}", 1000, str(PO), "Yes", date=OCT, recorded=NOV)
    row = world.inv("CM 88", -200, "No", date=DEC)
    assert change(world.run(), "PR/PO", row).to == str(PO)


def test_a_service_that_does_not_recur(world):
    rent(world, text="Fiber parts")
    world.inv("CM 88", -200, "No", date=DEC, text="Fiber parts")
    assert nothing(world.run())


def test_words_alone_do_not_give_it_a_po(world):
    """The words are the PO's, but its invoices do not recur."""
    rent(world, text="Fiber splice trailer")
    world.state["keywords"] = {"CM 88": "splice trailer"}
    world.inv("CM 88", -200, "No", date=DEC, text="Splice trailer")
    assert nothing(world.run())


def test_two_pos(world):
    rent(world)
    rent(world, po=PO2)
    world.inv("CM 88", -200, "No", date=DEC)
    assert nothing(world.run())


@pytest.mark.parametrize("other", ["N/A", "PR 2000123456"])
def test_some_invoices_are_not_on_the_po(world, other):
    rent(world)
    world.inv("T-7001", 300, other, date=NOV)
    world.inv("CM 88", -200, "No", date=DEC)
    assert nothing(world.run())


def test_an_older_invoice_or_another_company_or_vendor_does_not_count(world):
    rent(world)
    world.po(PO2, 9000, 300, 300, text="Monthly lease")
    world.inv("T-7001", 300, str(PO2), "Yes", date=JAN, recorded=JAN)
    world.po(4500111444, 9000, text="Monthly lease", cc=1280)
    world.inv("T-7002", 300, "4500111444", date=NOV, cc=1280)
    world.po(4500111555, 9000, text="Monthly lease", vendor=ORCHARD)
    world.inv("T-7003", 300, "4500111555", date=NOV, vendor=ORCHARD)
    row = world.inv("CM 88", -200, "No", date=DEC)
    assert change(world.run(), "PR/PO", row).to == str(PO)


def test_the_po_is_on_a_closed_wbs(world):
    world.setup.closed_wbs = ["1391-15"]
    rent(world, wbs="1391-150001")
    world.pr(2000123456, 5000, po=PO2, text="Monthly lease")
    world.po(PO2, 5000, text="Monthly lease")
    world.inv("CM 88", -200, "No", date=DEC)
    assert nothing(world.run())


def test_the_po_is_old(world):
    rent(world, day=JAN, last=JAN)
    world.pos[0]["Delivery Date"] = dt.datetime(2026, 1, 31)
    world.inv("CM 88", -200, "No", date=DEC)
    assert nothing(world.run())


def test_another_currency(world):
    rent(world)
    world.inv("CM 88", -200, "No", date=DEC, cur="CAD")
    assert nothing(world.run())


def test_a_po_marked_wrong_is_not_offered_again(world):
    rent(world)
    world.inv("CM 88", -200, "No", date=DEC)
    world.mark(f"CM 88|500101|PR/PO|{PO}", "wrong")
    assert nothing(world.run())


def test_a_po_printed_on_the_credit_memo_comes_first(world):
    rent(world)
    world.po(PO2, 5000)
    row = world.inv("CM 88", -200, "No", date=DEC)
    world.state["invoice_refs"] = {"CM 88": [[str(PO2), None, "500101"]]}
    c = change(world.run(), "PR/PO", row)
    assert (c.to, c.title) == (str(PO2), "PO Printed on Invoice")


@pytest.mark.parametrize("number", ["R-2221-CR", "CM 88"])
def test_one_that_names_its_invoice_is_not_given_the_usual_po(world, number):
    rent(world)
    world.inv(number, -200, "No", date=DEC)
    world.state["keywords"] = {"CM 88": "Credit for R-2221"}
    rev = world.run()
    assert USUAL not in findings(rev, number) and CANNOT_TELL not in findings(rev, number)


def test_a_new_one_waits_for_claude(world):
    rent(world)
    world.inv("CM 88", -200, "No", date=DEC)
    world.suggestions = []
    rev = world.run()
    assert f"CM 88|500101|PR/PO|{PO}" in rev.held and not rev.changes
    found = invoice(rev, "CM 88")
    assert found.next_step == "Find out which PO the credit memo is for"
    assert "Possible PO" not in " ".join(found.findings)


# -- with a PO in its cell --------------------
def two(world, text, *received, ref=""):
    world.po(PO, 50000, sum(received), text=text)
    for n, amount in enumerate(received):
        world.gr(PO, amount, day=OCT + dt.timedelta(n), ref=ref)
    world.inv("A-1001", 1000, str(PO), date=OCT)
    world.inv("B-2002", 700, str(PO), date=NOV)
    world.inv("X-CR", -100, str(PO), date=DEC)


@pytest.mark.parametrize("text", ["Monthly lease", "Fiber parts"])
def test_without_an_exact_fit_only_a_monthly_po_has_it_go_to_the_oldest(world, text):
    two(world, text, 400, ref="A-1001")
    rev = world.run()
    a, b, memo = (invoice(rev, x) for x in ("A-1001", "B-2002", "X-CR"))
    assert answers(rev) == {"A-1001": SHORT}
    if text == "Monthly lease":
        assert "$500.00" in " ".join(a.findings)
        assert memo.next_step == "Record it with invoice A-1001"
        return
    assert "$600.00" in " ".join(a.findings)
    assert "Record it together" not in " ".join(a.findings + b.findings)
    for x in (a, b):
        assert "X-CR" in " ".join(x.findings)
        assert "does not name its invoice" in " ".join(x.findings)
    assert "cannot tell which invoice" in " ".join(memo.findings)
    assert memo.next_step == "Find out which invoice the credit memo is for"
    assert (memo.stage, memo.gr) == ("waiting_gr", "No")


@pytest.mark.parametrize("text", ["Monthly lease", "Fiber parts"])
@pytest.mark.parametrize("received", [(1000, 600), (900, 700)])
def test_an_exact_fit_is_a_suggestion_on_every_po(world, text, received):
    two(world, text, *received)
    said = answers(world.run())
    assert MAYBE in said.values() and set(said.values()) <= {YES, MAYBE} and len(said) == 2


def test_all_the_invoices_less_the_credit_memo_are_all_the_gr(world):
    two(world, "Fiber parts", 1600)
    rev = world.run()
    assert set(answers(rev).values()) == {MAYBE}
    assert NAMELESS in change(rev, "GR", 2).why


def test_a_credit_memo_that_nobody_gets_makes_nothing_sure(world):
    two(world, "Fiber parts", 1650)
    assert YES not in answers(world.run()).values()


@pytest.mark.parametrize("gr", ["Yes", "No", None])
def test_the_gr_of_such_a_credit_memo_stays_as_the_tracker_says(world, gr):
    world.po(PO, 50000, 400)
    world.gr(PO, 400)
    world.inv("A-1001", 1000, str(PO), date=OCT)
    row = world.inv("X-CR", -100, str(PO), gr, date=DEC)
    assert row not in [c.row for c in world.run().changes if (c.now or "No") != c.to]


@pytest.mark.parametrize("text", ["Monthly lease", "Fiber parts"])
@pytest.mark.parametrize(("value", "enough"), [(900, True), (880, False)])
def test_the_credit_memo_gives_room_back(world, text, value, enough):
    """The PO has 900 left for an invoice of 1,000 with a credit memo of 100."""
    world.po(PO, value, 400, text=text)
    world.gr(PO, 400)
    row = world.inv("A-1001", 1000, str(PO), date=OCT)
    world.inv("X-CR", -100, str(PO), date=DEC)
    rev = world.run()
    assert grs(rev)[row] == SHORT
    asked = [c.to for c in rev.changes if c.field == "PR/PO"]
    assert asked == ([] if enough else [f"{PO}/ "])
