"""Made-up PDFs waiting in the AP Inbox folders (six for 1391, two for 1320, and a few more that
show the form's warnings), named the way
scanners and emailed attachments name them. They are files only: nothing in the database
points at them until a person adds them (the Inbox screen, AP_Design.md §5.2)."""

from __future__ import annotations

import io
import os
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal

from ap.app.demo import DemoContext
from ap.app.demo.msgfile import make_msg
from ap.app.sample import invoice_pdf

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
    seed_emails(ctx)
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


# Three made-up emails in the 1391 AP Inbox (real Outlook .msg files, written by
# ap.app.demo.msgfile): an invoice PDF with a statement spreadsheet, two invoice PDFs, and one
# with no attachment.
_HTML_ONE = (
    "<html><head><style>p{color:red}</style></head><body>"
    "<p>Hello AP team,</p><p>Please find <b>invoice 88124</b> for November hosting attached, "
    "together with our monthly <i>statement</i> of open items.</p>"
    '<table border="1" cellpadding="4"><tr><th>Item</th><th>Amount</th></tr>'
    "<tr><td>Hosting, November</td><td>$1,180.00</td></tr></table>"
    '<p>Questions? Reply to <a href="https://made-up-cloud.example/billing">our billing page</a>.'
    '</p><img src="https://tracker.example/pixel.gif" alt="logo">'
    '<script>alert("not run")</script></body></html>')


def _statement_xlsx(rows: list[list]) -> bytes:
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Open Items"
    for row in rows:
        ws.append(row)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _email(ctx: DemoContext, name: str, days_back: int, **fields) -> None:
    sent = datetime.combine(ctx.today - timedelta(days=days_back), time(14, 5), tzinfo=UTC)
    data = make_msg(sent=sent, to=["ap@example-company.test"], **fields)
    path = ctx.config.guard(ctx.inbox_dir("1391") / name)
    with path.open("xb") as fh:
        fh.write(data)
    _added(path, ctx.today - timedelta(days=days_back))


def seed_emails(ctx: DemoContext) -> None:
    day = ctx.today
    pdf_one = invoice_pdf(
        vendor="Made Up Cloud", invoice_no="88124", invoice_date=day - timedelta(days=5),
        amount=Decimal("1180.00"), currency="USD", po="4510023311",
        lines=None, bill_to="Sample Company (made up)")
    _email(ctx, "Made Up Cloud November invoice.msg", 1,
           subject="Invoice 88124 and statement for November",
           sender_name="Riley Billing", sender_address="billing@made-up-cloud.example",
           body="Hello AP team,\n\nPlease find invoice 88124 attached, with our monthly "
                "statement of open items.\n\nThank you,\nRiley (made up)",
           html=_HTML_ONE,
           attachments=[("Invoice_88124.pdf", pdf_one),
                        ("Statement November.xlsx", _statement_xlsx([
                            ["Made Up Cloud", "Statement of open items"],
                            ["Invoice", "Date", "Amount", "Status"],
                            ["88121", "2026-10-14", 2140.00, "Paid"],
                            ["88124", "2026-11-17", 1180.00, "Open"],
                            ["88126", "2026-11-19", 310.50, "Open"]]))])
    two = [("DT-2201", "412.30", 4), ("DT-2202", "96.00", 4)]
    _email(ctx, "Two invoices Demo Telecom.msg", 2,
           subject="Demo Telecom invoices DT-2201 and DT-2202",
           sender_name="Alex Accounts", sender_address="accounts@demo-telecom.example",
           body="Hi,\n\nTwo invoices this month, both attached.\n\nAlex (made up)",
           attachments=[(f"{no}.pdf", invoice_pdf(
               vendor="Demo Telecom", invoice_no=no, invoice_date=day - timedelta(days=back + 2),
               amount=Decimal(amount), currency="USD", po=None, lines=None,
               bill_to="Sample Company (made up)")) for no, amount, back in two])
    _email(ctx, "Question about last month.msg", 3,
           subject="Question about last month's payment",
           sender_name="Sam Seller", sender_address="sam@pretend-power.example",
           body="Hello,\n\nCould you tell me when invoice PPL-77790 will be paid?\n\n"
                "Sam (made up)")
