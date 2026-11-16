"""The review workbook's sheets as plain data. Made-up data only."""

from __future__ import annotations

from datetime import date
from decimal import Decimal as D

import pytest

from apagent.aws_map import PoAmount, Split
from apagent.exports import PrConversion
from apagent.match_rules import MatchResult
from apagent.review_items import ForYouItem
from apagent.review_sheet import gr_cell
from apagent.triage import Carrier
from review_fixtures import (
    BETA,
    PO1,
    PO2,
    RULES,
    book,
    flag,
    item,
    new_rows,
    po,
    trow,
)

RULE8 = ["Recorder", "Date Recorded", "Notes", "Payment Date", "Paid By", "Reviewed By",
         "SAP Doc #", "SAP Payment #", "Follow-Up Date", "# of Follow-Up Attempts", "Requestor"]


def only(b):
    rows = new_rows(b)
    assert len(rows) == 1
    return rows[0]


def test_block_follows_the_trackers_header_order():
    first = ["Vendor Name", "Date Received", "Company", "Amount"]
    moved = first + [h for h in BETA if h not in first]
    b = book([item()], [po()], headers=moved)
    heads = [c.header for c in b.sheet("New Rows").columns]
    assert heads[:4] == first
    assert "Age" not in heads and "Status" not in heads
    assert only(b)["Vendor Name"] == "Northwind"


def test_a_missing_column_is_absent_and_the_not_pasted_block_follows_one_gap():
    headers = [h for h in BETA if h != "GR Variance"]
    b = book([item()], [po()], headers=headers)
    heads = [c.header for c in b.sheet("New Rows").columns]
    assert "GR Variance" not in heads
    i = heads.index(RULES.new_rows.separator_header)
    assert heads[i - 1] == "SAP Payment #"
    assert heads[i + 1:] == list(RULES.new_rows.not_pasted)
    assert b.sheet("New Rows").rows[0][i] is None


def test_dropdown_values_are_exact():
    row = only(book([item(service_period="Annual")], [po()]))
    assert row["Company"] == "1391 - US"
    assert row["Service Period"] == "Annual"
    assert row["GR"] in ("Yes", "Partial", "No", "N/A")
    assert only(book([item(service_period="annual")], [po()]))["Service Period"] is None
    assert only(book([item(service_period="Monthly")], [po()]))["Service Period"] is None


def test_credit_memo_is_negative_and_values_are_typed():
    row = only(book([item(document_type="credit_memo", amount=D("-25.50"))], [po()]))
    assert row["Amount"] == D("-25.50")
    assert row["Invoice Date"] == date(2026, 11, 10)
    assert row["Date Received"] == date(2026, 11, 12)
    assert row["Vendor ID"] == "100"


def test_date_received_is_the_earliest_email():
    it = item(carriers=(Carrier("a", "x", "2026-11-14T10:00:00"),
                        Carrier("b", "x", "2026-11-09T10:00:00"), Carrier("c", "x", None)))
    assert only(book([it], [po()]))["Date Received"] == date(2026, 11, 9)


def test_rule_8_columns_are_always_empty():
    row = only(book([item()], [po(receptor="")]))
    for h in RULE8:
        assert row[h] is None, h


def test_notes_put_stops_first_and_the_file_columns_are_filled():
    row = only(book([item(flags=(flag("note", "fyi"), flag("stop", "bad"), flag("flag", "hm")))],
                    [po()]))
    assert row["Agent Notes"].split("\n")[:3] == ["Stop: bad", "Check: hm", "Note: fyi"]
    assert row["Confidence"] == "high"
    assert row["File Name"] == "Northwind Inv. INV-1.pdf"
    assert row["PDF path"].endswith("Northwind Inv. INV-1.pdf")
    assert row["Agent Suggestion"] is None


# --- PR/PO ---------------------------------------------------------------------------------------


def test_pr_po_from_the_aws_map_wins():
    aws = Split(state="ok", per_po=(PoAmount(po=PO2, amount=D("100.00"), accounts=("1",)),))
    row = only(book([item(pr_po=PO2, aws=aws, printed_pos=(PO1,))], [po(), po(PO2)]))
    assert row["PR/PO"] == PO2


