"""A sure "GR = Yes" needs SAP to say so clearly. Each case once gave a wrong or a confusing one."""

from __future__ import annotations

import datetime as dt

import pytest

from ap.engine.references import names, names_another
from ap.engine.util import month_words

from .world import HALDEN, NIMBUS, QUILL, change, invoice, order, result

PO, PO2 = 4500111222, 4500111333
NOV, DEC = dt.date(2026, 11, 1), dt.date(2026, 12, 1)


def grs(rev):
    """{row: (GR, sure)} of the GR changes."""
    return {c.row: (c.to, c.sure) for c in rev.changes if c.field == "GR"}


def split(w, number, *shares):
    w.state = {"invoice_refs": {number: [[str(po), a, str(HALDEN)] for po, a in shares]}}


# -- 1, 2: split invoices --------------------
def test_shares_that_do_not_add_up_are_at_most_partial(world):
    world.po(PO, 5000, received=3000)
    world.po(PO2, 5000, received=2000)
    world.gr(PO, 3000)
    world.gr(PO2, 2000)
    world.inv("S-9001", 10000, f"{PO}/{PO2}")
    split(world, "S-9001", (PO, 3000.0), (PO2, 2000.0))
    c = change(world.run(), "GR")
    assert c.to == "Partial" and "add up to $5,000.00" in c.why


def test_one_tolerance_for_all_the_shares(world):
    world.po(PO, 30000, received=9975)
    world.po(PO2, 30000, received=9975)
    world.gr(PO, 9975)
    world.gr(PO2, 9975)
    world.inv("S-9001", 20000, f"{PO}/{PO2}")
    split(world, "S-9001", (PO, 10000.0), (PO2, 10000.0))
    assert change(world.run(), "GR").to == "Partial"


def test_cloud_pdf_that_does_not_tie_is_at_most_partial(world):
    world.share(("Priya Nair", PO, ["111"]), ("Theo Lindqvist", PO2, ["222"]))
    for po, amount in ((PO, 1000), (PO2, 2000)):
        world.po(po, 50000, received=amount, vendor=NIMBUS)
        world.gr(po, amount)
    lines = {k: {"id": k, "page": 1, "amount": v} for k, v in (("111", 1000), ("222", 2000))}
    doc = {"number": "2900000001", "credit": False, "original": None, "total": 3000.0}
    doc |= {"ties": False, "period": "November 1 - November 30", "lines": lines}
    world.state = {"aws_docs": {"2900000001": doc}}
    world.inv("2900000001", 3000, f"{PO}/{PO2}", vendor=NIMBUS)
    rev = world.run()
    assert change(rev, "GR").to == "Partial"
    assert rev.shared[0].period == "November 2026"


def test_split_invoices_take_the_gr_that_names_them_on_both_screens(world):
    for po, amount in ((PO, 3000), (PO2, 2000)):
        world.po(po, 50000, received=amount)
        world.gr(po, amount, ref="S-9002")
    old = world.inv("S-9001", 5000, f"{PO}/{PO2}", date=NOV)
    new = world.inv("S-9002", 5000, f"{PO}/{PO2}", date=DEC)
    refs = [[str(PO), 3000.0, str(HALDEN)], [str(PO2), 2000.0, str(HALDEN)]]
    world.state = {"invoice_refs": {"S-9001": refs, "S-9002": refs}}
    rev = world.run()
    assert grs(rev) == {new: ("Yes", True)} and old not in grs(rev)
    owed = {s.invoice_id.split("|")[0]: sum(x.to_post for x in s.shares) for s in rev.shared}
    assert owed == {"S-9001": 5000, "S-9002": 0}


def test_several_pos_do_not_take_a_gr_that_names_another_invoice(world):
    world.po(PO, 50000, received=1000)
    world.po(PO2, 50000)
    world.gr(PO, 1000, ref="S-9002")
    world.inv("S-9001", 1000, f"{PO}/{PO2}", date=NOV)
    new = world.inv("S-9002", 1000, str(PO), date=DEC)
    assert grs(world.run()) == {new: ("Yes", True)}


