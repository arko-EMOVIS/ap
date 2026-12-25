"""What a person can set: the tolerance, the age of a PO, and notes about one number."""

import datetime as dt

import pytest

from ap.engine.util import tolerance, using
from ap.model import RefNote, Setup

from .world import TESSERA, change, invoice, order

PO, PO2, PO3 = 4500111222, 4500111333, 4500111444
PR, PR2 = 2000111222, 2000111333
WHY = "Kept for the March invoice"


def note(ref, text=WHY, about="PO"):
    return RefNote(about=about, ref=str(ref), text=text)


def says(rev, number="77120"):
    return " ".join(invoice(rev, number).findings)


def test_the_tolerance_is_the_same_number_as_before():
    for cents in [*range(0, 700_000, 37), 499_999, 500_000, 500_001, 123_456_789]:
        net = cents / 100
        before = round(min(abs(net) * 0.005, 25.00), 2)
        assert tolerance(net) == tolerance(-net) == before
        with using(Setup()):
            assert tolerance(net) == before


def test_another_tolerance_holds_only_inside():
    with using(Setup(tolerance_percent=1, tolerance_cap=100)):
        assert (tolerance(1000), tolerance(1_000_000)) == (10, 100)
        with using(Setup(tolerance_percent=0)):
            assert tolerance(1000) == 0
        assert tolerance(1000) == 10
    assert tolerance(1000) == 5


@pytest.mark.parametrize(
    ("percent", "cap", "gr"), [(0.5, 25, "Partial"), (1, 100, "Yes"), (1, 50, "Partial")]
)
def test_the_tolerance_decides_what_covers(world, percent, cap, gr):
    world.po(PO, 10000, received=9940)
    world.gr(PO, 9940)
    world.inv("77120", 10000, str(PO))
    world.setup.tolerance_percent, world.setup.tolerance_cap = percent, cap
    assert change(world.run(), "GR").to == gr


@pytest.mark.parametrize(("days", "offered"), [(180, False), (400, True)])
def test_the_age_of_a_po(world, days, offered):
    world.po(PO, 9000, received=100, invoiced=100, text="Splice trailer")
    world.pos[-1]["Delivery Date"] = dt.datetime(2026, 2, 1)
    world.gr(PO, 100, day=dt.date(2026, 2, 1))
    world.inv("77120", 3960, "No", text="Splice trailer rental")
    world.setup.po_age_days = days
    assert (str(PO) in says(world.run())) is offered


def test_a_note_keeps_a_po_from_being_suggested_and_says_why(world):
    world.po(PO, 3960, received=3960, text="Fiber splice trailer")
    world.gr(PO, 3960)
    world.inv("77120", 3960, "No", text="Splice trailer rental")
    assert change(world.run(), "PR/PO").to == str(PO)
    world.setup.notes = [note(PO)]
    rev = world.run()
    assert rev.changes == [] and rev.held == []
    assert f"does not suggest PO {PO} because of the note on it: {WHY}" in says(rev)
    assert invoice(rev, "77120").stage == "no_po"


def test_the_next_best_takes_its_place(world):
    world.po(PO, 3960, text="Fiber splice trailer")
    world.po(PO2, 3960, text="Fiber splice")
    world.inv("77120", 3960, "No", text="Splice trailer rental")
    world.setup.notes = [note(PO)]
    assert change(world.run(), "PR/PO").to == str(PO2)


def test_a_note_on_a_pr(world):
    world.pr(PR, 3960, text="Splice trailer")
    world.inv("77120", 3960, "No", text="Splice trailer rental")
    assert change(world.run(), "PR/PO").to == f"PR {PR}"
    world.setup.notes = [note(PR, about="PR")]
    rev = world.run()
    assert rev.changes == [] and f"does not suggest PR {PR}" in says(rev)


def shown(rev):
    """Every change, with how sure it is."""
    return {(c.key, c.sure) for c in rev.changes}


def closed_world(world):
    """PO is on a closed project; its replacement is PO2. Q2 with PO3 is only a second best."""
    world.po(PO, 5000, wbs="1391-100001")
    world.po(PO2, 5000, received=3960)
    world.gr(PO2, 3960)
    world.po(PO3, 9000, received=9000)
    world.gr(PO3, 9000)
    world.pr(PR, 5000, po=PO2)
    world.pr(PR2, 9000, po=PO3)
    world.setup.closed_wbs, world.setup.current_wbs = ["1391-100"], ["1391-300"]


@pytest.mark.parametrize("noted", [note(PO2), note(PR, about="PR")])
def test_nothing_takes_the_place_of_a_noted_replacement(world, noted):
    closed_world(world)
    world.inv("77120", 3960, str(PO))
    before = world.run()
    assert [c.sure for c in before.changes if c.to == str(PO2)] == [True]
    world.setup.notes = [noted]
    rev = world.run()
    assert shown(rev) < shown(before)
    assert not [c for c in rev.changes if c.field == "PR/PO" or c.to == "Yes"]
    assert str(PO3) not in says(rev) and "is now PO" not in says(rev) and WHY in says(rev)
    assert "note" in invoice(rev, "77120").next_step


