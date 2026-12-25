"""The month's accrual (docs/ACCRUAL.md): which invoices, how much, and with which coding."""

import datetime as dt

import pytest

from ap.accrual import accrue, last_day
from ap.accrual_coding import coding_of, typed_coding
from ap.accrual_model import AccrualChoice, AccrualCoding, ChosenLine, EarlierAccrual
from ap.demo import build_world
from ap.model import EngineInput, LineRule, Recorded, RefNote, Setup
from ap.new_invoice_model import Field, ItemMark, NewInvoice

from ..engine.world import HALDEN, NIMBUS, ORCHARD, TESSERA, TODAY, World

A, B, C, PR = 4500700111, 4500700222, 4500700333, 2000700444
GL, GL2 = "69990001", "69990002"
WBS, WBS2 = "1391-300001", "1391-300002"
CC = "E999999001"
MONTH = "2026-12"
D = dt.date


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def month(world, name=MONTH, choices=None, today=TODAY, **more):
    inp = world.input().model_copy(update={"today": today})
    out = accrue(inp, name, choices, **more)
    check(out)
    return out


def check(out):
    """What is always true: a row is its lines, and a total its rows, to the cent."""
    for r in out.rows:
        assert r.to_accrue == round(sum(x.amount for x in r.lines), 2), r.id
        for x in r.lines:
            assert x.match != "Matched" or (x.coding.gl and (x.coding.wbs or x.coding.cost_center))
            assert x.match != "Matched" or x.coding.wbs[:4] in ("", r.company)
            assert x.reason and (x.coding is None) == (x.source is None)
    seen = {(t.company, t.currency) for t in out.totals}
    assert len(seen) == len(out.totals)
    for t in out.totals:
        mine = [r for r in out.rows if r.on and (r.company, r.currency) == (t.company, t.currency)]
        assert t.invoices == len(mine)
        assert t.to_accrue == round(sum(x.amount for r in mine for x in r.lines), 2)


def row(out, number="77"):
    (r,) = [r for r in out.rows if r.number == str(number)]
    return r


def one(world, name=MONTH, choices=None, **more):
    return row(month(world, name, choices, **more))


def codes(line) -> tuple:
    c = line.coding
    return (c.gl, c.wbs, c.cost_center) if c else ()


def order(world, num=A, value=1000.0, **more):
    world.po(num, value, **{"gl": GL} | more)


def key(number="77", vendor=HALDEN):
    return f"{number}|{vendor}"


# -- which invoices ----------------------------------------------------------------------------
def test_the_last_day_of_a_month():
    assert [last_day(m).day for m in ("2026-02", "2028-02", "2026-12")] == [28, 29, 31]


def test_a_pending_invoice_is_ticked_with_its_whole_amount(world):
    order(world)
    world.inv("77", 1000, A)
    r = one(world)
    assert (r.on, r.left_out, r.reason, r.gr, r.to_accrue) == (True, None, "", 0, 1000)
    assert (r.match, codes(r.lines[0])) == ("Matched", (GL, WBS, ""))
    assert (r.company, r.currency, r.amount, r.prpo) == ("1391", "USD", 1000, str(A))


@pytest.mark.parametrize("day", [D(2026, 12, 1), D(2026, 12, 31), D(2025, 6, 2)])
def test_every_date_up_to_the_last_day_belongs(world, day):
    world.inv("77", 1000, date=day)
    assert one(world).on


def test_an_invoice_of_the_next_month_is_left_out_also_over_the_new_year(world):
    world.inv("77", 1000, date=D(2027, 1, 1))
    r = one(world, today=D(2027, 1, 4))
    assert (r.on, r.left_out, r.reason) == (False, "later_month", "It is for January 2027.")
    assert one(world, "2027-01", today=D(2027, 1, 4)).on


def test_a_december_bill_for_january_is_for_a_later_month(world):
    world.inv("77", 1000, text="Office rent - January 2027", date=D(2026, 12, 15))
    world.inv("78", 1000, text="Office rent - December 2026", date=D(2026, 12, 15))
    out = month(world)
    assert row(out).left_out == "later_month"
    assert row(out, 78).on
    assert one(world, "2027-01").on


@pytest.mark.parametrize(
    ("recorded", "there", "why"),
    [
        (D(2026, 11, 30), False, None),
        (D(2026, 12, 1), True, "Recorded on 12/01/2026, after the month's end."),
    ],
)
def test_recorded_by_the_end_is_gone_and_recorded_after_it_is_left_out(
    world, recorded, there, why
):
    order(world, received=1000, invoiced=1000)
    world.gr(A, 1000, ref="77", day=D(2026, 12, 1))
    world.inv("77", 1000, A, "Yes", date=D(2026, 11, 20), recorded=recorded)
    rows = month(world, "2026-11").rows
    assert bool(rows) == there
    if there:
        assert (rows[0].on, rows[0].left_out, rows[0].reason) == (False, "recorded_after", why)
        assert rows[0].to_accrue == 1000  # its GR is of the next month too
        r = one(world, "2026-11", {key(): AccrualChoice(on=True)})
        assert (r.on, r.chosen, r.to_accrue) == (True, True, 1000)


def test_recorded_after_the_end_less_the_gr_of_the_month(world):
    order(world, received=1000, invoiced=1000)
    world.gr(A, 1000, ref="77", day=D(2026, 11, 28))
    world.inv("77", 1000, A, "Yes", date=D(2026, 11, 20), recorded=D(2026, 12, 2))
    r = one(world, "2026-11")
    assert (r.on, r.gr, r.to_accrue) == (False, 1000, 0)


def test_recorded_after_the_end_and_its_gr_is_not_known(world):
    order(world, received=1000, invoiced=1000)
    world.inv("77", 1000, A, "Yes", date=D(2026, 11, 20), recorded=D(2026, 12, 2))
    r = one(world, "2026-11")
    assert r.notes[0] == "AP cannot tell whether a GR for it was posted by 11/30/2026."


def test_one_of_another_month_can_be_added(world):
    order(world, received=1000, invoiced=1000)
    world.inv("77", 1000, A, "Yes", date=D(2026, 11, 20), recorded=D(2026, 11, 25))
    r = one(world, choices={key(): AccrualChoice(on=True)})
    assert r.on and "It was recorded on 11/25/2026: its cost is in SAP." in r.notes
    assert not month(world, choices={key(): AccrualChoice(on=False)}).rows


