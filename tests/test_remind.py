"""The chase list (plan §6.7). Made-up rows and exports only."""

from __future__ import annotations

from datetime import date
from decimal import Decimal as D

import pytest

from apagent.exports import PrConversion, summarize_pos
from apagent.match_run import run_match
from apagent.remind import ChaseList, chase_list
from apagent.remind_rules import load_remind
from apagent.rules import load_matching
from review_fixtures import COMPANIES, PO1, PO2, TODAY, exports, po, trow

RULES = load_remind()
MATCHING = load_matching()
LONG_AGO = date(2026, 10, 1)


def conv(pr: str, po_number: str | None) -> PrConversion:
    return PrConversion.model_validate({"company": "1391", "pr": pr, "po": po_number})


def chase(rows, lines=(), conversions=(), saved=TODAY, with_match=True, with_pos=True,
          **kw) -> ChaseList:
    ex = exports(lines, saved=saved, conversions=conversions)
    run = run_match(rows, ex, COMPANIES, MATCHING, TODAY) if with_match else None
    pos = summarize_pos(ex.po_lines) if (with_pos and ex.is_fresh(TODAY)) else None
    return chase_list(rows, run, pos, ex.conversions, TODAY, RULES, matching=MATCHING, **kw)


def only(result: ChaseList):
    assert len(result.rows) == 1, result.rows
    return result.rows[0]


# --- kinds and owners -----------------------------------------------------------------------


@pytest.mark.parametrize("cell", [None, "No", "no", " "])
def test_missing_po_goes_to_the_requestor(cell):
    r = only(chase([trow(3, pr_po=cell, requestor="Dana Lee", gr="No")], [po()]))
    assert (r.kind, r.owner, r.owner_is, r.missing) == (
        "missing_po", "Dana Lee", "Requestor", "PO")
    assert "no PO" in r.what_to_do and r.tracker_row == 3


def test_a_requestor_that_is_blank_is_check_with_the_reason():
    r = only(chase([trow(3, pr_po="No", requestor=None)]))
    assert (r.owner, r.owner_is) == ("Check", "Check")
    assert "no Requestor" in r.what_to_do


def test_a_pr_that_is_not_a_po_goes_to_the_requestor():
    r = only(chase([trow(3, pr_po="PR 2000000001", requestor="Dana Lee")], [po()],
                   conversions=[conv("2000000001", None)]))
    assert (r.kind, r.owner, r.owner_is) == ("pr_not_po", "Dana Lee", "Requestor")
    assert r.what_to_do.startswith("Your requisition PR 2000000001 is not a PO yet")


def test_a_pr_with_no_conversion_at_all_counts_as_not_a_po():
    r = only(chase([trow(3, pr_po="2000000009", requestor="Dana Lee")], [po()]))
    assert r.kind == "pr_not_po"


def test_a_pr_that_became_a_po_is_then_judged_on_its_gr():
    r = only(chase([trow(3, pr_po="PR 2000000001", gr="No", requestor="Dana Lee")],
                   [po(delivered="0.00")], conversions=[conv("2000000001", PO1)]))
    assert r.kind == "missing_gr" and r.owner == "pat" and PO1 in r.what_to_do


def test_new_po_needed_goes_to_the_requestor_with_the_po_named():
    # 100.00 to cover, the PO has 10.00 left to invoice: the matching asks for a new PO.
    lines = [po(delivered="1000.00", net_value="10.00", to_invoice="10.00")]
    r = only(chase([trow(3, requestor="Dana Lee", amount="100.00")], lines))
    assert (r.kind, r.owner, r.owner_is, r.missing) == (
        "new_po", "Dana Lee", "Requestor", "New PO needed")
    assert f"PO {PO1} has no money left for this invoice" in r.what_to_do


