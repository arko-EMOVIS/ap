"""What is in the made-up world: one scene per thing the app has to get right, then filler and
history. ``CASES.md`` says the same in words; ``tests/demo`` checks the list matches."""

from __future__ import annotations

import datetime as dt

from ap.demo.model import (
    PEOPLE,
    Line,
    PdfSpec,
    Receipt,
    Row,
    World,
    file_name,
    r2,
)

PENDING_PO = "Awaiting Aproval"  # SAP's own spelling


def build_scenes(w: World) -> None:
    _pr_became_po(w)
    _goods_receipts(w)
    _approvals_and_room(w)
    _closed_wbs(w)
    _credit_and_monthly(w)
    _suggestions(w)
    _notation(w)
    _cloud(w)
    _consultants(w)
    _marked_done(w)
    _file_problems(w)
    _to_pay(w)


def _pr_became_po(w: World) -> None:
    po = w.po(1391, "Halden Fiber", Line("Splice kit order", 3240.00), owner="Marcus Hale")
    pr = w.pr(1391, "Splice kit order", 3240.00, source="mp", vendor="Halden Fiber",
              po=po.number)
    r = w.row(1391, "Halden Fiber", "HF-30417", 3240.00, ago=9,
              description="Splice kits, rack room", requestor="Marcus Hale", prpo=f"PR {pr.number}")
    w.case("pr_became_po", "PR became a PO", r, prpo=po.number, gr="No", flags=["No GR"])


def _goods_receipts(w: World) -> None:
    po = w.po(1391, "Orchard Staffing", Line("Temp staffing week block", 12960.00, 6480.00),
              owner="Elena Voss", receipts=[Receipt(6480.00, 2, "OS-4410", "Elena Voss")])
    r = w.row(1391, "Orchard Staffing", "OS-4410", 6480.00, ago=11,
              description="Temporary staffing, data entry", requestor="Elena Voss", prpo=po.number)
    w.case("gr_by_reference", "GR posted with the invoice number as Reference", r,
           prpo=po.number, gr="Yes", flags=["Ready to Record"])

    po = w.po(1391, "Tessera Print", Line("Window decal batch", 2187.45, 2187.45),
              owner="Theo Lindqvist",
              receipts=[Receipt(2187.45, 4, "DN 7731", "Theo Lindqvist")])
    r = w.row(1391, "Tessera Print", "TP-9021", 2187.45, ago=13,
              description="Window decals for the depot", requestor="Theo Lindqvist",
              prpo=po.number)
    w.case("gr_by_amount", "GR that equals the invoice to the cent", r, prpo=po.number, gr="Yes",
           flags=["Ready to Record"])

    po = w.po(1391, "Pinegate Supplies", Line("Shelving and bins", 8900.00, 8900.00),
              owner="Priya Nair",
              receipts=[Receipt(5340.00, 24, "", "Priya Nair"),
                        Receipt(3560.00, 1, "", "Priya Nair")])
    r = w.row(1391, "Pinegate Supplies", "PS-3318", 8900.00, ago=30, pages=3,
              description="Warehouse shelving", requestor="Priya Nair", prpo=po.number,
              gr="Partial")
    w.case("gr_completed", "A partial GR, completed yesterday", r, prpo=po.number, gr="Yes",
           flags=["Ready to Record"])


