"""Badly typed cells. What AP cannot read turns a sure answer into a suggestion, or is said."""

from __future__ import annotations

import datetime as dt

import pytest

from ap.engine.loading import make_tracker
from ap.engine.util import EngineError, read_money

from .world import HEADER, ORCHARD, TODAY, change, invoice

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
        ("500.00-", -500), ("1 234,50", 1234.5), ("1\u00a0234,50", 1234.5), ("1.234,56", 1234.56),
        ("1\u202f234.50", 1234.5), ("12,50", 12.5), ("1 234,50 $", 1234.5), ("1.234.567", 1234567),
        ("\u2013", 0), ("\u2014", 0), ("n.a.", 0), ("none", 0), ("0%", 0), ("0.00%", 0), ("$ -", 0),
        ("$ \u2013", 0), ("-500.00-", None), ("(500.00-)", None), ("1.234.50", None),
        ("0,123", None), ("CAD 12.00", None), ("1.234", None), ("12 34", None), ("$5$", None),
        ("$", None), ("1,23.00", None), ("5%", None),
        ("see invoice", None), ("#REF!", None), ("(-5.00)", None), ("(5.00", None), (True, None),
        ("nan", None), ("1e3", None), ("5.00 + 9.98", None), (float("inf"), None),
    ],
)  # fmt: skip
def test_money_typed_as_text(typed, want):
    assert read_money(typed) == want


@pytest.mark.parametrize("typed", ["CAD 1,234.50", "1,234.50 CAD", "cad 1 234,50", "CAD$1,234.50"])
def test_the_code_of_the_line_s_own_currency_may_be_there(typed):
    assert read_money(typed, "CAD") == 1234.5
    assert read_money(typed, "USD") is None and read_money(typed) is None
    assert read_money(f"CAD {typed}", "CAD") is None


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
    cad(world, "USD 50.00", 99.75, received=1050)  # the net would be 1050 without the GST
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


# -- 2: the headings --------------------
@pytest.fixture
def headed(world, monkeypatch):
    """Runs the tracker with its headings changed."""
    world.po(PO, 5000, received=1000)
    world.gr(PO, 1000)
    world.inv("77120", 1000, str(PO))

    def run(change):
        head = change([*HEADER])
        monkeypatch.setattr("tests.engine.world.HEADER", head)
        for r in world.invoices:  # a renamed column keeps its values
            r |= {f"{h} x": r.get(h) for h in HEADER}
        return world.run()

    return run


def renamed(name):
    return lambda head: [f"{h} x" if h == name else h for h in head]


@pytest.mark.parametrize(
    "name", ["GST", "QST", "Currency", "Payment Date", "Date Recorded", "Invoice Date", "Amount"]
)
def test_a_missing_heading_that_sure_answers_need_stops_the_run(headed, name):
    with pytest.raises(EngineError, match=f"The tracker has no column named {name}"):
        headed(renamed(name))


def no_taxes(head):
    return ["-" if h in ("GST", "QST") else h for h in head]


def test_a_tracker_of_us_invoices_that_never_had_gst_works(headed):
    rev = headed(no_taxes)
    assert change(rev, "GR").sure
    assert any("no column named GST, QST" in w for w in rev.warnings)


@pytest.mark.parametrize("how", ["one is in CAD", "a heading looks like it"])
def test_a_tracker_that_may_have_had_them_stops(world, headed, how):
    world.inv("77121", 5, "No", cur="CAD" if how == "one is in CAD" else "USD")
    more = [] if how == "one is in CAD" else ["GST (5%)"]
    with pytest.raises(EngineError, match="no column named GST, QST"):
        headed(lambda head: no_taxes(head) + more)


@pytest.mark.parametrize("name", ["Requestor", "Description", "Paid By", "Status", "File Name"])
def test_another_missing_heading_is_said(headed, name):
    rev = headed(renamed(name))
    (said,) = [w for w in rev.warnings if "no column named" in w]
    assert name in said and change(rev, "GR").sure


