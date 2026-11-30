"""Fill With Sample Data: a story for a demo folder (Arko, November 24, 2026; Decisions 50).

A new demo folder is empty: no emails and no SAP data, so Match has nothing to pick. ``fill``
writes into it, as NEW files only:

- ``Inbox``: five made-up Outlook ``.msg`` emails (real files, written by ``msgfile.make_msg``);
- ``AP App/SAP Exports``: today's made-up SAP exports (PO list, Material Documents,
  requisitions, Minor Purchasing), in the layouts ``rules/exports.toml`` reads, made to fit the
  emails' invoices;

and then loads those exports into the folder's database the way *Load Today's Exports* does
(``sapdata_service.load``), so Match works at once. Nothing is overwritten (every file is made
with an exclusive create; a name that is there is skipped and said), moved or deleted. Nothing
is written outside the demo folder and its database. Everything is invented (``.example``
addresses, vendors that start with "Sample") and every PDF says MADE-UP SAMPLE.

The story (company 1391; the person picks it on the form, the demo folder has one Inbox):

1. Lakeside Hosting: an HTML email, one invoice, its PO has a goods receipt that covers it.
   Match, pick the PO and its GR: **Ready to Record**.
2. Brightside Cleaning: one email, two invoices, each on its own PO with a covering GR.
3. Northwind Freight: an invoice, a statement PDF and a statement spreadsheet (flag the PDF
   Statement and the sheet Other); the invoice's PO is covered.
4. Harbor Office Supply: an invoice whose PO has no goods receipt yet: it stays **Pending**
   with **No GR**.
5. Pinewood Printing: a plain-text question from a vendor, no attachment.

``Claude's reading, not confirmed``: the invoice amounts have no tax, so the GR check is on the
whole amount; the exports are dated ``today`` (their file times too), so they load at once.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pymupdf as fitz

from ap.app import sapdata_service
from ap.app.demo.msgfile import make_msg
from ap.app.demo.seed_20_inbox import _statement_xlsx
from ap.app.demo.seed_30_sapdata import _Day, _Po, _q, export_files
from ap.app.layout import layout_of
from ap.app.sample import invoice_pdf
from ap.config import Config
from ap.io.store import PROGRAM, Store

log = logging.getLogger(__name__)

MARK = "MADE-UP SAMPLE"
COMPANY = "1391"
PLANT = "US20"
TO = "ap@sample-company.example"
VENDOR_AREA, VENDOR_KIND = "sapdata", "vendor"
SAMPLE_PERSON = "Sam Sample"


@dataclass(frozen=True)
class Vendor:
    id: str
    name: str
    address: str  # the sender's address (.example)


LAKESIDE = Vendor("100901", "Sample Lakeside Hosting", "billing@lakeside-hosting.example")
BRIGHTSIDE = Vendor("100902", "Sample Brightside Cleaning", "accounts@brightside-cleaning.example")
NORTHWIND = Vendor("100903", "Sample Northwind Freight", "ar@northwind-freight.example")
HARBOR = Vendor("100904", "Sample Harbor Office Supply", "billing@harbor-office.example")
PINEWOOD = Vendor("100905", "Sample Pinewood Printing", "sam@pinewood-printing.example")
VENDORS = (LAKESIDE, BRIGHTSIDE, NORTHWIND, HARBOR, PINEWOOD)


@dataclass(frozen=True)
class SampleInvoice:
    vendor: Vendor
    number: str
    days_before: int  # the invoice date, before today
    amount: Decimal
    po: str
    what: str
    got: bool = True  # whether the PO has a goods receipt for it


A = SampleInvoice(LAKESIDE, "SL-2026-1101", 5, Decimal("2480.00"), "4510900001",
                  "Hosting, November")
B1 = SampleInvoice(BRIGHTSIDE, "BC-2201", 6, Decimal("640.00"), "4510900002",
                   "Office cleaning, first half of November")
B2 = SampleInvoice(BRIGHTSIDE, "BC-2202", 2, Decimal("415.50"), "4510900003",
                   "Office cleaning, second half of November")
C = SampleInvoice(NORTHWIND, "NF-7781", 4, Decimal("1195.25"), "4510900004",
                  "Freight, November shipments")
D = SampleInvoice(HARBOR, "HO-3310", 3, Decimal("860.00"), "4510900005",
                  "Office supplies", got=False)
INVOICES = (A, B1, B2, C, D)


@dataclass
class Report:
    """What ``fill`` did. ``written`` and ``skipped`` are paths relative to the folder."""

    written: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    emails: int = 0  # emails written now
    exports: int = 0  # export files written now
    loaded: bool = False  # the exports were loaded into the database
    load_note: str | None = None  # why not, or what was already so
    failed: list[str] = field(default_factory=list)  # files that could not be written
    problem: str | None = None

    @property
    def message(self) -> str:
        if self.problem:
            return self.problem
        parts = []
        if self.emails:
            parts.append(f"{self.emails} sample {'email' if self.emails == 1 else 'emails'}")
        if self.exports:
            parts.append("today's sample SAP exports")
        if parts:
            text = "Added " + " and ".join(parts) + "."
        else:
            text = "The sample data is already in this folder, so nothing was added."
        if self.skipped and parts:
            n = len(self.skipped)
            text += f" {n} {'file was' if n == 1 else 'files were'} already there and left alone."
        if self.failed:
            said = "; ".join(self.failed)
            text += " " + said[0].upper() + said[1:] + "."
        if self.load_note:
            text += " " + self.load_note
        return text

    def as_dict(self) -> dict[str, Any]:
        return {"written": self.written, "skipped": self.skipped, "failed": self.failed,
                "emails": self.emails, "exports": self.exports, "loaded": self.loaded,
                "load_note": self.load_note, "message": self.message}


# -- the PDFs -----------------------------------------------------------------------------------

def _stamp_marker(data: bytes) -> bytes:
    """The same PDF with MADE-UP SAMPLE written large on every page (last, so no label that the
    reader looks for is changed)."""
    doc = fitz.open(stream=data, filetype="pdf")
    try:
        for page in doc:
            page.insert_text((54, 150), f"{MARK} - NOT A REAL BILL", fontsize=12,
                             fontname="hebo", color=(0.75, 0, 0.2))
        return doc.tobytes(garbage=3, deflate=True, no_new_id=True)
    finally:
        doc.close()


def invoice_bytes(inv: SampleInvoice, today: date) -> bytes:
    pdf = invoice_pdf(vendor=inv.vendor.name, invoice_no=inv.number,
                      invoice_date=today - timedelta(days=inv.days_before), amount=inv.amount,
                      currency="USD", po=inv.po, lines=[(inv.what, inv.amount)],
                      bill_to="Sample Company (made up)")
    return _stamp_marker(pdf)


def statement_bytes(vendor: Vendor, today: date, rows: list[tuple[str, str, str]]) -> bytes:
    """A made-up statement of account (not an invoice): invoice, date, amount, open items."""
    doc = fitz.open()
    doc.set_metadata({"title": f"{vendor.name} statement (made up)", "author": "AP demo",
                      "subject": MARK, "creationDate": "", "modDate": ""})
    page = doc.new_page(width=612, height=792)
    page.insert_text((54, 72), vendor.name, fontsize=20, fontname="hebo")
    page.insert_text((54, 98), "Statement of Account", fontsize=14, fontname="hebo")
    page.insert_text((54, 118), f"As of {today:%B} {today.day}, {today.year}", fontsize=10)
    page.insert_text((54, 140), f"{MARK} - NOT A REAL BILL", fontsize=12, fontname="hebo",
                     color=(0.75, 0, 0.2))
    y = 190
    for col, x in (("Reference", 54), ("Date", 230), ("Open Amount", 430)):
        page.insert_text((x, y), col, fontsize=10, fontname="hebo")
    for ref, when, amount in rows:
        y += 22
        page.insert_text((54, y), ref, fontsize=10)
        page.insert_text((230, y), when, fontsize=10)
        page.insert_text((430, y), amount, fontsize=10)
    page.insert_text((54, 740), f"{MARK}. Not an invoice. Page 1 of 1.", fontsize=8,
                     color=(0.4, 0.4, 0.4))
    data = doc.tobytes(garbage=3, deflate=True, no_new_id=True)
    doc.close()
    return data


# -- the emails ---------------------------------------------------------------------------------

_HTML_A = (
    "<html><head><style>p{{color:red}}</style></head><body>"
    "<p>Hello AP team,</p><p>Please find <b>invoice {number}</b> for November hosting attached. "
    "It is for purchase order <b>{po}</b>.</p>"
    '<table border="1" cellpadding="4"><tr><th>Item</th><th>Amount</th></tr>'
    "<tr><td>{what}</td><td>${amount}</td></tr></table>"
    '<p>Questions? Reply to <a href="https://lakeside-hosting.example/billing">our billing '
    "page</a>.</p><p><i>{mark}: this email is made up.</i></p>"
    '<img src="https://tracker.example/pixel.gif" alt="logo"></body></html>')


@dataclass(frozen=True)
class SampleEmail:
    name: str
    subject: str
    days_before: int
    vendor: Vendor
    sender: str
    body: str
    html: str | None
    attachments: list[tuple[str, bytes]]


def _money(v: Decimal) -> str:
    return f"{v:,.2f}"


def emails(today: date) -> list[SampleEmail]:
    pdf = lambda inv: invoice_bytes(inv, today)  # noqa: E731
    tail = f"\n\n({MARK}: this email is made up.)"
    return [
        SampleEmail(
            "Sample 1 Lakeside Hosting invoice.msg",
            f"Sample: Invoice {A.number} for November hosting", 1, LAKESIDE, "Riley Billing",
            f"Hello AP team,\n\nPlease find invoice {A.number} attached, for purchase order "
            f"{A.po}.\n\nThank you,\nRiley{tail}",
            _HTML_A.format(number=A.number, po=A.po, what=A.what, amount=_money(A.amount),
                           mark=MARK),
            [(f"Invoice {A.number}.pdf", pdf(A))]),
        SampleEmail(
            "Sample 2 Brightside Cleaning two invoices.msg",
            f"Sample: Invoices {B1.number} and {B2.number} for November cleaning", 2,
            BRIGHTSIDE, "Alex Accounts",
            f"Hi,\n\nTwo invoices for November, both attached.\n\nAlex{tail}", None,
            [(f"{B1.number}.pdf", pdf(B1)), (f"{B2.number}.pdf", pdf(B2))]),
        SampleEmail(
            "Sample 3 Northwind Freight invoice and statement.msg",
            f"Sample: Invoice {C.number} and statement of account", 3, NORTHWIND,
            "Casey Collections",
            f"Hello,\n\nInvoice {C.number} is attached, with our statement of account (PDF and "
            f"spreadsheet).\n\nCasey{tail}", None,
            [(f"Invoice {C.number}.pdf", pdf(C)),
             ("Statement of Account.pdf", statement_bytes(NORTHWIND, today, [
                 ("NF-7702", f"{today - timedelta(days=40):%Y-%m-%d}", "Paid"),
                 (C.number, f"{today - timedelta(days=C.days_before):%Y-%m-%d}",
                  _money(C.amount))])),
             ("Statement.xlsx", _statement_xlsx([
                 [NORTHWIND.name, f"Statement of open items ({MARK})"],
                 ["Invoice", "Date", "Amount", "Status"],
                 ["NF-7702", (today - timedelta(days=40)).isoformat(), 702.10, "Paid"],
                 [C.number, (today - timedelta(days=C.days_before)).isoformat(),
                  float(C.amount), "Open"]]))]),
        SampleEmail(
            "Sample 4 Harbor Office Supply invoice.msg",
            f"Sample: Invoice {D.number}, office supplies", 3, HARBOR, "Jamie Billing",
            f"Hello,\n\nPlease find invoice {D.number} attached (PO {D.po}).\n\nJamie{tail}",
            None, [(f"Invoice {D.number}.pdf", pdf(D))]),
        SampleEmail(
            "Sample 5 Pinewood Printing question.msg",
            "Sample: Question about last month's payment", 4, PINEWOOD, "Sam Seller",
            f"Hello,\n\nCould you tell me when invoice PP-1042 will be paid?\n\nSam{tail}",
            None, []),
    ]


# -- the SAP exports ----------------------------------------------------------------------------

def sap_day() -> _Day:
    """The POs of the story: a goods receipt that covers each invoice, but none for D's PO."""
    day = _Day()
    for n, inv in enumerate(INVOICES, start=1):
        before = _q(Decimal(1000 + 137 * n))  # invoiced on the PO earlier
        got = inv.amount if inv.got else Decimal(0)
        rec = _Po(po=inv.po, company=COMPANY, supplier=inv.vendor.id,
                  supplier_name=inv.vendor.name, currency="USD", text=inv.what[:40],
                  ordered=_q(before + inv.amount * Decimal("1.25") + 500),
                  delivered=before + got, invoiced=before)
        rec.receipts.append((before, "101", 30 + n))
        if got:
            rec.receipts.append((got, "101", n))
        day.pos.append(rec)
    for k, rec in enumerate(day.pos):  # every PO came from a requisition
        day.prs.append((str(2000900000 + k), rec.po, "Approved", rec.company))
    for code in ("1279", "1280", "1320", "1391"):  # the plant map needs one row per company
        day.prs.append((str(2000909000 + int(code)), None, "Cancelled", code))
    return day


