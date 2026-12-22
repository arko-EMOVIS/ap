"""A sure Yes needs a GR that names the invoice, or equals it with no other reading possible."""

from __future__ import annotations

import datetime as dt

import pytest

from ap.engine.references import is_credit_for, names, names_another, unclear
from ap.model import Mark

from .test_sure_yes import grs, split
from .world import HALDEN, NIMBUS, ORCHARD, TODAY, change, invoice, order

PO, PO2, PO3 = 4500111222, 4500111333, 4500222444
OCT, NOV, DEC = dt.date(2026, 10, 1), dt.date(2026, 11, 1), dt.date(2026, 12, 1)
YES, MAYBE = ("Yes", True), ("Yes", False)


# -- 1: credit memos --------------------
@pytest.mark.parametrize("elsewhere", ["recorded", "another PO", "not in the tracker"])
def test_a_credit_memo_lowers_only_the_invoice_it_names(world, elsewhere):
    world.po(PO, 50000, 1100, 1000)
    world.gr(PO, 1000, day=OCT)
    world.gr(PO, 100, day=DEC)
    a = world.inv("A-7001", 1000, str(PO), date=NOV)
    world.inv("R-9000-CR", -900, str(PO), date=DEC)
    if elsewhere == "recorded":
        world.inv("R-9000", 1000, str(PO), "Yes", date=NOV, recorded=NOV)
    elif elsewhere == "another PO":
        world.po(PO2, 50000)
        world.inv("R-9000", 1000, str(PO2), date=NOV)
    rev = world.run()
    assert grs(rev)[a][0] == "Partial"
    assert "Netted With Invoice" not in invoice(rev, "R-9000-CR").flags


# -- 2, 15: the same invoice twice --------------------
def test_an_invoice_already_recorded_is_not_sure_again(world):
    world.po(PO, 50000, 2000, 1000)
    world.gr(PO, 1000, day=OCT, ref="S-9001")
    world.gr(PO, 1000, day=DEC)
    world.inv("S-9001", 1000, str(PO), "Yes", date=OCT, recorded=NOV)
    row = world.inv("S-9001", 1000, str(PO), date=OCT)
    rev = world.run()
    assert grs(rev) == {row: MAYBE}
    assert "Row 2 has the same" in change(rev, "GR").why
    assert "Entered Twice" in rev.invoices[1].flags + rev.invoices[0].flags


@pytest.mark.parametrize(
    "again",
    [
        {"vendor": None, "name": "Halden Fiber"},
        {"amount": 1000.5},
        {"amount": 400},
        {"prpo": str(PO2)},
    ],
)
def test_the_same_number_again_is_at_most_a_suggestion(world, again):
    for po in (PO, PO2):
        world.po(po, 50000, 2000)
        world.gr(po, 1000, day=OCT)
        world.gr(po, 1000, day=DEC)
    first = world.inv("B-7001", 1000, str(PO), date=OCT)
    more = {"amount": 1000, "prpo": str(PO)} | again
    second = world.inv("B-7001", **more, date=NOV)
    rev = world.run()
    assert not grs(rev).get(second, ("", False))[1]
    assert first not in grs(rev) or grs(rev)[first][0] == "Yes"
    assert "Entered Twice" in next(i for i in rev.invoices if i.row == second).flags


def test_a_dismissed_pair_is_two_invoices(world):
    world.po(PO, 50000, 2000)
    world.gr(PO, 1000, day=OCT)
    world.gr(PO, 1000, day=DEC)
    rows = [world.inv("B-7001", 1000, str(PO), date=d) for d in (OCT, NOV)]
    world.mark(f"B-7001|{HALDEN}|DUP|2", "wrong")
    assert grs(world.run()) == dict.fromkeys(rows, YES)


def test_an_invoice_entered_twice_uses_the_po_once(world):
    world.po(PO, 1500, 0)
    for _ in range(2):
        world.inv("B-7001", 1000, str(PO))
    po = order(world.run(), PO)
    assert (po.lane, len(po.queue)) == ("ok", 1)
    world.mark(f"B-7001|{HALDEN}|DUP|2", "wrong")
    assert order(world.run(), PO).lane == "short"


