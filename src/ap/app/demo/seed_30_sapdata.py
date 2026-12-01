"""Made-up SAP exports in the demo's ``SAP Exports`` folder, made to fit the demo invoices' POs.

Two days of files, in the formats ``rules/exports.toml`` reads (sheet "SAPUI5 Export"):

- **yesterday's** four exports, which this seed loads the way *Load Today's Exports* does (the
  flags and statuses are worked out from them, and the load is recorded), so the Overview and
  SAP Data have a first load to show;
- **today's** four exports and a 1391 Vendor Items file, NOT loaded: Arko presses *Load Today's
  Exports* in the beta and sees what changes. Then some invoices become Ready (a goods receipt
  arrived, a PO was approved, a requisition became a PO), one Ready invoice stays Ready with its
  GR just inside the tolerance, one just outside goes back to Pending (Partial GR), one goes
  back for an over-invoiced PO, and every §5 flag shows somewhere.

Also one new invoice from a vendor with no SAP vendor ID (Vendor Not Set Up). Everything is
invented. Files are new (never overwritten) and their dates are set to the day they stand for.
"""

from __future__ import annotations

import io
import os
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from openpyxl import Workbook

from ap.app import sapdata_service
from ap.app.demo import DemoContext
from ap.io.store import PROGRAM
from ap.match_rules import gr_amount
from ap.naming import pdf_file_name
from ap.record import DocumentFields, FlagCode, Invoice, LineFields, NewInvoice, Status
from ap.rules import load_export_rules, load_matching, load_naming

CENT = Decimal("0.01")
SHEET = "SAPUI5 Export"
PLANTS = {"1279": "US10", "1280": "PR10", "1320": "QC10", "1391": "US20"}
RECEPTORS = ["Sam Sample", "Robin Testcase", "Alex Placeholder", "Jordan Demo"]


@dataclass
class _Po:
    po: str
    company: str
    supplier: str
    supplier_name: str
    currency: str
    text: str
    ordered: Decimal
    delivered: Decimal
    invoiced: Decimal
    status: str = "Approved"
    pr: str | None = None  # the requisition it came from
    receipts: list[tuple[Decimal, str, int]] = field(default_factory=list)  # amount, mvt, days


@dataclass
class _Day:
    pos: list[_Po] = field(default_factory=list)
    prs: list[tuple[str, str | None, str, str]] = field(default_factory=list)  # pr, po, status, co


def _q(v: Decimal) -> Decimal:
    return v.quantize(CENT)


def _tolerance(net: Decimal) -> Decimal:
    tol = load_matching().gr_tolerance
    return _q(min(net * tol.percent_of_net / 100, tol.cap))


def _net(ctx: DemoContext, inv: Invoice, amount: Decimal | None = None) -> Decimal:
    company = ctx.companies.by_code(inv.company or "1391")
    return gr_amount(company, amount if amount is not None else inv.amount or Decimal(0),
                     inv.gst if amount is None else None, inv.qst if amount is None else None)


def _scenarios(open_invoices: list[Invoice]) -> dict[int, str]:
    """Which story each open invoice tells (see the module's docstring)."""
    out: dict[int, str] = {}
    prs = no_gr = ready = arrives = 0
    for inv in open_invoices:
        codes = {f.code for f in inv.flags}
        po_lines = [ln for ln in inv.lines if ln.po]
        pr_po = (inv.pr_po or "").strip()
        if len(po_lines) > 1:
            out[inv.id] = "lines"
        elif inv.amount is not None and inv.amount < 0:
            out[inv.id] = "credit"
        elif FlagCode.PDF_NOT_FOUND in codes:
            out[inv.id] = "full"
        elif pr_po.casefold() == "no" or not pr_po:
            out[inv.id] = "no_po"
        elif pr_po.upper().startswith("PR"):
            out[inv.id] = "pr_converts" if prs == 1 else "pr_waiting"
            prs += 1
        elif FlagCode.PO_PENDING_APPROVAL in codes:
            out[inv.id] = "approval"
        elif FlagCode.NEW_PO_NEEDED in codes:
            out[inv.id] = "new_po"
        elif FlagCode.PARTIAL_GR in codes:
            out[inv.id] = "partial"
        elif FlagCode.NO_GR in codes:
            out[inv.id] = ("none", "missing", "none", "over_pending")[no_gr % 4]
            no_gr += 1
        elif inv.status == Status.READY:
            out[inv.id] = ("inside", "outside", "over", "full")[min(ready, 3)]
            ready += 1
        elif inv.status == Status.PENDING and not codes:
            out[inv.id] = ("arrives", "approved_today")[arrives % 2]
            arrives += 1
        else:
            out[inv.id] = "full"
    return out


