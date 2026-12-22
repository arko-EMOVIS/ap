"""Suggestions, what is held, and the marks."""

import datetime as dt

from .world import TODAY, change, invoice

PO, PO2 = 4500111222, 4500111333


def found(world):
    world.po(PO, 3960, received=3960, text="Fiber splice trailer")
    world.gr(PO, 3960)
    return world.inv("77120", 3960, "No", text="Splice trailer rental")


def test_possible_po_is_a_suggestion_never_sure(world):
    found(world)
    rev = world.run()
    po = change(rev, "PR/PO")
    assert (po.to, po.sure, po.title) == (str(PO), False, "Possible PO")
    assert "splice" in next(x.note for x in po.checks if x.label == "Words")
    assert not change(rev, "GR").sure  # it stands on that PO
    assert invoice(rev, "77120").stage == "no_po"


def test_new_suggestion_waits_for_claude(world):
    found(world)
    world.suggestions = []
    rev = world.run()
    assert rev.changes == []
    assert f"77120|500101|PR/PO|{PO}" in rev.held
    i = invoice(rev, "77120")
    assert i.next_step == "Get a PR or PO"
    assert str(PO) not in " ".join(i.findings + i.po_numbers)


def test_suggestion_claude_offered_is_shown(world):
    found(world)
    world.suggestions = [f"77120|500101|PR/PO|{PO}", "77120|500101|GR|YES"]
    rev = world.run()
    assert (len(rev.changes), rev.held) == (2, [])


def test_sure_changes_are_never_held(world):
    world.po(PO, 5000, received=3960)
    world.gr(PO, 3960)
    world.inv("77120", 3960, str(PO))
    world.suggestions = []
    assert change(world.run(), "GR").sure


def test_number_printed_on_the_pdf(world):
    world.po(PO, 5000)
    world.inv("77120", 3960, "No")
    world.state = {"invoice_refs": {"77120": [[str(PO), None, "500101"]]}}
    c = change(world.run(), "PR/PO")
    assert (c.printed, c.sure, c.title) == (str(PO), False, "PO Printed on Invoice")


def test_wrong_hides_it_and_the_number_is_not_offered_again(world):
    found(world)
    world.mark(f"77120|500101|PR/PO|{PO}", "wrong")
    rev = world.run()
    assert not [c for c in rev.changes if c.field == "PR/PO"]
    assert str(PO) not in invoice(rev, "77120").next_step


def test_wrong_gr_is_not_ready(world):
    world.po(PO, 5000, received=3960)
    world.gr(PO, 3960)
    world.inv("77120", 3960, str(PO))
    world.mark("77120|500101|GR|YES", "wrong")
    rev = world.run()
    assert rev.changes == []
    assert invoice(rev, "77120").stage != "ready"


def test_wrong_keys_of_the_workbook_count_too(world):
    world.po(PO, 5000, received=3960)
    world.gr(PO, 3960)
    world.inv("77120", 3960, str(PO))
    world.state = {"wrong_keys": ["77120|500101|GR|YES"]}
    assert world.run().changes == []


def test_done_that_reached_the_tracker(world):
    world.po(PO, 5000, received=3960)
    world.gr(PO, 3960)
    world.inv("77120", 3960, str(PO), "Yes")
    world.mark("77120|500101|GR|YES", "done")
    rev = world.run()
    (c,) = rev.checked
    assert (c.kind, c.ok, c.detail) == ("change", True, "The tracker says Yes.")
    assert rev.changes == []


def test_done_that_did_not_reach_the_tracker_stays(world):
    world.po(PO, 5000, received=3960)
    world.gr(PO, 3960)
    world.inv("77120", 3960, str(PO), "No")
    world.mark("77120|500101|GR|YES", "done")
    rev = world.run()
    (c,) = rev.checked
    assert (c.ok, c.detail) == (False, "The tracker says No, not Yes.")
    assert change(rev, "GR").key == c.key


def test_old_done_marks_are_left_alone(world):
    world.inv("77120", 3960, "No")
    world.mark("77120|500101|GR|YES", "done", day=TODAY - dt.timedelta(days=30))
    assert world.run().checked == []
