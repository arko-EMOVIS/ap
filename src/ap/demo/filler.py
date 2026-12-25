"""The ordinary rows around the scenes: open ones that are already right in the tracker, ready
ones, recorded ones waiting for payment, 14 months of paid history, and SAP rows of other company
codes. Sizes match a normal month: about 60 open, 10 ready, 20 recorded and not paid."""

from __future__ import annotations

from ap.demo.model import RECORDER, VENDORS, Line, Po, Receipt, Row, World, r2, status_of

ITEMS = [  # vendor, what was bought: words that appear in no suggestion
    ("Halden Fiber", "Conduit and pull boxes"), ("Orchard Staffing", "Front desk cover"),
    ("Tessera Print", "Envelope reorder"), ("Corvane Legal", "Trademark filing"),
    ("Pinegate Supplies", "Break room restock"), ("Harbor Telecom", "Handset replacements"),
    ("Larkspur Janitorial", "Window washing visit"), ("Juniper Software", "Extra seats"),
    ("Bramblewood Security", "Camera lens swap"), ("Kestrel Couriers", "Overnight parcels"),
    ("Osprey Insurance", "Certificate fee"), ("Falconer Translation", "Meeting interpreter"),
    ("Ironwood Electric", "Lighting retrofit visit"), ("Marlowe Recruiting", "Screening pack"),
    ("Saffron Catering", "Workshop catering"), ("Cinder Valley Water", "Dispenser service call"),
    ("Redwing Glass", "Partition glazing"), ("Quarry Lane Signs", "Wayfinding decals"),
    ("Aster Field Events", "Conference booth fee"),
]
NO_PO_VENDORS = [  # nothing in SAP for these
    ("Copperline Travel", ["Airport transfer", "Hotel block, offsite", "Rail tickets",
                           "Visa handling", "Shuttle bookings", "Travel desk fee"]),
]


class _Picker:
    def __init__(self, w: World) -> None:
        self.w = w
        self.n = 0

    def item(self) -> tuple[str, str]:
        vendor, text = ITEMS[self.n % len(ITEMS)]
        self.n += 1
        return vendor, text

    def amount(self, low: float = 200.0, high: float = 9000.0) -> float:
        return r2(self.w.rng.randrange(int(low * 100), int(high * 100)) / 100)

    def person(self) -> str:
        return self.w.rng.choice(["Priya Nair", "Marcus Hale", "Elena Voss", "Theo Lindqvist",
                                  "Dana Whitlock"])

    def number(self, vendor: str) -> str:
        initials = "".join(part[0] for part in vendor.split() if part[0].isalpha())
        return f"{initials}{self.w.rng.randrange(10000, 99999)}"


def _company(pick: _Picker) -> tuple[int, str]:
    c = pick.w.rng.choices([1391, 1279, 1280, 1320], weights=[5, 3, 1, 1])[0]
    return c, "CAD" if c == 1320 else "USD"


def _taxes(company: int, net: float) -> tuple[float, dict]:
    if company != 1320:
        return net, {}
    gst, qst = r2(net * 0.05), r2(net * 0.09975)
    return r2(net + gst + qst), {"gst": gst, "qst": qst}