@dataclass
class _Maker:
    """Makes the PO rows of one invoice's story."""

    day: _Day
    inv: Invoice
    n: int

    @property
    def before(self) -> Decimal:
        return _q(Decimal(1000 + 137 * self.n))  # already invoiced on the PO earlier

    def __call__(self, number: str, net: Decimal, *, status: str = "Approved",
                 got: Decimal | None = None, invoiced: Decimal | None = None,
                 ordered: Decimal | None = None, pr: str | None = None) -> _Po:
        inv, n = self.inv, self.n
        got = net if got is None else got
        invoiced = self.before if invoiced is None else invoiced
        rec = _Po(po=number, company=inv.company or "1391", supplier=inv.vendor_id or "100199",
                  supplier_name=inv.vendor_name or "Made Up Vendor",
                  currency=inv.currency or "USD", text=(inv.description or "Services")[:40],
                  ordered=ordered if ordered is not None
                  else _q(invoiced + net * Decimal("1.25") + 500), delivered=invoiced + got,
                  invoiced=invoiced, status=status, pr=pr)
        rec.receipts.append((invoiced, "101", 30 + n % 9))
        if got:
            rec.receipts.append((got, "101", 2 + n % 5))
        self.day.pos.append(rec)
        return rec


def _build(ctx: DemoContext, open_invoices: list[Invoice], stories: dict[int, str],
           yesterday: bool) -> _Day:
    day = _Day()
    pr_base = 2000500000
    for n, inv in enumerate(open_invoices, start=1):
        story = stories[inv.id]
        company = inv.company or "1391"
        po = _Maker(day, inv, n)
        before = po.before
        net = _net(ctx, inv)
        ref = (inv.pr_po or "").strip()
        if story == "lines":
            for ln in inv.lines:
                if ln.po and ln.amount is not None:
                    po(ln.po, ln.amount)
        elif story == "credit":
            rec = po(ref, Decimal(0), invoiced=_q(-net) + 600)
            rec.delivered = rec.invoiced + net  # the cancellation lowers Delivered at once
            days_since = (ctx.today - (inv.invoice_date or ctx.today)).days
            rec.receipts.append((net, "102", max(days_since - 1, 0)))
        elif story == "full":
            po(ref, net)
        elif story == "no_po":
            # nothing named on the invoice, but the vendor has an open PO a person may pick on
            # Match (Use These Lines)
            if n % 2:
                po(f"4590{100000 + inv.id:06d}", net)
        elif story in ("pr_waiting", "pr_converts"):
            pr = ref.split()[-1]
            new_po = f"4591{100000 + inv.id:06d}"
            if story == "pr_converts" and not yesterday:
                day.prs.append((pr, new_po, "Approved", company))
                po(new_po, net, pr=pr)
            else:
                day.prs.append((pr, None, "Awaiting Approval", company))
        elif story == "approval":
            po(ref, net, status="Awaiting Aproval")
        elif story == "approved_today":
            po(ref, net, status="Awaiting Aproval" if yesterday else "Approved")
        elif story == "new_po":
            po(ref, net, ordered=_q(before + net / 2))
        elif story == "partial":
            po(ref, net, got=_q(net * Decimal("0.6")))
        elif story == "none":
            po(ref, net, got=Decimal(0))
        elif story == "missing":
            # the PO on the invoice is not in the PO list (a typo on the invoice); the vendor's
            # right PO is, with its goods receipt: picking it on Match makes the invoice Ready
            po(f"4593{100000 + inv.id:06d}", net)
        elif story == "arrives":
            po(ref, net, got=Decimal(0) if yesterday else net)
        elif story == "inside":
            po(ref, net, got=net if yesterday else net - _tolerance(net))
        elif story == "outside":
            po(ref, net, got=net if yesterday else net - _tolerance(net) - CENT)
        elif story == "over":
            rec = po(ref, net)
            rec.ordered += net * 2  # funds are fine: only the over-invoicing shows
            if not yesterday:  # an invoice posted in SAP beyond what was received
                rec.invoiced = rec.delivered + 250
        elif story == "over_pending":
            rec = po(ref, net, got=Decimal(0))
            rec.invoiced = rec.delivered + Decimal("118.40")
    # every PO came from a requisition (and the plant map needs one row per plant)
    for k, rec in enumerate(day.pos):
        if rec.pr is None:
            day.prs.append((str(pr_base + k), rec.po, "Approved", rec.company))
    for code in PLANTS:
        day.prs.append((str(pr_base + 9000 + int(code)), None, "Cancelled", code))
    return day


