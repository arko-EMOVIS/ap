"""The Match panel (AP_Design.md §6.3, Decisions 48): ticking PO lines and goods receipts, the
live check from the engine, Ready to Record when the picked GR covers the invoice, Pending with
the shortfall when not, by hand, Undo, read-only for closed invoices and no exports. On the
made-up demo world, everything under tmp_path."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from ap.app import sapdata_service as service
from ap.app.bridge import Api
from ap.app.demo import build
from ap.record import LineFields, NewInvoice, Status

TODAY = date(2026, 11, 23)


def _now() -> datetime:
    return datetime(2026, 11, 23, 12, 0, tzinfo=UTC)


def _api(world, today=TODAY):
    return Api(demo=True, today=lambda: today, demo_factory=lambda: world)


@pytest.fixture
def world(tmp_path):
    w = build(tmp_path / "demo", TODAY, now=_now)
    yield w
    w.store.close()


@pytest.fixture
def loaded(world):
    assert _api(world).sapdata_load()["ok"]
    return world


def _is_error(result, code):
    assert "error" in result, result
    assert result["error"]["code"] == code, result
    assert result["error"]["message"].endswith(".")


def _snapshot(store):
    return {i.id: (i.status, sorted((f.code.value, f.note, f.manual) for f in i.flags),
                   [ln.model_dump(exclude={"id"}) for ln in i.lines], i.pr_po)
            for i in store.list_invoices()}


def _picks(block, receipts=True, amount=None):
    out = {"lines": [{"po": block["po"], "item": ln["item"]} for ln in block["lines"]],
           "receipts": [{"po": block["po"], "ref": r["ref"]} for r in block["receipts"]
                        if r["movement_type"] == "101"] if receipts else []}
    if amount is not None:
        out["amounts"] = [{"po": block["po"], "amount": amount}]
    return out


def _status_history(store, invoice_id):
    return [h for h in store.history(invoice_id) if h.action.value == "status"]


# -- the bridge without a database, bad input ----

@pytest.mark.parametrize("method,args", [
    ("sapdata_match_candidates", (1,)), ("sapdata_match_check", (1, {"lines": []})),
    ("sapdata_match_pick", (1, {"lines": [{"po": "4500000001", "item": "10"}]})),
    ("sapdata_match_undo", (1,)),
])
def test_no_database(method, args):
    _is_error(getattr(Api(), method)(*args), "no_database")


@pytest.mark.parametrize("args", [
    (), (0,), ("1",), (True,), (1, {"company": "1391"}),  # both an id and a draft
])
def test_candidates_bad_target(loaded, args):
    _is_error(_api(loaded).sapdata_match_candidates(*args), "invalid_input")


def test_candidates_unknown_invoice(loaded):
    _is_error(_api(loaded).sapdata_match_candidates(99999), "not_found")


@pytest.mark.parametrize("picks,code", [
    (None, "invalid_input"), ("4590100001", "invalid_input"), ({"lines": "x"}, "invalid_input"),
    ({"lines": [], "extra": 1}, "invalid_input"),
    ({"lines": []}, "invalid_input"),                                    # nothing ticked
    ({"lines": [{"po": "12", "item": "10"}]}, "invalid_input"),          # not a PO number
    ({"lines": [{"po": "4599999999", "item": "10"}]}, "invalid_input"),  # not in the PO list
    ({"lines": [{"po": "4590100001", "item": "99"}]}, "invalid_input"),  # no such line
    ({"lines": [{"po": "4590100001", "item": "10"}, {"po": "4590100001", "item": "10"}]},
     "invalid_input"),
    ({"lines": [{"po": "4590100001", "item": "10"}],
      "receipts": [{"po": "4510795987", "ref": "x"}]}, "invalid_input"),  # PO not ticked
    ({"lines": [{"po": "4590100001", "item": "10"}],
      "receipts": [{"po": "4590100001", "ref": "0000"}]}, "invalid_input"),  # no such receipt
    ({"lines": [{"po": "4590100001", "item": "10"}],
      "amounts": [{"po": "4590100001", "amount": "1.005"}]}, "invalid_input"),
])
def test_pick_rejects_bad_input_and_changes_nothing(loaded, picks, code):
    before = _snapshot(loaded.store)
    _is_error(_api(loaded).sapdata_match_pick(1, picks), code)
    assert _snapshot(loaded.store) == before


# -- covers: Ready to Record, by the person, with the note ----

def test_covers_marks_ready_with_the_right_history(loaded):
    api = _api(loaded)
    m = api.sapdata_match_candidates(12)  # its PO is a typo: not in the PO list
    assert m["missing_pos"] == ["4510723262"] and m["can_pick"]
    block = next(b for b in m["pos"] if not b["named"])  # the vendor's right PO
    assert block["receipts"] and block["lines"][0]["open"]
    check = api.sapdata_match_check(12, _picks(block))
    assert check["covers"] is True and check["ready"]
    assert check["words"][0].startswith("Covers: open GR ") and " vs net " in check["words"][0]
    assert loaded.store.get_invoice(12).status == Status.PENDING  # the check saves nothing
    out = api.sapdata_match_pick(12, _picks(block))
    assert out["result"]["ready"] and out["result"]["status"] == "Ready to Record"
    inv = loaded.store.get_invoice(12)
    assert inv.status == Status.READY and not inv.flags
    assert [ln.po for ln in inv.lines] == [block["po"]] and inv.pr_po == block["po"]
    assert inv.lines[0].amount == inv.amount
    last = _status_history(loaded.store, 12)[-1]
    assert last.new == "Ready to Record" and last.by == loaded.user
    assert last.note == service.READY_NOTE
    # the pick is kept with the receipts ticked, and the panel shows them ticked again
    assert out["undo"] is True
    again = api.sapdata_match_candidates(12)
    b = next(x for x in again["pos"] if x["po"] == block["po"])
    assert b["picked"] and all(r["picked"] for r in b["receipts"] if r["movement_type"] == "101")


def test_covers_without_a_receipt_ticked_is_still_the_calculation(loaded):
    # the coverage is the engine's on the PO, never a sum of the receipts ticked
    api = _api(loaded)
    block = next(b for b in api.sapdata_match_candidates(1)["pos"] if not b["named"])
    out = api.sapdata_match_pick(1, _picks(block, receipts=False))
    assert out["result"]["ready"] and loaded.store.get_invoice(1).status == Status.READY


# -- short: stays Pending with the shortfall; by hand ----

def test_short_stays_pending_with_the_shortfall_and_offers_by_hand(loaded):
    api = _api(loaded)
    m = api.sapdata_match_candidates(22)
    block = next(b for b in m["pos"] if b["named"])
    assert block["picked"]  # the PO on the invoice is ticked to start with
    assert m["check"]["covers"] is False and m["can_mark_ready"]
    words = " ".join(m["check"]["words"])
    assert "Short: open GR 1,083.67 vs net 1,089.13, short 5.46" in words
    assert "more than the tolerance of 5.44565" in words
    out = api.sapdata_match_pick(22, _picks(block))
    assert out["result"]["ready"] is False and out["result"]["status"] == "Pending"
    assert any("short 5.46" in w for w in out["result"]["words"])
    assert loaded.store.get_invoice(22).status == Status.PENDING
    assert out["can_mark_ready"]
    # Mark Ready to Record by hand: the status service, History says "Set by hand"
    done = api.set_status_by_hand(22, "Ready to Record", "Short 5.46, accepted", False)
    assert "error" not in done, done
    last = _status_history(loaded.store, 22)[-1]
    assert last.new == "Ready to Record" and last.by == loaded.user
    assert last.note.startswith("Set by hand")


def test_a_ready_invoice_picked_short_goes_back_to_pending(loaded):
    api = _api(loaded)
    assert loaded.store.get_invoice(21).status == Status.READY
    # a PO of another vendor (the panel would not offer it; the engine says No GR for it)
    other = next(b for b in api.sapdata_match_candidates(22)["pos"] if b["named"])
    out = api.sapdata_match_pick(21, _picks(other, receipts=False))
    assert out["result"]["ready"] is False
    inv = loaded.store.get_invoice(21)
    assert inv.status == Status.PENDING and inv.flags
    assert _status_history(loaded.store, 21)[-1].note.startswith("Pending after Match")


# -- GR already claimed by an older invoice is not reused ----

def _twin(world, of_id, received):
    src = world.store.get_invoice(of_id)
    return world.store.add_invoice(NewInvoice(
        date_received=received, company=src.company, vendor_id=src.vendor_id,
        vendor_name=src.vendor_name, invoice_number=f"{src.invoice_number}-B",
        invoice_date=received - timedelta(days=1), currency=src.currency, amount=src.amount,
    ), by="test")


def test_gr_claimed_by_an_older_invoice_is_not_reused(loaded):
    api = _api(loaded)
    block = next(b for b in api.sapdata_match_candidates(1)["pos"] if not b["named"])
    assert api.sapdata_match_pick(1, _picks(block))["result"]["ready"]
    newer = _twin(loaded, 1, TODAY)  # received after invoice 1
    check = api.sapdata_match_check(newer.id, _picks(block))
    assert check["covers"] is False and "Older invoices on PO" in " ".join(check["words"])
    out = api.sapdata_match_pick(newer.id, _picks(block))
    assert out["result"]["ready"] is False
    assert loaded.store.get_invoice(newer.id).status == Status.PENDING
    assert loaded.store.get_invoice(1).status == Status.READY  # keeps its claim


def test_an_older_invoice_picked_later_takes_the_gr_first_and_undo_gives_it_back(loaded):
    api = _api(loaded)
    block = next(b for b in api.sapdata_match_candidates(1)["pos"] if not b["named"])
    assert api.sapdata_match_pick(1, _picks(block))["result"]["ready"]
    older = _twin(loaded, 1, date(2026, 9, 1))  # received long before invoice 1
    out = api.sapdata_match_pick(older.id, _picks(block))
    assert out["result"]["ready"] is True
    # invoice 1 cannot keep GR the older invoice now takes: back to Pending, by the program
    assert loaded.store.get_invoice(1).status == Status.PENDING
    assert [x["id"] for x in out["result"]["others"]["back_to_pending"]] == [1]
    undone = api.sapdata_match_undo(older.id)
    assert "error" not in undone, undone
    assert loaded.store.get_invoice(older.id).status == Status.PENDING
    assert loaded.store.get_invoice(older.id).lines == ()
    assert loaded.store.get_invoice(1).status == Status.READY


# -- Undo ----

def test_undo_restores_lines_status_and_flags(loaded):
    api = _api(loaded)
    before = _snapshot(loaded.store)
    block = next(b for b in api.sapdata_match_candidates(12)["pos"] if not b["named"])
    api.sapdata_match_pick(12, _picks(block))
    assert loaded.store.get_invoice(12).status == Status.READY
    out = api.sapdata_match_undo(12)
    assert "error" not in out and out["undo"] is False
    assert _snapshot(loaded.store) == before
    assert _status_history(loaded.store, 12)[-1].note == service.UNDO_NOTE
    _is_error(api.sapdata_match_undo(12), "nothing_to_undo")


def test_undo_refused_once_the_invoice_moved_on(loaded):
    api = _api(loaded)
    block = next(b for b in api.sapdata_match_candidates(12)["pos"] if not b["named"])
    api.sapdata_match_pick(12, _picks(block))
    loaded.store.set_lines(12, [LineFields(po=block["po"], amount=Decimal("1.00"))], by="x")
    snap = _snapshot(loaded.store)
    _is_error(api.sapdata_match_undo(12), "moved_on")
    assert _snapshot(loaded.store) == snap


# -- read-only for Recorded, Paid and Void ----

@pytest.mark.parametrize("status", [Status.RECORDED, Status.PAID, Status.VOID])
def test_closed_invoices_are_read_only(loaded, status):
    api = _api(loaded)
    inv = next(i for i in loaded.store.list_invoices() if i.status == status)
    m = api.sapdata_match_candidates(inv.id)
    assert m["can_pick"] is False and m["can_mark_ready"] is False
    assert m["invoice"]["read_only"].startswith("This invoice is ")
    snap = _snapshot(loaded.store)
    _is_error(api.sapdata_match_pick(inv.id, {"lines": [{"po": "4590100001", "item": "10"}]}),
              "read_only")
    assert _snapshot(loaded.store) == snap


# -- no exports, old exports ----

def test_no_exports_says_so_and_offers_only_by_hand(tmp_path):
    from ap.io.store_sqlite import SQLiteStore

    store = SQLiteStore.open(tmp_path / "x.sqlite")
    inv = store.add_invoice(NewInvoice(company="1391", amount=Decimal("1.00")), by="t")
    m = service.match_candidates(tmp_path, store, TODAY, invoice_id=inv.id)
    assert m["exports"] is None and "No SAP exports" in m["message"]
    assert m["can_pick"] is False and m["can_mark_ready"] is True and m["pos"] == []
    with pytest.raises(service.SapDataProblem) as exc:
        service.match_pick(tmp_path, store, TODAY, "Pat", inv.id,
                           service.Picks(lines=(("4590100001", "10"),)))
    assert exc.value.code == "no_exports"
    store.close()


def test_old_exports_set_the_lines_but_never_mark_ready(world):
    # the demo starts with yesterday's load only
    api = _api(world)
    m = api.sapdata_match_candidates(12)
    assert m["exports"]["fresh"] is False and m["can_pick"]
    block = next(b for b in m["pos"] if not b["named"])
    check = api.sapdata_match_check(12, _picks(block))
    assert check["covers"] is None and "not today's" in check["words"][0]
    out = api.sapdata_match_pick(12, _picks(block))
    assert out["result"]["recomputed"] is False and out["result"]["ready"] is False
    assert world.store.get_invoice(12).status == Status.PENDING
    assert [ln.po for ln in world.store.get_invoice(12).lines] == [block["po"]]


# -- a draft from the Inbox form ----

def test_draft_candidates_and_check_save_nothing(loaded):
    api = _api(loaded)
    src = loaded.store.get_invoice(1)
    draft = {"company": src.company, "amount": str(src.amount), "currency": src.currency,
             "vendor_id": src.vendor_id, "vendor_name": src.vendor_name, "po_numbers": []}
    snap = _snapshot(loaded.store)
    m = api.sapdata_match_candidates(None, draft)
    assert m["invoice"]["draft"] and m["can_pick"] is False and m["pos"]
    block = m["pos"][0]
    check = api.sapdata_match_check(None, _picks(block), draft)
    assert check["covers"] is True
    assert _snapshot(loaded.store) == snap


def test_several_pos_need_an_amount_each(loaded):
    api = _api(loaded)
    m = api.sapdata_match_candidates(2)
    named = [b for b in m["pos"] if b["named"]]
    assert len(named) == 2
    picks = {"lines": [{"po": b["po"], "item": b["lines"][0]["item"]} for b in named]}
    check = api.sapdata_match_check(2, picks)
    assert check["covers"] is None and "amount on each" in check["words"][0]
    _is_error(api.sapdata_match_pick(2, picks), "invalid_input")