def build_open(w: World) -> None:
    pick = _Picker(w)

    def add(company, cur, vendor, text, net, prpo, gr, *, ago, person) -> Row:
        amount, taxes = _taxes(company, net)
        return w.row(company, vendor, pick.number(vendor), amount, ago=ago, currency=cur,
                     description=text, requestor=person, prpo=prpo, gr=gr, **taxes)

    def po(company, cur, vendor, text, net, owner, **kw) -> Po:
        return w.po(company, vendor, Line(text, **kw.pop("line", {"value": net})), owner=owner,
                    currency=cur, **kw)

    # no PR or PO yet
    for vendor, texts in NO_PO_VENDORS:
        for text in texts[:6]:
            c, cur = _company(pick)
            add(c, cur, vendor, text, pick.amount(150, 2500), "No", "No",
                ago=w.rng.randrange(3, 75), person=pick.person())
    # PO waiting for approval
    for i in range(7):
        vendor, text = pick.item()
        c, cur = _company(pick)
        net, who = pick.amount(5200, 24000), pick.person()
        p = po(c, cur, vendor, text, net, who, status="Hold" if i == 3 else "Awaiting Aproval")
        add(c, cur, vendor, text, net, f"{p.number}-PA", "No", ago=w.rng.randrange(4, 40),
            person=who)
    # PR waiting for approval
    for i in range(6):
        vendor, text = pick.item()
        c, cur = _company(pick)
        net, who = pick.amount(400, 12000), pick.person()
        source = "mp" if net < 5000 else "rtp"
        q = w.pr(c, text, net, status="Hold" if i == 4 else "Awaiting Aproval", source=source,
                 created_by=who, currency=cur, vendor=vendor if source == "mp" else "",
                 cost_center="E999999002")
        add(c, cur, vendor, text, net, f"PR {q.number}", "No", ago=w.rng.randrange(2, 30),
            person=who)
    # approved PO, nothing received
    for _ in range(9):
        vendor, text = pick.item()
        c, cur = _company(pick)
        net, who = pick.amount(), pick.person()
        p = po(c, cur, vendor, text, net, who)
        add(c, cur, vendor, text, net, p.number, "No", ago=w.rng.randrange(3, 55), person=who)
    # part received
    for _ in range(5):
        vendor, text = pick.item()
        c, cur = _company(pick)
        net, who = pick.amount(1000, 9000), pick.person()
        got = r2(net * 0.4)
        p = po(c, cur, vendor, text, net, who, line={"value": net, "received": got},
               receipts=[Receipt(got, w.rng.randrange(2, 20), "", who)])
        add(c, cur, vendor, text, net, p.number, "Partial", ago=w.rng.randrange(8, 50), person=who)
    # ready to record
    for _ in range(7):
        vendor, text = pick.item()
        c, cur = _company(pick)
        net, who = pick.amount(), pick.person()
        p = po(c, cur, vendor, text, net, who, line={"value": net, "received": net},
               receipts=[Receipt(net, w.rng.randrange(1, 12), "", who)])
        add(c, cur, vendor, text, net, p.number, "Yes", ago=w.rng.randrange(3, 28), person=who)


def build_ready(w: World) -> None:
    """Ready to record without a PO: a GL and a cost center or WBS. Some with a PO have them too."""
    rows = [  # company, vendor, number, days ago, amount, taxes, what, GL, cost center or WBS
        (1391, "Copperline Travel", "CT-60411", 16, 1284.60, {}, "Rail tickets", 625100,
         "13910100"),
        (1391, "Osprey Insurance", "OI-7730", 11, 2150.00, {}, "Certificate fee", 616000,
         "13910200"),
        (1279, "Kestrel Couriers", "KC-31877", 13, 96.35, {"tax": 6.35}, "Overnight parcels",
         626000, "1279-410001-2"),
        (1320, "Falconer Translation", "FT-2208", 9, 1149.75, {"gst": 50.00, "qst": 99.75},
         "Meeting interpreter", "622600/622700", "13200300/1320-160004"),
    ]
    for company, vendor, number, ago, amount, taxes, what, gl, cost in rows:
        row = w.row(company, vendor, number, amount, ago=ago, description=what,
                    currency="CAD" if company == 1320 else "USD", requestor="Dana Whitlock",
                    prpo="N/A", gr="N/A", **taxes)
        row.gl, row.cost = gl, cost
    both = [r for r in w.rows if status_of(r) == "Ready to Record" and r.prpo != "N/A"]
    for n, row in enumerate(both[::3]):
        row.gl, row.cost = 604000 + 100 * (n % 4), f"{row.company}0{100 * (n % 3 + 1)}"


