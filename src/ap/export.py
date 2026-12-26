"""Export to Excel: one workbook a view, saved in the folder the person chose.

A clean table to share: black header, light striped rows, real numbers and dates, filters and a
header that stays put. Text from the tracker, SAP or a PDF is always written as text: a vendor
name that starts with "=" must never become a formula.

It replaces only a file that AP made and nobody changed since: every export carries a mark and a
digest of its contents.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import os
import re
import secrets
import time
import unicodedata
import zipfile
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

from openpyxl import Workbook, load_workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo

from ap import accrual_table
from ap.accrual_model import Accrual
from ap.errors import APError
from ap.folders import TRACKER, WORKBOOK
from ap.io.safe import open_shared, retry_locked
from ap.model import Period, PurchaseOrder, Snapshot

FONT = "Aptos Narrow"
BLACK = PatternFill("solid", fgColor="000000")
TABLE_STYLE = "TableStyleMedium1"  # Excel's own: black header, light gray stripes
DATE_FORMAT = "mm-dd-yy"
# The team's notation: credits in brackets, Canadian dollars marked.
MONEY = {
    "USD": "$#,##0.00_);$(#,##0.00)",
    "CAD": '"CAD$"#,##0.00_);"CAD$"(#,##0.00)',
    "EUR": '"€"#,##0.00_);"€"(#,##0.00)',
    "GBP": '"£"#,##0.00_);"£"(#,##0.00)',
}
PLAIN_MONEY = "#,##0.00_);(#,##0.00)"
RISKY = ("=", "+", "-", "@", "\t", "\r")
MAX_TEXT = 32000
WIDEST = 60
AUTHOR = "AP"
MARK = "AP export "  # in the workbook's keywords, followed by its digest
LARGEST = 50_000_000  # no export is near it; a bigger file is not one of ours
LONGEST_NAME = 120
LONGEST_PATH = 259  # what Excel on Windows opens
ILLEGAL_NAME = re.compile(r'[<>:"/\\|?*]')
RESERVED = re.compile(r"^(CON|PRN|AUX|NUL|COM[0-9¹²³]|LPT[0-9¹²³])$", re.I)

STAGES = {
    "vendor_setup": "Vendor Setup",
    "no_po": "No PO",
    "approval": "In Approval",
    "waiting_gr": "Waiting for GR",
    "ready": "Ready to Record",
    "to_pay": "Recorded, to Pay",
    "paid": "Paid",
    "na": "N/A",
}
LANES = {
    "short": "Insufficient",
    "low": "Running Low",
    "approval": "In Approval",
    "closed_wbs": "Closed Project",
    "ok": "OK",
}
MARKS = {"done": "Done", "wrong": "Dismissed", "emailed": "Emailed"}
KINDS = {"move": "Move", "missing": "Missing", "rename": "Rename", "other": "Other"}


@dataclass(frozen=True)
class Cash:
    """An amount with its currency."""

    amount: float
    currency: str


@dataclass
class Sheet:
    title: str
    headers: list[str]
    rows: list[list[Any]]


VIEW_NAMES = {
    "today": "Today",
    "orders": "Purchase Orders",
    "files": "Files",
    "shared": "Shared Invoices",
    "invoices": "Open Invoices",
    "metrics": "Metrics",
    "accrual": "Accrual",
}
FILE_NAMES = {**VIEW_NAMES, "files": "File Issues", "all": "AP Review"}
NOUNS = {
    "today": ("change", "changes"),
    "orders": ("PO and PR", "POs and PRs"),
    "files": ("file issue", "file issues"),
    "shared": ("shared invoice", "shared invoices"),
    "invoices": ("invoice", "invoices"),
    "metrics": ("sheet", "sheets"),
    "accrual": ("invoice", "invoices"),
    "all": ("sheet", "sheets"),
}


def _pick(items: list[Any], ids: list[str] | None, key) -> list[Any]:
    """The items the page shows, in the page's order; all of them without a list."""
    if ids is None:
        return items
    by_key: dict[str, list[Any]] = {}
    for item in items:
        by_key.setdefault(key(item), []).append(item)
    return [item for i in dict.fromkeys(ids) for item in by_key.get(i, [])]


# -- the views ---------------------------------------------------------------------------------


