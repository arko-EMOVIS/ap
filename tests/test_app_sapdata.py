"""SAP Data, the flags applied to the record, Match and the Overview (AP_Design.md §5.1, §5.9,
§6.3), through the bridge on the made-up demo world. Everything is written under tmp_path."""

from __future__ import annotations

import os
import shutil
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from ap.app import sapdata_service as service
from ap.app.bridge import Api
from ap.app.demo import build
from ap.flags import COMPUTED
from ap.io.store import PROGRAM
from ap.record import FlagCode, Status

TODAY = date(2026, 11, 23)
CLOSED = (Status.RECORDED, Status.PAID, Status.VOID)


def _now() -> datetime:
    return datetime(2026, 11, 23, 12, 0, tzinfo=UTC)


def _api(world, today=TODAY):
    return Api(demo=True, today=lambda: today, demo_factory=lambda: world)


@pytest.fixture(scope="module")
def shared(tmp_path_factory):
    """One demo world, loaded once, for the tests that only read."""
    w = build(tmp_path_factory.mktemp("sapdata"), TODAY, now=_now)
    before = _api(w).sapdata_state()
    loaded = _api(w).sapdata_load()
    yield w, before, loaded
    w.store.close()


@pytest.fixture
def world(tmp_path):
    w = build(tmp_path / "demo", TODAY, now=_now)
    yield w
    w.store.close()


def _snapshot(store):
    return {i.id: (i.status, sorted((f.code.value, f.note, f.manual) for f in i.flags),
                   i.lines, i.pr_po) for i in store.list_invoices()}


def _is_error(result, code):
    assert "error" in result, result
    assert result["error"]["code"] == code, result
    assert result["error"]["message"].endswith(".")


# -- no database, no config ------------------------------------------------------------------

@pytest.mark.parametrize("method,args", [
    ("sapdata_load", ()), ("sapdata_overview", ()), ("sapdata_match", (1,)),
    ("sapdata_use_lines", (1, [{"po": "4500000001"}])),
])
def test_no_database(method, args):
    _is_error(getattr(Api(), method)(*args), "no_database")


def test_state_without_a_config_says_so():
    _is_error(Api().sapdata_state(), "no_folder")


# -- the screen's state ------------------------------------------------------------------------

def test_state_before_loading_today(shared):
    _world, before, _loaded = shared
    files = {f["kind"]: f for f in before["folder"]["files"]}
    for kind in ("po_list", "material_documents", "requisitions", "minor_purchasing"):
        assert files[kind]["age_word"] == "Today" and files[kind]["state"] == "Not Loaded"
        assert files[kind]["name"].endswith("11-23-2026.xlsx")
    items = [f["name"] for f in before["folder"]["files"] if f["kind"] == "vendor_items"]
    assert "1391 Vendor Items 11-23-2026.xlsx" in items
    assert all(n.endswith("Vendor Items 11-23-2026.xlsx") for n in items)
    assert files["vendor_list"]["state"] == "Not Used"
    assert before["folder"]["can_load"] is True
    assert before["last_load"]["as_of"] == "2026-11-22"  # the demo's first load: yesterday's
    assert "sha256" not in str(before)  # kept in the record, not sent to the page


def test_state_after_loading(shared):
    w, _before, _loaded = shared
    state = _api(w).sapdata_state()
    req = [f for f in state["folder"]["files"] if f["required"]]
    assert all(f["state"] == "Loaded" and f["rows"] is not None for f in req)
    assert state["last_load"]["as_of"] == TODAY.isoformat()
    assert [ld["as_of"] for ld in state["loads"]] == ["2026-11-23", "2026-11-22"]


# -- loading -----------------------------------------------------------------------------------

def test_load_changes_flags_and_status_and_records_it(shared):
    w, _before, loaded = shared
    assert loaded["ok"] is True
    load = loaded["load"]
    assert load["totals"]["became_ready"] >= 2 and load["totals"]["back_to_pending"] >= 2
    assert load["pr_to_po"] and load["posted"]
    back = {x["id"]: x["reason"] for x in load["back_to_pending"]}
    assert any("more than the tolerance" in r for r in back.values())  # just outside
    assert any("beyond what was delivered" in r for r in back.values())  # over-invoiced
    rec = w.store.records("sapdata", "load", key="exports")[-1]
    assert rec.by == w.user
    for f in rec.data["files"]:
        if f["kind"] != "vendor_items":
            assert len(f["sha256"]) == 64 and f["size"] > 0 and f["date"] == TODAY.isoformat()
    for item in load["became_ready"]:
        inv = w.store.get_invoice(item["id"])
        assert inv.status == Status.READY
        assert any(h.action.value == "status" and h.by == PROGRAM for h in w.store.history(inv.id))


