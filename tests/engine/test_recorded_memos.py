"""Credit memos that are recorded already, and the room and GR that they leave on their PO."""

from __future__ import annotations

import datetime as dt
import time

import pytest

from ap.engine import posting
from ap.model import RunInfo, Snapshot
from ap.reminders import Saved, build_list

from .test_credit_memos import A, B, C, asks_for_a_po
from .test_lines import PRIYA, cloud, consultants
from .test_lines import A as PO_A
from .test_lines import B as PO_B
from .test_who_gets_the_gr import MAYBE, YES, answers, findings
from .world import ORCHARD, TODAY, change, invoice

PO = 4500111222
R, MEMO, NAMED = "R-9009", "X-CR99", "R-9009-CR"
SEP, OCT, NOV, DEC = (dt.date(2026, m, 1) for m in (9, 10, 11, 12))
BEFORE = dt.date(2026, 12, 2)
CELLS = ["No", None, "Partial", "Yes"]


def recorded(world, value, *, memo=400, cell="Yes", when=BEFORE, name=MEMO, seen=True, r=1000,
             reversed_=False, ref="", text="Fiber parts", others=0, split=None):  # fmt: skip
    """R and a credit memo, both recorded. ``others``: the GR for the invoices that wait."""
    back = memo if reversed_ else 0
    got = r - back + others
    world.po(PO, value, got, r - (memo if seen else 0), text=text)
    for amount in split or [r]:
        world.gr(PO, amount, day=SEP, ref=ref)
    if reversed_:
        world.gr(PO, -memo, day=DEC, ref=ref)
    world.inv(R, r, str(PO), "Yes", date=SEP, recorded=OCT, text=text)
    world.inv(name, -memo, str(PO), cell, date=DEC, recorded=when, text=text)


# -- A: its room is in SAP already --------------------
@pytest.mark.parametrize("cell", CELLS)
@pytest.mark.parametrize("name", [MEMO, NAMED, f"{A}-CR"])
def test_a_recorded_memo_gives_no_room_again(world, cell, name):
    """2,000 less 1,000 and plus 400 is 1,400 left: 200 short for 1,600."""
    recorded(world, 2000, cell=cell, name=name, reversed_=True, others=1600)
    world.gr(PO, 1600, day=NOV, ref=A)
    world.inv(A, 1600, f"{PO}/ ", date=NOV)
    rev = world.run()
    assert asks_for_a_po(rev) == {A}
    assert not [c for c in rev.changes if c.field == "PR/PO"]
    assert change(rev, "GR", invoice(rev, A).row).to == "Partial"
    assert "$1,400.00 left" in findings(rev, A)


@pytest.mark.parametrize("text", ["Fiber parts", "Monthly lease"])
@pytest.mark.parametrize("name", [MEMO, f"{A}-CR"])
def test_a_recorded_memo_is_netted_with_nothing(world, text, name):
    recorded(world, 9000, cell="No", name=name, reversed_=True, others=1200, text=text)
    world.gr(PO, 1200, day=NOV)
    world.inv(A, 1600, str(PO), date=NOV, text=text)
    rev = world.run()
    assert change(rev, "GR", invoice(rev, A).row).to == "Partial"
    assert "redit memo" not in findings(rev, A)


@pytest.mark.parametrize("cell", CELLS[:3])
@pytest.mark.parametrize("when", [BEFORE, TODAY])
def test_its_own_row_says_what_is_odd(world, cell, when):
    recorded(world, 9000, cell=cell, when=when, seen=when != TODAY)
    rev = world.run()
    mine = invoice(rev, MEMO)
    assert not [c for c in rev.changes if c.row == mine.row]
    assert "has a Date Recorded" in findings(rev, MEMO) and "not Yes" in findings(rev, MEMO)
    assert mine.next_step.startswith("Check the GR in the tracker")
    assert mine.stage == "waiting_gr" and "GR Not Yes But Recorded" in mine.flags