def _today(s: Snapshot, ids: list[str] | None) -> list[Sheet]:
    inv = {i.id: i for i in s.invoices}
    rows = []
    for c in _pick(s.changes, ids, lambda c: c.key):
        i = inv.get(c.invoice_id)
        mark = s.marks.get(c.key)
        rows.append(
            [
                "Update the Tracker" if c.sure else "Suggestion to Check",
                c.row,
                i.company if i else "",
                i.vendor if i else "",
                i.number if i else c.invoice_id.split("|")[0],
                Cash(i.amount, i.currency) if i else None,
                c.field,
                c.now,
                c.to,
                c.why,
                c.confidence,
                MARKS[mark.status] if mark else "",
                mark.note if mark else "",
            ]
        )
    heads = "List,Tracker Row,Company,Vendor,Invoice #,Amount,Column,Now,Change To,Why,Confidence"
    return [Sheet("Today", [*heads.split(","), "Your Mark", "Note"], rows)]


def _covers(p: PurchaseOrder) -> list:
    m = p.by_month
    return [Cash(m.usual, p.currency), m.covers] if m and m.usual else [None, None]


def _orders(s: Snapshot, ids: list[str] | None) -> list[Sheet]:
    pos = [
        [
            p.number, p.company, p.vendor, p.status, LANES[p.lane], p.currency,
            Cash(p.value, p.currency), Cash(p.received, p.currency),
            Cash(p.invoiced, p.currency), Cash(p.open_gr, p.currency),
            Cash(p.left, p.currency), Cash(p.left_after, p.currency),
            len(p.queue), p.owner, p.delivery_date, *_covers(p),
            p.coding, p.text, p.note,
        ]
        for p in _pick(s.pos, ids, lambda p: p.number)
    ]  # fmt: skip
    prs = [
        [
            p.number, p.company, p.vendor, p.status, p.currency, Cash(p.value, p.currency),
            p.owner, p.delivery_date, p.po, "Yes" if p.to_convert else "", p.text, p.note,
        ]
        for p in _pick(s.prs, ids, lambda p: p.number)
    ]  # fmt: skip
    po_heads = (
        "PO,Company,Vendor,SAP Status,State,Currency,Value,Received,Invoiced,GR Not Invoiced,"
        "Left,Left After Waiting,Invoices Waiting,GR Owner,Delivery Date,"
        "Usual Month,More Months Covered,Coding,Text,Note"
    )
    pr_heads = (
        "PR,Company,Vendor,SAP Status,Currency,Value,Owner,Delivery Date,PO,To Convert,Text,Note"
    )
    return [
        Sheet("Purchase Orders", po_heads.split(","), pos),
        Sheet("Purchase Requests", pr_heads.split(","), prs),
    ]


def _files(s: Snapshot, ids: list[str] | None) -> list[Sheet]:
    inv = {i.id: i for i in s.invoices}
    rows = []
    for f in _pick(s.files, ids, lambda f: f.key):
        i = inv.get(f.invoice_id)
        mark = s.marks.get(f.key)
        rows.append(
            [
                KINDS[f.kind], f.severity.title(), i.company if i else "", i.vendor if i else "",
                i.number if i else "", f.title, f.found, f.correct, f.what_to_do, f.detail,
                MARKS[mark.status] if mark else "", mark.note if mark else "",
            ]
        )  # fmt: skip
    heads = "Kind,Severity,Company,Vendor,Invoice #,Problem,Found,Correct,What to Do,Detail"
    return [Sheet("Files", [*heads.split(","), "Your Mark", "Note"], rows)]


def _shared(s: Snapshot, ids: list[str] | None) -> list[Sheet]:
    inv = {i.id: i for i in s.invoices}
    people, lines = [], []
    for x in _pick(s.shared, ids, lambda x: x.invoice_id):
        i = inv.get(x.invoice_id)
        vendor, number = (i.vendor, i.number) if i else ("", x.invoice_id.split("|")[0])
        for p in x.shares:
            mark = s.marks.get(p.key)
            people.append(
                [
                    vendor, number, x.period, p.person, p.group, ", ".join(p.pos),
                    Cash(p.billed, x.currency), Cash(p.existing_gr, x.currency),
                    Cash(p.to_post, x.currency), Cash(p.short, x.currency), "; ".join(p.notes),
                    MARKS[mark.status] if mark else "", mark.note if mark else "",
                ]
            )  # fmt: skip
            for line in p.lines:
                amount = Cash(line.amount, x.currency)
                lines.append([vendor, number, p.person, line.item, line.account, line.page, amount])
    heads = "Vendor,Invoice #,Period,Person,Group,PO,Billed,Existing GR,GR to Post,PO Short,Notes"
    return [
        Sheet("Shared Invoices", [*heads.split(","), "Your Mark", "Note"], people),
        Sheet("Lines", "Vendor,Invoice #,Person,Item,Account,Page,Amount".split(","), lines),
    ]