def test_after_load_every_flag_shows_and_ready_has_none(shared):
    w, _b, _l = shared
    seen = set()
    for inv in w.store.list_invoices():
        seen |= {f.code for f in inv.flags if inv.status == Status.PENDING}
        if inv.status == Status.READY:
            assert not [f for f in inv.flags if f.code in COMPUTED]
    assert COMPUTED <= seen, COMPUTED - seen


def test_load_never_touches_recorded_paid_or_void(world):
    before = {k: v for k, v in _snapshot(world.store).items()
              if world.store.get_invoice(k).status in CLOSED}
    assert _api(world).sapdata_load()["ok"]
    after = _snapshot(world.store)
    assert {k: after[k] for k in before} == before


def test_load_twice_changes_nothing_the_second_time(world):
    api = _api(world)
    assert api.sapdata_load()["ok"]
    snap = _snapshot(world.store)
    second = api.sapdata_load()["load"]
    assert _snapshot(world.store) == snap
    t = second["totals"]
    assert t["became_ready"] == t["back_to_pending"] == t["raised"] == t["cleared"] == 0


def test_manual_flags_are_kept(world):
    inv = next(i for i in world.store.list_invoices() if i.status == Status.READY)
    from ap.record import FlagFields

    world.store.set_flags(inv.id, [FlagFields(code=FlagCode.MANUAL, note="Call the vendor",
                                              manual=True)], by="Pat Example")
    assert _api(world).sapdata_load()["ok"]
    after = world.store.get_invoice(inv.id)
    assert after.status == Status.PENDING  # a person's flag blocks Ready
    assert any(f.manual and f.note == "Call the vendor" for f in after.flags)


def test_load_refused_when_the_exports_are_not_today(world):
    snap = _snapshot(world.store)
    records = len(world.store.records("sapdata", "load", latest_only=False))
    _is_error(_api(world, TODAY + timedelta(days=1)).sapdata_load(), "stale")
    assert _snapshot(world.store) == snap
    assert len(world.store.records("sapdata", "load", latest_only=False)) == records


def test_load_refused_when_a_file_is_missing(world, tmp_path):
    folder = tmp_path / "Exports & Co"
    folder.mkdir()
    for p in world.config.sap_exports_dir.glob("*11-23-2026.xlsx"):
        if "Minor" not in p.name:
            shutil.copy2(p, folder / p.name)
    snap = _snapshot(world.store)
    with pytest.raises(service.SapDataProblem) as exc:
        service.load(folder, world.store, TODAY, "Pat")
    assert exc.value.code == "missing_files" and "Minor Purchasing" in str(exc.value)
    assert _snapshot(world.store) == snap


def test_load_refused_when_a_file_cannot_be_read(world, tmp_path):
    folder = tmp_path / "exports"
    folder.mkdir()
    for p in world.config.sap_exports_dir.glob("*11-23-2026.xlsx"):
        shutil.copy2(p, folder / p.name)
    bad = folder / "Purchase Order list 11-23-2026 (2).xlsx"
    bad.write_bytes(b"not a workbook")
    good = next(folder.glob("Purchase Order list 11-23-2026.xlsx")).stat().st_mtime
    os.utime(bad, (good + 60, good + 60))  # newer than the good one: it is the one read
    snap = _snapshot(world.store)
    with pytest.raises(service.SapDataProblem) as exc:
        service.load(folder, world.store, TODAY, "Pat")
    assert exc.value.code == "unusable" and "could not be read" in str(exc.value)
    assert _snapshot(world.store) == snap


def test_load_refused_without_the_folder(world, tmp_path):
    with pytest.raises(service.SapDataProblem) as exc:
        service.load(tmp_path / "nowhere", world.store, TODAY, "Pat")
    assert exc.value.code == "no_folder"


