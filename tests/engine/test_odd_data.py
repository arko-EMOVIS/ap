"""Badly typed cells. What AP cannot read turns a sure answer into a suggestion, or is said."""

from __future__ import annotations

import datetime as dt

import pytest

from ap.engine.util import read_money

from .world import TODAY, change, invoice

PO = 4500010001
NOV, DEC = dt.date(2026, 11, 14), dt.date(2026, 12, 14)


def two_on_one_gr(world, text="Monthly hosting", ref=""):
    """Two invoices of the same amount on a PO, and one GR. The older one is typed badly later."""
    world.po(PO, 30000, received=3000, text=text)
    world.gr(PO, 3000, ref=ref)
    world.inv("JS-1101", 3000, str(PO), date=NOV)
    return world.inv("JS-1201", 3000, str(PO), date=DEC)


ODD = [
    {"Amount": "$3,000.00"},
    {"Amount": None},
    {"Currency": "US$"},
    {"Currency": "Pesos"},
    {"Company": None},
    {"Company": "US 1391"},
    {"GST": "see invoice"},
]


# -- 1: the other invoice on the PO --------------------
@pytest.mark.parametrize("text", ["Monthly hosting", "Fiber parts"])
@pytest.mark.parametrize("cells", ODD)
def test_the_gr_may_be_for_the_one_that_cannot_be_read(world, text, cells):
    newer = two_on_one_gr(world, text)
    world.invoices[0] |= cells
    found = [c for c in world.run().changes if c.row == newer and c.field == "GR"]
    assert not any(c.sure for c in found), [c.why for c in found]


@pytest.mark.parametrize("cells", ODD[:1] + ODD[4:6])
def test_the_suggestion_says_what_is_wrong_with_the_other_one(world, cells):
    newer = two_on_one_gr(world)
    world.invoices[0] |= cells
    c = change(world.run(), "GR", newer)
    assert not c.sure and "Another invoice on the PO has no " in c.why


@pytest.mark.parametrize("text", ["Monthly hosting", "Fiber parts"])
def test_a_gr_that_names_the_invoice_stays_sure(world, text):
    newer = two_on_one_gr(world, text, ref="JS-1201")
    world.invoices[0]["Amount"] = None
    assert change(world.run(), "GR", newer).sure


def test_the_same_every_month_a_named_gr_may_be_for_the_older_one(world):
    for month in (8, 9, 10):
        day = dt.date(2026, month, 14)
        world.inv(f"JS-{month}01", 3000, str(PO), "Yes", date=day, recorded=day)
        world.gr(PO, 3000, ref=f"JS-{month}01", day=day)
    world.po(PO, 30000, received=12000, invoiced=9000, text="Monthly hosting")
    world.gr(PO, 3000, ref="JS-1201")
    old = world.inv("JS-1101", 3000, str(PO), date=NOV)
    new = world.inv("JS-1201", 3000, str(PO), date=DEC)
    assert change(world.run(), "GR").row == old  # as it is with a readable amount
    world.invoices[-2]["Amount"] = "3,000 USD"
    assert not change(world.run(), "GR", new).sure


@pytest.mark.parametrize("cells", [{"Amount": "3,000.00"}, {"Company": None}])
def test_one_recorded_since_the_exports_may_have_used_the_gr(world, cells):
    newer = two_on_one_gr(world)
    world.invoices[0] |= {"GR": "Yes", "Date Recorded": TODAY, **cells}
    assert not change(world.run(), "GR", newer).sure


# -- 4: the currency --------------------
@pytest.mark.parametrize("cur", ["USD ", " usd", "Usd\u00a0"])
def test_a_currency_with_a_space_is_the_same_currency(world, cur):
    two_on_one_gr(world)
    clean = world.run()
    world.invoices[0]["Currency"] = cur
    world.pos[0]["Currency"] = "usd "
    world.grs[0]["Document currency"] = "USD "
    odd = world.run()
    assert odd.changes == clean.changes and odd.pos == clean.pos and odd.invoices == clean.invoices


# -- 3: GST and QST typed as text --------------------
@pytest.mark.parametrize(
    ("typed", "want"),
    [
        (None, 0), ("", 0), (" ", 0), ("-", 0), ("N/A", 0), (12.5, 12.5), (3, 3),
        ("200", 200), ("$200.00", 200), ("1,234.56", 1234.56), (" $ 1,234.56 ", 1234.56),
        ("(50.00)", -50), ("$(50.00)", -50), ("-$50.00", -50), ("$-50.00", -50),
        ("CAD 12.00", None), ("12,50", None), ("1.234", None), ("1,23.00", None), ("5%", None),
        ("see invoice", None), ("#REF!", None), ("(-5.00)", None), ("(5.00", None), (True, None),
        ("nan", None), ("1e3", None), ("5.00 + 9.98", None), (float("inf"), None),
    ],
)  # fmt: skip
def test_money_typed_as_text(typed, want):
    assert read_money(typed) == want


def cad(world, gst, qst=None, amount=1149.75, received=1000):
    world.po(PO, 5000, received=received, cc=1320, cur="CAD")
    world.gr(PO, received, cc=1320, cur="CAD")
    return world.inv("77120", amount, str(PO), cc=1320, cur="CAD", gst=gst, qst=qst)


def test_plain_text_is_the_number(world):
    row = cad(world, "$50.00", "99.75")
    rev = world.run()
    found = invoice(rev, "77120")
    assert change(rev, "GR", row).sure and found.net == 1000
    assert found.record.taxes == [("GST", 50), ("QST", 99.75)]
    assert not any("77120" in w for w in rev.warnings)


def test_a_tax_that_cannot_be_read_makes_no_change(world):
    cad(world, "CAD 50.00", 99.75, received=1050)  # the net would be 1050 without the GST
    rev = world.run()
    found = invoice(rev, "77120")
    assert not rev.changes
    assert found.amount == 1149.75 and found.stage == "waiting_gr"
    assert found.flags == ["Tax Not Readable"]
    assert found.next_step == "Correct the GST or QST in the tracker"
    assert found.record.missing == ["tax"]
    (said,) = [w for w in rev.warnings if "77120" in w]
    assert "GST or QST" in said and "0.00" not in said


def test_an_amount_typed_as_text_is_still_not_known(world):
    world.po(PO, 5000, received=1000)
    world.gr(PO, 1000)
    world.inv("77120", "$1,000.00", str(PO))
    rev = world.run()
    assert not rev.changes and invoice(rev, "77120").record.missing == ["amount"]
