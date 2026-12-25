"""Accrual through the bridge on the made-up company: the month, choosing, the copy and Excel."""

from __future__ import annotations

import json
import shutil
from datetime import UTC, date, datetime

import openpyxl
import pytest

from ap import accrual_table
from ap.accrual_model import Accrual, AccrualCoding, AccrualLine, AccrualRow, CodingOption
from ap.app.bridge import Api
from ap.demo import build_world
from ap.export import build, make_export
from ap.model import Snapshot

from .conftest import tree

TODAY = date(2026, 12, 22)
M = "2026-12"


@pytest.fixture(scope="module")
def template(tmp_path_factory):
    out = tmp_path_factory.mktemp("accrual") / "home"
    build_world(out / "Made Up", TODAY)
    return out


@pytest.fixture
def api(template, tmp_path):
    home = tmp_path / "home"
    shutil.copytree(template, home)
    out = Api(home=home, local=tmp_path / "local", today=lambda: TODAY,
              now=lambda: datetime(2026, 12, 22, 9, 30, tzinfo=UTC))  # fmt: skip
    out.home = home
    yield out
    out._close()


@pytest.fixture
def ready(api):
    assert api.refresh() == {"started": True} and api._current().wait(90)
    return api


def failed(answer) -> str:
    assert set(answer) == {"error"}, answer
    return answer["error"]["code"]


def row(answer, number):
    (r,) = [r for r in answer["accrual"]["rows"] if r["number"] == number]
    return r


def test_before_the_first_refresh_it_is_not_ready(api):
    assert failed(api.accrual()) == "not_ready"


def test_nothing_is_worked_out_before_the_screen_is_opened(ready):
    ws = ready._current()
    assert ws.accruals.matched == 0
    got = ready.accrual()
    json.dumps(got, allow_nan=False)
    assert got["month"] == M and got["months"][0] == M and len(got["months"]) == 12
    assert ready.accrual("2026-11")["accrual"]["last_day"] == "2026-11-30"
    assert ws.accruals.matched == 1
    ready.refresh()
    ws.wait(90)
    ready.accrual()
    assert ws.accruals.matched == 2


def test_only_the_data_folder_is_written(ready):
    before = tree(ready.home)
    one = row(ready.accrual(), "HF34544")
    ready.choose_accrual(M, one["id"], {"on": False})
    ready.accrual_table(M)
    after = tree(ready.home)
    changed = {k for k in {*before, *after} if before.get(k) != after.get(k)}
    assert changed and all("AP Matching Data" in k for k in changed)


def test_choosing_gives_the_month_again_and_undo_takes_it_back(ready):
    first = ready.accrual()
    one = row(first, "HF34544")
    got = ready.choose_accrual(M, one["id"], {"on": False})
    assert row(got, "HF34544")["on"] is False and row(got, "HF34544")["chosen"]
    total = {(t["company"], t["currency"]): t["to_accrue"] for t in got["accrual"]["totals"]}
    was = {(t["company"], t["currency"]): t["to_accrue"] for t in first["accrual"]["totals"]}
    assert total["1280", "USD"] == round(was["1280", "USD"] - one["to_accrue"], 2)
    act = ready.activity()["acts"][0]
    assert act["id"] == got["act"] and act["kind"] == "accrual"
    assert "error" not in ready.undo_act(got["act"])
    assert ready.accrual()["accrual"] == first["accrual"]


def test_an_invoice_of_another_month_can_be_added(ready):
    snap = ready.snapshot()["snapshot"]
    here = {r["id"] for r in ready.accrual("2026-10")["accrual"]["rows"]}
    paid = next(i for i in snap["invoices"] if i["stage"] == "paid" and i["id"] not in here)
    got = ready.choose_accrual("2026-10", paid["id"], {"on": True})
    (added,) = [r for r in got["accrual"]["rows"] if r["id"] == paid["id"]]
    assert added["on"] and added["chosen"]


@pytest.mark.parametrize("month", ["2026-13", "x", 5, "2026-1", "../x"])
def test_a_wrong_month_is_refused(ready, month):
    assert failed(ready.accrual(month)) == "invalid_input"
    assert failed(ready.accrual_table(month)) == "invalid_input"
    assert failed(ready.choose_accrual(month, "x", {"on": True})) == "invalid_input"
    assert failed(ready.export_info("accrual", None, None, None, month)) == "invalid_input"


