"""Write ``ui/app/mock/snapshot.js``: the made-up snapshot the page shows in a plain browser.

Every vendor, person, number and amount is invented. Run again after a change to ``ap.model``:
``python -m tests.page.make_mock``. ``test_mock.py`` checks that the file is up to date and valid.
"""
# ruff: noqa: E501 - a made-up world reads best one thing per line

from __future__ import annotations

import json
import random
from datetime import date, datetime, timedelta
from pathlib import Path

from ap.model import (
    Change,
    Check,
    Checked,
    DayPoint,
    Duplicate,
    FileIssue,
    GrDoc,
    Invoice,
    Mark,
    Metrics,
    Money2,
    MonthPoint,
    NamedCount,
    News,
    PurchaseOrder,
    PurchaseRequest,
    Queued,
    RunInfo,
    Share,
    SharedInvoice,
    ShareLine,
    Snapshot,
    StageTotal,
)

OUT = Path(__file__).resolve().parents[2] / "ui" / "app" / "mock" / "snapshot.js"
TODAY = date(2026, 12, 22)
STAGES = ["no_po", "approval", "waiting_gr", "ready", "to_pay"]
COLUMNS = {"PR/PO": "N", "GR": "O"}
LONG = "Saltmarsh & Underhill Environmental Engineering Consultants of Québec Inc."

# vendor: (vendor id, company, currency, owner, what they bill)
VENDORS = {
    "Halden Fiber": ("918204", "1391", "USD", "Priya Nair", "Fiber link"),
    "Orchard Staffing": ("918077", "1279", "USD", "Marcus Hale", "Temporary staff"),
    "Quill & Marrow LLP": ("918630", "1391", "USD", "Elena Voss", "Contract review"),
    "Tessera Print": ("917418", "1320", "CAD", "Dana Whitlock", "Signs and labels"),
    "Corvane Legal": ("918015", "1279", "USD", "Elena Voss", "Lease review"),
    "Pinegate Supplies": ("917890", "1280", "USD", "Theo Lindqvist", "Office supplies"),
    "Nimbus Cloud": ("918500", "1279", "USD", "Priya Nair", "Cloud hosting"),
    "Brightline Consulting": ("918912", "1391", "USD", "Marcus Hale", "Systems consulting"),
    "Harbor Telecom": ("917602", "1280", "USD", "Theo Lindqvist", "Circuits"),
    "Copperline Travel": ("917311", "1279", "USD", "Dana Whitlock", "Staff travel"),
    "Fernhill Safety": ("917745", "1391", "USD", "Marcus Hale", "Safety gear"),
    "Basalt Systems": ("918388", "1320", "CAD", "Priya Nair", "Server support"),
    LONG: ("918760", "1320", "CAD", "Theo Lindqvist", "Site assessment"),
}
CODE = {v: "".join(w[0] for w in v.replace("&", "").split())[:2].upper() for v in VENDORS}

rnd = random.Random(20261222)


def ago(days: int) -> date:
    return TODAY - timedelta(days=days)


def net_of(amount: float, currency: str) -> float:
    return round(amount / 1.14975, 2) if currency == "CAD" else amount


class World:
    def __init__(self) -> None:
        self.invoices: list[Invoice] = []
        self.pos: dict[str, PurchaseOrder] = {}
        self.prs: list[PurchaseRequest] = []
        self.gr_no = 5099771000

    def inv(self, vendor: str, number: str, amount: float, age: int | None, stage: str,
            prpo: str = "No", gr: str = "No", **kw) -> Invoice:
        vid, company, cur, owner, text = VENDORS[vendor]
        received = None if age is None else ago(age)
        when = received - timedelta(days=rnd.randint(1, 5)) if received else ago(41)
        money = f"{'CAD' if cur == 'CAD' else ''}${amount:,.2f}"
        name = f"{vendor} Inv. {number} {when.month}-{when.day}-{when.year} {money}.pdf"
        step, who = {
            "no_po": ("Ask for a PR or PO", owner), "approval": ("PO is in approval", owner),
            "waiting_gr": (f"{owner} posts the GR", owner), "ready": ("Record it in SAP", "You"),
            "to_pay": ("Pay it", "You"), "paid": ("", ""), "na": ("", ""),
        }[stage]
        data = dict(
            id=f"{number}|{vid}", row=0, company=company, vendor_id=vid, vendor=vendor, number=number,
            invoice_date=when, received=received, currency=cur, amount=amount, net=net_of(amount, cur),
            requestor=owner, description=f"{text}, {when:%B %Y}", prpo=prpo, gr=gr, stage=stage,
            next_step=step, waiting_on=who, days=(TODAY - (received or when)).days,
            file_name=name, file_id=f"pdf-{len(self.invoices) + 1}",
            po_numbers=[p for p in prpo.replace("-PA", "").split("/") if p.startswith("4599")],
        )
        if stage in ("to_pay", "paid"):
            data["date_recorded"] = min(TODAY, (received or when) + timedelta(days=rnd.randint(6, 19)))
        data.update(kw)
        found = Invoice(**data)
        self.invoices.append(found)
        return found

    def gr(self, inv: Invoice | None, amount: float, age: int, who: str, cur: str = "USD",
           label: str = "", ref: str | None = None, text: str = "") -> GrDoc:
        self.gr_no += rnd.randint(1, 60)
        return GrDoc(doc=str(self.gr_no), date=ago(age), amount=amount, currency=cur, posted_by=who,
                     reference=(inv.number if inv else "") if ref is None else ref, text=text,
                     counts_for=inv.id if inv else "",
                     counts_label=label or (f"{inv.number}, {'this invoice waits' if inv.stage in STAGES else 'paid'}"
                                            if inv else "Not used yet"))

    def po(self, number: str, vendor: str, value: float, invoiced: float, lane: str = "ok",
           text: str = "", status: str = "Approved", grs: list[GrDoc] | None = None,
           queue: list[Invoice] | None = None, note: str = "", age: int = 90) -> PurchaseOrder:
        vid, company, cur, owner, what = VENDORS[vendor]
        if invoiced and not grs:  # what was invoiced was received first
            parts = 1 if invoiced < 5000 else 3
            each = round(invoiced / parts, 2)
            grs = [self.gr(None, round(invoiced - each * (parts - 1), 2) if n == 0 else each, 40 + 30 * n, owner, cur,
                           ref=f"{CODE[vendor]}-{int(number[-3:]) + n}", label="paid") for n in range(parts)]
        waiting = [Queued(invoice_id=i.id, amount=i.net) for i in queue or []]
        received = round(sum(g.amount for g in grs or []), 2)
        left = round(value - invoiced, 2)
        found = PurchaseOrder(
            number=number, company=company, vendor=vendor, vendor_id=vid, status=status,
            usable=status == "Approved", currency=cur, text=text or f"{what}, 2026", owner=owner,
            coding=f"Cost Center {company}-{rnd.randint(410, 480)}", delivery_date=TODAY + timedelta(days=age),
            value=value, received=max(received, invoiced), invoiced=invoiced,
            open_gr=round(max(0.0, received - invoiced), 2), left=left,
            left_after=round(left - sum(q.amount for q in waiting), 2), lane=lane, note=note,
            grs=sorted(grs or [], key=lambda g: g.date or date.min, reverse=True), queue=waiting)
        self.pos[number] = found
        return found


