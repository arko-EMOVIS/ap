"""Matching the tracker's open rows and comparing with the GR column. Made-up data."""

from datetime import date, datetime
from decimal import Decimal as D

from apagent.exports import ExportSet, FileReport, GrLine, PoLine, PrConversion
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


def exports(lines, conversions=(), saved=TODAY, problems=(), gr_lines=()):
    files = tuple(
        FileReport(kind=k, file_name=f"{k}.xlsx", modified=datetime(saved.year, saved.month,
                   saved.day, 9), rows_read=0, other_companies=0, duplicates_dropped=0,
                   rows_kept=0, rejected=())
        for k in ("po_list", "material_documents", "requisitions", "minor_purchasing")
    )
    return ExportSet(po_lines=tuple(lines), gr_lines=tuple(gr_lines),
                     conversions=tuple(conversions),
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


def test_closed_credit_memo_rows_and_only_those_are_passed_as_recorded(monkeypatch):
    import apagent.match_run as match_run

    seen = {}
    real = match_run.match_invoices

    def spy(*args, **kwargs):
        seen["recorded"] = kwargs["recorded_credits"]
        seen["open"] = args[0]
        return real(*args, **kwargs)

    monkeypatch.setattr(match_run, "match_invoices", spy)
    rows = [
        row(3, "No", amount="-250.00"),  # open credit memo
        row(4, "Yes", amount="-250.00", status="Recorded"),  # recorded credit memo
        row(5, "Yes", amount="-10.00", status="Paid"),  # recorded credit memo
        row(6, "Yes", amount="300.00", status="Paid"),  # recorded invoice: not a credit
        row(7, "Yes", amount="0.00", status="Paid"),  # nothing to cover: not a credit
        row(8, "Yes", amount=None, status="Paid"),  # no amount
        row(9, "Yes", amount="-5.00", status="Paid", company=None),  # no company
        row(10, "Yes", amount="-50.00", status="Paid", company="1320", gst="-10.00",
            qst=None),  # -40.00 without GST: still a credit
    ]
    run(rows, [po()])
    assert sorted(i.key for i in seen["recorded"]) == ["row10", "row4", "row5"]
    assert [i.key for i in seen["open"]] == ["row3"]
    run(rows, [po()], saved=date(2026, 11, 13))
    assert seen["recorded"] == ()


def test_a_recorded_credit_memo_takes_the_receipt_from_an_open_one():
    line = GrLine(company="1391", po=PO1, movement_type="102", amount=D("-250.00"),
                  posting_date=date(2026, 11, 28), currency="USD")
    rows = [row(3, "No", amount="-250.00"), row(4, "Yes", amount="-250.00", status="Paid")]
    _, by_row = run(rows, [po(delivered="9750.00", invoiced="10000.00")], gr_lines=[line])
    result = by_row[3].result
    assert result.gr == "No"
    assert any("recorded credit memo INV-4" in s for s in result.reasons)


def test_recorded_rows_of_another_company_or_with_a_blank_or_other_status_count():
    line = GrLine(company="1391", po=PO1, movement_type="102", amount=D("-250.00"),
                  posting_date=date(2026, 11, 28), currency="USD")
    lines = [po(delivered="9750.00", invoiced="10000.00")]
    for over in ({"company": "1280", "status": "Paid"}, {"status": ""}, {"status": None},
                 {"status": "Cancelled"}):
        rows = [row(3, "No", amount="-250.00"), row(4, "Yes", amount="-250.00", **over)]
        _, by_row = run(rows, lines, gr_lines=[line])
        result = by_row[3].result
        assert result.gr == "No", over
        assert any("recorded credit memo INV-4" in s for s in result.reasons), over


def test_requisition_that_became_a_po_is_matched():
    conv = [PrConversion(company="1391", pr="2000000001", po=PO1, status="Approved")]
    _, by_row = run([row(3, "No", pr_po="PR 2000000001")], [po()], conversions=conv)
    assert by_row[3].result.gr == "Yes" and by_row[3].verdict == "new yes"


def test_extra_invoices_share_the_open_gr_with_older_open_rows():
    from apagent.match_rules import Invoice
    extra = Invoice(key="new-1", company="1391", vendor_id="100200", invoice_number="N1",
                    invoice_date=date(2026, 11, 20), date_received=date(2026, 11, 20),
                    currency="USD", amount=D("1000.00"), pr_po=PO1)
    older = row(3, "No")  # needs 1000.00 of the 1000.00 open
    out = run_match([older], exports([po(delivered="1000.00")]), load_companies(),
                    load_matching(), TODAY, "r", extra_invoices=[extra])
    assert out.compared[0].result.gr == "Yes"
    assert [r.key for r in out.extra] == ["new-1"]
    assert out.extra[0].gr != "Yes"  # the older invoice took the open GR first


def test_no_extra_invoices_changes_nothing():
    out, by_row = run([row(3, "Yes")], [po()])
    assert out.extra == () and by_row[3].result.gr == "Yes"


def test_a_po_whose_lines_disagree_gives_no_gr_call_instead_of_a_crash():
    lines = [po(item="10"), po(item="20", supplier_id="999")]
    out, by_row = run([row(3, "Yes")], lines)
    assert out.fresh is False and PO1 in out.po_problem
    assert by_row[3].result.gr != "Yes"
