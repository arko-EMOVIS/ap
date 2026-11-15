"""Credit memos, second piece (Arko, November 14, 2026). Made-up data only.

Part A: cancellation receipts already used by credit memos recorded in SAP.
Part B: one goods receipt for an invoice and its credit memo together (101 for
the difference, no 102).
"""

import random
from datetime import date
from decimal import Decimal as D
from itertools import permutations

import pytest

from apagent.exports import GrLine, PoLine, summarize_pos
from apagent.match_rules import Invoice, _unique_pairs, match_invoices, netted_check
from apagent.rules import GrTolerance, load_companies, load_matching

RULES = load_matching()
COMPANIES = load_companies()
TOL = RULES.gr_tolerance
PO1, PO2 = "4500000001", "4500000002"


def po(number=PO1, delivered="0.00", invoiced="0.00", to_invoice="99999.00", **over):
    base = {
        "company": "1391", "po": number, "item": "10", "supplier_id": "100200",
        "currency": "USD", "delivered": delivered, "invoiced": invoiced, "to_invoice": to_invoice,
    }
    return PoLine.model_validate(base | over)


def cpo(**over):
    """A PO delivered 250.00 below invoiced: a cancellation of 250.00 is still open."""
    return po(**({"delivered": "9750.00", "invoiced": "10000.00"} | over))


def inv(key, amount, pr_po=PO1, day=1, **over):
    base = {
        "key": key, "company": "1391", "vendor_id": "100200", "invoice_number": f"INV-{key}",
        "invoice_date": date(2026, 11, day), "date_received": date(2026, 11, day),
        "currency": "USD", "amount": amount, "pr_po": pr_po,
    }
    return Invoice.model_validate(base | over)


def gl(amount, number=PO1, day=2, **over):
    base = {
        "company": "1391", "po": number, "movement_type": "102", "amount": amount,
        "posting_date": None if day is None else date(2026, 11, day), "currency": "USD",
    }
    return GrLine.model_validate(base | over)


def run(invoices, lines, gr_lines=(), recorded=(), rules=None):
    return match_invoices(
        invoices, summarize_pos(lines), (), COMPANIES, rules or RULES, exports_fresh=True,
        gr_lines=gr_lines, recorded_credits=recorded,
    )


def rules_with(**credit_memo):
    cm = RULES.credit_memo.model_copy(update=credit_memo)
    return RULES.model_copy(update={"credit_memo": cm})


OFF = rules_with(net_with_invoice=False)


# --- Part A: receipts used by recorded credit memos ------------------------------------


def test_a_recorded_credit_memo_takes_the_only_receipt():
    out = run([inv("c", "-250.00")], [cpo()], gr_lines=[gl("-250.00")],
              recorded=[inv("r", "-250.00", day=1)])
    c = out["c"]
    assert (c.gr, c.needs_review, c.problems, c.variance) == ("No", False, (), None)
    assert any("$250.00" in s and "belongs to the recorded credit memo INV-r" in s
               for s in c.reasons)
    assert "r" not in out  # a recorded credit memo gets no result of its own


def test_two_receipts_one_for_the_recorded_and_one_for_the_open_credit_memo():
    # The recorded one is already in Invoiced: it takes nothing from the 250.00 open.
    out = run([inv("c", "-250.00")], [cpo()], gr_lines=[gl("-250.00", day=2),
                                                        gl("-250.00", day=3)],
              recorded=[inv("r", "-250.00")])
    assert (out["c"].gr, out["c"].variance) == ("Yes", None)


def test_a_recorded_credit_memo_with_no_fit_takes_nothing():
    out = run([inv("c", "-250.00")], [cpo()], gr_lines=[gl("-250.00")],
              recorded=[inv("r", "-100.00")])
    assert out["c"].gr == "Yes"


def test_a_recorded_credit_memo_on_several_pos_counts_on_each():
    memos = [inv("c1", "-250.00", pr_po=PO1), inv("c2", "-250.00", pr_po=PO2)]
    out = run(memos, [cpo(), cpo(number=PO2)],
              gr_lines=[gl("-250.00"), gl("-250.00", number=PO2)],
              recorded=[inv("r", "-250.00", pr_po=f"{PO1}/{PO2}")])
    assert (out["c1"].gr, out["c2"].gr) == ("No", "No")