def test_printed_pos_in_the_list_are_joined_with_slash():
    row = only(book([item(printed_pos=(PO1, PO2, PO1))], [po(), po(PO2)]))
    assert row["PR/PO"] == f"{PO1} / {PO2}"


def test_printed_po_not_in_the_list_is_only_named():
    row = only(book([item(printed_pos=("4599999999",))], [po()]))
    assert row["PR/PO"] == "No"
    assert "4599999999" in row["Agent Notes"] and "not in SAP's PO list" in row["Agent Notes"]


def test_printed_po_of_another_company_or_supplier_is_only_named():
    lines = [po(PO1, company="1320"), po(PO2, supplier_id="999")]
    row = only(book([item(printed_pos=(PO1, PO2))], lines))
    assert row["PR/PO"] == "No"
    assert "belongs to company 1320" in row["Agent Notes"]
    assert "another supplier" in row["Agent Notes"]


def test_good_and_bad_printed_pos_together():
    row = only(book([item(printed_pos=(PO1, "4599999999"))], [po()]))
    assert row["PR/PO"] == PO1 and "4599999999" in row["Agent Notes"]


def test_unknown_vendor_never_gets_a_printed_po():
    row = only(book([item(supplier_id=None, printed_pos=(PO1,))], [po(supplier_id="777")]))
    assert row["PR/PO"] == "No"
    assert PO1 in row["Agent Notes"] and "vendor is not known" in row["Agent Notes"]


def test_no_po_is_no_and_never_na():
    row = only(book([item(printed_pos=())], [po()]))
    assert row["PR/PO"] == "No" and row["GR"] == "No"


# --- GR ----------------------------------------


def test_gr_yes_comes_from_the_calculation():
    row = only(book([item()], [po(delivered="1000.00")]))
    assert row["GR"] == "Yes" and row["GR Variance"] is None


def test_gr_partial_with_variance():
    row = only(book([item(amount=D("100.00"))], [po(delivered="60.00")]))
    assert row["GR"] == "Partial" and row["GR Variance"] == D("-40.00")


def _result(gr, variance=None):
    return MatchResult(key="k", gr=gr, variance=variance, net_amount=D("1"), needs_review=False,
                       new_po_needed=False, problems=(), reasons=(), pos=())


def test_only_a_yes_result_gives_yes():
    assert gr_cell(_result("Yes"), True)[0] == "Yes"
    assert gr_cell(_result("Unclear"), True) == ("No", None, True)
    assert gr_cell(_result("N/A"), True) == ("No", None, True)
    assert gr_cell(_result("Yes"), False) == ("No", None, False)  # stale: no call at all
    assert gr_cell(_result("Partial", D("-5")), True) == ("Partial", D("-5"), False)
    assert gr_cell(None, True) == (None, None, False)


def test_unclear_is_written_as_no_with_a_note_and_a_for_you_item():
    # two POs and no split: the matching cannot say
    b = book([item(printed_pos=(PO1, PO2))], [po(), po(PO2)])
    row = only(b)
    assert row["GR"] == "No"
    assert "could not be decided" in row["Agent Notes"]
    assert any("could not decide" in r[3] for r in b.sheet("For You").rows)


def test_stale_exports_give_no_call_and_one_item():
    b = book([item(), item("INV-2")], [po()], saved=date(2026, 11, 13), rows=[trow(3)])
    for row in new_rows(b):
        assert row["GR"] == "No" and row["GR Variance"] is None
        assert "not from today; GR not checked" in row["Agent Notes"]
        assert row["PR/PO"] == "No" and row["GL"] is None
    stale = [r for r in b.sheet("For You").rows if r[0] == "SAP exports"]
    assert len(stale) == 1
    assert b.sheet("Updates").rows == ()


def test_an_older_open_invoice_takes_the_open_gr_first():
    # the PO has 100.00 open; the older tracker row needs it all, so the new invoice gets none
    b = book([item()], [po(delivered="100.00")], rows=[trow(3, gr="No")])
    assert only(b)["GR"] != "Yes"
    assert [(u[0], u[4], u[6]) for u in b.sheet("Updates").rows] == [(3, "GR", "Yes")]


# --- GL, WBS, requestor ----------------------------------------


