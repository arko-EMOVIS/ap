"""The faults the independent review of Accrual found (December 25, 2026), each with its case."""

import pytest

from ap import accrual
from ap.accrual_coding import coding_of
from ap.accrual_model import AccrualChoice, ChosenLine

from ..engine.world import NIMBUS, World
from .test_accrual import (
    CC,
    GL,
    GL2,
    WBS,
    WBS2,
    A,
    B,
    D,
    cloud,
    codes,
    key,
    month,
    on_pdf,
    one,
    one_of,
    order,
    row,
)


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


# -- 1: a GR in another currency ---------------------------------------------------------------
@pytest.mark.parametrize("gr", ["No", "Yes"])
def test_a_gr_in_another_currency_is_not_taken_off(world, gr):
    order(world, received=1000, cur="CAD")
    world.gr(A, 1000, ref="INV-770077", cur="CAD")
    world.inv("INV-770077", 1000, A, gr)
    r = row(month(world), "INV-770077")
    assert (r.on, r.gr, r.gr_after, r.to_accrue) == (True, 0, 0, 1000)
    said = f"PO {A} has CAD$1,000.00 of GR, and the invoice is in USD. Nothing is taken off."
    assert r.notes[0] == said and not any("found no GR" in n for n in r.notes)


def test_nor_from_one_recorded_after_the_month(world):
    order(world, received=1000, invoiced=1000, cur="CAD")
    world.gr(A, 1000, ref="INV-770077", cur="CAD", day=D(2026, 11, 28))
    world.inv("INV-770077", 1000, A, "Yes", date=D(2026, 11, 20), recorded=D(2026, 12, 2))
    r = row(month(world, "2026-11"), "INV-770077")
    assert (r.gr, r.to_accrue) == (0, 1000)
    assert r.notes[0].startswith(f"PO {A} has CAD$1,000.00 of GR, and the invoice is in USD.")


def test_nor_from_a_part_of_a_shared_invoice(world):
    cloud(world, got_a=300)
    for x in world.pos + world.grs:
        name = "Currency" if "Currency" in x else "Document currency"
        if A in x.values():
            x[name] = "CAD"
    world.invoices[0]["GR"] = "Yes"
    r = one_of(world, "9001")
    assert (r.on, r.gr, r.to_accrue) == (True, 0, 1000)
    assert any("the invoice is in USD. Nothing is taken off." in n for n in r.notes)


# -- 2: lines without a coding, on a closed WBS, or fully invoiced -----------------------------
def two_lines(world, second, first=600, **more):
    order(world, value=first)
    world.po(A, 400, line=20, **({"gl": GL2, "wbs": WBS2} | second), **more)


BLANK = {"gl": None, "wbs": None}
CLOSED = {"wbs": "1391-100001"}


@pytest.mark.parametrize(
    ("second", "why"), [(BLANK, "has no coding"), (CLOSED, "is on a closed WBS")]
)
@pytest.mark.parametrize("amount", [400, 550])
def test_a_line_that_could_be_the_invoices_makes_it_check(world, second, why, amount):
    world.setup.closed_wbs = ["1391-100"]
    two_lines(world, second)
    world.inv("77", amount, A)
    (x,) = one(world).lines
    assert x.match == "Check" and "Line 20" in x.reason and why in x.reason
    assert (x.coding is None) == (amount == 400)  # it is that line's amount


@pytest.mark.parametrize("second", [BLANK, CLOSED])
def test_the_one_line_with_the_amount_is_still_certain(world, second):
    world.setup.closed_wbs = ["1391-100"]
    two_lines(world, second)
    world.inv("77", 600, A)
    assert one(world).match == "Matched"


@pytest.mark.parametrize("second", [BLANK, CLOSED])
def test_such_a_line_that_is_fully_invoiced_does_not_count(world, second):
    world.setup.closed_wbs = ["1391-100"]
    two_lines(world, second, received=400, invoiced=400)
    world.inv("77", 550, A)
    assert one(world).match == "Matched"


def test_the_tracker_and_the_po_that_agree_are_enough(world):
    two_lines(world, BLANK)
    world.inv("77", 550, A, gl=GL, cost=WBS)
    assert one(world).match == "Matched"


def test_a_fully_invoiced_line_is_not_the_one_with_the_amount(world):
    two_lines(world, {}, received=400, invoiced=400)
    world.inv("77", 400, A)
    (x,) = one(world).lines
    assert (x.match, x.coding) == ("Check", None)
    order(world, value=400, line=30, gl="69990003")
    assert codes(one(world).lines[0]) == ("69990003", WBS, "")