# -- 3: which GRs are open --------------------
def test_a_gr_equal_to_a_recorded_invoice_is_drawn_last(world):
    world.po(PO, 50000, 1100, 1000)
    world.gr(PO, 100, day=NOV, ref="A-1018")
    world.gr(PO, 1000, day=DEC)  # not named, but it is the recorded invoice's
    world.inv("R-9000", 1000, str(PO), "Yes", date=OCT, recorded=DEC)
    row = world.inv("A-1018", 100, str(PO), date=NOV)
    assert grs(world.run()) == {row: YES}


def test_an_open_gr_that_names_another_invoice_is_not_hidden(world):
    world.po(PO, 50000, 2000, 1500)
    world.gr(PO, 500, day=NOV, ref="S-7777")
    world.gr(PO, 1500, day=DEC)
    world.inv("R-9000", 1500, str(PO), "Yes", date=OCT, recorded=DEC)
    world.inv("B-1", 500, str(PO), date=NOV)
    assert grs(world.run()) == {}


def test_which_gr_is_open_is_not_clear(world):
    # 1,000 is open: 600 and 400, or 700 and 300
    world.po(PO, 50000, 2000, 1000)
    for amount, day in ((700, OCT), (300, OCT), (400, NOV), (600, DEC)):
        world.gr(PO, amount, day=day)
    row = world.inv("A-7001", 600, str(PO), date=NOV)
    world.inv("B-7002", 5000, str(PO), date=DEC)
    assert grs(world.run())[row] == MAYBE
    world.inv("R-9000", 700, str(PO), "Yes", date=OCT, recorded=NOV)
    assert grs(world.run())[row] == YES


@pytest.mark.parametrize("recorded", [None, (2400, 2600), (2399.5, 2600.5)])
def test_older_grs_that_are_invoiced_raise_no_doubt(world, recorded):
    world.po(PO, 50000, 6600, 5000)
    for amount, day in ((2400, dt.date(2026, 5, 1)), (2600, dt.date(2026, 7, 1))):
        world.gr(PO, amount, day=day)
    world.gr(PO, 700, day=NOV)
    world.gr(PO, 900, day=DEC)
    rows = [world.inv(n, a, str(PO)) for n, a in (("A-7001", 700), ("B-8002", 900))]
    for k, amount in enumerate(recorded or ()):
        world.inv(f"R-900{k}", amount, str(PO), "Yes", date=OCT, recorded=OCT)
    assert grs(world.run()) == dict.fromkeys(rows, YES)


# -- 4: references --------------------
@pytest.mark.parametrize(
    ("reference", "number"),
    [
        ("DN 7731", "7731"),
        ("INV 5512 PO 7731", "7731"),
        ("CR 48213", "48213"),
        ("48213 2", "48213"),
        ("LINE 2 1001", "1001"),
        ("LINE 2 1001", "21001"),
        ("12/01 26", "1201"),
        ("NOT 48213", "48213"),
        ("77120 CANCEL", "77120"),
        ("77120 CREDIT", "77120"),
        ("10 21", "1021"),
    ],
)
def test_other_numbers_are_not_the_invoice(reference, number):
    assert not names(reference, number)
    assert names_another(reference, number) or unclear(reference, number) or number == "1201"


def test_one_reading_of_a_reference():
    assert names("INV 480213.01", "480213.01") and names("4410/4411", "4411")
    assert names("ORC-WK 26-014", "ORC-WK-26-014") and names("INV# 48213-JUL", "48213")
    assert names("CR 48213", "48213-CR") and names("48213 CR", "CR-48213")
    assert is_credit_for("48213-CR", "48213") and not is_credit_for("CM-1180", "48213")


@pytest.mark.parametrize(
    "number",
    ["SO-1234", "PR-2201", "JOB-55012", "DN-2211", "PO-88123", "480213.01", "10-12-26"],
)
def test_a_reference_that_is_the_number_names_it(world, number):
    world.po(PO, 50000, 1000)
    world.gr(PO, 1000, ref=number)
    row = world.inv(number, 1000, str(PO), date=NOV)
    world.inv("Z-5555", 1000, str(PO), date=OCT)
    assert grs(world.run()) == {row: YES}


