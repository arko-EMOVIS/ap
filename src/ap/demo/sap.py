"""The four SAP exports, in the layout the real ones have: one sheet ``SAPUI5 Export``, headers in
row 1, text for numbers that are codes, a few exact duplicate rows."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

from openpyxl import Workbook

from ap.demo.model import COMPANIES, VENDORS, Po, World, r2

SHEET = "SAPUI5 Export"
MONEY = '* #,##0.00_0_0_0;* \\-\\ #,##0.00_0_0_0'
QTY = '0.000\\ "ST"'
DATE = "mm/dd/yyyy"

PO_HEADERS = [
    "Purchase Order", "Justification", "Receptor", "Short Text", "Net Order Value",
    "Delivered amount", "Invoiced amount", "Amount to deliver", "Amount to invoice",
    "Delivery Date", "Purchasing Document", "Status of document", "Vendor Name", "Company Code",
    "Cost Center", "Currency", "Deletion Indicator", "G/L Account", "Order Quantity",
    "Special Gen. Block", "Supplier", "WBS Element",
]
MD_HEADERS = [
    "Purchase order", "Plant", "Pos.", "Material Document", "Supplier", "Reference",
    "Posting Date", "Group", "Material", "Short Text", "Quantity", "Amount LC", "Amount DC",
    "Mov. Type", "DM Reference", "Document currency", "Entry Date", "Time of Entry", "User Name",
]
PR_HEADERS = [
    "Purchase Requisition / Pos", "Purchase Order", "Justification", "Status of document", "Plant",
    "Purchasing Group", "Created By", "Material", "Short Text", "Receiver", "Delivery Date",
    "Quantity requested", "Total value", "Company Code", "Vendor Name", "Cost Center",
    "G/L Account", "Supplier", "WBS element", "Currency", "Short Description",
]
OTHER_PLANTS = {1255: "2551", 1295: "2951", 1393: "3931"}


def _plant(company: int) -> str:
    return str(COMPANIES[company][2]) if company in COMPANIES else OTHER_PLANTS[company]


def _sap_name(vendor: str) -> str:
    return vendor.upper()


def _user(name: str) -> str:
    parts = name.split()
    return f"{name.upper()} ({(parts[0][0] + parts[-1]).upper()[:8]})"


def _when(d: dt.date) -> dt.datetime:
    return dt.datetime(d.year, d.month, d.day)


def _write(path: Path, headers: list[str], rows: list[list], formats: dict[str, str]) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = SHEET
    ws.append(headers)
    for row in rows:
        ws.append(row)
    for name, fmt in formats.items():
        col = headers.index(name) + 1
        for cells in ws.iter_rows(min_row=2, min_col=col, max_col=col):
            cells[0].number_format = fmt
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    wb.save(path)


GLS = ("604000", "604200", "616000", "622600", "623100", "626000")


def _coding(w: World, p: Po) -> tuple[str, str]:
    """The GL and cost center of a PO of which the scene says nothing: a vendor always has the
    same. One vendor's POs have no cost center."""
    if p.wbs or p.cost_center:
        return p.gl, p.cost_center
    vid = w.vid(p.vendor)
    cost = "" if p.vendor == "Aster Field Events" else f"{p.company}0{100 * (vid % 3 + 1)}"
    return GLS[vid % len(GLS)], cost


def po_rows(w: World) -> list[list]:
    out = []
    for p in w.pos.values():
        gl, cost = _coding(w, p)
        for ln in p.lines:
            out.append([
                f"{p.number}/{ln.line}", None, p.owner.upper(), ln.text[:40], r2(ln.value),
                r2(ln.received), r2(ln.invoiced), r2(ln.value - ln.received),
                r2(ln.value - ln.invoiced), _when(w.day(-p.delivery_in)), p.number, p.status,
                _sap_name(p.vendor), str(p.company), cost or None, p.currency, None,
                gl, 1.0, None, str(w.vid(p.vendor)), p.wbs or None,
            ])
    for o in w.other_pos:
        out.append([
            f"{o['po']}/10", None, o["owner"], o["text"], o["value"], o["value"], 0.0, 0.0,
            o["value"], _when(w.day(o["ago"])), o["po"], "Approved", o["vendor"],
            str(o["company"]), None, o["currency"], None, "69990000", 1.0, None,
            str(o["supplier"]), None,
        ])
    w.rng.shuffle(out)
    return out + out[:3]  # the real export repeats a few rows exactly


