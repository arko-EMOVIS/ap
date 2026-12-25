"""An invoice whose vendor is not in SAP yet: never ready, and nothing rests on its blank ID."""

from __future__ import annotations

import datetime as dt

import pytest

from ap.engine import review
from ap.engine.loading import load_exports, load_tracker
from ap.engine.result import analyse
from ap.model import RunInfo, Snapshot
from ap.reminders import Saved, build_list

from .test_lines import doc
from .world import HALDEN, NIMBUS, TODAY, change, invoice, order

PO, PO2 = 4500111222, 4500333444
STEP = "Vendor needs to be set up in SAP"
NEW = {"vendor": None, "name": "Halden Fiber"}
OLD, LATE = dt.date(2026, 11, 1), dt.date(2026, 12, 5)


def received(world, amount=1000, num=PO):
    world.po(num, amount, amount)
    world.gr(num, amount, ref="A-1001")


def asked(rev):
    now = dt.datetime.combine(TODAY, dt.time(9), dt.UTC)
    snap = Snapshot(
        run=RunInfo(today=TODAY, refreshed_at=now), invoices=rev.invoices, pos=rev.pos,
        shared=rev.shared, changes=rev.changes,
    )  # fmt: skip
    got = build_list(snap, Saved(), TODAY, now)
    return [(p.person.name, r.missing, r.amount) for p in got.people for r in p.rows]


@pytest.mark.parametrize("status", [None, "vendor setup ", "Vendor Setup", "Ready to Record"])
@pytest.mark.parametrize(
    ("prpo", "gr"), [("No", "No"), (str(PO), "No"), (str(PO), "Yes"), ("N/A", "N/A")]
)
def test_it_is_never_ready(world, status, prpo, gr):
    received(world)
    world.inv("A-1001", 1000, prpo, gr, status=status, **NEW)
    i = invoice(world.run(), "A-1001")
    assert (i.stage, i.next_step, i.waiting_on) == ("vendor_setup", STEP, "Marcus Hale")
    assert not i.record.ready
    assert "Ready to Record" not in i.flags
    assert not [f for f in i.findings if "vendor ID" in f]  # said once, by the step


def test_the_tracker_can_say_so_beside_a_vendor_id(world):
    received(world)
    world.inv("A-1001", 1000, str(PO), "Yes", status="Vendor Setup")
    i = invoice(world.run(), "A-1001")
    assert (i.stage, i.next_step, i.record.ready) == ("vendor_setup", STEP, False)


@pytest.mark.parametrize("vendor", [None, "", "  "])
def test_blank_is_blank(world, vendor):
    world.inv("A-1001", 1000, vendor=vendor, name="Halden Fiber")
    assert invoice(world.run(), "A-1001").stage == "vendor_setup"


def test_what_is_recorded_does_not_need_its_vendor(world):
    received(world)
    world.inv("A-1001", 1000, str(PO), "Yes", recorded=OLD, **NEW)
    world.inv("A-1002", 10, "N/A", "N/A", status="N/A", **NEW)
    rev = world.run()
    assert invoice(rev, "A-1001").stage == "to_pay"
    assert invoice(rev, "A-1002").stage == "na"


@pytest.mark.parametrize("status", [None, "Vendor Setup"])
def test_its_po_is_still_checked(world, status):
    received(world)
    world.pr(2000111222, 1000, po=PO)
    world.inv("A-1001", 1000, "PR 2000111222", status=status, **NEW)
    rev = world.run()
    assert change(rev, "PR/PO").to == str(PO)
    c = change(rev, "GR")
    assert c.to == "Yes"
    assert "ready" not in f"{c.why} {c.next}".lower()
    assert invoice(rev, "A-1001").stage == "vendor_setup"


def test_its_suggestions_do_not_say_ready(world):
    world.po(PO, 1000, 1000)
    world.gr(PO, 1000)
    world.inv("A-1001", 1000, status="Vendor Setup", **NEW)
    rev = world.run()
    assert rev.changes and not any(c.sure for c in rev.changes)
    for c in rev.changes:
        assert "ready to record" not in f"{c.why} {c.next}".lower()


