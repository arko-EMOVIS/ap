"""A line of a shared invoice given to another person and PO."""

import datetime as dt

import pytest

from ap.engine.lines import line_name
from ap.model import LineRule

from .world import HALDEN, NIMBUS, ORCHARD, change, invoice

A, B, C = "4500111222", "4500111333", "4500111444"
PRIYA, THEO, DANA = "Priya Nair", "Theo Lindqvist", "Dana Whitlock"
NOON = dt.datetime(2026, 12, 18, 12, tzinfo=dt.UTC)


def rule(item, person, po, *, minute=0, vendor=NIMBUS, **more):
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