def test_missing_gr_goes_to_the_po_receiver_with_the_amount_and_po():
    r = only(chase([trow(3, amount="1234.00", requestor="Dana Lee")],
                   [po(delivered="0.00", receptor="Sam Roe")]))
    assert (r.kind, r.owner, r.owner_is, r.missing) == (
        "missing_gr", "Sam Roe", "PO receiver", "GR")
    assert r.what_to_do == (
        f"Post the goods receipt for this invoice in SAP: $1,234.00 on PO {PO1}.")


def test_a_blank_gr_is_missing_too():
    assert only(chase([trow(3, gr=None)], [po(delivered="0.00")])).kind == "missing_gr"


def test_gr_partial_says_how_much_the_receipt_covers():
    r = only(chase([trow(3, gr="Partial", amount="1000.00")],
                   [po(delivered="600.00", receptor="Sam Roe")]))
    assert (r.kind, r.owner, r.missing) == ("gr_partial", "Sam Roe", "GR Partial")
    assert r.what_to_do == (
        f"The goods receipt covers $600.00 of $1,000.00 on PO {PO1}: post the rest, or tell "
        "AP why the invoice differs.")


def test_amounts_come_in_the_invoices_own_currency():
    r = only(chase([trow(3, amount="50.00", currency="CAD")], [po(delivered="0.00")]))
    assert "50.00 CAD" in r.what_to_do


def test_several_receptors_on_the_po_is_check():
    lines = [po(delivered="0.00", receptor="Sam Roe"),
             po(delivered="0.00", item="20", receptor="Kim Fox")]
    r = only(chase([trow(3)], lines))
    assert (r.owner, r.owner_is) == ("Check", "Check")
    assert "different receivers (Sam Roe, Kim Fox)" in r.what_to_do


def test_two_pos_with_one_receptor_between_them_is_that_receptor():
    lines = [po(PO1, delivered="0.00", receptor="Sam Roe"),
             po(PO2, delivered="0.00", receptor="sam roe ")]
    r = only(chase([trow(3, pr_po=f"{PO1} / {PO2}")], lines))
    assert (r.owner, r.owner_is) == ("Sam Roe", "PO receiver")


def test_two_pos_with_different_receptors_is_check():
    lines = [po(PO1, delivered="0.00", receptor="Sam Roe"),
             po(PO2, delivered="0.00", receptor="Kim Fox")]
    assert only(chase([trow(3, pr_po=f"{PO1} / {PO2}")], lines)).owner == "Check"


def test_no_receptor_is_check():
    r = only(chase([trow(3)], [po(delivered="0.00", receptor="")]))
    assert r.owner == "Check" and "has no receiver in the PO list" in r.what_to_do


def test_a_po_that_is_not_in_the_list_is_check():
    r = only(chase([trow(3, pr_po=PO2)], [po(PO1, delivered="0.00")]))
    assert r.owner == "Check" and f"PO {PO2} not in the PO list" in r.what_to_do


# --- who is never chased ---------------------------------------------------------------------


@pytest.mark.parametrize("status", ["Ready", "Review", "Recorded", "Paid", "N/A", None])
def test_only_pending_rows_are_chased(status):
    rows = [trow(3, status=status, pr_po="No"), trow(4, status=status, gr="No")]
    result = chase(rows, [po(delivered="0.00")])
    assert result.rows == () and result.not_due == 0


def test_status_is_matched_ignoring_case_and_spaces():
    assert len(chase([trow(3, status=" PENDING ", pr_po="No")]).rows) == 1


def test_gr_yes_and_na_and_pr_po_na_are_not_chased():
    rows = [trow(3, gr="Yes"), trow(4, gr="N/A"), trow(5, pr_po="N/A", gr="No")]
    assert chase(rows, [po(delivered="0.00")]).rows == ()


def test_a_row_the_calculation_finds_complete_is_left_out_and_counted():
    result = chase([trow(3, gr="No", amount="100.00")], [po(delivered="1000.00")])
    assert result.rows == () and result.settled == 1