@pytest.mark.parametrize("status", [None, "Vendor Setup"])
def test_two_blank_ids_are_not_one_vendor(world, status):
    """Another vendor's PO, and another one's invoice of the same number."""
    received(world)
    world.inv("A-1001", 1000, str(PO), date=OLD, vendor=None, name="Zebra Pumps", status=status)
    world.inv("A-1001", 1000, str(PO), date=LATE, vendor=None, name="Yonder Tiles", status=status)
    rev = world.run()
    assert not [c for c in rev.changes if c.sure and c.to == "Yes"]
    assert not [i for i in rev.invoices if "Entered Twice" in i.flags]


def test_shared_invoices_of_two_blank_ids_stay_apart(world):
    """Consultants on the same POs, billed by two vendors that both have no ID."""
    items = [(PO, 600, "Noor"), (PO2, 250, "Felix"), (PO2, 150, "Ines")]
    for po in (PO, PO2):
        world.po(po, 5000)
    for number, name in (("A-1001", "Zebra Pumps"), ("B-2002", "Yonder Tiles")):
        world.state.setdefault("invoice_refs", {})[number] = [[p, a, ""] for p, a, _ in items]
        world.state.setdefault("invoice_items", {})[number] = [
            {"ref": p, "amount": a, "item": n, "page": 2} for p, a, n in items
        ]
        world.inv(number, 1000, f"{PO}/{PO2}", vendor=None, name=name)
    inp = world.input()
    run = analyse(inp, load_exports(inp.exports), load_tracker(inp.tracker), lambda _: None)
    assert len(run.ledgers) == 4
    for ledger in run.ledgers:
        assert {p.item.row["Vendor Name"] for p in ledger.parts} == {ledger.vendor}


def test_its_room_on_the_po_is_still_taken(world):
    """What waits for its vendor waits for its PO too: the next one does not get the same room."""
    world.po(PO, 1000)
    world.inv("A-1001", 800, str(PO), date=OLD, **NEW)
    world.inv("B-2002", 800, str(PO), date=LATE)
    rev = world.run()
    assert "New PO Needed" in invoice(rev, "B-2002").flags
    assert {q.invoice_id for q in order(rev, PO).queue} >= {"A-1001|", f"B-2002|{HALDEN}"}


def test_wrong_and_held_keep_the_step(world):
    received(world)
    world.inv("A-1001", 1000, str(PO), **NEW)
    world.mark("A-1001||GR|YES", "wrong")
    assert invoice(world.run(), "A-1001").next_step == STEP
    world.marks.clear()
    world.suggestions = []
    assert invoice(world.run(), "A-1001").next_step == STEP


def test_the_requestor_is_asked_once_for_the_whole_invoice(world):
    world.share(("Marcus Hale", PO, ["101"]), ("Priya Nair", PO2, ["102"]))
    world.po(PO, 5000, vendor=NIMBUS)
    world.po(PO2, 5000, vendor=NIMBUS)
    world.state["aws_docs"] = {"C-9001": doc("C-9001", [("web", "101", 600), ("mail", "102", 400)])}
    world.inv("C-9001", 1000, f"{PO}/{PO2}", vendor=None, name="Nimbus Cloud")
    world.inv("A-1001", 70, **NEW)
    world.inv("B-2002", 80)
    assert asked(world.run()) == [
        ("Marcus Hale", "VENDOR", 70), ("Marcus Hale", "VENDOR", 1000), ("Marcus Hale", "PO", 80),
    ]  # fmt: skip


def test_the_memo_of_an_invoice_that_waits_for_its_vendor(world):
    """It waits with its invoice and nobody is asked about it."""
    world.po(PO, 800)
    world.inv("A-1001", 1000, str(PO), **NEW)
    world.inv("A-1001-CR", -200, str(PO), **NEW)
    rev = world.run()
    assert {i.stage for i in rev.invoices} == {"vendor_setup"}
    assert asked(rev) == [("Marcus Hale", "VENDOR", 1000)]


def test_a_memo_without_an_id_still_comes_off_the_gr(world):
    world.po(PO, 800)
    world.inv("A-1001", 1000, str(PO))
    world.inv("A-1001-CR", -200, str(PO), **NEW)
    assert ("Marcus Hale", "GR", 800) in asked(world.run())


