"""A small made-up AP folder tree in a temporary folder, and a stand-in for the engine."""

from __future__ import annotations

import json
import os
from datetime import UTC, date, datetime
from pathlib import Path

import openpyxl
import pytest

from ap.engine import loading
from ap.engine.util import as_date
from ap.model import Change, EngineInput, Invoice, Recording, Review
from ap.workspace import Workspace

TODAY = date(2026, 12, 22)
NOW = datetime(2026, 12, 22, 9, 30, tzinfo=UTC).astimezone()
NOT_RECORDED = "Vendors' Invoices Not Recorded In SAP"
AWAITING = "Vendors' Invoices Recorded in SAP Awaiting Payment"
VENDOR_FILES = "Vendors' Files (Invoices & Payments)"
HEADERS = (
    "Date Received|Company|Vendor ID|Vendor Name|Invoice #|Invoice Date|Currency|Amount|"
    "Requestor|PR/PO|GR|Last Update|Date Recorded|Payment Date|Paid By|File Name"
).split("|")


def d(m: int, day: int) -> datetime:
    return datetime(2026, m, day)


HALDEN = "Halden Fiber Inv. 77120 12-1-2026 $1,200.00"
ORCHARD = "Orchard Staffing Inv. OS-9 11-2-2026 $300.00"
TESSERA = "Tessera Print Inv. 5501 10-1-2026 $80.00"
ROWS = [
    [d(12, 2), "1391 - US", 900001, "Halden Fiber", 77120, d(12, 1), "USD", 1200, "Priya Nair",
     4599000001, "No", d(12, 2), None, None, None, HALDEN],
    [d(11, 3), "1279 - Tech US", 900002, "Orchard Staffing", "OS-9", d(11, 2), "USD", 300,
     "Marcus Hale", "4599000002", "Yes", d(12, 1), d(12, 2), None, None, ORCHARD],
    [d(10, 3), "1391 - US", 900003, "Tessera Print", 5501, d(10, 1), "USD", 80, "Elena Voss",
     "N/A", "N/A", d(12, 20), d(10, 9), d(12, 20), "Bank", TESSERA],
    [d(9, 3), "1320 - Quebec", 900004, "Corvane Legal", 88, d(9, 1), "CAD", 50, "Elena Voss",
     "N/A", "N/A", d(9, 20), d(9, 9), d(9, 20), "Bank", "Corvane Legal Inv. 88 9-1-2026 $50.00"],
]  # fmt: skip


def save_tracker(path: Path, rows=ROWS) -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "AP Invoices"
    ws.append(["AP Invoices"])
    ws.append(HEADERS)
    for r in rows:
        ws.append(r)
    wb.save(path)


def save_export(path: Path, rows=4, company=1391, plant=3911, without=()) -> None:
    """One SAP export: the columns AP needs, and rows that only count."""
    name = path.stem.split(" (")[0]
    kind = next(k for k, label in loading.EXPORTS.items() if label == name)
    heads = [c for c in loading._NEEDED[kind] if c not in without]
    wb = openpyxl.Workbook()
    wb.active.append(heads)
    fixed = {"Company Code": company, "Plant": plant}
    start = 1000 * list(loading.EXPORTS).index(kind)  # no two of them hold the same
    for n in range(start, start + rows):
        wb.active.append([fixed.get(c, n) for c in heads])
    wb.save(path)


def save_exports(folder: Path, names=None) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for name in names or (
        "Purchase Order list", "Material Documents", "Requisition to Procurement",
        "Minor Purchasing",
    ):  # fmt: skip
        path = folder / f"{name}.xlsx"
        save_export(path)
        try:
            saved = datetime.strptime(folder.name, "%m %d %Y").replace(hour=8).timestamp()
        except ValueError:
            saved = NOW.timestamp()
        os.utime(path, (saved, saved))