@pytest.mark.parametrize("reference", ["48213 2", "NOT 48213", "DN 48213"])
def test_an_unclear_reference_is_a_suggestion(world, reference):
    world.po(PO, 50000, 1000)
    world.gr(PO, 1000, ref=reference)
    row = world.inv("48213", 1000, str(PO))
    assert grs(world.run()) == {row: MAYBE}


# -- 5, 6: other readings --------------------
@pytest.mark.parametrize("days", [(OCT, NOV), (NOV, OCT)])
def test_order_does_not_decide_what_is_sure(world, days):
    world.po(PO, 50000, 500)
    world.gr(PO, 300, day=NOV)
    world.gr(PO, 200, day=NOV)
    world.inv("A-1001", 300, str(PO), date=days[0])
    world.inv("B-1002", 500, str(PO), date=days[1])
    assert not any(sure for _, sure in grs(world.run()).values())


def test_grs_of_different_days_may_be_one_invoice(world):
    world.po(PO, 50000, 1900)
    for amount, day in ((400, NOV), (600, dt.date(2026, 11, 9)), (900, DEC)):
        world.gr(PO, amount, day=day)
    a = world.inv("A-7001", 400, str(PO), date=OCT)
    world.inv("B-8002", 1000, str(PO), date=NOV)
    c = world.inv("C-9003", 900, str(PO), date=DEC)
    found = grs(world.run())
    assert (found[a], found[c]) == (MAYBE, YES)


def test_rivals_on_all_the_pos_count(world):
    for po in (PO, PO2):
        world.po(po, 50000, 1000)
        world.gr(po, 1000)
    world.inv("A-7001", 1000, f"{PO}/{PO2}", date=OCT)
    world.inv("B-7002", 1000, str(PO), date=NOV)
    world.inv("C-7003", 1000, str(PO2), date=DEC)
    assert not any(sure for _, sure in grs(world.run()).values())


# -- 7, 8, 13: several invoices in one GR --------------------
def test_a_batch_with_an_unknown_amount_is_not_sure(world):
    world.po(PO, 50000, 3000)
    world.gr(PO, 3000)
    rows = [world.inv(n, a, str(PO)) for n, a in (("A-7001", 1000), ("B-7002", 2000))]
    world.inv("C-7003", None, str(PO))
    assert grs(world.run()) == dict.fromkeys(rows, MAYBE)


def test_an_invoice_of_another_vendor_takes_no_gr(world):
    world.po(PO, 50000, 1000)
    world.gr(PO, 1000)
    world.inv("B-7002", 1000, str(PO), vendor=ORCHARD, date=OCT)
    row = world.inv("A-7001", 1000, str(PO), date=NOV)
    rev = world.run()
    assert grs(rev) == {row: YES}
    assert "PO Check Failed" in invoice(rev, "B-7002").flags


def test_an_invoice_of_another_vendor_makes_no_batch(world):
    world.po(PO, 50000, 3000)
    world.gr(PO, 3000)
    world.inv("B-7002", 2000, str(PO), vendor=ORCHARD)
    world.inv("A-7001", 1000, str(PO))
    assert not any(sure for to, sure in grs(world.run()).values() if to == "Yes")


def test_a_batch_short_by_a_whole_invoice_is_not_sure(world):
    world.po(PO, 50000, 9995)
    world.gr(PO, 9995)
    for n, a in (("A-1001", 5000), ("B-1002", 5000), ("C-1003", 20)):
        world.inv(n, a, str(PO))
    assert not any(sure for _, sure in grs(world.run()).values())


# -- 9, 10, 12: the GR itself --------------------
@pytest.mark.parametrize("text", ["Fiber parts", "Monthly lease"])
def test_one_gr_for_two_invoices_that_covers_one(world, text):
    world.po(PO, 50000, 1000, text=text)
    world.gr(PO, 1000, ref="4410, 4411")
    row = world.inv("4410", 1000, str(PO), date=OCT)
    world.inv("4411", 1000, str(PO), date=NOV)
    assert grs(world.run()) == {row: MAYBE}


def test_one_gr_for_two_invoices_that_covers_both(world):
    world.po(PO, 50000, 3000)
    world.gr(PO, 3000, ref="4410, 4411")
    rows = [world.inv(n, a, str(PO)) for n, a in (("4410", 1000), ("4411", 2000))]
    assert grs(world.run()) == dict.fromkeys(rows, YES)


