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
from ap.record import FlagCode, FlagFields, LineFields, NewInvoice, Status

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
    assert _status_history(loaded.store, 12)[-1].new == "Pending"  # worked out again
    assert any(h.note == service.UNDO_NOTE for h in loaded.store.history(12))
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


# -- GR review (Nov 25, 2026): never two invoices Ready on one GR ----------------------------

def _ready_ids(store):
    return {i.id for i in store.list_invoices() if i.status == Status.READY}


def test_undo_works_the_invoice_out_again_instead_of_copying_its_old_status(loaded):
    api = _api(loaded)
    x = next(b for b in api.sapdata_match_candidates(1)["pos"] if not b["named"])
    assert api.sapdata_match_pick(1, _picks(x))["result"]["ready"]  # A Ready on PO X
    y = next(b for b in api.sapdata_match_candidates(22)["pos"] if b["named"])
    assert not api.sapdata_match_pick(1, _picks(y, receipts=False))["result"]["ready"]  # mistake
    older = _twin(loaded, 1, date(2026, 9, 1))
    assert api.sapdata_match_pick(older.id, _picks(x))["result"]["ready"]  # B takes X's GR
    out = api.sapdata_match_undo(1)  # A back on X: B is older, so A cannot be Ready
    assert "error" not in out, out
    a = loaded.store.get_invoice(1)
    assert [ln.po for ln in a.lines] == [x["po"]]
    assert a.status == Status.PENDING
    assert loaded.store.get_invoice(older.id).status == Status.READY
    assert not {1, older.id} <= _ready_ids(loaded.store)


def test_undo_keeps_flags_raised_since_the_pick(loaded):
    from ap.record import FlagCode, FlagFields

    api = _api(loaded)
    x = next(b for b in api.sapdata_match_candidates(12)["pos"] if not b["named"])
    api.sapdata_match_pick(12, _picks(x))
    now = loaded.store.get_invoice(12)
    mine = FlagFields(code=FlagCode.MANUAL, note="Ask the vendor", manual=True)
    loaded.store.set_flags(12, [*[FlagFields(code=f.code, note=f.note, manual=f.manual)
                                  for f in now.flags], mine], by="Pat")
    api.sapdata_match_undo(12)
    flags = loaded.store.get_invoice(12).flags
    assert any(f.manual and f.note == "Ask the vendor" for f in flags)
    assert loaded.store.get_invoice(12).status == Status.PENDING


def test_undo_with_old_exports_never_leaves_a_stale_ready(world):
    api = _api(world)  # yesterday's load only: no GR call
    inv = next(i for i in world.store.list_invoices()
               if i.status == Status.READY and len(i.lines) == 1 and i.lines[0].po)
    block = next(b for b in api.sapdata_match_candidates(inv.id)["pos"] if b["named"])
    api.sapdata_match_pick(inv.id, _picks(block, receipts=False))
    assert world.store.get_invoice(inv.id).status == Status.PENDING
    api.sapdata_match_undo(inv.id)
    assert world.store.get_invoice(inv.id).status == Status.PENDING


def test_a_pick_reworks_invoices_that_reach_the_po_through_a_requisition(loaded):
    api = _api(loaded)
    assert loaded.store.get_invoice(10).status == Status.READY  # PR line; its PR became PO X
    x = next(b for b in api.sapdata_match_candidates(10)["pos"] if b["named"])
    older = _twin(loaded, 10, date(2026, 9, 1))
    assert api.sapdata_match_pick(older.id, _picks(x))["result"]["ready"]
    assert loaded.store.get_invoice(10).status == Status.PENDING
    assert not {10, older.id} <= _ready_ids(loaded.store)
    api.sapdata_match_undo(older.id)  # the GR goes back to invoice 10
    assert loaded.store.get_invoice(10).status == Status.READY


