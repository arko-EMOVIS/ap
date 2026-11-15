"""Rule matching (plan §4.1 #7): PR/PO cell, PR to PO, shared open GR, funds, result.

Made-up data only. These tests define the behaviour; see the decisions in
docs/STATUS.md (10-12) and rules/matching.toml.
"""

import random
from datetime import date
from decimal import Decimal as D
from itertools import permutations

import pytest

from apagent.exports import GrLine, PoLine, PrConversion, summarize_pos
from apagent.match_rules import Invoice, PrPoRef, match_invoices, parse_pr_po
from apagent.rules import load_companies, load_matching

RULES = load_matching()
COMPANIES = load_companies()
PO1, PO2, PO3 = "4500000001", "4500000002", "4500000003"
PR1 = "2000000001"


def cell(value):
    return parse_pr_po(value, RULES.pr_po)


def po(number=PO1, delivered="1000.00", invoiced="0.00", to_invoice="5000.00", **over):
    base = {
        "company": "1391", "po": number, "item": "10", "supplier_id": "100200",
        "delivered": delivered, "invoiced": invoiced, "to_invoice": to_invoice,
    }
    return PoLine.model_validate(base | over)


def inv(key="a", amount="1000.00", pr_po=PO1, day=1, **over):
    base = {
        "key": key, "company": "1391", "vendor_id": "100200", "invoice_number": f"INV-{key}",
        "invoice_date": date(2026, 11, day), "date_received": date(2026, 11, day),
        "currency": "USD", "amount": amount, "pr_po": pr_po,
    }
    return Invoice.model_validate(base | over)


def gl(amount, number=PO1, movement_type="102", day=2, **over):
    """One Material Documents line; a 102 of a negative amount is a cancellation receipt.

    Posted in November 2026 like the invoices: by default on the 2nd, after a
    credit memo of the 1st (a receipt posted before the credit memo is in doubt).
    """
    base = {
        "company": "1391", "po": number, "movement_type": movement_type, "amount": amount,
        "posting_date": None if day is None else date(2026, 11, day), "currency": "USD",
    }
    return GrLine.model_validate(base | over)


def run(invoices, lines, conversions=(), fresh=True, gr_lines=(), recorded=(), rules=None):
    return match_invoices(
        invoices, summarize_pos(lines), conversions, COMPANIES, rules or RULES,
        exports_fresh=fresh, gr_lines=gr_lines, recorded_credits=recorded,
    )


def one(invoice, lines, **kw):
    return run([invoice], lines, **kw)[invoice.key]


# --- Reading the PR/PO cell -------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "numbers"),
    [
        (PO1, [("po", PO1)]),
        (4500000001, [("po", PO1)]),
        (f"  {PO1} ", [("po", PO1)]),
        (f"{PO1}/{PO2}", [("po", PO1), ("po", PO2)]),
        (f"{PO1} / {PO2}", [("po", PO1), ("po", PO2)]),
        (f"{PO1}, {PO2}, {PO3}", [("po", PO1), ("po", PO2), ("po", PO3)]),
        (f"{PO1} - {PO2}", [("po", PO1), ("po", PO2)]),
        (f"PR {PR1}", [("pr", PR1)]),
        (f"pr {PR1} ", [("pr", PR1)]),
        (PR1, [("pr", PR1)]),
        (f"Minor PR {PR1}", [("minor_pr", PR1)]),
        (f"{PO1}/PR {PR1}", [("po", PO1), ("pr", PR1)]),
        (f"{PO1}, {PO1}", [("po", PO1)]),  # the same number twice counts once
    ],
)
def test_cell_with_numbers(value, numbers):
    got = cell(value)
    assert got.state == "refs" and got.unread == ()
    assert got.refs == tuple(PrPoRef(kind=k, number=n) for k, n in numbers)


@pytest.mark.parametrize("value", ["N/A", "n/a", " N/A "])
def test_cell_saying_no_po_is_needed(value):
    assert cell(value).state == "not_needed"


@pytest.mark.parametrize("value", [None, "", "  ", "No", "no", "No "])
def test_cell_with_no_po_yet(value):
    got = cell(value)
    assert got.state == "none" and got.refs == ()


@pytest.mark.parametrize(
    ("value", "unread"),
    [
        ("450000001", ["450000001"]),  # nine digits
        ("45000000011", ["45000000011"]),  # eleven digits
        ("4600000001", ["4600000001"]),
        ("see email", ["see email"]),
        (f"{PO1}/TBD", ["TBD"]),
        (f"PO {PO1}", [f"PO {PO1}"]),
    ],
)
def test_cell_that_cannot_be_read_is_never_guessed(value, unread):
    got = cell(value)
    assert got.state == "unrecognised"
    assert list(got.unread) == unread
    if "/" in value:
        assert got.refs == (PrPoRef(kind="po", number=PO1),)


def test_cell_refuses_a_float():
    with pytest.raises(TypeError):
        cell(4500000001.0)


# --- One invoice, one PO ----------------------------------------------------------


def test_ace_example_single_invoice():
    lines = [
        po(delivered="4630.40", item="10"),
        po(delivered="4389.60", item="20"),
        po(delivered="4389.60", item="30"),
    ]
    r = one(inv(amount="13428.00"), lines)
    assert (r.gr, r.variance, r.needs_review, r.new_po_needed) == ("Yes", D("-18.40"), False, False)
    assert r.problems == () and r.net_amount == D("13428.00")
    assert r.pos[0].po == PO1 and r.pos[0].gr.within_tolerance is True
    assert any("GR short $18.40 (0.14%) on PO 4500000001" in s for s in r.reasons)


def test_covered_is_yes_with_blank_variance():
    r = one(inv(), [po()])
    assert (r.gr, r.variance, r.needs_review, r.problems) == ("Yes", None, False, ())
    assert r.pos[0].open_gr == D("1000.00") and r.pos[0].taken_by_older == 0


def test_short_by_more_than_tolerance_is_partial_for_review():
    r = one(inv(), [po(delivered="400.00")])
    assert (r.gr, r.variance, r.needs_review) == ("Partial", D("-600.00"), True)


def test_nothing_received_is_no():
    r = one(inv(), [po(delivered="0.00")])
    assert (r.gr, r.variance, r.needs_review) == ("No", D("-1000.00"), False)


def test_no_po_needed_and_no_po_yet():
    na = one(inv(pr_po="N/A"), [po()])
    assert (na.gr, na.variance, na.needs_review, na.problems, na.pos) == (
        "N/A", None, False, (), ()
    )
    none = one(inv(pr_po="No"), [po()])
    assert (none.gr, none.problems, none.pos) == ("No", ("no_po",), ())
    assert none.variance is None


def test_unreadable_cell_is_unclear():
    r = one(inv(pr_po="see email"), [po()])
    assert (r.gr, r.needs_review) == ("Unclear", True)
    assert "unrecognised_pr_po" in r.problems


def test_credit_memo_without_a_cancellation_receipt_is_no_and_takes_no_gr():
    # Was "credit memo -> Unclear" before the cancellation-receipt rule.
    credit = inv("a", amount="-200.00", day=1)
    later = inv("b", amount="1000.00", day=2)
    out = run([credit, later], [po()])
    assert out["a"].gr == "No" and "credit_memo" not in out["a"].problems
    assert out["a"].needs_review is False
    assert out["b"].gr == "Yes"


def test_1320_compares_the_amount_without_gst_and_qst():
    line = po(company="1320", delivered="1000.00")
    invoice = inv(company="1320", amount="1149.75", gst="50.00", qst="99.75", currency="CAD")
    r = one(invoice, [line])
    assert (r.gr, r.variance, r.net_amount) == ("Yes", None, D("1000.00"))
    # 1391 has to cover the tax as well.
    r = one(inv(amount="1149.75", gst="50.00", qst="99.75"), [po(delivered="1000.00")])
    assert (r.gr, r.net_amount) == ("Partial", D("1149.75"))


# --- The PO has to be the right one ----------------------------------------------


def test_po_missing_from_the_exports_is_unclear():
    r = one(inv(pr_po=PO2), [po()])
    assert (r.gr, r.needs_review) == ("Unclear", True)
    assert r.problems == ("po_not_in_exports",)
    assert r.pos[0].gr is None and r.pos[0].open_gr is None


def test_po_of_another_company_is_unclear():
    r = one(inv(), [po(company="1279")])
    assert r.gr == "Unclear" and "other_company" in r.problems and r.pos[0].gr is None


@pytest.mark.parametrize("vendor_id", ["999999", None, ""])
def test_po_of_another_supplier_or_blank_vendor_id_is_unclear(vendor_id):
    r = one(inv(vendor_id=vendor_id), [po()])
    assert r.gr == "Unclear" and "other_supplier" in r.problems


def test_supplier_ids_compare_without_leading_zeros():
    assert one(inv(vendor_id="100200"), [po(supplier_id="0000100200")]).gr == "Yes"


def test_currency_is_checked_only_when_the_po_list_has_it():
    assert one(inv(currency="CAD"), [po()]).gr == "Yes"  # no currency column yet
    assert one(inv(currency="usd"), [po(currency="USD")]).gr == "Yes"
    r = one(inv(currency="CAD"), [po(currency="USD")])
    assert r.gr == "Unclear" and "currency_mismatch" in r.problems