@pytest.mark.parametrize("cell", ["Yes", "No"])
@pytest.mark.parametrize("need", [900, 1350, 1550])
def test_recorded_on_the_day_of_the_exports(world, cell, need):
    """Nobody knows whether SAP's list has it: 1,000 left without it, 1,400 with it."""
    recorded(world, 2000, cell=cell, when=TODAY, seen=False, others=need)
    world.gr(PO, need, day=NOV, ref=A)
    world.inv(A, need, f"{PO}/ ", date=NOV)
    rev = world.run()
    if need == 1550:  # short either way
        assert asks_for_a_po(rev) == {A}
        return
    assert asks_for_a_po(rev) == set()
    assert change(rev, "GR", invoice(rev, A).row).to == "Yes"
    sure = need == 900
    assert {c.sure for c in rev.changes if c.row == invoice(rev, A).row} == {sure}
    assert ("cannot tell whether SAP" in findings(rev, A)) != sure
    assert (invoice(rev, A).next_step == "Ready to record in SAP") == sure


# -- B: GR that waits for its reversal --------------------
@pytest.mark.parametrize("cell", ["Yes", "No"])
@pytest.mark.parametrize("name", [MEMO, NAMED])
@pytest.mark.parametrize("text", ["Fiber parts", "Monthly lease"])
@pytest.mark.parametrize("split", [[1000], [600, 400], [500, 500]])
@pytest.mark.parametrize("need", [400, 300, 700])
def test_the_gr_of_a_recorded_memo_is_no_proof(world, cell, name, text, split, need):
    recorded(world, 20000, cell=cell, name=name, text=text, split=split)
    world.inv(A, need, str(PO), date=dt.date(2026, 12, 5), text=text)
    rev = world.run()
    mine = [c for c in rev.changes if c.invoice_id == invoice(rev, A).id and c.field == "GR"]
    assert not any(c.sure for c in mine)
    if mine:
        assert "not reversed" in findings(rev, A)
        assert invoice(rev, A).next_step != "Ready to record in SAP"


@pytest.mark.parametrize("ref", ["", A])
@pytest.mark.parametrize("back", [False, True])
@pytest.mark.parametrize("text", ["Fiber parts", "Monthly lease"])
def test_a_gr_of_its_own_stays_sure(world, ref, back, text):
    recorded(world, 20000, reversed_=back, others=400, text=text)
    world.gr(PO, 400, day=NOV, ref=ref)
    world.inv(A, 400, str(PO), date=NOV, text=text)
    assert answers(world.run()) == {A: YES}


def test_a_gr_that_names_it_when_the_other_was_posted_net(world):
    """R was received as 600, less its credit memo: no GR waits for a reversal."""
    recorded(world, 20000, split=[600], others=0)
    world.gr(PO, 400, day=NOV, ref=A)
    world.inv(A, 400, str(PO), date=NOV)
    assert answers(world.run()) == {A: YES}


def test_an_old_memo_does_not_weaken_a_lease_for_ever(world):
    """The GR of each month is whole, so none of it is what the memo of 50 left."""
    world.po(PO, 20000, 3950, 2950, text="Monthly lease")
    for n, amount in enumerate((950, 1000, 1000, 1000)):
        world.gr(PO, amount, day=dt.date(2026, 8 + n, 5))
        when = {"gr": "Yes", "recorded": dt.date(2026, 8 + n, 9)} if n < 3 else {}
        world.inv(f"L-{n}000", 1000, str(PO), date=dt.date(2026, 8 + n, 1), **when)
    world.inv("L-0000-CR", -50, str(PO), "Yes", date=SEP, recorded=SEP)
    assert answers(world.run()) == {"L-3000": YES}


# -- C: one room for Today, Shared Invoices and Reminders --------------------
@pytest.mark.parametrize("name", ["X-CR", "BC-1-CR"])
@pytest.mark.parametrize("memo", [100, 200])
def test_shared_invoices_have_the_same_room(world, name, memo):
    """400 is left for the 600 on this PO, and the credit memo gives 200 back."""
    consultants(world)
    po = world.pos[1]
    po["Net Order Value"] = po["Amount to invoice"] = po["Amount to deliver"] = 400
    world.inv(name, -memo, PO_B, vendor=ORCHARD, date=DEC)
    rev = world.run()
    fits = memo == 200
    assert asks_for_a_po(rev) == (set() if fits else {"BC-1"})
    share = next(s for x in rev.shared for s in x.shares if PO_B in s.pos)
    assert (share.room, share.short) == ((600, 0) if fits else (500, 100))
    posting.where_to_post([share], rev.pos)
    assert share.needs_new == (0 if fits else 100)