def test_na_is_not_there(world):
    world.inv("77", 1000, paid_by="N/A")
    assert not month(world).rows


def test_paid_without_a_date_recorded(world):
    world.inv("77", 1000, paid=D(2026, 12, 10))
    r = one(world)
    assert (r.on, r.left_out) == (False, "paid")


def test_recorded_in_ap_before_the_tracker_says_so(world):
    world.inv("77", 1000, "N/A", "N/A")
    said = {key(): Recorded(at=dt.datetime(2026, 12, 17, 9), act="a")}
    r = one(world, recorded=said)
    assert (r.on, r.left_out) == (False, "recorded_in_ap")
    assert r.reason == "AP has it as recorded in SAP since 12/17/2026."


def test_entered_twice_is_accrued_once(world):
    order(world)
    world.inv("INV-770077", 1000, A)
    world.inv("inv 770077", 1000, A)
    out = month(world)
    assert [(r.on, r.left_out) for r in out.rows] == [(True, None), (False, "twice")]
    assert out.rows[1].reason == "Row 2 has the same vendor and invoice number."
    world.mark(f"INV-770077|{HALDEN}|DUP|2", "wrong")
    assert [r.on for r in month(world).rows] == [True, True]


def test_entered_twice_and_one_is_recorded(world):
    order(world, invoiced=1000, received=1000)
    world.inv("770077", 1000, A)
    world.inv("770077", 1000, A, "Yes", recorded=D(2026, 12, 3))
    (r,) = month(world).rows
    assert (r.row, r.on, r.left_out) == (2, False, "twice")


def test_a_credit_memo_entered_twice(world):
    world.inv("CM-9907", -80)
    world.inv("CM-9907", -80)
    assert [r.on for r in month(world).rows] == [True, False]


@pytest.mark.parametrize(
    ("cells", "why"),
    [
        ({"amount": "about 900"}, "The tracker has no amount that AP can read."),
        ({"amount": None}, "The tracker has no amount that AP can read."),
        ({"cur": None}, "The tracker has no currency for it."),
        ({"gst": "1.234", "cur": "CAD", "cc": 1320},
         "AP cannot read the GST or QST in the tracker."),
        ({"cc": 9999}, "The tracker's Company says 9999, which AP cannot use."),
        ({"date": None}, "The tracker has no invoice date that AP can read."),
        ({"status": "Later"}, "The tracker's Status says Later, which AP cannot use."),
    ],
)  # fmt: skip
def test_what_cannot_be_read_is_left_out(world, cells, why):
    world.inv("77", cells.pop("amount", 900), **cells)
    r = one(world)
    assert (r.on, r.left_out, r.reason) == (False, "unreadable", why)


def test_an_unreadable_amount_has_to_be_typed_before_it_is_ticked(world):
    world.inv("77", "about 900")
    r = one(world, choices={key(): AccrualChoice(on=True)})
    assert (r.on, r.amount) == (False, None) and "Type the amount to accrue first." in r.notes
    r = one(world, choices={key(): AccrualChoice(on=True, amount=912.5)})
    assert (r.on, r.to_accrue) == (True, 912.5)


def new(**cells) -> NewInvoice:
    fields = {"company": "1391 - US", "vendor": "Halden Fiber", "vendor_id": str(HALDEN),
              "number": "77", "invoice_date": "2026-12-10", "currency": "USD", "amount": 500.0,
              "prpo": str(A)} | cells  # fmt: skip
    found = {k: Field(value=v) for k, v in fields.items()}
    return NewInvoice(id="abc", pdf_name="x.pdf", state="enter", **found)


def test_saved_in_new_invoices_and_not_in_the_tracker(world):
    order(world)
    r = one(world, new=[new()])
    assert (r.id, r.on, r.left_out, r.to_accrue) == ("new|abc", False, "new", 500)
    assert codes(r.lines[0]) == (GL, WBS, "")
    assert one(world, choices={"new|abc": AccrualChoice(on=True)}, new=[new()]).on
    there = new().model_copy(update={"marks": [ItemMark(kind="In Tracker", rows=[2])]})
    later = new(invoice_date="2027-01-02")
    done = new().model_copy(update={"state": "done"})
    assert not month(world, new=[there, later, done]).rows


def test_a_new_invoice_with_nothing_read(world):
    r = month(world, new=[new(**dict.fromkeys(NewInvoice.model_fields.keys() & {
        "company", "vendor", "vendor_id", "number", "invoice_date", "currency", "amount",
        "prpo"}))]).rows[0]  # fmt: skip
    assert (r.on, r.amount, r.match) == (False, None, "No Match")


# -- how much ----------------------------------------------------------------------------------
def test_a_full_gr_starts_without_a_tick(world):
    order(world, received=1000)
    world.gr(A, 1000, ref="77")
    world.inv("77", 1000, A)
    r = one(world)
    assert (r.on, r.left_out, r.reason) == (False, "full_gr", "SAP has a GR for all of it.")
    assert (r.gr, r.to_accrue) == (1000, 0)


def test_a_partial_gr_accrues_the_rest(world):
    order(world, received=400.1)
    world.gr(A, 400.1, ref="77")
    world.inv("77", 1000, A, "Partial")
    r = one(world)
    assert (r.on, r.gr, r.to_accrue) == (True, 400.1, 599.9)


def test_a_gr_within_the_tolerance_is_a_full_one(world):
    order(world, received=998)
    world.gr(A, 998, ref="77")
    world.inv("77", 1000, A)
    r = one(world)
    assert (r.on, r.left_out, r.to_accrue) == (False, "full_gr", 2)


def test_a_gr_of_more_than_the_invoice(world):
    order(world, value=5000, received=1100)
    world.gr(A, 1100, ref="INV-770077")
    world.inv("INV-770077", 1000, A)
    r = row(month(world), "INV-770077")
    assert (r.on, r.gr, r.to_accrue) == (False, 1000, 0)
    assert r.notes == ["The GR in SAP is $100.00 more than the invoice."]