def test_but_it_can_be_for_an_invoice_that_is_recorded(world):
    two_lines(world, {}, received=400, invoiced=400)
    world.inv("77", 400, A, "Yes", date=D(2026, 11, 20), recorded=D(2026, 12, 2))
    (x,) = one(world, "2026-11").lines
    assert (x.match, codes(x)) == ("Matched", (GL2, WBS2, ""))


def test_a_line_without_a_coding_on_one_of_several_pos(world):
    order(world, A, 400)
    world.po(B, 600, wbs=None)
    world.inv("77", 1000, f"{A}, {B}")
    (x,) = one(world).lines
    assert x.match == "Check" and f"of PO {B} has no coding" in x.reason


# -- 3: GR that AP cannot give to one of them --------------------------------------------------
def test_unused_gr_is_said_on_each_invoice_that_waits(world):
    order(world, value=5000, received=700)
    world.gr(A, 700, ref="DELIVERY NOTE")
    world.inv("INV-770077", 1000, A)
    world.inv("INV-880088", 900, A)
    world.inv("INV-990099", 900)
    out = month(world)
    said = (f"PO {A} has $700.00 of GR that AP cannot give to one invoice. It is not taken off. "
            "Check whether it is for this one.")  # fmt: skip
    for number in ("INV-770077", "INV-880088"):
        r = row(out, number)
        assert (r.on, r.gr, r.notes.count(said)) == (True, 0, 1)
    assert row(out, "INV-990099").notes == []


# -- 4: cloud credit memos ---------------------------------------------------------------------
def test_a_credit_memo_dated_after_the_month_does_not_lower_it(world):
    cloud(world, got_a=0, credit=50.0, tracker_credit=True)
    world.invoices[1]["Invoice Date"] = D(2027, 1, 3)
    out = month(world, today=D(2027, 1, 5))
    r = row(out, "9001")
    assert (r.to_accrue, r.credits, r.off, r.match) == (1000, 0, 0, "Matched")
    c = row(out, "9002")
    assert (c.on, c.left_out) == (False, "later_month")
    after = month(world, "2027-01", today=D(2027, 1, 5))
    assert (row(after, "9001").to_accrue, row(after, "9002").on) == (950, False)


def test_nor_one_that_only_the_pdf_has(world):
    cloud(world, got_a=0, credit=50.0)
    world.state["aws_docs"]["9002"]["date"] = "2027-01-03"
    assert row(month(world, today=D(2027, 1, 5)), "9001").to_accrue == 1000
    world.state["aws_docs"]["9002"]["date"] = "2026-12-03"
    assert row(month(world, today=D(2027, 1, 5)), "9001").to_accrue == 950


@pytest.mark.parametrize("why", ["later", "paid"])
def test_a_credit_memo_stays_when_its_invoice_is_not_accrued(world, why):
    cloud(world, got_a=0, credit=50.0, tracker_credit=True)
    if why == "later":
        world.invoices[0]["Invoice Date"] = D(2027, 1, 2)
    else:
        world.invoices[0]["Payment Date"] = D(2026, 12, 10)
    c = row(month(world, today=D(2027, 1, 5)), "9002")
    assert (c.on, c.left_out, c.to_accrue) == (True, None, -50)


def test_a_credit_memo_goes_with_the_invoice_that_a_person_unticks(world):
    cloud(world, got_a=0, credit=50.0, tracker_credit=True)
    out = month(world, choices={key("9001", NIMBUS): AccrualChoice(on=False)})
    c = row(out, "9002")
    assert (c.on, c.left_out, out.totals) == (False, "taken_off", [])
    assert c.reason == "It belongs to invoice 9001, which has it in its parts and is not ticked."
    both = {key("9001", NIMBUS): AccrualChoice(on=False), c.id: AccrualChoice(on=True)}
    assert row(month(world, choices=both), "9002").on


def test_a_credit_memo_of_a_fully_received_invoice_is_not_accrued(world):
    cloud(world, got_a=300, credit=50.0, tracker_credit=True)
    world.pos[1] |= {"Delivered amount": 650, "Amount to deliver": 5000 - 650}
    world.gr(B, 650, ref="9001", user="THEO LINDQVIST (TLIND)")
    out = month(world)
    assert (row(out, "9001").left_out, row(out, "9002").left_out) == ("full_gr", "taken_off")


