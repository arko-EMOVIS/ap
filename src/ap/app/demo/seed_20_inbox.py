"""Made-up PDFs waiting in the AP Inbox folders (six for 1391, two for 1320, and a few more that
show the form's warnings), named the way
scanners and emailed attachments name them. They are files only: nothing in the database
points at them until a person adds them (the Inbox screen, AP_Design.md §5.2)."""

from __future__ import annotations

import os
from datetime import datetime, time, timedelta
from decimal import Decimal

from ap.app.demo import DemoContext

# (company, file name, vendor, invoice number, days before today, amount, currency, PO)
WAITING = [
    ("1391", "Invoice_88123.pdf", "Made Up Cloud", "88123", 1, "2140.00", "USD", "4510023311"),
    ("1391", "Scan 2026-11-20 0912.pdf", "Example Freight Co.", "F-20931", 3, "785.60", "USD",
     None),
    ("1391", "INV-55120 Placeholder Labs.pdf", "Placeholder Labs", "55120", 2, "12950.00",
     "USD", "4510029876"),
    ("1391", "statement november.pdf", "Demo Telecom", "DT-1182", 4, "356.18", "USD", None),
    ("1391", "Fwd Invoice attached.pdf", "Mockingbird Services", "MS-4410", 0, "4800.00",
     "USD", "4510031200"),
    ("1391", "Pretend Power 10-2026.pdf", "Pretend Power & Light", "PPL-77801", 5, "1932.47",
     "USD", None),
    ("1320", "Facture 3391.pdf", "Fictional Fasteners", "3391", 1, "2614.33", "CAD",
     "4510027744"),
    ("1320", "Invoice 0045 Fabricated Furniture.pdf", "Fabricated Furniture", "0045", 6,
     "8120.00", "CAD", None),
]


# Files that show the form's warnings: a vendor not in the list, a credit memo, a date in the
# future (a typo on the invoice), and one already in the record (made from an existing invoice).
SPECIAL = [
    ("1391", "Brand New Vendor invoice 7.pdf", "Brand New Vendor Ltd.", "BNV-7", 2, "1180.00",
     "USD", None),
    ("1391", "Credit note 3312.pdf", "Sample Supplies Ltd.", "CN-3312", 3, "-412.50", "USD",
     "4510025501"),
    ("1320", "Future dated 9917.pdf", "Fictional Fasteners", "9917", -20, "955.10", "CAD", None),
]


def _added(path, day) -> None:
    """The file's date added is its modified time: make it the day it 'arrived'."""
    stamp = datetime.combine(day, time(9, 30)).timestamp()
    os.utime(path, (stamp, stamp))


def seed(ctx: DemoContext) -> None:
    for company, name, vendor, number, back, amount, currency, po in WAITING + SPECIAL:
        path = ctx.make_pdf(ctx.inbox_dir(company) / name, vendor=vendor, invoice_no=number,
                            invoice_date=ctx.today - timedelta(days=back + 3),
                            amount=Decimal(amount), currency=currency, po=po)
        _added(path, ctx.today - timedelta(days=max(back, 0)))
    # a second copy of an invoice that is already in the record: the form warns "possible duplicate"
    for inv in ctx.store.iter_invoices():
        if (inv.company == "1391" and inv.vendor_name and inv.invoice_number and inv.amount
                and inv.invoice_date and inv.status.value != "Void"):
            path = ctx.make_pdf(
                ctx.inbox_dir("1391") / "Resend 2nd copy.pdf", vendor=inv.vendor_name,
                invoice_no=inv.invoice_number, invoice_date=inv.invoice_date,
                amount=inv.amount, currency=inv.currency or "USD")
            _added(path, ctx.today)
            break