def test_a_reversal_that_names_nothing(world):
    world.po(PO, 50000, 1000)
    world.gr(PO, 1000, day=OCT, ref="A-7001")
    world.gr(PO, 1000, day=NOV, ref="B-7002")
    world.gr(PO, -1000, day=DEC)
    world.inv("A-7001", 1000, str(PO), date=OCT)
    world.inv("B-7002", 1000, str(PO), date=NOV)
    assert not any(sure for _, sure in grs(world.run()).values())
    world.grs[2]["Reference"] = "B-7002"
    assert grs(world.run()) == {2: YES}


def test_received_without_a_gr_document(world):
    world.po(PO, 50000, 1000)
    row = world.inv("A-7001", 1000, str(PO))
    rev = world.run()
    assert grs(rev) == {row: MAYBE}
    assert "Material Documents has no GR line" in change(rev, "GR").why


def test_a_suggested_gr_shows_the_day_it_was_posted(world):
    world.po(PO, 50000, 0)
    world.po(PO2, 50000, 1000)
    world.gr(PO2, 1000, day=dt.date(2026, 11, 20))
    world.gr(PO2, 500, day=DEC)
    world.gr(PO2, -500, day=TODAY)
    world.inv("A-7001", 1000, str(PO), date=OCT)
    why = change(world.run(), "GR").why
    assert "11/20/2026" in why and f"{TODAY:%m/%d/%Y}" not in why


# -- 11: one person with two cloud groups --------------------
def test_a_gr_counts_for_one_group_only(world):
    world.share(("Theo Lindqvist", PO, ["111"]), ("Theo Lindqvist 2", PO2, ["222"]))
    for po in (PO, PO2, PO3):
        received = 3000 if po == PO3 else 0
        world.po(po, 50000, received, vendor=NIMBUS, owner="THEO LINDQVIST")
    world.gr(PO3, 3000, ref="2900000001")
    lines = {k: {"id": k, "page": 1, "amount": 3000} for k in ("111", "222")}
    doc = {"number": "2900000001", "credit": False, "original": None, "total": 6000.0}
    doc |= {"ties": True, "period": "November 1 - November 30", "lines": lines}
    world.state = {"aws_docs": {"2900000001": doc}}
    world.inv("2900000001", 6000, f"{PO}/{PO2}", vendor=NIMBUS)
    rev = world.run()
    assert change(rev, "GR").to == "Partial"
    shares = rev.shared[0].shares
    assert sorted((s.existing_gr, s.to_post) for s in shares) == [(0, 3000), (3000, 0)]


def test_a_share_of_nothing_has_no_say(world):
    world.share(("Theo Lindqvist", PO, ["111"]), ("Priya Nair", PO2, ["222"]))
    for po, received, owner in (
        (PO, 0, "THEO LINDQVIST"),
        (PO3, 3000, "THEO LINDQVIST"),
        (PO2, 2000, "PRIYA NAIR"),
    ):
        world.po(po, 50000, received, vendor=NIMBUS, owner=owner)
    world.gr(PO3, 3000, ref="2900000001")
    world.gr(PO2, 2000, ref="2900000001")
    lines = {k: {"id": k, "page": 1, "amount": v} for k, v in (("111", 3000), ("222", 2000))}
    doc = {"number": "2900000001", "credit": False, "original": None, "total": 5000.0}
    doc |= {"ties": True, "period": "November 1 - November 30", "lines": lines}
    world.state = {"aws_docs": {"2900000001": doc}}
    row = world.inv("2900000001", 5000, f"{PO}/{PO2}", vendor=NIMBUS)
    rev = world.run()
    assert grs(rev) == {row: YES}
    assert sum(s.to_post for s in rev.shared[0].shares) == 0


# -- 14: news --------------------
def before(w, **kw):
    row = {"row": 2, "status": "Pending", "vendor": "Halden Fiber", "invoice": "77120"}
    row |= {"amount": 1000, "cur_prpo": str(PO), "cur_gr": "No", "flags": ["No GR"]}
    row |= {"sap_prpo": str(PO), "sap_gr": "No"} | kw
    w.state = {"run_date": "2026-12-17", "rows": [row]}


def sap_news(w):
    return [n.text for n in w.run().news if n.kind == "sap"]


