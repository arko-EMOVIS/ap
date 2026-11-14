"""Loading the four SAP exports into models. Made-up data only."""

import os
from datetime import date, datetime
from decimal import Decimal as D

import pytest
from openpyxl import Workbook

from apagent.exports import build_export_set
from apagent.io.export_files import find_export_files, load_exports
from apagent.io.tables import Table
from apagent.rules import load_companies, load_export_rules

RULES = load_export_rules()
COMPANIES = load_companies()
TODAY = date(2026, 11, 14)
NOW = datetime(2026, 11, 14, 8, 0)

PO_BASE = {
    "Purchase Order": "4500000001/10",
    "Receptor": " Pat ",
    "Short Text": "  Widgets ",
    "Net Order Value": 1000.0,
    "Delivered amount": 1000.0,
    "Invoiced amount": 400.0,
    "Amount to deliver": 0.0,
    "Amount to invoice": 600.0,
    "Delivery Date": datetime(2026, 10, 1),
    "Purchasing Document": "4500000001",
    "Status of document": "Open",
    "Vendor Name": " Acme Ltd ",
    "Company Code": "1391",
    "Cost Center": None,
    "Currency": "usd",
    "G/L Account": "600100",
    "Order Quantity": 5,
    "Supplier": "100200",
    "WBS Element": None,
}
GR_BASE = {
    "Purchase order": "4500000001",
    "Plant": "P1",
    "Pos.": 1,
    "Material Document": "5000000001",
    "Supplier": "100200",
    "Reference": None,
    "Posting Date": datetime(2026, 10, 2),
    "Material": "m",
    "Quantity": 1,
    "Amount LC": 1000.0,
    "Amount DC": 1000.0,
    "Mov. Type": "101",
    "Document currency": "USD",
}
PR_BASE = {
    "Purchase Requisition / Pos": "2000000001/10",
    "Purchase Order": "4500000001/10",
    "Status of document": "Approved",
    "Plant": "P1",
    "Company Code": "1391",
    "Other": "ignored",
}


def table(base, rows, name="f.xlsx", modified=NOW, drop=()):
    headers = [h for h in base if h not in drop]
    data = tuple(tuple({**base, **r}[h] for h in headers) for r in rows)
    return Table(name=name, headers=tuple(headers), rows=data, modified=modified)


def tables(po=None, gr=None, pr=None, minor=None, **kw):
    return {
        "po_list": table(PO_BASE, [{}] if po is None else po, **kw),
        "material_documents": table(GR_BASE, [{}] if gr is None else gr, **kw),
        "requisitions": table(PR_BASE, [{}] if pr is None else pr, **kw),
        "minor_purchasing": table(PR_BASE, [] if minor is None else minor, **kw),
    }


def build(**kw):
    return build_export_set(tables(**kw), RULES, COMPANIES)


def report(result, kind):
    return next(f for f in result.files if f.kind == kind)


def test_po_line_fields_and_trimming():
    result = build()
    (line,) = result.po_lines
    assert (line.po, line.item, line.company) == ("4500000001", "10", "1391")
    assert (line.receptor, line.short_text, line.supplier_name) == ("Pat", "Widgets", "Acme Ltd")
    assert line.currency == "USD"
    assert (line.cost_center, line.wbs) == ("", "")
    assert line.net_value == D("1000.00") and line.to_invoice == D("600.00")
    assert line.delivery_date == date(2026, 10, 1)
    assert not result.problems


def test_only_our_four_companies_kept():
    result = build(
        po=[
            {},
            {
                "Company Code": "1000",
                "Purchasing Document": "4500000002",
                "Purchase Order": "4500000002/10",
            },
        ]
    )
    assert len(result.po_lines) == 1
    r = report(result, "po_list")
    assert (r.rows_read, r.other_companies, r.rows_kept) == (2, 1, 1)


def test_exact_duplicates_dropped_and_counted():
    result = build(po=[{}, {}, {"Purchase Order": "4500000001/20"}])
    assert [ln.item for ln in result.po_lines] == ["10", "20"]
    r = report(result, "po_list")
    assert (r.duplicates_dropped, r.rows_kept) == (1, 2)


