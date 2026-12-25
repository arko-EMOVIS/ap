"""The email folder of the made-up company: one saved email for each thing New Invoices has to
get right. ``CASES.md`` lists them. Vendors, numbers and POs are those of the made-up tracker
and SAP."""

from __future__ import annotations

import datetime as dt
import os
from pathlib import Path

import pymupdf

from ap.demo.model import VENDORS, PdfSpec, Po, Row, World
from ap.demo.msg_file import File, Mail
from ap.demo.pdfs import render

EMAILS = "Invoice Emails"


def _po(w: World, text: str) -> Po:
    return next(p for p in w.pos.values() if any(ln.text == text for ln in p.lines))


def _invoice(w: World, vendor: str, number: str, amount: float, ago: int, what: str, *,
             company: int = 1391, currency: str = "USD", po: str = "", pages: int = 1,
             dated: str = "", **taxes: float) -> bytes:
    row = Row(company, vendor, number, w.day(ago), amount, what, "", "No", "No",
              currency=currency, **taxes)
    doc = render(PdfSpec(company, "", "", row, vendor, pages, printed_po=po, dated=dated), [])
    try:
        return doc.tobytes(deflate=True, no_new_id=True)
    finally:
        doc.close()


def _scanned(pdf: bytes) -> bytes:
    """The same pages as pictures, without any text."""
    out = pymupdf.open()
    with pymupdf.open(stream=pdf) as doc:
        for page in doc:
            new = out.new_page(width=page.rect.width, height=page.rect.height)
            new.insert_image(new.rect, stream=page.get_pixmap(dpi=110).tobytes("png"))
    try:
        return out.tobytes(deflate=True, no_new_id=True)
    finally:
        out.close()


def _two_ways(w: World) -> int:
    """How many days ago a date was that can be read with the day or the month first."""
    for ago in range(2, 75):
        d = w.day(ago)
        if d.day <= 12 and d.day != d.month:
            other = dt.date(d.year, d.day, d.month)
            if other <= w.day(1) + dt.timedelta(days=30):
                return ago
    return 2


def _mails(w: World) -> list[tuple[int, str, Mail]]:
    """(days ago, vendor, email)."""
    halden = _po(w, "Halden splicing permits Laval").number
    larkspur = _po(w, "Restroom paper order").number
    quill = _po(w, "Monthly retainer").number
    radio = _po(w, "Radio link survey").number
    shelving = next(r for r in w.rows if r.number == "PS-3318")
    decals = next(r for r in w.rows if r.number == "TP-9021")
    two = _two_ways(w)
    d = w.day(two)

    def one(vendor: str, subject: str, *files: File, **kw) -> Mail:
        site = "".join(c for c in vendor.lower() if c.isalnum())
        return Mail(subject=subject, sender=f"{vendor} Billing",
                    address=f"billing@{site}.example", attached=list(files), **kw)

    return [
        (0, "Halden Fiber", one(
            "Halden Fiber", "Invoice HF-30702",
            File("HF-30702.pdf", _invoice(
                w, "Halden Fiber", "HF-30702", 4599.0, 2, "Splicing permits, Laval", company=1320,
                currency="CAD", po=halden, gst=200.0, qst=399.0)))),
        (0, "Harbor Telecom", one(
            "Harbor Telecom", "Radio link survey, invoice 10-2026",
            File("Invoice 10-2026.pdf", _invoice(
                w, "Harbor Telecom", "10-2026", 4100.0, 3, "Radio link survey", po=radio)),
            File("Time sheets.pdf", _scanned(_invoice(
                w, "Harbor Telecom", "10-2026", 4100.0, 3, "Radio link survey"))))),
        (1, "Copperline Travel", one(
            "Copperline Travel", "Your travel desk invoice",
            File("invoice.pdf", _invoice(
                w, "Copperline Travel", "CT-61877", 1312.4, two, "Hotel block, spring offsite",
                dated=f"{d.month}/{d.day}/{d.year}")))),
        (1, "Quill & Marrow LLP", one(
            "Quill & Marrow LLP", "Retainer and extra hours",
            File("QM-0931.pdf", _invoice(
                w, "Quill & Marrow LLP", "QM-0931", 3850.0, 4, "Retainer and extra hours",
                po=quill)))),
        (1, "Larkspur Janitorial", one(
            "Larkspur Janitorial", "Credit memo LJ-1022-CM",
            File("LJ-1022-CM.pdf", _invoice(
                w, "Larkspur Janitorial", "LJ-1022-CM", -85.5, 3, "Credit, soap refills",
                po=larkspur)))),
        (2, "Cinder Valley Water", one(
            "Cinder Valley Water", "Scanned invoice",
            File("Scan_0044.pdf", _scanned(_invoice(
                w, "Cinder Valley Water", "CVW-5602", 212.35, 5, "Cooler bottles"))))),
        (3, "Orchard Staffing", one(
            "Orchard Staffing", "Invoice OS-4502",
            File("OS-4502.pdf", _invoice(
                w, "Orchard Staffing", "OS-4502", 1980.0, 5, "Temporary staffing")))),
        (2, "Orchard Staffing", one(
            "Orchard Staffing", "Corrected invoice OS-4502",
            File("OS-4502 corrected.pdf", _invoice(
                w, "Orchard Staffing", "OS-4502", 1890.0, 5, "Temporary staffing")))),
        (4, "Pinegate Supplies", one(
            "Pinegate Supplies", "Second copy of PS-3318",
            File("PS-3318.pdf", _invoice(
                w, "Pinegate Supplies", "PS-3318", shelving.amount,
                (w.today - shelving.invoice_date).days, "Warehouse shelving",
                po=str(shelving.prpo))))),
        (4, "Tessera Print", one(
            "Tessera Print", "Invoice TP-9021",
            File("TP-9021.pdf", _invoice(
                w, "Tessera Print", "TP-9021", 2287.45, (w.today - decals.invoice_date).days,
                "Window decals for the depot", po=str(decals.prpo))))),
        (1, "Copperline Travel", one(
            "Copperline Travel", "Your statement is ready",
            body="View it online: https://travel.example/statement")),
        (3, "Marlowe Recruiting", one(
            "Marlowe Recruiting", "Open items",
            File("Open items.xlsx", b"PK made up"))),
    ]


def write_emails(w: World, folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for n, (ago, vendor, mail) in enumerate(_mails(w)):
        assert vendor in VENDORS
        at = dt.datetime.combine(w.day(ago), dt.time(7, 45 - n), dt.UTC)
        mail.date = at
        path = folder / f"{vendor}, {mail.subject}.msg"
        path.write_bytes(mail.bytes())
        os.utime(path, (at.timestamp(), at.timestamp()))
    return folder
