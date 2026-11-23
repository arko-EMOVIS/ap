"""About 60 made-up invoices across every status, each with its PDF in the right folder.

The spread follows the browser mock (``ui/app/mock/invoices.js``): Pending with every flag kind
(including several-PO lines and a credit memo), Ready to Record, Recorded (SAP doc 5500…),
Paid (SAP payment 1500…) and Void; CAD for some 1320 invoices and one in EUR; one invoice whose
PDF is missing (flagged PDF Not Found, the only one without a file). Vendors and people are
invented. Status is set the way code sets it (``set_status``), with history along the way.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from ap.app.demo import DemoContext
from ap.io.store import PROGRAM
from ap.naming import pdf_file_name
from ap.record import DocumentFields, FlagCode, FlagFields, LineFields, NewInvoice, Status
from ap.rules import load_naming

VENDORS = [
    ("100101", "Made Up Cloud"), ("100102", "Sample Supplies Ltd."),
    ("100103", "Example Freight Co."), ("100104", "Placeholder Labs"),
    ("100105", "Fictional Fasteners"), ("100106", "Demo Telecom"),
    ("100107", "Test Tooling Inc."), ("100108", "Mockingbird Services"),
    ("100109", "Specimen Software GmbH"), ("100110", "Pretend Power & Light"),
    ("100111", "Imaginary Insurance"), ("100112", "Fabricated Furniture"),
]
PEOPLE = ["Pat Example", "Sam Sample", "Alex Placeholder", "Robin Testcase", "Jordan Demo"]
PAYER = "Sam Sample"
DESCS = [
    "Hosting, November", "Office supplies", "Freight to depot", "Lab consumables",
    "Fasteners, assorted", "Mobile data plan", "Tooling repair", "Managed services, Q4",
    "Licences, annual", "Electricity, October", "Liability cover", "Desks and chairs",
]
NOTES = {
    FlagCode.NO_GR: "Goods or service not received in SAP yet",
    FlagCode.NO_PO: "No PO on the invoice; ask the requestor",
    FlagCode.PR_PENDING_APPROVAL: "The PR is waiting for approval",
    FlagCode.PO_PENDING_APPROVAL: "The PO is waiting for approval",
    FlagCode.VENDOR_NOT_SET_UP: "The vendor is not set up in SAP",
    FlagCode.PARTIAL_GR: "Received less than invoiced",
    FlagCode.NEW_PO_NEEDED: "The PO has no money left",
    FlagCode.PDF_NOT_FOUND: "No file in the folders is named like this invoice",
}
F = FlagCode


def _plan() -> list[tuple[Status, tuple[FlagCode, ...]]]:
    plan: list[tuple[Status, tuple[FlagCode, ...]]] = []

    def add(n: int, status: Status, sets: list[tuple[FlagCode, ...]]) -> None:
        plan.extend((status, sets[i % len(sets)]) for i in range(n))

    add(10, Status.PENDING, [(F.NO_PO,), (F.NO_GR,), (F.PR_PENDING_APPROVAL,),
                             (F.PO_PENDING_APPROVAL,), (F.VENDOR_NOT_SET_UP,),
                             (F.NO_GR, F.PARTIAL_GR), (F.NEW_PO_NEEDED,)])
    add(10, Status.PENDING, [(F.NO_GR,), (F.NO_GR,), (F.NO_PO,), ()])
    add(12, Status.READY, [()])
    add(14, Status.RECORDED, [()])
    add(10, Status.PAID, [()])
    add(3, Status.VOID, [()])
    return plan


PLAN = _plan()
CREDIT_MEMO, EURO, NO_PDF, NOTED = 5, 7, 9, 1
SEVERAL_POS = {2, 13, 29}
CENT = Decimal("0.01")


def _money(value: Decimal) -> Decimal:
    return value.quantize(CENT)


def seed(ctx: DemoContext) -> None:
    rng, today, naming = ctx.rng, ctx.today, load_naming()
    used_numbers: set[str] = set()
    for k, (status, flag_codes) in enumerate(PLAN):
        n = k + 1
        vendor_id, vendor = VENDORS[k % len(VENDORS)]
        company = rng.choice(["1391", "1391", "1279", "1320", "1280"])
        if status == Status.PAID:
            back = 20 + rng.randrange(40)
        elif status == Status.VOID:
            back = 15 + rng.randrange(10)
        else:
            back = 1 + rng.randrange(44)
        received = today - timedelta(days=back)
        invoice_date = received - timedelta(days=2 + rng.randrange(12))
        whole = int(80 + rng.random() * rng.random() * 24000)
        amount = Decimal(whole) + Decimal(rng.randrange(99)) / 100
        currency = ("CAD" if rng.random() < 0.6 else "USD") if company == "1320" else "USD"
        number = str(80000 + rng.randrange(9999))
        while number in used_numbers:
            number = str(int(number) + 1)
        used_numbers.add(number)
        po = f"45{10000000 + rng.randrange(899999)}"[:10]
        requestor = rng.choice(PEOPLE)
        description = DESCS[k % len(DESCS)]
        gl = rng.choice(["600100", "600200", "610300", "640010"])
        cost_center = rng.choice(["CC-1001", "CC-1002", "WBS-2201"])
        service_period = rng.choice(["Nov 2026", "Oct 2026", None])
        attempts = 1 + rng.randrange(3) if rng.random() < 0.3 else None
        flags = list(flag_codes)
        notes = None

        if n == CREDIT_MEMO:
            vendor_id, vendor, number = "100111", "Imaginary Insurance", "CM-3301"
            amount, description = Decimal("-412.50"), "Credit memo, overbilled premium"
        if n == EURO:
            vendor_id, vendor, company = "100109", "Specimen Software GmbH", "1279"
            currency, amount = "EUR", Decimal("5840.00")
        if n == NOTED:
            vendor_id, vendor, number = "100101", "Made Up Cloud", "82737"
            amount, notes = Decimal("6112.40"), "Vendor asked for a call before the due date."
        has_pdf = n != NO_PDF
        if not has_pdf:
            flags, status = [F.PDF_NOT_FOUND], Status.PENDING

        pr_po: str = po
        if F.NO_PO in flags:
            pr_po = "No"
        elif F.PR_PENDING_APPROVAL in flags:
            pr_po = f"PR 2000{100000 + rng.randrange(800000)}"
        gst = qst = None
        if company == "1320":
            gst, qst = _money(Decimal(whole) * Decimal("0.05")), _money(
                Decimal(whole) * Decimal("0.09975"))

        lines: list[LineFields] = []
        if n in SEVERAL_POS:
            half = _money(amount / 2)
            first, second = f"4500{100000 + n}", f"4500{200000 + n}"
            lines = [
                LineFields(po=first, amount=half, requestor=requestor, gl=gl,
                           cost_center=cost_center),
                LineFields(po=second, amount=amount - half, requestor=rng.choice(PEOPLE), gl=gl,
                           cost_center=cost_center, note="Second PO for the same invoice"),
            ]
            pr_po = f"{first} / {second}"
        elif pr_po.startswith("45"):
            lines = [LineFields(po=pr_po, amount=amount, requestor=requestor, gl=gl,
                                cost_center=cost_center)]
        elif pr_po.startswith("PR "):
            lines = [LineFields(pr=pr_po[3:], amount=amount, requestor=requestor, gl=gl,
                                cost_center=cost_center)]

        recorded_on = paid_on = None
        if status in (Status.RECORDED, Status.PAID):
            recorded_on = min(received + timedelta(days=3 + rng.randrange(5)), today)
        if status == Status.PAID:
            assert recorded_on is not None
            paid_on = recorded_on + timedelta(days=8 + rng.randrange(20))
            if paid_on > today:
                paid_on = today - timedelta(days=2)
            paid_on = max(paid_on, recorded_on)

        documents: tuple[DocumentFields, ...] = ()
        if has_pdf:
            folder = _folder(ctx, status, company, vendor, paid_on)
            name = pdf_file_name(vendor, number, invoice_date, currency, amount, naming)
            path = ctx.make_pdf(
                folder / name, vendor=vendor, invoice_no=number, invoice_date=invoice_date,
                amount=amount, currency=currency, po=pr_po if pr_po.startswith("45") else None,
                lines=[(f"{description} (PO {ln.po})", ln.amount) for ln in lines
                       if ln.po and ln.amount is not None] if n in SEVERAL_POS else None)
            documents = (DocumentFields(path=ctx.rel(path), sha256=ctx.sha256(path),
                                        size=path.stat().st_size),)

        new = NewInvoice(
            date_received=received, company=company, vendor_id=vendor_id, vendor_name=vendor,
            invoice_number=number, invoice_date=invoice_date, currency=currency, gst=gst,
            qst=qst, amount=amount, description=description, requestor=requestor, pr_po=pr_po,
            gr="Yes" if status in (Status.READY, Status.RECORDED, Status.PAID) else None,
            follow_up_attempts=attempts if status == Status.PENDING else None,
            last_update=received, gl=gl, cost_center=cost_center, service_period=service_period,
            status=Status.PENDING, lines=tuple(lines),
            flags=tuple(FlagFields(code=c, note=NOTES.get(c)) for c in flags),
            documents=documents,
        )
        store = ctx.store
        with ctx.at(received):
            inv = store.add_invoice(new, by=PROGRAM, note="Added from the AP Inbox (made up)")
        if status != Status.PENDING:
            with ctx.at(min(received + timedelta(days=1), today)):
                store.set_status(inv.id, Status.READY, by=PROGRAM,
                                 note="GR in place for the whole amount")
        if notes:
            with ctx.at(min(received + timedelta(days=2), today)):
                store.update_invoice(inv.id, {"notes": notes}, by=ctx.user)
        if recorded_on is not None:
            sap_doc = f"55000{10000 + n * 7}"
            with ctx.at(recorded_on):
                store.update_invoice(inv.id, {"recorder": ctx.user, "date_recorded": recorded_on,
                                              "sap_doc": sap_doc}, by=ctx.user)
                store.set_status(inv.id, Status.RECORDED, by=ctx.user)
        if paid_on is not None:
            with ctx.at(paid_on):
                store.update_invoice(inv.id, {"paid_by": PAYER, "payment_date": paid_on,
                                              "sap_payment": f"15000{20000 + n * 3}"}, by=PAYER)
                store.set_status(inv.id, Status.PAID, by=PAYER)
        if status == Status.VOID:
            with ctx.at(min(received + timedelta(days=4), today)):
                store.set_status(inv.id, Status.VOID, by=ctx.user,
                                 note="Sent twice by the vendor (made up)")


def _folder(ctx: DemoContext, status: Status, company: str, vendor: str,
            paid_on: date | None) -> Path:
    if status == Status.PAID:
        assert paid_on is not None
        return ctx.paid_dir(company, vendor, paid_on)
    if status == Status.RECORDED:
        return ctx.awaiting_dir(company)
    return ctx.to_record_dir(company)  # Pending, Ready to Record, and Void (never filed further)
