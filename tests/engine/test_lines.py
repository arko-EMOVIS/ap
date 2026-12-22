"""A line of a shared invoice given to another person and PO."""

import datetime as dt

import pytest

from ap.engine.lines import line_name
from ap.model import LineRule, Mark

from .world import HALDEN, NIMBUS, ORCHARD, TODAY, change, invoice

A, B, C = "4500111222", "4500111333", "4500111444"
PRIYA, THEO, DANA = "Priya Nair", "Theo Lindqvist", "Dana Whitlock"
NOON = dt.datetime(2026, 12, 18, 12, tzinfo=dt.UTC)


def rule(item, person, po, *, minute=0, vendor=NIMBUS, **more):
    more.setdefault("since", None if more.get("invoice") else dt.date(2020, 1, 1))
    return LineRule(
        vendor_id=str(vendor), item=item, person=person, po=po,
        at=NOON + dt.timedelta(minutes=minute), **more,
    )  # fmt: skip


def doc(number, lines, credit_for=None):
    return {
        "number": number, "credit": bool(credit_for), "original": credit_for,
        "date": "2026-12-01", "period": "November 1 - November 30, 2026",
        "total": round(sum(a for _, _, a in lines), 2), "ties": True,
        "lines": {n: {"id": i, "page": 2, "amount": a} for n, i, a in lines},
    }  # fmt: skip


def cloud(world, *, credit=0.0, extra=0.0, room_c=5000, cc_c=1391):
    """C-9001: web and mail for Priya, data for Theo, and maybe an account nobody has."""
    world.share((PRIYA, A, ["web", "mail"]), (THEO, B, ["data"]))
    for po, value, who in ((A, 5000, PRIYA), (B, 5000, THEO), (C, room_c, DANA)):
        cc = cc_c if po == C else 1391
        world.po(po, value, 300 if po == A else 0, vendor=NIMBUS, owner=who.upper(), cc=cc)
    world.gr(A, 300, ref="C-9001", user="PRIYA NAIR (PNAIR)")
    lines = [("web", "101", 300.10), ("mail", "102", 199.95), ("data", "103", 499.95)]
    lines += [("lab", "104", extra)] if extra else []
    world.state["aws_docs"] = {"C-9001": doc("C-9001", lines)}
    total = round(sum(a for _, _, a in lines), 2)
    world.inv("C-9001", total, f"{A}/{B}", "Partial", vendor=NIMBUS, who=PRIYA)
    if credit:
        world.state["aws_docs"]["CM-1"] = doc("CM-1", [("mail", "102", -credit)], "C-9001")
        world.inv("CM-1", -credit, A, vendor=NIMBUS, who=PRIYA)


def consultants(world):
    for po, who in ((A, PRIYA), (B, THEO), (C, DANA)):
        world.po(po, 5000, vendor=ORCHARD, owner=who.upper())
    state = [(A, 400.0, "Noor"), (B, 250.5, "Felix"), (B, 349.5, "Ines")]
    world.state = {
        "invoice_refs": {"BC-1": [[po, a, str(ORCHARD)] for po, a, _ in state]},
        "invoice_items": {
            "BC-1": [{"ref": po, "amount": a, "item": n, "page": 2} for po, a, n in state]
        },
    }
    world.inv("BC-1", 1000, f"{A}/{B}", vendor=ORCHARD, who=PRIYA)


def shares(world, *rules, number="C-9001"):
    """{person: share}, after checking that everything adds up to the cent."""
    world.rules = list(rules)
    rev = world.run()
    i = invoice(rev, number)
    (s,) = [s for s in rev.shared if s.invoice_id == i.id]
    for x in s.shares:
        assert x.billed == round(sum(line.amount for line in x.lines), 2)
        assert x.existing_gr == round(sum(g.amount for g in x.grs), 2)
        if x.to_post:
            assert round(x.billed - x.existing_gr, 2) == x.to_post
    billed = sum(x.billed for x in s.shares) + sum(x.amount for x in s.unassigned)
    less = sum(j.amount for j in rev.invoices if j.amount < 0)
    assert round(billed, 2) == round(s.total + less, 2)
    return {x.person: x for x in s.shares}, rev


