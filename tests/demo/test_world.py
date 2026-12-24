"""The made-up world has the layouts of the real files and holds what ``CASES.md`` says."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

import openpyxl
import pymupdf
import pytest

from ap import demo
from ap.demo import build_world, sap, tracker
from ap.demo.model import COMPANIES, status_of
from ap.model import Mark, Setup

from .conftest import TODAY

GENERAL = demo.GENERAL


def _data(home: Path, name: str) -> dict:
    return json.loads((home / "AP Matching Data" / name).read_text(encoding="utf-8"))


def _rows(path: Path, sheet: str) -> list[tuple]:
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        return list(wb[sheet].iter_rows(values_only=True))
    finally:
        wb.close()


def _export(home: Path, name: str) -> list[dict]:
    folder = home / "SAP Exports" / f"{TODAY.month} {TODAY.day} {TODAY.year}"
    head, *rows = _rows(folder / f"{name}.xlsx", "SAPUI5 Export")
    return [dict(zip(head, r, strict=True)) for r in rows]


def test_builds_quickly_and_returns_the_1391_folder(tmp_path):
    started = time.perf_counter()
    home = build_world(tmp_path, TODAY)
    assert time.perf_counter() - started < 10
    assert home == tmp_path / GENERAL / "1391 - Emovis US, Inc" / "Accounts Payable"
    assert (home / f"{TODAY.year} Accounts Payable.xlsx").is_file()
    for company, (folder, _label, _plant) in COMPANIES.items():
        ap = tmp_path / GENERAL / folder / "Accounts Payable"
        assert folder.startswith(f"{company} - ")
        assert (ap / demo.NOT_RECORDED).is_dir() and (ap / demo.AWAITING).is_dir()


def test_export_layouts(world_home):
    day = world_home / "SAP Exports" / f"{TODAY.month} {TODAY.day} {TODAY.year}"
    for name, headers in (("Purchase Order list", sap.PO_HEADERS),
                          ("Material Documents", sap.MD_HEADERS),
                          ("Requisition to Procurement", sap.PR_HEADERS),
                          ("Minor Purchasing", sap.PR_HEADERS)):
        rows = _rows(day / f"{name}.xlsx", "SAPUI5 Export")
        assert list(rows[0]) == headers
    pos = _export(world_home, "Purchase Order list")
    assert all(isinstance(r["Purchasing Document"], str) and isinstance(r["Company Code"], str)
               for r in pos)
    ours = [r for r in pos if int(r["Company Code"]) in COMPANIES]
    assert all(re.fullmatch(r"4599\d{6}", r["Purchasing Document"]) for r in ours)
    assert all(re.fullmatch(r"9\d{5}", r["Supplier"]) for r in ours)
    assert len(pos) > len({tuple(r.values()) for r in pos})  # exact duplicate rows
    assert {r["Status of document"] for r in pos} >= {"Approved", "Hold", "Awaiting Aproval",
                                                      "Without release strategy"}
    for name in ("Requisition to Procurement", "Minor Purchasing"):
        prs = _export(world_home, name)
        assert all(re.fullmatch(r"2099\d{6}/\d+", r["Purchase Requisition / Pos"]) for r in prs)
    assert all(r["Vendor Name"] is None
               for r in _export(world_home, "Requisition to Procurement"))


def test_receipts_add_up_to_delivered(world_home):
    delivered: dict[str, float] = {}
    for r in {tuple(r.values()): r for r in _export(world_home, "Purchase Order list")}.values():
        if int(r["Company Code"]) in COMPANIES:
            number = r["Purchasing Document"]
            delivered[number] = delivered.get(number, 0) + r["Delivered amount"]
    received: dict[str, float] = {}
    movements = set()
    for r in {tuple(r.values()): r for r in _export(world_home, "Material Documents")}.values():
        movements.add(r["Mov. Type"])
        received[r["Purchase order"]] = received.get(r["Purchase order"], 0) + r["Amount DC"]
    assert movements == {"101", "102"}
    for number, value in delivered.items():
        assert received.get(number, 0) == pytest.approx(value, abs=0.011), number


def test_tracker_layout_and_sizes(world_home):
    rows = _rows(world_home / f"{TODAY.year} Accounts Payable.xlsx", "AP Invoices")
    assert rows[0][0] == "Accounts Payable - Invoices"
    assert list(rows[1]) == tracker.HEADERS
    data = [dict(zip(rows[1], r, strict=True)) for r in rows[2:]]
    status = [r["Status"] for r in data]
    assert 280 <= len(data) <= 380
    assert 55 <= status.count("Pending") <= 70
    assert status.count("Ready to Record") == 14  # four of them without a PO
    unpaid = [r for r in data if r["Status"] == "Recorded" and not r["Payment Date"]]
    assert 18 <= len(unpaid) <= 25
    assert {r["Company"][:4] for r in data} == {"1279", "1280", "1320", "1391"}
    assert (TODAY - min(r["Invoice Date"] for r in data).date()).days > 380
    wb = openpyxl.load_workbook(world_home / f"{TODAY.year} Accounts Payable.xlsx")
    assert list(wb["AP Invoices"].tables) == ["APInvoices"]
    assert "AWS PO Tracker" in wb.sheetnames


def test_data_folder(world_home, world):
    results = _data(world_home, "ap-results.json")
    assert results["version"] == 1 and results["state"]["rows"]
    assert results["suggestions"] == sorted(world.suggestions)
    held = next(c for c in world.cases if c["id"] == "held_suggestion")
    assert not any(k.startswith(f"{held['row'].number}|") for k in results["suggestions"])
    state = results["state"]
    assert {"run_date", "invoice_refs", "keywords", "invoice_items", "aws_docs", "gr_emailed",
            "wrong_keys", "feedback", "rows"} <= set(state)
    assert all(d["ties"] for d in state["aws_docs"].values())
    setup = Setup.model_validate(_data(world_home, "ap-setup.json"))
    assert len({g.owner for g in setup.cloud_groups}) == 5
    marks = {k: Mark.model_validate(v)
             for k, v in _data(world_home, "ap-marks.json")["marks"].items()}
    assert sorted(m.status for m in marks.values()) == ["done", "done", "emailed"]
    assert len(_data(world_home, "ap-history.json")["days"]) == 30


def test_pdfs(world_home, world):
    root = world_home.parents[2]
    pages = []
    for path in root.rglob("*.pdf"):
        assert re.match(r".+ Inv\. \S+ \d{1,2}-\d{1,2}-\d{4} (CAD)?\$\(?[\d,]+\.\d\d\)?\.pdf$",
                        path.name), path.name
        assert path.stat().st_size < 60_000
        with pymupdf.open(path) as doc:
            pages.append(doc.page_count)
    assert len(pages) > 100 and 1 in pages and 4 in pages and max(pages) <= 5
    by_id = {c["id"]: c["row"] for c in world.cases}
    assert not list(root.rglob(by_id["pdf_missing"].file_name + ".pdf"))
    printed = next(root.rglob(by_id["po_printed"].file_name + ".pdf"))
    po = world.state["invoice_refs"][str(by_id["po_printed"].number)][0][0]
    with pymupdf.open(printed) as doc:
        assert po in doc[0].get_text()
    wrong = next(root.rglob(by_id["pdf_wrong_company"].file_name + ".pdf"))
    assert "1279 - " in str(wrong) and by_id["pdf_wrong_company"].company == 1391


def test_recorded_and_ready_rows_have_their_pdf(world):
    missing = {c["row"].file_name for c in world.cases if c["id"] == "pdf_missing"}
    have = {p.row.file_name for p in world.pdfs}
    for row in world.rows:
        if status_of(row) != "Recorded" or not row.paid or (TODAY - row.paid).days <= 45:
            assert row.file_name in have | missing


def test_same_day_same_world(tmp_path, world_home):
    again = build_world(tmp_path, TODAY)
    name = f"{TODAY.year} Accounts Payable.xlsx"
    assert _rows(again / name, "AP Invoices") == _rows(world_home / name, "AP Invoices")
    for export in ("Purchase Order list", "Material Documents"):
        assert _export(again, export) == _export(world_home, export)
    pdf = next(iter(sorted(again.rglob("*.pdf"))))
    assert pdf.read_bytes() == (world_home / pdf.relative_to(again)).read_bytes()


def test_rebuilds_its_own_folder_only(tmp_path):
    build_world(tmp_path, TODAY)
    build_world(tmp_path, TODAY)  # a demo folder can be made again
    (tmp_path / demo.MARKER).unlink()
    with pytest.raises(ValueError, match="not a demo"):
        build_world(tmp_path, TODAY)
    assert (tmp_path / GENERAL).is_dir()  # and nothing was removed


def test_every_case_is_written_down(world):
    text = (Path(demo.__file__).parent / "CASES.md").read_text(encoding="utf-8")
    for case in world.cases:
        assert f"`{case['id']}`" in text