def test_a_gr_after_the_months_end_is_said(world):
    order(world, received=1000)
    world.gr(A, 1000, ref="77", day=D(2026, 12, 3))
    world.inv("77", 1000, A, date=D(2026, 11, 20))
    r = one(world, "2026-11")
    assert (r.on, r.gr, r.gr_after) == (False, 1000, 1000)
    assert "$1,000.00 of its GR is dated after 11/30/2026." in r.notes


def test_a_gr_that_may_be_anothers_is_said(world):
    order(world, received=600)
    world.gr(A, 600)  # it names nothing and is another amount
    world.inv("77", 1000, A)
    r = one(world)
    assert (r.on, r.gr, r.to_accrue) == (True, 600, 400) and r.notes


def test_the_tracker_says_yes_and_sap_has_no_gr(world):
    order(world)
    world.inv("77", 1000, A, "Yes")
    r = one(world)
    assert (r.on, r.to_accrue) == (True, 1000)
    assert r.notes == ["The tracker says GR Yes, but AP found no GR in SAP for it."]


def test_a_gr_that_is_only_suggested_is_not_taken_off_but_said(world):
    order(world, value=500)
    order(world, B, 500, received=500)
    world.gr(B, 500)
    world.inv("77", 500, A)
    r = one(world)
    assert (r.on, r.gr, r.to_accrue) == (True, 0, 500)
    assert r.notes == ["Today suggests a GR in SAP for it. Check that first: it is not taken off "
                       "here."]  # fmt: skip


def cad(world, received):
    order(world, value=1000, received=received, cc=1320, cur="CAD", wbs="1320-300001")
    if received:
        world.gr(A, received, ref="77", cc=1320, cur="CAD")
    world.inv("77", 1149.75, A, cc=1320, cur="CAD", gst=50, qst=99.75)
    return one(world)


@pytest.mark.parametrize(
    ("received", "on", "left"), [(0, True, 1149.75), (600, True, 549.75), (1000, False, 149.75)]
)
def test_cad_with_gst_and_qst(world, received, on, left):
    r = cad(world, received)
    assert (r.on, r.currency, r.taxes, r.to_accrue) == (on, "CAD", 149.75, left)
    assert r.match == "Matched" and len(r.lines) == 1
    if received == 1000:
        assert r.reason == "SAP has a GR for all of it before GST and QST."


def test_us_sales_tax_is_in_the_amount(world):
    order(world)
    world.inv("77", 107, A)
    assert one(world).to_accrue == 107


def test_a_credit_memo_is_negative(world):
    order(world)
    world.inv("CM-5", -120.55, A)
    r = row(month(world), "CM-5")
    assert (r.on, r.to_accrue, r.match) == (True, -120.55, "Matched")


def test_a_credit_memo_whose_gr_is_reversed(world):
    order(world, received=880, invoiced=1000)
    world.inv("CM-5", -120, A)
    r = row(month(world), "CM-5")
    assert (r.on, r.left_out, r.gr, r.to_accrue) == (False, "full_gr", -120, 0)
    assert r.reason == "SAP has the GR reversal for all of it."


@pytest.mark.parametrize("gr", [450.0, 600.0])
def test_an_invoice_and_its_credit_memo_are_together_what_is_not_in_sap(world, gr):
    order(world, value=5000, received=gr)
    world.gr(A, gr, ref="77")
    world.inv("77", 600, A)
    world.inv("77-CM", -150, A)
    out = month(world)
    ticked = round(sum(r.to_accrue for r in out.rows if r.on), 2)
    assert ticked == round(450 - gr, 2)


def test_currencies_and_companies_are_never_added(world):
    world.inv("1", 100.1)
    world.inv("2", 200.2)
    world.inv("3", 300, cur="CAD")
    world.inv("4", 400, cc=1279)
    world.inv("5", -0.3)
    found = [(t.company, t.currency, t.invoices, t.to_accrue, t.uncoded)
             for t in month(world).totals]  # fmt: skip
    assert found == [("1279", "USD", 1, 400, 400), ("1391", "CAD", 1, 300, 300),
                     ("1391", "USD", 3, 300, 300)]  # fmt: skip


def test_exports_from_before_the_months_end_are_said(world):
    world.inv("77", 1000)
    assert month(world).warnings == []  # the month has not ended: they are from today
    assert month(world, today=D(2027, 1, 4)).warnings == [
        "The SAP exports are from 12/18/2026. GRs posted since then are missing."
    ]
    assert month(world, "2026-11", today=D(2027, 1, 4)).warnings == []


# -- coding: the tracker and its PO ------------------------------------------------------------
@pytest.mark.parametrize(
    ("gl", "cost", "match", "coding", "reason"),
    [
        (GL, WBS, "Matched", (GL, WBS, ""), f"The tracker and PO {A} have this coding."),
        (GL2, WBS, "Likely", (GL2, WBS, ""),
         f"The tracker has this coding, and PO {A} another."),
        (GL, None, "Matched", (GL, WBS, ""), f"PO {A} has this coding."),
        (GL2, None, "Likely", (GL, WBS, ""), f"PO {A} has this coding. The tracker has GL {GL2}."),
        (None, CC, "Likely", (GL, WBS, ""),
         f"PO {A} has this coding. The tracker has cost center {CC}."),
        ("1/2", "3/4/5", "Likely", (GL, WBS, ""), f"PO {A} has this coding."),
        (f"{GL}/{GL2}", WBS, "Matched", (GL, WBS, ""), f"PO {A} has this coding."),
        (f"{GL2}/{GL2}", f"{WBS}/{WBS2}", "Check", (),
         "The tracker has several codings, and not how much is on each."),
    ],
)  # fmt: skip
def test_the_tracker_against_the_po(world, gl, cost, match, coding, reason):
    order(world)
    world.inv("77", 1000, A, gl=gl, cost=cost)
    (x,) = one(world).lines
    assert (x.match, codes(x), x.reason) == (match, coding, reason)


def test_the_po_stays_a_choice_when_the_tracker_differs(world):
    order(world)
    world.inv("77", 1000, A, gl=GL2, cost=f"CC {CC}")
    (x,) = one(world).lines
    assert [(o.source, o.coding.gl) for o in x.options] == [("tracker", GL2), ("po", GL)]
    assert codes(x) == (GL2, "", CC)


