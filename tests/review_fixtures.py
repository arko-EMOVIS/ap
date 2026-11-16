"""Made-up inputs for the review workbook tests."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal as D

from apagent.answers import Confidence
from apagent.check import CheckedInvoice, Flag
from apagent.exports import ExportSet, FileReport, PoLine
from apagent.filing import Planned
from apagent.io.tracker import TrackerRead, TrackerRow
from apagent.review_rules import load_review
from apagent.review_run import assemble
from apagent.rules import load_companies, load_matching
from apagent.triage import Carrier

TODAY = date(2026, 11, 16)
PO1, PO2 = "4500000001", "4500000002"
COMPANIES = load_companies()
RULES = load_review()
BETA = list(RULES.new_rows.fallback_headers) + ["Age", "Aging Range", "Status", "File Name"]


def sha_of(text: str) -> str:
    return (text.encode().hex() * 64)[:64]


def item(number="INV-1", vendor="Northwind", status="new", **over) -> CheckedInvoice:
    fields = dict(
        sha256=sha_of(number), carriers=(Carrier("r1", "a1", "2026-11-12T09:00:00"),),
        document_type="invoice", status=status, company="1391", supplier_id="100",
        vendor_name=vendor, invoice_number=number, invoice_date=date(2026, 11, 10),
        currency="USD", currency_source="printed", amount=D("100.00"), tax=None, gst=None,
        qst=None, pr_po=None, aws=None, printed_pos=(PO1,), description="Parts",
        service_period=None, read_notes="", tracker_row=None, repeat_of=None, flags=(),
        confidence=Confidence.HIGH,
    )
    fields.update(over)
    return CheckedInvoice(**fields)


def flag(severity, text, code="x") -> Flag:
    return Flag(code=code, severity=severity, text=text)


def planned_for(it: CheckedInvoice) -> Planned:
    return Planned(
        sha256=it.sha256, checked_status=it.status, company=it.company,
        vendor_name=it.vendor_name, invoice_number=it.invoice_number,
        name=f"{it.vendor_name} Inv. {it.invoice_number}.pdf",
        target=f"1391 - Emovis US, Inc/Not Recorded/{it.vendor_name} Inv. {it.invoice_number}.pdf",
        decision="file", detail="",
    )


def po(number=PO1, delivered="1000.00", **over) -> PoLine:
    base = {
        "company": "1391", "po": number, "item": "10", "supplier_id": "100",
        "currency": "USD", "delivered": delivered, "invoiced": "0.00", "net_value": "9000.00",
        "to_invoice": "9000.00", "status": "Approved", "gl_account": "6100",
        "wbs": "", "cost_center": "CC1", "receptor": "pat",
    }
    return PoLine.model_validate(base | over)


def exports(lines, saved=TODAY, conversions=()) -> ExportSet:
    files = tuple(
        FileReport(kind=k, file_name=f"{k}.xlsx",
                   modified=datetime(saved.year, saved.month, saved.day, 9), rows_read=0,
                   other_companies=0, duplicates_dropped=0, rows_kept=0, rejected=())
        for k in ("po_list", "material_documents", "requisitions", "minor_purchasing")
    )
    return ExportSet(po_lines=tuple(lines), gr_lines=(), conversions=tuple(conversions),
                     files=files, problems=(), as_of=saved)


def trow(n, gr="No", pr_po=PO1, amount="100.00", status="Pending", **over) -> TrackerRow:
    base = {
        "row": n, "company": "1391", "vendor_id": "100", "vendor_name": "Oldvendor",
        "invoice_number": f"OLD-{n}", "invoice_date": date(2026, 11, 1),
        "date_received": date(2026, 11, 1), "currency": "USD", "amount": D(amount),
        "pr_po": pr_po, "gr": gr, "status": status, "company_label": "1391 - US",
    }
    return TrackerRow.model_validate(base | over)


def tracker(rows=(), headers=None, missing=()) -> TrackerRead:
    return TrackerRead(rows=tuple(rows), missing_columns=tuple(missing),
                       modified=datetime(2026, 11, 16, 8), headers=tuple(headers or BETA))


def book(items=(), lines=(), rows=(), headers=None, today=TODAY, saved=TODAY, planned=None,
         conversions=(), extra_items=(), log_lines=(), missing=()):
    ex = exports(lines, saved=saved, conversions=conversions)
    plans = [planned_for(i) for i in items] if planned is None else planned
    return assemble(
        tracker=tracker(rows, headers, missing), exports=ex, items=list(items), planned=plans,
        companies=COMPANIES, matching=load_matching(), rules=RULES, today=today,
        extra_items=extra_items, log_lines=log_lines,
    )


def new_rows(b) -> list[dict]:
    sheet = b.sheet("New Rows")
    heads = [c.header for c in sheet.columns]
    return [dict(zip(heads, r, strict=True)) for r in sheet.rows]