def test_an_unreadable_pr_po_is_a_for_you_item_not_a_chase_row():
    result = chase([trow(3, pr_po="see Bob")], [po()])
    assert result.rows == ()
    (item,) = result.items
    assert item.kind == "chase_unread_po" and item.tracker_row == 3 and item.source == "match"


# --- due, days, order ------------------------------------------------------------------------


def test_due_when_never_chased_or_two_days_ago_and_not_when_more_recent():
    rows = [
        trow(3, pr_po="No", follow_up_date=None),
        trow(4, pr_po="No", follow_up_date=date(2026, 11, 14)),  # exactly 2 days: due
        trow(5, pr_po="No", follow_up_date=date(2026, 11, 15)),  # yesterday: not due
        trow(6, pr_po="No", follow_up_date=TODAY),  # today: not due
        trow(7, pr_po="No", follow_up_date=date(2026, 11, 18)),  # in the future: not due
    ]
    result = chase(rows)
    assert sorted(r.tracker_row for r in result.rows) == [3, 4]
    assert result.not_due == 3


def test_days_between_is_a_rule(tmp_path):
    rules = RULES.model_copy(update={"rules": RULES.rules.model_copy(update={"days_between": 5})})
    rows = [trow(3, pr_po="No", follow_up_date=date(2026, 11, 14))]
    ex = exports([])
    result = chase_list(rows, None, None, ex.conversions, TODAY, rules, matching=MATCHING)
    assert result.rows == () and result.not_due == 1


def test_days_waiting_and_the_30_day_mark():
    rows = [
        trow(3, pr_po="No", date_received=date(2026, 10, 17)),  # 30 days
        trow(4, pr_po="No", date_received=date(2026, 10, 18)),  # 29 days
        trow(5, pr_po="No", date_received=None),
    ]
    by_row = {r.tracker_row: r for r in chase(rows).rows}
    assert (by_row[3].days_waiting, by_row[3].over_30) == (30, True)
    assert (by_row[4].days_waiting, by_row[4].over_30) == (29, False)
    assert (by_row[5].days_waiting, by_row[5].over_30) == (None, False)


def test_order_is_kind_then_oldest_then_tracker_row():
    old, new = date(2026, 10, 1), date(2026, 11, 10)
    rows = [
        trow(10, gr="Partial", date_received=old, amount="1000.00"),
        trow(11, gr="No", date_received=new, amount="100.00"),
        trow(12, gr="No", date_received=old, amount="100.00"),
        trow(13, pr_po="PR 2000000001", date_received=new),
        trow(14, pr_po="No", date_received=new),
        trow(15, pr_po="No", date_received=old),
        trow(16, pr_po="No", date_received=old),
        trow(17, pr_po="No", date_received=None),
    ]
    lines = [po(delivered="0.00")]
    result = chase(rows, lines, conversions=[conv("2000000001", None)])
    assert [(r.kind, r.tracker_row) for r in result.rows] == [
        ("missing_po", 15), ("missing_po", 16), ("missing_po", 14), ("missing_po", 17),
        ("pr_not_po", 13),
        ("missing_gr", 12), ("missing_gr", 11),
        ("gr_partial", 10),
    ]


def test_new_po_comes_after_pr_and_before_missing_gr():
    tight = [po(delivered="1000.00", net_value="10.00", to_invoice="10.00")]
    rows = [trow(3, gr="Partial"), trow(4, pr_po=PO2, gr="No"), trow(5, pr_po="PR 2000000001")]
    lines = [*tight, po(PO2, delivered="0.00")]
    result = chase(rows, lines, conversions=[conv("2000000001", None)])
    kinds = [r.kind for r in result.rows]
    assert kinds == ["pr_not_po", "new_po", "missing_gr"]


# --- stale exports, no match -----------------------------------------------------------------


