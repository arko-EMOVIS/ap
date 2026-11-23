"""Made-up PDFs waiting in the AP Inbox folders (six for 1391, two for 1320), named the way
scanners and emailed attachments name them. They are files only: nothing in the database
points at them until a person adds them (the Inbox screen, AP_Design.md §5.2)."""

from __future__ import annotations

from datetime import timedelta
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


def seed(ctx: DemoContext) -> None:
    for company, name, vendor, number, back, amount, currency, po in WAITING:
        ctx.make_pdf(ctx.inbox_dir(company) / name, vendor=vendor, invoice_no=number,
                     invoice_date=ctx.today - timedelta(days=back + 3), amount=Decimal(amount),
                     currency=currency, po=po)