def _invoices(s: Snapshot, ids: list[str] | None) -> list[Sheet]:
    rows = [
        [
            i.row, i.company, i.vendor_id, i.vendor, i.number, i.invoice_date, i.received,
            i.currency, Cash(i.amount, i.currency), Cash(i.net, i.currency), i.requestor,
            i.description, i.prpo, i.gr, STAGES[i.stage], i.next_step, i.waiting_on, i.days,
            i.date_recorded, i.payment_date, i.paid_by, "; ".join(i.flags), i.notes, i.file_name,
        ]
        for i in _pick(s.invoices, ids, lambda i: i.id)
        if ids is not None or i.stage not in ("paid", "na")
    ]  # fmt: skip
    heads = (
        "Tracker Row,Company,Vendor ID,Vendor,Invoice #,Invoice Date,Received,Currency,Amount,"
        "Net of GST and QST,Requestor,Description,PR/PO,GR,Stage,Next Step,Waiting On,Days,"
        "Date Recorded,Payment Date,Paid By,Flags,Notes,File Name"
    )
    return [Sheet("Open Invoices", heads.split(","), rows)]


def _process(p: Period) -> list[Sheet]:
    """Who follows the process, and the vendors, over the last 12 months."""
    people = []
    for x in p.people:
        rate = round(100 * x.po_first.yes / x.po_first.of) if x.po_first.of >= 3 else None
        people.append(
            [x.name, x.invoices, x.no_po, x.no_gr, x.oldest_days, rate, x.po_first.of,
             x.to_po.days, x.to_po.of, x.to_gr.days, x.to_gr.of, x.to_record.days, x.to_record.of]
        )  # fmt: skip
    heads = (
        "Person,Invoices,Missing PO,Missing GR,Oldest Days,PO on Receipt %,Invoices Known,"
        "Days to a PO,PO After Known,Days to a GR,Invoices with a GR,Days to Record,"
        "Invoices Recorded"
    )
    vendors = [[v.name, v.invoices, v.early, v.open, v.no_po, v.oldest_days] for v in p.vendors]
    vendor_heads = "Vendor,Invoices,Received Without a PO,Open Now,Missing PO,Oldest Days"
    return [
        Sheet("People", heads.split(","), people),
        Sheet("Vendors", vendor_heads.split(","), vendors),
    ]


def _metrics(s: Snapshot, ids: list[str] | None) -> list[Sheet]:
    m = s.metrics
    groups = [
        ("Open by Stage", "Stage", [(STAGES[t.stage], t) for t in m.stages]),
        ("Aging", "Age", [(n.name, n) for n in m.aging]),
        ("Waiting On", "Person", [(n.name, n) for n in m.people]),
        ("Most Open", "Vendor", [(n.name, n) for n in m.vendors]),
    ]
    out = _process(m.periods[0]) if m.periods else []
    for title, first, items in groups:
        currencies = list(dict.fromkeys(a.currency for _, x in items for a in x.amounts))
        rows = []
        for name, x in items:
            by = {a.currency: a.amount for a in x.amounts}
            oldest = [] if title == "Open by Stage" else [x.oldest_days]
            rows.append(
                [name, x.count, *oldest, *(Cash(by[c], c) if c in by else None for c in currencies)]
            )
        days = [] if title == "Open by Stage" else ["Oldest, Days"]
        heads = [first, "Invoices", *days, *(f"Amount {c}" for c in currencies)]
        out.append(Sheet(title, heads, rows))
    heads = "Month,Received,Recorded,Paid,Median Days to Record,Median Days to Pay".split(",")
    rows = [
        [p.month, p.received, p.recorded, p.paid, p.days_to_record, p.days_to_pay]
        for p in m.months
    ]
    out.append(Sheet("By Month", heads, rows))
    trend = [[d.day, d.open, *(d.by_stage.get(t.stage) for t in m.stages)] for d in m.history]
    heads = ["Day", "Open", *(STAGES[t.stage] for t in m.stages)]
    out.append(Sheet("Trend", heads, trend))
    return out


def _accrual(a: Accrual) -> Sheet:
    """One line for each coding, as Copy Table has them."""
    at = [accrual_table.HEADS.index(h) for h in accrual_table.MONEY]
    cur = accrual_table.HEADS.index("Currency")
    rows = [
        [Cash(v, str(r[cur])) if n in at and v is not None else v for n, v in enumerate(r)]
        for r in accrual_table.table(a)
    ]
    return Sheet("Accrual", accrual_table.HEADS, rows)


