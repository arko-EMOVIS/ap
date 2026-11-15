"""GR calculation with tolerance and GR Variance (plan §3.2, §12.1 #5)."""

import random
from decimal import Decimal as D

import pytest

from apagent.match_rules import credit_check, gr_amount, gr_check, gr_note, open_gr
from apagent.naming import excel_amount_text
from apagent.rules import GrTolerance, load_companies, load_matching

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
    assert r.needs_review is True  # usually a manual adjustment: a person looks
    assert gr_check(D("250.00"), D("0"), TOL).needs_review is False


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
            elif gr_c * 1000 <= net_c * 5 and gr_c <= 2500:
                want = "No"  # a leftover no bigger than the tolerance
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


# --- what the GR has to cover, per company (Arko, November 14, 2026) -----------

COMPANIES = load_companies()


@pytest.mark.parametrize("code", ["1279", "1280", "1391"])
def test_most_companies_compare_the_full_invoice_amount_tax_included(code):
    company = COMPANIES.by_code(code)
    assert gr_amount(company, D("1149.75"), D("50.00"), D("99.75")) == D("1149.75")
    assert gr_amount(company, D("1070.00"), None, None) == D("1070.00")


def test_1320_leaves_out_gst_and_qst_only():
    quebec = COMPANIES.by_code("1320")
    # 1,000.00 + GST 50.00 + QST 99.75: the PO is for 1,000.00.
    assert gr_amount(quebec, D("1149.75"), D("50.00"), D("99.75")) == D("1000.00")
    assert gr_amount(quebec, D("1050.00"), D("50.00"), None) == D("1000.00")
    # A vendor from another country: its tax is not GST/QST and stays in.
    assert gr_amount(quebec, D("1070.00"), None, None) == D("1070.00")
    # Credit memo.
    assert gr_amount(quebec, D("-1149.75"), D("-50.00"), D("-99.75")) == D("-1000.00")


def test_1320_invoice_is_checked_against_the_amount_without_gst_and_qst():
    quebec = COMPANIES.by_code("1320")
    to_cover = gr_amount(quebec, D("1149.75"), D("50.00"), D("99.75"))
    assert gr_check(to_cover, D("1000.00"), TOL).gr == "Yes"
    us = COMPANIES.by_code("1391")
    assert gr_check(gr_amount(us, D("1149.75"), None, None), D("1000.00"), TOL).gr == "Partial"


def test_gr_amount_refuses_floats_and_fractions_of_a_cent():
    quebec = COMPANIES.by_code("1320")
    with pytest.raises(TypeError):
        gr_amount(quebec, 1149.75, None, None)
    with pytest.raises(TypeError):
        gr_amount(quebec, D("1149.75"), 50.0, None)
    with pytest.raises(ValueError):
        gr_amount(quebec, D("1149.755"), None, None)


def test_only_1320_leaves_tax_out_in_the_rule_file():
    assert [c.code for c in COMPANIES.company if c.po_excludes_gst_qst] == ["1320"]


# --- short GR goes to a person (Arko, November 14, 2026) -----------------------


def test_short_beyond_tolerance_is_proposed_partial_and_marked_for_review():
    r = gr_check(D("1000.00"), D("400.00"), TOL)
    assert (r.gr, r.needs_review) == ("Partial", True)
    assert gr_check(D("-10.00"), D("0"), TOL).needs_review is True  # credit memo


def test_clear_answers_need_no_review():
    assert gr_check(D("1000.00"), D("1000.00"), TOL).needs_review is False
    assert gr_check(D("13428.00"), D("13409.60"), TOL).needs_review is False
    assert gr_check(D("1000.00"), D("0"), TOL).needs_review is False


def test_gr_check_still_makes_no_call_on_a_credit_memo():
    assert gr_check(D("-250.00"), D("-250.00"), TOL).gr == "Unclear"
    assert gr_check(D("-250.00"), D("250.00"), TOL).gr == "Unclear"


# --- credit memos: the cancellation goods receipt (Arko, November 14, 2026) -----


def cc(net, fit, open_cancellation, tolerance, ok=True):
    return credit_check(net, fit, open_cancellation, tolerance, receipt_in_order=ok)


def test_credit_check_must_be_told_whether_the_receipt_is_in_order():
    with pytest.raises(TypeError):
        credit_check(D("-250.00"), D("250.00"), D("250.00"), TOL)


@pytest.mark.parametrize("ok", [False, None, 1, "yes"])
@pytest.mark.parametrize(("percent", "cap"), [("0.5", "25.00"), ("1000", "1000000.00")])
def test_credit_check_never_says_yes_for_a_receipt_in_doubt(ok, percent, cap):
    loose = GrTolerance.model_construct(percent_of_net=D(percent), cap=D(cap))
    r = cc(D("-250.00"), D("250.00"), D("250.00"), loose, ok=ok)
    assert (r.gr, r.needs_review, r.variance) == ("Unclear", True, None)
    assert cc(D("-250.00"), None, D("250.00"), loose, ok=ok).gr == "No"