def test_a_moved_account(world):
    cloud(world)
    by, rev = shares(world, rule("mail", DANA, C, account="102"))
    assert (by[PRIYA].billed, by[PRIYA].existing_gr, by[PRIYA].to_post) == (300.10, 300, 0)
    assert (by[THEO].billed, by[THEO].to_post) == (499.95, 499.95)
    dana = by[DANA]
    assert (dana.billed, dana.existing_gr, dana.to_post, dana.short) == (199.95, 0, 199.95, 0)
    assert (dana.pos, dana.room) == ([C], 5000)
    assert dana.key == f"C-9001|{NIMBUS}|GRREQ|{C} DANA WHITLOCK"
    assert dana.lines[0].rule.person == DANA
    assert by[THEO].lines[0].rule is None
    assert change(rev, "PR/PO").to == f"{A}, {B}, {C}"
    assert DANA in invoice(rev, "C-9001").waiting_on


def test_everything_of_one_person_moved_drops_their_po(world):
    cloud(world)
    by, rev = shares(world, rule("data", DANA, C, account="103"))
    assert set(by) == {PRIYA, DANA}
    assert change(rev, "PR/PO").to == f"{A}/{C}"


def test_the_invoice_stays_on_the_screen_when_one_person_has_it_all(world):
    cloud(world)
    by, rev = shares(world, rule("data", PRIYA, A, account="103"))
    assert set(by) == {PRIYA}
    assert (by[PRIYA].billed, by[PRIYA].to_post, by[PRIYA].group) == (1000, 700, PRIYA)
    assert change(rev, "PR/PO").to == A


def test_the_newest_rule_wins(world):
    cloud(world)
    old, new = rule("mail", THEO, B, account="102"), rule("mail", DANA, C, account="102", minute=1)
    assert shares(world, new, old)[0][DANA].billed == 199.95
    assert shares(world, old, new)[0][DANA].billed == 199.95


def test_two_lines_to_one_new_person_are_one_share(world):
    cloud(world)
    by, _ = shares(world, rule("mail", DANA, C, account="102"), rule("DATA", "dana whitlock", C))
    assert by[DANA].billed == 699.90
    assert len(by) == 2


def test_a_rule_for_this_invoice_wins_over_a_newer_one(world):
    cloud(world)
    one = rule("mail", DANA, C, account="102", invoice="C-9001")
    all_ = rule("mail", THEO, B, account="102", minute=5)
    by, _ = shares(world, one, all_)
    assert (by[DANA].billed, by[THEO].billed) == (199.95, 499.95)
    other = one.model_copy(update={"invoice": "C-9002"})
    assert set(shares(world, other)[0]) == {PRIYA, THEO}


def test_from_now_on_starts_at_its_date(world):
    cloud(world)  # dated December 1
    later = rule("mail", DANA, C, account="102", since=dt.date(2026, 12, 2))
    assert DANA not in shares(world, later)[0]
    same_day = rule("mail", DANA, C, account="102", since=dt.date(2026, 12, 1))
    assert DANA in shares(world, same_day)[0]


def test_the_account_number_decides_when_there_is_one(world):
    cloud(world)
    assert DANA not in shares(world, rule("mail", DANA, C, account="999"))[0]
    assert shares(world, rule("renamed", DANA, C, account="102"))[0][DANA].billed == 199.95
    assert shares(world, rule(" M ail", DANA, C))[0][DANA].billed == 199.95
    assert DANA not in shares(world, rule("mail", DANA, C, vendor=HALDEN))[0]


