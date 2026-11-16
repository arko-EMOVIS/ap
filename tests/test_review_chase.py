"""The Chase List sheet and the suggestions in the review workbook. Made-up data only."""

from __future__ import annotations

from datetime import date
from decimal import Decimal as D

import openpyxl

from apagent.io.review_book import render
from apagent.remind_rules import load_remind
from apagent.review_run import assemble
from apagent.review_sheet import new_key
from apagent.rules import load_matching
from review_fixtures import (
    COMPANIES,
    PO1,
    RULES,
    TODAY,
    exports,
    item,
    new_rows,
    planned_for,
    po,
    tracker,
    trow,
)

REMIND = load_remind()


def build(rows=(), lines=(), items=(), **kw):
    return assemble(
        tracker=tracker(rows), exports=exports(lines), items=list(items),
        planned=[planned_for(i) for i in items], companies=COMPANIES, matching=load_matching(),
        rules=RULES, today=TODAY, **kw,
    )


def as_dicts(sheet) -> list[dict]:
    heads = [c.header for c in sheet.columns]
    return [dict(zip(heads, r, strict=True)) for r in sheet.rows]


# --- the Chase List sheet --------------------------------------------------------------------


def test_without_remind_rules_the_sheet_stays_header_only():
    chase = build([trow(3, pr_po="No")]).sheet("Chase List")
    assert chase.rows == () and "later step" in chase.note


def test_chase_columns_are_the_paste_block_one_empty_column_then_the_added_ones():
    b = build([trow(3, pr_po="No", requestor="Dana Lee")], remind_rules=REMIND)
    sheet = b.sheet("Chase List")
    heads = [c.header for c in sheet.columns]
    assert heads[:17] == list(REMIND.workbook.fallback_headers)
    assert heads[17:] == ["", "Owner", "Owner is", "Missing", "What to do", "Days waiting",
                          "30+ days", "Tracker row"]
    (row,) = as_dicts(sheet)
    assert row["Owner"] == "Dana Lee" and row["Owner is"] == "Requestor"
    assert row["Missing"] == "PO" and row["Tracker row"] == 3
    assert row["Days waiting"] == 15 and row["30+ days"] is None  # received Nov 1
    assert row[""] is None


def test_the_paste_block_takes_the_reminder_workbooks_header():
    cells = (("Vendor Name", "Oldvendor"), ("Date Received", date(2026, 10, 1)),
             ("Amount", D("100.00")))
    b = build([trow(3, pr_po="No", cells=cells, date_received=date(2026, 10, 1))],
              remind_rules=REMIND,
              paste_headers=["Vendor Name", "Ship To", "Date Received", "Amount",
                             "# of Follow-Up Attempts"])
    sheet = b.sheet("Chase List")
    assert [c.header for c in sheet.columns][:5] == [
        "Vendor Name", "Ship To", "Date Received", "Amount", "# of Follow-Up Attempts"]
    (row,) = as_dicts(sheet)
    assert row["Vendor Name"] == "Oldvendor" and row["Ship To"] is None
    assert row["Date Received"] == date(2026, 10, 1) and row["Amount"] == D("100.00")
    assert row["30+ days"] == "30+"
    kinds = {c.header: c.kind for c in sheet.columns}
    assert kinds["Date Received"] == "date" and kinds["Amount"] == "money"
    assert kinds["# of Follow-Up Attempts"] == "int" and kinds["Days waiting"] == "int"
    assert any(i[0] == "GR matching" and "Ship To" in i[3] for i in b.sheet("For You").rows)


def test_recorded_paid_ready_and_review_rows_never_appear():
    rows = [trow(n, status=s, pr_po="No") for n, s in
            enumerate(["Recorded", "Paid", "Ready", "Review", "N/A"], start=3)]
    rows.append(trow(9, status="Pending", pr_po="No"))
    sheet = build(rows, [po()], remind_rules=REMIND).sheet("Chase List")
    assert [r["Tracker row"] for r in as_dicts(sheet)] == [9]


def test_an_empty_chase_list_says_so_and_the_run_log_counts():
    b = build([trow(3, status="Paid")], remind_rules=REMIND)
    sheet = b.sheet("Chase List")
    assert sheet.rows == () and sheet.note == "Nothing is due a reminder today."
    log = [r[0] for r in b.sheet("Run Log").rows]
    assert any(line.startswith("Chase list: 0 to remind") for line in log)