def test_load_reads_files_without_changing_them(world):
    folder = world.config.sap_exports_dir
    before = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in folder.iterdir()}
    assert _api(world).sapdata_load()["ok"]
    assert {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in folder.iterdir()} == before


# -- Overview ----------------------------------------------------------------------------------

def test_overview(shared):
    w, _b, _l = shared
    ov = _api(w).sapdata_overview()
    total = sum(ov["by_status"].values())
    assert total == len(w.store.list_invoices())
    assert ov["stats"]["open"] == sum(ov["by_status"][s] for s in
                                      ("Pending", "Ready to Record", "Recorded"))
    assert sum(b["count"] for b in ov["aging"]) == ov["stats"]["open"]
    assert [b["band"] for b in ov["aging"]] == ["0–30", "31–60", "61–90", "90+"]
    assert {f["label"] for f in ov["flags"]} >= {"No PO", "No GR", "Vendor Not Set Up"}
    usd = next(t for t in ov["stats"]["not_recorded"] if t["currency"] == "USD")
    assert Decimal(usd["amount"]) > 0  # exact text, never a float
    assert ov["exports"]["as_of"] == TODAY.isoformat() and not ov["exports"]["stale"]
    assert ov["oldest"] and ov["oldest"][0]["age_days"] >= ov["oldest"][-1]["age_days"]


def test_overview_says_when_exports_are_old(world):
    ov = _api(world).sapdata_overview()  # only yesterday's load
    assert ov["exports"]["stale"] is True
    assert any(a["kind"] == "exports" for a in ov["attention"])


# -- Match -------------------------------------------------------------------------------------

@pytest.mark.parametrize("bad", [None, 0, -1, "3", 2.5, True])
def test_match_rejects_bad_ids(shared, bad):
    _is_error(_api(shared[0]).sapdata_match(bad), "invalid_input")


def test_match_unknown_invoice(shared):
    _is_error(_api(shared[0]).sapdata_match(99999), "not_found")


def test_match_just_outside_the_tolerance(shared):
    m = _api(shared[0]).sapdata_match(22)
    assert m["invoice"]["id"] == 22 and m["exports"]["fresh"]
    named = [b for b in m["pos"] if b["named"]]
    assert len(named) == 1 and named[0]["lines"]
    part = m["gr_check"]["parts"][0]
    assert part["call"] == "Partial" and "more than the tolerance" in part["words"]
    assert m["gr_check"]["ready"] is False and m["receipts"]


def test_match_just_inside_the_tolerance(shared):
    m = _api(shared[0]).sapdata_match(21)
    part = m["gr_check"]["parts"][0]
    assert m["gr_check"]["ready"] and part["call"] == "Yes"
    assert part["within_tolerance"] and "within the tolerance" in part["words"]
    assert Decimal(part["variance"]) < 0


def test_match_two_pos_and_a_pr(shared):
    m = _api(shared[0]).sapdata_match(2)
    assert len([b for b in m["pos"] if b["named"]]) == 2
    m = _api(shared[0]).sapdata_match(10)
    assert m["prs"] and m["prs"][0]["pos"]


def test_match_before_any_load_says_so(tmp_path):
    from ap.io.store_sqlite import SQLiteStore

    store = SQLiteStore.open(tmp_path / "x.sqlite")
    from ap.record import NewInvoice

    inv = store.add_invoice(NewInvoice(company="1391", amount=Decimal("1.00")), by="t")
    m = service.match_view(tmp_path, store, TODAY, inv.id)
    assert m["exports"] is None and "No SAP exports" in m["message"]
    store.close()


def test_match_when_a_loaded_file_has_changed(world, tmp_path):
    folder = tmp_path / "exports"
    folder.mkdir()
    for p in world.config.sap_exports_dir.glob("*11-23-2026.xlsx"):
        shutil.copy2(p, folder / p.name)
    service.load(folder, world.store, TODAY, "Pat")
    assert service.match_view(folder, world.store, TODAY, 22)["exports"] is not None
    po = next(folder.glob("Purchase Order list*"))
    with po.open("ab") as fh:  # a test file in tmp_path, never a real one
        fh.write(b" ")
    m = service.match_view(folder, world.store, TODAY, 22)
    assert m["exports"] is None and "has changed" in m["message"]