# -- D: the room of a memo that names an invoice --------------------
def test_a_memo_that_names_a_recorded_invoice(world):
    world.po(PO, 2000, 1000, 1000)
    world.gr(PO, 1000, day=SEP, ref=R)
    world.inv(R, 1000, str(PO), "Yes", date=SEP, recorded=OCT)
    world.inv(NAMED, -400, str(PO), date=DEC)
    world.inv(A, 1350, str(PO), date=NOV)
    assert asks_for_a_po(world.run()) == set()


@pytest.mark.parametrize("blank", ["invoice", "memo"])
@pytest.mark.parametrize("named", [True, False])
@pytest.mark.parametrize("got", [0, 800])
def test_a_blank_vendor_id(world, blank, named, got):
    world.po(PO, 800, got)
    if got:
        world.gr(PO, got, day=NOV)
    no_id = {"vendor": None, "name": "Halden Fiber"}
    world.inv(A, 1000, str(PO), date=OCT, **(no_id if blank == "invoice" else {}))
    world.inv(f"{A}-CR" if named else MEMO, -200, str(PO), date=DEC,
              **(no_id if blank == "memo" else {}))  # fmt: skip
    rev = world.run()
    assert asks_for_a_po(rev) == set()
    if got:
        assert answers(rev) == {A: YES if named else MAYBE}


def test_what_a_bigger_memo_has_over_belongs_to_the_po(world):
    """300 and 700 less 500 are the 500 that is left."""
    world.po(PO, 500)
    world.inv(A, 300, str(PO), date=OCT)
    world.inv(f"{A}-CR", -500, str(PO), date=DEC)
    world.inv(B, 700, str(PO), date=NOV)
    rev = world.run()
    assert asks_for_a_po(rev) == set()
    world.inv(C, 50, str(PO), date=DEC)
    assert asks_for_a_po(world.run()) == {C}


# -- E: the tracker says Yes, and only a guess makes the GR enough --------------------
@pytest.mark.parametrize("text", ["Fiber parts", "Monthly lease"])
def test_a_yes_in_the_cell_that_rests_on_a_guess(world, text):
    world.po(PO, 9000, 900, text=text)
    world.gr(PO, 900, day=OCT)
    world.inv(A, 1000, str(PO), "Yes", date=OCT, text=text)
    world.inv(MEMO, -100, str(PO), date=DEC, text=text)
    rev = world.run()
    mine = invoice(rev, A)
    assert answers(rev) == {}
    assert mine.stage == "ready"
    what = f"Check that credit memo {MEMO} is for this invoice before recording it"
    assert mine.next_step == what
    assert "only enough with that credit memo" in findings(rev, A)


def test_a_yes_in_the_cell_that_needs_no_memo(world):
    world.po(PO, 9000, 1000, text="Monthly lease")
    world.gr(PO, 1000, day=OCT)
    world.inv(A, 1000, str(PO), "Yes", date=OCT)
    world.inv(MEMO, -100, str(PO), date=DEC)
    assert invoice(world.run(), A).next_step == "Ready to record in SAP"


@pytest.mark.parametrize("when", [None, TODAY])
def test_a_po_that_is_invoiced_for_more_than_its_value(world, when):
    """1,000 less 1,300 and plus 400 is 100 left, not 400."""
    world.po(PO, 1000, 1300, 1300)
    world.gr(PO, 1300, day=SEP, ref=R)
    world.inv(R, 1300, str(PO), "Yes", date=SEP, recorded=OCT)
    world.inv(MEMO, -400, str(PO), "Yes" if when else "No", date=DEC, recorded=when)
    world.inv(A, 300, str(PO), date=NOV)
    rev = world.run()
    assert asks_for_a_po(rev) == {A}
    assert "only $100.00 left" in findings(rev, A)


def test_a_reversal_for_a_memo_does_not_hide_a_gr_of_the_same_amount(world):
    """The 400 of October is A's, and the reversal of 400 is the other credit memo's. The 200 that
    this one left makes them 600, but not C's 600."""
    world.po(PO, 2600, 1200, 600)
    for amount, day in ((600, 8), (360, 9), (240, 9), (400, 10)):
        world.gr(PO, amount, day=dt.date(2026, day, 12))
    world.gr(PO, -400, day=dt.date(2026, 11, 29), ref=MEMO)
    world.inv(R, 600, str(PO), "Yes", date=dt.date(2026, 8, 3), recorded=OCT)
    world.inv("R-9010", 600, str(PO), "Yes", date=SEP, recorded=OCT)
    world.inv(MEMO, -400, str(PO), "Yes", date=NOV, recorded=BEFORE)
    world.inv("X-CR98", -200, str(PO), date=NOV, recorded=BEFORE)
    for number, amount, day in ((A, 400, OCT), (B, 1000, NOV), (C, 600, DEC)):
        world.inv(number, amount, str(PO), date=day)
    assert not any(sure for _, sure in answers(world.run()).values())