def test_every_heading_is_there(headed):
    more = ["Tax", "GL", "WBS/Cost Center", "Service Period", "Last Update"]
    assert not any("column" in w for w in headed(lambda head: head + more).warnings)


@pytest.mark.parametrize("name", ["GR", "Amount", "GST", "Requestor", "Description", "Status"])
def test_two_columns_with_one_heading_stop_the_run(headed, name):
    with pytest.raises(EngineError, match=f"two columns named {name} \\([A-Z]+ and U\\)"):
        headed(lambda head: [*head, name])


@pytest.mark.parametrize("name", ["Notes", "Tax", "GL", "Last Update"])
def test_a_repeated_heading_that_no_answer_needs_is_said(world, headed, name):
    more = [] if name in HEADER else [name]
    world.invoices[0][name] = "kept"
    rev = headed(lambda head: [*head, *more, name])
    (said,) = [w for w in rev.warnings if "two columns named" in w]
    assert f"named {name} (" in said and change(rev, "GR").sure


def test_the_first_of_two_notes_columns_is_read():
    row = ["1391", 1, "Halden", "7", 5, *[None] * 8, "first", None]
    head = ["Company", "Vendor ID", "Vendor Name", "Invoice #", "Amount", "PR/PO", "GR",
            "Invoice Date", "Currency", "Date Recorded", "Payment Date", "GST", "QST", "Notes",
            "Notes"]  # fmt: skip
    tracker = make_tracker(head, [(2, tuple(row))], None)
    assert tracker.rows[0]["Notes"] == "first" and tracker.letters["Notes"] == "N"


def test_a_repeated_heading_that_ap_does_not_use_is_no_matter(headed):
    rev = headed(lambda head: [*head, "Check", "Check", None, None])
    assert change(rev, "GR").sure and not any("Check" in w for w in rev.warnings)


# -- 7: the company --------------------
@pytest.mark.parametrize(
    ("typed", "says"), [(None, "is blank"), ("US 1391", "says US 1391"), (1931, "says 1931")]
)
@pytest.mark.parametrize("gr", ["No", "Yes"])
def test_a_company_that_cannot_be_read_is_said(world, typed, says, gr):
    home = "C:/1391 - US/Accounts Payable/Not Recorded In SAP"
    name = "Halden Fiber Inv. 77120 12-1-2026 $1,000.00"
    world.pdf(home, name + ".pdf")
    world.po(PO, 5000, received=1000)
    world.gr(PO, 1000)
    world.inv("77120", 1000, str(PO), gr, file=name)
    world.invoices[0]["Company"] = typed
    rev = world.run()
    (said,) = [w for w in rev.warnings if "77120 (row 2)" in w]
    assert "Company" in said
    i = invoice(rev, "77120")
    assert (i.stage, i.waiting_on) == ("waiting_gr", "You") and i.file_id
    assert i.next_step == "Correct the company in the tracker"
    assert i.flags == ["Company Not Readable"] and says in i.findings[0]
    assert i.record.ready == (gr == "Yes") and i.record.missing == ["company"]
    (issue,) = rev.files
    assert issue.title == "Company Not Readable" and issue.kind == "other"
    assert issue.file_id == i.file_id and says in issue.what_to_do
    assert "None" not in issue.model_dump_json().replace("null", "")


def test_a_paid_invoice_with_no_company_never_gets_a_folder_named_none(world):
    name = "Halden Fiber Inv. 77120 12-1-2026 $1,000.00"
    world.pdf("C:/1391 - US/Accounts Payable/Not Recorded In SAP", name + ".pdf")
    day = dt.date(2026, 1, 5)
    world.inv("77120", 1000, "N/A", "N/A", recorded=day, paid=day, file=name)
    world.invoices[0]["Company"] = None
    (issue,) = world.run().files
    assert issue.title == "Company Not Readable" and "None" not in issue.correct