def test_stale_exports_mean_no_gr_call():
    out = run([inv("a"), inv("b", pr_po="N/A"), inv("c", pr_po="No")], [po()], fresh=False)
    assert (out["a"].gr, out["a"].problems, out["a"].pos) == ("Unclear", ("stale_exports",), ())
    assert out["a"].needs_review is True
    assert out["b"].gr == "N/A" and out["c"].gr == "No"


# --- Requisitions ------------------------------------------------------------------


def test_pr_that_became_a_po_is_matched_on_that_po():
    conv = [PrConversion(company="1391", pr=PR1, po=PO1)]
    r = one(inv(pr_po=f"PR {PR1}"), [po()], conversions=conv)
    assert r.gr == "Yes" and r.pr_to_po == ((PR1, PO1),)
    assert any(PR1 in s and PO1 in s for s in r.reasons)


@pytest.mark.parametrize(
    "conv",
    [
        [],
        [PrConversion(company="1391", pr=PR1)],
        [PrConversion(company="1279", pr=PR1, po=PO1)],  # another company's requisition
    ],
)
def test_pr_not_converted_yet_is_no(conv):
    r = one(inv(pr_po=f"Minor PR {PR1}"), [po()], conversions=conv)
    assert (r.gr, r.problems, r.pr_to_po, r.pos) == ("No", ("pr_not_converted",), (), ())


def test_po_together_with_an_unconverted_pr_is_unclear():
    r = one(inv(pr_po=f"{PO1}/PR {PR1}"), [po()])
    assert r.gr == "Unclear" and r.needs_review is True
    assert "pr_not_converted" in r.problems


# --- Several invoices on one PO: oldest first ---------------------------------------


def test_open_gr_goes_to_the_oldest_invoice_first():
    older = inv("old", amount="600.00", day=1)
    newer = inv("new", amount="600.00", day=5)
    out = run([newer, older], [po(delivered="1000.00")])  # input order does not matter
    assert out["old"].gr == "Yes" and out["old"].variance is None
    new = out["new"]
    assert (new.gr, new.variance, new.needs_review) == ("Partial", D("-200.00"), True)
    assert new.pos[0].taken_by_older == D("600.00")
    assert new.pos[0].older_invoices == ("INV-old",)
    assert "older_invoice_first" in new.problems  # alone, the GR would have covered it


def test_each_invoice_gets_its_own_tolerance():
    # Two invoices of 1,000.00 on GR of 1,990.00. The first takes its full
    # 1,000.00; the second has 990.00 left: 10.00 short is over its 5.00.
    out = run([inv("a", day=1), inv("b", day=2)], [po(delivered="1990.00")])
    assert (out["a"].gr, out["a"].variance) == ("Yes", None)
    assert (out["b"].gr, out["b"].variance) == ("Partial", D("-10.00"))
    out = run([inv("a", day=1), inv("b", day=2)], [po(delivered="1995.00")])
    assert (out["a"].gr, out["b"].gr, out["b"].variance) == ("Yes", "Yes", D("-5.00"))


def test_a_yes_within_tolerance_uses_up_the_open_gr():
    # Ace: 13,409.60 open; the first invoice is Yes with (18.40) and leaves nothing.
    out = run([inv("a", amount="13428.00", day=1), inv("b", amount="100.00", day=2)],
              [po(delivered="13409.60", to_invoice="50000.00")])
    assert out["a"].gr == "Yes"
    assert (out["b"].gr, out["b"].variance) == ("No", D("-100.00"))
    assert out["b"].needs_review is True and "older_invoice_first" in out["b"].problems


def test_an_older_partial_invoice_keeps_the_gr_from_younger_ones():
    out = run([inv("big", amount="5000.00", day=1), inv("small", amount="300.00", day=2)],
              [po(delivered="400.00", to_invoice="9000.00")])
    assert out["big"].gr == "Partial"
    small = out["small"]
    assert small.gr == "No" and small.needs_review is True
    assert small.pos[0].taken_by_older == D("400.00")


def test_order_falls_back_to_date_received_then_invoice_number_and_undated_goes_last():
    same_day = [
        inv("x", amount="700.00", invoice_number="B-2", date_received=date(2026, 11, 9)),
        inv("y", amount="700.00", invoice_number="B-1", date_received=date(2026, 11, 3)),
    ]
    # Same invoice date: the order decides who the open GR is offered to, but
    # with not enough for both the code gives nobody a Yes (see the tie tests).
    out = run(same_day, [po()])
    assert (out["y"].gr, out["x"].gr) == ("Unclear", "Unclear")
    assert (out["y"].pos[0].gr.gr, out["x"].pos[0].gr.gr) == ("Yes", "Partial")
    assert "order_unknown" in out["y"].problems and "order_unknown" in out["x"].problems
    by_number = [inv("x", amount="700.00", invoice_number="B-2"),
                 inv("y", amount="700.00", invoice_number="B-1")]
    out = run(by_number, [po()])
    assert (out["y"].pos[0].gr.gr, out["x"].pos[0].gr.gr) == ("Yes", "Partial")
    undated = [inv("x", amount="700.00", invoice_date=None), inv("y", amount="700.00", day=20)]
    out = run(undated, [po()])
    assert (out["y"].gr, out["x"].gr) == ("Unclear", "Unclear")
    assert (out["y"].pos[0].gr.gr, out["x"].pos[0].gr.gr) == ("Yes", "Partial")
    assert out["y"].pos[0].taken_by_older == 0 and out["x"].pos[0].taken_by_older == D("700.00")


def test_invoices_on_different_pos_do_not_share():
    out = run([inv("a", pr_po=PO1, day=1), inv("b", pr_po=PO2, day=2)], [po(PO1), po(PO2)])
    assert out["a"].gr == "Yes" and out["b"].gr == "Yes"


# --- Funds left on the PO ------------------------------------------------------------


def test_po_without_funds_for_the_full_invoice_needs_a_new_po():
    r = one(inv(amount="1000.00"), [po(delivered="300.00", to_invoice="300.00")])
    assert (r.gr, r.new_po_needed, r.needs_review) == ("Partial", True, True)
    assert "new_po_needed" in r.problems and r.pos[0].funds_left == D("300.00")
    assert any("new PO" in s for s in r.reasons)


def test_funds_short_within_tolerance_is_not_flagged():
    r = one(inv(amount="1000.00"), [po(delivered="995.00", to_invoice="995.00")])
    assert (r.gr, r.new_po_needed) == ("Yes", False)
    r = one(inv(amount="1000.00"), [po(delivered="994.99", to_invoice="994.99")])
    assert (r.gr, r.new_po_needed) == ("Partial", True)


def test_funds_are_used_by_older_invoices_first():
    out = run([inv("a", amount="800.00", day=1), inv("b", amount="800.00", day=2)],
              [po(delivered="1600.00", to_invoice="1000.00")])
    assert out["a"].new_po_needed is False
    assert out["b"].new_po_needed is True and out["b"].pos[0].funds_left == D("200.00")
    # GR alone would say Yes, but a PO without funds can never give a Yes.
    assert out["b"].gr == "Unclear" and out["b"].needs_review is True


def test_unknown_funds_are_not_flagged():
    r = one(inv(), [po(to_invoice=None)])
    assert (r.gr, r.new_po_needed, r.pos[0].funds_left) == ("Yes", False, None)


# --- One invoice on several POs -------------------------------------------------------


def test_several_pos_without_amounts_per_po_is_unclear_whatever_the_gr():
    r = one(inv(pr_po=f"{PO1}/{PO2}"), [po(PO1, delivered="9000.00"), po(PO2, delivered="9000.00")])
    assert (r.gr, r.variance, r.needs_review) == ("Unclear", None, True)
    assert "split_unknown" in r.problems
    assert [(p.po, p.amount, p.gr, p.open_gr) for p in r.pos] == [
        (PO1, None, None, D("9000.00")), (PO2, None, None, D("9000.00")),
    ]


def test_unknown_split_holds_back_gr_from_younger_invoices_on_those_pos():
    multi = inv("m", amount="1000.00", pr_po=f"{PO1}, {PO2}", day=1)
    later = inv("b", amount="500.00", pr_po=PO1, day=2)
    out = run([multi, later], [po(PO1, delivered="1200.00"), po(PO2, delivered="1200.00")])
    b = out["b"]
    assert (b.gr, b.needs_review) == ("Partial", True)
    assert b.pos[0].taken_by_older == D("1000.00") and b.pos[0].older_invoices == ("INV-m",)