def test_the_news_does_not_call_it_new(world):
    """Pending before, and Vendor Setup now: the tracker only has another word for it."""
    row = world.inv("A-1001", 1000, status="Vendor Setup", **NEW)
    for before in ("Pending", "Ready to Record", "Vendor Setup"):
        world.state["rows"] = [
            {"vendor": "Halden Fiber", "invoice": "A-1001", "row": row, "status": before,
             "cur_prpo": "No", "cur_gr": "No", "sap_prpo": "No", "flags": ["No PO", "No GR"]}
        ]  # fmt: skip
        assert world.run().news == []


@pytest.mark.parametrize("status", [None, "Pending", "Vendor Setup"])
def test_its_pdf_stays_in_pending(world, status):
    world.inv("A-1001", 1000, status=status, file="Halden Fiber Inv. A-1001", **NEW)
    world.pdf("/1391/Pending", "Halden Fiber Inv. A-1001.pdf")
    assert [f for f in world.run().files if "wrong" in f.kind.lower()] == []


# -- a person matched it already --------------------
@pytest.mark.parametrize("how", [{"status": "Vendor Setup"}, {}, {"status": "Pending"}])
@pytest.mark.parametrize("blank", [True, False])
def test_one_that_only_misses_its_vendor_keeps_its_gr(world, how, blank):
    """As a Ready to Record one does: the older invoice does not take it."""
    if not blank and how.get("status") != "Vendor Setup":
        return
    world.po(PO, 3000, 1000)
    world.gr(PO, 1000)
    kw = NEW if blank else {}
    a = world.inv("A-1001", 500, str(PO), "Yes", date=dt.date(2026, 10, 17), **how, **kw)
    world.inv("B-2002", 1000, str(PO), date=dt.date(2026, 10, 14))
    rev = world.run()
    assert not [c for c in rev.changes if c.row == a]
    assert not [c for c in rev.changes if c.sure and c.to == "Yes"]
    assert invoice(rev, "A-1001").stage == "vendor_setup"
    assert "Ready to Record" not in str([i.findings for i in rev.invoices])


# -- recorded is recorded --------------------
@pytest.mark.parametrize("amount", [1000, -1000])
def test_a_date_recorded_is_never_vendor_setup(world, amount):
    received(world)
    same = dict(prpo=str(PO), gr="Yes", recorded=OLD)
    world.inv("A-1001", amount, status="Vendor Setup", **same, **NEW)
    world.inv("B-2002", amount, status="Vendor Setup", **same)
    world.inv("C-3003", amount, status="Ready to Record", **same, **NEW)
    world.inv("D-4004", amount, status="Pending", **same, **NEW)
    rev = world.run()
    assert [invoice(rev, n).stage for n in ("A-1001", "B-2002")] == ["to_pay", "to_pay"]
    assert "vendor_setup" not in {i.stage for i in rev.invoices}


def test_paid_without_a_date_recorded_still_needs_its_vendor(world):
    world.inv("A-1001", 1000, status="Vendor Setup", paid=OLD, **NEW)
    assert invoice(world.run(), "A-1001").stage == "vendor_setup"


# -- what was said before the vendor had an ID --------------------
def test_wrong_still_counts_once_the_vendor_has_an_id(world):
    received(world)
    world.inv("A-1001", 1000, str(PO))
    world.mark("A-1001||GR|YES", "wrong")
    assert not world.run().changes
    world.marks, world.state["wrong_keys"] = {}, ["A-1001||GR|YES"]
    assert not world.run().changes


def test_wrong_for_one_of_two_is_for_neither_with_an_id(world):
    received(world)
    world.inv("A-1001", 1000, str(PO))
    world.inv("A-1001", 70, "N/A", "N/A", vendor=None, name="Yonder Tiles")
    world.mark("A-1001||GR|YES", "wrong")
    assert change(world.run(), "GR").to == "Yes"


def test_a_mark_put_back_or_of_another_vendor_does_not_count(world):
    received(world)
    world.inv("A-1001", 1000, str(PO))
    world.mark("A-1001||GR|YES", "wrong")
    old = world.marks["A-1001||GR|YES"]
    at = old.at.astimezone()
    inp = world.input()
    back = {f"A-1001|{HALDEN}|GR|YES": at + dt.timedelta(hours=1)}
    assert review(inp.model_copy(update={"put_back": back})).changes
    world.marks["A-1001||GR|YES"] = old.model_copy(update={"vendor": "yonder tiles"})
    assert world.run().changes