# -- 3: whole numbers --------------------
@pytest.mark.parametrize(
    ("reference", "number"),
    [
        ("INV 21001", "21001"), ("INV# 48213", "48213"), ("77120", "0077120"),
        ("INV#318-20457", "318-20457"), ("2900000001-JUL", "2900000001"), ("INV77120", "77120"),
        ("4410, 4411, 4412", "4411"), ("ORC-WK 26-014", "ORC-WK-26-014"),
        ("IN:3305127", "INV-3305127"), ("2900000001 - Par", "2900000001"),
        ("LEASE-09-26", "LEASE-09-2026"), ("#2208#2209", "2209"), ("0K31420855", "0K31420855"),
        ("553102846 - Cred", "553102846-CR"),
    ],
)  # fmt: skip
def test_reference_names_the_invoice(reference, number):
    assert names(reference, number) and not names_another(reference, number)


@pytest.mark.parametrize(
    ("reference", "number"),
    [
        ("INV 21001", "1001"), ("A-10012", "A-1001"), ("48213-CR", "48213"), ("S-7777", "S-9001"),
        ("24-1001-2", "24-1001"), ("LEASE-01-2027", "LEASE-12-2026"), ("INVOICE 318", "9001"),
        ("OTHER-77", "S-9001"),
    ],
)  # fmt: skip
def test_reference_names_another_invoice(reference, number):
    assert not names(reference, number) and names_another(reference, number)


@pytest.mark.parametrize(
    "reference",
    ["", "JUN 1 JUN 30 26", "JAN RENT", "11/19/2025", "MAY-26", "1,234.56", "Cancel GR",
     "50% DEPOSIT", "PO 4500111222", "PROJECT 20431188", "DN 7731", "AUG 2026"],
)  # fmt: skip
def test_reference_that_names_no_invoice(reference):
    assert not names(reference, "2026") and not names_another(reference, "S-9001")


def test_a_part_of_another_number_is_not_a_name(world):
    world.po(PO, 20000, received=1000)
    world.gr(PO, 1000, ref="INV 21001")
    world.inv("1001", 1000, str(PO), date=NOV)
    new = world.inv("21001", 1000, str(PO), date=DEC)
    assert grs(world.run()) == {new: ("Yes", True)}


# -- 4, 5, 13: amounts and batches --------------------
def test_an_invoiced_gr_is_not_matched_by_its_amount(world):
    world.po(PO, 20000, received=2500, invoiced=1000)
    world.gr(PO, 1000, day=NOV)
    world.gr(PO, 1500, day=DEC)
    world.inv("OLD-1", 1000, str(PO), "Yes", date=NOV, recorded=NOV)
    world.inv("A-1001", 1000, str(PO), date=DEC)
    world.inv("A-1002", 2000, str(PO), date=DEC)
    rev = world.run()
    assert grs(rev) == {}
    assert "Unmatched GR on PO" in invoice(rev, "A-1001").flags


def test_batch_equals_the_net_or_the_gross_not_something_between(world):
    world.po(PO, 40000, received=7000)
    world.gr(PO, 7000)
    world.inv("A-1001", 5000, str(PO))
    world.inv("A-1002", 5000, str(PO))
    world.inv("A-CR", -4000, str(PO))
    assert grs(world.run()) == {}


def test_batch_leaves_out_the_credit_of_a_ready_invoice(world):
    world.po(PO, 50000, received=1300)
    world.gr(PO, 1300)
    world.inv("R-9000", 1000, str(PO), "Yes", date=NOV)
    world.inv("R-9000-CR", -900, str(PO))
    world.inv("A-9001", 500, str(PO))
    world.inv("A-9002", 500, str(PO))
    assert grs(world.run()) == {}


def test_batch_a_little_short_is_yes_for_all_of_it(world):
    world.po(PO, 50000, received=10080)
    world.gr(PO, 10080)
    a = world.inv("S-9001", 10000, str(PO), date=NOV)
    b = world.inv("S-9002", 100, str(PO), date=DEC)
    rev = world.run()
    assert grs(rev) == {a: ("Yes", True), b: ("Yes", True)}
    assert all(result(c, "Amount") == "ok" for c in rev.changes)


def test_batch_says_one_gr_only_when_it_is_one(world):
    world.po(PO, 50000, received=3000)
    world.gr(PO, 1200, day=NOV)
    world.gr(PO, 1800, day=DEC)
    a = world.inv("S-9001", 1000, str(PO), date=NOV)
    world.inv("S-9002", 2000, str(PO), date=DEC)
    why = change(world.run(), "GR", a).why
    assert "2 GRs, together $3,000.00," in why and "One GR" not in why