def test_credit_check_fitting_receipt_and_open_cancellation_is_yes():
    r = cc(D("-250.00"), D("250.00"), D("250.00"), TOL)
    assert (r.gr, r.variance, r.needs_review, r.within_tolerance) == ("Yes", None, False, False)
    r = cc(D("-250.00"), D("250.00"), D("249.00"), TOL)  # short 1.00, allowed 1.25
    assert (r.gr, r.variance, r.shortfall, r.within_tolerance) == (
        "Yes", D("-1.00"), D("1.00"), True
    )
    r = cc(D("-250.00"), D("250.00"), D("248.00"), TOL)
    assert (r.gr, r.variance, r.needs_review) == ("Unclear", None, True)


def test_credit_check_without_a_receipt_is_no():
    r = cc(D("-250.00"), None, D("250.00"), TOL)
    assert (r.gr, r.variance, r.needs_review) == ("No", None, False)


@pytest.mark.parametrize("fit", [None, D("0"), D("0.00"), D("-250.00")])
@pytest.mark.parametrize("open_cancellation", [D("250.00"), D("0"), D("-10.00")])
@pytest.mark.parametrize(("percent", "cap"), [("0.5", "25.00"), ("1000", "1000000.00")])
def test_credit_check_never_says_yes_without_a_receipt(fit, open_cancellation, percent, cap):
    loose = GrTolerance.model_construct(percent_of_net=D(percent), cap=D(cap))
    assert cc(D("-250.00"), fit, open_cancellation, loose).gr != "Yes"


@pytest.mark.parametrize("open_cancellation", [D("0"), D("0.00"), D("-250.00")])
@pytest.mark.parametrize(("percent", "cap"), [("0.5", "25.00"), ("1000", "1000000.00")])
def test_credit_check_never_says_yes_when_nothing_is_open(open_cancellation, percent, cap):
    loose = GrTolerance.model_construct(percent_of_net=D(percent), cap=D(cap))
    r = cc(D("-250.00"), D("250.00"), open_cancellation, loose)
    assert (r.gr, r.needs_review) == ("Unclear", True)


@pytest.mark.parametrize("net", [D("0"), D("0.00"), D("250.00")])
def test_credit_check_is_only_for_credit_memos(net):
    assert cc(net, D("250.00"), D("250.00"), TOL).gr != "Yes"


def test_credit_check_refuses_a_receipt_that_does_not_fit_the_credit():
    assert cc(D("-250.00"), D("251.26"), D("1000.00"), TOL).gr == "No"
    assert cc(D("-250.00"), D("251.25"), D("1000.00"), TOL).gr == "Yes"


@pytest.mark.parametrize("bad", [250.0, "250.00", D("NaN"), D("250.001")])
def test_credit_check_accepts_only_decimals_in_whole_cents(bad):
    with pytest.raises((TypeError, ValueError)):
        cc(bad, D("250.00"), D("250.00"), TOL)
    with pytest.raises((TypeError, ValueError)):
        cc(D("-250.00"), bad, D("250.00"), TOL)
    with pytest.raises((TypeError, ValueError)):
        cc(D("-250.00"), D("250.00"), bad, TOL)


def _within_cents(short_c: int, credit_c: int) -> bool:
    """The tolerance in integer cents: short <= min(credit * 0.5%, 25.00)."""
    return short_c * 1000 <= credit_c * 5 and short_c <= 2500


def test_credit_check_yes_only_with_a_fitting_receipt_and_enough_open_in_whole_cents():
    rng = random.Random(20261114)
    yes = 0
    for _ in range(5000):
        credit_c = rng.choice([1, 2, 199, 200, 201, 5000, 500_000, 500_001, 10**7,
                               rng.randint(1, 3_000_000)])
        fit_c = rng.choice([None, 0, -credit_c, credit_c, credit_c + rng.randint(-3000, 3000)])
        open_c = rng.choice([0, -1, credit_c, credit_c - rng.randint(0, 3000),
                             rng.randint(-5000, 3_000_000)])
        fit = None if fit_c is None else D(fit_c) / 100
        ok = rng.random() < 0.8
        r = cc(D(-credit_c) / 100, fit, D(open_c) / 100, TOL, ok=ok)
        case = (credit_c, fit_c, open_c, ok)
        if r.gr == "Yes":
            yes += 1
            assert ok and fit_c is not None and fit_c > 0 and open_c > 0, case
            assert _within_cents(abs(fit_c - credit_c), credit_c), case
            short_c = max(credit_c - min(fit_c, open_c), 0)
            assert _within_cents(short_c, credit_c), case
            assert r.variance == (D(-short_c) / 100 if short_c else None), case
        elif (ok and fit_c is not None and fit_c > 0 and open_c > 0
              and _within_cents(abs(fit_c - credit_c), credit_c)):
            # Everything was there: only a shortfall over the tolerance stops a Yes.
            assert not _within_cents(max(credit_c - min(fit_c, open_c), 0), credit_c), case
    assert yes > 500  # the sweep really reaches the Yes side


def test_each_invoice_on_a_shared_po_gets_its_own_tolerance():
    # Two weekly invoices, each 18.40 short of its own receipts: both Yes.
    for _week in (1, 2):
        r = gr_check(D("13428.00"), D("13409.60"), TOL)
        assert (r.gr, r.variance) == ("Yes", D("-18.40"))