def test_amounts_are_decimal_cents():
    result = build(
        po=[{"Net Order Value": 13409.6, "Delivered amount": 7, "Amount to invoice": None}]
    )
    (line,) = result.po_lines
    assert line.net_value == D("13409.60") and str(line.net_value) == "13409.60"
    assert line.delivered == D("7.00")
    assert line.to_invoice is None


def test_three_decimals_rejects_row_and_removes_whole_po():
    result = build(
        po=[
            {"Delivered amount": 10.005},
            {"Purchase Order": "4500000001/20"},
            {"Purchase Order": "4500000002/10", "Purchasing Document": "4500000002"},
        ]
    )
    assert [ln.po for ln in result.po_lines] == ["4500000002"]
    (msg,) = report(result, "po_list").rejected
    assert msg.startswith("row 2: PO 4500000001: Delivered amount")
    assert "10.005" not in msg


def test_same_po_and_item_twice_removes_po():
    result = build(po=[{}, {"Delivered amount": 999.0}, {"Purchase Order": "4500000001/20"}])
    assert result.po_lines == ()
    assert len(report(result, "po_list").rejected) == 2


def test_po_number_mismatch_rejected():
    result = build(po=[{"Purchase Order": "4500000009/10"}, {"Purchase Order": "4500000001/20"}])
    assert result.po_lines == ()  # both numbers are left out
    assert "does not match" in report(result, "po_list").rejected[0]


def test_blank_po_rejected_and_required_amount_blank():
    result = build(
        po=[
            {"Purchasing Document": None},
            {
                "Purchase Order": "4500000003/10",
                "Purchasing Document": "4500000003",
                "Invoiced amount": None,
            },
        ]
    )
    assert result.po_lines == ()
    assert len(report(result, "po_list").rejected) == 2


def test_item_parsing_without_slash():
    result = build(po=[{"Purchase Order": "4500000001"}])
    assert result.po_lines[0].item == ""


def test_missing_column_is_a_problem_and_no_rows():
    t = tables()
    t["po_list"] = table(PO_BASE, [{}], drop=("Currency",))
    result = build_export_set(t, RULES, COMPANIES)
    assert result.po_lines == ()
    assert any("Currency" in p for p in result.problems)
    assert not result.is_fresh(TODAY)


def test_missing_kind_is_a_problem():
    t = tables()
    del t["minor_purchasing"]
    result = build_export_set(t, RULES, COMPANIES)
    assert result.problems == ("Minor Purchasing file not found",)
    assert result.as_of is None
    assert not result.is_fresh(TODAY)


def test_is_fresh_only_when_all_modified_today():
    assert build().is_fresh(TODAY)
    assert not build().is_fresh(date(2026, 11, 15))
    t = tables()
    t["po_list"] = table(PO_BASE, [{}], modified=datetime(2026, 11, 13, 23, 0))
    result = build_export_set(t, RULES, COMPANIES)
    assert not result.is_fresh(TODAY)
    assert result.as_of == date(2026, 11, 13)


def test_gr_company_from_plant_map():
    result = build(
        pr=[{"Plant": "P1", "Company Code": "1391"}, {"Plant": "P2", "Company Code": "1000"}],
        minor=[{"Plant": "P3", "Company Code": "1280"}],
        gr=[{}, {"Plant": "P3"}, {"Plant": "P2"}, {"Plant": "P9"}],
    )
    assert [(g.company, g.currency) for g in result.gr_lines] == [("1391", "USD"), ("1280", "USD")]
    r = report(result, "material_documents")
    assert r.other_companies == 2
    assert result.gr_lines[0].item == "" and result.gr_lines[0].pos == 1


def test_ambiguous_plant_is_a_problem_and_rows_rejected():
    result = build(
        pr=[{"Plant": "P1", "Company Code": "1391"}, {"Plant": "P1", "Company Code": "1280"}]
    )
    assert result.gr_lines == ()
    assert any("Plant P1" in p for p in result.problems)
    assert len(report(result, "material_documents").rejected) == 1
    assert not result.is_fresh(TODAY)