def test_gl_and_cost_center_filled_when_all_lines_agree():
    row = only(book([item()], [po(item="10"), po(item="20")]))
    assert row["GL"] == "6100" and row["WBS/Cost Center"] == "CC1"
    assert row["Requestor"] is None  # always left to a person
    assert "PO receiver: pat" in row["Agent Notes"]


def test_wbs_beats_cost_center():
    assert only(book([item()], [po(wbs="W-1")]))["WBS/Cost Center"] == "W-1"


def test_disagreeing_lines_leave_the_cells_empty_and_name_the_values():
    lines = [po(item="10"), po(item="20", gl_account="6200", cost_center="CC2", receptor="lee")]
    row = only(book([item()], lines))
    assert row["GL"] is None and row["WBS/Cost Center"] is None and row["Requestor"] is None
    for text in ("6100", "6200", "CC1", "CC2"):
        assert text in row["Agent Notes"]


def test_a_line_without_a_value_means_no_agreement():
    lines = [po(item="10"), po(item="20", gl_account="")]
    assert only(book([item()], lines))["GL"] is None


# --- Updates ----------------------------------------


def updates(b):
    heads = [c.header for c in b.sheet("Updates").columns]
    return [dict(zip(heads, r, strict=True)) for r in b.sheet("Updates").rows]


def test_gr_now_yes_is_proposed():
    ups = updates(book([], [po(delivered="1000.00")], rows=[trow(5, gr="No")]))
    assert [(u["Field"], u["Old value"], u["New value"], u["Tracker row"]) for u in ups] == [
        ("GR", "No", "Yes", 5)]
    assert ups[0]["Evidence"]


def test_a_yes_is_never_lowered():
    assert updates(book([], [po(delivered="1000.00")], rows=[trow(5, gr="Yes")])) == []
    b = book([], [po(delivered="10.00")], rows=[trow(5, gr="Yes")])
    assert updates(b) == []
    fy = [r for r in b.sheet("For You").rows if r[4] == 5]
    assert fy and "tracker says GR = Yes" in fy[0][3]


def test_new_or_changed_variance_is_proposed():
    b = book([], [po(delivered="99.80")], rows=[trow(5, gr="Yes")])
    assert [(u["Field"], u["Old value"], u["New value"]) for u in updates(b)] == [
        ("GR Variance", None, D("-0.20"))]
    b = book([], [po(delivered="99.80")], rows=[trow(5, gr="Yes", gr_variance=D("-0.10"))])
    assert updates(b)[0]["Old value"] == D("-0.10")
    b = book([], [po(delivered="99.80")], rows=[trow(5, gr="Yes", gr_variance=D("-0.20"))])
    assert updates(b) == []


def test_requisition_that_became_a_po_is_proposed():
    conv = [PrConversion(company="1391", pr="2000000001", po=PO1)]
    b = book([], [po(delivered="1000.00")], rows=[trow(5, gr="Yes", pr_po="PR 2000000001")],
             conversions=conv)
    assert [(u["Field"], u["Old value"], u["New value"]) for u in updates(b)] == [
        ("PR/PO", "PR 2000000001", PO1)]


# --- Variances ----------------------------------------


def variances(b):
    heads = [c.header for c in b.sheet("Variances").columns]
    return [dict(zip(heads, r, strict=True)) for r in b.sheet("Variances").rows]


def test_variances_arithmetic_to_the_cent():
    # a new invoice alone on its PO: 99.00 open of 300.00 needed
    b = book([item(amount=D("300.00"), printed_pos=(PO2,))],
             [po(PO2, delivered="99.00")])
    (v,) = variances(b)
    assert v["Row"] == "new" and v["Net amount"] == D("300.00") and v["Open GR"] == D("99.00")
    assert v["Shortfall"] == D("201.00") and v["Shortfall %"] == D("67.00")
    assert v["Within tolerance"] == "no" and v["PO"] == PO2


def test_variance_within_tolerance_and_percent_rounding():
    b = book([], [po(delivered="99.67")], rows=[trow(5, gr="No", amount="100.00")])
    (v,) = variances(b)
    assert v["Row"] == "5" and v["Shortfall"] == D("0.33") and v["Shortfall %"] == D("0.33")
    assert v["Within tolerance"] == "yes"