# -- numbers typed as text in an SAP export --------------------
def one_that_fits(world):
    world.po(PO, 5000, received=2234.5, invoiced=1000)
    world.gr(PO, 1234.5)
    world.gr(PO, 1000, day=NOV)
    world.pr(2000010001, 1234.5, po=PO)
    return world.inv("77120", 1234.5, str(PO))


SAP_AMOUNTS = [
    ("Purchase Order list", "pos", "Net Order Value"),
    ("Purchase Order list", "pos", "Delivered amount"),
    ("Purchase Order list", "pos", "Invoiced amount"),
    ("Purchase Order list", "pos", "Amount to deliver"),
    ("Purchase Order list", "pos", "Amount to invoice"),
    ("Material Documents", "grs", "Amount DC"),
    ("Requisition to Procurement", "prs", "Total value"),
]


@pytest.mark.parametrize("typed", ["{:,.2f}", "${:,.2f}", " {:.2f} ", "{:,.2f} USD", "usd {:,.2f}"])
def test_an_sap_amount_typed_as_text_is_the_number(world, typed):
    one_that_fits(world)
    clean = world.run()
    for _, rows, column in SAP_AMOUNTS:
        for r in getattr(world, rows):
            r[column] = typed.format(r[column])
    odd = world.run()
    assert clean.changes and odd == clean


@pytest.mark.parametrize(("export", "rows", "column"), SAP_AMOUNTS)
@pytest.mark.parametrize("typed", ["see SAP", "1.234", "1.234.50", "N/A", "#VALUE!", "12 CAD"])
def test_an_sap_amount_that_is_no_number_refuses_the_export(world, export, rows, column, typed):
    one_that_fits(world)
    getattr(world, rows)[0][column] = typed
    with pytest.raises(EngineError) as e:
        world.run()
    assert f"“{export}”" in str(e.value) and f"“{typed}”" in str(e.value)
    assert column in str(e.value) and "row 2" in str(e.value)


@pytest.mark.parametrize("typed", ["500.00-", "(500.00)", "-500,00", "500.00- USD"])
def test_a_reversal_typed_as_text_is_negative(world, typed):
    world.po(PO, 30000, received=3000)
    world.gr(PO, 3000)
    world.gr(PO, 500)
    world.gr(PO, -500)
    world.inv("77120", 3000, str(PO))
    clean = world.run()
    world.grs[-1]["Amount DC"] = typed
    assert clean.changes and world.run() == clean


def test_a_blank_sap_amount_and_one_of_another_company_stay_as_they_were(world):
    row = one_that_fits(world)
    world.gr(PO, 5, day=NOV)
    world.grs[-1]["Amount DC"] = None
    world.po(4500019999, 5, cc=1500)
    world.pos[-1]["Net Order Value"] = "see SAP"  # AP does not read that line
    assert change(world.run(), "GR", row).sure


# -- a recorded credit memo whose amount cannot be read --------------------
@pytest.mark.parametrize("cells", [
    {"Amount": "(500.00)"}, {"Amount": None}, {"Amount": "#REF!"}, {"Amount": "see PDF"},
    {"Amount": -500, "GST": "see PDF"},
])  # fmt: skip
@pytest.mark.parametrize("ref", ["", "77120"])
def test_a_recorded_credit_memo_with_no_amount_leaves_nothing_sure(world, cells, ref):
    world.po(PO, 9000, received=3000, invoiced=2000)
    world.gr(PO, 1000, ref=ref)
    world.gr(PO, 2000, day=NOV, ref="77001")
    world.inv("77001", 2000, str(PO), "Yes", date=NOV, recorded=NOV)
    row = world.inv("77120", 1000, f"PO {PO}")  # the cell changes too
    assert [c.sure for c in world.run().changes] == [True, True]
    memo = world.inv("77001-CR", -500, str(PO), "Yes", date=NOV, recorded=DEC)
    world.invoices[-1] |= cells
    rev = world.run()
    assert rev.changes and not any(c.sure for c in rev.changes)
    assert "77001-CR" in change(rev, "GR", row).why
    (said,) = [w for w in rev.warnings if "77001-CR" in w]
    assert f"(row {memo})" in said and str(PO) in said and "credit memo" in said
    assert "77001-CR" in invoice(rev, "77120").doubt  # so nobody is asked for a GR


