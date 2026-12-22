"""Credit memos that are recorded already, and the room and GR that they leave on their PO."""

from __future__ import annotations

import datetime as dt

import pytest

from ap.engine import posting

from .test_credit_memos import A, B, C, asks_for_a_po
from .test_lines import B as PO_B
from .test_lines import consultants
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