@pytest.mark.parametrize("amounts", [("0.00", "6112.40"), ("-100.00", "6212.40")])
def test_a_po_amount_of_zero_or_below_is_refused(loaded, amounts):
    api = _api(loaded)
    x = next(b for b in api.sapdata_match_candidates(1)["pos"] if not b["named"])
    y = next(b for b in api.sapdata_match_candidates(22)["pos"] if b["named"])
    picks = {"lines": [{"po": x["po"], "item": "10"}, {"po": y["po"], "item": "10"}],
             "amounts": [{"po": x["po"], "amount": amounts[0]},
                         {"po": y["po"], "amount": amounts[1]}]}
    out = api.sapdata_match_pick(1, picks)
    _is_error(out, "invalid_input")
    assert "above zero" in out["error"]["message"]


def test_amounts_twice_or_for_a_po_not_ticked_are_refused(loaded):
    api = _api(loaded)
    x = next(b for b in api.sapdata_match_candidates(1)["pos"] if not b["named"])
    line = [{"po": x["po"], "item": "10"}]
    _is_error(api.sapdata_match_pick(1, {"lines": line, "amounts": [
        {"po": x["po"], "amount": "1.00"}, {"po": x["po"], "amount": "2.00"}]}), "invalid_input")
    out = api.sapdata_match_pick(1, {"lines": line, "amounts": [
        {"po": "4510795987", "amount": "1.00"}]})
    _is_error(out, "invalid_input")
    assert "not ticked" in out["error"]["message"]


def test_undo_sets_a_ready_set_by_hand_again_by_hand(loaded):
    api = _api(loaded)
    assert "error" not in api.set_status_by_hand(22, "Ready to Record", "accepted", False)
    block = next(b for b in api.sapdata_match_candidates(22)["pos"] if b["named"])
    api.sapdata_match_pick(22, _picks(block))
    assert loaded.store.get_invoice(22).status == Status.PENDING  # short
    api.sapdata_match_undo(22)
    last = _status_history(loaded.store, 22)[-1]
    assert last.new == "Ready to Record" and last.note.startswith("Set by hand")
    assert last.by == loaded.user


# -- a blank vendor ID is "Vendor ID missing", not "another supplier" (GLITCH-1) ----

def _blank_vendor(world, invoice_id=12):
    """Invoice 12 as typed at intake with no SAP vendor ID (the demo folder's own case)."""
    world.store.update_invoice(invoice_id, {"vendor_id": None}, by="test")
    return world.store.get_invoice(invoice_id)


def _names_the_right_po(world, invoice_id=12):
    """The invoice's PO typo fixed: it names the PO the vendor really has."""
    inv = world.store.get_invoice(invoice_id)
    world.store.set_lines(invoice_id, [LineFields(po="4593100012", amount=inv.amount)], by="test")
    world.store.update_invoice(invoice_id, {"pr_po": "4593100012"}, by="test")


def _right_po(api, invoice_id=12):
    m = api.sapdata_match_candidates(invoice_id)
    return m, next(b for b in m["pos"] if b["po"] == "4593100012")


def test_blank_vendor_is_missing_not_another_supplier_and_is_offered_from_the_po(loaded):
    api = _api(loaded)
    _blank_vendor(loaded)
    # the typo'd PO is not in the list: nothing to take the vendor from
    assert api.sapdata_match_candidates(12)["invoice"]["vendor_offer"] is None
    _names_the_right_po(loaded)
    m, block = _right_po(api)
    offer = m["invoice"]["vendor_offer"]
    assert offer["vendor_id"] == block["supplier_id"] and offer["po"] == "4593100012"
    assert offer["vendor_name"]
    check = api.sapdata_match_check(12, _picks(block))
    text = " ".join(check["words"]) + check["why"]
    assert "another supplier" not in text and "Vendor ID missing" in text
    assert check["covers"] is None and not check["ready"]
    assert check["parts"][0]["call"] is None and check["parts"][0]["vendor_missing"]
    assert loaded.store.get_invoice(12).vendor_id is None  # nothing is set silently
    out = api.sapdata_match_pick(12, _picks(block))
    assert not out["result"]["ready"] and "Vendor ID missing" in out["result"]["why"]
    assert loaded.store.get_invoice(12).vendor_id is None