def test_other_pos_and_a_plain_recorded_invoice_stay_sure(world):
    world.po(PO, 9000, received=1000)
    world.gr(PO, 1000)
    world.inv("77120", 1000, str(PO))
    world.inv("X-CR", None, str(PO + 1), "Yes", recorded=NOV)  # nothing waits on that PO
    rev = world.run()
    assert change(rev, "GR").sure and not any("X-CR" in w for w in rev.warnings)


# -- stray spaces in the headings --------------------
@pytest.mark.parametrize("odd", ["  {} ", "{}\u00a0", "\ufeff{}"])
def test_stray_spaces_in_headings_change_nothing(world, monkeypatch, odd):
    one_that_fits(world)
    clean = world.run()
    monkeypatch.setattr("tests.engine.world.HEADER", [odd.format(h) for h in HEADER])
    for rows in (world.invoices, world.pos, world.grs, world.prs):
        rows[:] = [{odd.format(k): v for k, v in r.items()} for r in rows]
    assert world.run() == clean


@pytest.mark.parametrize("space", ["  ", "\u00a0", "\n"])
def test_doubled_spaces_in_headings_change_nothing(world, monkeypatch, space):
    one_that_fits(world)
    clean = world.run()
    twist = lambda h: h.replace(" ", space).replace("PR/PO", f"PR/{space}PO")  # noqa: E731
    monkeypatch.setattr("tests.engine.world.HEADER", [twist(h) for h in HEADER])
    for rows in (world.invoices, world.pos, world.grs, world.prs):
        rows[:] = [{twist(k): v for k, v in r.items()} for r in rows]
    assert world.run() == clean


def test_an_export_with_one_heading_twice_but_for_a_space_is_refused(world):
    one_that_fits(world)
    world.grs[0]["Amount DC "] = 5
    with pytest.raises(EngineError, match="two columns named Amount DC"):
        world.run()


# -- an invoice on several POs --------------------
OTHER = PO + 1


@pytest.mark.parametrize("cells", [{"Amount": None}, {"Company": None}, {"Status": "Disputed"}])
@pytest.mark.parametrize("first", [PO, OTHER])
def test_the_strictest_reason_on_any_linked_po_counts(world, first, cells):
    second = PO + OTHER - first
    world.po(first, 30000, received=3000)
    world.po(second, 30000, received=3000)
    world.gr(second, 3000)
    world.inv("X-1", 500, str(first), vendor=ORCHARD, date=NOV)
    world.inv("JS-1101", 3000, str(second), date=NOV)
    world.invoices[-1] |= cells
    newer = world.inv("JS-1201", 3000, str(second), date=DEC)
    world.inv("L-1", 4000, f"{first}, {second}", date=DEC)
    found = [c for c in world.run().changes if c.row == newer and c.field == "GR"]
    assert found and not any(c.sure for c in found), [c.why for c in found]


# -- a row that is no invoice --------------------
@pytest.mark.parametrize("cells", [
    {"Company": "Total", "Amount": 123456.7}, {"Amount": 123456.7},
    {"Amount": 0, "Status": "Pending"},
    {"Company": "1391", "Amount": 0, "PR/PO": "No", "GR": "No"},
    {"Company": "1391", "Amount": "$ -", "Vendor Name": " "},
])  # fmt: skip
def test_a_total_or_prefilled_row_is_no_invoice(world, cells):
    world.pdf("C:/1391 - US/Accounts Payable/Not Recorded In SAP", "Halden Fiber Inv. 77120.pdf")
    two_on_one_gr(world)
    clean = world.run()
    world.invoices.append(cells)
    assert world.run() == clean


