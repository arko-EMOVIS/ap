"""Editing on the invoice page, lines and Void (AP_Design.md §5.4). Made-up data only."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from ap.app import edit_service as svc
from ap.app.bridge import Api
from ap.config import Config, Paths, StoreSettings, User
from ap.io.store_sqlite import SQLiteStore
from ap.record import LineFields, NewInvoice, Status

TODAY = date(2026, 11, 23)
CODES = ["1279", "1280", "1320", "1391"]
D = Decimal


def L(amount: str | None, po: str = "4500000001") -> LineFields:
    return LineFields(po=po, amount=None if amount is None else D(amount))


# -- the split arithmetic (tests first) ---------------------------------------------------------

def raw(*amounts: str | None) -> list[dict]:
    return [{"po": f"45000000{i}", "amount": a} for i, a in enumerate(amounts, 1)]


def test_split_adding_up_exactly_is_accepted():
    lines = svc.parse_lines(raw("100.10", "200.20", "0.70"), D("301.00"))
    assert [ln.amount for ln in lines] == [D("100.10"), D("200.20"), D("0.70")]


def test_split_off_by_one_cent_is_refused():
    with pytest.raises(svc.EditProblem, match="add up to 301.00, but the invoice is 301.01"):
        svc.parse_lines(raw("100.10", "200.90"), D("301.01"))


def test_floating_point_trap_is_exact():
    # 0.1 + 0.2 is not 0.3 in floats; in Decimal it is
    assert len(svc.parse_lines(raw("0.10", "0.20"), D("0.30"))) == 2


def test_all_blank_amounts_means_not_split_yet():
    assert all(ln.amount is None for ln in svc.parse_lines(raw(None, ""), D("50.00")))
    assert svc.parse_lines(raw(None), None)  # and no invoice amount is needed


def test_mixed_blank_and_filled_is_refused():
    with pytest.raises(svc.EditProblem, match="every line or leave them all blank"):
        svc.parse_lines(raw("10.00", None), D("10.00"))


def test_amounts_need_an_invoice_amount():
    with pytest.raises(svc.EditProblem, match="Set the invoice amount first"):
        svc.parse_lines(raw("10.00"), None)


def test_credit_memo_lines_add_up_negative():
    assert svc.parse_lines(raw("-300.00", "-112.50"), D("-412.50"))
    with pytest.raises(svc.EditProblem):
        svc.parse_lines(raw("300.00", "112.50"), D("-412.50"))


def test_credit_memo_with_a_mixed_sign_split():
    assert svc.parse_lines(raw("-500.00", "87.50"), D("-412.50"))


def test_cad_invoice_splits_the_same_way(tmp_path):
    store, api = _world(tmp_path, currency="CAD", amount="1050.00", company="1320")
    inv = store.list_invoices()[0]
    res = api.edit_lines(inv.id, raw("500.00", "550.00"))
    assert "error" not in res
    bad = api.edit_lines(inv.id, raw("500.00", "549.99"))
    assert bad["error"]["code"] == "invalid_input"
    assert [ln.amount for ln in store.get_invoice(inv.id).lines] == [D("500.00"), D("550.00")]


def test_a_blank_line_and_bad_amounts_are_refused():
    with pytest.raises(svc.EditProblem, match="Line 1 is empty"):
        svc.parse_lines([{}], D("1.00"))
    for bad in ("abc", "1.234", "1e3", "NaN", "--1"):
        with pytest.raises(svc.EditProblem):
            svc.parse_lines(raw(bad), D("1.00"))


def test_money_parsing():
    assert svc.parse_money("$1,234.5") == D("1234.50")
    assert svc.parse_money("(12.00)") == D("-12.00")
    assert svc.parse_money("  ") is None
    for bad in ("1.005", "12abc", "1,2,3.x", 1.5, True):
        with pytest.raises(svc.EditProblem):
            svc.parse_money(bad)


# -- the bridge, on a small world ---------------------------------------------------------------

def _world(tmp_path: Path, *, currency="USD", amount="300.00", company="1391",
           status=Status.PENDING):
    root = tmp_path / "sandbox"
    (root / "auto").mkdir(parents=True)
    config = Config(
        paths=Paths(sandbox_root=root, automation=Path("auto"), tracker=Path("t.xlsx")),
        store=StoreSettings(database=tmp_path / "data" / "AP.sqlite"),
        user=User(name="Pat Example"),
    )
    store = SQLiteStore.open(config.database_path)
    store.add_invoice(NewInvoice(
        company=company, vendor_name="Made Up Cloud", invoice_number="1", currency=currency,
        amount=D(amount), pr_po="4500000001", sap_doc="5500000001" if status != Status.PENDING
        else None, status=status, lines=(L(amount),)), by="AP")
    return store, Api(config=config, store=store, today=lambda: TODAY)


@pytest.fixture
def world(tmp_path):
    store, api = _world(tmp_path)
    yield store, api, store.list_invoices()[0].id
    store.close()


def test_edit_fields_writes_history_per_field(world):
    store, api, iid = world
    api.edit_lines(iid, [])  # no split, so the amount may change freely
    res = api.edit_invoice(iid, {"vendor_name": " New Name ", "amount": "1,000.50",
                                 "invoice_date": "2026-11-01", "company": "1320",
                                 "currency": "cad", "follow_up_attempts": "3"})
    assert "error" not in res
    inv = store.get_invoice(iid)
    assert (inv.vendor_name, inv.amount, inv.invoice_date) == (
        "New Name", D("1000.50"), date(2026, 11, 1))
    assert (inv.company, inv.currency, inv.follow_up_attempts) == ("1320", "CAD", 3)
    edits = [h for h in res["history"] if h["action"] == "edited"]
    assert {h["field"] for h in edits} == {"vendor_name", "amount", "invoice_date", "company",
                                           "currency", "follow_up_attempts"}
    assert res["invoice"]["amount"] == "1000.50"
    assert all(h["by"] == "Pat Example" for h in edits)


def test_unchanged_value_writes_no_history(world):
    store, api, iid = world
    before = len(store.history(iid))
    api.edit_invoice(iid, {"vendor_name": "Made Up Cloud"})
    assert len(store.history(iid)) == before


def test_undo_is_another_change_back_in_the_history(world):
    store, api, iid = world
    api.edit_invoice(iid, {"description": "One"})
    api.edit_invoice(iid, {"description": None})
    assert store.get_invoice(iid).description is None
    assert len([h for h in store.history(iid) if h.field == "description"]) == 2


@pytest.mark.parametrize("changes", [
    {"amount": "12.345"}, {"amount": "abc"}, {"invoice_date": "11/01/2026"},
    {"invoice_date": "2026-02-30"}, {"company": "9999"}, {"currency": "DOLLARS"},
    {"follow_up_attempts": "-1"}, {"follow_up_attempts": "x"}, {"vendor_name": "x" * 201},
    {"status": "Ready to Record"}, {"sap_doc": "5500000009"}, {"sap_payment": "1"},
    {"recorder": "x"}, {"date_recorded": "2026-11-01"}, {"paid_by": "x"},
    {"payment_date": "2026-11-01"}, {"gr": "Yes"}, {"unread_cells": {}}, {"nonsense": "x"},
    {"vendor_name": "Fine", "amount": "bad"},  # one bad value: nothing at all is saved
    {}, None, "text",
])
def test_bad_input_changes_nothing(world, changes):
    store, api, iid = world
    before_inv, before_hist = store.get_invoice(iid), store.history(iid)
    res = api.edit_invoice(iid, changes)
    assert "error" in res
    assert store.get_invoice(iid) == before_inv
    assert store.history(iid) == before_hist


def test_read_only_field_error_says_where_it_is_set(world):
    _, api, iid = world
    assert "Record in SAP" in api.edit_invoice(iid, {"sap_doc": "5"})["error"]["message"]
    assert "Payments" in api.edit_invoice(iid, {"payment_date": "2026-11-01"})["error"]["message"]


def test_bad_ids_and_no_database(world, tmp_path):
    _, api, iid = world
    assert api.edit_invoice(0, {"notes": "x"})["error"]["code"] == "invalid_input"
    assert api.edit_invoice("1", {"notes": "x"})["error"]["code"] == "invalid_input"
    assert api.edit_invoice(999, {"notes": "x"})["error"]["code"] == "not_found"
    assert api.edit_lines(999, [])["error"]["code"] == "not_found"
    assert api.void_invoice(999, "r")["error"]["code"] == "not_found"
    empty = Api()
    for call in (lambda: empty.edit_invoice(1, {"notes": "x"}), lambda: empty.edit_lines(1, []),
                 lambda: empty.void_invoice(1, "r"), lambda: empty.undo_void(1)):
        assert call()["error"]["code"] == "no_database"


def test_edit_info(world):
    _, api, _ = world
    info = api.edit_info()
    assert "vendor_name" in info["editable"] and "sap_doc" not in info["editable"]
    assert [c["code"] for c in info["companies"]] == CODES
    assert "sap_doc" in info["read_only"]


def test_edit_lines_replaces_and_keeps_the_old_ones(world):
    store, api, iid = world
    res = api.edit_lines(iid, [{"po": "4500000001", "amount": "100.00", "requestor": "Sam Sample"},
                               {"po": "4500000002", "amount": "200.00"}])
    assert "error" not in res
    assert [ln["po"] for ln in res["invoice"]["lines"]] == ["4500000001", "4500000002"]
    assert [h["action"] for h in res["history"]][-1] == "lines"
    old = store._conn.execute(  # the replaced line is kept, marked superseded
        "SELECT COUNT(*) FROM invoice_lines WHERE superseded_at IS NOT NULL").fetchone()[0]
    assert old == 1


def test_edit_lines_refused_changes_nothing(world):
    store, api, iid = world
    before, hist = store.get_invoice(iid), store.history(iid)
    assert "error" in api.edit_lines(iid, raw("100.00", "100.00"))
    assert "error" in api.edit_lines(iid, "nope")
    assert "error" in api.edit_lines(iid, [{"po": 5}])
    assert "error" in api.edit_lines(iid, [{"po": "x", "minor_pr": "yes"}])
    assert store.get_invoice(iid) == before and store.history(iid) == hist


def test_removing_a_line_and_all_lines(world):
    store, api, iid = world
    api.edit_lines(iid, raw("100.00", "200.00"))
    api.edit_lines(iid, raw("300.00"))
    assert len(store.get_invoice(iid).lines) == 1
    assert "error" not in api.edit_lines(iid, [])
    assert store.get_invoice(iid).lines == ()


def test_amount_change_that_breaks_a_split_is_refused(world):
    store, api, iid = world  # one line of 300.00 matching the invoice
    before, hist = store.get_invoice(iid), store.history(iid)
    res = api.edit_invoice(iid, {"amount": "999.00"})
    assert res["error"]["code"] == "invalid_input"
    assert "Fix the lines first" in res["error"]["message"]
    assert store.get_invoice(iid) == before and store.history(iid) == hist
    same = api.edit_invoice(iid, {"amount": "300.00", "notes": "same amount is fine"})
    assert "error" not in same
    assert "error" in api.edit_invoice(iid, {"amount": ""})  # cleared under filled lines


def test_amount_change_is_fine_when_lines_are_blank_or_absent(world):
    store, api, iid = world
    api.edit_lines(iid, [{"po": "4500000001"}])
    assert "error" not in api.edit_invoice(iid, {"amount": "999.00"})
    api.edit_lines(iid, [])
    assert "error" not in api.edit_invoice(iid, {"amount": "5.00"})


def test_money_commas_brackets_and_negative_zero():
    assert svc.parse_money("1,234,567.50") == D("1234567.50")
    for bad in ("12,50", "1,23,456", ",100", "1,2345", "12,", "1,000,.5"):
        with pytest.raises(svc.EditProblem):
            svc.parse_money(bad)
    for bad in ("(-12.00)", "(12.00", "12.00)", "-(12)"):
        with pytest.raises(svc.EditProblem):
            svc.parse_money(bad)
    for zero in ("-0", "-0.00", "(0.00)"):
        out = svc.parse_money(zero)
        assert out == D("0.00") and str(out) == "0.00"


def test_editing_a_field_drops_its_unreadable_text(tmp_path):
    store, api = _world(tmp_path)
    iid = store.list_invoices()[0].id
    store.update_invoice(iid, {"unread_cells": {"Tax": "twelve", "GST": "n/a"}}, by="AP")
    res = api.edit_invoice(iid, {"tax": "12.00"})
    assert "error" not in res
    assert store.get_invoice(iid).unread_cells == {"GST": "n/a"}
    assert store.get_invoice(iid).tax == D("12.00")


# -- void ---------------------------------------------------------------------------------------

def test_void_needs_a_reason_and_undo_puts_the_status_back(world):
    store, api, iid = world
    assert api.void_invoice(iid, "  ")["error"]["code"] == "invalid_input"
    assert api.void_invoice(iid, None)["error"]["code"] == "invalid_input"
    assert api.void_invoice(iid, "x" * 501)["error"]["code"] == "invalid_input"
    assert store.get_invoice(iid).status == Status.PENDING
    res = api.void_invoice(iid, "Duplicate of invoice 2")
    assert res["invoice"]["status"] == "Void" and res["undo_status"] == "Pending"
    last = res["history"][-1]
    assert (last["action"], last["old"], last["new"], last["note"]) == (
        "status", "Pending", "Void", "Duplicate of invoice 2")
    assert api.void_invoice(iid, "again")["error"]["code"] == "refused"
    back = api.undo_void(iid)
    assert back["invoice"]["status"] == "Pending"
    assert back["history"][-1]["new"] == "Pending"  # an entry, nothing rewritten
    assert "SAP Data load" in back["history"][-1]["note"]
    assert api.undo_void(iid)["error"]["code"] == "refused"  # not void any more


def test_undo_void_never_restores_ready_by_hand(tmp_path):
    store, api = _world(tmp_path)
    iid = store.list_invoices()[0].id
    store.set_status(iid, Status.READY, by="AP")
    res = api.void_invoice(iid, "r")
    assert res["undo_status"] == "Pending"  # what Undo will put back
    back = api.undo_void(iid)
    assert back["invoice"]["status"] == "Pending"
    last = back["history"][-1]
    assert last["note"].startswith("Status put back after Void; flags and GR are worked out again")


@pytest.mark.parametrize("status", [Status.RECORDED, Status.PAID])
def test_void_of_recorded_or_paid_needs_the_extra_confirmation(tmp_path, status):
    store, api = _world(tmp_path, status=status)
    iid = store.list_invoices()[0].id
    res = api.void_invoice(iid, "Posted twice by mistake")
    assert res["error"]["code"] == "needs_confirmation"
    assert "in SAP" in res["error"]["message"]
    assert store.get_invoice(iid).status == status
    assert api.void_invoice(iid, "r", "yes")["error"]["code"] == "invalid_input"
    ok = api.void_invoice(iid, "Posted twice by mistake", True)
    assert ok["invoice"]["status"] == "Void" and ok["undo_status"] == status.value
    assert api.undo_void(iid)["invoice"]["status"] == status.value


def test_status_is_never_a_free_choice(world):
    _, api, iid = world
    assert "error" in api.edit_invoice(iid, {"status": "Void"})


# -- the demo world -----------------------------------------------------------------------------

def test_demo_world_edit_flow(tmp_path):
    from ap.app import demo

    w = demo.build(tmp_path, TODAY)
    try:
        api = Api(demo=True, today=lambda: TODAY, demo_factory=lambda: w)
        credit = next(i for i in w.store.list_invoices() if i.amount and i.amount < 0)
        res = api.edit_lines(credit.id, [{"po": "4500000009", "amount": str(credit.amount)}])
        assert "error" not in res
        split = next(i for i in w.store.list_invoices() if len(i.lines) == 2)
        before = [ln.amount for ln in split.lines]
        assert sum(before, D("0")) == split.amount
        assert "error" in api.edit_lines(split.id, [
            {"po": "a", "amount": "1.00"}, {"po": "b", "amount": "1.00"}])
        voided = [i for i in w.store.list_invoices() if i.status == Status.VOID]
        assert api.void_invoice(voided[0].id, "r")["error"]["code"] == "refused"
        info = api.edit_info()
        assert len(info["companies"]) == 4
    finally:
        w.store.close()