def _all(s: Snapshot, ids: list[str] | None) -> list[Sheet]:
    """Every list in one workbook, in the order of the screens. Metrics has its own file."""
    return [x for view in (_today, _orders, _files, _shared, _invoices) for x in view(s, None)]


VIEWS = {
    "all": _all,
    "today": _today,
    "orders": _orders,
    "files": _files,
    "shared": _shared,
    "invoices": _invoices,
    "metrics": _metrics,
}


# -- writing ---------------------------------------------------------------------------------------


def _write(cell: Any, value: Any) -> int:
    """Put a value in a cell the right way; returns how wide it is, in characters."""
    cell.font = Font(name=FONT, size=11)
    if value is None or value == "":
        return 0
    if isinstance(value, Cash):
        cell.value = value.amount
        cell.number_format = MONEY.get(value.currency.upper(), PLAIN_MONEY)
        cell.alignment = Alignment(vertical="top")
        return len(f"{value.amount:,.2f}") + (3 if value.currency.upper() == "USD" else 6)
    if isinstance(value, datetime | date):
        cell.value = value
        cell.number_format = DATE_FORMAT
        cell.alignment = Alignment(horizontal="left", vertical="top", indent=1)
        return 11
    if isinstance(value, int | float):
        cell.value = value
        cell.alignment = Alignment(vertical="top")
        return len(str(value)) + 1
    text = ILLEGAL_CHARACTERS_RE.sub("", str(value))[:MAX_TEXT]
    cell.value = text
    cell.data_type = "s"  # openpyxl would make a formula of a text that starts with "="
    if text.startswith(RISKY):
        cell.quotePrefix = True  # and Excel would, when someone edits the cell
    longest = max((len(t) for t in text.splitlines()), default=0)
    wrap = longest > WIDEST or "\n" in text
    cell.alignment = Alignment(horizontal="left", vertical="top", indent=1, wrap_text=wrap)
    return longest + 1


def _width(characters: int) -> int:
    """The column width for that many characters: digits and capitals are wide."""
    return round(characters * 1.2) + 2


def _workbook(sheets: list[Sheet], keywords: str) -> bytes:
    wb = Workbook()
    wb.properties.creator, wb.properties.keywords = AUTHOR, keywords
    wb.remove(wb.active)
    for n, sheet in enumerate(sheets, start=1):
        ws = wb.create_sheet(sheet.title)
        ws.sheet_view.showGridLines = False
        widths = []
        for col, head in enumerate(sheet.headers, start=1):
            c = ws.cell(1, col, head)
            c.font = Font(name=FONT, size=11, bold=True, color="FFFFFF")
            c.fill = BLACK
            c.alignment = Alignment(horizontal="left", vertical="center", indent=1)
            widths.append(len(head) + 5)  # room for the filter button
        for r, row in enumerate(sheet.rows, start=2):
            for col, value in enumerate(row, start=1):
                widths[col - 1] = max(widths[col - 1], _width(_write(ws.cell(r, col), value)))
        for col, width in enumerate(widths, start=1):
            ws.column_dimensions[get_column_letter(col)].width = min(width, WIDEST)
        ws.row_dimensions[1].height = 20
        ws.freeze_panes = "A2"
        last = f"{get_column_letter(len(sheet.headers))}{max(len(sheet.rows), 1) + 1}"
        name = "AP_" + re.sub(r"\W", "_", sheet.title)
        table = Table(displayName=f"{name}_{n}", ref=f"A1:{last}")
        table.tableStyleInfo = TableStyleInfo(name=TABLE_STYLE, showRowStripes=True)
        ws.add_table(table)
        ws.page_setup.orientation = "landscape"
        ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.print_title_rows = "1:1"
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def build(sheets: list[Sheet]) -> bytes:
    """The workbook, marked as AP's own."""
    return _workbook(sheets, MARK + digest(_workbook(sheets, MARK)))


@dataclass(frozen=True)
class Export:
    """What one view would put in its file."""

    sheets: list[Sheet]
    count: int
    noun: str  # "changes", as it reads after the count
    note: str = ""  # what a person has to know about it


