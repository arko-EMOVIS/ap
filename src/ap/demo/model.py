"""The made-up world as plain data, before it is written out as SAP exports, a tracker, PDFs and
the data folder. Nothing in here comes from real files."""

from __future__ import annotations

import datetime as dt
import random
import re
from dataclasses import dataclass, field

COMPANIES = {
    1279: ("1279 - Emovis Technologies US", "1279 - Tech US", 2791),
    1280: ("1280 - Emovis Operations NA (Puerto Rico)", "1280 - Puerto Rico", 2801),
    1320: ("1320 - Emovis Technologies Quebec", "1320 - Quebec", 3201),
    1391: ("1391 - Emovis US, Inc", "1391 - US", 3911),
}

PEOPLE = ["Priya Nair", "Marcus Hale", "Elena Voss", "Theo Lindqvist", "Dana Whitlock"]
RECORDER = "Dana Whitlock"

# name -> supplier id (9xxxxx cannot be a real one)
VENDORS = {
    "Halden Fiber": 900101, "Orchard Staffing": 900102, "Quill & Marrow LLP": 900103,
    "Tessera Print": 900104, "Corvane Legal": 900105, "Pinegate Supplies": 900106,
    "Nimbus Cloud": 900107, "Brightline Consulting": 900108, "Harbor Telecom": 900109,
    "Copperline Travel": 900110, "Larkspur Janitorial": 900111, "Juniper Software": 900112,
    "Bramblewood Security": 900113, "Kestrel Couriers": 900114, "Osprey Insurance": 900115,
    "Falconer Translation": 900116, "Ironwood Electric": 900117, "Marlowe Recruiting": 900118,
    "Saffron Catering": 900119, "Cinder Valley Water": 900120, "Redwing Glass": 900121,
    "Quarry Lane Signs": 900122, "Aster Field Events": 900123,
    "Gull Bay Cleaning": 900124,
}


def r2(x: float) -> float:
    return round(x + 0.0, 2)


@dataclass
class Receipt:
    amount: float
    days_ago: int
    reference: str = ""
    by: str = "Priya Nair"
    mvt: int = 101


@dataclass
class Line:
    text: str
    value: float
    received: float = 0.0
    invoiced: float = 0.0
    line: int = 10


@dataclass
class Po:
    number: str
    company: int
    vendor: str
    currency: str
    lines: list[Line]
    status: str
    owner: str
    receipts: list[Receipt] = field(default_factory=list)
    wbs: str = ""
    cost_center: str = ""
    gl: str = "69990000"
    delivery_in: int = 30  # days from today


@dataclass
class Pr:
    number: str
    company: int
    text: str
    value: float
    status: str
    source: str  # "rtp" or "mp"
    created_by: str
    currency: str = "USD"
    vendor: str = ""  # Minor Purchasing only
    po: str = ""
    wbs: str = ""
    cost_center: str = ""
    gl: str = "69990000"


@dataclass
class Row:
    """A tracker row."""

    company: int
    vendor: str
    number: str | int
    invoice_date: dt.date
    amount: float
    description: str
    requestor: str
    prpo: str | int
    gr: str
    currency: str = "USD"
    vendor_id: int | None = None
    tax: float | None = None
    gst: float | None = None
    qst: float | None = None
    received: dt.date | None = None
    recorded: dt.date | None = None
    paid: dt.date | None = None
    paid_by: str = ""
    last_update: dt.date | None = None
    notes: str = ""
    gl: str | int | None = None
    cost: str | None = None
    file_name: str = ""
    row: int = 0  # set when the tracker is laid out


@dataclass
class PdfSpec:
    """Where a PDF goes: company folder, stage, name (without .pdf) and what is printed on it."""

    company: int
    stage: str  # "not_recorded" | "awaiting" | "paid"
    name: str
    row: Row
    vendor: str
    pages: int = 1
    printed_po: str = ""
    dated: str = ""  # how the invoice date is printed, when not in words
    original: str = ""  # a cloud credit memo names the invoice it corrects
    accounts: list[tuple[str, str, float]] = field(default_factory=list)  # cloud invoices


