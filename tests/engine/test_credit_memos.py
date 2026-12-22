"""A credit memo that names no invoice: which PO it is on, and which invoice it is for."""

from __future__ import annotations

import datetime as dt

import pytest

from .test_sure_yes import grs
from .test_who_gets_the_gr import MAYBE, NAMELESS, SHORT, YES, answers, every_order, findings
from .world import HALDEN, ORCHARD, change, invoice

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
        assert memo.next_step == "Check that the credit memo is for invoice A-1001"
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


# -- the room it gives back, once, for every invoice on the PO --------------------
A, B, C, MEMO = "A-1001", "B-2002", "C-3003", "X-CR"
TEXTS = ["Fiber parts", "Monthly lease"]


def on_one_po(world, value, *amounts, memo=100, text="Fiber parts", cells=()):
    world.po(PO, value, text=text)
    for n, (number, amount) in enumerate(zip((A, B, C), amounts, strict=False)):
        cell = cells[n] if n < len(cells) else str(PO)
        world.inv(number, amount, cell, date=dt.date(2026, 8 + n, 1))
    world.inv(MEMO, -memo, str(PO), date=DEC)


def asks_for_a_po(rev):
    return {i.number for i in rev.invoices if "New PO Needed" in i.flags}


def received(world, *grs):
    for amount, ref in grs:
        world.gr(PO, amount, ref=ref, day=NOV + dt.timedelta(len(world.grs)))
    po, total = world.pos[0], sum(a for a, _ in grs)
    po |= {"Delivered amount": total, "Amount to deliver": po["Net Order Value"] - total}


@pytest.mark.parametrize("text", TEXTS)
@pytest.mark.parametrize("posted", [False, True])
def test_the_room_counts_once(world, text, posted):
    """900 + 300 + 150 less 200 is 150 more than the 1,000 that is left."""
    on_one_po(world, 1000, 900, 300, 150, memo=200, text=text)
    if posted:
        received(world, (900, A), (300, B), (150, C))
    rev = world.run()
    assert asks_for_a_po(rev) == {C}
    assert [c.to for c in rev.changes if c.field == "PR/PO"] == [f"{PO}/ "]


@pytest.mark.parametrize("text", TEXTS)
@pytest.mark.parametrize("kind", ["split", "blank vendor", "pooled"])
def test_the_room_is_for_every_invoice_on_the_po(world, kind, text):
    on_one_po(world, 1000, 700, memo=200, text=text)
    if kind == "blank vendor":
        world.inv(B, 400, str(PO), date=OCT, vendor=None, name="Halden Fiber")
    else:
        world.po(PO2, 5000 if kind == "split" else 100, text=text)
        world.inv(B, 900 if kind == "split" else 600, f"{PO}/{PO2}", date=OCT)
    if kind == "split":
        refs = [[str(PO), 400, str(HALDEN)], [str(PO2), 500, str(HALDEN)]]
        world.state["invoice_refs"] = {B: refs}
    rev = world.run()
    assert asks_for_a_po(rev) == set()
    assert not [c for c in rev.changes if c.field == "PR/PO"]


def test_the_only_invoice_waits_on_two_pos(world):
    """No invoice waits on this PO alone, and the credit memo gives its room back all the same."""
    world.po(PO, 500)
    world.po(PO2, 300)
    world.inv(A, 1000, f"{PO}/{PO2}", date=OCT)
    world.inv(MEMO, -200, str(PO), date=DEC)
    assert asks_for_a_po(world.run()) == set()


@pytest.mark.parametrize("text", TEXTS)
def test_the_slash_comes_off_when_the_credit_memo_makes_the_room(world, text):
    on_one_po(world, 1650, 1000, 700, text=text, cells=[str(PO), f"{PO}/ "])
    received(world, (1000, A), (700, B))
    rev = world.run()
    row = invoice(rev, B).row
    assert (change(rev, "PR/PO", row).to, change(rev, "PR/PO", row).sure) == (str(PO), True)
    assert answers(rev) == {A: YES, B: YES}


@pytest.mark.parametrize("text", TEXTS)
def test_what_is_missing_and_its_proof_count_the_credit_memo(world, text):
    on_one_po(world, 500, 700, text=text)
    received(world, (500, ""))
    rev = world.run()
    said = findings(rev, A)
    assert "$100.00 needs another PR or PO" in said and "$200.00 needs" not in said
    room = next(x for x in change(rev, "GR").checks if x.label == "Room on the PO")
    assert (room.result, room.note) == ("wrong", "$100.00 short.")