def test_zero_net_amount_does_not_crash():
    b = book([item(amount=D("0.00"))], [po()], rows=[trow(5, amount="0.00")])
    assert variances(b) == []


def test_covered_invoices_are_not_in_variances():
    assert variances(book([item()], [po(delivered="1000.00")])) == []


# --- For You ----------------------------------------


def test_for_you_lists_stops_held_and_other_group():
    stop = item("S1", printed_pos=(), flags=(flag("stop", "Totals do not add up."),))
    held = item("H1", status="hold", printed_pos=(),
                flags=(flag("stop", "Cannot be named and filed."),))
    other = item("O1", company=None, printed_pos=(),
                 flags=(flag("stop", "Billed to another company.", "bill_to_other_group"),))
    b = book([item("F1"), stop, held, other], [po()])
    rows = b.sheet("For You").rows
    texts = [r[3] for r in rows]
    assert any("Totals do not add up" in t for t in texts)
    assert any(t.startswith("Held") for t in texts)
    assert any("another company of the group" in t for t in texts)
    assert not any(r[2] == "Northwind Inv. F1" for r in rows)
    assert len(b.sheet("New Rows").rows) == 3  # the held one is not a new row


def test_for_you_order_stops_then_money_then_rest_and_extra_items_kept():
    stop = item("S1", flags=(flag("stop", "bad"),))
    extra = [
        ForYouItem(source="sweep", kind="k1", company="1391", subject="a file", text="move it"),
        ForYouItem(source="posted", kind="k2", company="1391", subject="posted", text="in SAP"),
        ForYouItem(source="stamp", kind="k3", company=None, subject="s", text="stamp it"),
    ]
    b = book([stop], [po(delivered="10.00")], rows=[trow(5, gr="Yes")], extra_items=extra)
    sources = [r[0] for r in b.sheet("For You").rows]
    assert sources[0] == "Invoice checks"
    assert sources.index("GR matching") < sources.index("Folder sweep")
    assert sources.index("Already posted in SAP") < sources.index("Folder sweep")
    assert sources[-2:] == ["Folder sweep", "Stamping"]


def test_missing_tracker_columns_are_listed():
    b = book([], [po()], missing=("Requestor",))
    assert any("Requestor" in r[3] for r in b.sheet("For You").rows)


# --- the other sheets ----------------------------------------


def test_chase_list_is_header_only_and_run_log_holds_the_lines():
    b = book([], [po()], log_lines=["one", "two"])
    chase = b.sheet("Chase List")
    assert chase.rows == () and "later step" in chase.note
    assert chase.columns[0].header == "Date Received"
    assert [r[0] for r in b.sheet("Run Log").rows] == ["one", "two"]
    assert [s.name for s in b.sheets] == [
        "New Rows", "Updates", "Variances", "For You", "Chase List", "Run Log"]


def test_only_new_invoices_get_rows():
    b = book([item(), item("R1", status="repeat"), item("K1", status="known")], [po()])
    assert len(new_rows(b)) == 1


@pytest.mark.parametrize("text", ["=1+1", "+5", "-5", "@x"])
def test_formula_like_text_stays_in_the_model_unchanged(text):
    assert only(book([item(vendor=text)], [po()]))["Vendor Name"] == text


# --- the review's fixes: no wrong Yes ---------------------------------------------------------


def _dated(day, **over):
    return dict(invoice_date=day, carriers=(Carrier("r", "a", f"{day}T09:00:00"),), **over)


def test_an_older_new_invoice_does_not_take_a_receipt_the_team_gave_a_tracker_row():
    row5 = trow(5, gr="Yes", amount="1000.00", status="Ready",
                invoice_date=date(2026, 11, 10), date_received=date(2026, 11, 10))
    new = item(amount=D("1000.00"), **_dated(date(2026, 11, 1)))
    b = book([new], [po(delivered="1000.00")], rows=[row5])
    r = only(b)
    assert r["GR"] == "No" and r["GR Variance"] is None
    assert "is also used by tracker row 5" in r["Agent Notes"]
    fy = b.sheet("For You").rows
    assert any("is also used by tracker row 5" in x[3] for x in fy)
    # the tracker row is judged alone: still Yes, nothing proposed, nothing flagged
    assert updates(b) == []
    assert not any(x[4] == 5 for x in fy)