# -- 5: entered twice --------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("second", "what"),
    [({"cc": 1279}, "another company"), ({"amount": 900}, "another amount"),
     ({"cur": "CAD"}, "another currency"), ({"prpo": str(B)}, "another PR or PO")],
)  # fmt: skip
def test_rows_that_are_not_quite_the_same_both_stay(world, second, what):
    order(world)
    order(world, B, 1000)
    world.inv("INV-770077", 1000, A)
    cells = {"amount": 1000, "prpo": A} | second
    world.inv("INV-770077", cells.pop("amount"), cells.pop("prpo"), **cells)
    rows = month(world).rows
    assert [(r.on, r.left_out) for r in rows] == [(True, None)] * 2
    for r in rows:
        said = (f"Row {5 - r.row} has the same vendor and invoice number, with {what}. Check that "
                "it is not the same invoice.")  # fmt: skip
        assert said in r.notes


def test_a_recorded_row_with_another_amount_does_not_untick_this_one(world):
    order(world, received=900, invoiced=900)
    world.inv("INV-770077", 900, A, "Yes", recorded=D(2026, 12, 3))
    world.inv("INV-770077", 1000, A)
    (r,) = month(world).rows
    assert r.on and "Row 2 has the same" in "".join(r.notes)


@pytest.mark.parametrize("cells", [{"amount": "text"}, {"cur": None}, {"date": None}])
def test_an_unreadable_first_row_unticks_nothing(world, cells):
    order(world)
    world.inv("INV-770077", cells.pop("amount", 1000), A, **cells)
    world.inv("INV-770077", 1000, A)
    by = {r.row: r for r in month(world).rows}
    assert (by[2].left_out, by[3].on) == ("unreadable", True)


def test_nor_does_one_for_a_later_month(world):
    world.inv("INV-770077", 1000, date=D(2027, 1, 2))
    world.inv("INV-770077", 1000)
    by = {r.row: r for r in month(world, today=D(2027, 1, 5)).rows}
    assert (by[2].on, by[3].on) == (False, True)


def test_a_blank_po_cell_is_no_other_po(world):
    order(world)
    world.inv("INV-770077", 1000, A)
    world.inv("INV-770077", 1000)
    assert sorted(r.on for r in month(world).rows) == [False, True]


def test_the_gr_of_the_copy_is_the_invoices(world):
    order(world, received=1000)
    world.gr(A, 1000, ref="INV-770077")
    world.inv("INV-770077", 1000, A, date=None)
    world.inv("INV-770077", 1000, A)
    by = {r.row: r for r in month(world).rows}
    assert (by[3].on, by[3].left_out, by[3].gr) == (False, "full_gr", 1000)


def test_a_gr_without_a_name_goes_from_an_unreadable_copy_to_the_row_that_counts(world):
    order(world, value=5000, received=1000)
    world.gr(A, 1000, ref="DELIVERY NOTE")
    world.inv("INV-770077", 1000, A, date=None)
    world.inv("INV-770077", 1000, A)
    world.inv("INV-880088", 800, A)
    by = {r.row: r for r in month(world).rows}
    assert (by[3].left_out, by[3].gr, by[4].gr) == ("full_gr", 1000, 0)


@pytest.mark.parametrize("copies", [1, 2, 3])
def test_a_copy_makes_no_gr_sure(world, copies):
    order(world, value=5000, received=700)
    world.gr(A, 700, ref="DELIVERY NOTE")
    for _ in range(copies):
        world.inv("INV-770077", 1000, A)
    world.inv("INV-880088", 800, A)
    out = month(world)
    said = (f"PO {A} has $700.00 of GR that AP cannot give to one invoice. It is not taken off. "
            "Check whether it is for this one.")  # fmt: skip
    for r in out.rows:
        if r.on:
            assert (r.gr, r.notes.count(said)) == (0, 1)
        else:
            assert (r.left_out, r.gr, r.notes) == ("twice", 0, [])
    assert [r.on for r in out.rows].count(True) == 2


def test_nor_does_a_row_with_the_same_number_and_another_amount(world):
    order(world, value=5000, received=700)
    world.gr(A, 700, ref="DELIVERY NOTE")
    for number, amount in (("INV-770077", 1000), ("INV-770077", 900), ("INV-880088", 800)):
        world.inv(number, amount, A)
    for r in month(world).rows:
        assert (r.on, r.gr) == (True, 0) and any("cannot give to one" in n for n in r.notes)