def test_a_noted_pr_stops_the_replacement_of_a_suggested_po(world):
    """No number in the tracker: the vendor's PO is on a closed project, and PR became PO2."""
    closed_world(world)
    world.inv("77120", 3960, "No")
    before = world.run()
    assert [c for c in before.changes if c.to == str(PO2)]
    world.setup.notes = [note(PR, about="PR")]
    rev = world.run()
    assert shown(rev) < shown(before) and WHY in says(rev)
    assert not [c for c in rev.changes if c.sure or c.to == str(PO2)]


def test_a_noted_replacement_that_the_tracker_has_is_used(world):
    closed_world(world)
    world.inv("77120", 3960, f"{PO}/ {PO2}")
    before = world.run()
    world.setup.notes = [note(PO2)]
    rev = world.run()
    assert (rev.changes, rev.invoices) == (before.changes, before.invoices)


@pytest.mark.parametrize("printed", [str(PO), str(PR)])
def test_no_gr_is_suggested_from_the_next_best(world, printed):
    for po in (PO, PO2):
        world.po(po, 3960, received=3960)
        world.gr(po, 3960)
    world.pr(PR, 3960, po=PO)
    world.inv("77120", 3960, "No")
    world.state = {"invoice_refs": {"77120": [[printed, None, "500101"]]}}
    before = world.run()
    assert change(before, "GR").to == "Yes"
    world.setup.notes = [note(printed, about="PO" if printed == str(PO) else "PR")]
    rev = world.run()
    assert shown(rev) < shown(before) and WHY in says(rev)
    assert not [c for c in rev.changes if c.field == "GR" or c.sure or str(PO) in c.to]


def test_one_of_two_likely_numbers_does_not_become_sure(world):
    world.po(PO, 3960, received=3960)
    world.gr(PO, 3960)
    world.po(4500111232, 3960)
    world.inv("77120", 3960, "4500111292")
    before = world.run()
    assert before.changes and not any(c.sure for c in before.changes)
    for ref in (PO, 4500111232):
        world.setup.notes = [note(ref)]
        rev = world.run()
        assert shown(rev) <= shown(before) and WHY in says(rev)


def test_a_note_gives_no_gr_to_another_invoice(world):
    """The mistyped number keeps its place in the queue of the PO it means."""
    world.po(PO, 5000, received=3960)
    world.gr(PO, 3960)
    world.inv("77120", 3960, "450011122", date=dt.date(2026, 11, 1))
    world.inv("77121", 3960, str(PO))
    before = world.run()
    world.setup.notes = [note(PO)]
    rev = world.run()
    assert shown(rev) < shown(before)
    assert invoice(rev, "77121") == invoice(before, "77121")


def test_a_number_printed_on_the_invoice_is_not_suggested_either(world):
    world.po(PO, 5000)
    world.inv("77120", 3960, "No")
    world.state = {"invoice_refs": {"77120": [[str(PO), None, "500101"]]}}
    world.setup.notes = [note(PO)]
    rev = world.run()
    assert rev.changes == [] and says(rev).count(WHY) == 1


def test_a_gr_on_a_noted_po(world):
    world.po(PO, 9000)
    world.po(PO2, 3960, received=3960)
    world.gr(PO2, 3960)
    world.inv("77120", 3960, str(PO))
    assert change(world.run(), "PR/PO").to == str(PO2)
    world.setup.notes = [note(PO2)]
    rev = world.run()
    assert not [c for c in rev.changes if str(PO2) in c.key] and WHY in says(rev)


def test_a_mistyped_number_is_not_read_as_a_noted_one(world):
    world.po(PO, 9000)
    world.inv("77120", 3960, "450011122")
    assert str(PO) in change(world.run(), "PR/PO").to
    world.setup.notes = [note(PO)]
    rev = world.run()
    assert not [c for c in rev.changes if str(PO) in c.to] and WHY in says(rev)


def test_a_noted_replacement_of_a_closed_project(world):
    world.po(PO, 5000, wbs="1391-100001")
    world.po(PO2, 5000)
    world.pr(PR, 5000, po=PO2)
    world.inv("77120", 3960, str(PO))
    world.setup.closed_wbs, world.setup.current_wbs = ["1391-100"], ["1391-300"]
    assert change(world.run(), "PR/PO").to == str(PO2)
    world.setup.notes = [note(PO2)]
    rev = world.run()
    assert not [c for c in rev.changes if str(PO2) in c.to]
    assert WHY in says(rev) and "No replacement" not in says(rev)
    assert WHY in order(rev, PO).note


