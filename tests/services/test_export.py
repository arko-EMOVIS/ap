from __future__ import annotations

import io
from datetime import date, datetime

import openpyxl
import pytest

from ap.errors import APError
from ap.export import VIEWS, make_export
from ap.model import (
    Change,
    FileIssue,
    Mark,
    PurchaseOrder,
    PurchaseRequest,
    RunInfo,
    Share,
    SharedInvoice,
    ShareLine,
    Snapshot,
)

from .conftest import KEY, TODAY
from .test_metrics import inv

NOW = datetime(2026, 12, 22, 9, 5)
EVIL = "=HYPERLINK(\"http://x\",\"y\")"


@pytest.fixture
def snap() -> Snapshot:
    i = inv(
        77120, "waiting_gr", -1200.5, "CAD", vendor=EVIL, notes="-5+3\x07", requestor="@me",
        invoice_date=date(2026, 12, 1), days=20, waiting_on="+Elena",
    )  # fmt: skip
    change = dict(
        invoice_id=i.id, field="GR", column="O", row=5, now="No", to="Yes", title="t", why="w",
        next="n", sure=True, confidence="High",
    )  # fmt: skip
    po = PurchaseOrder(
        number="4599000001", company="1391", vendor="V", vendor_id="1", status="Approved",
        usable=True, currency="USD", text="", owner="Priya Nair", value=10, received=5,
        invoiced=1, open_gr=4, left=9, left_after=-3, lane="short",
    )  # fmt: skip
    pr = PurchaseRequest(
        number="2099000001", company="1391", vendor="V", status="Approved", approved=True,
        to_convert=True, currency="EUR", text="", owner="", value=7,
    )  # fmt: skip
    share = Share(
        key="k", person="Priya Nair", group="g", pos=["1", "2"], billed=9, existing_gr=4,
        to_post=5, room=1, grs=[], lines=[ShareLine(item="line", amount=9, page=2)],
    )  # fmt: skip
    from ap.metrics import make_metrics

    issue = FileIssue(
        key="f", invoice_id=i.id, kind="move", severity="high", title="Wrong Folder", found="a",
        correct="b", what_to_do="Move it",
    )  # fmt: skip
    paid = inv(1, "paid")
    return Snapshot(
        run=RunInfo(today=TODAY, refreshed_at=NOW),
        invoices=[i, paid],
        changes=[Change(key=KEY, **change), Change(key="b", **change)],
        pos=[po], prs=[pr], files=[issue],
        shared=[SharedInvoice(invoice_id=i.id, currency="USD", total=9, shares=[share])],
        metrics=make_metrics([i, paid], TODAY, [{"day": "2026-12-22", "open": 1}]),
        marks={KEY: Mark(status="wrong", note="=1+1", at=NOW)},
    )  # fmt: skip


def opened(data: bytes):
    return openpyxl.load_workbook(io.BytesIO(data))


@pytest.mark.parametrize("view", list(VIEWS))
def test_every_view(snap, view):
    name, data = make_export(snap, view, None, NOW)
    assert name.startswith("AP ") and name.endswith(" 2026-12-22 0905.xlsx")
    tables = set()
    for ws in opened(data):
        assert ws.freeze_panes == "A2" and len(ws.tables) == 1
        table = next(iter(ws.tables.values()))
        tables.add(table.displayName)
        assert table.ref.startswith("A1:") and table.tableStyleInfo.showRowStripes
        heads = [c.value for c in ws[1]]
        assert all(heads) and len(set(heads)) == len(heads)
        assert ws["A1"].fill.fgColor.rgb == "00000000" and ws["A1"].font.color.rgb == "00FFFFFF"
        for row in ws.iter_rows():
            assert all(c.data_type != "f" for c in row)
    assert len(tables) == len(opened(data).sheetnames)


def test_text_stays_text_and_numbers_are_numbers(snap):
    ws = opened(make_export(snap, "invoices", None, NOW)[1]).active
    assert ws.max_row == 2  # the paid one only when asked for
    row = {h.value: c for h, c in zip(ws[1], ws[2], strict=True)}
    assert row["Vendor"].value == EVIL and row["Vendor"].data_type == "s"
    assert row["Vendor"].quotePrefix and row["Notes"].value == "-5+3"
    assert row["Amount"].value == -1200.5 and row["Amount"].number_format.startswith('"CAD$"')
    assert row["Invoice Date"].value == datetime(2026, 12, 1) and row["Days"].value == 20
    assert row["Invoice Date"].number_format == "mm-dd-yy"


def test_ids_choose_and_order(snap):
    ws = opened(make_export(snap, "invoices", ["1|1", "77120|1", "gone|1"], NOW)[1]).active
    assert [ws.cell(r, 5).value for r in (2, 3)] == ["1", "77120"]
    ws = opened(make_export(snap, "today", [KEY], NOW)[1]).active
    assert ws.max_row == 2 and [c.value for c in ws[2]][-2:] == ["Wrong", "=1+1"]
    ws = opened(make_export(snap, "today", [], NOW)[1]).active
    assert ws.max_row == 1 and ws.tables  # nothing on the list: an empty table


def test_no_such_view(snap):
    with pytest.raises(APError):
        make_export(snap, "payroll", None, NOW)