# -- 6: a GR of another invoice --------------------
@pytest.mark.parametrize("amount", [1000, 4000])
def test_a_gr_that_names_an_unknown_invoice_is_not_used(world, amount):
    world.po(PO, 50000, received=amount)
    world.gr(PO, amount, ref="S-7777")
    world.inv("S-9001", 1000, str(PO))
    rev = world.run()
    assert grs(rev) == {}
    assert any("S-7777" in f for f in invoice(rev, "S-9001").findings)


def test_ready_rows_do_not_keep_a_gr_that_names_another(world):
    world.po(PO, 50000, received=1000)
    world.gr(PO, 1000, ref="S-9002")
    ready = world.inv("S-9001", 1000, str(PO), "Yes", date=NOV)
    new = world.inv("S-9002", 1000, str(PO), date=DEC)
    rev = world.run()
    assert grs(rev) == {ready: ("No", True), new: ("Yes", True)}
    assert "S-9002" in change(rev, "GR", ready).why


def test_two_equal_invoices_and_one_gr_is_a_suggestion_for_the_oldest(world):
    world.po(PO, 50000, received=1000)
    world.gr(PO, 1000)
    old = world.inv("S-9001", 1000, str(PO), date=NOV)
    world.inv("S-9002", 1000, str(PO), date=DEC)
    rev = world.run()
    assert grs(rev) == {old: ("Yes", False)}
    assert "S-9002" in change(rev, "GR").why
    assert invoice(rev, "S-9001").stage != "ready"


def test_two_equal_invoices_and_two_grs_are_both_sure(world):
    world.po(PO, 50000, received=2000)
    world.gr(PO, 1000)
    world.gr(PO, 1000)
    a = world.inv("S-9001", 1000, str(PO), date=NOV)
    b = world.inv("S-9002", 1000, str(PO), date=DEC)
    assert grs(world.run()) == {a: ("Yes", True), b: ("Yes", True)}


def test_monthly_named_gr_goes_to_its_invoice_and_a_month_to_the_oldest(world):
    world.po(PO, 50000, received=1000, text="Monthly lease")
    world.gr(PO, 1000, ref="S-9002")
    world.inv("S-9001", 1000, str(PO), date=NOV)
    named = world.inv("S-9002", 1000, str(PO), date=DEC)
    world.po(PO2, 50000, received=1000, text="Office rent")
    world.gr(PO2, 1000, ref="LEASE-12-2026")
    oldest = world.inv("LEASE-11-2026", 1000, str(PO2), date=NOV)
    world.inv("LEASE-12-2026", 1000, str(PO2), date=DEC)
    assert grs(world.run()) == {named: ("Yes", True), oldest: ("Yes", True)}


def test_monthly_gr_that_names_an_unknown_invoice_is_a_suggestion(world):
    world.po(PO, 50000, received=1000, text="Monthly lease")
    world.gr(PO, 1000, ref="S-7777")
    row = world.inv("S-9001", 1000, str(PO))
    assert grs(world.run()) == {row: ("Yes", False)}


def test_the_same_invoice_twice_takes_no_other_gr(world):
    world.po(PO, 50000, received=2000)
    world.gr(PO, 1000, ref="S-9001")
    world.gr(PO, 1000, ref="S-9002")
    a = world.inv("S-9001", 1000, str(PO), date=NOV)
    world.inv("S-9001", 1000, str(PO), date=NOV)
    c = world.inv("S-9002", 1000, str(PO), date=DEC)
    assert grs(world.run()) == {a: ("Yes", True), c: ("Yes", True)}


# -- 7, 8, 9 --------------------
def test_a_mistyped_po_waits_in_the_same_queue(world):
    world.po(PO, 50000, received=1000)
    world.gr(PO, 1000)
    old = world.inv("S-9001", 1000, "450011122", date=NOV)
    world.inv("S-9002", 1000, str(PO), date=DEC)
    assert grs(world.run()) == {old: ("Yes", False)}  # one GR, two equal invoices


def test_good_po_and_a_mistyped_one_count_the_gr_once(world):
    for po in (PO, PO2):
        world.po(po, 5000, received=1000)
        world.gr(po, 1000)
    world.inv("S-9001", 1000, f"{PO}, 45001113333")
    c = change(world.run(), "GR")
    assert next(x.sap for x in c.checks if x.label == "Amount") == "$1,000.00"