def test_a_note_changes_nothing_on_the_invoice_that_has_the_number(world):
    world.po(PO, 5000, received=3960)
    world.gr(PO, 3960)
    world.inv("77120", 3960, str(PO))
    before = world.run()
    world.setup.notes = [note(PO)]
    assert world.run() == before


def test_a_note_about_a_vendor_stops_nothing(world):
    world.po(PO, 3960, text="Splice trailer")
    world.inv("77120", 3960, "No", text="Splice trailer rental")
    before = world.run()
    world.setup.notes = [note(500101, about="vendor"), note(TESSERA, about="vendor")]
    assert world.run() == before


@pytest.mark.parametrize("cell", ["No", None, "450011122"])
@pytest.mark.parametrize("received", [3960, 0])
def test_yes_in_the_tracker_is_not_ready_without_a_valid_number(world, cell, received):
    world.po(PO, 3960, received=received, text="Splice trailer")
    if received:
        world.gr(PO, received)
    world.inv("77120", 3960, cell, "Yes", text="Splice trailer rental")
    before = world.run()
    world.setup.notes = [note(PO)]
    rev = world.run()
    inv = invoice(rev, "77120")
    assert inv.stage in ("no_po", "waiting_gr") and "PR/PO" in inv.next_step
    assert "ready" not in inv.next_step.lower() and WHY in says(rev)
    # that a sure Yes has no GR in SAP stays
    sure = [(c.field, c.to) for c in before.changes if c.sure and c.field == "GR"]
    assert [(c.field, c.to) for c in rev.changes] == sure == (
        [("GR", "No")] if cell == "450011122" and not received else []
    )


def test_a_line_given_on_one_invoice_lifts_the_note_only_there(world):
    from .test_lines import DANA, NIMBUS, C, cloud, rule

    cloud(world)
    world.rules = [rule("mail", DANA, C)]
    world.inv("77120", 199.95, str(C)[:-1], "No", vendor=NIMBUS)
    before = world.run()
    assert [c.to for c in before.changes if c.row == 3 and c.field == "PR/PO"] == [str(C)]
    world.setup.notes = [note(C)]
    rev = world.run()
    assert [c for c in rev.changes if c.row == 3] == [] and WHY in says(rev)
    assert invoice(rev, "C-9001") == invoice(before, "C-9001") and WHY not in says(rev, "C-9001")


@pytest.mark.parametrize(
    ("cell", "now", "title"),
    [
        (f"4500222666-PA/ {PO}", f"4500222666/{PO}", "PO Approved"),
        (f"450022266/{PO}", f"{PO}/4500222666", "Mistyped PO Number"),
        (f"PR 2000999888/{PO}", f"{PO}/4500222666", "PR Became a PO"),
        (f"4500222666/{PO}", "", ""),
        ("4500222666-PA/ 450011122", "4500222666/450011122", "PO Approved"),
        (f"450022266/{PO}/ ", f"{PO}/4500222666/ ", "Mistyped PO Number"),
    ],
)
def test_only_the_part_on_a_noted_number_stays_as_it_was(world, cell, now, title):
    closed_world(world)
    world.po(4500222666, 5000)
    world.pr(2000999888, 5000, po=4500222666)
    world.inv("77120", 3960, cell)
    world.setup.notes = [note(PO2)]
    rev = world.run()
    found = [(c.to, c.title, c.sure) for c in rev.changes if c.field == "PR/PO"]
    assert found == ([(now, title, True)] if now else [])
    assert "note" in invoice(rev, "77120").next_step and WHY in says(rev)


def test_a_mistyped_closed_po_with_a_note_names_no_replacement(world):
    closed_world(world)
    world.inv("77120", 3960, "450011122")
    world.setup.notes = [note(PO)]
    rev = world.run()
    assert rev.changes == [] and str(PO2) not in says(rev)
    assert invoice(rev, "77120").next_step == "Correct the PR/PO number in the tracker"


@pytest.mark.parametrize("offered", [None, []])
@pytest.mark.parametrize("cell", ["No", None, "see mail"])
def test_never_ready_with_a_noted_number_also_when_the_other_one_is_held(world, offered, cell):
    for po in (PO, PO2):
        world.po(po, 3960, received=3960, text="Splice trailer")
        world.gr(po, 3960)
    world.inv("77120", 3960, cell, "Yes", text="Splice trailer rental")
    world.suggestions = offered
    as_without = "Get a PR or PO" if offered == [] else f"Confirm PO {PO}"
    for ref, step in ((PO, "Check the PR/PO in the tracker"), (PO2, as_without)):
        world.setup.notes = [note(ref)]
        inv = invoice(world.run(), "77120")
        assert (inv.stage, inv.next_step) == ("no_po", step)
