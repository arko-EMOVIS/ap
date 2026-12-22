"""One invoice against its PO and GR."""

import datetime as dt

import pytest

from ap.engine import EngineError, review
from ap.model import EngineInput

from .world import QUILL, TODAY, change, invoice, order, result

PO, PO2 = 4500111222, 4500111333


def test_gr_that_covers_is_yes(world):
    world.po(PO, 5000, received=3960)
    doc = world.gr(PO, 3960, ref="INV 77120")
    row = world.inv("77120", 3960, str(PO))
    rev = world.run()
    c = change(rev, "GR")
    assert (c.to, c.now, c.column, c.row, c.sure) == ("Yes", "No", "O", row, True)
    assert c.key == "77120|500101|GR|YES"
    assert c.why == f"Marcus Hale posted a GR of $3,960.00 on PO {PO} on 12/10/2026."
    assert c.next == "Ready to record in SAP."
    assert c.gr_docs == [doc]
    assert {x.label: x.result for x in c.checks} == {
        "PO": "ok", "Vendor ID": "ok", "Reference": "ok", "Amount": "ok", "Room on the PO": "ok",
    }  # fmt: skip
    i = invoice(rev, "77120")
    assert (i.stage, i.waiting_on, i.days) == ("ready", "You", 17)
    g = order(rev, PO).grs[0]
    assert (g.counts_for, g.counts_label) == (i.id, "77120, waiting")


def test_no_gr_is_no_change_and_waits_on_the_receiver(world):
    world.po(PO, 5000)
    world.inv("77120", 3960, str(PO))
    rev = world.run()
    assert rev.changes == []
    i = invoice(rev, "77120")
    assert (i.stage, i.next_step, i.waiting_on) == ("waiting_gr", "Post the GR", "Marcus Hale")


@pytest.mark.parametrize(
    ("received", "answer"),
    [(995.0, "Yes"), (994.9, "Partial"), (4.0, None)],  # 0.5% of $1,000 is $5.00
)
def test_half_a_percent_may_be_missing(world, received, answer):
    world.po(PO, 5000, received=received)
    world.gr(PO, received)
    world.inv("77120", 1000, str(PO))
    rev = world.run()
    assert [c.to for c in rev.changes if c.field == "GR"] == ([answer] if answer else [])


def test_tolerance_has_a_cap(world):
    world.po(PO, 90000, received=39940)  # $60 short of $40,000: over the cap
    world.gr(PO, 39940)
    world.inv("77120", 40000, str(PO))
    assert change(world.run(), "GR").to == "Partial"


def test_gst_and_qst_are_not_on_the_po(world):
    world.po(PO, 5000, received=1000, cc=1320, cur="CAD")
    world.gr(PO, 1000, cc=1320, cur="CAD")
    world.inv("77120", 1149.75, str(PO), cc=1320, cur="CAD", gst=50, qst=99.75)
    c = change(world.run(), "GR")
    assert c.to == "Yes"
    line = next(x for x in c.checks if x.label.startswith("Amount"))
    assert (line.label, line.invoice) == ("Amount Before GST and QST", "CAD$1,000.00")


def test_yes_that_sap_does_not_confirm(world):
    world.po(PO, 5000)
    world.inv("77120", 3960, str(PO), "Yes")
    c = change(world.run(), "GR")
    assert (c.now, c.to) == ("Yes", "No")
    assert result(c, "Amount") == "wrong"


def test_older_invoice_takes_the_gr_on_a_monthly_po(world):
    world.po(PO, 12000, received=1000, text="Monthly lease")
    world.gr(PO, 1000)
    old = world.inv("A-1001", 1000, str(PO), date=dt.date(2026, 11, 1))
    world.inv("A-1002", 1000, str(PO), date=dt.date(2026, 12, 1))
    rev = world.run()
    assert change(rev, "GR").row == old
    assert [q.invoice_id for q in order(rev, PO).queue] == ["A-1001|500101", "A-1002|500101"]