def test_use_this_vendor_sets_it_in_history_then_a_covering_gr_makes_it_ready(loaded):
    api = _api(loaded)
    _blank_vendor(loaded)
    _names_the_right_po(loaded)
    loaded.store.set_flags(12, [FlagFields(code=FlagCode.VENDOR_NOT_SET_UP, note="No vendor")],
                           by="test")
    m, block = _right_po(api)
    out = api.sapdata_use_vendor(12)
    assert out["vendor"]["vendor_id"] == block["supplier_id"]
    inv = loaded.store.get_invoice(12)
    assert inv.vendor_id == block["supplier_id"] and inv.status == Status.PENDING
    assert FlagCode.VENDOR_NOT_SET_UP not in [f.code for f in inv.flags]
    edit = [h for h in loaded.store.history(12) if h.field == "vendor_id"][-1]
    assert edit.by == loaded.user and not edit.old and edit.new == inv.vendor_id
    assert out["invoice"]["vendor_offer"] is None
    # now the ordinary rule: the covering GR makes it Ready
    assert api.sapdata_match_check(12, _picks(block))["covers"] is True
    assert api.sapdata_match_pick(12, _picks(block))["result"]["ready"]


def test_use_this_vendor_undo_puts_the_blank_back_and_the_flag(loaded):
    api = _api(loaded)
    _blank_vendor(loaded)
    _names_the_right_po(loaded)
    api.sapdata_use_vendor(12)
    api.sapdata_undo_vendor(12)
    inv = loaded.store.get_invoice(12)
    assert not inv.vendor_id and FlagCode.VENDOR_NOT_SET_UP in [f.code for f in inv.flags]
    _is_error(api.sapdata_undo_vendor(12), "nothing_to_undo")


def test_use_this_vendor_is_refused_when_a_vendor_is_set_or_the_pos_disagree(loaded):
    api = _api(loaded)
    _is_error(api.sapdata_use_vendor(12), "refused")  # it has a vendor ID already
    _blank_vendor(loaded)  # its PO is a typo: not in the PO list
    _is_error(api.sapdata_use_vendor(12), "refused")


def test_a_vendor_id_that_differs_from_the_pos_is_still_another_supplier(loaded):
    api = _api(loaded)
    _names_the_right_po(loaded)
    loaded.store.update_invoice(12, {"vendor_id": "999999"}, by="test")
    m, block = _right_po(api)
    assert m["invoice"]["vendor_offer"] is None
    check = api.sapdata_match_check(12, _picks(block))
    assert not check["ready"] and "another supplier" in " ".join(check["words"] + [check["why"]])
    _is_error(api.sapdata_use_vendor(12), "refused")


def test_vendor_changed_raises_and_clears_the_flag(loaded):
    store = loaded.store
    _blank_vendor(loaded)
    assert service.vendor_changed(store, 12)
    assert FlagCode.VENDOR_NOT_SET_UP in [f.code for f in store.get_invoice(12).flags]
    assert not service.vendor_changed(store, 12)
    store.update_invoice(12, {"vendor_id": "100"}, by="t")
    assert service.vendor_changed(store, 12)
    assert FlagCode.VENDOR_NOT_SET_UP not in [f.code for f in store.get_invoice(12).flags]


def test_covers_but_a_flag_keeps_it_pending_and_the_result_says_why(loaded):
    api = _api(loaded)
    _m, block = _right_po(api)
    loaded.store.set_flags(12, [FlagFields(code=FlagCode.MANUAL, note="Looks like a duplicate "
                                           "of Inv. X-1", manual=True)], by="test")
    out = api.sapdata_match_pick(12, _picks(block))
    assert not out["result"]["ready"] and out["result"]["status"] == "Pending"
    assert "Looks like a duplicate of Inv. X-1" in out["result"]["why"]


# -- review fixes: the vendor accept and its Undo ----

def _accepted(loaded):
    api = _api(loaded)
    _blank_vendor(loaded)
    _names_the_right_po(loaded)
    api.sapdata_use_vendor(12)
    return api


def test_undo_vendor_is_refused_once_a_pick_made_it_ready(loaded):
    api = _accepted(loaded)
    _m, block = _right_po(api)
    assert api.sapdata_match_pick(12, _picks(block))["result"]["ready"]
    _is_error(api.sapdata_undo_vendor(12), "moved_on")
    inv = loaded.store.get_invoice(12)
    assert inv.status == Status.READY and inv.vendor_id