def test_a_gr_that_is_partly_reversed_is_whole_too(world):
    """The 500 of August is what the credit memo of 500 left. A has 250, less 50."""
    world.po(PO, 1150, 1400, 700, text="Monthly lease")
    for amount, day in ((250, 8), (250, 8), (700, 9), (250, 10), (-50, 12)):
        world.gr(PO, amount, day=dt.date(2026, day, 4 + len(world.grs)))
    world.inv(R, 500, str(PO), "Yes", date=dt.date(2026, 8, 3), recorded=OCT)
    world.inv("R-9010", 700, str(PO), "Yes", date=SEP, recorded=OCT)
    world.inv(A, 500, str(PO), date=OCT)
    world.inv("X-CR98", -50, str(PO), date=NOV)
    world.inv(MEMO, -500, str(PO), "N/A", date=NOV, recorded=BEFORE)
    assert not any(sure for _, sure in answers(world.run()).values())


def test_the_order_of_the_recorded_rows_changes_nothing(world):
    world.po(PO, 90000, 2100, 1300)
    days = ((200, 8, 15), (200, 8, 19), (600, 9, 12), (400, 9, 12), (-100, 11, 21), (400, 10, 9))
    for amount, month, day in (*days, (400, 11, 1)):
        world.gr(PO, amount, day=dt.date(2026, month, day))
    world.inv(R, 400, str(PO), "Yes", date=dt.date(2026, 8, 3), recorded=OCT)
    world.inv("R-9010", 1000, str(PO), "Yes", date=SEP, recorded=OCT)
    world.inv(MEMO, -100, str(PO), "Yes", date=NOV, recorded=BEFORE)
    for number, day in ((A, OCT), (B, NOV), (C, DEC)):
        world.inv(number, 400, str(PO), date=day)
    before = answers(world.run())
    world.invoices[:2] = world.invoices[1::-1]
    assert answers(world.run()) == before


@pytest.mark.parametrize("cell", ["No", "", "PR 2000123456"])
def test_a_recorded_memo_with_no_po_in_its_cell(world, cell):
    """It is recorded, so AP looks for no PO for it."""
    world.po(PO, 20000, 1000, 1000, text="Monthly lease")
    world.gr(PO, 1000, day=SEP)
    world.inv(R, 1000, str(PO), "Yes", date=SEP, recorded=OCT)
    world.inv(MEMO, -400, cell, date=DEC, recorded=BEFORE)
    rev = world.run()
    assert not rev.changes
    assert invoice(rev, MEMO).next_step.startswith("Check the GR in the tracker")


# -- what a recorded invoice has used is what it is less its credit memo --------------------
PART = ("Partial", True)
APR, MAY = dt.date(2026, 4, 9), dt.date(2026, 5, 20)


def po_with(world, *grs, seen, text="Fiber parts"):
    """``grs``: amount, day and reference. ``seen``: what SAP's list has as invoiced."""
    world.po(PO, 90000, sum(x[0] for x in grs), seen, text=text)
    for amount, day, *ref in grs:
        world.gr(PO, amount, day=day, ref=ref[0] if ref else "")


@pytest.mark.parametrize("text", ["Fiber parts", "Monthly lease"])
@pytest.mark.parametrize("cell", ["Yes", "No"])
@pytest.mark.parametrize("name", [MEMO, NAMED])
@pytest.mark.parametrize("back", [False, True])
@pytest.mark.parametrize("own", [250, 0])
def test_a_gr_that_names_a_waiting_invoice_stays_its_own(world, text, cell, name, back, own):
    """R's GR is 400, less its credit memo. The 500 names B."""
    first = [(500, APR), (-100, MAY)] if back else [(400, APR)]
    mine = [(own, dt.date(2026, 10, 9))] if own else []
    po_with(world, *first, *mine, (500, dt.date(2026, 11, 10), B), seen=400, text=text)
    world.inv(R, 500, str(PO), "Yes", date=APR, recorded=dt.date(2026, 4, 30), text=text)
    world.inv(name, -100, str(PO), cell, date=dt.date(2026, 4, 20), recorded=MAY, text=text)
    world.inv(A, 500, str(PO), date=dt.date(2026, 10, 8), text=text)
    world.inv(B, 500, str(PO), date=dt.date(2026, 11, 4), text=text)
    got = answers(world.run())
    if own:
        assert got == {A: PART, B: YES}
    elif text == "Fiber parts":
        assert got == {B: YES}
    else:  # the same every month: B's GR is offered to A, as without a credit memo
        assert got == {A: MAYBE}