def check(label: str, invoice: str, sap: str, result: str = "ok", note: str = "") -> Check:
    return Check(label=label, invoice=invoice, sap=sap, result=result, note=note)


def build() -> Snapshot:  # noqa: PLR0915 - one made-up world, told top to bottom
    w = World()
    changes: list[Change] = []

    def change(inv: Invoice, field: str, to: str, title: str, why: str, nxt: str, sure: bool = True,
               conf: str = "High", **kw) -> None:
        now = inv.prpo if field == "PR/PO" else inv.gr
        changes.append(Change(
            key=f"{inv.number}|{inv.vendor_id}|{field}|{to.upper().replace(' ', '')}", invoice_id=inv.id,
            field=field, column=COLUMNS[field], row=0, now=now, to=to, title=title, why=why, next=nxt,
            sure=sure, confidence=conf, **kw))

    # -- the changes, each with its proof -------------------------------------------------
    hf1 = w.inv("Halden Fiber", "HF-20931", 8412.50, 14, "waiting_gr", "PR 2099990412")
    w.po("4599990127", "Halden Fiber", 8412.50, 0, text="Fiber link, December 2026", queue=[hf1], age=20)
    change(hf1, "PR/PO", "4599990127", "PR Became a PO", "SAP turned PR 2099990412 into this PO on Monday.",
           "Priya Nair posts the GR.", po_numbers=["4599990127"],
           checks=[check("PR", "2099990412", "2099990412"), check("Vendor ID", "918204", "918204"),
                   check("Room on the PO", "$8,412.50", "$8,412.50")])

    paid = [w.inv("Orchard Staffing", n, 3960.0, a, "paid", "4599989974", "Yes",
                  payment_date=ago(a - 20), paid_by="AP Team") for n, a in (("77031", 34), ("77058", 31), ("77092", 27))]
    os1 = w.inv("Orchard Staffing", "77120", 3960.0, 10, "waiting_gr", "4599989974")
    os2 = w.inv("Orchard Staffing", "77164", 3960.0, 5, "waiting_gr", "4599989974")
    gr1 = w.gr(os1, 3960.0, 2, "Marcus Hale")
    gr2 = w.gr(None, 3960.0, 1, "Marcus Hale", label="Not used yet")
    w.po("4599989974", "Orchard Staffing", 23760.0, 11880.0, "low", "Temporary staff, weeks 46 to 51",
         grs=[w.gr(p, 3960.0, a, "Marcus Hale") for p, a in zip(paid, (20, 18, 13), strict=True)] + [gr1, gr2],
         queue=[os1, os2], note="Room for about 1 more invoice")
    change(os1, "GR", "Yes", "GR Posted", "Marcus Hale posted a GR with this invoice number on Sunday.",
           "Ready to record in SAP.", po_numbers=["4599989974"], gr_docs=[gr1.doc],
           checks=[check("PO", "4599989974", "4599989974"), check("Reference", "77120", "77120"),
                   check("Amount", "$3,960.00", "$3,960.00")])

    qm1 = w.inv("Quill & Marrow LLP", "40518", 12300.0, 15, "approval", "4599990088-PA")
    grq = w.gr(qm1, 12300.0, 1, "Elena Voss")
    w.po("4599990088", "Quill & Marrow LLP", 30000.0, 0, "low", "Contract review, 2026", grs=[grq], queue=[qm1],
         note="Room for about 1 more invoice")
    change(qm1, "PR/PO", "4599990088", "PO Approved", "The PO went from Awaiting Approval to Approved, so -PA comes off.",
           "The GR is in too: change it next.", po_numbers=["4599990088"],
           checks=[check("PO", "4599990088", "4599990088"), check("Vendor ID", "918630", "918630"),
                   check("Room on the PO", "$12,300.00", "$30,000.00")])
    change(qm1, "GR", "Yes", "GR Posted", "Elena Voss posted the GR the same day the PO was approved.",
           "Ready to record in SAP.", po_numbers=["4599990088"], gr_docs=[grq.doc],
           checks=[check("PO", "4599990088", "4599990088"), check("Reference", "40518", "40518"),
                   check("Amount", "$12,300.00", "$12,300.00")])

    tp1 = w.inv("Tessera Print", "TP-3308", 1148.60, 12, "waiting_gr", "4599990102")
    grt = w.gr(tp1, 600.0, 3, "Dana Whitlock", "CAD")
    w.po("4599990102", "Tessera Print", 3000.0, 0, grs=[grt], queue=[tp1], note="Room for about 2 more invoices")
    change(tp1, "GR", "Partial", "GR Covers Part", "A GR was posted, but it is smaller than the invoice before tax.",
           "Dana Whitlock posts the other CAD$399.00.", po_numbers=["4599990102"], gr_docs=[grt.doc],
           checks=[check("PO", "4599990102", "4599990102"), check("Reference", "TP-3308", "TP-3308"),
                   check("Amount Before GST and QST", "CAD$999.00", "CAD$600.00", "check", "CAD$399.00 is still missing.")])

    hf2 = w.inv("Halden Fiber", "HF-20877", 8412.50, 21, "waiting_gr", "4599989931", "Partial")
    ga, gb = w.gr(hf2, 4000.0, 11, "Priya Nair"), w.gr(hf2, 4412.5, 2, "Priya Nair")
    w.po("4599989931", "Halden Fiber", 8412.5, 0, "ok", "Fiber link, November 2026", grs=[ga, gb], queue=[hf2])
    change(hf2, "GR", "Yes", "GR Completed", "The second GR came in. The two add up to the invoice.",
           "Ready to record in SAP.", po_numbers=["4599989931"], gr_docs=[ga.doc, gb.doc],
           checks=[check("PO", "4599989931", "4599989931"), check("Reference", "HF-20877", "HF-20877"),
                   check("Amount", "$8,412.50", "$4,000.00 + $4,412.50")])

    fs1 = w.inv("Fernhill Safety", "6588", 2745.30, 19, "waiting_gr", "4599990155")
    grf = w.gr(fs1, 2745.3, 1, "Marcus Hale", ref="")
    w.po("4599990155", "Fernhill Safety", 9000.0, 3110.0, grs=[grf], queue=[fs1], note="Room for about 1 more invoice")
    change(fs1, "GR", "Yes", "GR Posted", "The only unused GR on this PO equals the invoice to the cent.",
           "Ready to record in SAP.", po_numbers=["4599990155"], gr_docs=[grf.doc],
           checks=[check("PO", "4599990155", "4599990155"), check("Amount", "$2,745.30", "$2,745.30"),
                   check("Reference", "6588", "Blank", "check", "No other invoice on this PO has this amount.")])

    lo1 = w.inv(LONG, "2026-SU-000481", 41280.75, 33, "approval", "4599990240-PA/4599990241")
    w.po("4599990240", LONG, 24000.0, 0, "approval", "Site assessment, phase 1", queue=[lo1], age=60)
    w.po("4599990241", LONG, 15000.0, 0, "ok", "Site assessment, phase 2", queue=[lo1], age=60)
    for number, part in (("4599990240", 24000.0), ("4599990241", 11904.11)):
        split = w.pos[number]
        split.queue[0].amount, split.left_after = part, round(split.left - part, 2)
    change(lo1, "PR/PO", "4599990240/4599990241", "PO Approved", "The first of its two POs was approved this morning.",
           "Theo Lindqvist posts one GR on each PO.", po_numbers=["4599990240", "4599990241"],
           checks=[check("POs", "4599990240 and 4599990241", "Both approved"), check("Vendor ID", "918760", "918760"),
                   check("Room on the POs", "CAD$35,904.11", "CAD$39,000.00")])

    # suggestions
    cl1 = w.inv("Corvane Legal", "1184-B", 5275.0, 17, "no_po")
    w.prs.append(PurchaseRequest(
        number="2099990655", company="1279", vendor="", status="Approved", approved=True, to_convert=True, currency="USD",
        text="Ashdown lease review", owner="Elena Voss", value=6000.0, delivery_date=ago(-40),
        note="No vendor on it yet", suggested_for=[cl1.id]))
    change(cl1, "PR/PO", "PR 2099990655", "Possible PR", "The PR text says “Ashdown lease review”, and the invoice is for that matter.",
           "Convert the PR to a PO once it has a vendor.", False, "Medium", po_numbers=["2099990655"],
           printed="Re: Ashdown Lease",
           checks=[check("Matter", "Ashdown Lease", "Ashdown lease review"), check("Room on the PR", "$5,275.00", "$6,000.00"),
                   check("Vendor ID", "918015", "Not assigned yet", "check")])

    ps1 = w.inv("Pinegate Supplies", "PG-5521", 412.18, 13, "no_po")
    w.po("4599990301", "Pinegate Supplies", 3000.0, 1100.0, queue=[ps1], text="Office supplies, north office",
         grs=[w.gr(None, 1100.0, 34, "Theo Lindqvist", label="PG-5480, paid", ref="PG-5480")], note="Room for about 3 more invoices")
    change(ps1, "PR/PO", "4599990301", "PO Printed on the Invoice", "The invoice shows this PO number, and it is the same vendor.",
           "Theo Lindqvist posts the GR.", False, "High", po_numbers=["4599990301"], printed="PO 4599990301",
           checks=[check("PO", "4599990301", "4599990301"), check("Vendor ID", "917890", "917890"),
                   check("Room on the PO", "$412.18", "$1,900.00")])

    change(os2, "GR", "Yes", "GR May Belong Here", "An unused GR equals this invoice, but it has no reference.",
           "Confirm it is for week 49. Then it is ready to record.", False, "Medium", po_numbers=["4599989974"], gr_docs=[gr2.doc],
           checks=[check("PO", "4599989974", "4599989974"), check("Reference", "77164", "Blank", "check"),
                   check("Amount", "$3,960.00", "$3,960.00")])

    ct1 = w.inv("Copperline Travel", "CT-7802", 1894.55, 8, "waiting_gr", "4599990391")
    w.po("4599990319", "Copperline Travel", 8000.0, 2894.55, queue=[ct1], note="Room for about 1 more invoice")
    change(ct1, "PR/PO", "4599990319", "Typo in the PO", "PO 4599990391 is not in SAP. This one differs by two swapped digits and is the same vendor.",
           "Dana Whitlock posts the GR.", False, "High", po_numbers=["4599990319"],
           checks=[check("PO", "4599990391", "Not in SAP", "wrong"), check("Vendor ID", "917311", "917311"),
                   check("Room on the PO", "$1,894.55", "$5,105.45")])

    bs1 = w.inv("Basalt Systems", "9921", 4300.0, 18, "no_po")
    w.po("4599990277", "Basalt Systems", 5200.0, 0, "ok", "Server support, second half", queue=[bs1])
    change(bs1, "PR/PO", "4599990277", "Possible PO", "It is the only open PO for this vendor, and the invoice fits it.",
           "Priya Nair posts the GR.", False, "Low", po_numbers=["4599990277"],
           checks=[check("Vendor ID", "918388", "918388"), check("Room on the PO", "CAD$3,739.94", "CAD$5,200.00"),
                   check("Text", "Support renewal", "Server support, second half", "check")])

    # -- more POs and the invoices on them ---------------------------------------------------
    nc = w.inv("Nimbus Cloud", "5530917", 29281.08, 16, "waiting_gr", "4599990015", shared=True,
               requestor="Priya Nair, Marcus Hale, Elena Voss, Theo Lindqvist, Dana Whitlock, Ines Okoro, Callum Reyes")
    w.po("4599990015", "Nimbus Cloud", 60000.0, 51000.0, "short", "Cloud hosting, media", queue=[nc], note="Needs another PO")
    w.pos["4599990015"].queue = [Queued(invoice_id=nc.id, amount=10650.4)]
    w.pos["4599990015"].left_after = -1650.4
    full = w.po("4599990016", "Nimbus Cloud", 2140.0, 815.3, "short", "Cloud hosting, media, first half", queue=[nc],
                note="$1,650.40 short for the GRs still to post. On the way: PR 2099990588.")
    full.queue, full.left_after = [Queued(invoice_id=nc.id, amount=1324.7)], 0.0
    full.received, full.open_gr = 2140.0, 1324.7
    cl2 = w.inv("Corvane Legal", "1179-A", 2875.0, 38, "waiting_gr", "4599989910")
    w.po("4599989910", "Corvane Legal", 20000.0, 19200.0, "short", "Legal advice, 2026", queue=[cl2], note="Needs another PO")
    ql = w.inv("Quill & Marrow LLP", "40531", 3100.0, 4, "waiting_gr", "4599990095", "Partial")
    old = w.inv("Quill & Marrow LLP", "40466", 2800.0, 58, "paid", "4599990095", "Yes", payment_date=ago(22), paid_by="AP Team", days=None)
    w.po("4599990095", "Quill & Marrow LLP", 16000.0, 2800.0, "ok", "Trademark filings", queue=[ql], note="Room for about 3 more invoices.", grs=[
        w.gr(ql, 1500.0, 1, "Elena Voss", ref="INV#40531", label="40531, waiting"),
        w.gr(old, 2000.0, 30, "Elena Voss", ref="INV. 40466", label="40466, paid"),
        w.gr(old, 800.0, 29, "Elena Voss", ref="Trademark filing", label="40466, paid"),
        w.gr(None, 240.0, 12, "Elena Voss", ref="", label="Not used yet")])
    ht1 = w.inv("Harbor Telecom", "88-20461", 3445.0, 9, "waiting_gr", "4599989950", shared=True)
    ht2 = w.inv("Harbor Telecom", "88-20398", 3445.0, 40, "waiting_gr", "4599989950", shared=True)
    w.po("4599989950", "Harbor Telecom", 14160.0, 10620.0, "low", "Circuits, 2026", queue=[ht2, ht1], note="Nothing left after these")
    w.pos["4599989950"].queue = [Queued(invoice_id=ht2.id, amount=1180.0), Queued(invoice_id=ht1.id, amount=1180.0)]
    w.pos["4599989950"].left_after = 1180.0
    bc1 = w.inv("Brightline Consulting", "BC-118", 28420.0, 20, "waiting_gr", "4599990060/4599990061", shared=True)
    w.po("4599990060", "Brightline Consulting", 60000.0, 29580.0, "closed_wbs", "Systems consulting, team A",
         queue=[bc1], note="Its project closed. Move it to the new project before the GR.")
    w.pos["4599990060"].queue = [Queued(invoice_id=bc1.id, amount=14500.0)]
    w.pos["4599990060"].left_after = 15920.0
    w.po("4599990061", "Brightline Consulting", 60000.0, 26680.0, "ok", "Systems consulting, team B")
    lo2 = w.inv(LONG, "2026-SU-000466", 18204.12, 47, "approval", "4599990243-PA")
    w.po("4599990243", LONG, 16000.0, 0, "approval", "Soil sampling", status="Awaiting Approval", queue=[lo2], note="In approval for 9 days")
    fs2 = w.inv("Fernhill Safety", "6604", 2190.0, 11, "approval", "4599990251-PA")
    w.po("4599990251", "Fernhill Safety", 4500.0, 0, "approval", "Hard hats and vests", status="Awaiting Approval", queue=[fs2], note="In approval for 3 days")
    w.pos["4599990240"].status, w.pos["4599990240"].lane, w.pos["4599990240"].usable = "Approved", "ok", True

    for i, v in enumerate(["Halden Fiber", "Harbor Telecom", "Copperline Travel", "Pinegate Supplies", "Tessera Print",
                           "Quill & Marrow LLP", "Basalt Systems"]):
        amount = [2100.0, 890.0, 1420.6, 318.4, 640.0, 7200.0, 1980.0][i]
        q = [w.inv(v, f"{CODE[v]}-{6100 + i * 7}", amount, 6 + i * 6, "waiting_gr", f"45999904{10 + i}")]
        reversed_gr = w.gr(None, -amount, 25, VENDORS[v][3], VENDORS[v][2], "Reversed", "")
        w.po(f"45999904{10 + i}", v, amount * 9, round(amount * 5, 2), queue=q, note="Room for about 3 more invoices",
             grs=[reversed_gr, w.gr(None, amount, 26, VENDORS[v][3], VENDORS[v][2], "Reversed", "")])

    w.prs += [
        PurchaseRequest(number="2099990702", company="1391", vendor="Fernhill Safety", status="Approved", approved=True, to_convert=True,
                        currency="USD", text="Spill kits, all sites", owner="Marcus Hale", value=7250.0, delivery_date=ago(-30), note="1 invoice waits for it"),
        PurchaseRequest(number="2099990611", company="1279", vendor="Orchard Staffing", status="Approved", approved=True, to_convert=True,
                        currency="USD", text="Temporary staff, January to March", owner="Marcus Hale", value=47520.0, delivery_date=ago(-90)),
        PurchaseRequest(number="2099990588", company="1320", vendor="Basalt Systems", status="In Approval", approved=False, to_convert=False,
                        currency="CAD", text="Storage expansion", owner="Priya Nair", value=4300.0, note="With its second approver"),
        PurchaseRequest(number="2099990412", company="1391", vendor="Halden Fiber", status="Converted", approved=True, to_convert=False,
                        currency="USD", text="Fiber link, December 2026", owner="Priya Nair", value=8412.5, po="4599990127", invoice_ids=[hf1.id]),
    ]
    w.inv("Fernhill Safety", "6611", 6980.0, 6, "no_po", "PR 2099990702")
    w.prs[1].invoice_ids = [w.invoices[-1].id]

    # -- shared invoices ----------------------------------------------------------------------
    def share(person: str, group: str, po: str, lines: list[tuple[str, str, int, float]], existing: list[tuple[float, int]],
              inv: Invoice, room: float = 20000.0, notes: list[str] | None = None) -> Share:
        billed = round(sum(x[3] for x in lines), 2)
        grs = [w.gr(inv, a, d, person, inv.currency) for a, d in existing]
        have = round(sum(a for a, _ in existing), 2)
        post = round(max(0.0, billed - have), 2)
        return Share(key=f"{inv.number}|{inv.vendor_id}|GRREQ|{group.upper()}", person=person, group=group, pos=po.split("/"), coding=f"WBS 9-{group[:3].upper()}-01",
                     lines=[ShareLine(item=i, account=a, page=p, amount=m) for i, a, p, m in lines], billed=billed, grs=grs,
                     existing_gr=have, to_post=post, over=round(max(0.0, have - billed), 2), room=room,
                     short=round(max(0.0, post - room), 2), notes=notes or [])

    people = ["Priya Nair", "Marcus Hale", "Elena Voss", "Theo Lindqvist", "Dana Whitlock"]
    accounts = ["media-prod", "media-staging", "innovation-lab", "tolling-core", "data-warehouse", "shared-services", "backup-archive"]

    def acct(n: int) -> str:
        return f"9410 2207 {1100 + n}"

    nim = [
        share("Theo Lindqvist", "media", "4599990015/4599990016", [("media-prod", acct(83), 3, 9120.4), ("media-staging", acct(90), 3, 1530.0)],
              [(9000.0, 13)], nc, 0.0, ["The PO has nothing left. A new PR is needed before the GR."]),
        share("Dana Whitlock", "labs-east", "4599990033", [("labs-east", acct(4), 4, 940.15)], [], nc),
        share("Dana Whitlock", "labs-west", "4599990034", [("labs-west", acct(5), 4, 370.1)], [], nc),
        share("Priya Nair", "tolling", "4599989990", [("tolling-core", acct(17), 2, 8240.75)], [(8240.75, 4)], nc),
        share("Marcus Hale", "data", "4599990002", [("data-warehouse", acct(52), 2, 5310.1)], [(5310.1, 7)], nc),
        share("Elena Voss", "shared", "4599990041", [("shared-services", acct(60), 3, 3769.58)], [(3900.0, 7)], nc,
              notes=["GR 5099771442 is $130.42 too much. Reverse it and post the right amount."]),
    ]
    shared = [SharedInvoice(invoice_id=nc.id, period="November 1 - November 30, 2026", currency="USD", total=nc.amount, shares=nim)]
    extra = ["Ines Okoro", "Callum Reyes", "Mirela Dunn", "Joaquín Østergaard-Fitzwilliam", "Sana Petrov", "Hugo Lang", "Wren Castellan"]
    big = w.inv("Nimbus Cloud", "5498120", 48211.37, 45, "waiting_gr", "4599990015", shared=True)
    left, parts = 48211.37, []
    for i, person in enumerate(people + extra):
        amount = round(left if i == 11 else rnd.uniform(700, 6200), 2)
        left = round(left - amount, 2)
        name = accounts[i % 7] + ("" if i < 7 else "-eu")
        cut = round(amount * 0.8, 2)
        parts.append(share(person, f"team{i}", f"459998{1000 + i}", [(name, acct(200 + i), 2 + i // 4, cut), (name + "-dev", acct(300 + i), 2 + i // 4, round(amount - cut, 2))],
                           [] if i in (3, 8, 10) else [(amount, 20 + i)], big))
    shared.append(SharedInvoice(invoice_id=big.id, period="October 2026", currency="USD", total=big.amount, shares=parts))

    def pair(inv: Invoice, period: str, rows: list[tuple[str, str, str, float, bool]]) -> None:
        shared.append(SharedInvoice(invoice_id=inv.id, period=period, currency=inv.currency, total=inv.amount, shares=[
            share(p, item.split(",")[0].lower().replace(" ", ""), po, [(item, "", 1, amount)], [(amount, 6)] if done else [], inv)
            for p, po, item, amount, done in rows]))

    pair(bc1, "November 2026", [("Marcus Hale", "4599990060", "R. Castellan, 100 hours", 14500.0, False), ("Priya Nair", "4599990061", "J. Okoro, 96 hours", 13920.0, True)])
    pair(ht1, "December 2026", [("Theo Lindqvist", "4599989950", "North site, circuit 4", 1180.0, False), ("Elena Voss", "4599989951", "Hill site, circuit 9", 940.0, False), ("Dana Whitlock", "4599989952", "Bay site, circuit 11", 1325.0, True)])
    pair(ht2, "November 2026", [("Theo Lindqvist", "4599989950", "North site, circuit 4", 1180.0, False), ("Elena Voss", "4599989951", "Hill site, circuit 9", 940.0, True), ("Dana Whitlock", "4599989952", "Bay site, circuit 11", 1325.0, True)])
    ct2 = w.inv("Copperline Travel", "CT-7719", 2894.55, 26, "ready", "4599990319", "Yes", shared=True)
    pair(ct2, "November 2026", [("Priya Nair", "4599990077", "3 trips", 2210.4, True), ("Marcus Hale", "4599990078", "1 trip", 684.15, True)])
    bc2 = w.inv("Brightline Consulting", "BC-112", 27840.0, 48, "ready", "4599990060/4599990061", "Yes", shared=True)
    pair(bc2, "October 2026", [("Marcus Hale", "4599990060", "R. Castellan, 104 hours", 15080.0, True), ("Priya Nair", "4599990061", "J. Okoro, 88 hours", 12760.0, True)])
    tp2 = w.inv("Tessera Print", "TP-3290", 2299.50, 29, "to_pay", "4599990102", "Yes", shared=True)
    pair(tp2, "", [("Dana Whitlock", "4599990102", "Door signs", 1200.0, True), ("Theo Lindqvist", "4599990103", "Floor labels", 1099.5, True)])
    ps2 = w.inv("Pinegate Supplies", "PG-5533", 1260.0, 3, "waiting_gr", "4599990301", shared=True)
    pair(ps2, "December 2026", [("Theo Lindqvist", "4599990301", "Paper and toner", 760.0, False), ("Dana Whitlock", "4599990302", "Kitchen", 500.0, False)])

    # -- the rest of the open invoices, then paid ones ------------------------------------------
    names = list(VENDORS)
    fill = {"no_po": 7, "waiting_gr": 5, "ready": 9, "to_pay": 11}
    for stage, count in fill.items():
        for i in range(count):
            v = names[(i * 5 + len(stage)) % len(names)]
            amount = round(rnd.choice([1, 1, 3, 9]) * rnd.uniform(180, 2600), 2)
            age = rnd.randint(1, 24) if i % 4 else rnd.randint(30, 96)
            number = f"{CODE[v]}-{7300 + len(w.invoices)}"
            po = f"45999905{10 + len(w.invoices) % 80}"
            extra_kw = {"flags": ["Over 60 Days"]} if age > 60 else {}
            if stage == "no_po":
                w.inv(v, number, amount, age, stage, **extra_kw)
            else:
                w.inv(v, number, amount, age, stage, po, "Yes" if stage != "waiting_gr" else "No", **extra_kw)
    w.inv("Halden Fiber", "HF-CR-114", -640.0, 7, "to_pay", "4599989931", "Yes", description="Credit for a missed service window",
          flags=["Credit Memo"])
    w.inv("Brightline Consulting", "BC-UK-07", 18240.0, 12, "to_pay", "4599990061", "Yes", currency="GBP", net=18240.0)
    w.inv("Orchard Staffing", "EXP-0612", 86.4, None, "ready", "N/A", "N/A", invoice_date=None, description="Employee expense",
          flags=["No Vendor ID"], findings=["The tracker has no invoice date and no received date."], days=None, file_id="", file_name="")
    big.findings = ["Three people still have a GR to post.", "The PDF total equals the tracker."]
    cl2.findings = ["The PO is $2,075.00 short. Ask Elena Voss for another PO."]
    cl2.flags = ["PO Short"]
    for i in range(150):
        v = names[(i * 7) % len(names)]
        age = 32 + i * 2 + rnd.randint(0, 6)
        amount = round(rnd.choice([1, 1, 2, 8]) * rnd.uniform(120, 2900), 2)
        found = w.inv(v, f"{CODE[v]}-{5000 + i}", amount, age, "paid", f"45999880{10 + i % 80}", "Yes")
        found.payment_date = min(TODAY, found.date_recorded + timedelta(days=rnd.randint(9, 34)))
        found.paid_by, found.file_id, found.days = "AP Team", "" if i % 3 else found.file_id, None
    for p in paid:
        p.days = None
    twice = [
        w.inv("Harbor Telecom", "88-20377", 3445.0, 63, "paid", "4599989950", "Yes", payment_date=ago(31), paid_by="AP Team", days=None),
        w.inv("Harbor Telecom", "88-20377", 3445.0, 24, "to_pay", "4599989950", "Yes", id="88-20377|917602|2"),
        w.inv("Pinegate Supplies", "PG-5410", 684.2, 88, "paid", "4599990301", "Yes", payment_date=ago(60), paid_by="AP Team", days=None),
        w.inv("Pinegate Supplies", "PG-5410", 684.2, 71, "paid", "4599990301", "Yes", id="PG-5410|917890|2", payment_date=ago(38), paid_by="AP Team", days=None),
    ]
    duplicates = [
        Duplicate(key="88-20377|917602|DUP|2", vendor="Harbor Telecom", number="88-20377", invoice_ids=[twice[0].id, twice[1].id],
                  open=True, paid_twice=False, same_amount=True, detail="One of the two rows is already paid. The other one is ready to pay."),
        Duplicate(key="PG-5410|917890|DUP|2", vendor="Pinegate Supplies", number="PG-5410", invoice_ids=[twice[2].id, twice[3].id],
                  open=False, paid_twice=True, same_amount=True, detail="Both rows are marked paid."),
    ]

    w.invoices.sort(key=lambda i: (i.received or date(2026, 1, 1), i.id))
    for n, i in enumerate(w.invoices):
        i.row = n + 4
    row = {i.id: i.row for i in w.invoices}
    for c in changes:
        c.row = row[c.invoice_id]
    order = {"sure": 0, "suggested": 1}
    changes.sort(key=lambda c: order["sure" if c.sure else "suggested"])

    # -- files --------------------------------------------------------------------------------
    by = {i.number: i for i in w.invoices}

    def issue(inv: Invoice | None, kind: str, sev: str, title: str, found: str, correct: str, what: str, **kw) -> FileIssue:
        return FileIssue(key=f"{inv.number + '|' + inv.vendor_id if inv else kw.get('file_id', 'x') + '|'}|FILE|{title.upper().replace(' ', '')}",
                         invoice_id=inv.id if inv else "", kind=kind, severity=sev, title=title, found=found, correct=correct,
                         what_to_do=what, **{"file_id": inv.file_id if inv and kind != "missing" else "", **kw})

    def folder(company: str, stage: str) -> str:
        return f"C:\\Users\\sample\\Finance\\{company} - Sample Services\\Accounts Payable\\Vendors' Invoices {stage}"

    ready = [i for i in w.invoices if i.stage == "to_pay" and i.file_id]
    files = [
        issue(bs1, "move", "high", "Wrong Company", f"1279, Not Recorded In SAP\n{bs1.file_name}", f"1320, Not Recorded In SAP\n{bs1.file_name}", "Move the PDF to the 1320 folder.",
              correct_folder=folder("1320", "Not Recorded in SAP"), detail="The tracker and the bill-to address both say 1320."),
        issue(fs2, "missing", "high", "PDF Not Found", "Looked in 10 folders", f"1391, Not Recorded In SAP\n{fs2.file_name}", "Save the invoice from the email into this folder.",
              correct_name=fs2.file_name, correct_folder=folder("1391", "Not Recorded in SAP")),
        issue(ready[0], "move", "medium", "Recorded, Not Moved", f"{ready[0].company}, Not Recorded In SAP\n{ready[0].file_name}", f"{ready[0].company}, Awaiting Payment\n{ready[0].file_name}",
              "Move the PDF to Awaiting Payment.", correct_folder=folder(ready[0].company, "Recorded in SAP Awaiting Payment"),
              detail=f"It was recorded on {ready[0].date_recorded:%B} {ready[0].date_recorded.day}."),
        issue(ready[1], "move", "medium", "Recorded, Not Moved", f"{ready[1].company}, Not Recorded In SAP\n{ready[1].file_name}", f"{ready[1].company}, Awaiting Payment\n{ready[1].file_name}",
              "Move the PDF to Awaiting Payment.", correct_folder=folder(ready[1].company, "Recorded in SAP Awaiting Payment")),
        issue(ps1, "rename", "medium", "Amount Differs in the Name", ps1.file_name.replace("412.18", "421.18"), ps1.file_name,
              "Rename the file. The invoice itself says $412.18.", correct_name=ps1.file_name),
        issue(hf1, "rename", "low", "Date Differs in the Name", hf1.file_name.replace("-2026 ", "-2025 "), hf1.file_name,
              "Rename the file.", correct_name=hf1.file_name),
        issue(cl2, "rename", "low", "Name Not in the House Format", "scan0042 corvane.pdf", cl2.file_name, "Rename the file.", correct_name=cl2.file_name),
        issue(ct2, "missing", "medium", "Only in the Cloud Folder List", "Looked in 10 folders", f"1279, Awaiting Payment\n{ct2.file_name}", "Find the PDF and save it here.",
              correct_name=ct2.file_name, correct_folder=folder("1279", "Recorded in SAP Awaiting Payment")),
        issue(None, "other", "low", "Not in the Tracker", "1280, Not Recorded In SAP\nHarbor Telecom Inv. 88-20502 12-18-2026 $3,445.00.pdf", "A tracker row, or another folder",
              "Add the invoice to the tracker, or file the PDF where it belongs.", file_id="pdf-x1"),
        issue(None, "other", "low", "Not in the Tracker", "1391, Not Recorded In SAP\nStatement December.pdf", "Outside the invoice folders",
              "It looks like a statement, not an invoice.", file_id="pdf-x2"),
    ]

    # -- marks, news ----------------------------------------------------------------------------
    done1, late = by["HF-20931"], ready[2]
    late_key = f"{late.number}|{late.vendor_id}|GR|YES"
    seven = datetime(2026, 12, 22, 7, 58)
    marks = {
        late_key: Mark(status="done", at=datetime(2026, 12, 21, 9, 12), label=f"{late.vendor} {late.number}, GR to Yes"),
        "TP-3290|917418|GRREQ|DOORSIGNS": Mark(status="emailed", at=datetime(2026, 12, 18, 10, 2), label="Tessera Print TP-3290, GR request to Dana Whitlock"),
        f"{nc.number}|{nc.vendor_id}|GRREQ|LABS-EAST": Mark(status="emailed", at=datetime(2026, 12, 21, 15, 40), label="Nimbus Cloud 5530917, GR request to Dana Whitlock"),
        f"{by['CT-7719'].number}|917311|GR|YES": Mark(status="done", at=seven, label="Copperline Travel CT-7719, GR to Yes"),
    }
    late.gr = "No"
    settling = w.gr(late, late.net, 5, VENDORS[late.vendor][3], late.currency)
    po = w.po(late.po_numbers[0], late.vendor, round(late.net * 3, 2), 0, grs=[settling], note="Room for about 2 more invoices")
    changes.insert(0, Change(
        key=late_key, invoice_id=late.id, field="GR", column="O", row=late.row, now="No", to="Yes", title="GR Posted",
        why="The GR carries this invoice number.", next="Ready to record in SAP.", sure=True, confidence="High",
        po_numbers=[po.number], gr_docs=[settling.doc],
        checks=[check("PO", po.number, po.number), check("Reference", late.number, late.number)]))
    checked = [
        Checked(key=late_key, invoice_id=late.id, kind="change", label="GR to Yes", ok=False, detail="Marked done yesterday, but the tracker still says No."),
        Checked(key=f"{by['CT-7719'].number}|917311|GR|YES", invoice_id=by["CT-7719"].id, kind="change", label="GR to Yes", ok=True, detail="The tracker says Yes."),
    ]
    news = [
        News(kind="sap", invoice_id=done1.id, text="PR 2099990412 became PO 4599990127."),
        News(kind="sap", invoice_id=qm1.id, text="PO 4599990088 was approved."),
        News(kind="sap", invoice_id=os1.id, text="Marcus Hale posted a GR for 77120."),
        News(kind="sap", invoice_id=hf2.id, text="Priya Nair posted the second GR for HF-20877."),
        News(kind="new_invoice", invoice_id=ps2.id, text="New: Pinegate Supplies PG-5533, $1,260.00."),
        News(kind="new_invoice", invoice_id=os2.id, text="New: Orchard Staffing 77164, $3,960.00."),
        News(kind="ready", invoice_id=ct2.id, text="CT-7719 is ready to record."),
        News(kind="flag", invoice_id=cl2.id, text="PO 4599989910 is now short by $2,075.00."),
    ]

    for p in w.pos.values():  # as the engine says it: is there room for this one, after the ones before it
        room = p.left
        for q in p.queue:
            room = round(room - q.amount, 2)
            q.fits = room >= -max(0.01, min(q.amount * 0.005, 25.0))
    snap = Snapshot(
        run=RunInfo(today=TODAY, refreshed_at=datetime(2026, 12, 22, 9, 32), tracker_saved_at=datetime(2026, 12, 22, 9, 27),
                    exports_date=TODAY, claude_run_at=datetime(2026, 12, 22, 9, 6), held_suggestions=2),
        changes=changes, checked=checked, pos=list(w.pos.values()), prs=w.prs, files=files, shared=shared,
        invoices=w.invoices, news=news, marks=marks, duplicates=duplicates)
    snap.metrics = metrics(w.invoices)
    return Snapshot.model_validate(snap.model_dump())


def metrics(invoices: list[Invoice]) -> Metrics:
    still = [i for i in invoices if i.stage in STAGES]

    def money(rows: list[Invoice]) -> list[Money2]:
        out: dict[str, float] = {}
        for i in rows:
            out[i.currency] = out.get(i.currency, 0) + i.amount
        return [Money2(currency=c, amount=a) for c, a in sorted(out.items(), key=lambda x: x[0] != "USD")]

    def group(key, rows: list[Invoice]) -> list[NamedCount]:
        found: dict[str, list[Invoice]] = {}
        for i in rows:
            found.setdefault(key(i), []).append(i)
        out = [NamedCount(name=k, count=len(v), amounts=money(v), oldest_days=max((i.days or 0) for i in v)) for k, v in found.items()]
        return sorted(out, key=lambda x: -x.count)

    bands = [("0 to 15 Days", 0, 15), ("16 to 30 Days", 16, 30), ("31 to 60 Days", 31, 60), ("Over 60 Days", 61, 9999)]
    aging = []
    for name, lo, hi in bands:
        rows = [i for i in still if lo <= (i.days or 0) <= hi]
        aging.append(NamedCount(name=name, count=len(rows), amounts=money(rows), oldest_days=max((i.days or 0 for i in rows), default=None)))
    record = [21, 19, 20, 18, 17, 19, 16, 17, 15, 15, 14, 11]
    pay = [36, 25, 31, 19, 29, 40, 17, 33, 21, 26, 30, 14]
    received = [96, 88, 104, 99, 107, 112, 118, 104, 109, 112, 97, 83]
    months = []
    for n in range(12):
        m = date(2026, n + 1, 1)
        months.append(MonthPoint(month=f"{m:%Y-%m}", received=received[n], recorded=received[n] + [-6, 3, -5, 2, 4, -8, -9, 4, -8, 3, 5, 7][n],
                                 paid=received[n] + [-9, -4, 1, -3, 6, -2, -11, 2, 3, -6, 4, -12][n], days_to_record=record[n], days_to_pay=pay[n]))
    months[0].days_to_pay = None
    history = []
    day, gen = TODAY - timedelta(days=41), random.Random(4)
    level = {s: len([i for i in still if i.stage == s]) for s in STAGES}
    start = {s: v + e for (s, v), e in zip(level.items(), (4, 3, 6, 2, -2), strict=True)}
    while day <= TODAY:
        if day.weekday() < 5:
            t = 1 - (TODAY - day).days / 41
            by_stage = {s: max(0, round(start[s] + (level[s] - start[s]) * t + (gen.uniform(-1.6, 1.6) if t < 1 else 0))) for s in STAGES}
            history.append(DayPoint(day=day, open=sum(by_stage.values()), by_stage=by_stage))
        day += timedelta(days=1)
    return Metrics(
        stages=[StageTotal(stage=s, count=level[s], amounts=money([i for i in still if i.stage == s])) for s in STAGES],
        months=months, aging=aging, people=group(lambda i: i.waiting_on, still), vendors=group(lambda i: i.vendor, still)[:8], history=history)


def text() -> str:
    data = json.dumps(build().model_dump(mode="json"), ensure_ascii=False, separators=(",", ":"))
    return ("/* Made-up data for a plain browser: written by tests/page/make_mock.py, do not edit. */\n"
            f"AP.mockSnapshot = {data};\n")


if __name__ == "__main__":
    OUT.write_text(text(), encoding="utf-8")
    s = build()
    still = [i for i in s.invoices if i.stage in STAGES]
    print(f"{len(still)} open of {len(s.invoices)}, {len(s.changes)} changes, {len(s.pos)} POs, {len(s.prs)} PRs, "
          f"{len(s.shared)} shared, {len(s.files)} files, {OUT.stat().st_size // 1024} KB")
