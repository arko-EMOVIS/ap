"""Record in SAP: what a person said they recorded, its SAP number, and taking both back."""

from __future__ import annotations

import pytest

from ap.app.bridge import Api
from ap.errors import APError

from .conftest import AWAITING, HALDEN, ROWS, d, save_tracker, tree
from .test_sap_numbers import HALDEN_LINE, HALDEN_PAID, only, paid_tracker, place  # noqa: F401

ONE = "77120|900001"


def tracker(root, *, gr="Yes", recorded=None) -> None:
    rows = [list(r) for r in ROWS]
    rows[0][10], rows[0][12] = gr, recorded
    save_tracker(root / "2026 Accounts Payable.xlsx", rows)


@pytest.fixture
def ws(place, make_ws, root):  # noqa: F811
    tracker(root)
    ws = make_ws()
    ws.refresh_now()
    return ws


def test_recorded_waits_for_its_sap_number_and_undo_takes_it_back(ws, make_ws, root):
    assert ws.snapshot().recorded == {}
    before = tree(root.parent.parent)
    act = ws.set_recorded(ONE)
    assert act.text == "Recorded in SAP: Halden Fiber 77120"
    got = ws.snapshot().recorded
    assert list(got) == [ONE] and (got[ONE].act, got[ONE].sap) == (act.id, "")
    changed = {k for k, v in tree(root.parent.parent).items() if before.get(k) != v}
    assert all("AP Matching Data" in k for k in changed)  # nothing but the history

    assert list(make_ws().snapshot().recorded) == [ONE]  # after closing AP
    ws.activity.undo(act.id)
    assert ws.snapshot().recorded == {}


def test_a_second_click_is_the_same_act(ws):
    assert ws.set_recorded(ONE).id == ws.set_recorded(ONE).id
    assert len(ws.activity.load()) == 1


def test_recorded_again_after_undo(ws):
    first = ws.set_recorded(ONE)
    ws.activity.undo(first.id)
    second = ws.set_recorded(ONE)
    assert second.id != first.id and ws.snapshot().recorded[ONE].act == second.id


def test_the_stamp_brings_the_number_and_its_undo_takes_only_that(ws, root):
    act = ws.set_recorded(ONE)
    done = ws.stamp(HALDEN_LINE, [only(ws.stamp_look(HALDEN_LINE)).id])
    got = ws.snapshot().recorded[ONE]
    assert (got.sap, got.act) == ("5599000412", act.id)
    ws.activity.undo(done.act.id)
    assert ws.snapshot().recorded[ONE].sap == ""


def test_a_stamp_alone_is_recorded_too(ws):
    done = ws.stamp(HALDEN_LINE, [only(ws.stamp_look(HALDEN_LINE)).id])
    assert ws.snapshot().recorded[ONE].sap == "5599000412"
    ws.activity.undo(done.act.id)
    assert ws.snapshot().recorded == {}


def test_a_payment_number_is_not_a_recording(place, make_ws, root):  # noqa: F811
    paid_tracker(root, c10="Yes")
    ws = make_ws()
    ws.refresh_now()
    done = ws.stamp(HALDEN_PAID, [only(ws.stamp_look(HALDEN_PAID)).id])
    (file,) = done.act.undo["files"]
    assert file["invoice"] == ONE and file["sap"] == ""


def test_it_leaves_once_the_tracker_has_the_date(ws, root):
    ws.set_recorded(ONE)
    tracker(root, recorded=d(12, 21))
    ws.refresh_now()
    assert ws.snapshot().recorded == {}
    with pytest.raises(APError, match="no longer says Ready"):
        ws.set_recorded(ONE)


def test_not_without_a_saved_history(ws, monkeypatch):
    def broken(change):
        raise APError("not_saved", "The disk is full.")

    monkeypatch.setattr(ws.activity.doc, "update", broken)
    with pytest.raises(APError):
        ws.set_recorded(ONE)
    assert ws.snapshot().recorded == {}


def test_a_stamp_that_was_not_finished_is_not_done(ws, root, monkeypatch):
    def no(*a):
        raise APError("busy", "in use.")

    monkeypatch.setattr(ws.stamper.pdfs, "move", no)
    monkeypatch.setattr(ws.stamper.pdfs, "take_off", no)
    done = ws.stamp(HALDEN_LINE, [only(ws.stamp_look(HALDEN_LINE)).id])
    assert done.failed and not (root / AWAITING / f"{HALDEN}.pdf").exists()
    assert ws.snapshot().recorded == {}


def test_the_bridge_checks_the_invoice(tmp_path):
    api = Api(home=tmp_path, local=tmp_path / "l")
    for bad in (None, 5, "", "x" * 50_000):
        assert api.set_recorded(bad)["error"]["code"] == "invalid_input"