def test_stale_exports_use_the_trackers_own_gr_and_say_the_amounts_were_not_checked():
    stale = date(2026, 11, 10)
    rows = [trow(3, gr="No"), trow(4, gr="Partial", pr_po=PO2)]
    lines = [po(PO1, delivered="0.00"), po(PO2, delivered="0.00")]
    by_row = {r.tracker_row: r for r in chase(rows, lines, saved=stale).rows}
    assert by_row[3].what_to_do.startswith(
        f"Post the goods receipt for this invoice in SAP on PO {PO1}.")
    assert "not checked against SAP" in by_row[3].what_to_do
    assert "$" not in by_row[3].what_to_do
    assert "tracker says the goods receipt is partial" in by_row[4].what_to_do
    assert "not checked against SAP" in by_row[4].what_to_do
    # The PO list is not from today: the receiver is not known.
    assert by_row[3].owner == "Check" and "PO list was not read today" in by_row[3].what_to_do


def test_no_match_result_gives_the_same_unchecked_wording():
    ex = exports([po(delivered="0.00")])
    pos = summarize_pos(ex.po_lines)
    result = chase_list([trow(3)], None, pos, ex.conversions, TODAY, RULES, matching=MATCHING)
    r = only(result)
    assert "not checked against SAP" in r.what_to_do and r.owner == "pat"


def test_stale_exports_cannot_say_new_po_or_settled():
    stale = date(2026, 11, 10)
    result = chase([trow(3, gr="No", amount="100.00")],
                   [po(delivered="1000.00", net_value="10.00", to_invoice="10.00")], saved=stale)
    assert only(result).kind == "missing_gr" and result.settled == 0


# --- the paste block -------------------------------------------------------------------------


def cells(**values):
    base = {"Date Received": date(2026, 10, 1), "Company": "1391 - US", "Vendor ID": "100",
            "Vendor Name": "Oldvendor", "Invoice #": "OLD-3", "Amount": D("100.00"),
            "Requestor": "Dana Lee", "PR/PO": "No", "GR": "No", "Follow-Up Date": None,
            "# of Follow-Up Attempts": 1, "Notes": "stays out"}
    return tuple((k, v) for k, v in (base | values).items())


def test_the_paste_block_follows_the_given_header_order_and_copies_the_trackers_cells():
    row = trow(3, pr_po="No", cells=cells())
    headers = ["Vendor Name", "Invoice #", "Date Received", "Amount", "# of Follow-Up Attempts"]
    result = chase([row], paste_headers=headers)
    assert result.headers == tuple(headers)
    assert only(result).paste == ("Oldvendor", "OLD-3", date(2026, 10, 1), D("100.00"), 1)


def test_a_header_matches_ignoring_case_and_spacing():
    row = trow(3, pr_po="No", cells=cells())
    result = chase([row], paste_headers=["  vendor   NAME ", "Company"])
    assert only(result).paste == ("Oldvendor", "1391 - US")


def test_a_header_the_tracker_lacks_stays_empty_and_is_reported_once():
    rows = [trow(3, pr_po="No", cells=cells()), trow(4, pr_po="No", cells=cells())]
    result = chase(rows, paste_headers=["Vendor Name", "Ship To"],
                   tracker_headers=["Vendor Name", "Invoice #"])
    assert [r.paste for r in result.rows] == [("Oldvendor", None)] * 2
    (item,) = [i for i in result.items if i.kind == "chase_columns_missing"]
    assert item.kind == "chase_columns_missing" and "Ship To" in item.text
    assert "Vendor Name" not in item.text


def test_headers_are_judged_from_the_rows_when_the_trackers_header_is_not_given():
    rows = [trow(3, pr_po="No", cells=cells())]
    result = chase(rows, paste_headers=["Vendor Name", "Ship To"])
    assert [i.text for i in result.items if "Ship To" in i.text]