def _approvals_and_room(w: World) -> None:
    po = w.po(1391, "Harbor Telecom", Line("Rack cabinet install", 5600.00), owner="Theo Lindqvist")
    r = w.row(1391, "Harbor Telecom", "HT-55120", 5600.00, ago=16,
              description="Cabinet install, north gantry", requestor="Theo Lindqvist",
              prpo=f"{po.number}-PA")
    w.case("po_approved", "PO approved since the tracker said -PA", r, prpo=po.number, gr="No",
           flags=["No GR"])

    po = w.po(1391, "Corvane Legal", Line("Contract review matter Ashgrove", 10000.00, 9000.00,
                                           9000.00), owner="Dana Whitlock")
    w.row(1391, "Corvane Legal", "CL-2101", 9000.00, ago=64, description="Ashgrove review",
          requestor="Dana Whitlock", prpo=po.number, gr="Yes", recorded=w.day(50),
          paid=w.day(31), paid_by="AUTOPAY", last_update=w.day(31))
    r = w.row(1391, "Corvane Legal", "CL-2207", 3000.00, ago=12,
              description="Ashgrove review, second round", requestor="Dana Whitlock",
              prpo=po.number)
    w.case("po_short", "PO too small: another PR or PO is needed", r, prpo=f"{po.number}/ ",
           gr="No", flags=["New PO Needed", "No GR"])

    po = w.po(1391, "Quill & Marrow LLP", Line("Monthly retainer", 30000.00, 28500.00, 27000.00),
              owner="Elena Voss",
              receipts=[Receipt(27000.00, 40, "", "Elena Voss"),
                        Receipt(1500.00, 3, "", "Elena Voss")])
    for k in range(1, 4):
        w.row(1391, "Quill & Marrow LLP", f"QM-0{890 - k * 7}", 1500.00, ago=30 * k + 8,
              description="Monthly retainer", requestor="Elena Voss", prpo=po.number, gr="Yes",
              recorded=w.day(30 * k - 4), paid=w.day(30 * k - 20 if k > 1 else 6),
              paid_by="AUTOPAY", last_update=w.day(30 * k - 20 if k > 1 else 6))
    r = w.row(1391, "Quill & Marrow LLP", "QM-0903", 1500.00, ago=8, description="Monthly retainer",
              requestor="Elena Voss", prpo=po.number)
    w.case("running_low", "PO running low after this invoice", r, prpo=po.number, gr="Yes",
           flags=["PO Running Low", "Ready to Record"])

    po = w.po(1391, "Kestrel Couriers", Line("Courier batch", 4200.00, 4200.00),
              owner="Marcus Hale", receipts=[Receipt(4200.00, 6, "", "Marcus Hale")])
    first = w.row(1391, "Kestrel Couriers", "KC-881", 4200.00, ago=21,
                  description="Courier batch, autumn", requestor="Marcus Hale", prpo=po.number,
                  gr="Yes")
    r = w.row(1391, "Kestrel Couriers", "KC-902", 4200.00, ago=7,
              description="Courier batch, winter", requestor="Marcus Hale", prpo=po.number)
    w.case("po_used_up_first", "Ready invoice that uses up its PO", first, prpo=po.number,
           gr="Yes", flags=["PO Used Up", "Ready to Record"])
    w.case("po_used_up", "Nothing left on the PO: an older invoice takes it", r,
           prpo=f"{po.number}/ ", gr="No", flags=["New PO Needed"])


def _closed_wbs(w: World) -> None:
    old = w.po(1320, "Halden Fiber", Line("Splicing permits Laval", 20000.00, 5000.00, 5000.00),
               currency="CAD", owner="Theo Lindqvist", wbs="1320-900001-2-1")
    new = w.po(1320, "Halden Fiber", Line("Halden splicing permits Laval", 15000.00),
               currency="CAD", owner="Theo Lindqvist", wbs="1320-900002-2-1")
    w.pr(1320, "Halden splicing permits Laval", 15000.00, currency="CAD",
         created_by="Theo Lindqvist", po=new.number, wbs="1320-900002-2-1")
    r = w.row(1320, "Halden Fiber", "HF-30560", r2(5000 + 250 + 498.75), ago=10, currency="CAD",
              gst=250.00, qst=498.75, description="Splicing permits, Laval",
              requestor="Theo Lindqvist", prpo=old.number)
    w.case("closed_wbs", "PO on a closed WBS, with its replacement", r, prpo=new.number, gr="No",
           flags=["PO on closed WBS", "Replacement PO ready"])