@pytest.mark.parametrize("status", [Status.RECORDED, Status.PAID])
def test_undo_vendor_is_refused_for_closed_invoices(loaded, status):
    api = _accepted(loaded)
    loaded.store.set_status(12, status, by="test")
    _is_error(api.sapdata_undo_vendor(12), "read_only")
    assert loaded.store.get_invoice(12).vendor_id


def test_the_vendor_accept_is_written_with_a_note_naming_the_po(loaded):
    _accepted(loaded)
    edit = [h for h in loaded.store.history(12) if h.field == "vendor_id"][-1]
    assert edit.note == "Vendor ID from Match (PO 4593100012)"


def test_vendor_changed_keeps_a_persons_own_flag(loaded):
    store = loaded.store
    store.set_flags(12, [FlagFields(code=FlagCode.VENDOR_NOT_SET_UP, note="mine", manual=True)],
                    by="t")
    _blank_vendor(loaded)
    assert service.vendor_changed(store, 12)  # the program's own is raised beside it
    assert sorted(f.note for f in store.get_invoice(12).flags if f.manual) == ["mine"]
    store.update_invoice(12, {"vendor_id": "100"}, by="t")
    service.vendor_changed(store, 12)
    assert [f.note for f in store.get_invoice(12).flags] == ["mine"]


def test_no_offer_when_a_named_po_is_not_in_the_list_and_the_words_say_so(loaded):
    api = _api(loaded)
    _blank_vendor(loaded)
    inv = loaded.store.get_invoice(12)
    half = inv.amount / 2
    loaded.store.set_lines(12, [LineFields(po="4593100012", amount=half),
                                LineFields(po="4599999999", amount=inv.amount - half)], by="t")
    m = api.sapdata_match_candidates(12)
    assert m["invoice"]["vendor_offer"] is None
    block = next(b for b in m["pos"] if b["po"] == "4593100012")
    check = api.sapdata_match_check(12, _picks(block, amount=str(half)))
    assert "use the PO's vendor" not in " ".join(check["words"])
    _is_error(api.sapdata_use_vendor(12), "refused")


def test_typing_the_vendor_id_on_the_invoice_page_clears_the_flag(loaded):
    api = _api(loaded)
    _blank_vendor(loaded)
    service.vendor_changed(loaded.store, 12)
    assert FlagCode.VENDOR_NOT_SET_UP in [f.code for f in loaded.store.get_invoice(12).flags]
    assert "error" not in api.edit_invoice(12, {"vendor_id": "100123"})
    assert FlagCode.VENDOR_NOT_SET_UP not in [f.code for f in loaded.store.get_invoice(12).flags]
    api.edit_invoice(12, {"vendor_id": ""})
    assert FlagCode.VENDOR_NOT_SET_UP in [f.code for f in loaded.store.get_invoice(12).flags]


def test_a_too_long_vendor_id_in_the_exports_is_a_plain_sentence(loaded, monkeypatch):
    api = _api(loaded)
    _blank_vendor(loaded)
    _names_the_right_po(loaded)
    real = service._vendor_offer

    def long_offer(*a, **k):
        o = real(*a, **k)
        return o and {**o, "vendor_id": "9" * 40}

    monkeypatch.setattr(service, "_vendor_offer", long_offer)
    out = api.sapdata_use_vendor(12)
    assert out["error"]["message"].endswith(".") and out["error"]["code"] == "invalid_input"


# -- second review: a blank or changed vendor never stands as Ready to Record ----

def test_clearing_the_vendor_on_the_invoice_page_takes_ready_back(loaded):
    """Use This Vendor, a covering pick (Ready), then the vendor cleared on the invoice page:
    Pending, with Vendor Not Set Up and a note saying why, never Ready with a blank vendor."""
    api = _accepted(loaded)
    _m, block = _right_po(api)
    assert api.sapdata_match_pick(12, _picks(block))["result"]["ready"]
    out = api.edit_invoice(12, {"vendor_id": ""})
    assert "error" not in out, out
    inv = loaded.store.get_invoice(12)
    assert inv.status == Status.PENDING and not inv.vendor_id
    codes = [f.code for f in inv.flags]
    assert FlagCode.VENDOR_NOT_SET_UP in codes and FlagCode.NO_GR in codes
    last = [h for h in loaded.store.history(12) if h.field == "status"][-1]
    assert "Vendor ID changed" in (last.note or "")