def test_the_default_paste_block_is_the_fallback_list():
    result = chase([trow(3, pr_po="No")])
    assert result.headers == RULES.workbook.fallback_headers and len(result.headers) == 17
    assert result.headers[0] == "Date Received" and result.headers[-1] == "# of Follow-Up Attempts"
    r = only(result)
    assert len(r.paste) == 17 and r.paste[result.headers.index("Vendor Name")] == "Oldvendor"
    assert not result.items


def test_chase_list_is_built_only_from_what_it_is_given_and_changes_no_row():
    row = trow(3, pr_po="No")
    before = row.model_dump()
    chase([row])
    assert row.model_dump() == before


# --- review fixes ------------------------------------------------------------------------------


def test_a_credit_memo_is_never_a_goods_receipt_chase():
    rows = [trow(3, amount="-500.00", gr="No", requestor="Dana Lee"),
            trow(4, amount="-500.00", gr="Partial")]
    result = chase(rows, [po(delivered="0.00")])
    assert [(r.kind, r.owner, r.owner_is, r.missing) for r in result.rows] == [
        ("credit_memo", "Check", "Check", "Credit memo")] * 2
    assert result.rows[0].what_to_do == (
        f"Credit memo: check whether a cancellation goods receipt is needed on PO {PO1}.")
    assert "$" not in result.rows[0].what_to_do


def test_a_pr_row_with_stale_exports_is_check_and_not_checked():
    stale = date(2026, 11, 10)
    r = only(chase([trow(3, pr_po="PR 2000000001", requestor="Dana Lee")], [po()],
                   conversions=[conv("2000000001", PO1)], saved=stale))
    assert (r.kind, r.owner) == ("pr_not_po", "Check")
    assert r.what_to_do == "Requisition PR 2000000001: not checked against SAP today."


def test_a_pr_row_with_no_conversions_given_is_check_and_not_checked():
    ex = exports([po()])
    run = run_match([trow(3, pr_po="PR 2000000001")], ex, COMPANIES, MATCHING, TODAY)
    result = chase_list([trow(3, pr_po="PR 2000000001")], run, summarize_pos(ex.po_lines),
                        None, TODAY, RULES, matching=MATCHING)
    assert only(result).owner == "Check" and "not checked" in only(result).what_to_do


def test_an_unreadable_follow_up_date_is_not_due_and_is_reported():
    row = trow(3, pr_po="No", problems=("Follow-Up Date: not a date",))
    result = chase([row])
    assert result.rows == () and result.not_due == 1
    (item,) = result.items
    assert item.kind == "chase_followup_unreadable" and item.tracker_row == 3


def test_a_tracker_without_a_follow_up_column_lists_rows_and_says_so_once():
    rows = [trow(3, pr_po="No"), trow(4, pr_po="No")]
    result = chase(rows, tracker_headers=["Vendor Name", "PR/PO"])
    assert len(result.rows) == 2
    found = [i for i in result.items if i.kind == "chase_no_follow_up_column"]
    assert len(found) == 1 and "no Follow-Up Date column" in found[0].text


def test_new_po_with_gr_yes_or_na_is_still_chased_and_names_the_trackers_gr():
    lines = [po(delivered="1000.00", net_value="10.00", to_invoice="10.00")]
    r = only(chase([trow(3, gr="Yes", amount="100.00", requestor="Dana Lee")], lines))
    assert r.kind == "new_po" and r.what_to_do.endswith("(the tracker says GR Yes)")
    r = only(chase([trow(3, gr="N/A", amount="100.00", requestor="Dana Lee")], lines))
    assert r.what_to_do.endswith("(the tracker says GR N/A)")


def test_an_unknown_gr_value_is_not_chased_and_is_reported():
    result = chase([trow(3, gr="Maybe")], [po(delivered="0.00")])
    assert result.rows == ()
    (item,) = result.items
    assert item.kind == "chase_unread_gr" and item.tracker_row == 3 and "Maybe" in item.text
