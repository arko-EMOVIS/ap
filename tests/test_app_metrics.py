# ruff: noqa: E501
"""Metrics: sums per currency, the bands, the days, who owns what, the export; then the bridge."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import openpyxl
import pytest

from ap.app import demo
from ap.app import metrics_service as ms
from ap.app import reminders_service as rs
from ap.app.bridge import Api
from ap.record import Flag, FlagCode, Invoice, Status

TODAY = date(2026, 11, 23)
NOW = datetime(2026, 11, 23, 12, 0, tzinfo=UTC)


def inv(id_, *, status=Status.PENDING, amount="100.00", currency="USD", back=5, requestor="Sam",
        flags=(), company="1391", gl="6001", cc="CC1", vendor="Acme", recorded=None, paid=None):
    return Invoice(
        id=id_, status=status, vendor_name=vendor, invoice_number=f"N{id_}",
        amount=Decimal(amount), currency=currency, requestor=requestor, company=company, gl=gl,
        cost_center=cc, date_received=TODAY - timedelta(days=back), date_recorded=recorded,
        payment_date=paid, created_at=NOW, updated_at=NOW,
        flags=tuple(Flag(id=n, code=c, raised_at=NOW, raised_by="x") for n, c in enumerate(flags)))


def rows(t):
    return t["rows"]


@pytest.mark.parametrize(("days", "label"), [(0, "0–30"), (30, "0–30"), (31, "31–60"),
                                             (60, "31–60"), (61, "61–90"), (90, "61–90"),
                                             (91, "90+"), (400, "90+")])
def test_register_bands(days, label):
    assert ms.band_label(days, ms.REGISTER_BANDS) == label


@pytest.mark.parametrize(("days", "label"), [(0, "0–9"), (9, "0–9"), (10, "10–19"), (19, "10–19"),
                                             (20, "20–29"), (29, "20–29"), (30, "30+"), (99, "30+")])
def test_reminder_bands(days, label):
    assert ms.band_label(days, ms.REMINDER_BANDS) == label


def test_aging_sums_each_currency_apart():
    invoices = [inv(1, back=5), inv(2, back=5, amount="0.10"), inv(3, back=5, amount="0.20"),
                inv(4, back=5, amount="50.00", currency="CAD"), inv(5, back=45),
                inv(6, back=200, status=Status.PAID), inv(7, back=95, status=Status.RECORDED)]
    reg, rem = ms.aging_tables(invoices, TODAY, {1, 2, 3, 5})
    by = {(r["band"], r["currency"]): r for r in rows(reg)}
    assert by[("0–30", "USD")]["amount"] == "100.30" and by[("0–30", "USD")]["invoices"] == 3
    assert by[("0–30", "CAD")]["amount"] == "50.00"
    assert by[("31–60", "USD")]["invoices"] == 1 and by[("90+", "USD")]["invoices"] == 1
    assert all(r["band"] != "90+" or r["currency"] == "USD" for r in rows(reg))
    # only invoices with a reminder due, in the reminder bands
    assert {(r["band"], r["invoices"]) for r in rows(rem)} == {("0–9", 3), ("30+", 1)}
    assert reg["chart"]["values"] == [4, 1, 0, 1]


def test_accrual_by_company_gl_cost_center_with_totals_per_currency():
    invoices = [inv(1, amount="10.10"), inv(2, amount="20.20"), inv(3, amount="5.00", currency="CAD"),
                inv(4, company="1320", gl="7000", cc="CC9", amount="1.00"),
                inv(5, status=Status.RECORDED), inv(6, status=Status.VOID),
                inv(7, status=Status.READY, amount="0.01")]
    t = ms.accrual_table(invoices)
    first = next(r for r in rows(t) if r["company"] == "1391" and r["currency"] == "USD")
    assert first["amount"] == "30.31" and first["invoices"] == 3  # 10.10 + 20.20 + 0.01
    totals = {r["currency"]: r for r in t["total"]["rows"]}
    assert totals["USD"]["amount"] == "31.31" and totals["CAD"]["amount"] == "5.00"
    assert totals["USD"]["invoices"] == 4  # recorded and void are not accruals


def test_days_to_record_and_pay_and_the_ones_needing_history():
    invoices = [
        inv(1, back=20, recorded=TODAY - timedelta(days=15), paid=TODAY - timedelta(days=5),
            status=Status.PAID),
        inv(2, back=10, recorded=TODAY - timedelta(days=4), status=Status.RECORDED),
        inv(3, back=30, recorded=TODAY - timedelta(days=1), status=Status.RECORDED),
        inv(4, back=300, recorded=TODAY - timedelta(days=200), status=Status.RECORDED),
        inv(5, back=9, recorded=TODAY - timedelta(days=1), status=Status.VOID),
    ]
    t = ms.days_table(invoices, TODAY - timedelta(days=29), TODAY)
    by = {r["stage"]: r for r in rows(t)}
    assert by["To PO Approval"]["note"] == ms.NEEDS_HISTORY and by["To GR"]["median"] is None
    rec = by["To Record"]
    assert rec["invoices"] == 3 and rec["median"] == "6" and rec["shortest"] == 5
    assert rec["longest"] == 29 and rec["average"] == "13.3"  # 5, 6, 29
    assert by["To Pay"]["invoices"] == 1 and by["To Pay"]["median"] == "15"


def test_open_tables_by_requestor_department_and_manager():
    people = {"sam": rs.Person("Sam", "s@x.invalid", "Boss", "Ops"),
              "alex": rs.Person("Alex", "a@x.invalid", "Boss", "Fin")}
    invoices = [inv(1, flags=[FlagCode.NO_PO]), inv(2, flags=[FlagCode.NO_PO, FlagCode.NO_GR]),
                inv(3, requestor="Alex", flags=[FlagCode.NO_GR]), inv(4, requestor="Alex"),
                inv(5, requestor="Stranger", flags=[FlagCode.NO_PO]),
                inv(6, status=Status.PAID, flags=[FlagCode.NO_PO])]
    req, rec, dept, mgr = ms.open_tables(invoices, people, rs.build_items(invoices, {}, [], TODAY))
    sam = next(r for r in rows(req) if r["requestor"] == "Sam")
    assert (sam["open"], sam["no_po"], sam["no_gr"], sam["flagged"]) == (2, 2, 1, 2)
    assert rows(req)[0]["requestor"] == "Sam"  # most without PO first
    assert next(r for r in rows(req) if r["requestor"] == "Stranger")["no_po"] == 1
    assert {r["department"] for r in rows(dept)} == {"Ops", "Fin", ms.NONE}
    boss = next(r for r in rows(mgr) if r["manager"] == "Boss")
    assert boss["open"] == 4 and boss["no_po"] == 2
    assert {r["receptor"] for r in rows(rec)} == {"Sam", "Alex"}


def test_receptor_table_uses_the_po_receptor():
    from ap.record import InvoiceLine

    base = inv(1, flags=[FlagCode.NO_GR])
    line = InvoiceLine(id=1, line_no=1, po="4500000001", amount=Decimal("100"))
    invoices = [base.model_copy(update={"lines": (line,)})]
    items = rs.build_items(invoices, {"4500000001": "Receiver"}, [], TODAY)
    _, rec, _, _ = ms.open_tables(invoices, {}, items)
    assert [r["receptor"] for r in rows(rec)] == ["Receiver"]


def test_vendors_and_months():
    invoices = [inv(1, back=2), inv(2, back=3, amount="9.99"), inv(3, back=4, vendor="Zed"),
                inv(4, back=2, currency="EUR"), inv(5, back=100), inv(6, back=2, status=Status.VOID)]
    v = ms.vendor_table(invoices, TODAY - timedelta(days=29), TODAY)
    acme = next(r for r in rows(v) if r["vendor"] == "Acme" and r["currency"] == "USD")
    assert acme["invoices"] == 2 and acme["amount"] == "109.99"
    assert rows(v)[0]["vendor"] == "Acme"
    assert sum(r["invoices"] for r in rows(v)) == 4  # the 100-day-old and the void are out
    m = ms.month_table(invoices, TODAY)
    assert m["chart"]["labels"][-1] == "2026-11" and len(m["chart"]["labels"]) == 12
    assert sum(r["invoices"] for r in rows(m)) == 5  # all but the void, whatever the range


def test_reminders_table_counts_sent_only_and_days_to_act():
    invoices = {1: inv(1, status=Status.READY), 2: inv(2)}
    sent = [rs.SentRecord("Sam", "1:0:missing_gr", 1, TODAY - timedelta(days=6), "sent"),
            rs.SentRecord("Sam", "2:0:missing_po", 2, TODAY - timedelta(days=3), "sent"),
            rs.SentRecord("Sam", "2:0:missing_po", 2, TODAY - timedelta(days=1), "drafted"),
            rs.SentRecord("Alex", "2:0:missing_po", 2, TODAY - timedelta(days=90), "sent")]
    t = ms.reminders_table(sent, invoices,
                           lambda i, after: TODAY - timedelta(days=2) if i == 1 else None,
                           TODAY - timedelta(days=29), TODAY)
    assert [r["person"] for r in rows(t)] == ["Sam"]
    sam = rows(t)[0]
    assert (sam["emails"], sam["lines"], sam["invoices"], sam["acted"], sam["median_days"]) == (
        2, 2, 2, 1, "4")


def test_date_range():
    assert ms.date_range(TODAY, "week") == (TODAY - timedelta(days=6), TODAY)
    assert ms.date_range(TODAY, "month")[0] == TODAY - timedelta(days=29)
    assert ms.date_range(TODAY, "quarter")[0] == TODAY - timedelta(days=89)
    d1, d2 = date(2026, 1, 1), date(2026, 2, 1)
    assert ms.date_range(TODAY, "custom", d1, d2) == (d1, d2)
    assert ms.date_range(TODAY, "custom", d2, d1)[1] == TODAY  # backwards: falls back to a month


def test_new_file_never_overwrites(tmp_path):
    one = ms.write_new_file(tmp_path / "m", "Metrics 2026-11-23", b"1")
    two = ms.write_new_file(tmp_path / "m", "Metrics 2026-11-23", b"2")
    assert one.read_bytes() == b"1" and two.name == "Metrics 2026-11-23 (2).xlsx"


# -- the bridge on the demo world ------------------------------------------------------------

@pytest.fixture
def world(tmp_path):
    w = demo.build(tmp_path, TODAY, now=lambda: NOW)
    yield w
    w.store.close()


@pytest.fixture
def api(world):
    return Api(demo=True, today=lambda: TODAY, demo_factory=lambda: world)


def test_overview_has_every_table(api, world):
    o = api.metrics_overview("month")
    ids = [t["id"] for t in o["tables"]]
    assert ids == ["by_requestor", "by_receptor", "by_department", "by_manager",
                   "aging_register", "aging_reminders", "days_to", "reminders_sent", "accrual",
                   "per_vendor", "per_month"]
    assert (o["start"], o["end"]) == ("2026-10-25", "2026-11-23")
    accrual = next(t for t in o["tables"] if t["id"] == "accrual")
    open_ = [i for i in world.store.list_invoices() if i.status in ms.NOT_RECORDED]
    for cur in {(i.currency or "USD") for i in open_}:
        want = sum((i.amount for i in open_ if (i.currency or "USD") == cur), Decimal("0"))
        got = next(r for r in accrual["total"]["rows"] if r["currency"] == cur)
        assert Decimal(got["amount"]) == want
    wk = api.metrics_overview("week")
    assert wk["start"] == "2026-11-17"
    assert api.metrics_overview("custom", "2026-11-01", "2026-11-10")["end"] == "2026-11-10"


def test_overview_errors():
    assert Api().metrics_overview("month")["error"]["code"] == "no_database"
    assert Api().metrics_export()["error"]["code"] == "no_database"
    api = Api()
    assert api.metrics_overview("decade")["error"]["code"] == "invalid_input"


def test_overview_bad_custom_range(api):
    assert api.metrics_overview("custom", None, None)["error"]["code"] == "invalid_input"
    assert api.metrics_overview("custom", "2026-11-10", "2026-11-01")["error"]["code"] == "invalid_input"
    assert api.metrics_overview("custom", "not a date", "2026-11-01")["error"]["code"] == "invalid_input"


def test_export_is_a_new_dated_workbook_each_time(api, world):
    a = api.metrics_export(None, "month")
    b = api.metrics_export(None, "month")
    assert a["name"] == "Metrics All Tables 2026-11-23.xlsx"
    assert b["name"] == "Metrics All Tables 2026-11-23 (2).xlsx"
    assert "/AP App/Metrics/" in "/" + a["file"]
    wb = openpyxl.load_workbook(world.config.sandbox_root / a["file"])
    assert len(wb.sheetnames) == 11 == a["tables"]
    sheet = wb.worksheets[8]  # the accrual table
    header = [c.value for c in sheet[4]]
    assert header[:3] == ["Company", "GL", "Cost Center"]
    amounts = [c.value for c in sheet["F"][4:] if c.value is not None]
    assert amounts and all(isinstance(x, (int, float)) for x in amounts)


def test_export_one_table_and_unknown_table(api, world):
    r = api.metrics_export("accrual", "month")
    assert r["tables"] == 1 and "Not Recorded" in r["name"]
    assert api.metrics_export("../etc", "month")["error"]["code"] == "not_found"
    assert api.metrics_export("accrual", "forever")["error"]["code"] == "invalid_input"


def test_no_amount_is_counted_but_noted():
    blank = inv(1).model_copy(update={"amount": None})
    t = ms.accrual_table([blank, inv(2, amount="5.00")])
    assert "1 without an amount" in t["note"]
    assert t["total"]["rows"][0]["invoices"] == 2 and t["total"]["rows"][0]["amount"] == "5.00"
    assert "without an amount" not in ms.accrual_table([inv(2)])["note"]


def test_receptor_table_matches_the_chase_list_lines():
    from ap.record import InvoiceLine

    flag = Flag(id=1, code=FlagCode.NO_GR, raised_at=NOW, raised_by="x",
                note="PO 4500000002 not received")
    lines = (InvoiceLine(id=1, line_no=1, po="4500000001", amount=Decimal("50")),
             InvoiceLine(id=2, line_no=2, po="4500000002", amount=Decimal("50")))
    base = inv(1).model_copy(update={"flags": (flag,), "lines": lines})
    items = rs.build_items([base], {"4500000001": "Done", "4500000002": "Owes"}, [], TODAY)
    _, rec, _, _ = ms.open_tables([base], {}, items)
    assert [r["receptor"] for r in rows(rec)] == ["Owes"]  # the received PO's receptor is not asked


@pytest.mark.parametrize("text", ["=1+1", "+SUM(A1)", "-2+3", "@cmd", "\tx", "\rx"])
def test_export_never_writes_a_formula(text, tmp_path):
    import io

    t = ms.table("x", "Test", [ms.col("name", "Name")], [{"name": text}], note=text)
    wb = openpyxl.load_workbook(io.BytesIO(ms.workbook_bytes([t], "Range", TODAY)))
    ws = wb.worksheets[0]
    for row in ws.iter_rows():
        for cell in row:
            assert cell.data_type != "f", cell.coordinate
    if text != "\rx":  # XML turns a lone CR into a line break on the way back
        assert any(c.value == text and c.data_type == "s" for r in ws.iter_rows() for c in r)