def save_workbook(path: Path, *, marks=(), state=None, keys=()) -> None:
    """An *AP Matching* workbook: the To Update tab with its header row, and ``_data``."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "To Update"
    ws.append(["AP Matching"])
    head = "Row,Co.,Vendor,Invoice #,Amount,Tracker Now,Change To,Your Status,Note,Confidence,Why"
    ws.append(head.split(","))
    for key in keys:
        ws.append([3, "1391", "V", 1, 1.0, "No", "Yes", None, None, "High", "why", key])
    for key, status, note in marks:
        ws.append([3, "1391", "V", 1, 1.0, "No", "Yes", status, note, "High", "why", key])
    if state is not None:
        text = json.dumps(state)
        data = wb.create_sheet("_data")
        for i in range(0, len(text), 50):
            data.append([text[i : i + 50]])
    wb.save(path)
    saved = NOW.timestamp() - 3600  # by the tests' clock, not the real one: before what AP does
    os.utime(path, (saved, saved))


def pdf(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"%PDF-1.4 made up " + path.name.encode())
    return path


@pytest.fixture
def home(tmp_path: Path) -> Path:
    """A person's home folder with the synced AP folders in it."""
    home = tmp_path / "home"
    general = home / "Made Up Operations" / "Finance NA - General"
    for name in ("1279 - Tech", "1280 - Rico", "1320 - Québec & Co", "1391 - US, Inc"):
        for stage in (NOT_RECORDED, AWAITING, VENDOR_FILES):
            (general / name / "Accounts Payable" / stage).mkdir(parents=True)
    root = general / "1391 - US, Inc" / "Accounts Payable"
    save_tracker(root / "2026 Accounts Payable.xlsx")
    save_exports(root / "SAP Exports" / "12 21 2026")
    save_exports(root / "SAP Exports" / "12 22 2026")
    pdf(root / NOT_RECORDED / f"{HALDEN}.pdf")
    pdf(general / "1279 - Tech" / "Accounts Payable" / AWAITING / f"{ORCHARD}.pdf")
    pdf(root / VENDOR_FILES / "Tessera Print Co" / "2026" / "10 2026" / f"{TESSERA}.pdf")
    quebec = general / "1320 - Québec & Co" / "Accounts Payable" / VENDOR_FILES
    pdf(quebec / "Corvane" / "2026" / "Corvane Legal Inv. 88 9-1-2026 CAD$50.00.pdf")
    return home


@pytest.fixture
def root(home: Path) -> Path:
    general = home / "Made Up Operations" / "Finance NA - General"
    return general / "1391 - US, Inc" / "Accounts Payable"


KEY = "77120|900001|GR|YES"


def fake_engine(inp: EngineInput, progress) -> Review:
    """Reads the tracker's copy the way the real engine does and offers one change."""
    progress("Matching invoices")
    wb = openpyxl.load_workbook(inp.tracker, read_only=True, data_only=True)
    rows = list(wb["AP Invoices"].iter_rows(values_only=True))[2:]
    wb.close()
    by_name = {Path(p.rel).stem.lower(): p.id for p in inp.pdfs}
    invoices = []
    for n, r in enumerate(rows, start=3):
        v = dict(zip(HEADERS, r, strict=True))
        day = {
            c: as_date(v[c])
            for c in ("Invoice Date", "Date Received", "Date Recorded", "Payment Date")
        }
        stage = (
            "paid" if v["Payment Date"] else "to_pay" if v["Date Recorded"]
            else "ready" if v["GR"] == "Yes" else "waiting_gr"
        )  # fmt: skip
        v["Invoice #"], v["File Name"] = v["Invoice #"] or "", v["File Name"] or ""
        base = f"{v['Invoice #']}|{v['Vendor ID']}"
        again = sum(i.id.split("|")[:2] == base.split("|") for i in invoices)
        invoices.append(
            Invoice(
                id=f"{base}|{again + 1}" if again else base, row=n, company=v["Company"][:4],
                vendor_id=str(v["Vendor ID"]), vendor=v["Vendor Name"], number=str(v["Invoice #"]),
                invoice_date=day["Invoice Date"], received=day["Date Received"],
                currency=v["Currency"], amount=v["Amount"], net=v["Amount"],
                requestor=v["Requestor"], description="", prpo=str(v["PR/PO"]), gr=v["GR"],
                stage=stage, waiting_on="" if stage == "paid" else v["Requestor"],
                days=None if stage == "paid" else (inp.today - day["Date Received"]).days,
                date_recorded=day["Date Recorded"], payment_date=day["Payment Date"],
                file_name=v["File Name"], file_id=by_name.get(v["File Name"].lower(), ""),
                record=Recording(pos=[str(v["PR/PO"])]) if stage == "ready" else None,
            )
        )  # fmt: skip
    change = Change(
        key=KEY, invoice_id="77120|900001", field="GR", column="K", row=3, now="No", to="Yes",
        title="GR Posted", why="SAP has the GR.", next="Ready to record.", sure=True,
        confidence="High",
    )  # fmt: skip
    return Review(changes=[change], invoices=invoices, held=["1|2|PR/PO|4599000009"])


@pytest.fixture
def make_ws(root: Path, tmp_path: Path):
    def make(**kw) -> Workspace:
        kw.setdefault("engine", fake_engine)
        kw.setdefault("today", lambda: TODAY)
        kw.setdefault("now", lambda: NOW)
        kw.setdefault("sleep", lambda s: None)
        return Workspace(kw.pop("root", root), kw.pop("cache", tmp_path / "local" / "c"), **kw)

    return make


def tree(folder: Path) -> dict[str, tuple[int, int]]:
    """Every path under a folder with its size and time: to show that nothing changed."""
    out = {}
    for here, dirs, files in os.walk(folder):
        for name in dirs:
            out[os.path.relpath(os.path.join(here, name), folder)] = (-1, 0)
        for name in files:
            st = os.stat(os.path.join(here, name))
            out[os.path.relpath(os.path.join(here, name), folder)] = (st.st_size, st.st_mtime_ns)
    return out