def _receipts(p: Po) -> list[tuple]:
    """(line, receipt) pairs: a PO with several lines has one receipt per line."""
    if len(p.lines) == 1:
        return [(p.lines[0], r) for r in p.receipts]
    newest = p.receipts[0]
    return [(ln, type(newest)(ln.received, newest.days_ago, newest.reference, newest.by))
            for ln in p.lines if ln.received]


def md_rows(w: World) -> list[list]:
    found = []
    for p in w.pos.values():
        found += [(p, ln, r) for ln, r in _receipts(p)]
    found.sort(key=lambda t: (-t[2].days_ago, t[0].number))  # oldest first: document numbers rise
    out = []
    for n, (p, ln, r) in enumerate(found, 1):
        posted = w.day(r.days_ago)
        entered = w.day(max(r.days_ago - 1, 0)) if r.days_ago <= 1 else posted
        sign = -1 if r.mvt == 102 else 1
        amount = r2(sign * r.amount)
        out.append([
            p.number, _plant(p.company), ln.line // 10, f"{posted.year}/59{n:08d}",
            f"{_sap_name(p.vendor)} ({w.vid(p.vendor)})", r.reference or None, _when(posted),
            "E09", "52999", ln.text[:40], float(sign), amount, amount, str(r.mvt), None,
            p.currency, _when(entered), f"{8 + n % 10:02d}:{n * 7 % 60:02d}", _user(r.by),
        ])
    for i, o in enumerate(w.other_pos):
        posted = w.day(o["ago"])
        out.append([
            o["po"], _plant(o["company"]), 1, f"{posted.year}/58{i:08d}",
            f"{o['vendor']} ({o['supplier']})", None, _when(posted), "E08", "52999", o["text"],
            1.0, o["value"], o["value"], "101", None, o["currency"], _when(posted), "09:15",
            _user(o["owner"].title()),
        ])
    out.sort(key=lambda row: row[6], reverse=True)  # newest first, as downloaded
    return out + out[:3]


def pr_rows(w: World) -> tuple[list[list], list[list]]:
    rtp: list[list] = []
    mp: list[list] = []

    def add(number, po, status, company, creator, text, value, currency, source, vendor, wbs,
            cost_center="", gl="69990000"):
        minor = source == "mp"
        (mp if minor else rtp).append([
            f"{number}/10", f"{po}/10" if po else None, None, status, _plant(company), "E09",
            creator, "52999", text[:40], None, _when(w.day(-30)), 1.0, r2(value), str(company),
            _sap_name(vendor) if minor else None, cost_center or None, gl,
            str(w.vid(vendor) if vendor in VENDORS else 900900) if minor else None, wbs or None,
            currency, None,
        ])

    for q in w.prs.values():
        add(q.number, q.po, q.status, q.company, q.created_by, q.text, q.value, q.currency,
            q.source, q.vendor, q.wbs, q.cost_center, q.gl)
    # the requisitions behind past POs: converted, so they suggest nothing
    named = {q.po for q in w.prs.values()}
    open_rows = {part.strip().split("-")[0] for r in w.rows if not r.recorded
                 for part in str(r.prpo).split(",")}
    for i, p in enumerate(w.pos.values()):
        if i % 2 or p.number in named or p.number in open_rows:
            continue
        value = sum(ln.value for ln in p.lines)
        source = "mp" if value < 5000 else "rtp"
        add(w.number("2099"), p.number, "Approved", p.company, p.owner, p.lines[0].text, value,
            p.currency, source, p.vendor, "", *reversed(_coding(w, p)))
    for q in w.other_prs:
        add(q["pr"], q["po"], "Approved", q["company"], "Noor Haddad", "Fournitures atelier",
            q["value"], q["currency"], "rtp", "", "")
    return rtp + rtp[:2], mp + mp[:2]


def write_exports(w: World, folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    money = {h: MONEY for h in PO_HEADERS[4:9]} | {"Delivery Date": DATE, "Order Quantity": MONEY}
    _write(folder / "Purchase Order list.xlsx", PO_HEADERS, po_rows(w), money)
    _write(folder / "Material Documents.xlsx", MD_HEADERS, md_rows(w), {
        "Posting Date": DATE, "Entry Date": DATE, "Quantity": QTY, "Amount LC": MONEY,
        "Amount DC": MONEY})
    rtp, mp = pr_rows(w)
    formats = {"Delivery Date": DATE, "Quantity requested": MONEY, "Total value": MONEY}
    _write(folder / "Requisition to Procurement.xlsx", PR_HEADERS, rtp, formats)
    _write(folder / "Minor Purchasing.xlsx", PR_HEADERS, mp, formats)