def test_a_gr_goes_to_the_invoice_it_names(world):
    world.po(PO, 12000, received=1000)
    world.gr(PO, 1000, ref="A-1002")
    world.inv("A-1001", 1000, str(PO), date=dt.date(2026, 11, 1))
    new = world.inv("A-1002", 1000, str(PO), date=dt.date(2026, 12, 1))
    assert change(world.run(), "GR").row == new


def test_a_gr_goes_to_the_invoice_it_equals(world):
    world.po(PO, 12000, received=1000)
    world.gr(PO, 1000)
    world.inv("A-1001", 2500, str(PO), date=dt.date(2026, 11, 1))
    new = world.inv("A-1002", 1000, str(PO), date=dt.date(2026, 12, 1))
    assert change(world.run(), "GR").row == new


def test_a_gr_that_fits_none_of_two_is_asked_about(world):
    world.po(PO, 12000, received=700)
    world.gr(PO, 700)
    world.inv("A-1001", 1000, str(PO), date=dt.date(2026, 11, 1))
    world.inv("A-1002", 2000, str(PO))
    rev = world.run()
    assert not [c for c in rev.changes if c.to == "Yes"]
    assert invoice(rev, "A-1001").next_step == "Check which invoice the GR is for"
    assert order(rev, PO).grs[0].counts_label == "Not used yet"


def test_po_waiting_for_approval(world):
    world.po(PO, 5000, status="Awaiting Aproval")
    world.inv("77120", 3960, str(PO))
    rev = world.run()
    c = change(rev, "PR/PO")
    assert (c.to, c.sure) == (f"{PO}-PA", True)
    assert invoice(rev, "77120").stage == "approval"
    assert (order(rev, PO).lane, order(rev, PO).status) == ("approval", "Awaiting Approval")


def test_approved_po_loses_pa(world):
    world.po(PO, 5000)
    world.inv("77120", 3960, f"{PO}-PA")
    assert change(world.run(), "PR/PO").to == str(PO)


def test_po_without_enough_room(world):
    world.po(PO, 1000, received=400)
    world.gr(PO, 400)
    world.inv("77120", 1500, str(PO))
    rev = world.run()
    assert change(rev, "PR/PO").to == f"{PO}/ "
    p = order(rev, PO)
    assert (p.lane, p.left_after) == ("short", -500)
    assert p.note == "$500.00 short for the invoices waiting on it."


def test_po_running_low(world):
    world.po(PO, 3500, received=1000, invoiced=1000)
    world.inv("77120", 1000, str(PO))
    p = order(world.run(), PO)
    assert (p.lane, p.left_after, p.note) == ("low", 1500, "Room for about 1 more invoice.")


def test_pr_that_became_a_po(world):
    world.po(PO, 5000)
    world.pr(2000111222, 5000, po=PO)
    world.inv("77120", 3960, "PR 2000111222")
    c = change(world.run(), "PR/PO")
    assert (c.to, c.title, c.sure) == (str(PO), "PR Became a PO", True)


def test_typo_with_one_fix_is_sure(world):
    world.po(PO, 5000)
    world.inv("77120", 3960, "450011122")
    c = change(world.run(), "PR/PO")
    assert (c.to, c.sure) == (str(PO), True)


def test_typo_with_two_fixes_is_only_a_suggestion(world):
    world.po(4500111222, 5000)
    world.po(4500111227, 5000)
    world.inv("77120", 3960, "450011122")
    assert not change(world.run(), "PR/PO").sure


def test_closed_wbs_never_takes_a_gr(world):
    world.setup.closed_wbs = ["1391-100"]
    world.po(PO, 5000, received=1000, wbs="1391-100200")
    world.gr(PO, 1000)
    world.inv("77120", 1000, str(PO))
    rev = world.run()
    assert not [c for c in rev.changes if c.to == "Yes"]
    assert order(rev, PO).lane == "closed_wbs"
    assert invoice(rev, "77120").next_step.startswith("Raise a replacement PR")


