"""The already-posted report over tracker rows. Made-up data."""

from datetime import date, datetime
from decimal import Decimal as D

from apagent.io.tracker import TrackerRow
from apagent.posted_run import run_posted
from apagent.vendor_items import VendorItem, VendorItems, VendorItemsFileReport


def row(n, number, amount="500.00", status="Paid", **over):
    base = {
        "row": n, "company": "1391", "vendor_id": "100200", "vendor_name": "Acme",
        "invoice_number": number, "currency": "USD", "amount": D(amount), "status": status,
    }
    return TrackerRow.model_validate(base | over)


def item(reference, amount="-500.00", doc="5500000001", **over):
    base = {
        "company": "1391", "supplier_id": "100200", "document_number": doc,
        "document_type": "RE", "reference": reference, "text": "", "amount": D(amount),
        "currency": "USD", "posting_date": date(2026, 10, 5),
    }
    return VendorItem.model_validate(base | over)


def loaded(*items, saved=datetime(2026, 11, 14, 22, 0)):
    report = VendorItemsFileReport(file_name="1391 Vendor Items.xlsx", modified=saved,
                                   rows_read=len(items), other_companies=0, other_types=0,
                                   duplicates_dropped=0, rows_kept=len(items), rejected=())
    return VendorItems(items=items, files=(report,))


def test_counts_split_by_open_and_closed_and_only_found_rows_are_listed():
    rows = [
        row(2, "A-1"),                                  # closed, posted
        row(3, "B-1", status="Pending"),                # open, posted
        row(4, "C-1", amount="9.00", status="Ready"),   # open, probable (other amount)
        row(5, "D-1"),                                  # closed, not found
        row(6, "E-1", status="Review"),                 # open, not found
        row(7, "", status="Paid"),                      # no number: skipped
        row(8, "F-1", vendor_id=None),                  # no vendor: skipped
    ]
    items = loaded(
        item("A-1", doc="5500000001"), item("B-1", doc="5500000002"),
        item("C-1", doc="5500000003"),
    )
    out = run_posted(rows, items)
    assert out.saved == date(2026, 11, 14)
    assert out.checked == 5 and out.skipped == (7, 8)
    assert (out.closed.posted, out.closed.probable, out.closed.none) == (1, 0, 1)
    assert (out.open.posted, out.open.probable, out.open.none) == (1, 1, 1)
    assert [r.row for r in out.rows] == [2, 3, 4]
    pending = out.rows[1]
    assert pending.is_open and pending.strength == "posted"
    assert pending.findings[0].document_number == "5500000002"
    assert (pending.company, pending.vendor_name, pending.invoice_number) == (
        "1391", "Acme", "B-1")
    assert (pending.amount, pending.status) == (D("500.00"), "Pending")
    assert out.rows[2].strength == "probable"


def test_no_vendor_items_file_says_nothing():
    out = run_posted([row(2, "A-1")], VendorItems())
    assert out.saved is None and out.rows == () and out.checked == 0
    assert (out.open.none, out.closed.none) == (0, 0)


def test_other_company_is_not_looked_at():
    out = run_posted([row(2, "A-1", company="1320")], loaded(item("A-1")))
    assert out.rows == () and out.closed.none == 1