def test_a_recorded_credit_memo_takes_its_exact_line_and_leaves_a_day_group():
    grs = [gl("-100.00", day=4), gl("-130.00", day=6), gl("-120.00", day=6)]
    out = run([inv("c", "-250.00")], [cpo()], gr_lines=grs, recorded=[inv("r", "-100.00")])
    assert out["c"].gr == "Yes"
    assert any("2 cancellation receipts of $250.00 together" in s for s in out["c"].reasons)


def test_a_recorded_credit_memo_takes_the_latest_exact_line_even_if_it_breaks_a_group():
    # Deterministic and on the safe side: the open credit memo is left without a fit.
    grs = [gl("-100.00", day=4), gl("-150.00", day=6), gl("-100.00", day=6)]
    out = run([inv("c", "-250.00")], [cpo()], gr_lines=grs, recorded=[inv("r", "-100.00")])
    assert out["c"].gr == "No"


@pytest.mark.parametrize(
    "over",
    [{"vendor_id": "999999"}, {"invoice_date": None}, {"day": 20}, {"currency": "CAD"},
     {"company": "1279"}],
)
def test_a_recorded_credit_memo_needs_no_po_checks_and_no_date_guard(over):
    recorded = inv("r", "-250.00", **over)
    out = run([inv("c", "-250.00")], [cpo()], gr_lines=[gl("-250.00")], recorded=[recorded])
    assert out["c"].gr == "No"


def test_recorded_credit_memos_keys_must_not_clash():
    with pytest.raises(ValueError):
        run([inv("c", "-250.00")], [cpo()], recorded=[inv("c", "-250.00")])
    with pytest.raises(ValueError):
        run([inv("c", "-250.00")], [cpo()], recorded=[inv("r", "-1.00"), inv("r", "-2.00")])


def test_a_recorded_credit_memo_must_be_a_credit():
    with pytest.raises(ValueError):
        run([inv("c", "-250.00")], [cpo()], recorded=[inv("r", "250.00")])


def test_input_order_of_recorded_and_open_credit_memos_never_matters():
    open_ = [inv("c1", "-250.00", day=1), inv("c2", "-100.00", day=3), inv("p", "50.00")]
    recorded = [inv("r1", "-250.00", day=2), inv("r2", "-100.00", day=1)]
    grs = [gl("-250.00", day=4), gl("-250.00", day=5), gl("-100.00", day=5)]
    lines = [cpo(delivered="9650.00")]
    first = run(open_, lines, gr_lines=grs, recorded=recorded)
    assert first["c1"].gr == "Yes" and first["c2"].gr == "No"
    for o in permutations(open_):
        for r in permutations(recorded):
            assert run(list(o), lines, gr_lines=list(reversed(grs)), recorded=list(r)) == first


# --- Part B: one goods receipt for an invoice and its credit memo --------------------------
#
# Invoice 20,000.00 and credit memo -8,500.00 on one PO; the goods receipt is
# for 11,500.00, the difference. 0.5% of 11,500.00 is 57.50: the cap of 25.00 applies.


def pair(receipt="11500.00", invoice="20000.00", credit="-8500.00", **po_over):
    return [inv("i", invoice, day=1), inv("c", credit, day=2)], [po(delivered=receipt, **po_over)]


def test_an_invoice_and_its_credit_memo_with_one_receipt_for_the_difference_are_both_yes():
    invoices, lines = pair()
    out = run(invoices, lines)
    i, c = out["i"], out["c"]
    assert (i.gr, i.variance, i.needs_review, i.problems) == ("Yes", None, False, ())
    assert (c.gr, c.variance, c.needs_review, c.problems) == ("Yes", None, False, ())
    assert i.pos[0].gr.gr == "Yes" and c.pos[0].gr.gr == "Yes"
    assert any("$11,500.00" in s and "INV-c" in s and "$8,500.00" in s for s in i.reasons)
    assert any("INV-i" in s and "less this credit memo" in s for s in c.reasons)
    off = run(invoices, lines, rules=OFF)
    assert (off["i"].gr, off["c"].gr) == ("Partial", "No")