def test_known_split_is_checked_po_by_po():
    split = ((PO1, "600.00"), (PO2, "400.00"))
    both = [po(PO1, delivered="600.00"), po(PO2, delivered="400.00")]
    r = one(inv(pr_po=f"{PO1}/{PO2}", split=split), both)
    assert (r.gr, r.variance, r.needs_review) == ("Yes", None, False)
    assert [(p.po, p.amount, p.gr.gr) for p in r.pos] == [(PO1, D("600.00"), "Yes"),
                                                         (PO2, D("400.00"), "Yes")]
    r = one(inv(pr_po=f"{PO1}/{PO2}", split=split), [po(PO1, delivered="600.00"),
                                                     po(PO2, delivered="100.00")])
    assert (r.gr, r.variance, r.needs_review) == ("Partial", D("-300.00"), True)
    r = one(inv(pr_po=f"{PO1}/{PO2}", split=split), [po(PO1, delivered="0.00"),
                                                     po(PO2, delivered="0.00")])
    assert (r.gr, r.variance) == ("No", D("-1000.00"))
    # Tolerance applies to each PO's part: 2.00 short on 400.00 is exactly 0.5%.
    r = one(inv(pr_po=f"{PO1}/{PO2}", split=split), [po(PO1, delivered="600.00"),
                                                     po(PO2, delivered="398.00")])
    assert (r.gr, r.variance) == ("Yes", D("-2.00"))


@pytest.mark.parametrize(
    "split",
    [
        ((PO1, "600.00"), (PO2, "300.00")),  # adds up to 900.00
        ((PO1, "1000.00"),),  # leaves out a PO
        ((PO1, "600.00"), (PO3, "400.00")),  # names a PO that is not in the cell
        ((PO1, "500.00"), (PO1, "500.00")),  # the same PO twice
    ],
)
def test_split_that_does_not_fit_is_not_used(split):
    lines = [po(PO1, delivered="9000.00"), po(PO2, delivered="9000.00"),
             po(PO3, delivered="9000.00")]
    r = one(inv(pr_po=f"{PO1}/{PO2}", split=split), lines)
    assert r.gr == "Unclear" and "split_does_not_add_up" in r.problems


# --- Whole run -----------------------------------------------------------------------


def test_every_invoice_gets_a_result_and_keys_must_be_unique():
    out = run([inv("a"), inv("b", pr_po="N/A")], [po()])
    assert set(out) == {"a", "b"}
    with pytest.raises(ValueError):
        run([inv("a"), inv("a")], [po()])


def test_unknown_company_is_refused():
    with pytest.raises((KeyError, ValueError)):
        run([inv(company="9999")], [po()])


def test_cell_edge_cases():
    assert cell(f"{PO1}/").unread == ("",)  # an empty part is not read as nothing
    assert cell(f"MINOR pr{PR1}").refs == (PrPoRef(kind="minor_pr", number=PR1),)
    with pytest.raises(TypeError):
        cell(True)


def test_three_invoices_on_one_po():
    out = run([inv("c", amount="300.00", day=3), inv("a", amount="400.00", day=1),
               inv("b", amount="400.00", day=2)], [po(delivered="1000.00")])
    assert (out["a"].gr, out["b"].gr) == ("Yes", "Yes")
    c = out["c"]
    assert (c.gr, c.variance) == ("Partial", D("-100.00"))
    assert c.pos[0].taken_by_older == D("800.00")
    assert c.pos[0].older_invoices == ("INV-a", "INV-b")
    assert "older_invoice_first" in c.problems


def test_over_invoiced_po_shared_by_two_invoices_is_no_for_both():
    out = run([inv("a", amount="100.00", day=1), inv("b", amount="100.00", day=2)],
              [po(delivered="500.00", invoiced="700.00")])
    for key in ("a", "b"):
        r = out[key]
        # Still No, but flagged: usually a manual adjustment (Arko, Nov 14, 2026).
        assert (r.gr, r.variance, r.needs_review) == ("No", D("-100.00"), True)
        assert any("$200.00 beyond what was delivered" in s for s in r.reasons)
        assert r.pos[0].taken_by_older == 0 and r.pos[0].older_invoices == ()
        assert "older_invoice_first" not in r.problems


def test_known_split_competes_with_an_older_single_po_invoice():
    older = inv("o", amount="500.00", pr_po=PO1, day=1)
    multi = inv("m", amount="1000.00", pr_po=f"{PO1}/{PO2}", day=2,
                split=((PO1, "600.00"), (PO2, "400.00")))
    out = run([multi, older], [po(PO1, delivered="1000.00"), po(PO2, delivered="400.00")])
    assert out["o"].gr == "Yes"
    m = out["m"]
    assert (m.gr, m.variance) == ("Partial", D("-100.00"))
    assert [(p.po, p.gr.gr, p.taken_by_older) for p in m.pos] == [
        (PO1, "Partial", D("500.00")), (PO2, "Yes", D("0")),
    ]


def test_invoice_with_a_po_problem_still_holds_back_the_gr():
    older = inv("o", amount="800.00", day=1, vendor_id="999999")
    newer = inv("n", amount="800.00", day=2)
    out = run([older, newer], [po(delivered="1000.00")])
    assert out["o"].gr == "Unclear" and "other_supplier" in out["o"].problems
    assert out["n"].gr == "Partial" and out["n"].pos[0].taken_by_older == D("800.00")


def test_unreadable_cell_with_a_po_still_holds_back_the_gr():
    out = run([inv("o", amount="800.00", day=1, pr_po=f"{PO1}/TBD"),
               inv("n", amount="800.00", day=2)], [po(delivered="1000.00")])
    assert out["o"].gr == "Unclear" and out["o"].pos[0].amount is None
    assert out["n"].gr == "Partial"


def test_credit_memo_is_not_listed_as_an_older_invoice():
    out = run([inv("c", amount="-50.00", day=1), inv("b", amount="100.00", day=2)],
              [po(delivered="1000.00")])
    assert out["b"].gr == "Yes" and out["b"].pos[0].older_invoices == ()


def test_pr_that_became_a_po_already_in_the_cell_counts_once():
    conv = [PrConversion(company="1391", pr=PR1, po=PO1)]
    r = one(inv(pr_po=f"{PO1}/PR {PR1}"), [po()], conversions=conv)
    assert r.gr == "Yes" and [p.po for p in r.pos] == [PO1] and r.pr_to_po == ((PR1, PO1),)


def test_input_order_never_changes_the_answer():
    invoices = [inv("a", amount="400.00", day=1), inv("b", amount="400.00"),
                inv("c", amount="400.00", invoice_date=None), inv("d", amount="-10.00", day=1)]
    lines = [po(delivered="1000.00", to_invoice="900.00")]
    first = run(invoices, lines)
    for order in permutations(invoices):
        assert run(list(order), lines) == first


def test_a_yes_only_ever_comes_with_enough_open_gr():
    """Sweep: whatever the mix, an invoice called Yes is covered within its tolerance
    by what is left of the PO's open GR after every older invoice took its amount."""
    amounts = ["1.00", "250.00", "999.99", "1000.00", "5000.00", "13428.00"]
    for delivered in ["0.00", "995.00", "1000.00", "6000.00", "13409.60", "20000.00"]:
        for first in amounts:
            for second in amounts:
                out = run([inv("a", amount=first, day=1), inv("b", amount=second, day=2)],
                          [po(delivered=delivered, to_invoice="99999.00")])
                left = D(delivered)
                for key, amount in (("a", D(first)), ("b", D(second))):
                    allowed = min(amount * D("0.005"), D("25.00"))
                    if out[key].gr == "Yes":
                        assert left > 0 and amount - left <= allowed, (delivered, first, second)
                    left -= min(amount, max(left, D(0)))


# --- Found by the independent review (November 14, 2026) ------------------------------


def test_the_cap_belongs_to_the_invoice_not_to_each_po():
    # 6,000.00 over two POs, each 15.00 short: 30.00 in all, over the 25.00 cap.
    split = ((PO1, "3000.00"), (PO2, "3000.00"))
    lines = [po(PO1, delivered="2985.00", to_invoice="9000.00"),
             po(PO2, delivered="2985.00", to_invoice="9000.00")]
    r = one(inv(amount="6000.00", pr_po=f"{PO1}/{PO2}", split=split), lines)
    assert (r.gr, r.variance, r.needs_review) == ("Partial", D("-30.00"), True)
    assert any("short $30.00" in s for s in r.reasons)
    # 12.50 short on each is exactly the cap: still Yes.
    lines = [po(PO1, delivered="2987.50", to_invoice="9000.00"),
             po(PO2, delivered="2987.50", to_invoice="9000.00")]
    r = one(inv(amount="6000.00", pr_po=f"{PO1}/{PO2}", split=split), lines)
    assert (r.gr, r.variance) == ("Yes", D("-25.00"))


def test_the_percent_limit_also_belongs_to_the_invoice():
    # 1,000.00 over two POs: 0.5% is 5.00 for the invoice; 2.50 + 2.51 is over.
    split = ((PO1, "500.00"), (PO2, "500.00"))
    lines = [po(PO1, delivered="497.50"), po(PO2, delivered="497.50")]
    assert one(inv(pr_po=f"{PO1}/{PO2}", split=split), lines).gr == "Yes"
    lines = [po(PO1, delivered="497.50"), po(PO2, delivered="497.49")]
    r = one(inv(pr_po=f"{PO1}/{PO2}", split=split), lines)
    assert r.gr == "Partial" and r.needs_review is True


def test_invoice_without_a_currency_is_unclear_when_the_po_has_one():
    r = one(inv(currency=None), [po(currency="USD")])
    assert r.gr == "Unclear" and "currency_mismatch" in r.problems