def test_the_tolerance_counts_once_with_a_credit_memo(world):
    world.po(PO, 20000, received=8950)
    world.gr(PO, 8950)
    world.inv("S-9001", 10000, str(PO))
    world.inv("S-CR", -1000, str(PO))
    assert change(world.run(), "GR").to == "Partial"


def test_blank_currency_or_vendor_id_is_a_suggestion(world):
    world.po(PO, 5000, received=1000, cur="CAD")
    world.gr(PO, 1000, cur="CAD")
    a = world.inv("S-9001", 1000, str(PO), cur=None)
    world.po(PO2, 5000, received=2000)
    world.gr(PO2, 2000)
    b = world.inv("S-9002", 2000, str(PO2), vendor=None, name="Zebra Pumps")
    rev = world.run()
    assert grs(rev) == {a: ("Yes", False), b: ("Yes", False)}
    assert "no currency" in change(rev, "GR", a).why
    assert "no vendor ID" in change(rev, "GR", b).why


# -- 10, 12, 15 --------------------
def test_a_line_on_a_closed_wbs_does_not_count(world):
    world.setup.closed_wbs = ["1391-100"]
    world.po(PO, 1500, line=10)
    world.po(PO, 1000, received=1000, line=20, wbs="1391-100200")
    world.gr(PO, 1000, line=2)
    world.inv("S-9001", 1000, str(PO))
    rev = world.run()
    assert grs(rev) == {}
    p = order(rev, PO)
    assert p.open_gr == 0 and p.left == 1500 and "Partly closed: line 20" in p.note
    assert p.grs[0].counts_label == "Does not count, closed WBS"


@pytest.mark.parametrize("amount", [None, "$1,000.00", "see PDF"])
def test_a_missing_amount_is_not_zero(world, amount):
    world.po(PO, 20000, received=1000)
    world.gr(PO, 1000)
    world.inv("S-9001", amount, str(PO), "Yes")
    rev = world.run()
    i = invoice(rev, "S-9001")
    assert not rev.changes
    assert "Amount Missing in the Tracker" in i.flags and i.stage != "ready"


def test_a_used_up_po_is_low_not_short(world):
    world.po(PO, 2000, received=2000, invoiced=1000)
    world.gr(PO, 1000)
    world.inv("S-9001", 1000, str(PO))
    p = order(world.run(), PO)
    assert p.lane == "low" and p.note == "Nothing is left after the waiting invoices."


def test_the_shortage_belongs_to_the_later_invoice(world):
    world.po(PO, 4200, received=4200)
    world.gr(PO, 4200)
    world.inv("K-881", 4200, str(PO), date=NOV)
    world.inv("K-902", 4200, str(PO), date=DEC)
    rev = world.run()
    assert [q.fits for q in order(rev, PO).queue] == [True, False]


# -- 11, 14: credit memos --------------------
def test_gr_that_names_the_invoice_less_its_credit_memo(world):
    world.po(PO, 20000, received=9000)
    world.gr(PO, 9000, ref="S-9001")
    world.inv("S-9001", 10000, str(PO))
    world.inv("S-CR", -1000, str(PO))
    c = change(world.run(), "GR")
    assert c.to == "Yes"  # whose credit memo it is, is a guess
    assert [x.label for x in c.checks if x.result != "ok"] == ["Credit Memo"]
    shown = {x.label: (x.invoice, x.sap) for x in c.checks}
    assert shown["Amount"] == ("$10,000.00", "$9,000.00")
    assert shown["Credit Memo"][0] == "S-CR, $(1,000.00)"
    assert shown["Room on the PO"] == ("$10,000.00", "$20,000.00 left")


def test_an_open_slash_with_all_the_gr_does_not_contradict_itself(world):
    world.po(PO, 20000, received=1000)
    world.gr(PO, 1000)
    world.inv("S-9001", 1000, f"{PO}/ ")
    rev = world.run()
    assert change(rev, "GR").to == "Yes" and change(rev, "PR/PO").to == str(PO)


# -- 16, 18, 19, 20, 22: suggestions --------------------
def _gr_on_another_po(world):
    world.po(PO2, 5000)
    world.po(PO, 1000, received=1000, text="Splice trailer")
    world.gr(PO, 1000)
    return [world.inv(n, 1000, str(PO2), text="Splice trailer") for n in ("S-9001", "S-9002")]