# -- writing ------------------------------------------------------------------------------------

LOAD_LATER = "Load Today's Exports on SAP Data when you are ready."
LINK = "the folder is a link that leads outside the demo folder"


def _rel(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix()


def _inside_root(path: Path, root: Path) -> bool:
    """The real path of ``path`` (links followed as far as it exists) is inside ``root``'s."""
    real_root = root.resolve()
    probe = path
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    return probe.resolve().is_relative_to(real_root)


def _publish(partial: Path, final: Path) -> None:
    """Give ``partial`` its final name without ever overwriting: ``FileExistsError`` when the
    final name is there. Windows' rename refuses an existing name; elsewhere a hard link does."""
    if os.name == "nt":
        os.rename(partial, final)
        return
    os.link(partial, final)
    os.unlink(partial)


def _new_file(config: Config, path: Path, data: bytes, when: datetime, report: Report) -> bool:
    """Write ``data`` as a NEW file inside the folder: first to ``<name>.partial`` (exclusive
    create), then given its final name without overwriting, so the final name never holds half a
    file. An existing name is skipped, never touched; our own ``.partial`` is removed when the
    write fails (it is the one file this may remove). Any failure is said in the report."""
    root = config.sandbox_root
    full = config.guard(path)
    name = _rel(root, full)
    partial = full.with_name(full.name + ".partial")
    made_partial = False
    try:
        if not _inside_root(full.parent, root):
            report.failed.append(f"could not write {name}: {LINK}")
            return False
        full.parent.mkdir(parents=True, exist_ok=True)
        if not _inside_root(full.parent, root):
            report.failed.append(f"could not write {name}: {LINK}")
            return False
        if os.path.lexists(full):
            report.skipped.append(name)
            return False
        with partial.open("xb") as fh:
            made_partial = True
            fh.write(data)
        try:
            _publish(partial, full)
        except FileExistsError:
            report.skipped.append(name)
            return False
        made_partial = False
    except OSError as exc:
        report.failed.append(f"could not write {name}: {exc.strerror or exc}")
        return False
    finally:
        if made_partial:
            try:
                partial.unlink()
            except OSError:
                log.exception("could not remove our own partial file %s", partial)
    report.written.append(name)
    try:
        stamp = when.timestamp()
        os.utime(full, (stamp, stamp))
    except (OSError, OverflowError, ValueError) as exc:
        report.failed.append(f"could not set the date of {name}: {getattr(exc, 'strerror', exc)}")
    return True


def _vendor_records(store: Store) -> None:
    """The five vendors as set up in SAP (ID and name), so the Inbox suggests them. Only the
    ones the record does not hold yet."""
    have = {str(r.data.get("id")) for r in store.records(VENDOR_AREA, VENDOR_KIND)}
    for v in VENDORS:
        if v.id not in have:
            store.add_record(VENDOR_AREA, VENDOR_KIND, v.id, {"id": v.id, "name": v.name},
                             by=PROGRAM, note="Made-up sample vendor, set up in SAP")


def _fresh(store: Store) -> bool:
    """A folder with no invoice and no earlier load: the only one a fill may load into."""
    return not store.list_invoices() and sapdata_service.last_load(store) is None


def fill(root: Path, config: Config, today: date, store: Store | None = None,
         user: str = SAMPLE_PERSON) -> Report:
    """Write the sample emails and today's sample SAP exports into the demo folder ``root`` (the
    config's sandbox root), then, in a fresh folder only, load the exports into ``store``. A
    name that is there is skipped; a file that cannot be written is said in the report and the
    rest carry on (a partial report). A load that cannot be done is said too."""
    report = Report()
    if Path(os.path.abspath(root)) != Path(os.path.abspath(config.sandbox_root)):
        raise ValueError("the folder is not the config's demo folder")
    inbox = layout_of(config).inbox_dirs()[0].path
    for mail in emails(today):
        day = today - timedelta(days=mail.days_before)
        try:
            data = make_msg(subject=mail.subject, sender_name=mail.sender,
                            sender_address=mail.vendor.address, to=[TO], body=mail.body,
                            sent=datetime.combine(day, time(14, 5), tzinfo=UTC), html=mail.html,
                            attachments=mail.attachments)
        except Exception:
            log.exception("could not make the sample email %s", mail.name)
            report.failed.append(f"could not write Inbox/{mail.name}")
            continue
        if _new_file(config, inbox / mail.name, data, datetime.combine(day, time(9, 30)),
                     report):
            report.emails += 1
    folder = config.sap_exports_dir
    when = datetime.combine(today, time(7, 40))
    try:
        files = export_files(sap_day(), today)
    except Exception:
        log.exception("could not make the sample exports")
        files = []
        report.failed.append("could not write the sample SAP exports")
    for name, data in files:
        if _new_file(config, folder / name, data, when, report):
            report.exports += 1
    if store is None:
        report.load_note = "The exports were not loaded: there is no database."
        return report
    _vendor_records(store)
    if not _fresh(store):
        report.load_note = LOAD_LATER
        return report
    try:
        sapdata_service.load(folder, store, today, user)
    except sapdata_service.SapDataProblem as exc:
        report.load_note = f"The exports could not be loaded: {exc}"
    except Exception:
        log.exception("loading the sample exports failed")
        report.load_note = ("The exports could not be loaded. Use SAP Data, Load Today's "
                            "Exports.")
    else:
        report.loaded = True
    return report