@pytest.mark.parametrize(
    "status", ["Hold", "Awaiting Aproval", "hold", "Awaiting Approval", "Deleted", "Closed"]
)
def test_po_whose_status_is_not_an_approved_one_is_unclear(status):
    r = one(inv(), [po(status=status)])
    assert (r.gr, r.needs_review) == ("Unclear", True)
    assert "po_not_approved" in r.problems and r.pos[0].gr is None


@pytest.mark.parametrize(
    "status", ["Approved", " approved ", "Without release strategy", ""]
)
def test_other_po_statuses_are_matched(status):
    assert one(inv(), [po(status=status)]).gr == "Yes"


def test_requisition_converted_only_in_part_is_unclear():
    conv = [PrConversion(company="1391", pr=PR1, po=PO1), PrConversion(company="1391", pr=PR1)]
    r = one(inv(pr_po=f"PR {PR1}"), [po()], conversions=conv)
    assert r.gr == "Unclear" and "pr_not_converted" in r.problems


def test_positive_part_of_a_credit_memo_still_holds_gr_back():
    credit = inv("c", amount="-100.00", pr_po=f"{PO1}/{PO2}", day=1,
                 split=((PO1, "800.00"), (PO2, "-900.00")))
    later = inv("b", amount="1000.00", day=2)
    out = run([credit, later], [po(PO1), po(PO2)])
    assert out["c"].gr == "Unclear"
    assert (out["b"].gr, out["b"].pos[0].taken_by_older) == ("Partial", D("800.00"))


def test_funds_left_uses_ordered_minus_invoiced_when_it_is_lower():
    line = po(delivered="1000.00", invoiced="0.00", to_invoice="5000.00", net_value="400.00")
    r = one(inv(), [line])
    assert r.new_po_needed is True and r.pos[0].funds_left == D("400.00")
    assert r.gr == "Unclear"


def test_open_gr_uses_the_lower_of_sap_s_two_views():
    # Delivered - Invoiced says 1,000.00 is open; SAP says nothing is left to invoice.
    r = one(inv(), [po(delivered="1000.00", to_invoice="0.00", to_deliver="0.00")])
    assert r.gr == "No"


def test_freshness_must_be_stated():
    with pytest.raises(TypeError):
        match_invoices([inv()], summarize_pos([po()]), (), COMPANIES, RULES, gr_lines=(),
                       recorded_credits=())


def test_goods_receipt_lines_must_be_given():
    with pytest.raises(TypeError):
        match_invoices([inv()], summarize_pos([po()]), (), COMPANIES, RULES, exports_fresh=True,
                       recorded_credits=())


def test_recorded_credit_memos_must_be_given():
    with pytest.raises(TypeError):
        match_invoices([inv()], summarize_pos([po()]), (), COMPANIES, RULES, exports_fresh=True,
                       gr_lines=())


def test_summary_filed_under_another_po_number_is_refused():
    wrong = {PO1: summarize_pos([po(PO2)])[PO2]}
    with pytest.raises(ValueError):
        match_invoices([inv()], wrong, (), COMPANIES, RULES, exports_fresh=True, gr_lines=(),
                       recorded_credits=())


# --- Found on the sandbox data (November 14, 2026) -------------------------------------


def test_same_date_invoices_that_cannot_all_be_covered_get_no_yes():
    # Three invoices of one day on one PO; the goods receipt is one cent off
    # the third. Oldest first cannot rank them, so nobody gets a Yes.
    same = [inv("a", amount="455.00"), inv("b", amount="2765.00"), inv("c", amount="2502.51")]
    out = run(same, [po(delivered="2502.50", to_invoice="9000.00")])
    assert [out[k].gr for k in "abc"] == ["Unclear", "Unclear", "Unclear"]
    assert [out[k].pos[0].gr.gr for k in "abc"] == ["Yes", "Partial", "No"]
    for k in "abc":
        assert out[k].needs_review is True and "order_unknown" in out[k].problems
        assert any("same date" in s for s in out[k].reasons)
        assert out[k].pos[0].exact_gr_match is False


# --- Same date, and one invoice is for exactly the open GR (Decisions 16) ---------------


def test_the_same_date_invoice_that_equals_the_open_gr_gets_the_yes():
    # Three invoices of one day on one PO; the goods receipt equals the third
    # to the cent. In any input order the third gets the Yes; the others wait.
    same = [inv("a", amount="455.00"), inv("b", amount="2765.00"), inv("c", amount="2502.50")]
    for order in permutations(same):
        out = run(list(order), [po(delivered="2502.50", to_invoice="9000.00")])
        c = out["c"]
        assert (c.gr, c.variance, c.needs_review) == ("Yes", None, False)
        assert c.pos[0].exact_gr_match is True and "order_unknown" not in c.problems
        assert any("exactly" in s for s in c.reasons)
        for k in "ab":  # nothing is left for them: a plain No (Arko, Nov 14, 2026)
            assert (out[k].gr, out[k].needs_review) == ("No", False)
            assert out[k].variance == -out[k].net_amount
            assert "order_unknown" not in out[k].problems
            assert out[k].pos[0].exact_gr_match is False
            assert any("INV-c" in s and "exactly" in s for s in out[k].reasons)
            # INV-c is of the same date: it must not be called an older invoice.
            assert "older_invoice_first" not in out[k].problems
            assert not any("older invoice" in s for s in out[k].reasons)


def test_exact_amount_also_wins_when_the_usual_order_gives_nobody_a_yes():
    same = [inv("a", amount="500.00"), inv("b", amount="400.00"), inv("c", amount="300.00")]
    out = run(same, [po(delivered="300.00")])
    assert [out[k].gr for k in "abc"] == ["No", "No", "Yes"]


def test_exact_amount_on_one_po_does_not_break_the_next_po():
    # Found on the sandbox: after the exact-amount rule fired on one PO, the
    # next PO in the run crashed.
    same = [inv("a", amount="500.00"), inv("b", amount="400.00"), inv("c", amount="300.00")]
    other = inv("d", amount="100.00", pr_po=PO2)
    out = run([*same, other], [po(delivered="300.00"), po(PO2, delivered="100.00")])
    assert [out[k].gr for k in "abcd"] == ["No", "No", "Yes", "Yes"]


def test_exact_amount_is_measured_after_older_invoices_took_theirs():
    invoices = [inv("old", amount="700.00", day=1), inv("a", amount="200.00", day=5),
                inv("c", amount="300.00", day=5), inv("late", amount="50.00", day=9)]
    out = run(invoices, [po(delivered="1000.00")])
    assert [out[k].gr for k in ("old", "a", "c")] == ["Yes", "No", "Yes"]
    assert out["c"].pos[0].taken_by_older == D("700.00")
    late = out["late"]  # nothing is left for a younger invoice
    assert (late.gr, late.needs_review) == ("No", True)
    assert late.pos[0].taken_by_older == D("1000.00")


def test_two_same_date_invoices_that_both_equal_the_open_gr_get_no_yes():
    same = [inv("a", amount="300.00"), inv("b", amount="300.00"), inv("c", amount="100.00")]
    out = run(same, [po(delivered="300.00")])
    assert [out[k].gr for k in "abc"] == ["Unclear", "Unclear", "Unclear"]
    assert not any(out[k].pos[0].exact_gr_match for k in "abc")


def test_exact_amount_changes_nothing_when_the_usual_order_serves_everyone():
    # 5.00 and 1,000.00 on 1,000.00 open: the second is 5.00 short, within its
    # tolerance. Both are Yes today and must stay Yes.
    out = run([inv("a", amount="5.00"), inv("c", amount="1000.00")], [po(delivered="1000.00")])
    assert [out[k].gr for k in "ac"] == ["Yes", "Yes"]
    assert not any(out[k].pos[0].exact_gr_match for k in "ac")
    # A credit memo of the same day takes nothing and is no rival.
    out = run([inv("a", amount="-50.00"), inv("c", amount="300.00")], [po(delivered="300.00")])
    assert (out["a"].gr, out["c"].gr) == ("No", "Yes")  # no cancellation receipt: No


def test_exact_amount_does_not_count_across_different_dates():
    # The older invoice comes first whatever the amounts: Decisions 13.
    out = run([inv("a", amount="455.00", day=1), inv("c", amount="300.00", day=2)],
              [po(delivered="300.00")])
    assert (out["a"].gr, out["c"].gr) == ("Partial", "No")
    assert out["c"].pos[0].exact_gr_match is False


@pytest.mark.parametrize(
    "rival",
    [
        {"pr_po": f"{PO1}/TBD"},  # unreadable cell that names the PO
        {"pr_po": f"{PO1}/{PO2}"},  # several POs, no amounts: its part may be the 300.00
        {"vendor_id": "999"},  # another supplier
        {"currency": None},  # no currency against a PO that has one
        {"invoice_date": None},  # no date: it may be the older one
    ],
)
def test_exact_amount_needs_every_same_date_rival_to_be_clean(rival):
    lines = [po(PO1, delivered="300.00", currency="USD"), po(PO2, currency="USD")]
    for clean, other in (("a", "b"), ("b", "a")):
        out = run([inv(clean, amount="300.00"), inv(other, amount="455.00", **rival)], lines)
        assert out[clean].gr in ("Unclear", "No"), (clean, rival)
        assert out[clean].needs_review is True
        assert out[other].gr == "Unclear"