def test_the_credit_memo_follows_its_account(world):
    cloud(world, credit=50.05)
    by, rev = shares(world, rule("mail", DANA, C, account="102"))
    assert (by[DANA].billed, by[DANA].to_post) == (149.90, 149.90)
    assert [x.amount for x in by[DANA].lines] == [199.95, -50.05]
    assert by[PRIYA].billed == 300.10
    by, _ = shares(world, rule("mail", DANA, C))
    assert by[DANA].billed == 149.90


def test_an_account_with_no_po_gets_one(world):
    cloud(world, extra=80.40)
    by, rev = shares(world)
    assert [(x.item, x.amount) for x in rev.shared[0].unassigned] == [("lab", 80.40)]
    by, rev = shares(world, rule("lab", THEO, B, account="104"))
    assert by[THEO].billed == 580.35
    assert rev.shared[0].unassigned == []
    assert not any("No PO is known" in x for x in invoice(rev, "C-9001").findings)


def test_a_consultants_line(world):
    consultants(world)
    by, rev = shares(world, rule("ines", DANA, C, vendor=ORCHARD), number="BC-1")
    assert {n: x.billed for n, x in by.items()} == {PRIYA: 400, THEO: 250.5, DANA: 349.5}
    assert change(rev, "PR/PO").to == f"{A}, {B}, {C}"
    by, _ = shares(world, rule("Noor", THEO, B, vendor=ORCHARD), number="BC-1")
    assert {n: x.billed for n, x in by.items()} == {THEO: 1000}
    assert by[THEO].group == B


def test_a_line_that_is_only_named_by_its_po(world):
    consultants(world)
    world.state["invoice_items"] = {}
    by, _ = shares(world, rule(f"Share on PO {B}", DANA, C, vendor=ORCHARD), number="BC-1")
    assert {n: x.billed for n, x in by.items()} == {PRIYA: 400, DANA: 600}


def test_what_the_named_lines_leave_out_is_not_lost(world):
    consultants(world)
    world.state["invoice_items"]["BC-1"].pop()  # Ines was read without her name
    by, _ = shares(world, rule("Felix", DANA, C, vendor=ORCHARD), number="BC-1")
    assert {n: x.billed for n, x in by.items()} == {PRIYA: 400, THEO: 349.5, DANA: 250.5}


def test_a_line_on_a_pr_that_is_not_a_po_yet(world):
    consultants(world)
    world.pr(2000000777, 900, vendor=ORCHARD, by=DANA.upper())
    r = rule("Ines", DANA, "2000000777", vendor=ORCHARD)
    by, rev = shares(world, r, number="BC-1")
    assert (by[DANA].to_post, by[DANA].room, by[DANA].short) == (349.5, 0, 0)
    assert by[DANA].notes == ["PR 2000000777 is not a PO yet, so no GR can be posted on it yet."]
    assert "PR 2000000777" in change(rev, "PR/PO").to
    world.prs.clear()  # and once it is one, the rule means that PO
    world.pr(2000000777, 900, vendor=ORCHARD, by=DANA.upper(), po=C)
    by, rev = shares(world, r, number="BC-1")
    assert (by[DANA].pos, change(rev, "PR/PO").to) == ([C], f"{A}, {B}, {C}")


def test_two_people_on_one_po(world):
    """Priya's GR of 300 on the PO counts for her once, and the room is there once."""
    cloud(world)
    world.pos[0]["Net Order Value"] = 850  # room for 550 more
    by, _ = shares(world, rule("data", DANA, A, account="103"))
    priya, dana = by[PRIYA], by[DANA]
    assert (priya.billed, priya.existing_gr, priya.to_post) == (500.05, 300, 200.05)
    assert (dana.billed, dana.existing_gr, dana.to_post) == (499.95, 0, 499.95)
    assert (priya.room, priya.short) == (550, 0)
    assert (dana.room, dana.short) == (349.95, 150)
    assert round(priya.to_post + dana.to_post - 550, 2) == dana.short