@pytest.mark.parametrize("day", [dt.date(2026, 10, 17), dt.date(2026, 11, 17)])
@pytest.mark.parametrize("memo", [50, 500])
@pytest.mark.parametrize("name", [MEMO, NAMED])
@pytest.mark.parametrize("text", ["Fiber parts", "Monthly lease"])
def test_a_memo_that_left_nothing_weakens_nothing(world, day, memo, name, text):
    """R was received less its credit memo, or not at all. The GR of 500 is A's own."""
    grs = [(500 - memo, APR)] if memo < 500 else []
    po_with(world, *grs, (500, day), seen=500 - memo, text=text)
    world.inv(R, 500, str(PO), "Yes", date=APR, recorded=dt.date(2026, 4, 30), text=text)
    world.inv(name, -memo, str(PO), "Yes", date=dt.date(2026, 5, 1), recorded=MAY, text=text)
    world.inv(A, 500, str(PO), date=dt.date(2026, 10, 8), text=text)
    assert answers(world.run()) == {A: YES}


@pytest.mark.parametrize("memo", [100, 500])
def test_a_yes_in_the_cell_that_rests_on_what_a_memo_left(world, memo):
    po_with(world, (500, APR), *([(400, NOV)] if memo == 100 else []), seen=500 - memo)
    world.inv(R, 500, str(PO), "Yes", date=APR, recorded=dt.date(2026, 4, 30))
    world.inv(MEMO, -memo, str(PO), "Yes", date=dt.date(2026, 5, 1), recorded=MAY)
    world.inv(A, 500, str(PO), "Yes", date=dt.date(2026, 10, 5))
    rev = world.run()
    mine = invoice(rev, A)
    assert answers(rev) == {}
    assert mine.next_step == "Check in SAP that the GR is for this invoice before recording it"
    assert "not reversed" in findings(rev, A) and mine.stage == "ready"


@pytest.mark.parametrize("name", [MEMO, NAMED])
@pytest.mark.parametrize("other", ["X-CR79", R + "-CR2"])
@pytest.mark.parametrize("left, back", [(450, 50), (250, 250), (250, 100)])
def test_one_of_two_memos_is_not_reversed(world, name, other, left, back):
    """What the first one left of R's GR is not A's, although the other one is reversed."""
    po_with(
        world,
        (500, APR),
        (-back, dt.date(2026, 6, 2)),
        (500 - left, NOV, A),
        seen=500 - left - back,
    )
    world.inv(R, 500, str(PO), "Yes", date=APR, recorded=dt.date(2026, 4, 30))
    world.inv(name, -left, str(PO), "Yes", date=dt.date(2026, 5, 1), recorded=MAY)
    world.inv(other, -back, str(PO), "Yes", date=dt.date(2026, 5, 1), recorded=MAY)
    world.inv(A, 500, str(PO), date=dt.date(2026, 10, 5))
    (got,) = answers(world.run()).values()
    assert got != YES, got


def test_what_a_memo_left_of_a_gr_in_two_parts(world):
    """R was received in two parts. The reversal is another credit memo's, and A has no GR."""
    po_with(world, (300, APR), (200, MAY), (-100, NOV), seen=0)
    world.inv(R, 500, str(PO), "Yes", date=APR, recorded=dt.date(2026, 5, 30))
    world.inv(MEMO, -500, str(PO), "Yes", date=dt.date(2026, 6, 1), recorded=OCT)
    world.inv("X-CR80", -100, str(PO), "No", date=OCT)
    world.inv(A, 300, str(PO), date=dt.date(2026, 10, 5))
    assert answers(world.run()).get(A) != YES