class World:
    def __init__(self, today: dt.date, seed: int = 20261222) -> None:
        self.today = today
        self.rng = random.Random(seed)
        self.rows: list[Row] = []
        self.pos: dict[str, Po] = {}
        self.prs: dict[str, Pr] = {}
        self.pdfs: list[PdfSpec] = []
        self.extra_pdfs: list[PdfSpec] = []
        self.other_pos: list[dict] = []
        self.other_prs: list[dict] = []
        self.cases: list[dict] = []  # what each row is there to show, with the intended answer
        self.state: dict = {"invoice_refs": {}, "keywords": {}, "invoice_items": {}}
        self.setup: dict = {"closed_wbs": ["1320-900001"], "current_wbs": ["1320-900002"]}
        self.marks: dict = {}
        self.suggestions: list[str] = []
        self.history_days: list[dict] = []
        self.aws_sheet: dict = {}
        self._numbers: list[str] = []

    # -- helpers --------------------------------------------------------------------------
    def day(self, ago: int) -> dt.date:
        return self.today - dt.timedelta(days=ago)

    def vid(self, vendor: str) -> int:
        return VENDORS[vendor]

    def number(self, prefix: str) -> str:
        """A new PO ('4599') or PR ('2099') number, never one digit away from another."""
        while True:
            n = prefix + f"{self.rng.randrange(10**6):06d}"
            if all(_far(n, other) for other in self._numbers):
                self._numbers.append(n)
                return n

    def po(self, company: int, vendor: str, lines, *, owner: str = "Priya Nair",
           currency: str = "USD", status: str = "", receipts=None, **kw) -> Po:
        lines = lines if isinstance(lines, list) else [lines]
        for i, ln in enumerate(lines):
            ln.line = 10 * (i + 1)
        total = sum(ln.value for ln in lines)
        status = status or ("Approved" if total >= 5000 else "Without release strategy")
        p = Po(self.number("4599"), company, vendor, currency, lines, status, owner,
               receipts or [], **kw)
        if not p.receipts:
            got = r2(sum(ln.received for ln in lines))
            if got > 0:
                p.receipts = [Receipt(got, self.rng.randrange(8, 40), by=owner)]
        self.pos[p.number] = p
        return p

    def pr(self, company: int, text: str, value: float, *, status: str = "Approved",
           source: str = "rtp", created_by: str = "Marcus Hale", **kw) -> Pr:
        q = Pr(self.number("2099"), company, text, r2(value), status, source, created_by, **kw)
        if q.source == "mp" and not q.vendor:
            raise ValueError("a Minor Purchasing PR needs a vendor")
        self.prs[q.number] = q
        return q

    def row(self, company: int, vendor: str, number, amount: float, *, ago: int,
            description: str, requestor: str = "Priya Nair", prpo: str | int = "No",
            gr: str = "No", currency: str = "USD", vendor_id: int | None = -1,
            received_ago: int | None = None, pdf: str | None = "auto", pages: int = 1,
            **kw) -> Row:
        date = self.day(ago)
        r = Row(company, vendor, number, date, r2(amount), description, requestor, prpo, gr,
                currency=currency,
                vendor_id=self.vid(vendor) if vendor_id == -1 else vendor_id, **kw)
        r.received = self.day(received_ago if received_ago is not None else max(ago - 2, 0))
        r.last_update = r.last_update or self.day(min(max(ago - 2, 1), 9))
        r.file_name = file_name(r)
        self.rows.append(r)
        # past invoices have their PDF only while they are recent
        if pdf and not (r.paid and (self.today - r.paid).days > 45):
            stage = stage_of(r)
            name = r.file_name
            self.pdfs.append(PdfSpec(company, stage, name, r, vendor, pages))
        return r

    def pdf_of(self, row: Row) -> PdfSpec:
        return next(p for p in self.pdfs if p.row is row)

    def key(self, row: Row, field_: str, value: str) -> str:
        """The mark key: invoice|vendor id|field|value (PLAN §1)."""
        vid = "" if row.vendor_id is None else row.vendor_id
        value = re.sub(r"\s+", "", value).replace(",", "/").upper()
        return f"{row.number}|{vid}|{field_}|{value}"

    def suggest(self, row: Row, field_: str, value: str) -> None:
        """A suggestion Claude's run offered."""
        self.suggestions.append(self.key(row, field_, value))

    def mark(self, row: Row, field_: str, value: str, *, days_ago: int) -> None:
        self.marks[self.key(row, field_, value)] = {
            "status": "done", "note": "", "days_ago": days_ago,
            "label": f"{row.vendor} {row.number}: {field_} to {value}"}

    def case(self, cid: str, title: str, row: Row | None, *, prpo=None, gr=None,
             flags=(), note: str = "") -> None:
        self.cases.append({
            "id": cid, "title": title, "note": note, "row": row,
            "expect_prpo": None if prpo is None else str(prpo),
            "expect_gr": gr, "flags": list(flags),
        })


def _far(a: str, b: str) -> bool:
    if len(a) != len(b):
        return True
    return sum(x != y for x, y in zip(a, b, strict=True)) > 2


def money_text(amount: float, currency: str) -> str:
    symbol = {"CAD": "CAD$", "EUR": "€", "GBP": "£"}.get(currency, "$")
    body = f"({abs(amount):,.2f})" if amount < 0 else f"{amount:,.2f}"
    return symbol + body


def file_name(r: Row) -> str:
    """The tracker's File Name formula."""
    d = r.invoice_date
    return (f"{r.vendor} Inv. {r.number} {d.month}-{d.day}-{d.year} "
            f"{money_text(r.amount, r.currency)}")


def status_of(r: Row) -> str:
    """The tracker's Status formula."""
    prpo, gr = str(r.prpo).strip().upper(), r.gr.strip().upper()
    if r.paid_by.upper() == "N/A":
        return "N/A"
    ref = prpo not in ("N/A", "NO", "")
    ok = prpo == "N/A" or (ref and gr == "YES")
    if ok and r.recorded:
        return "Recorded"
    if prpo == "N/A" or (ref and gr == "YES" and r.vendor_id and str(r.number)):
        return "Ready to Record"
    return "Pending"


def stage_of(r: Row) -> str:
    st = status_of(r)
    if st != "Recorded":
        return "not_recorded"
    return "paid" if r.paid else "awaiting"