def test_a_gr_on_a_po_of_two_counts_for_who_posted_it(world):
    cloud(world)
    world.grs[0]["User Name"] = "DANA WHITLOCK (DWHIT)"
    by, _ = shares(world, rule("data", DANA, A, account="103"))
    assert (by[PRIYA].existing_gr, by[DANA].existing_gr) == (0, 300)
    assert (by[PRIYA].to_post, by[DANA].to_post) == (500.05, 199.95)


@pytest.mark.parametrize(
    ("setup", "po", "says"),
    [
        ({}, "4500999888", "is not in today's PO list"),
        ({"room_c": 0}, C, "The PO is full"),
        ({"room_c": 100}, C, "only has room for $100.00"),
        ({"cc_c": 1280}, C, "is in company 1280, but the invoice is in 1391"),
    ],
)
def test_a_po_that_will_not_do_is_used_and_said(world, setup, po, says):
    cloud(world, **setup)
    by, _ = shares(world, rule("mail", DANA, po, account="102"))
    assert (by[DANA].pos, by[DANA].billed, by[DANA].to_post) == ([po], 199.95, 199.95)
    assert says in " ".join(by[DANA].notes)


@pytest.mark.parametrize("make", [cloud, consultants])
def test_no_rule_that_fits_changes_nothing(world, make):
    make(world)
    before = world.run().model_dump_json()
    world.rules = [rule("web", DANA, C, vendor=HALDEN), rule("Noor", DANA, C, invoice="X")]
    assert world.run().model_dump_json() == before


def test_giving_a_line_to_who_has_it_changes_no_amount(world):
    cloud(world)
    before, rev = shares(world)
    after, rev2 = shares(world, rule("mail", PRIYA, A, account="102"))
    for name, x in before.items():
        y = after[name]
        assert (x.key, x.billed, x.existing_gr, x.to_post, x.room, x.short) == (
            y.key, y.billed, y.existing_gr, y.to_post, y.room, y.short
        )  # fmt: skip


@pytest.mark.parametrize(
    "text",
    ["(80 h)", "(7.5 hrs)", "(72h30)", "(12 days)", "(12 d)", "(3 jours)  (24 h)", "(qty 4)",
     "(x2)", "(10/2026)",
     "(2026-11-30)", "(Nov 2026)", "(November 1 - 30, 2026)", "(72 h at $95.00)", "[80 heures]",
     "(9 days, 72 h)", "(11/01/2026 to 11/30/2026)", "", "( 100 H )"],
)  # fmt: skip
def test_what_changes_every_month_is_not_part_of_the_name(text):
    assert line_name(f"José  Koch {text}") == line_name("jose koch (100 h)")


@pytest.mark.parametrize(
    "text",
    ["(Boston)", "(101)", "(1/2)", "(Phase 2)", "(May)", "(40 h, Boston)", "Jr", "(3D)",
     "(40 h) late"],
)  # fmt: skip
def test_what_tells_two_lines_apart_stays_in_the_name(text):
    assert line_name(f"Jose Koch {text}") != line_name("Jose Koch")
    assert line_name(f"Jose Koch {text} (100 h)") == line_name(f"Jose Koch {text}")


def named(world, *names):
    consultants(world)
    for x, name in zip(world.state["invoice_items"]["BC-1"], names, strict=True):
        x["item"] = name


def test_other_hours_next_month_are_the_same_consultant(world):
    named(world, "Noor (10 h)", "Felix (20 h)", "Inès  Koch (80 h)")
    by, _ = shares(world, rule("Ines Koch (100 h)", DANA, C, vendor=ORCHARD), number="BC-1")
    assert {n: x.billed for n, x in by.items()} == {PRIYA: 400, THEO: 250.5, DANA: 349.5}


def test_two_towns_stay_apart(world):
    named(world, "Noor", "Koch (Boston)", "Koch (Quebec)")
    by, _ = shares(world, rule("Koch (Quebec)", DANA, C, vendor=ORCHARD), number="BC-1")
    assert {n: x.billed for n, x in by.items()} == {PRIYA: 400, THEO: 250.5, DANA: 349.5}


