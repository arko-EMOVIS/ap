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
    assert gr_note(r, "4500000001") == "GR short $600.00 (60.00%) on PO 4500000001, over tolerance"
    big = gr_check(D("2000000.00"), D("765432.11"), TOL)
    assert gr_note(big, "1").startswith("GR short $1,234,567.89 (61.73%)")
    assert gr_note(gr_check(D("10.00"), D("10.00"), TOL), "4500000001") == ""


@pytest.mark.parametrize(("percent", "cap"), [("100", "999999999.99"), ("0.5", "25.00")])
@pytest.mark.parametrize("gr", ["0", "0.00", "-50.00"])
def test_nothing_received_is_never_yes_whatever_the_rule_file_says(percent, cap, gr):
    loose = GrTolerance(percent_of_net=D(percent), cap=D(cap))
    for net in ("0.01", "1000.00"):
        assert gr_check(D(net), D(gr), loose).gr == "No"


def test_within_tolerance_means_short_but_accepted():
    assert gr_check(D("1000.00"), D("995.00"), TOL).within_tolerance is True  # at the limit
    assert gr_check(D("1000.00"), D("994.99"), TOL).within_tolerance is False
    assert gr_check(D("1000.00"), D("1000.00"), TOL).within_tolerance is False  # covered
    assert gr_check(D("-10.00"), D("1000.00"), TOL).within_tolerance is False  # credit memo
    assert gr_check(D("10.00"), D("0"), TOL).within_tolerance is False


def test_either_side_of_where_the_cap_takes_over():
    assert gr_check(D("4999.99"), D("4975.00"), TOL).gr == "Yes"  # 24.99 short
    assert gr_check(D("4999.99"), D("4974.99"), TOL).gr == "Partial"  # 25.00 > 24.99995
    assert gr_check(D("5000.01"), D("4975.01"), TOL).gr == "Yes"  # 25.00 short
    assert gr_check(D("5000.01"), D("4975.00"), TOL).gr == "Partial"  # 25.01 short


def test_smallest_amounts():
    assert gr_check(D("2.00"), D("1.99"), TOL).gr == "Yes"  # 0.5% of 2.00 is 0.01
    assert gr_check(D("1.99"), D("1.98"), TOL).gr == "Partial"
    assert gr_check(D("0.01"), D("0.00"), TOL).gr == "No"


@pytest.mark.parametrize("bad", ["99.996", "0.001"])
def test_fractions_of_a_cent_are_refused(bad):
    with pytest.raises(ValueError):
        gr_check(D("100.00"), D(bad), TOL)
    with pytest.raises(ValueError):
        gr_check(D(bad), D("100.00"), TOL)
    with pytest.raises(ValueError):
        open_gr(D("100.00"), D(bad))


def test_open_gr_can_be_negative_and_refuses_floats():
    assert open_gr(D("100.00"), D("140.00")) == D("-40.00")
    with pytest.raises(TypeError):
        open_gr(100.0, D("1.00"))


def test_matches_a_whole_cents_calculation_near_every_limit():
    # Same rule worked in integer cents: short <= min(net * 0.5%, 25.00).
    nets = [*range(1, 60), 199, 200, 201, 1000, 1001, 499_999, 500_000, 500_001, 1_342_800]
    for net_c in [*nets, 10**9]:
        for short_c in range(-2, 2603):
            gr_c = net_c - short_c
            if gr_c <= 0:
                want = "No"
            elif short_c <= 0 or (short_c * 1000 <= net_c * 5 and short_c <= 2500):
                want = "Yes"
            else:
                want = "Partial"
            got = gr_check(D(net_c) / 100, D(gr_c) / 100, TOL)
            assert got.gr == want, (net_c, short_c)
            if gr_c >= 0:
                assert got.variance == (D(-short_c) / 100 if short_c > 0 else None)


@pytest.mark.parametrize(
    "lines",
    [
        ['percent_of_net = 0.5', 'cap = "25.00"'],  # a float, not text
        ['percent_of_net = "0.5"'],
        ['cap = "25.00"'],
        ['percent_of_net = "0.5"', 'cap = "25.00"', 'extra = 1'],
        ['percent_of_net = "-1"', 'cap = "25.00"'],
        ['percent_of_net = "0.5"', 'cap = "25.001"'],
    ],
)
def test_bad_rule_files_are_refused(tmp_path, lines):
    path = tmp_path / "matching.toml"
    path.write_text("\n".join(["[gr_tolerance]", *lines]), encoding="utf-8")
    with pytest.raises(ValueError):
        load_matching(path)