def test_a_gr_that_is_only_likely_keeps_its_note_with_a_copy(world):
    order(world, value=5000, received=700)
    world.gr(A, 700, ref="DELIVERY NOTE")
    world.inv("INV-770077", 1000, A)
    alone = row(month(world), "INV-770077")
    world.inv("INV-770077", 1000, A)
    first, copy = month(world).rows
    assert (first.gr, first.notes, first.match) == (alone.gr, alone.notes, alone.match)
    assert first.gr == 700 and first.notes
    assert (copy.on, copy.notes) == (False, [])


def test_a_copy_does_not_say_that_the_gr_is_not_taken_off(world):
    order(world, received=1000)
    world.gr(A, 1000, ref="INV-770077")
    world.inv("INV-770077", 1000, A, "Yes")
    world.inv("INV-770077", 1000, A, "Yes")
    first, copy = month(world).rows
    assert (first.gr, copy.left_out, copy.notes) == (1000, "twice", [])


@pytest.mark.parametrize(("other", "copy"), [(1000.5, True), (996, True), (1010, False)])
def test_amounts_within_the_tolerance_are_one_invoice(world, other, copy):
    order(world)
    world.inv("INV-770077", 1000, A)
    world.inv("INV-770077", other, A)
    by = {r.row: r for r in month(world).rows}
    assert (by[2].on, by[3].on) == (True, not copy)
    if copy:
        said = ("Row 2 has the same vendor and invoice number, and almost the same amount: "
                "$1,000.00.")  # fmt: skip
        assert (by[3].left_out, by[3].reason, by[2].notes) == ("twice", said, [])
    else:
        assert "with another amount" in by[3].notes[0]


# -- 6: what a person typed, and what it was about ---------------------------------------------
def typed(**more) -> dict:
    was = {"number": "77", "vendor": "Halden Fiber", "amount_was": 1000.0, "gr_was": 0.0,
           "currency_was": "USD", "credits_was": 0.0}  # fmt: skip
    return {key(): AccrualChoice(**({"amount": 700.0} | was | more))}


def test_a_typed_amount_stays_while_nothing_changed(world):
    order(world)
    world.inv("77", 1000, A)
    r = one(world, choices=typed())
    assert (r.to_accrue, r.match, r.notes) == (700, "Matched", [])


@pytest.mark.parametrize("by_hand", [{}, {"amount": None, "lines": [
    ChosenLine(amount=1000, coding=coding_of(GL, WBS))]}])  # fmt: skip
def test_a_typed_amount_or_split_after_a_gr_came(world, by_hand):
    order(world, received=400)
    world.gr(A, 400, ref="INV-77")
    world.inv("77", 1000, A)
    r = one(world, choices=typed(**by_hand))
    assert (r.gr, r.to_accrue, r.match, len(r.lines)) == (400, 600, "Check", 1)
    said = "Its GR in SAP was $0.00 when you chose, now $400.00. The amount you typed is not used."
    assert said in r.notes


def test_a_new_gr_does_not_touch_a_tick_or_a_coding(world):
    order(world, received=400)
    world.gr(A, 400, ref="INV-77")
    world.inv("77", 1000, A)
    r = one(world, choices=typed(amount=None, coding=coding_of(GL, WBS)))
    assert (r.match, r.to_accrue) == ("Matched", 600)


@pytest.mark.parametrize("more", [{"currency_was": "CAD"}, {"credits_was": 5.0}])  # fmt: skip
def test_another_currency_or_credit_since(world, more):
    order(world)
    world.inv("77", 1000, A)
    r = one(world, choices=typed(**more))
    assert (r.to_accrue, r.match) == (1000, "Check") and "is not used" in " ".join(r.notes)


def test_what_the_row_says_is_what_the_caller_gives_back(world):
    cloud(world, credit=50.0)
    r = one_of(world, "9001")
    choice = AccrualChoice(
        amount=600, number=r.number, vendor=r.vendor, amount_was=r.amount, gr_was=r.gr,
        currency_was=r.currency, credits_was=r.credits,
    )  # fmt: skip
    assert one_of(world, "9001", {r.id: choice}).to_accrue == 600