def test_two_lines_that_match_one_rule_both_move(world):
    named(world, "Koch (10 h)", "Felix", "Koch (30 h)")
    by, _ = shares(world, rule("Koch (99 h)", DANA, C, vendor=ORCHARD), number="BC-1")
    assert {n: x.billed for n, x in by.items()} == {THEO: 250.5, DANA: 749.5}


# -- what the review of the first version found --------------------
def delivered(world):
    """The PO list as SAP has it after the GRs."""
    for p in world.pos:
        po, value = p["Purchasing Document"], p["Net Order Value"]
        got = sum(g["Amount DC"] for g in world.grs if g["Purchase order"] == po)
        p.update({"Delivered amount": got, "Amount to deliver": value - got})
        p["Amount to invoice"] = value


def two_months(world):
    """Consultants Noor (A, 400.00) and Ines (B, 600.00) on BC-10001 and BC-10002."""
    for po, who in ((A, PRIYA), (B, THEO), (C, DANA)):
        world.po(po, 9000, vendor=ORCHARD, owner=who.upper())
    lines, numbers = [(A, 400.0, "Noor"), (B, 600.0, "Ines")], ("BC-10001", "BC-10002")
    world.state = {
        "invoice_refs": {n: [[po, a, str(ORCHARD)] for po, a, _ in lines] for n in numbers},
        "invoice_items": {
            n: [{"ref": po, "amount": a, "item": x, "page": 1} for po, a, x in lines]
            for n in numbers
        },
    }


DAY = dt.date(2026, 12, 1)


def sure_gr(world, number):
    rev = world.run()
    i = invoice(rev, number).id
    return [c.to for c in rev.changes if c.invoice_id == i and c.field == "GR" and c.sure]


@pytest.mark.parametrize(
    ("cell", "on", "rules"),
    [
        # its own PO B, the rule's PO A, both in the cell
        (f"{A}/{B}", B, [("Ines", PRIYA, A)]),
        # C from a rule: it still counts, a newer one does, or it was undone
        (f"{A}/{C}", C, [("Ines", DANA, C)]),
        (f"{A}/{C}", C, [("Ines", DANA, C), ("Ines", PRIYA, A)]),
        (f"{A}/{C}", C, []),
        (f"{A}/{B}/{C}", C, []),
    ],
)
def test_nobody_knows_which_split_a_recorded_invoice_had(world, cell, on, rules):
    two_months(world)
    world.gr(A, 400, user="PRIYA NAIR (P)")
    world.gr(on, 600, user="X")
    delivered(world)
    world.inv("BC-10001", 1000, cell, "Yes", vendor=ORCHARD, date=DAY, recorded=TODAY)
    world.inv("BC-10003", 600, on, vendor=ORCHARD, who=THEO, date=dt.date(2026, 12, 3))
    world.rules = [
        rule(*x, vendor=ORCHARD, since=DAY, minute=n) for n, x in enumerate(rules)
    ]  # fmt: skip
    assert sure_gr(world, "BC-10003") == []


def test_a_gr_left_after_every_split_is_only_a_suggestion(world):
    two_months(world)
    world.gr(B, 1200, user="THEO LINDQVIST (T)")
    delivered(world)
    world.inv("BC-10001", 1000, f"{A}/{B}", "Yes", vendor=ORCHARD, date=DAY, recorded=TODAY)
    world.inv("BC-10003", 600, B, vendor=ORCHARD, who=THEO, date=dt.date(2026, 12, 3))
    world.rules = [rule("Ines", PRIYA, A, vendor=ORCHARD, since=DAY)]
    assert sure_gr(world, "BC-10003") == []
    world.gr(B, 600, ref="BC-10003", user="THEO LINDQVIST (T)")
    delivered(world)
    assert sure_gr(world, "BC-10003") == ["Yes"]  # this one names it: no split changes that