@pytest.mark.parametrize(
    ("receipt", "gr", "variance"),
    [
        ("11499.99", "Yes", D("-0.01")),  # one cent short
        ("11475.00", "Yes", D("-25.00")),  # short by the tolerance
        ("11500.01", "Yes", None),  # one cent over
        ("11525.00", "Yes", None),  # over by the tolerance
    ],
)
def test_receipt_within_the_tolerance_of_the_difference(receipt, gr, variance):
    invoices, lines = pair(receipt)
    out = run(invoices, lines)
    assert (out["i"].gr, out["i"].variance, out["c"].gr, out["c"].variance) == (
        gr, variance, "Yes", None)


@pytest.mark.parametrize("receipt", ["11474.99", "11525.01", "13000.00", "5000.00"])
def test_receipt_beyond_the_tolerance_of_the_difference_changes_nothing(receipt):
    invoices, lines = pair(receipt)
    assert run(invoices, lines) == run(invoices, lines, rules=OFF)


def test_two_credit_memos_that_fit_one_invoice_net_nothing_and_are_flagged():
    invoices = [inv("i", "20000.00", day=1), inv("c1", "-8500.00", day=2),
                inv("c2", "-8499.99", day=3)]
    lines = [po(delivered="11500.00")]
    out, off = run(invoices, lines), run(invoices, lines, rules=OFF)
    for k in ("i", "c1", "c2"):
        assert out[k].gr == off[k].gr and out[k].variance == off[k].variance
        assert out[k].needs_review is True
        assert any("more than one" in s.lower() for s in out[k].reasons)
        assert out[k].pos == off[k].pos


def test_unique_pairs_only_where_each_side_has_one_partner():
    # Two invoice parts and one credit memo: no pair; the same with one part: a pair.
    edges = {(("i1", PO1), "c"), (("i2", PO1), "c")}
    assert _unique_pairs(edges) == ({}, {("i1", PO1), ("i2", PO1)}, {"c"})
    edges = {(("i1", PO1), "c1"), (("i1", PO1), "c2")}
    assert _unique_pairs(edges) == ({}, {("i1", PO1)}, {"c1", "c2"})
    edges = {(("i1", PO1), "c1"), (("i2", PO1), "c2")}
    assert _unique_pairs(edges) == ({("i1", PO1): "c1", ("i2", PO1): "c2"}, set(), set())
    assert _unique_pairs(set()) == ({}, set(), set())


def test_a_credit_memo_with_a_passing_cancellation_receipt_is_never_netted():
    # 8,500.00 below invoiced, a fitting 102: the credit memo is Yes on its own.
    invoices = [inv("i", "20000.00", day=1), inv("c", "-8500.00", day=2)]
    lines = [po(delivered="1500.00", invoiced="10000.00")]
    grs = [gl("-8500.00", day=3)]
    out = run(invoices, lines, gr_lines=grs)
    assert out["c"].gr == "Yes"
    assert out == run(invoices, lines, gr_lines=grs, rules=OFF)


def test_a_credit_memo_unclear_by_the_cancellation_rule_is_never_netted():
    # A fitting 102, but the PO is not below invoiced: Unclear, and stays so.
    invoices, lines = pair()
    grs = [gl("-8500.00", day=3)]
    out = run(invoices, lines, gr_lines=grs)
    assert out["c"].gr == "Unclear" and out["i"].gr == "Partial"
    assert out == run(invoices, lines, gr_lines=grs, rules=OFF)


def test_an_invoice_already_yes_is_never_netted():
    invoices = [inv("i", "11500.00", day=1), inv("c", "-8500.00", day=2)]
    lines = [po(delivered="11500.00")]
    out = run(invoices, lines)
    assert (out["i"].gr, out["c"].gr) == ("Yes", "No")
    assert out == run(invoices, lines, rules=OFF)


@pytest.mark.parametrize("invoice", ["8500.00", "8000.00"])
def test_a_difference_of_zero_or_less_never_nets(invoice):
    invoices = [inv("i", invoice, day=1), inv("c", "-8500.00", day=2)]
    lines = [po(delivered="100.00")]
    assert run(invoices, lines) == run(invoices, lines, rules=OFF)