def test_an_undated_rival_still_ties_the_exact_invoice():
    invoices = [inv("b", amount="400.00"), inv("c", amount="300.00"),
                inv("u", amount="455.00", invoice_date=None)]
    out = run(invoices, [po(delivered="300.00")])
    assert [out[k].gr for k in "bcu"] == ["Unclear", "Unclear", "Unclear"]
    assert "order_unknown" in out["c"].problems


def test_exact_amount_on_a_po_without_funds_is_still_no_yes():
    same = [inv("a", amount="455.00"), inv("c", amount="300.00")]
    out = run(same, [po(delivered="300.00", to_invoice="100.00")])
    assert (out["c"].gr, out["c"].new_po_needed) == ("Unclear", True)


def test_exact_amount_means_the_whole_invoice_not_its_part_on_one_po():
    split = ((PO1, "300.00"), (PO2, "200.00"))
    invoices = [inv("a", amount="455.00"),
                inv("c", amount="500.00", pr_po=f"{PO1}/{PO2}", split=split)]
    out = run(invoices, [po(PO1, delivered="300.00"), po(PO2, delivered="200.00")])
    assert out["c"].gr != "Yes" and out["c"].needs_review is True
    assert not any(m.exact_gr_match for k in "ac" for m in out[k].pos)


@pytest.mark.parametrize(
    "older",
    [
        {"pr_po": f"{PO1}/{PO2}"},  # several POs, no amounts: it may take less than 300.00
        {"pr_po": f"{PO1}/TBD"},
        {"vendor_id": "999"},
        {"amount": "-50.00", "pr_po": f"{PO1}/{PO2}",
         "split": ((PO1, "300.00"), (PO2, "-350.00"))},  # a credit memo's positive part
    ],
)
def test_exact_amount_needs_every_older_invoice_on_the_po_to_be_clean(older):
    # 400.00 open. If the older invoice really takes 300.00, 100.00 is open
    # and "a" is exact; if it takes 150.00, "b" is. Not known: nobody gets a Yes.
    invoices = [inv("old", **({"amount": "300.00"} | older)),
                inv("a", amount="100.00", day=2), inv("b", amount="250.00", day=2)]
    out = run(invoices, [po(PO1, delivered="400.00"), po(PO2)])
    assert out["a"].gr != "Yes" and out["b"].gr != "Yes"
    assert out["a"].needs_review is True and out["b"].needs_review is True
    assert not any(m.exact_gr_match for k in "ab" for m in out[k].pos)


@pytest.mark.parametrize(
    ("amounts", "open_gr", "older"),
    [
        (("1000.00", "600.00", "400.00"), "1000.00", None),  # the rivals add up to it too
        (("300.00", "300.01"), "300.00", None),  # a rival is one cent off: within tolerance
        (("300.00", "299.00"), "300.00", None),  # ... or just under it
        (("300.00", "500.00"), "500.00", "200.00"),  # a rival equals the PO's whole open GR
    ],
)
def test_exact_amount_gives_no_yes_when_something_else_explains_the_gr_as_well(
    amounts, open_gr, older
):
    invoices = [inv(f"k{i}", amount=a, day=5) for i, a in enumerate(amounts)]
    if older:
        invoices.append(inv("old", amount=older, day=1))
    for order in permutations(invoices):
        out = run(list(order), [po(delivered=open_gr)])
        same_date = [out[i.key] for i in invoices if i.key != "old"]
        assert all(r.gr == "Unclear" and r.needs_review for r in same_date)
        assert not any(r.pos[0].exact_gr_match for r in same_date)


@pytest.mark.parametrize("amount", ["0.00", "-50.00"])
@pytest.mark.parametrize("day", [1, 2])
def test_an_invoice_of_no_amount_with_an_unknown_split_also_blocks_the_exact_rule(amount, day):
    # Its part on this PO may be positive: what is open for the others is not known.
    invoices = [inv("z", amount=amount, pr_po=f"{PO1}/{PO2}", day=day),
                inv("d", amount="100.00", day=2), inv("f", amount="1000.00", day=2)]
    out = run(invoices, [po(PO1, delivered="100.00"), po(PO2)])
    assert out["d"].gr != "Yes" and out["f"].gr != "Yes"
    assert not any(m.exact_gr_match for k in "df" for m in out[k].pos)


def test_exact_amount_is_looked_for_in_each_date_group_of_a_po():
    invoices = [inv("a", amount="455.00", day=1), inv("c", amount="300.00", day=1),
                inv("d", amount="80.00", day=4), inv("e", amount="70.00", day=4)]
    out = run(invoices, [po(delivered="300.00")])
    assert [out[k].gr for k in "ac"] == ["No", "Yes"]
    assert [out[k].gr for k in "de"] == ["No", "No"]  # nothing is left for the later date


def test_an_exact_invoice_that_ends_up_without_a_yes_is_described_truthfully():
    invoices = [inv("b", amount="400.00"), inv("c", amount="300.00"),
                inv("u", amount="455.00", invoice_date=None)]
    out = run(invoices, [po(delivered="300.00")])
    assert out["c"].gr == "Unclear" and out["c"].pos[0].exact_gr_match is True
    for k in "bc":
        assert not any("taken to be" in s or "goes to this" in s for s in out[k].reasons)
        assert any("offered" in s for s in out[k].reasons)


def test_the_exact_amount_rule_can_be_switched_off_in_the_rule_file():
    sharing = RULES.sharing.model_copy(update={"same_date_exact_amount": False})
    rules = RULES.model_copy(update={"sharing": sharing})
    same = [inv("a", amount="455.00"), inv("b", amount="2765.00"), inv("c", amount="2502.50")]
    lines = summarize_pos([po(delivered="2502.50", to_invoice="9000.00")])
    out = match_invoices(same, lines, (), COMPANIES, rules, exports_fresh=True, gr_lines=(),
                         recorded_credits=())
    assert [out[k].gr for k in "abc"] == ["Unclear", "Unclear", "Unclear"]


def test_same_date_invoices_that_are_all_covered_are_yes():
    same = [inv("a", amount="455.00"), inv("b", amount="2502.50")]
    out = run(same, [po(delivered="2957.50", to_invoice="9000.00")])
    assert [out[k].gr for k in "ab"] == ["Yes", "Yes"]


def test_a_tie_among_younger_invoices_does_not_touch_an_older_yes():
    invoices = [inv("old", amount="600.00", day=1), inv("x", amount="300.00", day=5),
                inv("y", amount="300.00", day=5)]
    out = run(invoices, [po(delivered="1000.00")])
    assert out["old"].gr == "Yes"
    assert [out[k].gr for k in "xy"] == ["Unclear", "Unclear"]


def test_same_date_invoices_with_nothing_open_stay_no():
    out = run([inv("a", amount="455.00"), inv("b", amount="300.00")], [po(delivered="0.00")])
    assert [out[k].gr for k in "ab"] == ["No", "No"]


def test_credit_memo_is_never_flagged_for_a_new_po():
    r = one(inv(amount="-250.00"), [po(delivered="0.00", to_invoice="0.00")])
    assert (r.gr, r.new_po_needed) == ("No", False)  # no cancellation receipt
    assert "new_po_needed" not in r.problems
    r = one(inv(amount="-250.00"), [po(delivered="-250.00", to_invoice="0.00", currency="USD")],
            gr_lines=[gl("-250.00")])
    assert (r.gr, r.new_po_needed) == ("Yes", False)
    assert "new_po_needed" not in r.problems


def test_a_leftover_within_the_tolerance_is_no_not_partial():
    # One cent open on the PO: not a goods receipt for a 1,089.85 invoice.
    r = one(inv(amount="1089.85"), [po(delivered="0.01")])
    assert (r.gr, r.variance, r.needs_review) == ("No", D("-1089.84"), False)
    # 5.45 is the tolerance of 1,089.85 (0.5%): at it No, one cent above Partial.
    assert one(inv(amount="1089.85"), [po(delivered="5.44")]).gr == "No"
    assert one(inv(amount="1089.85"), [po(delivered="5.45")]).gr == "Partial"


def test_funds_may_be_short_by_the_tolerance_once_per_invoice_not_per_po():
    split = ((PO1, "3000.00"), (PO2, "3000.00"))
    lines = [po(PO1, delivered="3000.00", to_invoice="2985.00"),
             po(PO2, delivered="3000.00", to_invoice="2985.00")]
    r = one(inv(amount="6000.00", pr_po=f"{PO1}/{PO2}", split=split), lines)
    assert (r.gr, r.new_po_needed, r.needs_review) == ("Unclear", True, True)
    assert "new_po_needed" in r.problems
    lines = [po(PO1, delivered="3000.00", to_invoice="2987.50"),
             po(PO2, delivered="3000.00", to_invoice="2987.50")]
    r = one(inv(amount="6000.00", pr_po=f"{PO1}/{PO2}", split=split), lines)
    assert (r.gr, r.new_po_needed) == ("Yes", False)