def test_a_named_gr_is_not_sure_when_it_is_all_there_is(world):
    """Had Ines stayed on B, the recorded invoice would have needed this GR too."""
    two_months(world)
    world.gr(A, 1000, user="PRIYA NAIR (P)")
    world.gr(B, 600, ref="BC-10003", user="THEO LINDQVIST (T)")
    delivered(world)
    world.inv("BC-10001", 1000, f"{A}/{B}", "Yes", vendor=ORCHARD, date=DAY, recorded=TODAY)
    world.inv("BC-10003", 600, B, vendor=ORCHARD, who=THEO, date=dt.date(2026, 12, 3))
    world.rules = [rule("Ines", PRIYA, A, vendor=ORCHARD, since=DAY)]
    assert sure_gr(world, "BC-10003") == []


def test_a_recorded_cloud_invoice_may_have_used_the_gr_of_both(world):
    world.share((PRIYA, A, ["web", "mail"]), (THEO, B, ["data"]))
    for po, who in ((A, PRIYA), (B, THEO)):
        world.po(po, 5000, vendor=NIMBUS, owner=who.upper())
        world.gr(po, 500, user=who.upper())
    delivered(world)
    lines = [("web", "101", 300.0), ("mail", "102", 200.0), ("data", "103", 500.0)]
    world.state["aws_docs"] = {n: doc(n, lines) for n in ("C-90011", "C-90012")}
    day = dt.date(2026, 11, 1)
    world.inv("C-90011", 1000, f"{A}/{B}", "Yes", vendor=NIMBUS, date=day, recorded=TODAY)
    world.inv("C-90012", 1000, f"{A}/{B}", vendor=NIMBUS)
    mine = rule("mail", THEO, B, account="102", since=day)
    by, _ = shares(world, mine, number="C-90012")
    assert {n: x.to_post for n, x in by.items()} == {PRIYA: 100, THEO: 700}  # after its split now
    assert "C-90011 was recorded after the exports" in by[PRIYA].doubt
    assert by[PRIYA].doubt in by[PRIYA].notes
    assert sure_gr(world, "C-90012") == []


def recorded_cloud(world, a, b, ref="", cell=f"{A}/{B}", more=()):
    """C-90011 was recorded today with these GRs; C-90012 has only data, 200 on B."""
    world.share((PRIYA, A, ["web", "mail"]), (THEO, B, ["data"]))
    for po, who, amount in ((A, PRIYA, a), (B, THEO, b), (C, DANA, 0)):
        world.po(po, 9000, vendor=NIMBUS, owner=who.upper())
        if amount:
            world.gr(po, amount, ref=ref, user=who.upper())
    lines = [("web", "101", 300.0), ("mail", "102", 200.0), ("data", "103", 500.0), *more]
    day = dt.date(2026, 11, 1)
    world.state["aws_docs"] = {
        "C-90011": doc("C-90011", lines),
        "C-90012": doc("C-90012", [("data", "103", 200.0)]),
    }
    total = sum(x for *_, x in lines)
    world.inv("C-90011", total, cell, "Yes", vendor=NIMBUS, date=day, recorded=TODAY)
    world.inv("C-90012", 200, B, vendor=NIMBUS)
    return rule("mail", THEO, B, account="102", since=day)


def test_an_undone_rule_may_have_counted_when_it_was_recorded(world):
    world.undone = [recorded_cloud(world, 300, 700)]
    delivered(world)
    assert sure_gr(world, "C-90012") == []
    world.undone = []
    assert sure_gr(world, "C-90012") == ["Yes"]


def test_an_undone_rule_of_a_consultant_may_have_counted(world):
    two_months(world)
    world.gr(A, 750, user="PRIYA NAIR (P)")
    world.gr(B, 250, user="THEO LINDQVIST (T)")
    delivered(world)
    world.inv("BC-10001", 1000, f"{A}/{B}", "Yes", vendor=ORCHARD, date=DAY, recorded=TODAY)
    world.inv("BC-10003", 350, A, vendor=ORCHARD, who=PRIYA, date=dt.date(2026, 12, 3))
    world.undone = [rule("Ines", PRIYA, A, vendor=ORCHARD, since=DAY)]
    assert sure_gr(world, "BC-10003") == []