def make_export(
    snapshot: Snapshot, view: str, ids: Iterable[str] | None, accrual: Accrual | None = None
) -> Export:
    """``accrual``: the month's, for its own sheet and as one of all."""
    if view == "accrual" and accrual is not None:
        sheet = _accrual(accrual)
        count, none = sum(r.on for r in accrual.rows), accrual_table.uncoded(sheet.rows)
        note = f"{none} {'line has' if none == 1 else 'lines have'} no coding." if none else ""
        return Export([sheet], count, NOUNS[view][count != 1], note)
    if view not in VIEWS:
        raise APError("invalid_input", "AP cannot export that.")
    sheets = VIEWS[view](snapshot, None if ids is None else list(ids))
    if view == "all" and accrual is not None:
        sheets.append(_accrual(accrual))
    if view == "orders":
        count = sum(len(s.rows) for s in sheets)
    elif view == "shared":
        count = len({tuple(r[:2]) for r in sheets[0].rows})
    elif view in ("metrics", "all"):
        count = len(sheets)
    else:
        count = len(sheets[0].rows)
    return Export(sheets, count, NOUNS[view][count != 1])


# -- the file --------------------------------------------------------------------------------------


def digest(data: bytes) -> str:
    """A fingerprint of everything a person can change in the workbook. OneDrive adds parts of its
    own outside ``xl/`` when a file is synced: those do not count."""
    found = hashlib.sha256()
    with zipfile.ZipFile(io.BytesIO(data)) as parts:
        for name in sorted(n for n in parts.namelist() if n.startswith("xl/")):
            found.update(name.encode() + b"\0" + hashlib.sha256(parts.read(name)).digest())
    return found.hexdigest()


def clean_name(name: str) -> str:
    """A file name Windows takes, ending in .xlsx."""
    text = "".join(c for c in str(name) if unicodedata.category(c) not in ("Cc", "Cs", "Cf"))
    text = ILLEGAL_NAME.sub("-", text).strip()
    if text.lower().endswith(".xlsx"):
        text = text[:-5]
    text = text.lstrip(" .~$")[:LONGEST_NAME].rstrip(" .")
    if not text.strip("- ."):
        raise APError("invalid_name", "Give the file a name.")
    if RESERVED.match(text.split(".")[0].rstrip()):
        raise APError("invalid_name", f"Windows does not allow the name “{text}”. Choose another.")
    return f"{text}.xlsx"


def saved_before(path: Path) -> float | None:
    """When AP saved the file that is there now; None: there is none. Raises when that file is
    not one AP may replace."""
    name = path.name
    if TRACKER.match(name) or name.casefold() == WORKBOOK.casefold():
        raise APError("not_allowed", f"AP never saves over “{name}”. Choose another name.")
    if len(str(path)) > LONGEST_PATH:
        raise APError("invalid_name", "The folder and name are too long together. Shorten one.")
    try:
        info = path.stat()
        if not path.is_file():
            raise APError("not_ours", f"A folder is named “{name}”. Choose another name.")
        if info.st_size > LARGEST:
            raise APError("not_ours", _not_ours(name))
        with open_shared(path) as fh:
            data = fh.read()
    except FileNotFoundError:
        return None
    except PermissionError as exc:
        raise APError("file_busy", _busy(name)) from exc
    except OSError as exc:
        raise APError(
            "not_readable", f"AP cannot read “{name}”, so it will not replace it. Rename yours."
        ) from exc
    try:
        book = load_workbook(io.BytesIO(data), read_only=True)
        author, words = book.properties.creator, str(book.properties.keywords or "")
        book.close()
        if author != AUTHOR or not words.startswith(MARK):
            raise APError("not_ours", _not_ours(name))
        changed = words != MARK + digest(data)
    except APError:
        raise
    except Exception as exc:  # anything that is not a workbook openpyxl reads
        raise APError("not_ours", _not_ours(name)) from exc
    if changed:
        raise APError(
            "changed",
            f"“{name}” was changed after AP saved it. Choose another name to keep the changes.",
        )
    return info.st_mtime


def _not_ours(name: str) -> str:
    return f"“{name}” is already there and AP did not make it. Choose another name."


def _busy(name: str) -> str:
    return f"“{name}” is in use. Close it in Excel and try again."


def save(path: Path, data: bytes, *, sleep: Callable[[float], None] = time.sleep) -> None:
    """Put the workbook at ``path`` in one step: the old file or the new one, never half. What is
    there is looked at again right before it is replaced."""
    temp = path.with_name(f"~{os.getpid()}.{secrets.token_hex(4)}.tmp")

    def swap() -> None:
        seen = saved_before(path)
        if seen != (path.stat().st_mtime if path.exists() else None):  # saved during the check
            raise APError("changed", f"“{path.name}” changed just now. Try again.")
        os.replace(temp, path)

    try:
        with temp.open("xb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        retry_locked(swap, _busy(path.name), sleep=sleep)
    except OSError as exc:
        raise APError(
            "export_failed", "AP could not save there. Check the folder, or choose another."
        ) from exc
    finally:
        with contextlib.suppress(OSError):
            temp.unlink()