def _credit_and_monthly(w: World) -> None:
    po = w.po(1391, "Larkspur Janitorial", Line("Restroom paper order", 5000.00, 850.00),
              owner="Dana Whitlock", receipts=[Receipt(850.00, 3, "", "Dana Whitlock")])
    a = w.row(1391, "Larkspur Janitorial", "LJ-1010", 600.00, ago=19, description="Paper towels",
              requestor="Dana Whitlock", prpo=po.number)
    b = w.row(1391, "Larkspur Janitorial", "LJ-1022", 400.00, ago=15, description="Soap refills",
              requestor="Dana Whitlock", prpo=po.number)
    c = w.row(1391, "Larkspur Janitorial", "LJ-1010-CM", -150.00, ago=12,
              description="Credit, damaged towels", requestor="Dana Whitlock", prpo=po.number)
    w.case("credit_invoice_a", "Invoice netted with a credit memo (1 of 2)", a, prpo=po.number,
           gr="Yes", flags=["Ready to Record"])
    w.case("credit_invoice_b", "Invoice netted with a credit memo (2 of 2)", b, prpo=po.number,
           gr="Yes", flags=["Ready to Record"])
    w.case("credit_memo", "Credit memo recorded with its invoices", c, prpo=po.number, gr="No",
           flags=["Netted with invoice"])

    po = w.po(1391, "Juniper Software", Line("Monthly hosting", 24000.00, 21000.00, 18000.00),
              owner="Priya Nair",
              receipts=[Receipt(18000.00, 70, "", "Priya Nair"),
                        Receipt(3000.00, 5, "", "Priya Nair")])
    for k in range(1, 7):
        w.row(1391, "Juniper Software", f"JS-0{k}01", 3000.00, ago=60 + 30 * k,
              description="Monthly hosting", prpo=po.number, gr="Yes", recorded=w.day(30 * k + 40),
              paid=w.day(30 * k + 25), paid_by="AUTOPAY", last_update=w.day(30 * k + 25))
    old = w.row(1391, "Juniper Software", "JS-1101", 3000.00, ago=41, description="Monthly hosting",
                prpo=po.number)
    new = w.row(1391, "Juniper Software", "JS-1201", 3000.00, ago=11, description="Monthly hosting",
                prpo=po.number)
    w.case("monthly_older", "Monthly service: the older invoice gets the GR", old, prpo=po.number,
           gr="Yes", flags=["PO Running Low", "Ready to Record"])
    w.case("monthly_newer", "Monthly service: the newer invoice waits", new, prpo=po.number,
           gr="No", flags=["Older invoice first", "PO Used Up", "No GR"])


def _suggestions(w: World) -> None:
    on_row = w.po(1391, "Bramblewood Security", Line("Gate access badges", 4750.00),
                  owner="Priya Nair")
    other = w.po(1391, "Bramblewood Security", Line("Gate badge reorder", 4750.00, 4750.00),
                 owner="Priya Nair", receipts=[Receipt(4750.00, 3, "", "Priya Nair")])
    r = w.row(1391, "Bramblewood Security", "BS-660", 4750.00, ago=14,
              description="Access badges, second batch", prpo=on_row.number)
    w.case("gr_blank_reference", "GR with a blank Reference on another PO (suggestion)", r,
           prpo=on_row.number, gr="No", flags=["No GR"],
           note=f"Suggests Yes (GR on {other.number})")
    w.suggest(r, "GR", f"Yes (GR on {other.number})")

    po = w.po(1391, "Osprey Insurance", Line("Fleet policy endorsement", 7400.00, 7400.00),
              owner="Dana Whitlock", receipts=[Receipt(7400.00, 9, "", "Dana Whitlock")])
    r = w.row(1391, "Osprey Insurance", "OI-5540", 7400.00, ago=17, pages=2,
              description="Policy change fee", requestor="Dana Whitlock")
    w.pdf_of(r).printed_po = po.number
    w.state["invoice_refs"][str(r.number)] = [[po.number, None, str(r.vendor_id)]]
    w.case("po_printed", "PO printed on the invoice PDF (suggestion)", r, prpo=po.number,
           gr="Yes", flags=["PO on invoice"])
    w.suggest(r, "PR/PO", po.number)
    w.suggest(r, "GR", "Yes")

    po = w.po(1391, "Falconer Translation", Line("Document translation French", 1980.00),
              owner="Marcus Hale")
    r = w.row(1391, "Falconer Translation", "FT-214", 1980.00, ago=6,
              description="Translation of French documents", requestor="Marcus Hale")
    w.case("held_suggestion", "A suggestion only the rules found: held until Claude's next run", r,
           prpo=po.number, gr="No", flags=["Possible PR/PO found"])