@pytest.mark.parametrize("cell", [f"{A}/{B}", f"{A}, {B}, {C}"])
def test_grs_that_name_the_recorded_invoice_prove_its_split(world, cell):
    mine = recorded_cloud(world, 300, 700, ref="C-90011", cell=cell)
    world.rules = [mine]
    world.gr(B, 200, user="THEO LINDQVIST (T)")
    delivered(world)
    assert sure_gr(world, "C-90012") == ["Yes"]
    world.grs[1]["Reference"] = None
    assert sure_gr(world, "C-90012") == []


def test_one_po_too_many_in_the_cell_keeps_a_gr_that_names_the_waiting_one(world):
    recorded_cloud(world, 500, 500, cell=f"{A}, {B}, {C}")
    world.gr(B, 200, ref="C-90012", user="THEO LINDQVIST (T)")
    delivered(world)
    assert sure_gr(world, "C-90012") == ["Yes"]


def test_an_account_with_no_po_may_have_been_on_any_of_them(world):
    recorded_cloud(world, 500, 700, more=[("lab", "109", 200.0)])
    delivered(world)
    rev = world.run()
    (one,) = [i for i in rev.invoices if i.number == "C-90012"]
    assert sure_gr(world, "C-90012") == [] and "C-90011 was recorded" in one.doubt


def test_a_gr_that_may_be_there_is_not_taken_back_for_sure(world):
    world.rules = [recorded_cloud(world, 500, 700)]
    world.invoices[-1]["GR"] = "Yes"
    delivered(world)
    assert sure_gr(world, "C-90012") == []


def extra_po(world, amount=9000):
    world.share((PRIYA, A, ["web", "mail"]), (THEO, B, ["data"]))
    for po, who, value in ((A, PRIYA, 9000), (B, THEO, 9000), (C, PRIYA, amount)):
        world.po(po, value, vendor=NIMBUS, owner=who.upper())
    lines = [("web", "101", 300.0), ("mail", "102", 200.0), ("data", "103", 500.0)]
    world.state["aws_docs"] = {n: doc(n, lines) for n in ("C-90011", "C-90012")}
    world.gr(C, 100, ref="C-90011", user="PRIYA NAIR (P)")
    world.inv("C-90011", 1000, f"{A}/{B}", vendor=NIMBUS, date=dt.date(2026, 11, 1))
    world.inv("C-90012", 1000, f"{A}/{B}", vendor=NIMBUS)


@pytest.mark.parametrize("who", ["DANA WHITLOCK (D)", "AP CLERK (X)"])
def test_a_gr_on_a_shared_po_is_not_counted_for_who_owes_nothing_there(world, who):
    extra_po(world)
    world.gr(C, 200, ref="C-90012", user=who)
    delivered(world)
    mine = rule("mail", DANA, C, account="102", invoice="C-90012")
    by, _ = shares(world, mine, number="C-90012")
    assert {n: x.existing_gr for n, x in by.items()} == {PRIYA: 0, THEO: 0, DANA: 200}


def test_a_full_first_name_beats_the_same_last_name(world):
    cloud(world)
    world.grs[0]["User Name"] = "RAVI NAIR (RNAIR)"
    by, _ = shares(world, rule("data", "Ravi Nair", A, account="103"))
    assert by["Ravi Nair"].existing_gr == 300 and by[PRIYA].existing_gr == 0


def test_room_on_their_own_po_comes_before_a_shared_one(world):
    extra_po(world, amount=400)  # 300.00 left on C, and Priya has 9,000.00 on A
    delivered(world)
    mine = rule("mail", DANA, C, account="102", invoice="C-90012")
    by, _ = shares(world, mine, number="C-90012")
    assert (by[DANA].room, by[DANA].short) == (300, 0)