# -- Use These Lines ---------------------------------------------------------------------------

@pytest.mark.parametrize("lines,code", [
    (None, "invalid_input"), ([], "invalid_input"), ("4500000001", "invalid_input"),
    ([{"po": "12"}], "invalid_input"),
    ([{"po": "4500000001"}, {"po": "4500000001"}], "invalid_input"),
    ([{"po": "4500000001"}, {"po": "4500000002"}], "invalid_input"),
    ([{"po": "4500000001", "amount": "1.005"}], "invalid_input"),
    ([{"po": "4500000001", "amount": "abc"}], "invalid_input"),
])
def test_use_lines_rejects_bad_input(shared, lines, code):
    _is_error(_api(shared[0]).sapdata_use_lines(1, lines), code)


def test_use_lines_on_a_recorded_invoice_is_refused(shared):
    w = shared[0]
    rec = next(i for i in w.store.list_invoices() if i.status == Status.RECORDED)
    snap = _snapshot(w.store)[rec.id]
    _is_error(_api(w).sapdata_use_lines(rec.id, [{"po": "4500000001"}]), "refused")
    assert _snapshot(w.store)[rec.id] == snap


def test_use_lines_sets_the_lines_and_the_calculation_decides(world):
    api = _api(world)
    assert api.sapdata_load()["ok"]
    m = api.sapdata_match(1)
    assert m["invoice"]["flags"][0]["code"] == "no_po"
    candidate = next(b for b in m["pos"] if not b["named"])
    out = api.sapdata_use_lines(1, [{"po": candidate["po"]}])
    assert out["recomputed"] is True
    inv = world.store.get_invoice(1)
    assert [ln.po for ln in inv.lines] == [candidate["po"]] and inv.pr_po == candidate["po"]
    assert inv.lines[0].amount == inv.amount
    assert inv.status == Status.READY  # the open GR covers it, by the calculation
    hist = world.store.history(1)
    assert any(h.action.value == "lines" and h.by == world.user for h in hist)
    assert any(h.action.value == "status" and h.by == PROGRAM for h in hist)


def test_use_lines_with_a_po_short_of_gr_stays_pending(world):
    api = _api(world)
    assert api.sapdata_load()["ok"]
    m = api.sapdata_match(15)  # its PO has no goods receipt
    po = m["invoice"]["pr_po"]
    api.sapdata_use_lines(15, [{"po": po, "amount": m["invoice"]["amount"]}])
    assert world.store.get_invoice(15).status == Status.PENDING


def test_mock_recordings_hold_no_machine_path(shared, tmp_path):
    import json

    w = shared[0]
    for method, args in __import__("ap.app.api_sapdata", fromlist=["RECORD"]).RECORD:
        if method == "sapdata_load":
            continue
        text = json.dumps(getattr(_api(w), method)(*args))
        assert str(w.root) not in text and Path(w.root).as_posix() not in text


def test_load_writes_receptors_only_when_they_change(world):
    api = _api(world)
    first = len(world.store.records("reminders", "receptor", latest_only=False))
    assert first > 0  # yesterday's load wrote them
    assert api.sapdata_load()["ok"]
    recs = world.store.records("reminders", "receptor")
    assert all(r.data["po"] == r.key and r.data["receptor"] for r in recs)
    count = len(world.store.records("reminders", "receptor", latest_only=False))
    assert api.sapdata_load()["load"]["receptors_changed"] == 0
    assert len(world.store.records("reminders", "receptor", latest_only=False)) == count


# -- GR review fixes (Nov 24, 2026) -------------------------------------------------------------

def _ready_one(world):
    return next(i for i in world.store.list_invoices()
                if i.status == Status.READY and i.lines and len(i.lines) == 1 and i.lines[0].po)


def test_use_lines_on_a_ready_invoice_without_todays_exports_goes_back_to_pending(world):
    # the demo starts with yesterday's load only: the recompute cannot run
    inv = _ready_one(world)
    out = _api(world).sapdata_use_lines(inv.id, [{"po": inv.lines[0].po}])
    assert out["recomputed"] is False
    after = world.store.get_invoice(inv.id)
    assert after.status == Status.PENDING
    assert any(f.code == FlagCode.NO_GR and f.note == service.LINES_CHANGED for f in after.flags)


