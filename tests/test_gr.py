"""GR calculation with tolerance and GR Variance (plan §3.2, §12.1 #5)."""

from decimal import Decimal as D

import pytest

from apagent.match_rules import gr_check, gr_note, open_gr
from apagent.naming import excel_amount_text
from apagent.rules import GrTolerance, load_matching

TOL = GrTolerance(percent_of_net=D("0.5"), cap=D("25.00"))


def test_rules_file_holds_the_decided_tolerance():
    tol = load_matching().gr_tolerance
    assert tol.percent_of_net == D("0.5")
    assert tol.cap == D("25.00")


def test_open_gr_is_delivered_minus_invoiced():
    assert open_gr(D("20000.00"), D("6590.40")) == D("13409.60")


def test_ace_example_is_yes_with_variance():
    # Plan §12.1 #5: $13,428.00 against GR 4,630.40 + 4,389.60 + 4,389.60.
    gr = D("4630.40") + D("4389.60") + D("4389.60")
    assert gr == D("13409.60")
    r = gr_check(D("13428.00"), gr, TOL)
    assert r.gr == "Yes"
    assert r.variance == D("-18.40")
    assert excel_amount_text(r.variance) == "(18.40)"
    assert r.shortfall == D("18.40")
    assert r.within_tolerance is True
    assert gr_note(r, "4500952118") == (
        "GR short $18.40 (0.14%) on PO 4500952118, within tolerance"
    )


@pytest.mark.parametrize("gr", ["13428.00", "13428.01", "50000.00"])
def test_fully_covered_is_yes_with_blank_variance(gr):
    r = gr_check(D("13428.00"), D(gr), TOL)
    assert (r.gr, r.variance, r.shortfall) == ("Yes", None, D("0"))


def test_percent_limit_applies_below_the_cap():
    # 0.5% of 1,000.00 is 5.00.
    assert gr_check(D("1000.00"), D("995.00"), TOL).gr == "Yes"
    r = gr_check(D("1000.00"), D("994.99"), TOL)
    assert (r.gr, r.variance, r.within_tolerance) == ("Partial", D("-5.01"), False)


def test_cap_applies_to_large_invoices():
    # 0.5% of 100,000.00 would be 500.00; the cap is 25.00.
    assert gr_check(D("100000.00"), D("99975.00"), TOL).gr == "Yes"
    r = gr_check(D("100000.00"), D("99974.99"), TOL)
    assert (r.gr, r.variance) == ("Partial", D("-25.01"))
    # Exactly where the percent limit meets the cap: 0.5% of 5,000.00 = 25.00.
    assert gr_check(D("5000.00"), D("4975.00"), TOL).gr == "Yes"
    assert gr_check(D("5000.00"), D("4974.99"), TOL).gr == "Partial"


def test_tolerance_is_not_rounded_up():
    # 0.5% of 10.01 is 0.05005: a 0.06 shortfall is over, 0.05 is within.
    assert gr_check(D("10.01"), D("9.96"), TOL).gr == "Yes"
    assert gr_check(D("10.01"), D("9.95"), TOL).gr == "Partial"


def test_no_open_gr_is_no_with_full_shortfall():
    r = gr_check(D("250.00"), D("0"), TOL)
    assert (r.gr, r.variance) == ("No", D("-250.00"))


def test_over_invoiced_po_is_no_and_never_yes():
    r = gr_check(D("250.00"), D("-40.00"), TOL)
    assert (r.gr, r.variance) == ("No", D("-250.00"))
    assert "over-invoiced" in r.reason


@pytest.mark.parametrize("net", ["0", "-125.00"])
def test_credit_memo_or_zero_is_unclear(net):
    r = gr_check(D(net), D("1000.00"), TOL)
    assert (r.gr, r.variance) == ("Unclear", None)


def test_tiny_invoice_has_tiny_tolerance():
    assert gr_check(D("1.00"), D("0.99"), TOL).gr == "Partial"
    assert gr_check(D("1.00"), D("1.00"), TOL).gr == "Yes"


def test_zero_tolerance_rule_means_exact_cover_only():
    strict = GrTolerance(percent_of_net=D("0"), cap=D("25.00"))
    assert gr_check(D("100.00"), D("99.99"), strict).gr == "Partial"
    assert gr_check(D("100.00"), D("100.00"), strict).gr == "Yes"


@pytest.mark.parametrize("bad", [13428.0, "13428.00", None, D("NaN"), D("Infinity")])
def test_only_finite_decimals_are_accepted(bad):
    with pytest.raises((TypeError, ValueError)):
        gr_check(bad, D("1.00"), TOL)
    with pytest.raises((TypeError, ValueError)):
        gr_check(D("1.00"), bad, TOL)


def test_note_for_a_shortfall_over_tolerance():
    r = gr_check(D("1000.00"), D("400.00"), TOL)
    assert gr_note(r, "4500000001") == (
        "GR short $600.00 (60.00%) on PO 4500000001, over tolerance ($5.00)"
    )
    assert gr_note(gr_check(D("10.00"), D("10.00"), TOL), "4500000001") == ""