def test_a_pr_that_became_two_pos_says_so(world):
    consultants(world)
    world.pr(2000000777, 900, vendor=ORCHARD, po=C)
    world.pr(2000000777, 900, vendor=ORCHARD, po=B, line=20)
    by, rev = shares(world, rule("Ines", DANA, "2000000777", vendor=ORCHARD), number="BC-1")
    assert f"PR 2000000777 became POs {C} and {B}. Choose one." in by[DANA].notes
    assert "2000000777" in change(rev, "PR/PO").to


def test_one_name_on_two_pos_moves_only_the_line_that_was_chosen(world):
    named(world, "Ines (10 h)", "Felix", "Ines (30 h)")
    old = rule("Ines", DANA, C, vendor=ORCHARD)
    by, _ = shares(world, old.model_copy(update={"from_po": B}), number="BC-1")
    assert {n: x.billed for n, x in by.items()} == {PRIYA: 400, THEO: 250.5, DANA: 349.5}
    assert {x.item: x.from_po for p in by.values() for x in p.lines} == {
        "Ines (10 h)": A, "Felix": B, "Ines (30 h)": B,
    }  # fmt: skip


def test_the_chosen_po_does_not_matter_when_the_name_is_there_once(world):
    consultants(world)
    mine = rule("Ines", DANA, C, vendor=ORCHARD).model_copy(update={"from_po": A})
    by, _ = shares(world, mine, number="BC-1")
    assert by[DANA].billed == 349.5


@pytest.mark.parametrize(
    ("amount", "counts"), [(None, False), (499.95, False), (699.9, True)]
)
def test_a_mark_counts_while_the_amount_is_the_same(world, amount, counts):
    """Theo had 499.95 before mail was given to him, and has 699.90 since."""
    cloud(world)
    key = f"C-9001|{NIMBUS}|GRREQ|{THEO}"
    world.rules = [rule("mail", THEO, B, account="102")]

    def marked(status):
        world.marks[key] = Mark(status=status, at=NOON, amount=amount)
        rev = world.run()
        return rev, next((x for x in rev.shared[0].shares if x.person == THEO), None)

    assert (marked("wrong")[1] is None) is counts
    assert any("Emailed" in n for n in marked("emailed")[1].notes) is counts
    assert bool(marked("done")[0].checked) is counts


def test_a_mark_from_before_marks_had_an_amount(world):
    cloud(world)
    world.mark(f"C-9001|{NIMBUS}|GRREQ|{PRIYA}", "wrong")
    assert [x.person for x in world.run().shared[0].shares] == [THEO]
    world.rules = [rule("mail", THEO, B, account="102")]  # taken out of Priya's part
    assert {x.person for x in world.run().shared[0].shares} == {THEO, PRIYA}


def test_each_part_says_what_to_post_where(world):
    """Priya has room on a PO of her own, so Dana needs no new PO on the one they share."""
    extra_po(world, amount=700)
    world.pos[0].update({"Net Order Value": 500, "Amount to invoice": 500})
    mine = rule("data", DANA, A, account="103", invoice="C-90012")
    world.invoices.pop(0)
    world.grs[0]["Reference"] = "C-90012"
    delivered(world)
    by, _ = shares(world, mine, number="C-90012")
    assert (by[PRIYA].post_on, by[PRIYA].needs_new) == ({C: 400}, 0)
    assert (by[DANA].post_on, by[DANA].needs_new) == ({A: 500}, 0)


def test_a_rule_with_neither_an_invoice_nor_a_date_does_nothing(world):
    consultants(world)
    aimless = rule("Ines", DANA, C, vendor=ORCHARD).model_copy(update={"since": None})
    by, _ = shares(world, aimless, number="BC-1")
    assert {n: x.billed for n, x in by.items()} == {PRIYA: 400, THEO: 600}