@pytest.mark.parametrize("change", [{"vendor_id": "999999"}, {"tax": "1.00"},
                                    {"company": "1391"}, {"currency": "CAD"}])
def test_a_gr_field_changed_on_the_invoice_page_takes_ready_back(loaded, change):
    api = _api(loaded)
    _m, block = _right_po(api)
    assert api.sapdata_match_pick(12, _picks(block))["result"]["ready"]
    assert "error" not in api.edit_invoice(12, change)
    assert loaded.store.get_invoice(12).status == Status.PENDING


def test_a_field_the_gr_does_not_rest_on_leaves_ready(loaded):
    api = _api(loaded)
    _m, block = _right_po(api)
    assert api.sapdata_match_pick(12, _picks(block))["result"]["ready"]
    assert "error" not in api.edit_invoice(12, {"notes": "checked"})
    assert loaded.store.get_invoice(12).status == Status.READY


def test_undo_vendor_after_ready_pending_ready_never_leaves_a_blank_vendor_ready(loaded):
    """Ready by hand with a blank vendor, Use This Vendor (status Ready is stored), a covering
    pick (still Ready): Undo is allowed by the status check, but the invoice goes to Pending."""
    api = _api(loaded)
    _blank_vendor(loaded)
    _names_the_right_po(loaded)
    loaded.store.set_status(12, Status.READY, by="test")
    api.sapdata_use_vendor(12)
    _m, block = _right_po(api)
    api.sapdata_match_pick(12, _picks(block))
    out = api.sapdata_undo_vendor(12)
    inv = loaded.store.get_invoice(12)
    if "error" in out:
        assert inv.vendor_id  # refused: the vendor stays
    else:
        assert not inv.vendor_id and inv.status == Status.PENDING


def test_pr_po_changed_on_the_invoice_page_takes_ready_back(loaded):
    api = _api(loaded)
    _m, block = _right_po(api)
    assert api.sapdata_match_pick(12, _picks(block))["result"]["ready"]
    assert "error" not in api.edit_invoice(12, {"pr_po": "4599999999"})
    inv = loaded.store.get_invoice(12)
    assert inv.status == Status.PENDING
    assert "PR/PO changed" in [h for h in loaded.store.history(12) if h.field == "status"][-1].note


def test_po_lines_replaced_on_the_invoice_page_take_ready_back(loaded):
    api = _api(loaded)
    _m, block = _right_po(api)
    assert api.sapdata_match_pick(12, _picks(block))["result"]["ready"]
    inv = loaded.store.get_invoice(12)
    lines = [{"po": "4599999999", "amount": str(inv.amount)}]
    assert "error" not in api.edit_lines(12, lines)
    assert loaded.store.get_invoice(12).status == Status.PENDING


def test_a_lines_edit_that_keeps_the_po_lines_leaves_ready(loaded):
    api = _api(loaded)
    _m, block = _right_po(api)
    assert api.sapdata_match_pick(12, _picks(block))["result"]["ready"]
    inv = loaded.store.get_invoice(12)
    same = [{"po": ln.po, "amount": str(ln.amount), "requestor": "Someone Else"}
            for ln in inv.lines]
    assert "error" not in api.edit_lines(12, same)
    assert loaded.store.get_invoice(12).status == Status.READY


def test_a_gr_field_edit_on_a_pending_invoice_adds_no_flag(loaded):
    _blank_vendor(loaded)
    before = [f.code for f in loaded.store.get_invoice(12).flags]
    assert "error" not in _api(loaded).edit_invoice(12, {"tax": "1.00"})
    inv = loaded.store.get_invoice(12)
    assert inv.status == Status.PENDING and [f.code for f in inv.flags] == before