def _notation(w: World) -> None:
    po = w.po(1391, "Ironwood Electric", Line("Panel upgrade materials", 3675.00, 3675.00),
              owner="Theo Lindqvist", receipts=[Receipt(3675.00, 5, "", "Theo Lindqvist")])
    typo = po.number[:6] + po.number[5] + po.number[6:]  # one digit typed twice
    r = w.row(1391, "Ironwood Electric", "IE-7781", 3675.00, ago=18,
              description="Panel upgrade parts", requestor="Theo Lindqvist", prpo=typo)
    w.case("po_typo", "Typo in the PO number", r, prpo=po.number, gr="Yes",
           flags=["PO number looks wrong", "Ready to Record"])
    w.suggest(r, "PR/PO", po.number)
    w.suggest(r, "GR", "Yes")

    a = w.po(1391, "Marlowe Recruiting", Line("Placement fee, analyst", 2000.00, 2000.00),
             owner="Elena Voss", receipts=[Receipt(2000.00, 6, "", "Elena Voss")])
    b = w.po(1391, "Marlowe Recruiting", Line("Placement fee, dispatcher", 1500.00, 1500.00),
             owner="Elena Voss", receipts=[Receipt(1500.00, 4, "", "Elena Voss")])
    cell = f"{a.number}, {b.number}"
    both = f"{a.number}/{b.number}"  # the same POs, as the engine writes them
    r = w.row(1391, "Marlowe Recruiting", "MR-3302", 3500.00, ago=15,
              description="Placement fees", requestor="Elena Voss", prpo=cell)
    w.case("several_pos", "Several POs in one cell", r, prpo=both, gr="Yes",
           flags=["Ready to Record"])

    po = w.po(1320, "Tessera Print", Line("Bilingual signage print", 4000.00, 4000.00),
              currency="CAD", owner="Elena Voss",
              receipts=[Receipt(4000.00, 3, "", "Elena Voss")])
    r = w.row(1320, "Tessera Print", "TP-9140", 4599.00, ago=12, currency="CAD", gst=200.00,
              qst=399.00, description="Bilingual signage", requestor="Elena Voss", prpo=po.number)
    w.case("cad_taxes", "CAD with GST and QST: the PO is net of both", r, prpo=po.number,
           gr="Yes", flags=["Ready to Record"])

    d = w.day(5)
    r = w.row(1391, "Dana Whitlock", f"EXPENSE-{d:%m%d%y}", 86.40, ago=5, vendor_id=None,
              description="Parking and mileage", requestor="Dana Whitlock", prpo="N/A", gr="N/A")
    w.case("employee_expense", "Employee expense: no vendor ID, no PO needed", r, prpo="N/A",
           gr="N/A", note="No PO needed: nothing to match. Vendor Setup")

    a = w.po(1391, "Saffron Catering", Line("Team lunch order", 940.00, 940.00), owner="Priya Nair",
             receipts=[Receipt(940.00, 4, "INV-7001", "Priya Nair")])
    b = w.po(1391, "Cinder Valley Water", Line("Cooler water delivery", 315.20),
             owner="Marcus Hale")
    r1 = w.row(1391, "Saffron Catering", "INV-7001", 940.00, ago=9, description="Team lunch",
               requestor="Priya Nair", prpo=a.number)
    r2_ = w.row(1391, "Cinder Valley Water", "INV-7001", 315.20, ago=8,
                description="Cooler bottles", requestor="Marcus Hale", prpo=b.number)
    w.case("shared_number_a", "Two vendors share an invoice number (1 of 2)", r1, prpo=a.number,
           gr="Yes", flags=["Ready to Record"])
    w.case("shared_number_b", "Two vendors share an invoice number (2 of 2)", r2_, prpo=b.number,
           gr="No", flags=["No GR"])