def test_wrong_on_a_gr_hides_it_for_that_invoice_only(world):
    first, second = _gr_on_another_po(world)
    world.mark(f"S-9001|{HALDEN}|GR|YES(GRON{PO})", "wrong")
    rev = world.run()
    assert {c.row for c in rev.changes} == {second} and first not in grs(rev)


def test_wrong_on_an_unsure_gr_makes_nothing_ready(world):
    world.po(PO, 50000, received=1000)
    world.gr(PO, 1000)
    world.inv("S-9001", 1000, str(PO), date=NOV)
    world.inv("S-9002", 1000, str(PO), date=DEC)
    world.mark(f"S-9001|{HALDEN}|GR|YES", "wrong")
    rev = world.run()
    i = invoice(rev, "S-9001")
    assert not rev.changes and i.stage != "ready"
    assert not any("Ready to Record" in n.text for n in rev.news)


def test_gr_on_another_po_changes_both_cells_and_counts_that_po(world):
    row, _ = _gr_on_another_po(world)
    rev = world.run()
    both = [change(rev, f, row) for f in ("PR/PO", "GR")]
    assert [c.to for c in both] == [str(PO), "Yes"]
    assert all(not c.sure and c.po_numbers == [str(PO)] and c.gr_docs for c in both)


def test_gr_on_another_po_waits_for_claude_as_one(world):
    _gr_on_another_po(world)
    world.suggestions = [f"S-9001|{HALDEN}|GR|YES(GRON{PO})"]
    rev = world.run()
    assert [c.field for c in rev.changes] == ["PR/PO", "GR"]
    assert rev.held == [f"S-9002|{HALDEN}|GR|YES(GRON{PO})"]


def test_wrong_po_takes_its_gr_along(world):
    world.po(PO, 7400, received=7400, text="Fleet policy")
    world.gr(PO, 7400)
    world.inv("77120", 7400, "No", text="Policy change fee")
    world.state = {"invoice_refs": {"77120": [[str(PO), None, str(HALDEN)]]}}
    rev = world.run()
    assert {c.field for c in rev.changes} == {"PR/PO", "GR"}
    assert change(rev, "PR/PO").gr_docs == change(rev, "GR").gr_docs != []
    world.mark(f"77120|{HALDEN}|PR/PO|{PO}", "wrong")
    rev = world.run()
    assert not rev.changes and invoice(rev, "77120").stage == "no_po"
    assert "ecord" not in invoice(rev, "77120").next_step


def test_po_being_replaced_is_not_counted(world):
    world.setup.closed_wbs, world.setup.current_wbs = ["1391-100"], ["1391-300"]
    world.po(PO, 20000, received=5000, invoiced=5000, wbs="1391-100200", text="Splicing permits")
    world.po(PO2, 15000, text="Splicing permits")
    world.pr(2000111222, 15000, po=PO2, text="Splicing permits")
    world.inv("S-9001", 5000, str(PO), text="Splicing permits")
    c = change(world.run(), "PR/PO")
    assert c.to == str(PO2) and c.po_numbers == [str(PO2)]


# -- 23, and the usage period --------------------
def test_running_low_is_in_the_proof(world):
    world.po(PO, 3000, received=1500, invoiced=0, text="Monthly retainer", vendor=QUILL)
    world.po(PO, 1500, received=1500, invoiced=1500, line=20, vendor=QUILL)
    world.gr(PO, 1500)
    world.inv("Q-903", 1500, str(PO), vendor=QUILL)
    c = change(world.run(), "GR")
    assert "PO Running Low" in next(x.note for x in c.checks if x.label == "Room on the PO")


@pytest.mark.parametrize(
    ("period", "said"),
    [
        ("November 1 - November 30", "November 2026"),
        ("11/01/2026 to 11/30/2026", "November 2026"),
        ("November 1 - November 15", "November 1 - November 15"),
        ("Splice trailer", "Splice trailer"),
        ("", ""),
    ],
)
def test_whole_month(period, said):
    assert month_words(period, DEC) == said


def test_a_po_raised_for_one_invoice_is_not_running_low(world):
    world.po(PO, 640.25)
    world.inv("Q-7001", 640.25, str(PO))
    assert order(world.run(), PO).lane == "ok"
