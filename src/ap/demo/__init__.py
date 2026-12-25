"""A made-up copy of the AP folder, in the real file layouts, to try the app and to test it.

``build_world(folder)`` writes the four company folders with their ``Accounts Payable`` trees, the
tracker, today's four SAP exports, ``AP Matching Data`` and the invoice PDFs, and returns the 1391
``Accounts Payable`` folder: the one the app points at.
The made-up email folder is beside them. Everything in it is invented; ``CASES.md``
lists what it is there to show. The same day gives the same world.
"""

from __future__ import annotations

import datetime as dt
import shutil
from pathlib import Path

from ap.demo.data import write_data
from ap.demo.emails import EMAILS, write_emails
from ap.demo.filler import (
    build_history,
    build_open,
    build_other_companies,
    build_ready,
    build_recorded,
)
from ap.demo.model import COMPANIES, PdfSpec, World, status_of
from ap.demo.pdfs import write_pdfs
from ap.demo.sap import write_exports
from ap.demo.scenes import build_scenes
from ap.demo.tracker import write_tracker

GENERAL = "Finance NA - General"
MARKER = ".ap-demo"  # only a folder this module made may be made again
NOT_RECORDED = "Vendors' Invoices Not Recorded In SAP"
AWAITING = "Vendors' Invoices Recorded in SAP Awaiting Payment"
VENDOR_FILES = "Vendors' Files (Invoices & Payments)"
HISTORY = 235

__all__ = ["build_world", "describe_world", "tracker_name"]


def tracker_name(today: dt.date) -> str:
    return f"{today.year} Accounts Payable.xlsx"


def ap_folder(root: Path, company: int) -> Path:
    return root / GENERAL / COMPANIES[company][0] / "Accounts Payable"


def pdf_folder(root: Path, spec: PdfSpec) -> Path:
    base = ap_folder(root, spec.company)
    if spec.stage == "not_recorded":
        return base / NOT_RECORDED
    if spec.stage == "awaiting":
        return base / AWAITING
    d = spec.row.invoice_date
    return base / VENDOR_FILES / spec.row.vendor / f"{d.year}" / f"{d:%m %Y}"


def describe_world(today: dt.date) -> World:
    """The world as data, before it is written: what the tests compare against."""
    w = World(today)
    build_scenes(w)
    build_open(w)
    build_recorded(w)
    build_history(w, HISTORY)
    build_other_companies(w)
    build_ready(w)
    return w


def build_world(folder: Path, today: dt.date | None = None) -> Path:
    folder = Path(folder)
    marker = folder / MARKER
    if (folder / GENERAL).exists():
        if not marker.is_file():
            raise ValueError(f"{folder} already holds an AP folder that is not a demo.")
        shutil.rmtree(folder / GENERAL)  # yesterday's made-up copy: dates move every day
        shutil.rmtree(folder / EMAILS, ignore_errors=True)
    folder.mkdir(parents=True, exist_ok=True)
    marker.write_text("Made-up AP data. AP may replace everything beside this file.\n",
                      encoding="utf-8")
    w = describe_world(today or dt.date.today())

    for company in COMPANIES:
        for stage in (NOT_RECORDED, AWAITING, VENDOR_FILES):
            (ap_folder(folder, company) / stage).mkdir(parents=True, exist_ok=True)
    home = ap_folder(folder, 1391)
    write_tracker(w, home / tracker_name(w.today))  # first: it numbers the rows
    exports = home / "SAP Exports" / f"{w.today.month} {w.today.day} {w.today.year}"
    write_exports(w, exports)
    write_data(w, home / "AP Matching Data")
    write_pdfs(w, folder, pdf_folder)
    write_emails(w, folder / EMAILS)
    return home


def pending(w: World) -> list:
    return [r for r in w.rows if status_of(r) == "Pending"]