def test_reversal_stays_negative():
    result = build(
        gr=[
            {"Amount DC": 1000.0},
            {"Mov. Type": "102", "Amount DC": -1000.0, "Material Document": "5000000002"},
        ]
    )
    assert [(g.movement_type, g.amount) for g in result.gr_lines] == [
        ("101", D("1000.00")),
        ("102", D("-1000.00")),
    ]


def test_gr_bad_amount_rejected():
    result = build(gr=[{"Amount DC": 1.234}])
    assert result.gr_lines == ()
    assert "Amount DC" in report(result, "material_documents").rejected[0]


def test_conversions_distinct_pairs_and_minor_flag():
    result = build(
        pr=[
            {},
            {"Purchase Requisition / Pos": "2000000001/20", "Status of document": "Hold"},
            {
                "Purchase Requisition / Pos": "2000000002/10",
                "Purchase Order": None,
                "Status of document": "Awaiting Aproval",
            },
        ],
        minor=[{"Purchase Requisition / Pos": "2100000001/10", "Purchase Order": "4500000050/10"}],
    )
    got = [(c.pr, c.po, c.minor, c.status) for c in result.conversions]
    assert got == [
        ("2000000001", "4500000001", False, "Approved"),
        ("2000000002", None, False, "Awaiting Aproval"),
        ("2100000001", "4500000050", True, "Approved"),
    ]
    assert report(result, "requisitions").rows_kept == 3


# --- files on disk -------------------------------------------------------


def write_book(path, base, rows):
    wb = Workbook()
    ws = wb.active
    ws.title = "SAPUI5 Export"
    ws.append(list(base))
    for r in rows:
        ws.append([{**base, **r}[h] for h in base])
    wb.save(path)


def test_find_export_files_picks_newest_and_ignores_noise(tmp_path):
    names = [
        "Purchase Order list 11-13-2026.xlsx",
        "purchase order LIST 11-14-2026.xlsx",
        "~$Purchase Order list 11-15-2026.xlsx",
        "Purchase Order list 11-16-2026.csv",
        "Minor Purchasing 1.xlsx",
        "unrelated.xlsx",
    ]
    for i, name in enumerate(names):
        p = tmp_path / name
        p.write_bytes(b"x")
        os.utime(p, (1_000_000 + i * 100, 1_000_000 + i * 100))
    got = find_export_files(tmp_path, RULES)
    assert got == {
        "po_list": tmp_path / "purchase order LIST 11-14-2026.xlsx",
        "minor_purchasing": tmp_path / "Minor Purchasing 1.xlsx",
    }
    assert find_export_files(tmp_path / "missing", RULES) == {}


def test_load_exports_reads_files_without_changing_them(tmp_path):
    folder = tmp_path / "Exports & more"
    folder.mkdir()
    write_book(
        folder / "Purchase Order list 11-14-2026.xlsx", PO_BASE, [{"Net Order Value": 13409.6}]
    )
    write_book(folder / "Material Documents 11-14-2026.xlsx", GR_BASE, [{}])
    write_book(folder / "Requisition to Procurement 11-14-2026.xlsx", PR_BASE, [{}])
    write_book(folder / "Minor Purchasing 11-14-2026.xlsx", PR_BASE, [])
    before = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in folder.iterdir()}
    result = load_exports(folder, RULES, COMPANIES)
    after = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in folder.iterdir()}
    assert before == after
    assert not result.problems
    assert result.po_lines[0].net_value == D("13409.60")
    assert len(result.gr_lines) == 1 and len(result.conversions) == 1
    assert result.is_fresh(date.today())


def test_load_exports_busy_file_is_a_problem(tmp_path):
    (tmp_path / "Purchase Order list.xlsx").write_bytes(b"")
    result = load_exports(tmp_path, RULES, COMPANIES)
    assert any("PO list file could not be read" in p for p in result.problems)
    assert not result.is_fresh(date.today())


def test_rules_reject_unknown_or_missing_columns():
    from pydantic import ValidationError

    from apagent.rules import ExportRules

    data = RULES.model_dump()
    del data["po_list"]["columns"]["wbs"]
    with pytest.raises(ValidationError):
        ExportRules.model_validate(data)