@pytest.mark.parametrize(
    "rival",
    [
        {"pr_po": f"{PO1}/TBD"},  # unreadable cell that names the PO
        {"pr_po": f"{PO1}/{PO2}"},  # several POs, no amounts
        {"vendor_id": "999"},  # another supplier
        {"currency": None},  # no currency against a PO that has one
        {"pr_po": f"{PO1}/TBD", "invoice_date": None},
    ],
)
def test_a_same_date_rival_without_a_gr_call_still_makes_it_a_tie(rival):
    # Whichever of the two sorts first, the clean invoice gets no Yes.
    lines = [po(PO1, currency="USD"), po(PO2, currency="USD")]
    for clean, other in (("a", "b"), ("b", "a")):
        out = run([inv(clean), inv(other, **rival)], lines)
        assert out[clean].gr in ("Unclear", "No"), (clean, rival)
        assert out[clean].needs_review is True
        assert out[other].gr == "Unclear"


def test_a_same_date_rival_that_got_its_full_share_is_no_tie():
    # The unknown-split invoice sorts first and holds back its 400.00; the
    # 1,000.00 open still covers the clean 600.00 invoice.
    lines = [po(PO1), po(PO2)]
    out = run([inv("a", amount="400.00", pr_po=f"{PO1}/{PO2}"), inv("b", amount="600.00")], lines)
    assert out["b"].gr == "Yes" and "order_unknown" not in out["b"].problems


# --- Credit memos need a cancellation goods receipt (Arko, November 14, 2026) -----------
#
# A credit memo (amount to cover below zero) is Yes only when a 102 line of a
# negative amount on its PO fits the credit, and the PO list still shows that
# much delivered below invoiced. No cancellation receipt is No.


def cpo(delivered="9750.00", invoiced="10000.00", **over):
    """A PO in USD delivered 250.00 below invoiced: a cancellation of 250.00 is still open."""
    over = {"to_invoice": None, "currency": "USD"} | over
    return po(delivered=delivered, invoiced=invoiced, **over)


def credit(key="c", amount="-250.00", **over):
    return inv(key, amount=amount, **over)


def test_credit_memo_with_no_cancellation_receipt_is_no():
    r = one(credit(), [cpo()], gr_lines=[gl("500.00", movement_type="101")])
    assert (r.gr, r.variance, r.needs_review, r.problems) == ("No", None, False, ())
    assert any("no cancellation goods receipt" in s and "$250.00" in s and PO1 in s
               for s in r.reasons)


def test_credit_memo_whose_cancellation_receipts_do_not_fit_is_no_and_says_how_many():
    r = one(credit(), [cpo()], gr_lines=[gl("-100.00")])
    assert (r.gr, r.needs_review, r.problems) == ("No", False, ())
    assert any("1 cancellation receipt" in s and "$250.00" in s for s in r.reasons)
    r = one(credit(), [cpo()], gr_lines=[gl("-100.00"), gl("-90.00", day=3), gl("-7.00", day=4)])
    assert r.gr == "No"
    assert any("3 cancellation receipts" in s for s in r.reasons)


def test_credit_memo_with_a_fitting_cancellation_receipt_that_is_open_is_yes():
    r = one(credit(), [cpo()], gr_lines=[gl("-250.00", day=2)])
    assert (r.gr, r.variance, r.needs_review, r.problems, r.new_po_needed) == (
        "Yes", None, False, (), False
    )
    assert any("2026-11-02" in s and "$250.00" in s for s in r.reasons)
    assert r.pos[0].gr is not None and r.pos[0].gr.gr == "Yes"


@pytest.mark.parametrize(("delivered", "invoiced"), [("10000.00", "10000.00"),
                                                     ("10100.00", "10000.00")])
def test_fitting_receipt_but_nothing_delivered_below_invoiced_is_unclear(delivered, invoiced):
    r = one(credit(), [cpo(delivered=delivered, invoiced=invoiced)], gr_lines=[gl("-250.00")])
    assert (r.gr, r.variance, r.needs_review) == ("Unclear", None, True)
    assert "credit_memo" in r.problems
    assert any("$250.00" in s and "2026-11-02" in s and "person" in s for s in r.reasons)


def test_open_cancellation_takes_the_higher_of_sap_s_two_views():
    # Delivered - Invoiced says 250.00 below; to invoice - to deliver says 0.00.
    line = cpo(to_invoice="100.00", to_deliver="100.00")
    assert summarize_pos([line])[PO1].open_cancellation == D("0")
    assert one(credit(), [line], gr_lines=[gl("-250.00")]).gr == "Unclear"
    line = cpo(to_invoice="0.00", to_deliver="250.00")
    assert summarize_pos([line])[PO1].open_cancellation == D("250.00")
    assert one(credit(), [line], gr_lines=[gl("-250.00")]).gr == "Yes"


FIVE = ["-300.00", "-200.00", "-150.00", "-100.00", "-67.23"]  # 817.23 in all


def test_several_cancellation_lines_of_one_day_fit_together():
    lines = [cpo(delivered="9182.77")]  # 817.23 below invoiced
    r = one(credit(amount="-815.98"), lines, gr_lines=[gl(a, day=7) for a in FIVE])
    assert (r.gr, r.variance, r.needs_review) == ("Yes", None, False)
    # The same lines over two days are not one cancellation.
    spread = [gl(a, day=7 if i < 3 else 8) for i, a in enumerate(FIVE)]
    r = one(credit(amount="-815.98"), lines, gr_lines=spread)
    assert (r.gr, r.needs_review) == ("No", False)
    assert any("5 cancellation receipts" in s for s in r.reasons)
    # A line with no posting date is never part of a group.
    undated = [gl(a, day=None if i == 0 else 7) for i, a in enumerate(FIVE)]
    assert one(credit(amount="-815.98"), lines, gr_lines=undated).gr == "No"


def test_a_group_outside_the_tolerance_is_no_fit():
    group = [gl("-500.00", day=7), gl("-350.00", day=7)]  # 850.00 against 815.98
    r = one(credit(amount="-815.98"), [cpo(delivered="9150.00")], gr_lines=group)
    assert r.gr == "No"


def test_open_cancellation_may_be_short_by_the_tolerance():
    # 0.5% of 250.00 is 1.25.
    r = one(credit(), [cpo(delivered="9751.00")], gr_lines=[gl("-250.00")])
    assert (r.gr, r.variance, r.needs_review) == ("Yes", D("-1.00"), False)
    assert r.pos[0].gr.within_tolerance is True
    r = one(credit(), [cpo(delivered="9752.00")], gr_lines=[gl("-250.00")])
    assert (r.gr, r.variance, r.needs_review) == ("Unclear", None, True)
    assert "credit_memo" in r.problems


def test_tolerance_edges_and_the_cap_on_a_credit_memo():
    # 1,000.00: 0.5% is 5.00. A group (here of one line) may miss by 5.00, not 5.01.
    lines = [cpo(delivered="9000.00")]  # 1,000.00 below invoiced
    r = one(credit(amount="-1000.00"), lines, gr_lines=[gl("-995.00")])
    assert (r.gr, r.variance) == ("Yes", D("-5.00"))
    assert one(credit(amount="-1000.00"), lines, gr_lines=[gl("-994.99")]).gr == "No"
    assert one(credit(amount="-1000.00"), lines, gr_lines=[gl("-1005.00")]).gr == "Yes"
    assert one(credit(amount="-1000.00"), lines, gr_lines=[gl("-1005.01")]).gr == "No"
    # An exact receipt, with the open cancellation short by 5.00 and by 5.01.
    r = one(credit(amount="-1000.00"), [cpo(delivered="9005.00")], gr_lines=[gl("-1000.00")])
    assert (r.gr, r.variance) == ("Yes", D("-5.00"))
    r = one(credit(amount="-1000.00"), [cpo(delivered="9005.01")], gr_lines=[gl("-1000.00")])
    assert r.gr == "Unclear"
    # 10,000.00: 0.5% would be 50.00, the cap is 25.00.
    big = [cpo(delivered="0.00", invoiced="10000.00")]
    r = one(credit(amount="-10000.00"), big, gr_lines=[gl("-9975.00")])
    assert (r.gr, r.variance) == ("Yes", D("-25.00"))
    assert one(credit(amount="-10000.00"), big, gr_lines=[gl("-9974.99")]).gr == "No"
    short = [cpo(delivered="25.01", invoiced="10000.00")]
    assert one(credit(amount="-10000.00"), short, gr_lines=[gl("-10000.00")]).gr == "Unclear"


@pytest.mark.parametrize(
    "line",
    [
        {"amount": "-250.00", "movement_type": "101"},  # wrong movement type
        {"amount": "250.00"},  # a 102 of a positive amount
        {"amount": "-250.00", "number": PO2},  # another PO
        {"amount": "-250.00", "company": "1279"},  # another company
        {"amount": "-250.00", "currency": "CAD"},  # another currency
    ],
)
def test_lines_that_are_not_cancellation_receipts_of_this_po_never_fit(line):
    lines = [cpo(currency="USD"), po(PO2, currency="USD")]
    r = one(credit(), lines, gr_lines=[gl(**line)])
    assert (r.gr, r.needs_review) == ("No", False)