def _sheet_bytes(headers: list[str], rows: list[dict[str, Any]]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = SHEET
    ws.append(headers)
    for r in rows:
        ws.append([r.get(h) for h in headers])
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _sheet(path: Path, headers: list[str], rows: list[dict[str, Any]], day: date) -> None:
    data = _sheet_bytes(headers, rows)
    with path.open("xb") as fh:  # never overwrites
        fh.write(data)
    stamp = datetime.combine(day, time(7, 40)).timestamp()
    os.utime(path, (stamp, stamp))


def _money(v: Decimal) -> float:
    # SAP's export holds numbers; openpyxl writes what it is given. Two places, exactly
    # representable as text: the loaders read them back to whole cents.
    return float(_q(v))


def export_files(day: _Day, on: date) -> list[tuple[str, bytes]]:
    """The four exports of one day as (file name, bytes): the PO list, Material Documents, the
    requisitions and an empty Minor Purchasing. Also used by the demo folder's sample data."""
    rules = load_export_rules()
    cols = {k: rules.kinds[k].columns for k in rules.kinds}
    stamp = f"{on:%m-%d-%Y}"
    po_rows, gr_rows, pr_rows = [], [], []
    for rec in day.pos:
        c = cols["po_list"]
        po_rows.append({
            c["po_item"]: f"{rec.po}/10", c["receptor"]: RECEPTORS[int(rec.po[-1]) % 4],
            c["short_text"]: rec.text, c["net_value"]: _money(rec.ordered),
            c["delivered"]: _money(rec.delivered), c["invoiced"]: _money(rec.invoiced),
            c["to_deliver"]: None, c["to_invoice"]: None,
            c["delivery_date"]: datetime.combine(on - timedelta(days=20), time()),
            c["po"]: rec.po, c["status"]: rec.status, c["supplier_name"]: rec.supplier_name,
            c["company"]: rec.company, c["cost_center"]: "CC-1001", c["currency"]: rec.currency,
            c["gl_account"]: "600100", c["supplier_id"]: rec.supplier, c["wbs"]: None,
        })
        g = cols["material_documents"]
        for k, (amount, mvt, back) in enumerate(rec.receipts):
            if not amount:
                continue
            gr_rows.append({
                g["po"]: rec.po, g["plant"]: PLANTS[rec.company], g["pos"]: 1,
                g["material_document"]: f"50{int(rec.po[-6:]) * 10 + k:08d}",
                g["reference"]: None,
                g["posting_date"]: datetime.combine(on - timedelta(days=back), time()),
                g["movement_type"]: mvt, g["amount"]: _money(amount), g["currency"]: rec.currency,
            })
    for pr, po, status, company in day.prs:
        r = cols["requisitions"]
        pr_rows.append({r["pr_item"]: f"{pr}/10", r["po_item"]: f"{po}/10" if po else None,
                        r["status"]: status, r["plant"]: PLANTS[company],
                        r["company"]: company})
    made: list[tuple[str, bytes]] = []
    for kind, words, rows in (
        ("po_list", "Purchase Order list", po_rows),
        ("material_documents", "Material Documents", gr_rows),
        ("requisitions", "Requisition to Procurement", pr_rows),
        ("minor_purchasing", "Minor Purchasing", []),
    ):
        made.append((f"{words} {stamp}.xlsx", _sheet_bytes(list(cols[kind].values()), rows)))
    return made


def _write(ctx: DemoContext, day: _Day, on: date, folder: Path) -> list[Path]:
    made = []
    for name, data in export_files(day, on):
        path = folder / name
        with path.open("xb") as fh:  # never overwrites
            fh.write(data)
        stamp = datetime.combine(on, time(7, 40)).timestamp()
        os.utime(path, (stamp, stamp))
        made.append(path)
    return made


def _vendor_items(ctx: DemoContext, invoices: list[Invoice], folder: Path, on: date) -> None:
    """Today's Vendor Items export, one file per company ("1391 Vendor Items 11-23-2026.xlsx"),
    the one export SAP Data, Record in SAP and Payments all read:

    - about half of the Recorded invoices with their SAP document numbers, so Payments shows
      some *Matched* and the rest *Pending Match* (the odd ones are not in the export yet);
    - one Ready invoice SAP already holds (posted, not confirmed in AP yet: a note for a person
      on SAP Data, never a status);
    - a payment line (KZ), which is not an invoice and is left out by the loader."""
    spec = load_export_rules().vendor_items
    if spec is None:
        return
    c = spec.columns

    def row(inv: Invoice, number: str, posted: date | None) -> dict[str, Any]:
        assert inv.amount is not None
        day = datetime.combine(posted or on - timedelta(days=1), time())
        return {
            c["company"]: inv.company, c["supplier_id"]: inv.vendor_id,
            c["document_number"]: number, c["document_type"]: "RE",
            c["reference"]: inv.invoice_number,
            c["text"]: f"{inv.vendor_name} Inv. {inv.invoice_number}",
            c["document_date"]: datetime.combine(inv.invoice_date or on, time()),
            c["posting_date"]: day, c["clearing_date"]: None,
            c["amount"]: -_money(inv.amount), c["currency"]: inv.currency or "USD",
        }

    rows: dict[str, list[dict[str, Any]]] = {code: [] for code in PLANTS}
    rows["1391"].append({
        c["company"]: "1391", c["supplier_id"]: "100106", c["document_number"]: "5100004417",
        c["document_type"]: "KZ", c["reference"]: None, c["text"]: "Payment run",
        c["document_date"]: datetime.combine(on - timedelta(days=9), time()),
        c["posting_date"]: datetime.combine(on - timedelta(days=9), time()),
        c["clearing_date"]: None, c["amount"]: 1200.0, c["currency"]: "USD",
    })
    recorded = sorted((i for i in invoices if i.status == Status.RECORDED), key=lambda i: i.id)
    for n, inv in enumerate(recorded):
        if n % 2 or not inv.sap_doc or inv.amount is None or inv.company not in rows:
            continue
        rows[inv.company].append(row(inv, inv.sap_doc, inv.date_recorded))
    target = next((i for i in reversed(invoices) if i.company == "1391"
                   and i.status == Status.READY and i.vendor_id and i.invoice_number
                   and i.amount and i.amount > 0), None)
    if target is not None:
        rows["1391"].append(row(target, "5500019931", None))
    for code, company_rows in rows.items():
        if company_rows:
            _sheet(folder / f"{code} Vendor Items {on:%m-%d-%Y}.xlsx", list(c.values()),
                   company_rows, on)


def _new_vendor_invoice(ctx: DemoContext) -> None:
    """A new vendor that SAP does not know yet: no vendor ID on the invoice."""
    received = ctx.today - timedelta(days=3)
    inv_date = received - timedelta(days=4)
    vendor, number, amount = "Brand New Consulting LLC", "BNC-0007", Decimal("3250.00")
    po = "4592100001"
    path = ctx.make_pdf(
        ctx.to_record_dir("1391") / pdf_file_name(vendor, number, inv_date, "USD", amount,
                                                  load_naming()),
        vendor=vendor, invoice_no=number, invoice_date=inv_date, amount=amount, po=po)
    with ctx.at(received):
        ctx.store.add_invoice(NewInvoice(
            date_received=received, company="1391", vendor_name=vendor, invoice_number=number,
            invoice_date=inv_date, currency="USD", amount=amount,
            description="Onboarding workshop", requestor="Robin Testcase", pr_po=po,
            lines=(LineFields(po=po, amount=amount, requestor="Robin Testcase"),),
            documents=(DocumentFields(path=ctx.rel(path), sha256=ctx.sha256(path),
                                      size=path.stat().st_size),),
        ), by=PROGRAM, note="Added from the AP Inbox (made up)")


def seed(ctx: DemoContext) -> None:
    folder = ctx.config.sap_exports_dir
    folder.mkdir(parents=True, exist_ok=True)
    _new_vendor_invoice(ctx)
    invoices = ctx.store.list_invoices()
    open_invoices = [i for i in invoices if i.status in (Status.PENDING, Status.READY)]
    stories = _scenarios(open_invoices)
    # the new vendor's PO is in SAP (the requestor raised it), the vendor is not
    stories.update({i.id: "full" for i in open_invoices if not i.vendor_id})
    yesterday = ctx.today - timedelta(days=1)
    _write(ctx, _build(ctx, open_invoices, stories, yesterday=True), yesterday, folder)
    with ctx.at(datetime.combine(yesterday, time(8, 5)).astimezone()):
        sapdata_service.load(folder, ctx.store, yesterday, ctx.user)
    _write(ctx, _build(ctx, open_invoices, stories, yesterday=False), ctx.today, folder)
    _vendor_items(ctx, ctx.store.list_invoices(), folder, ctx.today)