def test_a_gr_less_the_credit_says_more_than_no_gr(world):
    """R's 900 was posted less the credit of 100. The 1,000 is not R's because R has no GR."""
    text = "Monthly lease"
    po_with(world, (1000, APR), (900, MAY), (500, OCT), seen=1900, text=text)
    for number, day in (("R-1", APR), (R, MAY)):
        when = day + dt.timedelta(20)
        world.inv(number, 1000, str(PO), "Yes", date=day, recorded=when, text=text)
    world.inv(MEMO, -100, str(PO), "Yes", date=dt.date(2026, 6, 14), recorded=SEP, text=text)
    world.inv("X-CR80", -1000, str(PO), "Yes", date=dt.date(2026, 8, 11), recorded=TODAY, text=text)
    world.inv(A, 1000, str(PO), date=dt.date(2026, 10, 5), text=text)
    world.inv(B, 1000, str(PO), "Yes", date=dt.date(2026, 11, 8), text=text)
    assert invoice(world.run(), B).next_step != "Ready to record in SAP"


# -- recorded on the day of the exports or since --------------------
@pytest.mark.parametrize("when", [TODAY, TODAY + dt.timedelta(1)])
@pytest.mark.parametrize("name", [MEMO, NAMED])
@pytest.mark.parametrize("cell", ["Yes", "No"])
def test_an_invoice_and_its_memo_recorded_together(world, when, name, cell):
    """R used the 800, and the 500 is A's own."""
    po_with(world, (800, NOV), (500, DEC), seen=0)
    world.inv(R, 1000, str(PO), "Yes", date=OCT, recorded=when)
    world.inv(name, -200, str(PO), cell, date=NOV, recorded=when)
    world.inv(A, 500, str(PO), date=DEC)
    assert answers(world.run()) == {A: YES}


@pytest.mark.parametrize("when", [TODAY, TODAY + dt.timedelta(1)])
@pytest.mark.parametrize("ref", ["", A])
@pytest.mark.parametrize("back", [False, True])
@pytest.mark.parametrize("seen", [False, True])
def test_a_reversal_that_is_posted_before_its_memo_is_recorded(world, when, ref, back, seen):
    if seen and when > TODAY:
        return
    first = [(1000, APR), (-100, MAY)] if back else [(900, APR)]
    po_with(world, *first, (1000, OCT, ref), seen=900 if seen else 1000)
    world.inv(R, 1000, str(PO), "Yes", date=APR, recorded=dt.date(2026, 4, 30))
    world.inv(MEMO, -100, str(PO), "Yes", date=dt.date(2026, 4, 25), recorded=when)
    world.inv(A, 1000, str(PO), date=OCT)
    assert answers(world.run()) == {A: YES}


def test_an_invoice_recorded_since_takes_what_the_memos_left(world):
    """R3 is 400 more than the GR that names it: what the two credit memos left. W keeps its own."""
    names_ = ("R-1001", "R-2002", "R-3003", "W-4004")
    days = [dt.date(2026, 8 + n, 5) for n in range(4)]
    grs = [(3600, day, name) for day, name in zip(days, names_, strict=True)]
    po_with(world, *grs, seen=7200 - 400)
    for number, amount, day in zip(names_, (3600, 3600, 4000), days, strict=False):
        when = TODAY if number == "R-3003" else day + dt.timedelta(9)
        world.inv(number, amount, str(PO), "Yes", date=day, recorded=when)
    for n, amount in ((1, 150), (2, 250)):
        world.inv(f"X-CR{n}", -amount, str(PO), "Yes", date=SEP, recorded=OCT)
    world.inv("W-4004", 5000, str(PO), date=days[3])
    rev = world.run()
    assert answers(rev) == {"W-4004": PART}
    assert "not reversed" not in findings(rev, "W-4004")