def test_a_cancellation_line_without_a_currency_or_in_other_capitals_fits():
    lines = [cpo(currency="USD")]
    assert one(credit(), lines, gr_lines=[gl("-250.00", currency=None)]).gr == "Yes"
    assert one(credit(), lines, gr_lines=[gl("-250.00", currency="usd")]).gr == "Yes"
    # A PO list without a currency: a line without one fits; a line with one
    # cannot be checked, so a person looks (never Yes, never No).
    lines = [cpo(currency=None)]
    assert one(credit(), lines, gr_lines=[gl("-250.00", currency=None)]).gr == "Yes"
    r = one(credit(), lines, gr_lines=[gl("-250.00")])
    assert (r.gr, r.needs_review, r.variance) == ("Unclear", True, None)
    assert "credit_memo" in r.problems and r.pos[0].gr.gr == "Unclear"
    assert any("no currency" in s for s in r.reasons)
    # Preferred: a fit without a currency over one with a currency.
    both = [gl("-250.00", day=5), gl("-250.00", day=3, currency=None)]
    assert one(credit(), lines, gr_lines=both).gr == "Yes"


def test_movement_types_come_from_the_rule_file():
    assert RULES.credit_memo.cancellation_movement_types == ("102",)
    cm = RULES.credit_memo.model_copy(update={"cancellation_movement_types": ("122",)})
    rules = RULES.model_copy(update={"credit_memo": cm})
    out = run([credit()], [cpo()], gr_lines=[gl("-250.00")], rules=rules)
    assert out["c"].gr == "No"


def test_two_credit_memos_on_one_po_need_a_receipt_each_and_enough_open():
    memos = [credit("c1", amount="-45.99", day=1), credit("c2", amount="-45.99", day=2)]
    two = [gl("-45.99", day=3), gl("-45.99", day=4)]
    out = run(memos, [cpo(delivered="9908.02")], gr_lines=two)  # 91.98 open
    assert [out[k].gr for k in ("c1", "c2")] == ["Yes", "Yes"]
    # Only one receipt: it can serve one of them, not knowing which.
    out = run(memos, [cpo(delivered="9908.02")], gr_lines=two[:1])
    for k in ("c1", "c2"):
        assert (out[k].gr, out[k].needs_review) == ("Unclear", True)
        assert "credit_memo" in out[k].problems
    assert any("INV-c2" in s for s in out["c1"].reasons)
    # Two receipts, but the PO list shows only one of them still open.
    out = run(memos, [cpo(delivered="9954.01")], gr_lines=two)  # 45.99 open
    assert [out[k].gr for k in ("c1", "c2")] == ["Unclear", "Unclear"]
    # c1 alone would be covered; inside an Unclear result its PO part says so too.
    for k in ("c1", "c2"):
        part = out[k].pos[0].gr
        assert part is not None and part.gr == "Unclear" and part.variance is None


def test_a_credit_memo_with_no_fit_on_a_shared_po_is_still_no():
    memos = [credit("c1", amount="-45.99", day=1), credit("c2", amount="-80.00", day=2)]
    out = run(memos, [cpo(delivered="9954.01")], gr_lines=[gl("-45.99")])
    assert (out["c1"].gr, out["c2"].gr) == ("Yes", "No")


def test_a_credit_memo_the_rule_cannot_check_makes_the_others_on_the_po_unclear():
    memos = [credit("c1"), credit("c2", amount="-100.00", vendor_id="999999")]
    out = run(memos, [cpo()], gr_lines=[gl("-250.00")])
    assert (out["c1"].gr, out["c1"].needs_review) == ("Unclear", True)
    assert "credit_memo" in out["c1"].problems and any("INV-c2" in s for s in out["c1"].reasons)
    assert out["c2"].gr == "Unclear" and "other_supplier" in out["c2"].problems
    # A credit memo over several POs counts too.
    memos = [credit("c1"), credit("c2", amount="-100.00", pr_po=f"{PO1}/{PO2}")]
    out = run(memos, [cpo(), po(PO2)], gr_lines=[gl("-250.00")])
    assert out["c1"].gr == "Unclear" and out["c2"].gr == "Unclear"


def test_credit_memos_outside_the_rule_behave_as_before():
    fit = [gl("-250.00"), gl("-250.00", number=PO2)]
    lines = [cpo(), cpo(number=PO2)]
    several = one(credit(pr_po=f"{PO1}/{PO2}"), lines, gr_lines=fit)
    assert several.gr == "Unclear" and "credit_memo" in several.problems
    zero = one(credit(amount="0.00"), lines, gr_lines=fit)
    assert (zero.gr, zero.needs_review) == ("Unclear", True) and "credit_memo" in zero.problems
    for over, problem in (({"vendor_id": "999999"}, "other_supplier"),
                          ({"pr_po": PO3}, "po_not_in_exports")):
        r = one(credit(**over), lines, gr_lines=fit)
        assert (r.gr, r.needs_review) == ("Unclear", True)
        assert {"credit_memo", problem} <= set(r.problems)
    r = one(credit(), [cpo(status="Hold")], gr_lines=fit)
    assert r.gr == "Unclear" and {"credit_memo", "po_not_approved"} <= set(r.problems)
    stale = one(credit(), lines, gr_lines=fit, fresh=False)
    assert (stale.gr, stale.problems) == ("Unclear", ("stale_exports",))
    assert one(credit(pr_po="No"), lines, gr_lines=fit).gr == "No"
    assert one(credit(pr_po="N/A"), lines, gr_lines=fit).gr == "N/A"
    unread = one(credit(pr_po=f"{PO1}/TBD"), lines, gr_lines=fit)
    assert unread.gr == "Unclear" and "credit_memo" in unread.problems


def test_1320_credit_memo_is_fitted_without_gst_and_qst():
    line = cpo(company="1320", currency="CAD", delivered="9000.00")  # 1,000.00 below
    memo = credit(company="1320", currency="CAD", amount="-1149.75", gst="-50.00",
                  qst="-99.75")
    r = one(memo, [line], gr_lines=[gl("-1000.00", company="1320", currency="CAD")])
    assert (r.gr, r.net_amount) == ("Yes", D("-1000.00"))
    r = one(memo, [line], gr_lines=[gl("-1149.75", company="1320", currency="CAD")])
    assert r.gr == "No"


@pytest.mark.parametrize("delivered", ["0.00", "400.00", "9750.00", "10000.00", "12000.00"])
@pytest.mark.parametrize("receipts", [(), ("-250.00",), ("-100.00", "-150.00")])
@pytest.mark.parametrize("day", [1, 5, 9])
def test_a_credit_memo_never_changes_a_positive_invoice_on_the_same_po(delivered, receipts, day):
    lines = [po(delivered=delivered, invoiced="0.00" if delivered == "0.00" else "1000.00")]
    grs = [gl(a, day=4) for a in receipts]
    positive = [inv("p", amount="300.00", day=5), inv("q", amount="300.00", day=5)]
    alone = run(positive, lines, gr_lines=grs)
    together = run([*positive, credit(day=day)], lines, gr_lines=grs)
    for k in ("p", "q"):
        assert together[k] == alone[k], (delivered, receipts, day)


def test_input_order_never_changes_a_credit_memo_answer():
    memos = [credit("c1", amount="-45.99", day=1), credit("c2", amount="-45.99", day=2),
             credit("c3", amount="-80.00", day=1), inv("p", amount="100.00", day=1)]
    grs = [gl("-45.99", day=3), gl("-45.99", day=4), gl("-80.00", day=3)]
    lines = [cpo(delivered="9828.02")]
    first = run(memos, lines, gr_lines=grs)
    for order in permutations(memos):
        assert run(list(order), lines, gr_lines=list(reversed(grs))) == first


def test_input_order_never_changes_reasons_that_name_other_credit_memos():
    # Two credits the rule cannot check block the clean ones; every reason that
    # lists them must read the same whatever the input order.
    memos = [credit("c1", amount="-45.99", day=1), credit("c2", amount="-45.99", day=2),
             credit("b1", amount="-10.00", day=3, vendor_id="999999"),
             credit("b2", amount="-20.00", day=1, pr_po=f"{PO1}/{PO2}")]
    grs = [gl("-45.99", day=3), gl("-45.99", day=4)]
    lines = [cpo(delivered="9908.02"), po(PO2)]
    first = run(memos, lines, gr_lines=grs)
    assert first["c1"].gr == "Unclear"
    assert any("INV-b2, INV-b1" in s for s in first["c1"].reasons)  # oldest first
    for order in permutations(memos):
        assert run(list(order), lines, gr_lines=list(reversed(grs))) == first
    # Without the blockers: two clean credit memos and one receipt; same answer
    # in every order, the other credit memo named in the reason.
    clean = memos[:2]
    first = run(clean, lines, gr_lines=grs[:1])
    for order in permutations(clean):
        assert run(list(order), lines, gr_lines=grs[:1]) == first


# --- The receipt's date (Claude's reading, not confirmed by Arko) -----------------------


def test_a_receipt_posted_before_the_credit_memo_is_unclear_never_yes_or_no():
    memo = credit(invoice_date=date(2026, 11, 10))
    r = one(memo, [cpo()], gr_lines=[gl("-250.00", day=1)])
    assert (r.gr, r.needs_review, r.variance) == ("Unclear", True, None)
    assert "credit_memo" in r.problems and r.pos[0].gr.gr == "Unclear"
    assert any("posted 2026-11-01" in s and "2026-11-10" in s and "earlier credit memo" in s
               for s in r.reasons)
    # Posted on the credit memo's own date or later: fine.
    assert one(memo, [cpo()], gr_lines=[gl("-250.00", day=10)]).gr == "Yes"
    # A group of one day after the credit memo's date is fine too.
    group = [gl("-150.00", day=12), gl("-100.00", day=12)]
    assert one(memo, [cpo()], gr_lines=group).gr == "Yes"