def test_the_tracker_alone(world):
    world.inv("77", 1000, "N/A", "N/A", gl=GL, cost=CC)
    (x,) = one(world).lines
    assert (x.match, x.source, x.reason) == (
        "Matched", "tracker", "The tracker has this GL and cost center.")  # fmt: skip


def test_leading_zeros_of_a_gl_do_not_count(world):
    order(world, gl=f"00{GL}")
    world.inv("77", 1000, A, gl=GL, cost=WBS)
    assert one(world).match == "Matched"


def test_a_po_with_several_lines_of_one_coding(world):
    order(world, value=300)
    order(world, value=700, line=20)
    world.inv("77", 1000, A)
    assert one(world).match == "Matched"


def lines(world, texts=("Cables", "Racks")):
    order(world, value=300, text=texts[0])
    order(world, value=700, line=20, gl=GL2, text=texts[1])


def test_a_po_with_several_codings_and_one_line_of_this_amount(world):
    lines(world)
    world.inv("77", 700, A)
    (x,) = one(world).lines
    assert (x.match, codes(x), x.reason) == (
        "Matched", (GL2, WBS, ""), f"Line 20 of PO {A} has this amount.")  # fmt: skip
    assert [o.coding.gl for o in x.options] == [GL2, GL]


def test_the_line_is_found_by_the_amount_before_tax(world):
    order(world, value=300, cc=1320, cur="CAD", wbs="1320-300001")
    order(world, value=1000, line=20, gl=GL2, cc=1320, cur="CAD", wbs="1320-300001")
    world.inv("77", 1149.75, A, cc=1320, cur="CAD", gst=50, qst=99.75)
    (x,) = one(world).lines
    assert (x.match, x.coding.gl, x.amount) == ("Matched", GL2, 1149.75)


def test_else_the_line_with_this_text(world):
    lines(world, ("Rent November", "Rent December"))
    world.inv("77", 650, A, text="Office rent - December 2026")
    (x,) = one(world).lines
    assert (x.match, x.coding.gl, x.reason) == (
        "Likely", GL2, f"Line 20 of PO {A} has this text.")  # fmt: skip


@pytest.mark.parametrize("amount", [650, 1000])
def test_else_a_person_chooses_and_nothing_is_divided(world, amount):
    lines(world)
    world.inv("77", amount, A)
    (x,) = one(world).lines
    assert (x.match, x.coding, len(x.options)) == ("Check", None, 2)
    assert x.reason == f"PO {A} has 2 codings, and no line with only this amount."


def test_two_lines_of_the_amount_with_other_codings(world):
    order(world, value=500)
    order(world, value=500, line=20, gl=GL2)
    world.inv("77", 500, A)
    assert one(world).match == "Check"


def test_a_po_without_a_gl(world):
    world.po(A, 1000)
    world.inv("77", 1000, A)
    (x,) = one(world).lines
    assert (x.match, codes(x), x.reason) == ("Check", ("", WBS, ""), f"PO {A} has no GL.")


def test_a_po_that_is_not_in_saps_lists(world):
    world.inv("77", 1000, A)
    r = one(world)
    assert (r.match, r.notes) == ("No Match", [f"PO {A} is not in SAP's lists."])


def test_after_a_missing_po_the_next_source_is_at_best_likely(world):
    world.inv("77", 1000, A)
    was = EarlierAccrual(month="2026-11", company="1391", vendor="Halden Fiber", number="77",
                         amount=1000,
                         lines=[ChosenLine(amount=1000, coding=coding_of(GL, WBS))])  # fmt: skip
    r = one(world, earlier=[was])
    assert (r.match, codes(r.lines[0])) == ("Likely", (GL, WBS, ""))
    assert r.notes == [f"PO {A} is not in SAP's lists."]


def test_a_po_of_another_vendor(world):
    order(world, vendor=TESSERA)
    world.inv("77", 1000, A)
    (x,) = one(world).lines
    assert x.match == "Check" and "belongs to another vendor" in x.reason


def test_another_currency_than_the_po(world):
    order(world, cur="CAD")
    world.inv("77", 1000, A)
    (x,) = one(world).lines
    assert x.match == "Check" and "is in CAD" in x.reason


# -- coding: several POs in one cell -----------------------------------------------------------
def two_pos(world, gl2=GL2):
    order(world, A, 400)
    order(world, B, 600, gl=gl2)


def test_several_pos_with_one_coding(world):
    two_pos(world, GL)
    world.inv("77", 1000, f"{A}, {B}")
    (x,) = one(world).lines
    assert (x.match, x.reason) == ("Matched", f"PO {A} and PO {B} have this coding.")


def test_several_pos_and_no_amounts(world):
    two_pos(world)
    world.inv("77", 1000, f"{A}, {B}")
    (x,) = one(world).lines
    assert (x.match, x.coding, [o.ref for o in x.options]) == ("Check", None, [str(A), str(B)])


def on_pdf(world, *parts, number="77", vendor=HALDEN):
    world.state = {"invoice_refs": {number: [[str(ref), a, str(vendor)] for ref, a in parts]}}


def test_several_pos_with_the_amounts_on_the_pdf(world):
    order(world, A, 400, received=400)
    order(world, B, 600, gl=GL2, received=100.5)
    world.gr(A, 400, ref="77")
    world.gr(B, 100.5, ref="77")
    world.inv("77", 1000, f"{A}, {B}")
    on_pdf(world, (A, 400), (B, 600))
    r = one(world)
    assert [(x.billed, x.gr, x.amount, x.coding.gl, x.match) for x in r.lines] == [
        (400, 400, 0, GL, "Matched"), (600, 100.5, 499.5, GL2, "Matched")]  # fmt: skip
    assert (r.on, r.gr, r.to_accrue, r.off, r.match) == (True, 500.5, 499.5, 0, "Matched")


def test_all_parts_with_a_full_gr(world):
    for n, a in ((A, 400), (B, 600)):
        order(world, n, a, received=a)
        world.gr(n, a, ref="77")
    world.inv("77", 1000, f"{A}, {B}")
    on_pdf(world, (A, 400), (B, 600))
    assert (one(world).on, one(world).left_out) == (False, "full_gr")