def test_an_exact_amount_new_invoice_does_not_take_the_receipt_either():
    row5 = trow(5, gr="Yes", amount="600.00", status="Ready",
                invoice_date=date(2026, 11, 10), date_received=date(2026, 11, 10))
    new = item(amount=D("1000.00"), **_dated(date(2026, 11, 10)))
    b = book([new], [po(delivered="1000.00")], rows=[row5])
    assert only(b)["GR"] == "No"
    assert updates(b) == []


def test_a_new_invoice_with_ample_receipt_and_no_open_rows_still_gets_yes():
    assert only(book([item()], [po(delivered="1000.00")]))["GR"] == "Yes"
    other = trow(5, gr="Yes", pr_po=PO2, status="Ready")
    b = book([item()], [po(delivered="1000.00"), po(PO2)], rows=[other])
    assert only(b)["GR"] == "Yes"  # the tracker row is on another PO


def test_a_stopped_invoice_never_gets_yes_and_the_reason_is_in_the_notes():
    stopped = item(flags=(flag("stop", "SAP already holds this invoice.", "posted_in_sap"),))
    b = book([stopped], [po(delivered="1000.00")])
    r = only(b)
    assert r["GR"] == "No" and r["GR Variance"] is None
    assert "Stop: SAP already holds this invoice." in r["Agent Notes"]
    assert any("SAP already holds" in x[3] for x in b.sheet("For You").rows)


@pytest.mark.parametrize("code", ["duplicate_tracker_probable", "posted_in_sap_probable"])
def test_a_probable_duplicate_flag_blocks_yes(code):
    b = book([item(flags=(flag("flag", "Looks like a copy.", code),))],
             [po(delivered="1000.00")])
    assert only(b)["GR"] == "No"
    assert any(x[0] == "Invoice checks" and "Looks like a copy" in x[3]
               for x in b.sheet("For You").rows)
    plain = item(flags=(flag("flag", "meh", "other_code"),))
    assert only(book([plain], [po(delivered="1000.00")]))["GR"] == "Yes"


def test_a_stopped_credit_memo_changes_no_tracker_row_update():
    cm = item("CM1", document_type="credit_memo", amount=D("-100.00"),
              flags=(flag("stop", "Check this credit memo."),))
    lines = [po(delivered="1000.00")]
    rows = [trow(5, gr="No")]
    assert updates(book([cm], lines, rows=rows)) == updates(book([], lines, rows=rows))
    assert updates(book([], lines, rows=rows)) != []


# --- headers ------------------------------------------------------------------------------------


def test_headers_match_without_regard_to_case_or_spacing():
    headers = ["Vendor  Name", "Invoice date", "AMOUNT", " Company ", "Age"]
    r = new_rows(book([item()], [po()], headers=headers))[0]
    assert r["Vendor  Name"] == "Northwind" and r["AMOUNT"] == D("100.00")
    assert r["Invoice date"] == date(2026, 11, 10) and r[" Company "] == "1391 - US"


def test_without_age_the_block_stops_at_the_first_formula_header():
    headers = [h for h in BETA if h != "Age"]
    heads = [c.header for c in book([item()], [po()], headers=headers).sheet("New Rows").columns]
    assert "Aging Range" not in heads and "Status" not in heads
    assert heads[heads.index("SAP Payment #") + 1] == RULES.new_rows.separator_header


def test_no_formula_header_at_all_means_no_block_and_one_item():
    b = book([item()], [po()], headers=["Vendor Name", "Amount", "Whatever"])
    heads = [c.header for c in b.sheet("New Rows").columns]
    assert heads == [RULES.new_rows.separator_header, *RULES.new_rows.not_pasted]
    assert len([x for x in b.sheet("For You").rows if "formula column" in x[3]]) == 1


def test_a_known_field_without_a_column_is_listed_once():
    headers = [h for h in BETA if h not in ("GL", "WBS/Cost Center")]
    b = book([item()], [po()], headers=headers)
    found = [x for x in b.sheet("For You").rows if "no column for" in x[3]]
    assert len(found) == 1 and "GL" in found[0][3] and "WBS/Cost Center" in found[0][3]


# --- other fixes ----------------------------------------------------------------------------------