CLOUD = "Nimbus Cloud"
# group, owner, PO text, coding, accounts (name, made-up id, this month's amount)
CLOUD_GROUPS = [
    ("PLATFORM", "Priya Nair", "Cloud platform accounts", "69990000 / 1279-900100-1",
     [("nimbus_platform_prod", "999000000011", 8210.40),
      ("nimbus_platform_test", "999000000012", 1904.15)]),
    ("TOLLING", "Marcus Hale", "Cloud tolling accounts", "69990000 / 1279-900100-2",
     [("tolling_prod", "999000000021", 12044.90), ("tolling_stage", "999000000022", 2310.05)]),
    ("DATA", "Elena Voss", "Cloud data accounts", "69990000 / 1279-900100-3",
     [("data_lake", "999000000031", 6125.75)]),
    ("WEB", "Theo Lindqvist", "Cloud web accounts", "69990000 / 1279-900100-4",
     [("web_public", "999000000041", 940.20), ("web_preview", "999000000042", 118.85)]),
    ("SHARED", "Dana Whitlock", "Cloud shared accounts", "69990000 / CC E999999001",
     [("shared_network", "999000000051", 2480.30), ("shared_audit", "999000000052", 311.10)]),
]
CLOUD_INVOICE, CLOUD_CREDIT = "5990001234", "5990001288"
CREDIT_ACCOUNT = ("tolling_prod", "999000000021", -260.00)


def _cloud(w: World) -> None:
    totals = {g[0]: r2(sum(a for _, _, a in g[4])) for g in CLOUD_GROUPS}
    total = r2(sum(totals.values()))
    pos = {}
    for key, owner, text, _coding, _accounts in CLOUD_GROUPS:
        bill = totals[key]
        posted = bill if key == "PLATFORM" else 0.0  # one owner has posted already
        history = r2(bill * 0.96)
        receipts = [Receipt(history, 34, "", owner)]
        if posted:
            receipts.append(Receipt(posted, 2, CLOUD_INVOICE, owner))
        pos[key] = w.po(
            1279, CLOUD,
            [Line(text, r2(bill * 7), r2(history + posted), history)],
            owner=owner, receipts=receipts, cost_center="E999999001", status="Approved")
    cell = ", ".join(p.number for p in pos.values())
    accounts = [a for g in CLOUD_GROUPS for a in g[4]]
    month = (w.today.replace(day=1) - dt.timedelta(days=1))
    period = f"{month:%B} 1 - {month:%B} {month.day}, {month.year}"
    prev = w.row(1279, CLOUD, "5990000977", r2(total * 0.96), ago=36, description="Cloud usage",
                 requestor=", ".join(PEOPLE), prpo=cell, gr="Yes", recorded=w.day(24),
                 paid=w.day(9), paid_by="AUTOPAY", last_update=w.day(9))
    r = w.row(1279, CLOUD, int(CLOUD_INVOICE), total, ago=6,
              description=f"Cloud usage - {month:%B %Y}", requestor=", ".join(PEOPLE),
              prpo=cell, gr="Partial", pages=4)
    w.pdf_of(r).accounts = accounts
    c = w.row(1279, CLOUD, int(CLOUD_CREDIT), CREDIT_ACCOUNT[2], ago=4,
              description=f"Service credit - {month:%B %Y}", requestor="Marcus Hale",
              prpo=pos["TOLLING"].number, pages=2)
    w.pdf_of(c).accounts = [CREDIT_ACCOUNT]
    w.pdf_of(c).original = CLOUD_INVOICE
    w.case("cloud_shared", "Cloud invoice shared by five owners", r, prpo=cell, gr="Partial",
           flags=["Partial GR"])
    w.case("cloud_credit", "Cloud credit memo netted against its invoice", c,
           prpo=pos["TOLLING"].number, gr="No", flags=["Netted with invoice"])

    def doc(number, date, credit, original, rows, amount):
        return {
            "path": w.pdf_of(rows).name + ".pdf", "number": number, "credit": credit,
            "date": date.isoformat(), "period": period, "original": original, "total": amount,
            "lines": {name: {"id": acc, "page": page, "amount": amt}
                      for (name, acc, amt), page in zip(
                          w.pdf_of(rows).accounts, account_pages(w.pdf_of(rows)), strict=True)},
            "ties": True,
        }

    w.state["aws_docs"] = {
        CLOUD_INVOICE: doc(CLOUD_INVOICE, r.invoice_date, False, None, r, total),
        CLOUD_CREDIT: doc(CLOUD_CREDIT, c.invoice_date, True, CLOUD_INVOICE, c,
                          CREDIT_ACCOUNT[2]),
    }
    w.setup["tax_gl"] = {"GST": "44990001", "QST": "44990002"}
    w.setup["cloud_vendor_ids"] = [str(w.vid(CLOUD))]
    w.setup["cloud_groups"] = [
        {"key": key, "owner": owner, "po": pos[key].number, "coding": coding,
         "accounts": [a for a, _, _ in accts]}
        for key, owner, _text, coding, accts in CLOUD_GROUPS]
    w.aws_sheet = {
        "rows": [(f"{name} ({acc})", owner, int(pos[key].number), r2(amt * 0.96), amt)
                 for key, owner, _t, _c, accts in CLOUD_GROUPS for name, acc, amt in accts],
        "months": [f"{prev.invoice_date:%b-%y}", f"{r.invoice_date:%b-%y}"],
        "invoices": [str(prev.number), CLOUD_INVOICE],
        "account": "999000000000",
    }
    key = f"{CLOUD_INVOICE}|{r.vendor_id}|GRREQ|TOLLING"
    w.state["gr_emailed"] = {key: w.day(2).isoformat()}
    w.marks[key] = {"status": "emailed", "note": "Sent the table to Marcus", "days_ago": 2,
                    "label": f"{CLOUD} {CLOUD_INVOICE}: GR request to Marcus Hale"}