def test_a_part_on_a_pr_and_a_part_on_nothing(world):
    order(world, A, 400)
    world.pr(PR, 500, gl=GL2, cost_center=CC, wbs=None)
    world.inv("77", 1000, f"{A}/PR {PR}")
    on_pdf(world, (A, 400), (PR, 500), ("Freight", 100))
    r = one(world)
    assert [(x.label, x.amount, x.match) for x in r.lines] == [
        (f"PO {A}", 400, "Matched"), (f"PR {PR}", 500, "Matched"),
        ("Freight", 100, "No Match")]  # fmt: skip
    assert (r.match, r.to_accrue) == ("No Match", 1000)


def test_parts_that_are_not_the_invoice(world):
    two_pos(world)
    world.inv("77", 1000, f"{A}, {B}")
    on_pdf(world, (A, 400), (B, 550))
    r = one(world)
    assert (r.to_accrue, r.off, r.match) == (1000, 50, "No Match")
    assert [x.match for x in r.lines] == ["Check", "Check", "No Match"]
    assert "The parts are $50.00 less than the invoice." in r.notes
    assert not [x for x in r.lines if x.match == "Matched"]


@pytest.mark.parametrize(("gl2", "match"), [(GL, "Matched"), (GL2, "Check")])
def test_the_taxes_of_a_split_invoice(world, gl2, match):
    order(world, A, 400, cc=1320, cur="CAD", wbs="1320-300001")
    order(world, B, 600, cc=1320, cur="CAD", wbs="1320-300001", gl=gl2)
    world.inv("77", 1149.75, f"{A}, {B}", cc=1320, cur="CAD", gst=50, qst=99.75)
    on_pdf(world, (A, 400), (B, 600))
    r = one(world)
    assert (r.to_accrue, r.match, r.off) == (1149.75, match, 0)
    x = r.lines[-1]
    assert (x.key, x.amount, x.match) == ("taxes", 149.75, match)
    picked = {key(): AccrualChoice(parts={"taxes": coding_of(GL, "1320-300001")})}
    assert one(world, choices=picked).match == "Matched"


# -- coding: PRs -------------------------------------------------------------------------------
def test_the_pr_of_the_invoice(world):
    world.pr(PR, 1000, gl=GL2, cost_center=CC, wbs=None)
    world.inv("77", 1000, f"PR {PR}")
    (x,) = one(world).lines
    assert (x.match, x.source, codes(x)) == ("Matched", "pr", (GL2, "", CC))


def test_a_pr_that_became_a_po_counts_as_that_po(world):
    order(world)
    world.pr(PR, 1000, po=A, gl=GL2)
    world.inv("77", 1000, f"PR {PR}")
    (x,) = one(world).lines
    assert (x.match, x.source, codes(x)) == ("Matched", "po", (GL, WBS, ""))


def test_a_pr_with_several_codings(world):
    world.pr(PR, 300, gl=GL)
    world.pr(PR, 700, gl=GL2, line=20)
    world.inv("77", 700, f"PR {PR}")
    world.inv("78", 1000, f"PR {PR}")
    out = month(world)
    assert (row(out).match, row(out).lines[0].coding.gl) == ("Likely", GL2)
    assert (row(out, 78).match, row(out, 78).lines[0].coding) == ("Check", None)


@pytest.mark.parametrize(("status", "why"), [("Cancelled", "is cancelled in SAP."),
                                             (None, "is not in SAP's lists.")])  # fmt: skip
def test_a_pr_that_is_no_help(world, status, why):
    if status:
        world.pr(PR, 1000, gl=GL, status=status)
    world.inv("77", 1000, f"PR {PR}")
    r = one(world)
    assert r.match == "No Match" and r.notes == [f"PR {PR} {why}"]


# -- coding: a closed WBS, another company's ---------------------------------------------------
def closed(world):
    world.setup = Setup(closed_wbs=["1391-100"], current_wbs=["1391-200"])
    order(world, wbs="1391-100001")
    world.inv("77", 1000, A)


def test_a_closed_wbs_has_the_coding_of_the_replacement(world):
    closed(world)
    order(world, B, gl=GL2, wbs="1391-200001")
    world.pr(PR, 1000, po=B, wbs="1391-200001")
    (x,) = one(world).lines
    assert (x.match, codes(x)) == ("Likely", (GL2, "1391-200001", ""))
    assert x.reason == f"PO {B} replaces PO {A}, which is on a closed WBS."
    assert [(o.coding.wbs, o.match) for o in x.options] == [
        ("1391-200001", "Likely"), ("1391-100001", "Check")]  # fmt: skip


def test_a_closed_wbs_without_a_replacement_is_not_selected(world):
    closed(world)
    r = one(world)
    assert (r.match, r.lines[0].coding, len(r.lines[0].options)) == ("Check", None, 1)


def test_a_replacement_with_a_note_is_not_selected(world):
    closed(world)
    order(world, B, gl=GL2, wbs="1391-200001")
    world.pr(PR, 1000, po=B, wbs="1391-200001")
    world.setup.notes = [RefNote(about="PO", ref=str(B), text="Not ours")]
    assert one(world).lines[0].coding is None


def test_the_trackers_closed_wbs_is_only_a_choice(world):
    world.setup = Setup(closed_wbs=["1391-100"])
    world.inv("77", 1000, "N/A", gl=GL, cost="1391-100001")
    r = one(world)
    assert (r.match, r.lines[0].coding) == ("Check", None)
    assert r.lines[0].reason == "WBS 1391-100001 is closed."


def test_another_companys_wbs_becomes_the_same_one_of_this_company(world):
    order(world, cc=1279, wbs="1279-300001")
    order(world, B, 9999, wbs="1391-300001", vendor=TESSERA)
    world.inv("77", 1000, A)
    (x,) = one(world).lines
    assert (x.match, codes(x)) == ("Likely", (GL, "1391-300001", ""))
    assert "belongs to company 1279" in x.reason and "SAP has the same one in 1391" in x.reason
    assert [o.coding.wbs for o in x.options] == ["1391-300001", "1279-300001"]


def test_but_only_when_sap_has_it(world):
    order(world, cc=1279, wbs="1279-300009")
    world.inv("77", 1000, A)
    (x,) = one(world).lines
    assert (x.match, x.coding) == ("Check", None)
    assert x.reason == "WBS 1279-300009 belongs to company 1279, and the invoice is in 1391."