def test_the_pair_is_checked_against_what_is_left_after_older_invoices():
    invoices = [inv("old", "5000.00", day=1), inv("i", "20000.00", day=2),
                inv("c", "-8500.00", day=3)]
    lines = [po(delivered="16500.00")]
    out = run(invoices, lines)
    assert (out["old"].gr, out["i"].gr, out["c"].gr) == ("Yes", "Yes", "Yes")
    assert out["i"].pos[0].taken_by_older == D("5000.00")
    assert out["old"] == run(invoices, lines, rules=OFF)["old"]


def test_po_without_funds_for_the_difference_needs_a_new_po_and_the_credit_stays_no():
    invoices, lines = pair(to_invoice="11000.00")
    out = run(invoices, lines)
    i, c = out["i"], out["c"]
    assert (i.gr, i.new_po_needed) == ("Unclear", True) and "new_po_needed" in i.problems
    assert (c.gr, c.needs_review) == ("No", True)
    assert any("INV-i" in s for s in c.reasons)


def test_funds_enough_for_the_difference_but_not_the_full_invoice_is_yes():
    invoices, lines = pair(to_invoice="11500.00")
    off = run(invoices, lines, rules=OFF)
    assert off["i"].new_po_needed is True
    out = run(invoices, lines)
    assert (out["i"].gr, out["i"].new_po_needed, out["c"].gr) == ("Yes", False, "Yes")
    assert "new_po_needed" not in out["i"].problems


def test_split_invoice_with_the_pair_on_one_po_and_the_other_po_short_is_not_yes():
    split = ((PO1, "20000.00"), (PO2, "5000.00"))
    invoices = [inv("i", "25000.00", pr_po=f"{PO1}/{PO2}", split=split, day=1),
                inv("c", "-8500.00", day=2)]
    short = [po(delivered="11500.00"), po(PO2, delivered="1000.00")]
    out = run(invoices, short)
    assert out["i"].gr != "Yes"
    assert (out["c"].gr, out["c"].needs_review) == ("No", True)
    fine = [po(delivered="11500.00"), po(PO2, delivered="5000.00")]
    out = run(invoices, fine)
    assert (out["i"].gr, out["c"].gr) == ("Yes", "Yes")


def test_same_date_tie_on_the_po_means_no_netting():
    # INV-a sorts first and is covered; INV-i of the same date is short: a tie.
    invoices = [inv("a", "3000.00", day=1), inv("i", "20000.00", day=1),
                inv("c", "-8500.00", day=2)]
    lines = [po(delivered="11500.00")]
    out = run(invoices, lines)
    assert "order_unknown" in out["i"].problems
    assert out == run(invoices, lines, rules=OFF)


def test_the_switch_is_in_the_rule_file():
    assert RULES.credit_memo.net_with_invoice is True
    invoices, lines = pair()
    assert run(invoices, lines, rules=OFF)["i"].gr == "Partial"


def test_input_order_never_changes_a_netted_answer():
    invoices = [inv("i", "20000.00", day=1), inv("c", "-8500.00", day=2),
                inv("x", "100.00", pr_po=PO2, day=1), inv("c2", "-50.00", pr_po=PO2, day=3)]
    lines = [po(delivered="11500.00"), po(PO2, delivered="40.00")]
    first = run(invoices, lines)
    assert (first["i"].gr, first["c"].gr) == ("Yes", "Yes")
    for order in permutations(invoices):
        assert run(list(order), lines) == first


# --- netted_check: the only place that says Yes for a pair -------------------------------


def test_netted_check_says_yes_only_within_the_tolerance_of_the_difference():
    r = netted_check(D("20000.00"), D("8500.00"), D("11500.00"), TOL)
    assert r is not None and (r.gr, r.variance, r.net_amount) == ("Yes", None, D("11500.00"))
    r = netted_check(D("20000.00"), D("8500.00"), D("11499.99"), TOL)
    assert r is not None and r.variance == D("-0.01")
    assert netted_check(D("20000.00"), D("8500.00"), D("11474.99"), TOL) is None
    assert netted_check(D("20000.00"), D("8500.00"), D("11525.01"), TOL) is None