def test_an_undated_receipt_or_an_undated_credit_memo_is_unclear():
    r = one(credit(), [cpo()], gr_lines=[gl("-250.00", day=None)])
    assert (r.gr, r.needs_review) == ("Unclear", True) and "credit_memo" in r.problems
    assert any("posting date" in s for s in r.reasons)
    r = one(credit(invoice_date=None), [cpo()], gr_lines=[gl("-250.00", day=5)])
    assert (r.gr, r.needs_review) == ("Unclear", True)
    assert any("no invoice date" in s for s in r.reasons)


def test_a_fit_that_passes_the_date_guard_is_preferred():
    memo = credit(invoice_date=date(2026, 11, 10))
    # The exact line is posted before the credit memo; a line of 249.00 (within
    # the 1.25 tolerance) after it. The one that passes the guard is taken.
    grs = [gl("-250.00", day=1), gl("-249.00", day=20)]
    r = one(memo, [cpo()], gr_lines=grs)
    assert (r.gr, r.variance) == ("Yes", D("-1.00"))
    assert any("2026-11-20" in s for s in r.reasons)


def test_the_date_guard_can_be_switched_off_in_the_rule_file():
    assert RULES.credit_memo.receipt_not_before_credit_memo is True
    cm = RULES.credit_memo.model_copy(update={"receipt_not_before_credit_memo": False})
    rules = RULES.model_copy(update={"credit_memo": cm})

    def go(memo, grs):
        return run([memo], [cpo()], gr_lines=grs, rules=rules)[memo.key]

    assert go(credit(invoice_date=date(2026, 11, 10)), [gl("-250.00", day=1)]).gr == "Yes"
    assert go(credit(), [gl("-250.00", day=None)]).gr == "Yes"
    assert go(credit(invoice_date=None), [gl("-250.00")]).gr == "Yes"
    # The currency doubt does not depend on the switch.
    nocur = run([credit()], [cpo(currency=None)], gr_lines=[gl("-250.00")], rules=rules)["c"]
    assert nocur.gr == "Unclear"


def test_a_doubtful_fit_still_uses_up_its_lines():
    # Both receipts are posted before c1's date: c1 is in doubt, but still takes
    # one of them; c2 shares the PO's receipts with it: both Unclear, none Yes.
    memos = [credit("c1", amount="-45.99", day=10), credit("c2", amount="-45.99", day=1)]
    out = run(memos, [cpo(delivered="9908.02")],
              gr_lines=[gl("-45.99", day=5), gl("-45.99", day=4)])
    assert [out[k].gr for k in ("c1", "c2")] == ["Unclear", "Unclear"]
    assert any("INV-c1" in s and "in doubt" in s for s in out["c2"].reasons)
    assert all(out[k].pos[0].gr.gr != "Yes" for k in ("c1", "c2"))


# --- More shapes of the several-credit-memo logic ----------------------------------------


def test_a_zero_amount_invoice_on_the_po_blocks_a_clean_credit_memo():
    out = run([credit("c"), inv("z", amount="0.00", day=1)], [cpo()], gr_lines=[gl("-250.00")])
    assert (out["c"].gr, out["c"].needs_review) == ("Unclear", True)
    assert any("INV-z" in s for s in out["c"].reasons)
    assert out["z"].gr == "Unclear"


def test_a_negative_part_of_a_split_invoice_blocks_a_clean_credit_memo():
    split = inv("s", amount="100.00", pr_po=f"{PO1}/{PO2}", day=1,
                split=((PO1, "-150.00"), (PO2, "250.00")))
    out = run([credit("c"), split], [cpo(), po(PO2, currency="USD")], gr_lines=[gl("-250.00")])
    assert out["c"].gr == "Unclear" and any("INV-s" in s for s in out["c"].reasons)


def test_backtracking_finds_a_receipt_for_each_credit_memo():
    # c2 (250.50) fits a line of 250.00 only within its tolerance (0.50 of 1.25).
    memos = [credit("c1", amount="-250.00", day=1), credit("c2", amount="-250.50", day=2)]
    grs = [gl("-250.00", day=3), gl("-250.00", day=4)]
    out = run(memos, [cpo(delivered="9499.50")], gr_lines=grs)  # 500.50 below invoiced
    assert (out["c1"].gr, out["c1"].variance) == ("Yes", None)
    assert (out["c2"].gr, out["c2"].variance) == ("Yes", D("-0.50"))
    # Here c1 (older, served first) would take the exact 250.00 line it prefers,
    # the only one c2 fits; c1 has to fall back to the 249.00 line.
    grs = [gl("-250.00", day=4), gl("-249.00", day=3)]
    out = run(memos, [cpo(delivered="9499.50")], gr_lines=grs)
    assert (out["c1"].gr, out["c1"].variance) == ("Yes", D("-1.00"))
    assert (out["c2"].gr, out["c2"].variance) == ("Yes", D("-0.50"))
    assert any("$249.00" in s for s in out["c1"].reasons)
    # Only one receipt: it cannot go round.
    out = run(memos, [cpo(delivered="9499.50")], gr_lines=grs[:1])
    assert [out[k].gr for k in ("c1", "c2")] == ["Unclear", "Unclear"]


def test_the_search_for_receipts_gives_up_and_nobody_gets_a_yes():
    memos = [credit(f"c{i:02}", amount="-10.00", day=1) for i in range(12)]
    grs = [gl("-10.00", day=2) for _ in range(11)]
    out = run(memos, [cpo(delivered="0.00", invoiced="1000.00")], gr_lines=grs)
    assert all(out[m.key].gr == "Unclear" and out[m.key].needs_review for m in memos)


def test_two_identical_lines_count_as_two_receipts():
    memos = [credit("c1", amount="-45.99", day=1), credit("c2", amount="-45.99", day=1)]
    grs = [gl("-45.99", day=3), gl("-45.99", day=3)]
    # On one day the two lines also form a group of 91.98, which fits neither.
    out = run(memos, [cpo(delivered="9908.02")], gr_lines=grs)
    assert [out[k].gr for k in ("c1", "c2")] == ["Yes", "Yes"]


def test_only_one_of_to_invoice_and_to_deliver_known_uses_delivered_minus_invoiced():
    for over in ({"to_invoice": "0.00"}, {"to_deliver": "500.00"}):
        line = cpo(**over)
        assert summarize_pos([line])[PO1].open_cancellation == D("250.00")
        assert one(credit(), [line], gr_lines=[gl("-250.00")]).gr == "Yes"


def _cents(c: int) -> str:
    """Whole cents as amount text: -12345 -> "-123.45"."""
    return f"{'-' if c < 0 else ''}{abs(c) // 100}.{abs(c) % 100:02d}"


def test_a_credit_memo_yes_always_has_a_dated_fit_and_enough_below_invoiced():
    """Sweep over match_invoices: one credit memo per run, made-up receipts and PO
    figures. Every Yes is checked again in whole cents, independently."""
    rng = random.Random(1114)
    yes = 0
    for _ in range(3000):
        credit_c = rng.choice([100, 4599, 25000, 81598, 1_000_000, rng.randint(1, 2_000_000)])
        memo_day = rng.choice([None, 5, 10, 15])
        receipts = []  # (cents, day or None, movement type)
        for _ in range(rng.randint(0, 5)):
            cents = rng.choice([-credit_c, -credit_c + rng.randint(-600, 600),
                                -rng.randint(1, credit_c + 1), rng.randint(1, 5000)])
            receipts.append((cents, rng.choice([None, 3, 10, 12, 20]), rng.choice(["102", "101"])))
        below_c = rng.choice([0, credit_c, credit_c - rng.randint(0, 600), rng.randint(-500, 3000)])
        invoiced_c = 5_000_000
        lines = [cpo(delivered=_cents(invoiced_c - below_c), invoiced=_cents(invoiced_c))]
        grs = [gl(_cents(c), day=d, movement_type=t) for c, d, t in receipts]
        memo = credit(amount=_cents(-credit_c),
                      invoice_date=None if memo_day is None else date(2026, 11, memo_day))
        r = one(memo, lines, gr_lines=grs)
        assert r.gr in ("Yes", "No", "Unclear")
        if r.gr != "Yes":
            continue
        yes += 1

        def ok(short_c, credit_c=credit_c):
            return short_c * 1000 <= credit_c * 5 and short_c <= 2500

        cancels = [(c, d) for c, d, t in receipts if t == "102" and c < 0]
        fits = [(-c, [d]) for c, d in cancels if -c == credit_c]
        for day in {d for _, d in cancels if d is not None}:
            total = -sum(c for c, d in cancels if d == day)
            if ok(abs(total - credit_c)):
                fits.append((total, [day]))
        good = [
            f for f, days in fits
            if memo_day is not None and all(d is not None and d >= memo_day for d in days)
            and below_c > 0 and ok(max(credit_c - min(f, below_c), 0))
        ]
        assert good, (credit_c, memo_day, receipts, below_c)
    assert yes > 100
