"""Matching the tracker's open rows and comparing with the GR column. Made-up data."""

from datetime import date, datetime
from decimal import Decimal as D

from apagent.exports import ExportSet, FileReport, PoLine, PrConversion
from apagent.io.tracker import TrackerRow
from apagent.match_run import run_match
from apagent.rules import load_companies, load_matching

TODAY = date(2026, 11, 14)
PO1, PO2 = "4500000001", "4500000002"


def row(n, gr, pr_po=PO1, amount="1000.00", status="Pending", **over):
    base = {
        "row": n, "company": "1391", "vendor_id": "100200", "vendor_name": "Northwind",
        "invoice_number": f"INV-{n}", "invoice_date": date(2026, 11, n % 28 + 1),
        "date_received": date(2026, 11, n % 28 + 1), "currency": "USD",
        "amount": None if amount is None else D(amount),
        "pr_po": pr_po, "gr": gr, "status": status,
    }
    return TrackerRow.model_validate(base | over)


def exports(lines, conversions=(), saved=TODAY, problems=()):
    files = tuple(
        FileReport(kind=k, file_name=f"{k}.xlsx", modified=datetime(saved.year, saved.month,
                   saved.day, 9), rows_read=0, other_companies=0, duplicates_dropped=0,
                   rows_kept=0, rejected=())
        for k in ("po_list", "material_documents", "requisitions", "minor_purchasing")
    )
    return ExportSet(po_lines=tuple(lines), gr_lines=(), conversions=tuple(conversions),
                     files=files, problems=tuple(problems), as_of=saved)


def po(number=PO1, delivered="1000.00", **over):
    base = {
        "company": "1391", "po": number, "item": "10", "supplier_id": "100200",
        "currency": "USD", "delivered": delivered, "invoiced": "0.00", "net_value": "9000.00",
        "to_invoice": "9000.00", "status": "Approved",
    }
    return PoLine.model_validate(base | over)


def run(rows, lines, **kw):
    out = run_match(rows, exports(lines, **kw), load_companies(), load_matching(), TODAY, "r")
    return out, {c.row.row: c for c in out.compared}


def test_only_rows_not_recorded_yet_are_matched():
    rows = [row(3, "Yes", status="Ready"), row(4, "Yes", status="Recorded"),
            row(5, "Yes", status="Paid"), row(6, "N/A", pr_po="N/A", status="Ready"),
            row(7, "No", status="N/A")]
    out, by_row = run(rows, [po()])
    assert sorted(by_row) == [3, 6] and out.fresh is True


def test_verdicts():
    rows = [
        row(3, "yes", pr_po=PO1),  # covered: same
        row(4, "No ", pr_po=PO2),  # covered now, team says No: new yes
        row(5, "No", pr_po="No"),  # no PO: same
        row(6, "Yes", pr_po="4500000003"),  # nothing received: stricter
        row(7, "No", pr_po="4500000004"),  # half received: for review
        row(8, "N/A", pr_po="N/A", status="Ready"),
    ]
    lines = [po(PO1), po(PO2), po("4500000003", delivered="0.00"),
             po("4500000004", delivered="500.00")]
    _, by_row = run(rows, lines)
    assert {n: c.verdict for n, c in by_row.items()} == {
        3: "same", 4: "new yes", 5: "same", 6: "stricter", 7: "for review", 8: "same",
    }
    assert by_row[3].team_gr == "Yes" and by_row[4].team_gr == "No"
    assert by_row[7].result.gr == "Partial"


def test_rows_without_company_or_amount_are_listed_not_matched():
    rows = [row(3, "No", company=None), row(4, "No", amount=None), row(5, "Yes")]
    out, by_row = run(rows, [po()])
    assert out.not_matched == (3, 4) and sorted(by_row) == [5]


def test_exports_not_saved_today_mean_no_gr_calls():
    out, by_row = run([row(3, "Yes"), row(4, "N/A", pr_po="N/A")], [po()],
                      saved=date(2026, 11, 13))
    assert out.fresh is False
    assert by_row[3].result.gr == "Unclear" and "stale_exports" in by_row[3].result.problems
    assert by_row[4].verdict == "same"
    out, by_row = run([row(3, "Yes")], [po()], problems=("PO list file not found",))
    assert out.fresh is False and by_row[3].result.gr == "Unclear"


def test_a_row_with_no_po_gets_a_question_when_the_vendor_has_open_pos():
    history = [row(20, "Yes", pr_po=PO2, status="Paid"), row(21, "Yes", pr_po=PO2, status="Paid")]
    rows = [row(3, "No", pr_po="No"), row(4, "No", pr_po="No", vendor_id="999")]
    _, by_row = run(rows + history, [po(PO1), po(PO2)])
    assert by_row[3].has_question is True  # two open POs of this vendor
    assert by_row[4].has_question is False  # this vendor has none
    out, by_row = run([row(5, "Yes")], [po()])
    assert by_row[5].has_question is False  # matched: nothing to ask


def test_requisition_that_became_a_po_is_matched():
    conv = [PrConversion(company="1391", pr="2000000001", po=PO1, status="Approved")]
    _, by_row = run([row(3, "No", pr_po="PR 2000000001")], [po()], conversions=conv)
    assert by_row[3].result.gr == "Yes" and by_row[3].verdict == "new yes"