def test_an_invoice_that_its_own_credit_memo_pays_asks_for_no_room(world):
    """The first one is over the PO. That is its own to ask for, not the one that needs nothing."""
    world.po(PO, 900, text="Fiber parts")
    world.inv(A, 1000, str(PO), date=dt.date(2026, 8, 1))
    world.inv(B, 500, str(PO), date=dt.date(2026, 9, 1))
    world.inv(f"{B}-CR", -500, str(PO), date=DEC)
    assert asks_for_a_po(world.run()) == {A}


def test_one_that_a_guess_pays_still_asks_for_what_is_missing(world):
    """1,000 and 500 less 500 are 100 more than the 900: somebody has to ask for it."""
    on_one_po(world, 900, 1000, 500, memo=500, text="Monthly lease")
    received(world, (1000, A))
    rev = world.run()
    assert asks_for_a_po(rev) == {B}
    assert "$400.00 left" in findings(rev, B) and "$100.00 needs" in findings(rev, B)


# -- one GR is not proof for two invoices --------------------
@pytest.mark.parametrize("text", TEXTS)
def test_a_gr_that_fits_one_less_the_credit_memo_makes_no_other_sure(tmp_path, text):
    def build(world):
        on_one_po(world, 50000, 1000, 1000, memo=500, text=text)
        received(world, (500, ""), (500, B))

    assert every_order(tmp_path, build, answers).get(B) in (MAYBE, SHORT)


def test_a_sum_of_grs_that_another_may_need(world):
    """300 + 500 is B, but the 500 is also A less the credit memo."""
    on_one_po(world, 50000, 700, 800, memo=200)
    received(world, (300, ""), (500, ""))
    assert answers(world.run()).get(B) != YES


@pytest.mark.parametrize("ref", ["", B])
def test_one_gr_for_all_of_it_stays_sure(world, ref):
    on_one_po(world, 50000, 1000, 800, memo=200)
    received(world, (800, ref))
    assert answers(world.run())[B] == YES


def test_the_order_of_two_credit_memos_changes_nothing(tmp_path):
    def build(world):
        on_one_po(world, 50000, 1000, 1000, memo=500)
        world.inv("Y-CR", -100, str(PO), date=DEC)
        received(world, (900, ""), (100, ""), (500, ""), (500, ""))

    every_order(tmp_path, build, lambda rev: (answers(rev), findings(rev, A), findings(rev, B)))


@pytest.mark.parametrize("text", TEXTS)
@pytest.mark.parametrize("amounts", [(1000, 800), (800, 1000)])
def test_it_goes_with_the_newer_one_when_the_older_has_its_own_gr(world, text, amounts):
    on_one_po(world, 50000, 1000, 1000, memo=200, text=text)
    received(world, *((a, "") for a in amounts))
    rev = world.run()
    assert answers(rev)[A][0] == "Yes" and answers(rev)[B] == MAYBE
    assert f"invoice {B}" in findings(rev, MEMO)


# -- a guess is told as one --------------------
GUESS = "AP's best guess"


@pytest.mark.parametrize("posted", [False, True])
def test_whose_it_is_on_a_monthly_po_is_told_as_a_guess(world, posted):
    on_one_po(world, 50000, 1000, memo=200, text="Monthly lease")
    if posted:
        received(world, (800, ""))
    rev = world.run()
    memo = invoice(rev, MEMO)
    assert GUESS in findings(rev, MEMO) and GUESS in findings(rev, A)
    assert "is recorded together" not in findings(rev, MEMO)
    assert memo.next_step == f"Check that the credit memo is for invoice {A}"
    assert memo.stage != "ready" and "Netted with Invoice" not in memo.flags
    assert not [c for c in rev.changes if c.row == memo.row and c.sure]


def test_one_that_names_its_invoice_is_no_guess(world):
    world.po(PO, 50000)
    world.inv(A, 1000, str(PO), date=OCT)
    world.inv(f"{A}-CR", -200, str(PO), date=DEC)
    rev = world.run()
    assert GUESS not in findings(rev, A) + findings(rev, f"{A}-CR")
    assert invoice(rev, f"{A}-CR").next_step == f"Record it with invoice {A}"
    assert "Netted with Invoice" in invoice(rev, f"{A}-CR").flags