def test_credit_memo_is_netted_with_its_invoice(world):
    world.po(PO, 5000, received=900)
    world.gr(PO, 900)
    world.inv("77120", 1000, str(PO))
    world.inv("77120-CR", -100, str(PO))
    rev = world.run()
    row = invoice(rev, "77120").row
    assert change(rev, "GR", row).to == "Yes"
    assert invoice(rev, "77120-CR").next_step == "Record it with invoice 77120"
    assert invoice(rev, "77120-CR").stage == "ready"


def test_gr_on_the_wrong_po(world):
    world.po(PO, 5000)
    world.po(PO2, 5000, received=3960)
    world.gr(PO2, 3960, ref="INV 77120")
    world.inv("77120", 3960, str(PO))
    i = invoice(world.run(), "77120")
    assert (i.next_step, i.waiting_on) == ("Move the GR to the right PO", "Marcus Hale")


def test_no_po_needed(world):
    world.inv("R-1", 800, "N/A", "N/A", vendor=QUILL)
    i = invoice(world.run(), "R-1")
    assert (i.stage, i.waiting_on, i.next_step) == ("ready", "You", "Ready to record, no PO needed")


def test_recorded_and_paid_rows(world):
    world.inv("R-1", 800, "N/A", "N/A", recorded=TODAY)
    world.inv("R-2", 800, "N/A", "N/A", recorded=TODAY, paid=TODAY)
    world.inv("R-3", 800, "No", "No", paid_by="N/A")
    rev = world.run()
    assert [i.stage for i in rev.invoices] == ["to_pay", "paid", "na"]
    assert [i.days for i in rev.invoices] == [17, None, None]


def test_recorded_after_the_export_uses_its_gr(world):
    world.po(PO, 5000, received=1000)
    world.gr(PO, 1000)
    world.inv("A-1", 1000, str(PO), "Yes", recorded=TODAY)
    world.inv("A-2", 1000, str(PO))
    rev = world.run()
    assert not [c for c in rev.changes if c.to == "Yes"]
    assert any("A-1" in w for w in rev.warnings)


def test_reversed_gr_is_labelled(world):
    world.po(PO, 5000, received=1000)
    world.gr(PO, 1000, day=dt.date(2026, 12, 1), line=1)
    world.gr(PO, -1000, day=dt.date(2026, 12, 2))
    world.gr(PO, 1000, day=dt.date(2026, 12, 3))
    world.inv("77120", 1000, str(PO))
    labels = [g.counts_label for g in order(world.run(), PO).grs]
    assert labels == ["77120, waiting", "Reversal", "Reversed"]


def test_same_invoice_twice_gets_its_own_id(world):
    world.inv("77120", 10)
    world.inv("77120", 20)
    assert [i.id for i in world.run().invoices] == ["77120|500101", "77120|500101|2"]


def test_errors_are_plain_sentences(world, tmp_path):
    with pytest.raises(EngineError, match="SAP exports missing"):
        review(EngineInput(tracker="x", exports=str(tmp_path), today=TODAY))


def test_nothing_is_kept_between_runs(world):
    world.po(PO, 5000, received=3960)
    world.gr(PO, 3960)
    world.inv("77120", 3960, str(PO))
    inp = world.input()
    first = review(inp)
    assert review(inp) == first
    assert inp == world.input()


def test_a_new_tracker_is_read_again(world):
    world.po(PO, 5000, received=3960)
    world.gr(PO, 3960)
    world.inv("77120", 3960, str(PO))
    assert len(world.run().changes) == 1
    world.invoices[0]["GR"] = "Yes"
    assert world.run().changes == []


def test_an_amount_that_cannot_be_read_is_said(world):
    world.inv("AM-1", "#REF!")
    world.inv("AM-2", None)
    world.inv("AM-3", 0)
    said = [w for w in world.run().warnings if "no amount" in w]
    assert len(said) == 1
    assert "AM-1 (row 2), AM-2 (row 3). It shows as 0.00" in said[0]
    assert "AM-3" not in said[0]