# -- a credit memo of a shared cloud invoice --------------------
@pytest.mark.parametrize("cell", ["Yes", "No"])
@pytest.mark.parametrize("back", [None, "", "CM-1"])
def test_a_cloud_memo_recorded_before_its_invoice(world, cell, back):
    """Billed 500.05 and received 300. SAP has the credit of 50 already, and it counts for this
    invoice until its GR is reversed."""
    cloud(world, credit=50)
    if back is not None:
        world.gr(PO_A, -50, ref=back, day=dt.date(2026, 12, 14), user="PRIYA NAIR (PNAIR)")
    memo = next(i for i in world.invoices if i["Invoice #"] == "CM-1")
    memo |= {"GR": cell, "Date Recorded": dt.date(2026, 12, 12)}
    world.pos[0]["Invoiced amount"] = -50
    world.pos[0]["Delivered amount"] = 300 if back is None else 250
    world.pos[0]["Amount to invoice"] = 5050
    rev = world.run()
    post = 150.05 if back is None else 200.05
    mine = next(s for x in rev.shared for s in x.shares if s.person == PRIYA)
    assert (mine.billed, mine.to_post, mine.short) == (500.05, post, 0)
    now = dt.datetime(2026, 12, 18, 15, tzinfo=dt.UTC)
    shown = {k: getattr(rev, k) for k in ("invoices", "changes", "shared", "pos")}
    found = build_list(
        Snapshot(run=RunInfo(today=TODAY, refreshed_at=now), **shown), Saved(), TODAY, now
    )
    (hers,) = [p for p in found.people if p.person.name == PRIYA]
    assert [(r.missing, r.amount) for r in hers.rows] == [("GR", post)]


# -- quick --------------------
def test_many_memos_are_quick(world):
    for q in range(4):
        po, total = PO + q, 0
        for n in range(8):
            day = dt.date(2026, 1 + n, 3 + n)
            world.gr(po, 1000 + 37 * n, day=day)
            world.inv(f"R{q}-{1000 + n}", 1000 + 37 * n, str(po), "Yes", date=day, recorded=day)
            total += 1000 + 37 * n
        for n, amount in enumerate((51.3, 78.1, 105.7, 36.9, 65.7)):
            world.inv(f"X{q}-CR{n}", -amount, str(po), "Yes", date=MAY, recorded=MAY)
            total -= amount
        for n in range(13):
            world.inv(f"W{q}-{3000 + n}", 1000 + n, str(po), date=dt.date(2026, 10, 1 + n))
            world.gr(po, 500, day=dt.date(2026, 11, 1 + n))
            world.gr(po, 500 + n, day=dt.date(2026, 11, 2 + n))
        for n in range(2):
            world.inv(f"P{q}-CR{n}", -(20 + n), str(po), date=DEC)
        got = sum(g["Amount DC"] for g in world.grs if g["Purchase order"] == po)
        world.po(po, 9000000, got, round(total, 2))
    start = time.process_time()
    world.run()
    assert time.process_time() - start < 3


# -- J: what the second look found --------------------
@pytest.mark.parametrize("text", ["Fiber parts", "Monthly lease"])
@pytest.mark.parametrize("name", [MEMO, NAMED])
def test_a_yes_that_needs_one_of_two_memos_is_checked(world, text, name):
    """GR 400 of its own: the rest is what the recorded memo left, or the memo that waits."""
    po_with(world, (500, APR), (400, NOV), seen=400, text=text)
    world.inv(R, 500, str(PO), "Yes", date=APR, recorded=dt.date(2026, 4, 30), text=text)
    world.inv(name, -100, str(PO), "Yes", date=dt.date(2026, 5, 1), recorded=MAY, text=text)
    world.inv(A, 500, str(PO), "Yes", date=dt.date(2026, 10, 5), text=text)
    world.inv("X-CR78", -100, str(PO), date=NOV, text=text)
    mine = invoice(world.run(), A)
    assert mine.stage == "ready"
    assert mine.next_step.startswith("Check ")


def test_a_memo_is_not_for_an_invoice_of_a_later_date(world):
    """The memo of May is for the invoice of April, so that one's GR may still be there."""
    jul = dt.date(2026, 7, 9)
    po_with(world, (800, APR), (800, dt.date(2026, 7, 16)), seen=800)
    world.inv(R, 800, str(PO), "Yes", date=APR, recorded=dt.date(2026, 4, 30))
    world.inv(MEMO, -800, str(PO), "Yes", date=dt.date(2026, 5, 1), recorded=MAY)
    world.inv("R-33333", 800, str(PO), "Yes", date=jul, recorded=dt.date(2026, 7, 23))
    world.inv("R-33333-CR", -100, str(PO), "Yes", date=jul, recorded=TODAY + dt.timedelta(1))
    world.inv(A, 800, str(PO), date=dt.date(2026, 10, 5))
    assert not any(sure for _, sure in answers(world.run()).values())