# -- 7: a WBS in the cost center cell, prefixes ------------------------------------------------
@pytest.mark.parametrize("text", ["1279-300001", "WBS 1279-300001", "wbs: 1279-300001",
                                  "CC 1279-300001", "WBS Element 1279-300001"])  # fmt: skip
def test_another_companys_wbs_wherever_it_is_written(world, text):
    world.po(A, 1000, gl=GL, wbs=None, cost_center=text)
    world.inv("77", 1000, A)
    (x,) = one(world).lines
    assert x.match == "Check" and "belongs to company 1279" in x.reason
    world.inv("78", 1000, "N/A", "N/A", gl=GL, cost=text)
    (x,) = row(month(world), 78).lines
    assert x.match == "Check" and "belongs to company 1279" in x.reason


def test_beside_a_wbs_of_this_company(world):
    world.po(A, 1000, gl=GL, cost_center="1279-300001")
    world.inv("77", 1000, A)
    assert one(world).match == "Check"


@pytest.mark.parametrize("text", ["1391-100001", "WBS 1391-100001"])
def test_a_closed_wbs_wherever_it_is_written(world, text):
    world.setup.closed_wbs = ["1391-100"]
    world.po(A, 1000, gl=GL, wbs=None, cost_center=text)
    world.inv("77", 1000, A)
    assert one(world).match == "Check"


def test_a_prefix_changes_no_coding():
    assert coding_of(GL, "WBS 1391-300001") == coding_of(GL, "", "1391-300001")
    assert coding_of(GL, "", f"CC {CC}") == coding_of(GL, "", CC)


# -- 8: a GR over the bill ---------------------------------------------------------------------
@pytest.mark.parametrize("copies", [1, 2])
def test_a_gr_over_the_bill_stays_with_the_ticked_copy(world, copies):
    cloud(world, got_a=350)
    if copies == 2:
        world.invoices.append(dict(world.invoices[0]))
    out = month(world)
    r = out.rows[0]
    assert (r.on, r.gr, r.to_accrue, r.off, r.match) == (True, 350, 650, 0, "Check")
    assert (r.lines[0].amount, r.lines[0].match) == (-50, "Check")
    assert "The GR of Priya Nair is $50.00 more than their part." in r.notes
    if copies == 2:
        assert (out.rows[1].on, out.rows[1].left_out, out.rows[1].gr) == (False, "twice", 0)


def test_a_gr_over_the_bill_keeps_the_tick_when_all_have_a_gr(world):
    cloud(world, got_a=350)
    world.pos[1] |= {"Delivered amount": 700, "Amount to deliver": 5000 - 700}
    world.gr(B, 700, ref="9001", user="THEO LINDQVIST (TLIND)")
    r = one_of(world, "9001")
    assert (r.on, r.to_accrue, r.match) == (True, -50, "Check")


def test_a_split_invoice_too(world):
    order(world, A, 900, received=450)
    order(world, B, 600)
    world.gr(A, 450, ref="INV-770077")
    world.inv("INV-770077", 1000, f"{A}, {B}")
    on_pdf(world, (A, 400), (B, 600), number="INV-770077")
    r = row(month(world), "INV-770077")
    assert (r.lines[0].amount, r.lines[0].match, r.to_accrue) == (-50, "Check", 550)


# -- the rule for a GR dated after the month's end is in one place -----------------------------
@pytest.mark.parametrize(("rule", "gr"), [(True, 1000), (False, 0)])
def test_the_rule_for_a_later_gr_can_be_switched(world, monkeypatch, rule, gr):
    assert accrual.LATER_GR_COUNTS is True
    monkeypatch.setattr(accrual, "LATER_GR_COUNTS", rule)
    order(world, received=1000)
    world.gr(A, 1000, ref="INV-77", day=D(2026, 12, 3))
    world.inv("77", 1000, A, date=D(2026, 11, 20))
    r = one(world, "2026-11")
    assert (r.on, r.gr, r.to_accrue) == (not rule, gr, 1000 - gr)


@pytest.mark.parametrize("rule", [True, False])
def test_also_for_a_shared_invoice(world, monkeypatch, rule):
    monkeypatch.setattr(accrual, "LATER_GR_COUNTS", rule)
    cloud(world, got_a=303)
    world.invoices[0]["Invoice Date"] = D(2026, 11, 20)
    r = row(month(world, "2026-11"), "9001")
    assert (r.gr, r.to_accrue, r.off) == ((303, 697, 0) if rule else (0, 1000, 0))