def test_date_received_uses_the_laptops_local_day():
    from datetime import datetime
    stamp = "2026-11-12T23:30:00+00:00"
    it = item(carriers=(Carrier("a", "x", stamp),))
    expected = datetime.fromisoformat(stamp).astimezone().date()
    assert only(book([it], [po()]))["Date Received"] == expected


def test_nothing_received_leaves_the_variance_blank_and_says_so():
    b = book([item()], [po(delivered="0.00")], rows=[trow(5, gr="No")])
    r = only(b)
    assert r["GR"] == "No" and r["GR Variance"] is None
    assert f"No goods receipt yet on PO {PO1}." in r["Agent Notes"]
    assert updates(b) == [] and variances(b) == []


def test_a_part_receipt_is_still_a_variance():
    b = book([item()], [po(delivered="60.00")])
    assert only(b)["GR Variance"] == D("-40.00")
    assert [v["Open GR"] for v in variances(b)] == [D("60.00")]


# --- the lone-PO rule ---------------------------------------------------------------------------

PO3 = "4500000003"
N1 = date(2026, 11, 1)
N10 = date(2026, 11, 10)


def _open_row(n=5, **over):
    base = dict(gr="Yes", amount="1000.00", status="Ready", invoice_date=N10,
                date_received=N10)
    return trow(n, **(base | over))


def _alone(**over):
    return item(amount=D("1000.00"), **_dated(N1, **over))


def test_unclear_tracker_row_on_two_pos_still_holds_the_new_invoice():
    lines = [po(delivered="1000.00"), po(PO2, delivered="0.00")]
    for team in ("", "Partial", "Yes"):
        row = _open_row(gr=team, pr_po=f"{PO1} / {PO2}")
        b = book([_alone()], lines, rows=[row])
        r = only(b)
        assert r["GR"] == "No" and r["GR Variance"] is None, team
        assert "also used by tracker row 5" in r["Agent Notes"]
        assert any("tracker row 5" in x[3] for x in b.sheet("For You").rows)


def test_tracker_row_with_blank_vendor_or_half_readable_cell_holds_it():
    for row in (_open_row(gr="No", vendor_id=None), _open_row(gr="", pr_po=f"{PO1} / see email")):
        assert only(book([_alone()], [po(delivered="1000.00")], rows=[row]))["GR"] == "No"


def test_aws_split_invoice_is_held_when_one_of_its_pos_is_touched():
    aws = Split(state="ok", per_po=(PoAmount(po=PO1, amount=D("300.00"), accounts=("1",)),
                                    PoAmount(po=PO2, amount=D("700.00"), accounts=("2",))))
    row = _open_row(gr="", pr_po=PO2, amount="700.00", vendor_id=None)
    it = _alone(pr_po=f"{PO1} / {PO2}", aws=aws)
    b = book([it], [po(delivered="300.00"), po(PO2, delivered="700.00")], rows=[row])
    assert only(b)["GR"] == "No"
    assert only(book([it], [po(delivered="300.00"), po(PO2, delivered="700.00")]))["GR"] == "Yes"


def test_an_open_row_the_matching_cannot_match_still_holds_it():
    row = _open_row().model_copy(update={"amount": None})
    assert only(book([_alone()], [po(delivered="1000.00")], rows=[row]))["GR"] == "No"
    row = _open_row().model_copy(update={"company": None})
    assert only(book([_alone()], [po(delivered="1000.00")], rows=[row]))["GR"] == "No"


def test_a_stopped_credit_memo_does_not_pair_with_a_new_invoice_into_yes():
    cm = item("CM1", document_type="credit_memo", amount=D("-200.00"),
              flags=(flag("stop", "Billed to another group company."),), **_dated(N10))
    inv = item("INV-9", amount=D("1000.00"), **_dated(N10))
    for r in new_rows(book([cm, inv], [po(delivered="800.00")])):
        assert r["GR"] == "No", r["Invoice #"]
    assert only(book([inv], [po(delivered="800.00")]))["GR"] in ("Yes", "Partial", "No")