# -- coding: earlier months, suggestions, the vendor -------------------------------------------
def was(**more) -> EarlierAccrual:
    lines = more.pop("codings", [coding_of(GL, WBS)])
    return EarlierAccrual(**{
        "month": "2026-11", "company": "1391", "vendor_id": str(HALDEN), "number": "0077",
        "amount": 1000, "currency": "USD",
        "lines": [ChosenLine(amount=1, coding=c) for c in lines]} | more)  # fmt: skip


def test_an_earlier_accrual_of_the_same_invoice(world):
    world.inv("77", 1000)
    (x,) = one(world, earlier=[was()]).lines
    assert (x.match, x.source, x.reason) == (
        "Matched", "earlier", "It was accrued with this coding in 2026-11.")  # fmt: skip


@pytest.mark.parametrize("more", [{"amount": 999}, {"number": "78"}, {"company": "1279"},
                                  {"vendor_id": "1"}, {"currency": "CAD"}])  # fmt: skip
def test_another_invoice_is_no_help(world, more):
    world.inv("77", 1000)
    assert one(world, earlier=[was(**more)]).match == "No Match"


def test_an_earlier_accrual_on_several_codings(world):
    world.inv("77", 1000)
    (x,) = one(world, earlier=[was(codings=[coding_of(GL, WBS), coding_of(GL2, WBS)])]).lines
    assert (x.match, x.coding, len(x.options)) == ("Check", None, 2)


def test_a_po_with_exactly_this_amount_left(world):
    order(world, value=1500, invoiced=500, received=500, text="Other words")
    world.inv("77", 1000, text="Nothing alike")
    (x,) = one(world).lines
    assert (x.match, x.source, codes(x)) == ("Likely", "suggested", (GL, WBS, ""))


def test_todays_suggestion_is_never_sure(world):
    order(world, text="Splice enclosure kit")
    world.inv("77", 1000, text="Splice enclosure kit")
    (x,) = one(world).lines
    assert (x.match, x.source) == ("Likely", "suggested")
    assert x.reason.startswith(f"Today suggests PO {A} for this invoice")


@pytest.mark.parametrize("more", [{"vendor": TESSERA}, {"cc": 1279}, {"cur": "CAD"},
                                  {"value": 1000.01}])  # fmt: skip
def test_a_po_that_does_not_fit_exactly(world, more):
    order(world, text="Other words", **more)
    world.inv("77", 1000, text="Nothing alike")
    assert one(world).match == "No Match"


def test_two_pos_with_this_amount_left(world):
    order(world, text="Other words")
    order(world, B, gl=GL2, text="More words")
    world.inv("77", 1000, text="Nothing alike")
    (x,) = one(world).lines
    assert (x.match, x.coding, len(x.options)) == ("Check", None, 2)


def test_a_po_with_a_note_is_not_suggested(world):
    order(world, text="Other words")
    world.setup = Setup(notes=[RefNote(about="PO", ref=str(A), text="Not ours")])
    world.inv("77", 1000, text="Nothing alike")
    assert one(world).match == "No Match"


NOVEMBER = D(2026, 11, 1)


def before(world, *codings, start=NOVEMBER):
    for n, (gl, cost) in enumerate(codings):
        day = start - dt.timedelta(days=30 * n)
        world.inv(f"OLD-90{n}", 50, "N/A", "N/A", gl=gl, cost=cost, date=day, recorded=day,
                  paid=day)  # fmt: skip


@pytest.mark.parametrize(
    ("codings", "match", "selected"),
    [
        ([(GL, WBS)] * 3, "Likely", True),
        ([(GL, WBS)] * 3 + [(GL2, WBS)], "Likely", True),
        ([(GL, WBS)] * 2, "Check", True),
        ([(GL, WBS), (GL2, WBS), (GL, WBS)], "Check", False),
        ([(GL, None)] * 3, "No Match", False),
    ],
)
def test_the_vendors_earlier_invoices(world, codings, match, selected):
    before(world, *codings)
    world.inv("77", 1000)
    (x,) = one(world).lines
    assert (x.match, x.coding is not None) == (match, selected)
    if match == "Likely":
        assert x.reason == "The vendor's last 3 invoices had this coding."


def test_only_12_months_and_only_this_company_and_vendor(world):
    before(world, *[(GL, WBS)] * 3, start=D(2025, 11, 1))
    world.inv("OLD-1", 50, "N/A", "N/A", gl=GL, cost=WBS, cc=1279, recorded=D(2026, 11, 1))
    world.inv("OLD-2", 50, "N/A", "N/A", gl=GL, cost=WBS, vendor=ORCHARD,
              recorded=D(2026, 11, 1))  # fmt: skip
    world.inv("77", 1000)
    assert one(world).match == "No Match"


def test_an_earlier_invoice_has_its_pos_coding(world):
    order(world, value=500, received=150, invoiced=150)
    for n in range(3):
        world.inv(f"OLD-90{n}", 50, A, "Yes", recorded=D(2026, 11, 5), date=D(2026, 11, 1))
    world.inv("77", 1000, text="Nothing alike")
    (x,) = one(world).lines
    assert codes(x) == (GL, WBS, "") and x.match == "Likely"


def test_another_gl_than_the_vendor_always_has_is_said_and_changes_nothing(world):
    order(world)
    before(world, *[(GL2, WBS)] * 3)
    world.inv("77", 1000, A)
    r = one(world)
    assert (r.match, r.lines[0].coding.gl) == ("Matched", GL)
    assert r.notes == [
        f"The vendor's 3 earlier invoices in this company used GL {GL2}, not {GL}."
    ]


def test_nothing(world):
    world.inv("77", 1000)
    r = one(world)
    assert (r.on, r.match, r.lines[0].reason) == (True, "No Match", "AP found no coding for it.")
    assert month(world).totals[0].uncoded == 1000


