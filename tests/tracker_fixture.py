"""Synthetic tracker workbooks and a synthetic sandbox folder tree, built at test time.

Laid out like the real tracker: sheet "AP Invoices", a title in row 1, the headers in row 2 in
the real A to AK order (the spreadsheet's input columns, then Age, Aging Range, Status and
File Name, the last two as plain saved values). Nothing here is real data.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import openpyxl

from ap.record import TRACKER_COLUMNS, TRACKER_FORMULA_COLUMNS
from ap.rules import load_companies

COMPANIES = load_companies()
HEADER: list[str] = [*TRACKER_COLUMNS.values(), *TRACKER_FORMULA_COLUMNS]
_BY_NAME: dict[str, str] = {
    **TRACKER_COLUMNS,
    "age": "Age",
    "aging_range": "Aging Range",
    "status": "Status",
    "file_name": "File Name",
}
FOLDER_OLD = {
    "not_recorded": COMPANIES.folders.not_recorded,
    "awaiting_payment": COMPANIES.folders.awaiting_payment,
    "vendor_files": COMPANIES.folders.vendor_files,
}


def label(code: str) -> str:
    return COMPANIES.by_code(code).tracker_label


def make_row(**fields: Any) -> dict[str, Any]:
    """A tracker row keyed by header. Keyword names are the record's field names (``amount``,
    ``pr_po``, ``status``, ``file_name``...); ``company`` takes a four-digit code. Defaults give
    an ordinary open invoice for 1391 (Status Ready, which its formula agrees with); pass
    ``None`` to leave a cell empty."""
    row: dict[str, Any] = {
        "Date Received": date(2026, 10, 1),
        "Company": label("1391"),
        "Vendor ID": "100200",
        "Vendor Name": "Acme Supplies",
        "Invoice #": "A-1",
        "Invoice Date": date(2026, 9, 28),
        "Currency": "USD",
        "Amount": 100.5,
        "Requestor": "Pat Lee",
        "PR/PO": "4500952118",
        "GR": "Yes",
        "Reviewed By": "Sam Ng",
        "Status": "Ready",
    }
    for name, value in fields.items():
        header = _BY_NAME[name]
        if name == "company" and isinstance(value, str) and value in {
            c.code for c in COMPANIES.company
        }:
            value = label(value)
        row[header] = value
    return row


def write_tracker(
    path: Path,
    rows: list[dict[str, Any]],
    *,
    header: list[str] | None = None,
    title_rows: int = 1,
) -> Path:
    header = list(HEADER if header is None else header)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "AP Invoices"
    for i in range(title_rows):
        ws.cell(row=i + 1, column=1, value="Made-up title")
    hr = title_rows + 1
    for col, name in enumerate(header, start=1):
        ws.cell(row=hr, column=col, value=name)
    for r, data in enumerate(rows, start=hr + 1):
        for name, value in data.items():
            if value is not None and name in header:
                ws.cell(row=r, column=header.index(name) + 1, value=value)
    wb.save(path)
    return path


def folder(root: Path, code: str, key: str = "not_recorded", *, name: str | None = None) -> Path:
    """The folder of one of the company's AP folders in the made-up sandbox (created)."""
    ap = root / COMPANIES.by_code(code).folder / COMPANIES.folders.ap
    out = ap / (name if name is not None else FOLDER_OLD[key])
    out.mkdir(parents=True, exist_ok=True)
    return out


def put_pdf(root: Path, code: str, file_name: str, *, key: str = "not_recorded",
            sub: str = "", data: bytes = b"%PDF-1.4 made up\n", name: str | None = None) -> Path:
    """A tiny made-up PDF. ``file_name`` is given without ``.pdf``."""
    where = folder(root, code, key, name=name)
    if sub:
        where = where / sub
        where.mkdir(parents=True, exist_ok=True)
    path = where / f"{file_name}.pdf"
    path.write_bytes(data)
    return path


def write_config(tmp_path: Path) -> tuple[Path, Path]:
    """(sandbox root, config file) with the tracker expected at ``<root>/tracker.xlsx``."""
    root = tmp_path / "sb"
    (root / "auto").mkdir(parents=True)
    cfg = tmp_path / "local.toml"
    cfg.write_text(
        f"[paths]\nsandbox_root = '{root}'\nautomation = 'auto'\ntracker = 'tracker.xlsx'\n"
        "[user]\nname = 'Test User'\n",
        encoding="utf-8",
    )
    return root, cfg