def build_recorded(w: World) -> None:
    """Recorded in SAP, waiting to be paid."""
    pick = _Picker(w)
    pick.n = 5
    for i in range(20):
        vendor, text = pick.item()
        c, cur = _company(pick)
        net, who = pick.amount(), pick.person()
        amount, taxes = _taxes(c, net)
        ago = w.rng.randrange(8, 45)
        recorded = w.day(w.rng.randrange(1, min(ago - 2, 18)))
        if i % 6 == 5:
            prpo: str | int = "N/A"
        else:
            p = w.po(c, vendor, Line(text, net, net, net), owner=who, currency=cur)
            prpo = int(p.number)
        w.row(c, vendor, pick.number(vendor), amount, ago=ago, currency=cur, description=text,
              requestor=who, prpo=prpo, gr="N/A" if prpo == "N/A" else "Yes", recorded=recorded,
              last_update=recorded, **taxes)


def build_history(w: World, count: int) -> None:
    """Paid invoices over the last 14 months."""
    pick = _Picker(w)
    pick.n = 11
    vendors_no_po = [v for v, _ in NO_PO_VENDORS]
    for i in range(count):
        vendor, text = pick.item() if i % 7 else (vendors_no_po[0], "Travel bookings")
        c, cur = _company(pick)
        net, who = pick.amount(), pick.person()
        amount, taxes = _taxes(c, net)
        ago = 12 + int((i + w.rng.random()) * 410 / count)  # spread evenly over 14 months
        received = max(ago - w.rng.randrange(1, 8), 1)
        recorded = max(received - w.rng.randrange(2, 30), 1)
        paid = max(recorded - w.rng.randrange(3, 35), 1)
        if i % 5 == 4 or vendor in vendors_no_po:
            prpo: str | int = "N/A"
        else:
            receipts = [Receipt(net, min(ago + 1, recorded + 5), "", who)]
            if i % 23 == 7:  # a receipt, its cancellation, and the receipt again
                receipts += [Receipt(net, recorded + 4, "Cancellation GR", who, 102),
                             Receipt(net, recorded + 3, "", who)]
            lines = Line(text, net, net, net)
            if i % 9 == 2:  # two lines on one PO
                first = r2(net * 0.6)
                lines = [Line(text, first, first, first),
                         Line(f"{text}, delivery", r2(net - first), r2(net - first),
                              r2(net - first))]
            p = w.po(c, vendor, lines, owner=who, currency=cur, receipts=receipts,
                     delivery_in=-ago)
            prpo = int(p.number)
        paid_by = ["AUTOPAY", "Theo Lindqvist", "Paid", "Priya Nair"][w.rng.randrange(4)]
        number: str | int = pick.number(vendor)
        if i % 3 == 0:
            number = w.rng.randrange(700000, 899999)
        row = w.row(c, vendor, number, amount, ago=ago, received_ago=received, currency=cur,
                    description=text, requestor=who, prpo=prpo,
                    gr="N/A" if prpo == "N/A" else "Yes", recorded=w.day(recorded),
                    paid=w.day(paid), paid_by=paid_by, last_update=w.day(paid), **taxes)
        if vendor in vendors_no_po:
            row.vendor_id = VENDORS[vendor]


def build_other_companies(w: World) -> None:
    """SAP rows of company codes AP does not look at: the engine has to filter them out."""
    names = ["Vellum Atelier", "Fjord Works", "Mistral Ateliers", "Baltic Cable Co"]
    for i in range(70):
        company = [1255, 1295, 1393][i % 3]
        currency = ["EUR", "EUR", "GBP"][i % 3]
        value = r2(w.rng.randrange(10000, 900000) / 100)
        number = w.number("4599")
        w.other_pos.append({
            "po": number, "company": company, "currency": currency, "value": value,
            "vendor": names[i % len(names)].upper(), "supplier": 900900 + i % len(names),
            "text": "Fournitures atelier", "owner": "NOOR HADDAD", "ago": w.rng.randrange(1, 300),
        })
        if i % 2:
            w.other_prs.append({"pr": w.number("2099"), "company": company, "value": value,
                                "currency": currency, "po": number})


def check_sizes(w: World) -> dict[str, int]:
    out: dict[str, int] = {}
    for r in w.rows:
        st = status_of(r)
        key = "paid" if st == "Recorded" and r.paid else st
        out[key] = out.get(key, 0) + 1
    return out


__all__ = ["RECORDER", "build_history", "build_open", "build_other_companies", "build_ready",
           "build_recorded", "check_sizes"]
