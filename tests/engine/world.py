"""A small made-up company: write a few POs, GRs, PRs and invoices, and run the engine on them."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import openpyxl
import pandas as pd

from ap.engine import review
from ap.model import EngineInput, LineRule, Mark, PdfFile, Review, Setup, SharedGroup

TODAY = dt.date(2026, 12, 18)
PLANT = {1279: 2791, 1280: 2801, 1320: 3201, 1391: 3911}
HALDEN, ORCHARD, QUILL, NIMBUS, TESSERA = 500101, 500102, 500103, 500104, 500105
NAMES = {
    HALDEN: "Halden Fiber",
    ORCHARD: "Orchard Staffing",
    QUILL: "Quill & Marrow LLP",
    NIMBUS: "Nimbus Cloud",
    TESSERA: "Tessera Print",
}
HEADER = [
    "Company", "Vendor ID", "Vendor Name", "Invoice Date", "Invoice #", "Currency", "Amount",
    "GST", "QST", "Requestor", "Description", "Date Received", "Date Recorded", "PR/PO", "GR",
    "Payment Date", "Paid By", "Notes", "File Name", "Status",
]  # fmt: skip


class World:
    def __init__(self, tmp: Path):
        self.tmp = tmp
        self.pos: list[dict] = []
        self.grs: list[dict] = []
        self.prs: list[dict] = []
        self.invoices: list[dict] = []
        self.marks: dict[str, Mark] = {}
        self.state: dict = {}
        self.rules: list[LineRule] = []
        self.undone: list[LineRule] = []  # rules that were taken back
        self.setup = Setup()
        self.pdfs: list[PdfFile] = []
        self.folders: list[str] = []
        self.suggestions: list[str] | None = None

    # -- SAP ------------------------------------------------------------------------------------
    def po(self, num, value, received=0.0, invoiced=0.0, *, vendor=HALDEN, cc=1391, line=10,
           status="Approved", text="Fiber parts", owner="MARCUS HALE", cur="USD",
           wbs="1391-300001", closed=False, gl=None, cost_center=None):  # fmt: skip
        self.pos.append({
            "Purchase Order": f"{num} / {line}",
            "Purchasing Document": int(num),
            "Company Code": cc,
            "Supplier": vendor,
            "Vendor Name": NAMES[vendor].upper(),
            "Status of document": status,
            "Net Order Value": value,
            "Delivered amount": received,
            "Invoiced amount": invoiced,
            "Amount to deliver": 0 if closed else round(value - received, 2),
            "Amount to invoice": 0 if closed else round(value - invoiced, 2),
            "Currency": cur,
            "Receptor": owner,
            "Short Text": text,
            "WBS Element": wbs,
            "Delivery Date": dt.datetime(2027, 3, 31),
            **_given({"G/L Account": gl, "Cost Center": cost_center}),
        })  # fmt: skip

    def gr(self, num, amount, *, day=dt.date(2026, 12, 10), ref="", cc=1391, line=1,
           user="MARCUS HALE (MHALE)", cur="USD") -> str:  # fmt: skip
        doc = f"2026/{5000000001 + len(self.grs)}"
        self.grs.append({
            "Purchase order": int(num),
            "Pos.": line,
            "Plant": PLANT.get(cc, 2951),
            "Mov. Type": 101 if amount > 0 else 102,
            "Amount DC": amount,
            "Document currency": cur,
            "Posting Date": dt.datetime.combine(day, dt.time()),
            "Entry Date": dt.datetime.combine(day, dt.time()),
            "Reference": ref or None,
            "Material Document": doc,
            "User Name": user,
            "Short Text": "Fiber parts",
        })  # fmt: skip
        return doc

    def pr(self, num, value, *, po=None, status="Approved", vendor=HALDEN, cc=1391, line=10,
           by="MARCUS HALE", text="Fiber parts", wbs="1391-300001", gl=None,
           cost_center=None, cur="USD"):  # fmt: skip
        self.prs.append({
            "Purchase Requisition / Pos": f"{num} / {line}",
            "Purchase Order": f"{po} / 10" if po else None,
            "Status of document": status,
            "Company Code": cc,
            "Created By": by,
            "Short Text": text,
            "Total value": value,
            "Currency": cur,
            "Supplier": vendor,
            "Vendor Name": NAMES[vendor].upper() if vendor else None,
            "WBS element": wbs,
            "Delivery Date": dt.datetime(2027, 1, 31),
            **_given({"G/L Account": gl, "Cost Center": cost_center}),
        })  # fmt: skip

    # -- the tracker --------------------
    def inv(self, number, amount, prpo="No", gr="No", *, vendor=HALDEN, cc=1391, cur="USD",
            who="Marcus Hale", text="Fiber parts", date=dt.date(2026, 12, 1), recorded=None,
            paid=None, gst=None, qst=None, file=None, name=None, paid_by=None,
            status=None, gl=None, cost=None) -> int:  # fmt: skip
        self.invoices.append({
            "Company": str(cc),
            "Vendor ID": vendor,
            "Vendor Name": name or NAMES[vendor],
            "Invoice Date": date,
            "Invoice #": number,
            "Currency": cur,
            "Amount": amount,
            "GST": gst,
            "QST": qst,
            "Requestor": who,
            "Description": text,
            "Date Received": date,
            "Date Recorded": recorded,
            "PR/PO": prpo,
            "GR": gr,
            "Payment Date": paid,
            "Paid By": paid_by,
            "File Name": file,
            "Status": status,
            **_given({"GL": gl, "WBS/Cost Center": cost}),
        })  # fmt: skip
        return len(self.invoices) + 1  # its row in Excel

    def mark(self, key, status, *, day=TODAY, note=""):
        at = dt.datetime.combine(day, dt.time(9))
        self.marks[key] = Mark(status=status, at=at, note=note)

    def pdf(self, folder, rel):
        self.pdfs.append(PdfFile(id=f"f{len(self.pdfs) + 1}", folder=folder, rel=rel))
        if folder not in self.folders:
            self.folders.append(folder)

    # -- run --------------------
    def write(self) -> tuple[str, str]:
        exports = self.tmp / f"{TODAY:%m %d %Y}"
        exports.mkdir(exist_ok=True)
        if not self.pos:
            self.po(4500000001, 1, 1, 1, vendor=TESSERA, cc=1280)
        if not self.grs:
            self.gr(4500000001, 1, day=TODAY, cc=1280)
        frames = {
            "Purchase Order list": self.pos,
            "Material Documents": self.grs,
            "Requisition to Procurement": self.prs or [_blank_pr()],
            "Minor Purchasing": [_blank_pr()],
        }
        for name, rows in frames.items():
            # openpyxl writes "#VALUE!" as a real Excel error, not as text
            pd.DataFrame(rows).to_excel(exports / f"{name}.xlsx", index=False, engine="openpyxl")
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "AP Invoices"
        used = {h for r in self.invoices for h in r}
        more = [h for h in ("GL", "WBS/Cost Center") if h in used and h not in HEADER]
        ws.append(HEADER + more)
        for r in self.invoices:
            ws.append([r.get(h) for h in HEADER + more])
        wb.save(self.tmp / "tracker.xlsx")
        return str(self.tmp), str(self.tmp / "tracker.xlsx")

    def input(self) -> EngineInput:
        exports, tracker = self.write()
        return EngineInput(
            tracker=tracker, exports=exports, today=TODAY, state=self.state, setup=self.setup,
            marks=self.marks, pdfs=self.pdfs, pdf_folders=self.folders,
            claude_suggestions=self.suggestions, line_rules=self.rules,
            undone_rules=self.undone,
        )  # fmt: skip

    def run(self) -> Review:
        return review(self.input())

    def share(self, *groups: tuple[str, int, list[str]], vendor=NIMBUS):
        self.setup = Setup(
            cloud_vendor_ids=[str(vendor)],
            cloud_groups=[
                SharedGroup(key=who, owner=who, po=str(po), coding="6400 / 1391-3", accounts=a)
                for who, po, a in groups
            ],
        )


def _given(cells: dict) -> dict:
    """Columns that only some tests have."""
    return {k: v for k, v in cells.items() if v is not None}


def _blank_pr() -> dict:
    return {
        "Purchase Requisition / Pos": "2000000001 / 10", "Purchase Order": "4500000001 / 10",
        "Status of document": "Approved", "Company Code": 1280, "Created By": "ELENA VOSS",
        "Short Text": "Paper", "Total value": 1, "Currency": "USD", "Supplier": TESSERA,
        "Vendor Name": "TESSERA PRINT", "WBS element": None, "Delivery Date": None,
    }  # fmt: skip


def change(rev: Review, field: str, row: int | None = None):
    found = [c for c in rev.changes if c.field == field and row in (None, c.row)]
    assert len(found) == 1, [(c.field, c.row, c.to) for c in rev.changes]
    return found[0]


def invoice(rev: Review, number: str):
    return next(i for i in rev.invoices if i.number == number)


def order(rev: Review, num):
    return next(p for p in rev.pos if p.number == str(num))


def result(c, label: str) -> str:
    return next(x.result for x in c.checks if x.label == label)