def test_an_unflagged_credit_memo_does_not_pair_with_a_blocked_invoice():
    cm = item("CM1", document_type="credit_memo", amount=D("-200.00"), **_dated(N10))
    inv = item("INV-9", amount=D("1000.00"), **_dated(N10),
               flags=(flag("flag", "Looks like tracker row 7.", "duplicate_tracker_probable"),))
    for r in new_rows(book([cm, inv], [po(delivered="800.00")])):
        assert r["GR"] == "No", r["Invoice #"]


def test_two_new_invoices_on_one_po_are_both_held():
    a = item("A", amount=D("100.00"), **_dated(N1))
    b2 = item("B", amount=D("100.00"), **_dated(N10))
    b = book([a, b2], [po(delivered="1000.00")])
    assert [r["GR"] for r in new_rows(b)] == ["No", "No"]
    assert "invoice B" in new_rows(b)[0]["Agent Notes"]


def test_requisition_rows_hold_the_new_invoice():
    row = _open_row(pr_po="PR 2000000001")
    assert only(book([_alone()], [po(delivered="1000.00")], rows=[row]))["GR"] == "No"
    conv = [PrConversion(company="1391", pr="2000000001", po=PO1)]
    b = book([_alone()], [po(delivered="1000.00")], rows=[row], conversions=conv)
    assert only(b)["GR"] == "No" and "tracker row 5" in only(b)["Agent Notes"]
    # a converted requisition on another PO does not touch this one
    conv = [PrConversion(company="1391", pr="2000000001", po=PO2)]
    assert only(book([_alone()], [po(delivered="1000.00"), po(PO2)], rows=[row],
                     conversions=conv))["GR"] == "Yes"  # PO1 is alone: row 5 is on PO2


def test_a_row_of_the_same_vendor_that_cannot_become_pos_holds_it_others_do_not():
    same = _open_row(gr="No", pr_po="No")
    assert only(book([_alone()], [po(delivered="1000.00")], rows=[same]))["GR"] == "No"
    other = _open_row(gr="No", pr_po="No", vendor_id="999")
    assert only(book([_alone()], [po(delivered="1000.00")], rows=[other]))["GR"] == "Yes"
    elsewhere = _open_row(gr="No", pr_po="No", company="1320")
    assert only(book([_alone()], [po(delivered="1000.00")], rows=[elsewhere]))["GR"] == "Yes"


def test_recorded_paid_and_na_rows_do_not_hold_a_new_invoice():
    for status in ("Recorded", "Paid", "N/A"):
        row = _open_row(status=status)
        assert only(book([_alone()], [po(delivered="1000.00")], rows=[row]))["GR"] == "Yes"
    blank = _open_row(status=None)
    assert only(book([_alone()], [po(delivered="1000.00")], rows=[blank]))["GR"] == "No"


def test_a_new_invoice_alone_on_a_po_with_ample_receipt_is_yes():
    assert only(book([_alone()], [po(delivered="2000.00")]))["GR"] == "Yes"


def test_held_and_blocked_new_invoices_are_not_in_variances():
    row = _open_row(gr="No")
    held = book([item(amount=D("300.00"), **_dated(N1))], [po(delivered="99.00")], rows=[row])
    assert [v for v in variances(held) if v["Row"] == "new"] == []
    stopped = item(amount=D("300.00"), flags=(flag("stop", "bad"),))
    assert variances(book([stopped], [po(delivered="99.00")])) == []


def test_receipt_taken_by_older_invoices_is_named():
    row = _open_row(invoice_date=N1, date_received=N1)
    b = book([item(amount=D("1000.00"), **_dated(N10))], [po(delivered="1000.00")], rows=[row])
    notes = only(b)["Agent Notes"]
    assert f"The goods receipt on PO {PO1} is taken by older invoices (OLD-5)." in notes
    assert "No goods receipt yet" not in notes


def test_split_invoice_names_the_pos_with_nothing_received():
    aws = Split(state="ok", per_po=(PoAmount(po=PO1, amount=D("300.00"), accounts=("1",)),
                                    PoAmount(po=PO2, amount=D("700.00"), accounts=("2",))))
    it = _alone(pr_po=f"{PO1} / {PO2}", aws=aws)
    b = book([it], [po(delivered="0.00"), po(PO2, delivered="500.00")])
    r = only(b)
    assert f"Nothing received on PO {PO1}." in r["Agent Notes"]
    assert r["GR Variance"] is not None  # PO2 has some receipt: the variance stays