ACCOUNTS_PER_PAGE = 3


def account_pages(spec: PdfSpec) -> list[int]:
    """The page each account is printed on: page 1 is the summary."""
    return [2 + i // ACCOUNTS_PER_PAGE for i in range(len(spec.accounts))]


def _consultants(w: World) -> None:
    people = [("Noor Haddad", 72, 95.00, "Marcus Hale"), ("Felix Brandt", 64, 110.00, "Elena Voss"),
              ("Ines Moreau", 80, 88.00, "Theo Lindqvist")]
    number = "BC-2211"
    pos, items, refs = [], [], []
    for i, (name, hours, rate, owner) in enumerate(people):
        amount = r2(hours * rate)
        posted = amount if i == 0 else 0.0
        receipts = [Receipt(posted, 3, number, owner)] if posted else []
        po = w.po(1279, "Brightline Consulting",
                  Line(f"Advisory hours, {name}", r2(amount * 6), posted), owner=owner,
                  receipts=receipts, status="Approved")
        pos.append(po)
        items.append({"ref": po.number, "amount": amount, "item": f"{name} ({hours} h)",
                      "page": i + 2})
        refs.append([po.number, amount, str(w.vid("Brightline Consulting"))])
    total = r2(sum(i["amount"] for i in items))
    cell = ", ".join(p.number for p in pos)
    r = w.row(1279, "Brightline Consulting", number, total, ago=10, pages=4,
              description="Advisory hours, three consultants", requestor="Marcus Hale",
              prpo=cell, gr="Partial")
    w.state["invoice_refs"][number] = refs
    w.state["invoice_items"][number] = items
    w.case("consultants", "Invoice billed per consultant, each on their own PO", r, prpo=cell,
           gr="Partial", flags=["Partial GR"])


def _marked_done(w: World) -> None:
    po = w.po(1391, "Tessera Print", Line("Route map posters", 1265.00, 1265.00),
              owner="Priya Nair", receipts=[Receipt(1265.00, 5, "", "Priya Nair")])
    r = w.row(1391, "Tessera Print", "TP-8990", 1265.00, ago=13, description="Route map posters",
              prpo=po.number, gr="Yes")
    w.case("done_reached", "Marked Done, and the tracker shows it", r, prpo=po.number, gr="Yes",
           flags=["Ready to Record"])
    w.mark(r, "GR", "Yes", days_ago=1)

    new = w.po(1391, "Harbor Telecom", Line("Radio link survey", 4100.00), owner="Theo Lindqvist")
    pr = w.pr(1391, "Radio link survey", 4100.00, source="mp", vendor="Harbor Telecom",
              po=new.number, created_by="Theo Lindqvist")
    r = w.row(1391, "Harbor Telecom", "HT-55188", 4100.00, ago=11,
              description="Radio link survey", requestor="Theo Lindqvist", prpo=f"PR {pr.number}")
    w.case("done_not_reached", "Marked Done, but the tracker still has the old value", r,
           prpo=new.number, gr="No", flags=["No GR"])
    w.mark(r, "PR/PO", new.number, days_ago=1)


def _file_case(w: World, cid: str, title: str, r: Row, issue: str) -> None:
    """A file problem on an otherwise ordinary open row."""
    w.case(cid, title, r, prpo=r.prpo, gr="No", flags=["No GR"], note=issue)


def _file_problems(w: World) -> None:
    def waiting(vendor, number, amount, ago, text, **kw) -> Row:
        po = w.po(1391, vendor, Line(text, amount), owner="Dana Whitlock")
        return w.row(1391, vendor, number, amount, ago=ago, description=text,
                     requestor="Dana Whitlock", prpo=po.number, **kw)

    r = waiting("Redwing Glass", "RG-441", 1820.00, 9, "Kiosk glass panel")
    w.pdf_of(r).company = 1279
    _file_case(w, "pdf_wrong_company", "PDF in the wrong company folder", r, "Wrong company folder")

    po = w.po(1391, "Quarry Lane Signs", Line("Lane marker set", 2240.00, 2240.00, 2240.00),
              owner="Priya Nair")
    r = w.row(1391, "Quarry Lane Signs", "QLS-118", 2240.00, ago=22, description="Lane markers",
              prpo=po.number, gr="Yes", recorded=w.day(1), last_update=w.day(1))
    w.pdf_of(r).stage = "not_recorded"
    w.case("pdf_wrong_stage", "Recorded, but the PDF is still in Not Recorded", r,
           note="Wrong folder for status")  # a recorded row is not matched again

    r = waiting("Aster Field Events", "AF-72", 2980.00, 12, "Booth rental kit")
    spec = w.pdf_of(r)
    other = w.day(13)
    spec.name = spec.name.replace(f"{r.invoice_date.month}-{r.invoice_date.day}-",
                                  f"{other.month}-{other.day}-")
    _file_case(w, "pdf_misnamed", "PDF name has the wrong date", r, "Name differs")

    r = waiting("Cinder Valley Water", "CVW-5521", 188.60, 7, "Filter cartridge")
    w.pdfs.remove(w.pdf_of(r))
    _file_case(w, "pdf_missing", "No PDF for the invoice", r, "PDF not found")

    ghost = Row(1391, "Redwing Glass", "RG-455", w.day(4), 612.75, "", "", "No", "No")
    ghost.file_name = file_name(ghost)
    w.extra_pdfs.append(PdfSpec(1391, "not_recorded", ghost.file_name, ghost, ghost.vendor))
    w.case("pdf_unexplained", "A PDF no tracker row explains", None, note="No tracker row")


def _to_pay(w: World) -> None:
    """One vendor with several recorded invoices and a credit memo: one payment for some of them."""
    w.row(1391, "Gull Bay Cleaning", "GB-690", 640.00, ago=64, prpo="N/A", gr="N/A",
          description="Office cleaning", requestor="Priya Nair", recorded=w.day(50),
          paid=w.day(31), paid_by="AUTOPAY", last_update=w.day(31))
    for number, amount, ago in (("GB-701", 640.00, 34), ("GB-702", 815.50, 30),
                                ("GB-703", 640.00, 20), ("GB-C12", -115.50, 18)):  # fmt: skip
        w.row(1391, "Gull Bay Cleaning", number, amount, ago=ago, prpo="N/A", gr="N/A",
              description="Office cleaning", requestor="Priya Nair", recorded=w.day(ago - 12),
              last_update=w.day(ago - 12))
