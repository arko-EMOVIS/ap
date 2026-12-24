"""Record in SAP: what a person said they recorded, its SAP number, and taking both back."""

from __future__ import annotations

import pytest

from ap.app.bridge import Api
from ap.errors import APError

from .conftest import AWAITING, HALDEN, ROWS, d, save_tracker, tree
from .test_sap_numbers import HALDEN_LINE, HALDEN_PAID, do_pay, look, only, place, stamp  # noqa: F401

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
    done = stamp(ws, HALDEN_LINE, [only(look(ws, HALDEN_LINE)).id])
    got = ws.snapshot().recorded[ONE]
    assert (got.sap, got.act) == ("5599000412", act.id)
    ws.activity.undo(done.acts[0].id)
    assert ws.snapshot().recorded[ONE].sap == ""


def test_a_stamp_alone_is_recorded_too(ws):
    done = stamp(ws, HALDEN_LINE, [only(look(ws, HALDEN_LINE)).id])
    assert ws.snapshot().recorded[ONE].sap == "5599000412"
    ws.activity.undo(done.acts[0].id)
    assert ws.snapshot().recorded == {}


def test_a_payment_number_is_not_a_recording(place, make_ws, root):  # noqa: F811
    tracker(root)
    ws = make_ws()
    ws.refresh_now()
    done = do_pay(ws, HALDEN_PAID)
    (file,) = done.acts[0].undo["files"]
    assert file["invoice"] == ONE and file["sap"] == ""
    snap = ws.snapshot()
    assert snap.recorded == {} and snap.paid[ONE].sap == "1599000077"
    ws.activity.undo(done.acts[0].id)
    assert ws.snapshot().paid == {}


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
    done = stamp(ws, HALDEN_LINE, [only(look(ws, HALDEN_LINE)).id])
    assert done.failed and not (root / AWAITING / f"{HALDEN}.pdf").exists()
    assert ws.snapshot().recorded == {}


# -- whose it is, when the tracker changes afterwards --------------------------------------------
def pair(root, *rows) -> None:
    """Rows of the same invoice number and vendor, by (amount, invoice date, Date Recorded)."""
    out = [list(r) for r in ROWS]
    for n, (amount, day, done) in enumerate(rows):
        r = list(ROWS[0])
        r[10], r[7], r[5], r[12] = "Yes", amount, day, done
        r[15] = HALDEN if amount == 1200 else f"Halden Fiber Inv. 77120 {amount}"
        out[n : n + (n == 0)] = [r]
    save_tracker(root / "2026 Accounts Payable.xlsx", out)


FIRST, OTHER = (1200, d(12, 1), None), (2150, d(12, 1), None)


def amounts(ws) -> list[float]:
    snap = ws.snapshot()
    return [i.amount for i in snap.invoices if i.id in snap.recorded]


def test_it_stays_with_its_invoice_when_a_pair_is_sorted(ws, root):
    pair(root, FIRST, OTHER)
    ws.refresh_now()
    ws.set_recorded(ONE)
    assert amounts(ws) == [1200]
    pair(root, OTHER, FIRST)
    ws.refresh_now()
    assert amounts(ws) == [1200]
    assert ws.set_recorded(ONE).id  # the other one, which has the first id now
    assert sorted(amounts(ws)) == [1200, 2150]


def test_the_other_of_a_pair_does_not_take_over(ws, root):
    pair(root, FIRST, OTHER)
    ws.refresh_now()
    ws.set_recorded(ONE)
    pair(root, OTHER, (*FIRST[:2], d(12, 22)))  # the first has its date
    ws.refresh_now()
    assert ws.snapshot().recorded == {}


@pytest.mark.parametrize("column, value", [(2, 900077), (7, 1210), (5, d(12, 3)), (4, "77120-A")])
def test_a_correction_in_the_tracker_keeps_it(ws, root, column, value):
    ws.set_recorded(ONE)
    rows = [list(r) for r in ROWS]
    rows[0][10], rows[0][column] = "Yes", value
    save_tracker(root / "2026 Accounts Payable.xlsx", rows)
    ws.refresh_now()
    assert len(ws.snapshot().recorded) == 1


def test_an_invoice_without_a_number_cannot_be_said_recorded(ws, root):
    rows = [list(r) for r in ROWS]
    rows[0][10], rows[0][4] = "Yes", None
    save_tracker(root / "2026 Accounts Payable.xlsx", rows)
    ws.refresh_now()
    (blank,) = (i for i in ws.snapshot().invoices if i.record)
    with pytest.raises(APError, match="no invoice number"):
        ws.set_recorded(blank.id)


def test_not_recorded_after_all_and_undo(ws):
    assert ws.set_recorded(ONE, False) is None  # it was not
    ws.set_recorded(ONE)
    stamp(ws, HALDEN_LINE, [only(look(ws, HALDEN_LINE)).id])
    act = ws.set_recorded(ONE, False)
    assert act.text == "Not recorded in SAP: Halden Fiber 77120"
    assert ws.snapshot().recorded == {}  # the old number does not count either
    again = ws.set_recorded(ONE)
    assert ws.snapshot().recorded[ONE].sap == ""
    ws.activity.undo(again.id)
    ws.activity.undo(act.id)
    assert ws.snapshot().recorded[ONE].sap == "5599000412"


def test_a_number_is_for_the_invoice_it_names_not_for_the_file_name(ws, root):
    rows = [list(r) for r in ROWS]
    copied = list(ROWS[0])
    rows[0][10] = copied[10] = "Yes"
    copied[4], copied[7] = 88999, 640  # its File Name was copied down from the row above
    rows[0][15] = "Halden Fiber Inv. 77120 typed another way"
    save_tracker(root / "2026 Accounts Payable.xlsx", [*rows, copied])
    ws.refresh_now()
    row = only(look(ws, HALDEN_LINE))
    assert row.state == "check" and "another invoice: Halden Fiber 88999" in " ".join(row.why)
    assert row.invoice_id == ONE
    stamp(ws, HALDEN_LINE, [row.id])
    assert list(ws.snapshot().recorded) == [ONE]


def test_a_number_finds_its_invoice_without_the_file_name(ws, root):
    rows = [list(r) for r in ROWS]
    rows[0][10], rows[0][15] = "Yes", None
    save_tracker(root / "2026 Accounts Payable.xlsx", rows)
    ws.refresh_now()
    stamp(ws, HALDEN_LINE, [only(look(ws, HALDEN_LINE)).id])
    assert ws.snapshot().recorded[ONE].sap == "5599000412"


def test_the_bridge_checks_the_invoice(tmp_path):
    api = Api(home=tmp_path, local=tmp_path / "l")
    for bad in (None, 5, "", "x" * 50_000):
        assert api.set_recorded(bad)["error"]["code"] == "invalid_input"