# -- shared invoices ---------------------------------------------------------------------------
def cloud(world, *, got_a=303.0, amount=1000.0, accounts=(("web", 300.0), ("data", 700.0)),
          credit=0.0, tracker_credit=False):  # fmt: skip
    world.share(("Priya Nair", A, ["web"]), ("Theo Lindqvist", B, ["data"]))
    world.setup.cloud_groups[0].coding = f"{GL2} / CC {CC}"
    order(world, A, 5000, received=got_a, vendor=NIMBUS, owner="PRIYA NAIR")
    order(world, B, 5000, vendor=NIMBUS, owner="THEO LINDQVIST", gl=GL2, wbs=WBS2)
    if got_a:
        world.gr(A, got_a, ref="9001", user="PRIYA NAIR (PNAIR)")

    def doc(number, rows, original=None):
        return {"number": number, "credit": bool(original), "original": original, "ties": True,
                "period": "November 2026", "total": round(sum(a for _, a in rows), 2),
                "lines": {n: {"id": n, "page": 2, "amount": a} for n, a in rows}}  # fmt: skip

    docs = {"9001": doc("9001", accounts)}
    world.inv("9001", amount, f"{A}/{B}", vendor=NIMBUS, text="Cloud November")
    if credit:
        docs["9002"] = doc("9002", [("data", -credit)], "9001")
    if tracker_credit:
        world.inv("9002", -credit, B, vendor=NIMBUS)
    world.state = {"aws_docs": docs}


def test_each_part_less_its_gr_with_the_coding_of_its_po(world):
    cloud(world)
    r = one_of(world, "9001")
    assert [(x.label, x.billed, x.gr, x.amount, x.coding.gl, x.match) for x in r.lines] == [
        ("Priya Nair", 300, 303, -3, GL, "Matched"),
        ("Theo Lindqvist", 700, 0, 700, GL2, "Matched"),
    ]
    assert (r.on, r.shared, r.gr, r.to_accrue, r.off, r.match) == (
        True, True, 303, 697, 0, "Matched")  # fmt: skip


def one_of(world, number, choices=None):
    return row(month(world, choices=choices), number)


def test_a_small_negative_line_can_be_put_on_another(world):
    cloud(world)
    was = one_of(world, "9001")
    a, b = (x.key for x in was.lines)
    r = one_of(world, "9001", {was.id: AccrualChoice(net={a: b})})
    (x,) = r.lines
    assert (x.key, x.billed, x.gr, x.amount, x.netted) == (b, 1000, 303, 697, [a])
    assert r.to_accrue == was.to_accrue
    r = one_of(world, "9001", {was.id: AccrualChoice(net={a: "gone", b: b})})
    assert len(r.lines) == 2


def test_an_account_that_nobody_has_is_named(world):
    cloud(world, accounts=(("web", 300.0), ("data", 600.0), ("new_one", 100.0)))
    r = one_of(world, "9001")
    x = r.lines[-1]
    assert (x.amount, x.coding, x.match) == (100, None, "No Match")
    assert x.reason == "No PO is known for the cloud account new_one."
    assert (r.match, r.to_accrue, r.off) == ("No Match", 697, 0)


def test_a_part_whose_po_is_not_in_sap_has_the_coding_of_the_settings(world):
    cloud(world, got_a=0)
    world.pos = [p for p in world.pos if p["Purchasing Document"] != A]
    x = one_of(world, "9001").lines[0]
    assert (codes(x), x.source, x.match) == ((GL2, "", CC), "settings", "Likely")


@pytest.mark.parametrize("entered", [True, False])
def test_a_cloud_credit_memo_is_taken_off_once(world, entered):
    cloud(world, credit=50.0, tracker_credit=entered)
    out = month(world)
    r = row(out, "9001")
    assert (r.to_accrue, r.credits, r.off, r.match) == (647, 50, 0, "Matched")
    if entered:
        c = row(out, "9002")
        assert (c.on, c.left_out, c.reason) == (
            False, "taken_off", "It is taken off invoice 9001 already.")  # fmt: skip


def test_parts_that_miss_a_cent_of_the_invoice(world):
    cloud(world, amount=1000.01)
    r = one_of(world, "9001")
    assert (r.to_accrue, r.off) == (697.01, 0.01)
    assert "The parts are $0.01 less than the invoice." in r.notes
    assert not [x for x in r.lines if x.match == "Matched"]


def test_a_line_given_to_someone_else(world):
    cloud(world, got_a=0, accounts=(("web", 300.0), ("data", 600.0), ("logs", 100.0)))
    world.setup.cloud_groups[0].accounts.append("logs")
    order(world, C, 5000, vendor=NIMBUS, owner="ELENA VOSS", gl="69990003")
    at = dt.datetime(2026, 12, 15, 9)
    world.rules = [LineRule(vendor_id=str(NIMBUS), item="logs", person="Elena Voss", po=str(C),
                            invoice="9001", at=at)]  # fmt: skip
    r = one_of(world, "9001")
    assert sorted((x.label, x.amount, x.coding.gl) for x in r.lines) == [
        ("Elena Voss", 100, "69990003"), ("Priya Nair", 300, GL),
        ("Theo Lindqvist", 600, GL2)]  # fmt: skip
    assert (r.off, r.to_accrue) == (0, 1000)


def test_late_fees_of_the_same_vendor_are_not_split(world):
    cloud(world)
    world.inv("9050", 40, B, vendor=NIMBUS, text="Late fee")
    r = one_of(world, "9050")
    assert (len(r.lines), r.shared, r.to_accrue, r.match) == (1, False, 40, "Matched")


# -- what the person chose ---------------------------------------------------------------------
def pick(gl=GL2, cost=WBS2) -> AccrualCoding:
    return coding_of(gl, cost)


def test_a_tick_and_an_untick(world):
    order(world)
    world.inv("77", 1000, A)
    r = one(world, choices={key(): AccrualChoice(on=False)})
    assert (r.on, r.chosen, r.left_out) == (False, True, None)
    assert month(world, choices={key(): AccrualChoice(on=False)}).totals == []


def test_a_chosen_coding_and_the_pos_one(world):
    order(world)
    world.inv("77", 1000, A)
    (x,) = one(world, choices={key(): AccrualChoice(coding=pick())}).lines
    assert (x.source, x.match, codes(x)) == ("you", "Likely", (GL2, WBS2, ""))
    assert [o.source for o in x.options] == ["you", "po"]
    (x,) = one(world, choices={key(): AccrualChoice(coding=pick(GL, WBS))}).lines
    assert (x.source, x.match) == ("you", "Matched")


def test_choosing_one_of_the_pos_lines(world):
    lines(world)
    world.inv("77", 650, A)
    assert one(world, choices={key(): AccrualChoice(coding=pick(GL2, WBS))}).match == "Matched"