def test_a_row_chased_too_recently_is_counted_in_the_run_log_only():
    b = build([trow(3, pr_po="No", follow_up_date=TODAY)], remind_rules=REMIND)
    assert b.sheet("Chase List").rows == ()
    assert any("1 not due yet" in r[0] for r in b.sheet("Run Log").rows)


def test_stale_exports_chase_with_the_trackers_gr_and_no_receiver():
    b = build([trow(3, gr="No")], [po(delivered="0.00")], remind_rules=REMIND)
    fresh = as_dicts(b.sheet("Chase List"))[0]
    assert fresh["Owner"] == "pat" and fresh["Owner is"] == "PO receiver"
    from review_fixtures import exports as make_exports
    stale = assemble(
        tracker=tracker([trow(3, gr="No")]),
        exports=make_exports([po(delivered="0.00")], saved=date(2026, 11, 10)), items=[],
        planned=[], companies=COMPANIES, matching=load_matching(), rules=RULES, today=TODAY,
        remind_rules=REMIND)
    row = as_dicts(stale.sheet("Chase List"))[0]
    assert row["Owner"] == "Check" and "not checked against SAP" in row["What to do"]


def test_chase_list_items_reach_for_you():
    b = build([trow(3, pr_po="see Bob")], [po()], remind_rules=REMIND)
    assert any("could not be read" in r[3] and r[4] == 3 for r in b.sheet("For You").rows)


def test_the_chase_sheet_is_written_with_dates_and_an_empty_column(tmp_path):
    b = build([trow(3, pr_po="No", requestor="=SUM(A1)")], remind_rules=REMIND)
    data = render(b, RULES.formats)
    path = tmp_path / "out.xlsx"
    path.write_bytes(data)
    ws = openpyxl.load_workbook(path)["Chase List"]
    assert ws.cell(row=1, column=18).value in (None, "")
    assert ws.cell(row=2, column=1).value == date(2026, 11, 1) or str(
        ws.cell(row=2, column=1).value).startswith("2026-11-01")
    assert ws.cell(row=2, column=13).value == "=SUM(A1)" and ws.cell(
        row=2, column=13).data_type == "s"  # text from the tracker stays text


# --- suggestions -----------------------------------------------------------------------------


def test_a_suggestion_for_a_new_invoice_goes_only_to_agent_suggestion():
    it = item()
    plain = new_rows(build([], [po()], items=[it]))[0]
    b = build([], [po()], items=[it], suggestions={new_key(it): "Probably PO 4500000009"})
    row = new_rows(b)[0]
    assert row["Agent Suggestion"] == "Probably PO 4500000009"
    changed = {k for k in row if row[k] != plain[k]}
    assert changed == {"Agent Suggestion"}
    assert row["PR/PO"] == plain["PR/PO"] and row["GR"] == plain["GR"]


def test_a_suggestion_is_added_to_the_rows_existing_for_you_item():
    # The tracker says Yes but nothing is received: the matching raises an item for row 3.
    rows = [trow(3, gr="Yes", amount="1000.00")]
    lines = [po(delivered="0.00")]
    plain = [r for r in build(rows, lines).sheet("For You").rows if r[4] == 3]
    b = build(rows, lines, suggestions={"row3": "PO 4500000009 fits"})
    mine = [r for r in b.sheet("For You").rows if r[4] == 3]
    assert len(mine) == len(plain) == 1
    assert mine[0][3] == plain[0][3] + " Claude suggests: PO 4500000009 fits"


def test_a_suggestion_for_a_row_with_no_item_gets_its_own_item_and_changes_no_cell():
    rows = [trow(3, gr="No", amount="100.00")]
    lines = [po(delivered="1000.00")]
    assert [r for r in build(rows, lines).sheet("For You").rows if r[4] == 3] == []
    b = build(rows, lines, suggestions={"row3": "Check PO 4500000009"})
    mine = [r for r in b.sheet("For You").rows if r[4] == 3]
    assert len(mine) == 1 and mine[0][3] == "Claude suggests: Check PO 4500000009"
    assert b.sheet("Updates").rows == build(rows, lines).sheet("Updates").rows
    assert PO1 not in str(b.sheet("New Rows").rows)


def test_a_suggestion_with_an_unknown_key_changes_nothing():
    rows = [trow(3, gr="No", amount="100.00")]
    plain = build(rows, [po()])
    b = build(rows, [po()], suggestions={"row99": "x", "new-zzz": "y"})
    assert b == plain