# -- the table -------------------------------------------------------------------------------------
def test_the_copy_and_the_excel_file_have_the_same_lines_to_the_cent(ready):
    cloud = row(ready.accrual(), "5990001234")
    assert len(cloud["lines"]) == 5
    got = ready.accrual_table(M)
    lines = [x.split("\t") for x in got["text"].split("\r\n")]
    assert lines[0] == accrual_table.HEADS and all(len(x) == 14 for x in lines)
    assert got["lines"] == len(lines) - 1 and got["html"].count("<tr>") == len(lines)
    info = ready.export_info("accrual", None, None, None, M)
    assert info["name"] == "Accrual December 2026.xlsx" and info["noun"] == "invoices"
    assert info["note"] == f"{got['uncoded']} lines have no coding."
    ready.export_excel("accrual", None, None, None, M)
    (path,) = ready.home.rglob("Accrual December 2026.xlsx")
    wb = openpyxl.load_workbook(path)
    assert wb.sheetnames == ["Accrual"]
    cells = [[c.value for c in r] for r in wb["Accrual"].iter_rows()]
    head = next(n for n, r in enumerate(cells) if r[0] == "Company")
    body = [r for r in cells[head + 1 :] if r[0]]
    assert len(body) == got["lines"]
    at, amount = accrual_table.HEADS.index("To Accrue"), accrual_table.HEADS.index("Amount")
    for sheet, copied in zip(body, lines[1:], strict=True):
        assert f"{sheet[at]:.2f}" == copied[at]
        assert (f"{sheet[amount]:.2f}" if sheet[amount] is not None else "") == copied[amount]
    totals = {}
    for r in body:
        totals[r[0], r[5]] = round(totals.get((r[0], r[5]), 0) + r[at], 2)
    want = ready.accrual()["accrual"]["totals"]
    assert totals == {(t["company"], t["currency"]): t["to_accrue"] for t in want}
    mine = [r for r in body if r[3] == "5990001234"]
    assert len(mine) == 4  # one part has its GR already
    assert [r[amount] for r in mine] == [cloud["amount"], None, None, None]
    assert round(sum(r[at] for r in mine), 2) == cloud["to_accrue"]


def odd() -> Accrual:
    code = AccrualCoding(gl="0012", wbs="-1")
    line = AccrualLine(
        key="invoice", billed=5, amount=5, match="Matched", reason="x", coding=code, source="po",
        options=[CodingOption(coding=code, source="po", ref="4599", match="Matched", reason="x")],
    )  # fmt: skip
    bad = AccrualRow(
        id="a", company="1391", vendor="=HYPERLINK(\"x\")", vendor_id="+1", number="10-2026",
        description="a\tb\r\nc <b>&", prpo="@x", currency="USD", amount=5, to_accrue=5, on=True,
        match="Matched", lines=[line], invoice_date=date(2026, 12, 3),
    )  # fmt: skip
    off = bad.model_copy(update={"id": "b", "on": False})
    return Accrual(month=M, last_day=date(2026, 12, 31), rows=[bad, off])


def test_text_from_a_file_is_never_a_formula(ready, tmp_path):
    rows = accrual_table.table(odd())
    assert len(rows) == 1
    cells = accrual_table.as_text(rows).split("\r\n")[1].split("\t")
    assert cells == ["1391", "'+1", '"\'=HYPERLINK(""x"")"', "10-2026", "12/03/2026", "USD", "5.00",
                     "5.00", "a b c <b>&", "'@x", "0012", "'-1", "Matched", "PO 4599"]  # fmt: skip
    page = accrual_table.as_html(rows)
    assert "<b>" not in page and "a b c &lt;b&gt;&amp;" in page
    assert page.count("mso-number-format:'\\@'\">=HYPERLINK") == 1
    snap = Snapshot.model_validate(ready.snapshot()["snapshot"])
    made = make_export(snap, "accrual", None, odd())
    path = tmp_path / "x.xlsx"
    path.write_bytes(build(made.sheets))
    kinds = {c.data_type for r in openpyxl.load_workbook(path).active.iter_rows() for c in r}
    assert "f" not in kinds


def test_all_screens_have_the_accrual_as_the_last_sheet(ready):
    ready.export_excel("all", None, None, None, M)
    (path,) = ready.home.rglob("AP Review.xlsx")
    assert openpyxl.load_workbook(path, read_only=True).sheetnames[-1] == "Accrual"