@pytest.mark.parametrize("coding", [pick(GL, "1279-300001"), pick(GL, "1391-100001"),
                                    pick("", WBS), pick(GL, "")])  # fmt: skip
def test_a_choice_that_cannot_be_right_is_marked_and_kept(world, coding):
    world.setup = Setup(closed_wbs=["1391-100"])
    world.inv("77", 1000)
    (x,) = one(world, choices={key(): AccrualChoice(coding=coding)}).lines
    assert (x.match, x.coding) == ("Check", coding) and x.reason != "You chose this coding."


def test_a_typed_amount(world):
    order(world, received=400)
    world.gr(A, 400, ref="77")
    world.inv("77", 1000, A)
    r = one(world, choices={key(): AccrualChoice(amount=750.25)})
    assert (r.gr, r.to_accrue, r.lines[0].amount) == (400, 750.25, 750.25)


def split(*amounts, **more):
    codings = [pick(), pick(GL, WBS), pick(GL, WBS2)]
    return AccrualChoice(
        lines=[ChosenLine(amount=a, coding=c) for a, c in zip(amounts, codings, strict=False)],
        **more,
    )


def test_a_split_by_hand(world):
    world.inv("77", 1000)
    r = one(world, choices={key(): split(333.33, 333.33, 333.34)})
    assert [x.amount for x in r.lines] == [333.33, 333.33, 333.34]
    assert (r.to_accrue, r.match) == (1000, "Matched")


@pytest.mark.parametrize(("amounts", "rest"), [((600, 300), 100), ((600, 500), -100)])
def test_a_split_that_is_not_the_amount(world, amounts, rest):
    world.inv("77", 1000)
    r = one(world, choices={key(): split(*amounts)})
    assert (r.to_accrue, r.lines[-1].amount, r.lines[-1].coding, r.match) == (
        1000, rest, None, "Check")  # fmt: skip


def test_a_split_of_a_typed_amount(world):
    world.inv("77", 1000)
    r = one(world, choices={key(): split(500, 300, amount=800)})
    assert (r.to_accrue, len(r.lines)) == (800, 2)


def test_a_typed_amount_of_a_shared_invoice_is_not_divided(world):
    cloud(world)
    r = one_of(world, "9001", {key("9001", NIMBUS): AccrualChoice(amount=600)})
    assert (r.to_accrue, r.lines[-1].amount, r.lines[-1].coding) == (600, -97, None)


def test_the_coding_of_one_part(world):
    cloud(world)
    k = one_of(world, "9001").lines[1].key
    r = one_of(world, "9001", {key("9001", NIMBUS): AccrualChoice(parts={k: pick(GL, WBS)})})
    assert [(x.source, x.coding.gl) for x in r.lines] == [("po", GL), ("you", GL)]


def about(**more) -> dict:
    said = {"number": "77", "vendor": "Halden Fiber", "amount_was": 1000.0} | more
    return {key(): AccrualChoice(on=False, coding=pick(), amount=5, **said)}


def test_a_choice_stays_while_the_invoice_is_the_same(world):
    world.inv("77", 1000)
    r = one(world, choices=about())
    assert (r.on, r.to_accrue, r.match) == (False, 5, "Matched")


def test_a_choice_after_the_amount_changed_is_check(world):
    world.inv("77", 1000)
    r = one(world, choices=about(amount_was=900.0))
    assert (r.on, r.to_accrue, r.match, codes(r.lines[0])) == (
        False, 1000, "Check", (GL2, WBS2, ""))  # fmt: skip
    assert r.notes == ["Its amount in the tracker was $900.00 when you chose. An amount you typed "
                       "is not used."]  # fmt: skip


@pytest.mark.parametrize("more", [{"number": "76"}, {"vendor": "Tessera Print"}])
def test_a_choice_for_another_invoice_is_not_used(world, more):
    world.inv("77", 1000)
    r = one(world, choices=about(**more))
    assert (r.on, r.chosen, r.to_accrue, r.match) == (True, False, 1000, "No Match")
    assert "is not used" in r.notes[0]


def test_a_choice_for_an_invoice_that_is_gone_is_said(world):
    world.inv("77", 1000)
    out = month(world, choices={"99|1": AccrualChoice(on=True)})
    assert out.warnings == ["Chosen for this month, but no longer in the tracker: 99."]


# -- the settings' text, the made-up company ---------------------------------------------------
@pytest.mark.parametrize(
    ("text", "coding"),
    [
        (f"{GL} / {WBS}", (GL, WBS, "")),
        (f"{GL} / CC {CC}", (GL, "", CC)),
        (WBS, ("", WBS, "")),
        ("", None),
    ],
)
def test_a_coding_as_the_settings_have_it(text, coding):
    c = typed_coding(text)
    assert (c and (c.gl, c.wbs, c.cost_center)) == coding


@pytest.fixture(scope="module")
def company(tmp_path_factory):
    import json

    day = D(2027, 1, 5)
    home = build_world(tmp_path_factory.mktemp("accrual"), day)
    data = home / "AP Matching Data"
    results = json.loads((data / "ap-results.json").read_text(encoding="utf-8"))
    return EngineInput(
        tracker=str(home / "2027 Accounts Payable.xlsx"), exports=str(home / "SAP Exports"),
        today=day, state=results["state"], claude_suggestions=results["suggestions"],
        setup=Setup.model_validate_json((data / "ap-setup.json").read_text(encoding="utf-8")),
    )  # fmt: skip


@pytest.mark.parametrize("name", ["2026-11", "2026-12", "2027-01"])
def test_the_made_up_company(company, name):
    out = accrue(company, name)
    check(out)
    assert out.rows and out.totals
    for r in out.rows:
        assert not r.off, r.id
        if r.amount is not None:
            assert r.to_accrue == round(r.amount - r.credits - r.gr, 2), r.id
        if r.on and r.gr:  # nothing with a full GR is ticked
            assert any(x.amount > 0 for x in r.lines)
    assert out == accrue(company, name)  # the same every time


def test_only_the_1320_ones_are_in_cad(company):
    out = accrue(company, "2027-01")
    assert {(t.company, t.currency) for t in out.totals} == {
        ("1279", "USD"), ("1280", "USD"), ("1320", "CAD"), ("1391", "USD")}  # fmt: skip