@pytest.mark.parametrize(("percent", "cap"), [("0.5", "25.00"), ("1000", "1000000.00")])
@pytest.mark.parametrize(
    ("amount", "credit", "left"),
    [
        ("8500.00", "8500.00", "100.00"),  # difference 0
        ("8000.00", "8500.00", "100.00"),  # difference below 0
        ("20000.00", "8500.00", "0.00"),  # nothing open
        ("20000.00", "8500.00", "-50.00"),
        ("20000.00", "0.00", "20000.00"),  # no credit
        ("20000.00", "-8500.00", "28500.00"),
    ],
)
def test_netted_check_refuses_whatever_the_rule_file_says(amount, credit, left, percent, cap):
    loose = GrTolerance.model_construct(percent_of_net=D(percent), cap=D(cap))
    assert netted_check(D(amount), D(credit), D(left), loose) is None


@pytest.mark.parametrize("bad", [100.0, "100.00", D("NaN"), D("1.001")])
def test_netted_check_takes_only_decimals_in_whole_cents(bad):
    for args in ((bad, D("1.00"), D("1.00")), (D("5.00"), bad, D("1.00")),
                 (D("5.00"), D("1.00"), bad)):
        with pytest.raises((TypeError, ValueError)):
            netted_check(*args, TOL)


# --- a sweep over match_invoices ----------------------------------------------------------


def _cents(c: int) -> str:
    return f"{'-' if c < 0 else ''}{abs(c) // 100}.{abs(c) % 100:02d}"


def _within(short_c: int, net_c: int) -> bool:
    return short_c * 1000 <= net_c * 5 and short_c <= 2500


def test_netting_sweep_in_whole_cents():
    rng = random.Random(14112026)
    netted = 0
    for _ in range(2500):
        invoices, amounts, credits = [], {}, {}
        for n in range(rng.randint(1, 2)):
            c = rng.choice([rng.randint(100, 3_000_000), 2_000_000, 100_000])
            amounts[f"i{n}"] = c
            invoices.append(inv(f"i{n}", _cents(c), day=1 + 2 * n))
        for n in range(rng.randint(0, 2)):
            c = rng.choice([rng.randint(100, 2_000_000), 850_000])
            credits[f"c{n}"] = c
            invoices.append(inv(f"c{n}", _cents(-c), day=2 + 2 * n))
        first = amounts["i0"]
        delivered = rng.choice([
            first - next(iter(credits.values()), 0) + rng.randint(-3000, 3000),
            rng.randint(0, 3_000_000), first, 0,
        ])
        lines = [po(delivered=_cents(max(delivered, 0)))]
        on, off = run(invoices, lines), run(invoices, lines, rules=OFF)
        alone = run([i for i in invoices if i.key in amounts], lines, rules=OFF)
        # (a) with the switch off, credit memos without receipts change no invoice.
        for k in amounts:
            assert off[k] == alone[k]
        # The pairs, worked out independently from the switch-off run.
        edges = set()
        for k, amount_c in amounts.items():
            part = off[k].pos[0]
            if part.gr is None or part.gr.gr not in ("Partial", "No"):
                continue
            if "order_unknown" in part.problems:
                continue
            left_c = int((max(part.open_gr, D(0)) - part.taken_by_older) * 100)
            for ck, credit_c in credits.items():
                net_c = amount_c - credit_c
                if off[ck].gr == "No" and left_c > 0 and net_c > 0 and _within(
                        abs(left_c - net_c), net_c):
                    edges.add((k, ck))
        deg_i = {k: sum(1 for i, _ in edges if i == k) for k in amounts}
        deg_c = {k: sum(1 for _, c in edges if c == k) for k in credits}
        for k in [*amounts, *credits]:
            deg = deg_i.get(k, deg_c.get(k, 0))
            pairs = [e for e in edges if k in e]
            if deg == 0:
                assert on[k] == off[k]  # (c) untouched
            elif deg == 1 and deg_i.get(pairs[0][0]) == 1 and deg_c.get(pairs[0][1]) == 1:
                assert on[k].gr == "Yes", (k, amounts, credits, delivered)  # (b)
                netted += 1
            else:
                assert on[k].gr == off[k].gr and on[k].needs_review
                assert on[k].pos == off[k].pos
        for k in [*amounts, *credits]:
            if on[k].gr == "Yes" and off[k].gr != "Yes":
                assert any(k in e for e in edges)
    assert netted > 100