def test_news_says_what_changed_in_sap(world):
    world.po(PO, 50000, 1000)
    world.gr(PO, 1000, day=TODAY)
    world.inv("77120", 1000, str(PO))
    before(world, sap_prpo=f"{PO}-PA", cur_prpo=str(PO))
    assert sap_news(world) == [
        f"Halden Fiber 77120: PO {PO} was approved in SAP.",
        f"Halden Fiber 77120: Marcus Hale posted a GR of $1,000.00 on PO {PO} on 12/18/2026.",
    ]


def test_only_grs_the_last_run_did_not_have_are_news(world):
    world.po(PO, 50000, 3000)
    seen = world.gr(PO, 1000, day=TODAY)
    world.inv("77120", 1000, str(PO))
    before(world)
    world.state["run_date"] = TODAY.isoformat()
    assert sap_news(world) == []  # an older run did not save them: the same day is not surely new
    world.state["gr_docs"] = {str(PO): [seen]}
    world.mark(f"77120|{HALDEN}|GR|YES", "wrong")
    assert sap_news(world) == []
    world.gr(PO, 500, day=dt.date(2026, 12, 11))  # entered late, but new
    world.gr(PO, 2000, day=dt.date(2026, 9, 1))  # older than what a run saves
    assert len(sap_news(world)) == 1 and "$500.00" in sap_news(world)[0]
    world.inv("77121", 700, str(PO))  # now it may be for either one: told once, without a guess
    (text,) = sap_news(world)
    assert "7712" not in text


def test_flags_that_tracker_rows_cause_are_no_news(world):
    world.po(PO, 2000, 1000)
    world.gr(PO, 1000, day=OCT)
    world.inv("77120", 1000, str(PO))
    before(world, sap_gr="Yes", flags=["Ready to Record"])
    for number in ("77121", "77120"):
        world.inv(number, 1000, str(PO), date=OCT)
    assert {n.kind for n in world.run().news} == {"new_invoice"}


def test_our_own_answer_is_no_news(world):
    world.po(PO, 50000, 0)
    world.po(PO2, 50000, 1000)  # a GR that may be for it, on a PO nobody uses
    world.gr(PO2, 1000, day=TODAY)
    world.inv("77120", 1000, str(PO))
    before(world, sap_prpo=str(PO2), sap_gr="Yes", flags=[])
    world.suggestions = []
    assert world.run().news == []  # held
    world.suggestions = None
    assert world.run().news == []
    world.po(PO3, 50000, 1000)
    world.gr(PO3, 1000, day=OCT)
    world.invoices[0]["PR/PO"] = str(PO3)
    before(world, sap_prpo=str(PO3), sap_gr="Yes", cur_prpo=str(PO3), flags=["Ready to Record"])
    world.mark(f"77120|{HALDEN}|GR|YES", "wrong")
    assert world.run().news == []
    world.marks: dict[str, Mark] = {}
    world.inv("77120", 1000, str(PO3))
    assert [n.kind for n in world.run().news] == ["new_invoice"]


def test_a_new_rule_is_told_in_one_line(world):
    world.po(PO, 50000, 0)
    old = []
    for k in range(6):
        world.inv(f"7712{k}", 1000, str(PO), vendor=ORCHARD)
        old.append(
            {"row": k + 2, "status": "Pending", "vendor": "Orchard Staffing", "amount": 1000}
            | {"invoice": f"7712{k}", "cur_prpo": str(PO), "cur_gr": "No", "flags": []}
            | {"sap_prpo": str(PO), "sap_gr": "No"}
        )
    world.state = {"run_date": "2026-12-17", "rows": old}
    assert [n.text for n in world.run().news] == ["6 invoices are now flagged PO check failed."]


# -- a split invoice keeps its answers --------------------
def test_today_and_shared_invoices_agree_on_a_split(world):
    world.po(PO, 50000, 6000)
    world.po(PO2, 50000, 0)
    world.gr(PO, 6000)
    world.inv("S-9001", 10000, f"{PO}/{PO2}")
    split(world, "S-9001", (PO, 6000.0), (PO2, 4000.0))
    rev = world.run()
    assert change(rev, "GR").to == "Partial"
    assert sum(s.to_post for s in rev.shared[0].shares) == 4000