def test_a_row_with_only_a_po_still_counts_for_that_po(world):
    newer = two_on_one_gr(world)
    world.invoices[0] |= {"Vendor Name": None, "Vendor ID": None, "Invoice #": None}
    world.invoices[0]["Amount"] = "see PDF"
    rev = world.run()
    assert not any(c.sure for c in rev.changes if c.row == newer)
    assert not any("row 2" in w for w in rev.warnings)


# -- the Status --------------------
def test_a_status_ap_does_not_know_is_named(world):
    name = "Halden Fiber Inv. 77120 12-1-2026 $1,000.00"
    world.pdf("C:/1391 - US/Accounts Payable/Not Recorded In SAP", name + ".pdf")
    world.po(PO, 5000, received=1000)
    world.gr(PO, 1000)
    world.inv("77120", 1000, str(PO), file=name)
    world.invoices[0]["Status"] = "Disputed"
    rev = world.run()
    i = invoice(rev, "77120")
    assert i.next_step == "Correct the status in the tracker" and i.waiting_on == "You"
    assert i.flags == ["Status Not Recognized"] and "Disputed" in i.findings[0]
    assert "Disputed" in i.unread and not rev.changes and not rev.files
    (said,) = [w for w in rev.warnings if "77120 (row 2)" in w]
    assert "Status" in said and "Company" not in said


@pytest.mark.parametrize("typed", ["pending", " Pending ", "PENDING"])
def test_a_status_in_other_letters_is_the_same_status(world, typed):
    two_on_one_gr(world)
    clean = world.run()
    world.invoices[0]["Status"] = typed
    assert world.run() == clean


# -- an old recorded row --------------------
@pytest.mark.parametrize("day", [dt.date(2025, 11, 5), dt.date(2026, 6, 1)])
def test_an_old_row_with_no_amount_keeps_its_po_unsure(world, day):
    world.po(PO, 30000, received=3000, invoiced=1000)
    world.gr(PO, 1000, day=NOV, ref="1")
    world.gr(PO, 2000, ref="77120")
    world.inv("1", None, str(PO), "Yes", date=day, recorded=day)
    row = world.inv("77120", 2000, str(PO))
    rev = world.run()
    assert not change(rev, "GR", row).sure
    assert any("credit memo" in w for w in rev.warnings)


def test_an_old_credit_memo_may_still_have_its_gr_open(world):
    old = dt.date(2025, 11, 5)
    world.po(PO, 30000, received=3000, invoiced=2500)
    world.gr(PO, 3000, day=old, ref="1")
    world.inv("1", 3000, str(PO), "Yes", date=old, recorded=old)
    world.inv("1-CR", "minus 500", str(PO), "Yes", date=old, recorded=dt.date(2025, 12, 1))
    row = world.inv("3", 500, str(PO))
    assert not any(c.sure for c in world.run().changes if c.row == row)


def test_a_status_ap_does_not_know_with_an_old_date(world):
    newer = two_on_one_gr(world)
    world.invoices[0] |= {"Status": "On hold", "Date Recorded": dt.date(2025, 11, 28)}
    assert not any(c.sure for c in world.run().changes if c.row == newer)


@pytest.mark.parametrize("cells", [
    {"Vendor ID": None, "Vendor Name": "#N/A", "Invoice #": "#4471"},
    {"Vendor ID": None, "Vendor Name": None, "Invoice #": None, "Requestor": "Dana Reyes"},
])  # fmt: skip
def test_an_invoice_with_few_names_is_still_shown(world, cells):
    world.inv("4471", 3000, "No")
    world.invoices[0] |= cells
    assert [i.amount for i in world.run().invoices] == [3000]


def test_two_amounts_in_one_cell_are_not_one():
    assert read_money("50\n100") is None and read_money("100\n") == 100