def test_use_lines_when_a_loaded_file_changed_goes_back_to_pending(world, tmp_path):
    folder = tmp_path / "exports"
    folder.mkdir()
    for p in world.config.sap_exports_dir.glob("*11-23-2026.xlsx"):
        shutil.copy2(p, folder / p.name)
    service.load(folder, world.store, TODAY, "Pat")
    inv = _ready_one(world)
    with next(folder.glob("Material Documents*")).open("ab") as fh:  # a test copy in tmp_path
        fh.write(b" ")
    out = service.use_lines(folder, world.store, TODAY, "Pat", inv.id,
                            [(inv.lines[0].po, None)])
    assert out["recomputed"] is False
    assert world.store.get_invoice(inv.id).status == Status.PENDING


def test_after_edit_helper(world):
    inv = _ready_one(world)
    assert service.after_edit(world.store, inv.id, "Pat Example") is True
    assert world.store.get_invoice(inv.id).status == Status.PENDING
    assert service.after_edit(world.store, inv.id, "Pat Example") is False  # nothing more
    done = next(i for i in world.store.list_invoices() if i.status == Status.RECORDED)
    assert service.after_edit(world.store, done.id, "Pat Example") is False
    assert world.store.get_invoice(done.id).status == Status.RECORDED
    # the next load works it out again and clears the program's flag
    assert _api(world).sapdata_load()["ok"]
    assert not any(f.note == service.LINES_CHANGED for f in world.store.get_invoice(inv.id).flags)


def test_use_lines_amounts_must_add_up_to_the_gr_amount(shared):
    w = shared[0]
    inv = w.store.get_invoice(1)
    r = _api(w).sapdata_use_lines(1, [{"po": "4500000001", "amount": "1.00"}])
    _is_error(r, "invalid_input")
    assert "add up to" in r["error"]["message"]
    q = next(i for i in w.store.list_invoices() if i.company == "1320" and i.gst
             and i.status == Status.PENDING)
    r = _api(w).sapdata_use_lines(q.id, [{"po": "4500000001", "amount": str(q.amount)}])
    _is_error(r, "invalid_input")
    assert "less GST and QST" in r["error"]["message"]
    assert w.store.get_invoice(1).lines == inv.lines


def test_use_lines_refuses_pr_or_no_po_needed_lines(shared):
    w = shared[0]
    pr = next(i for i in w.store.list_invoices()
              if i.status == Status.PENDING and any(ln.pr for ln in i.lines))
    _is_error(_api(w).sapdata_use_lines(pr.id, [{"po": "4500000001"}]), "refused")


@pytest.mark.parametrize("text,ok", [
    ("1,234.50", "1234.50"), ("1234.5", "1234.50"), ("12,34", None), ("1,2345.00", None),
    (",100", None), ("1,234,567.00", "1234567.00"),
])
def test_parse_amount_commas_only_as_thousands(text, ok):
    if ok is None:
        with pytest.raises(service.SapDataProblem):
            service.parse_amount(text)
    else:
        assert service.parse_amount(text) == Decimal(ok)


def test_a_file_name_with_path_parts_in_the_record_is_not_read(world):
    last = service.last_load(world.store)
    files = [dict(f) for f in last["files"]]
    files[0]["name"] = "../" + files[0]["name"]
    data = {k: v for k, v in last.items() if k not in ("at", "by", "record_id")}
    world.store.add_record("sapdata", "load", "exports", {**data, "files": files}, by="t")
    exports, why = service.exports_of_last_load(world.config.sap_exports_dir, world.store,
                                                service.load_rules())
    assert exports is None and "will not read" in why


def test_overview_says_ready_invoices_are_from_old_exports(world):
    ov = _api(world).sapdata_overview()
    assert any("worked out from the exports of" in a["text"] for a in ov["attention"])


def test_load_works_out_inside_its_transaction(world, monkeypatch):
    seen = {}
    real = service.work_out

    def spy(*a, **k):
        seen["depth"] = world.store._depth
        return real(*a, **k)

    monkeypatch.setattr(service, "work_out", spy)
    assert _api(world).sapdata_load()["ok"]
    assert seen["depth"] >= 1
