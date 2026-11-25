"""Record in SAP: the list, the copy boxes, edits, GL lines, Confirm Recorded and Undo (every
failure path of the file steps), the batch, Pending Match / Matched. Python first: every action
the screen offers is a function here. Made-up demo world in tmp_path."""

from __future__ import annotations

import os
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from ap.app import demo, filing_ops, record_service
from ap.app.bridge import Api
from ap.io.files import FileBusyError
from ap.ledger import Ledger
from ap.record import Status
from ap.stamp import read_stamp

TODAY = date(2026, 11, 23)
USER = "Pat Example"


def _now() -> datetime:
    return datetime(2026, 11, 23, 12, 0, tzinfo=UTC)


@pytest.fixture
def world(tmp_path):
    w = demo.build(tmp_path, TODAY, now=_now)
    yield w
    w.store.close()


@pytest.fixture
def api(world):
    return Api(demo=True, today=lambda: TODAY, demo_factory=lambda: world)


def ready(world, n=0):
    return sorted(world.store.list_invoices(statuses=[Status.READY]), key=lambda i: i.id)[n]


def same_company(world):
    """Two Ready invoices of one company code (SAP numbers are unique per company)."""
    by = {}
    for i in sorted(world.store.list_invoices(statuses=[Status.READY]), key=lambda i: i.id):
        by.setdefault(i.company, []).append(i)
    return next(v[:2] for v in by.values() if len(v) > 1)


def pdf_of(world, inv):
    return world.config.sandbox_root.joinpath(*inv.documents[0].path.split("/"))


def stamp_of(path: Path):
    return read_stamp(path.read_bytes())


def is_error(r, code=None):
    return "error" in r and (code is None or r["error"]["code"] == code)


# -- list and entry -------------------------------------------------------------------------

def test_list_is_the_ready_invoices_oldest_first(api, world):
    listed = api.record_list()
    assert (listed["user"], listed["today"]) == (USER, "2026-11-23")
    rows = listed["invoices"]
    ready_ids = {i.id for i in world.store.list_invoices() if i.status.value == "Ready to Record"}
    assert ready_ids and {r["id"] for r in rows} == ready_ids
    assert {r["status"] for r in rows} == {"Ready to Record"}
    received = [r["date_received"] for r in rows]
    assert received == sorted(received)


def test_entry_boxes_follow_the_rules_in_order_and_copy_as_typed_into_sap(api, world):
    inv = ready(world)
    world.store.update_invoice(inv.id, {"amount": Decimal("1234.50"), "tax": Decimal("0")},
                               by=USER)
    e = api.record_entry(inv.id)
    assert [b["key"] for b in e["boxes"]] == [
        "company_code", "vendor_id", "invoice_date", "reference", "amount", "currency", "tax",
        "text"]
    box = {b["key"]: b for b in e["boxes"]}
    assert box["amount"]["copy"] == "1,234.50" and "$" not in box["amount"]["copy"]
    assert box["tax"]["copy"] == "0.00"
    assert box["invoice_date"]["copy"] == f"{inv.invoice_date:%m/%d/%Y}"
    assert box["text"]["copy"] == f"{inv.vendor_name} Inv. {inv.invoice_number}"
    assert box["text"]["editable"] is False and box["amount"]["editable"] is True
    assert e["mode"] == "po" and e["po_lines"][0]["po"] == inv.lines[0].po
    assert e["po_lines"][0]["item"] is None  # the PO item is not in the record yet
    assert e["po_copy"] == ["po", "amount"]
    assert e["can_record"] and e["recorder"] == USER and e["date_recorded"] == "2026-11-23"


def test_a_credit_memo_copies_unsigned(api, world):
    inv = ready(world)
    world.store.update_invoice(inv.id, {"amount": Decimal("-412.50")}, by=USER)
    e = api.record_entry(inv.id)
    assert e["credit"] is True
    assert {b["key"]: b for b in e["boxes"]}["amount"]["copy"] == "412.50"


def test_entry_errors(api, world):
    assert is_error(api.record_entry("x"), "invalid_input")
    assert is_error(api.record_entry(99999), "not_found")
    assert is_error(api.record_entry(0), "invalid_input")
    paid = world.store.list_invoices(statuses=[Status.PAID])[0]
    e = api.record_entry(paid.id)
    assert e["can_record"] is False and "Paid" in e["problem"]


def test_no_database():
    api = Api(today=lambda: TODAY)
    for call in (api.record_list, lambda: api.record_entry(1), lambda: api.record_undo(1),
                 lambda: api.record_batch_pair("x"),
                 lambda: api.record_confirm(1, "5500000001", "A", "2026-11-23")):
        assert is_error(call(), "no_database")


# -- edits ----------------------------------------------------------------------------------

def test_edit_a_box_writes_history_and_can_be_put_back(api, world):
    inv = ready(world)
    r = api.record_edit(inv.id, "invoice_number", "ABC-1")
    assert {b["key"]: b for b in r["boxes"]}["reference"]["value"] == "ABC-1"
    assert {b["key"]: b for b in r["boxes"]}["text"]["copy"].endswith("Inv. ABC-1")
    hist = [h for h in world.store.history(inv.id) if h.field == "invoice_number"]
    assert hist[-1].new == "ABC-1" and hist[-1].by == USER
    api.record_edit(inv.id, "invoice_number", inv.invoice_number)  # what Undo does
    assert world.store.get_invoice(inv.id).invoice_number == inv.invoice_number


def test_edit_refuses_bad_values(api, world):
    inv = ready(world)
    assert is_error(api.record_edit(inv.id, "amount", "12.345"), "invalid_input")
    assert is_error(api.record_edit(inv.id, "amount", "abc"), "invalid_input")
    assert is_error(api.record_edit(inv.id, "amount", ""), "invalid_input")
    assert is_error(api.record_edit(inv.id, "invoice_date", "13/02/2026"), "invalid_input")
    assert api.record_edit(inv.id, "invoice_date", "11/02/2026")["boxes"]  # as typed is fine
    assert is_error(api.record_edit(inv.id, "company", "9999"), "invalid_input")
    assert is_error(api.record_edit(inv.id, "status", "Paid"), "invalid_input")
    assert is_error(api.record_edit(inv.id, "sap_doc", "5500000001"), "invalid_input")
    assert world.store.get_invoice(inv.id).status == Status.READY
    assert api.record_edit(inv.id, "tax", "")["boxes"]  # tax may be cleared
    paid = world.store.list_invoices(statuses=[Status.PAID])[0]
    assert is_error(api.record_edit(paid.id, "currency", "USD"), "not_ready")


def test_edit_a_po_line(api, world):
    inv = ready(world)
    assert is_error(api.record_edit_po(inv.id, 1, "123", "10.00"), "invalid_input")
    assert is_error(api.record_edit_po(inv.id, 5, "4500111222", "10.00"), "invalid_input")
    assert is_error(api.record_edit_po(inv.id, 1, "4500111222", "1.234"), "invalid_input")
    r = api.record_edit_po(inv.id, 1, "4500111222", "10.00")
    assert r["po_lines"][0]["po"] == "4500111222" and r["po_lines"][0]["amount"] == "10.00"


def _non_po(world):
    inv = ready(world)
    world.store.update_invoice(inv.id, {"pr_po": "No", "amount": Decimal("1000.00"),
                                        "gl": "600100", "cost_center": "CC-1001"}, by=USER)
    world.store.set_lines(inv.id, [], by=USER)
    return inv


def test_gl_lines_must_add_up_before_they_can_be_copied(api, world):
    inv = _non_po(world)
    e = api.record_entry(inv.id)
    assert e["mode"] == "gl" and e["gl_totals"]["adds_up"] is True
    assert e["gl_lines"][0]["gl"] == "600100"
    lines = [{"gl": "600100", "amount": "600.00", "text": "A", "cost_center": "CC-1001",
              "assignment": "", "tax": ""},
             {"gl": "600200", "amount": "300.10", "text": "B", "cost_center": "", "assignment": "x",
              "tax": ""}]
    e = api.record_save_gl(inv.id, lines)
    assert e["gl_saved"] is True and e["gl_totals"] == {
        "total": "1000.00", "allocated": "900.10", "left": "99.90", "adds_up": False}
    lines[1]["amount"] = "400.00"
    assert api.record_save_gl(inv.id, lines)["gl_totals"]["adds_up"] is True
    assert is_error(api.record_save_gl(inv.id, []), "invalid_input")
    assert is_error(api.record_save_gl(inv.id, [{"amount": "1.234"}]), "invalid_input")
    assert is_error(api.record_save_gl(inv.id, "x"), "invalid_input")
    assert len(world.store.records("record", "gl_lines", key=str(inv.id), latest_only=False)) == 2


# -- Confirm Recorded -----------------------------------------------------------------------

def confirm(api, inv, number="5500000758", **kw):
    return api.record_confirm(inv.id, number, USER, "2026-11-23", **kw)


def test_confirm_records_stamps_keeps_the_original_and_moves(api, world):
    inv = ready(world)
    src = pdf_of(world, inv)
    original = src.read_bytes()
    r = confirm(api, inv)
    assert r["sap_doc"] == "5500000758" and r["stamped"] is True
    assert not src.exists()
    now = world.store.get_invoice(inv.id)
    assert now.status == Status.RECORDED and now.sap_doc == "5500000758"
    assert now.recorder == USER and now.date_recorded == TODAY
    assert len(now.documents) == 1
    moved = world.config.sandbox_root.joinpath(*now.documents[0].path.split("/"))
    assert moved.parent.name == "2 Awaiting Payment" and moved.name == src.name
    info = stamp_of(moved)
    assert info.sap_doc == "5500000758" and info.sap_payment is None
    assert now.documents[0].sha256 == filing_ops.sha256(moved.read_bytes())
    kept = list((world.config.automation_dir / "AP App" / "Originals").glob("*.pdf"))
    assert [k.read_bytes() for k in kept] == [original]
    ledger = Ledger(filing_ops.agent_store(world.config))
    assert any(a.kind == "app_move" and a.phase == "done" for a in ledger.actions("app_move"))
    hist = world.store.history(inv.id)
    assert {h.field for h in hist if h.by == USER} >= {"sap_doc", "recorder", "date_recorded",
                                                       "document", "status"}
    assert r["next_id"] != inv.id


def test_confirm_checks_the_number_and_the_person(api, world):
    inv = ready(world)
    assert is_error(confirm(api, inv, "55000"), "invalid_number")
    assert is_error(confirm(api, inv, "55000007x8"), "invalid_number")
    assert is_error(api.record_confirm(inv.id, "5500000758", "", "2026-11-23"), "invalid_input")
    assert is_error(api.record_confirm(inv.id, "5500000758", USER, "31/11/2026"), "invalid_input")
    assert is_error(api.record_confirm("1", "5500000758", USER, "2026-11-23"), "invalid_input")
    assert world.store.get_invoice(inv.id).status == Status.READY
    assert pdf_of(world, inv).exists()


def test_a_number_not_starting_5500_warns_and_then_goes_through_unstamped(api, world):
    inv = ready(world)
    r = confirm(api, inv, "1234567890")
    assert is_error(r, "warning") and "5500" in r["error"]["message"]
    assert world.store.get_invoice(inv.id).status == Status.READY
    r = confirm(api, inv, "1234567890", accept_warning=True)
    assert r["stamped"] is False and r["warning"]
    now = world.store.get_invoice(inv.id)
    assert now.status == Status.RECORDED
    moved = world.config.sandbox_root.joinpath(*now.documents[0].path.split("/"))
    assert stamp_of(moved).sap_doc is None  # the engine only stamps 5500 numbers


def test_a_number_already_on_another_invoice_is_refused(api, world):
    a, b = same_company(world)
    confirm(api, a)
    r = confirm(api, b)
    assert is_error(r, "duplicate_number")
    assert world.store.get_invoice(b.id).status == Status.READY


def test_only_a_ready_invoice_can_be_recorded(api, world):
    pending = world.store.list_invoices(statuses=[Status.PENDING])[0]
    assert is_error(confirm(api, pending), "not_ready")
    done = world.store.list_invoices(statuses=[Status.RECORDED])[0]
    assert is_error(confirm(api, done), "not_ready")


def test_a_clash_at_the_target_changes_nothing(api, world):
    inv = ready(world)
    src = pdf_of(world, inv)
    before = src.read_bytes()
    target = record_service.awaiting_folder(world.config, inv.company) / src.name
    target.write_bytes(b"someone else's file")
    r = confirm(api, inv)
    assert is_error(r, "name_taken")
    assert src.read_bytes() == before and target.read_bytes() == b"someone else's file"
    assert world.store.get_invoice(inv.id).status == Status.READY
    assert stamp_of(src).sap_doc is None


def test_a_missing_awaiting_folder_is_not_made(api, world):
    inv = ready(world)
    folder = record_service.awaiting_folder(world.config, inv.company)
    other = folder.with_name("renamed away")
    folder.rename(other)
    r = confirm(api, inv)
    assert is_error(r, "no_folder") and not folder.exists()
    assert world.store.get_invoice(inv.id).status == Status.READY


def test_a_locked_pdf_is_a_sentence_and_changes_nothing(api, world, monkeypatch):
    inv = ready(world)

    def busy(*a, **k):
        raise FileBusyError("locked")
    monkeypatch.setattr(filing_ops, "read_pdf_file", busy)
    r = confirm(api, inv)
    assert is_error(r, "busy") and "locked" in r["error"]["message"]
    assert world.store.get_invoice(inv.id).status == Status.READY
    assert not list((world.config.automation_dir / "AP App").glob("Originals/*"))


def test_a_locked_move_leaves_a_stamped_pdf_and_confirming_again_finishes(api, world,
                                                                         monkeypatch):
    inv = ready(world)
    real = filing_ops._rename_new

    def busy(*a, **k):
        raise FileBusyError("locked")
    monkeypatch.setattr(filing_ops, "_rename_new", busy)
    r = confirm(api, inv)
    assert is_error(r, "busy")
    src = pdf_of(world, inv)
    assert src.exists() and stamp_of(src).sap_doc == "5500000758"
    assert world.store.get_invoice(inv.id).status == Status.READY
    monkeypatch.setattr(filing_ops, "_rename_new", real)
    r = confirm(api, inv)
    assert r["stamped"] is True and not src.exists()
    now = world.store.get_invoice(inv.id)
    assert now.status == Status.RECORDED and len(now.documents) == 1


def test_the_stamp_check_failing_changes_nothing(api, world, monkeypatch):
    inv = ready(world)
    src = pdf_of(world, inv)
    before = src.read_bytes()
    monkeypatch.setattr("ap.stamp.verify_stamp", lambda *a, **k: ("the check failed",))
    r = confirm(api, inv)
    assert is_error(r, "stamp_failed") and "check" in r["error"]["message"]
    assert src.read_bytes() == before
    assert world.store.get_invoice(inv.id).status == Status.READY
    assert not list(src.parent.glob("*.tmp"))


def test_a_number_already_on_the_pdf_is_never_replaced(api, world):
    inv = ready(world)
    confirm(api, inv)
    assert api.record_undo(inv.id)["undone"]
    other = confirm(api, inv, "5500000999")
    assert is_error(other, "stamp_failed") and "never replaced" in other["error"]["message"]
    assert world.store.get_invoice(inv.id).status == Status.READY


def test_a_crash_between_stamp_and_move_is_finished_by_confirming_again(api, world, monkeypatch):
    inv = ready(world)

    def boom(*a, **k):
        raise RuntimeError("power cut")
    real = filing_ops.move_pdf
    monkeypatch.setattr(filing_ops, "move_pdf", boom)
    assert is_error(confirm(api, inv), "failed")
    src = pdf_of(world, inv)
    assert stamp_of(src).sap_doc == "5500000758"
    assert world.store.get_invoice(inv.id).status == Status.READY
    monkeypatch.setattr(filing_ops, "move_pdf", real)
    assert confirm(api, inv)["sap_doc"] == "5500000758"
    assert world.store.get_invoice(inv.id).status == Status.RECORDED


def test_a_crash_after_the_move_before_the_record_is_finished_by_confirming_again(
        api, world, monkeypatch):
    inv = ready(world)
    src = pdf_of(world, inv)
    real = world.store.replace_document

    def boom(*a, **k):
        raise RuntimeError("power cut")
    monkeypatch.setattr(world.store, "replace_document", boom)
    r = confirm(api, inv)
    assert is_error(r, "unfinished") and "confirm again" in r["error"]["message"]
    now = world.store.get_invoice(inv.id)
    assert now.status == Status.READY and now.sap_doc is None  # the transaction rolled back
    assert not src.exists()
    monkeypatch.setattr(world.store, "replace_document", real)
    r = confirm(api, inv)
    assert r["sap_doc"] == "5500000758"
    now = world.store.get_invoice(inv.id)
    assert now.status == Status.RECORDED and len(now.documents) == 1
    assert world.config.sandbox_root.joinpath(*now.documents[0].path.split("/")).exists()


def test_a_changed_pdf_is_refused(api, world):
    inv = ready(world)
    src = pdf_of(world, inv)
    with src.open("ab") as fh:
        fh.write(b"\n% changed by somebody\n")
    assert is_error(confirm(api, inv), "changed")
    assert world.store.get_invoice(inv.id).status == Status.READY


def test_a_missing_pdf_is_refused(api, world):
    inv = ready(world)
    src = pdf_of(world, inv)
    src.rename(src.with_name("elsewhere.pdf"))
    assert is_error(confirm(api, inv), "missing")


def test_the_move_never_overwrites(tmp_path):
    a, b = tmp_path / "a.pdf", tmp_path / "b.pdf"
    a.write_bytes(b"A")
    b.write_bytes(b"B")
    with pytest.raises(FileExistsError):
        filing_ops._rename_new(a, b)
    assert a.read_bytes() == b"A" and b.read_bytes() == b"B"
    c = tmp_path / "c.pdf"
    filing_ops._rename_new(a, c)
    assert not a.exists() and c.read_bytes() == b"A"
    assert os.listdir(tmp_path)


# -- Undo -----------------------------------------------------------------------------------

def test_undo_puts_the_record_and_the_file_back_and_keeps_the_stamp(api, world):
    inv = ready(world)
    src = pdf_of(world, inv)
    confirm(api, inv)
    r = api.record_undo(inv.id)
    assert r == {"undone": True, "stamp_stays": True, "pending": False}
    now = world.store.get_invoice(inv.id)
    assert now.status == Status.READY
    assert (now.sap_doc, now.recorder, now.date_recorded) == (None, None, None)
    assert len(now.documents) == 1 and pdf_of(world, now) == src and src.exists()
    assert stamp_of(src).sap_doc == "5500000758"  # a stamp cannot be removed without overwriting
    note = [h for h in world.store.history(inv.id) if h.action.value == "status"][-1].note
    assert "stamp stays" in note
    assert list((world.config.automation_dir / "AP App" / "Originals").glob("*.pdf"))
    assert is_error(api.record_undo(inv.id), "nothing_to_undo")
    # and it can be recorded again with the same number
    assert confirm(api, inv)["stamped"] is True
    assert world.store.get_invoice(inv.id).status == Status.RECORDED


def test_undo_after_a_later_change_is_refused(api, world):
    inv = ready(world)
    confirm(api, inv)
    world.store.update_invoice(inv.id, {"sap_doc": "5500000777"}, by=USER)
    assert is_error(api.record_undo(inv.id), "changed_since")
    world.store.update_invoice(inv.id, {"sap_doc": "5500000758"}, by=USER)
    world.store.set_status(inv.id, Status.PAID, by=USER)
    assert is_error(api.record_undo(inv.id), "moved_on")
    assert world.store.get_invoice(inv.id).status == Status.PAID


def test_undo_when_the_pdf_changed_or_the_source_name_is_taken(api, world):
    inv = ready(world)
    src = pdf_of(world, inv)
    confirm(api, inv)
    src.write_bytes(b"someone else's file")
    r = api.record_undo(inv.id)
    assert is_error(r, "name_taken") and src.read_bytes() == b"someone else's file"
    assert world.store.get_invoice(inv.id).status == Status.RECORDED
    moved = pdf_of(world, world.store.get_invoice(inv.id))
    with moved.open("ab") as fh:
        fh.write(b"\n% changed\n")
    assert is_error(api.record_undo(inv.id), "changed_since")


# -- the batch ------------------------------------------------------------------------------

def _line(inv, number, vendor=None, inv_no=None):
    return f"{number} RE 08/03/2026 {vendor or inv.vendor_name} Inv. {inv_no or inv.invoice_number}"


def test_batch_pairs_by_vendor_and_exact_invoice_number(api, world):
    a, b = ready(world, 0), ready(world, 1)
    text = "\n".join([
        _line(a, "5500000758", vendor=a.vendor_name.upper().replace(" ", "  ")),
        _line(b, "5500000759"),
        _line(a, "5500000760", inv_no="NOPE"),
        "5500000761 RE 08/03/2026 Nobody Ltd Inv. 1",
        "rubbish",
        "",
    ])
    r = api.record_batch_pair(text)
    status = [p["status"] for p in r["pairs"]]
    assert status == ["matched", "matched", "not_found", "not_found", "not_read"]
    assert r["pairs"][0]["invoice_id"] == a.id and r["matched"] == 2 and r["not_paired"] == 3
    assert world.store.get_invoice(a.id).status == Status.READY  # pairing changes nothing
    near = api.record_batch_pair(_line(a, "5500000758", inv_no=a.invoice_number + "0"))
    assert near["pairs"][0]["status"] == "not_found"  # the number is exact, never guessed


def test_batch_never_guesses_two_lines_for_one_invoice_or_a_number_twice(api, world):
    a, b = same_company(world)
    r = api.record_batch_pair("\n".join([_line(a, "5500000758"), _line(a, "5500000759")]))
    assert [p["status"] for p in r["pairs"]] == ["ambiguous", "ambiguous"]
    r = api.record_batch_pair("\n".join([_line(a, "5500000758"), _line(b, "5500000758")]))
    assert [p["status"] for p in r["pairs"]] == ["ambiguous", "ambiguous"]


def test_batch_flags_an_invoice_that_is_already_recorded(api, world):
    done = world.store.list_invoices(statuses=[Status.RECORDED])[0]
    r = api.record_batch_pair(_line(done, "5500000800"))
    assert r["pairs"][0]["status"] == "already_recorded"
    a, b = same_company(world)
    confirm(api, a)
    r = api.record_batch_pair(_line(b, "5500000758"))  # that number is on a, same company
    assert r["pairs"][0]["status"] == "already_recorded"


def test_batch_confirm_all_records_each_pair(api, world):
    a, b = ready(world, 0), ready(world, 1)
    text = "\n".join([_line(a, "5500000758"), _line(b, "5500000759"),
                      "5500000761 RE 08/03/2026 Nobody Ltd Inv. 1"])
    r = api.record_batch_confirm(text, USER, "2026-11-23")
    assert (r["recorded"], r["failed"]) == (2, 0)
    for inv, number in ((a, "5500000758"), (b, "5500000759")):
        now = world.store.get_invoice(inv.id)
        assert now.status == Status.RECORDED and now.sap_doc == number
        moved = world.config.sandbox_root.joinpath(*now.documents[0].path.split("/"))
        assert stamp_of(moved).sap_doc == number
    again = api.record_batch_confirm(text, USER, "2026-11-23")
    assert again["recorded"] == 0 and again["failed"] == 0  # already recorded: nothing is redone


def test_batch_reports_one_that_fails_and_goes_on(api, world):
    a, b = ready(world, 0), ready(world, 1)
    target = record_service.awaiting_folder(world.config, a.company) / pdf_of(world, a).name
    target.write_bytes(b"in the way")
    r = api.record_batch_confirm("\n".join([_line(a, "5500000758"), _line(b, "5500000759")]),
                                 USER, "2026-11-23")
    assert (r["recorded"], r["failed"]) == (1, 1)
    assert world.store.get_invoice(a.id).status == Status.READY
    assert world.store.get_invoice(b.id).status == Status.RECORDED
    assert is_error(api.record_batch_pair("x" * 300_000))
    assert is_error(api.record_batch_confirm("x", "", "2026-11-23"), "invalid_input")


# -- Pending Match / Matched ----------------------------------------------------------------

def test_recorded_invoices_read_matched_when_the_export_shows_the_number(api, world):
    shown = [i for i in world.store.list_invoices(statuses=[Status.RECORDED])]
    posted, loaded = record_service.vendor_items_state(world.config)
    assert loaded is True
    states = {record_service.sap_status(i, posted) for i in shown}
    assert states == {"Matched", "Pending Match"}
    inv = ready(world)
    confirm(api, inv)
    e = api.record_entry(inv.id)
    assert e["sap_status"] == "Pending Match" and e["sap_doc"] == "5500000758"


def test_without_an_export_everything_is_pending_match_with_a_hint(api, world):
    for f in world.config.sap_exports_dir.glob("*.xlsx"):
        f.rename(f.with_suffix(".bak"))
    posted, loaded = record_service.vendor_items_state(world.config)
    assert posted == set() and loaded is False
    inv = world.store.list_invoices(statuses=[Status.RECORDED])[0]
    assert record_service.sap_status(inv, posted) == "Pending Match"
    assert "No Vendor Items export" in record_service.NO_EXPORT_HINT


def test_replace_document_supersedes_and_keeps_the_old_one(world):
    from ap.record import DocumentFields

    inv = ready(world)
    old = inv.documents[0]
    new = DocumentFields(path="somewhere/new.pdf", sha256="a" * 64, size=1)
    now = world.store.replace_document(inv.id, new, by=USER, note="moved")
    assert [d.path for d in now.documents] == ["somewhere/new.pdf"]
    hist = [h for h in world.store.history(inv.id) if h.action.value == "document"][-1]
    assert hist.old == old.path and hist.new == "somewhere/new.pdf" and hist.note == "moved"
    rows = world.store._conn.execute(
        "SELECT path, superseded_by FROM documents WHERE invoice_id = ?", (inv.id,)).fetchall()
    assert {r["path"]: r["superseded_by"] for r in rows}[old.path] == USER


# -- review fixes ---------------------------------------------------------------------------

def _hand_file(world, inv, data: bytes):
    """The PDF gone from To Record and some other file under the same name in Awaiting
    Payment (what a half-finished confirm looks like, but not this invoice's file)."""
    src = pdf_of(world, inv)
    target = record_service.awaiting_folder(world.config, inv.company) / src.name
    src.rename(src.with_name("moved-away.pdf"))
    target.write_bytes(data)
    return target


def test_a_resume_never_adopts_a_file_that_is_not_this_invoices(api, world):
    inv = ready(world)
    data = pdf_of(world, inv).read_bytes()
    target = _hand_file(world, inv, data + b"\n% hand filed, unstamped\n")
    assert is_error(confirm(api, inv), "name_taken")
    assert world.store.get_invoice(inv.id).status == Status.READY
    assert target.exists()


def test_a_resume_for_a_number_that_cannot_be_stamped_needs_the_same_bytes(api, world):
    inv = ready(world)
    original = pdf_of(world, inv).read_bytes()
    target = _hand_file(world, inv, original + b"\n% another invoice's file\n")
    r = confirm(api, inv, "1234567890", accept_warning=True)
    assert is_error(r) and world.store.get_invoice(inv.id).status == Status.READY
    target.write_bytes(original)  # the very same file: now it is finished
    r = confirm(api, inv, "1234567890", accept_warning=True)
    assert r["stamped"] is False
    assert world.store.get_invoice(inv.id).status == Status.RECORDED


def test_a_resume_records_stamped_from_what_was_read(api, world):
    inv = ready(world)
    src = pdf_of(world, inv)
    confirm(api, inv)
    api.record_undo(inv.id)
    assert stamp_of(src).sap_doc == "5500000758"
    assert confirm(api, inv)["stamped"] is True


def test_a_different_number_on_the_pdf_is_refused_even_when_the_new_one_is_not_stampable(
        api, world):
    inv = ready(world)
    confirm(api, inv)
    api.record_undo(inv.id)  # the stamp 5500000758 stays on the PDF
    r = confirm(api, inv, "1234567890", accept_warning=True)
    assert is_error(r, "stamp_failed") and "never replaced" in r["error"]["message"]
    assert world.store.get_invoice(inv.id).status == Status.READY


def test_undo_stopped_after_the_move_back_is_finished_by_undoing_again(api, world, monkeypatch):
    inv = ready(world)
    src = pdf_of(world, inv)
    confirm(api, inv)
    real = world.store.replace_document

    def boom(*a, **k):
        raise RuntimeError("power cut")
    monkeypatch.setattr(world.store, "replace_document", boom)
    r = api.record_undo(inv.id)
    assert is_error(r, "unfinished") and "again" in r["error"]["message"]
    assert src.exists()  # the file is already back
    assert world.store.get_invoice(inv.id).status == Status.RECORDED  # the record rolled back
    monkeypatch.setattr(world.store, "replace_document", real)
    assert api.record_undo(inv.id)["undone"] is True
    now = world.store.get_invoice(inv.id)
    assert now.status == Status.READY and pdf_of(world, now) == src


def test_a_folder_that_is_a_link_is_refused_and_nothing_is_changed(api, world, tmp_path):
    inv = ready(world)
    src = pdf_of(world, inv)
    before = src.read_bytes()
    folder = record_service.awaiting_folder(world.config, inv.company)
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    folder.rename(folder.with_name("moved aside"))
    folder.symlink_to(outside, target_is_directory=True)
    r = confirm(api, inv)
    assert is_error(r, "refused") and "link" in r["error"]["message"]
    assert src.read_bytes() == before and not list(outside.iterdir())
    assert world.store.get_invoice(inv.id).status == Status.READY


def test_a_ledger_that_cannot_be_read_is_a_sentence(api, world):
    inv = ready(world)
    agent = world.config.agent_state_dir
    agent.mkdir(parents=True, exist_ok=True)
    (agent / "ledger.jsonl").write_bytes(b'{"seq": 1, "phase": "done", "action": "x"}\n')
    r = confirm(api, inv)
    assert is_error(r, "ledger") and "ledger" in r["error"]["message"]
    assert world.store.get_invoice(inv.id).status == Status.READY


def test_if_the_old_name_cannot_be_dropped_the_sentence_says_both_names(
        tmp_path, world, monkeypatch):
    inv = ready(world)
    src = pdf_of(world, inv)
    dst = record_service.awaiting_folder(world.config, inv.company) / src.name

    def no_unlink(path, *a, **k):
        raise PermissionError("busy")
    monkeypatch.setattr(filing_ops.os, "unlink", no_unlink)
    if os.name == "nt":  # pragma: no cover - the link and unlink only happen elsewhere
        pytest.skip("POSIX only")
    sha = filing_ops.sha256(src.read_bytes())
    with pytest.raises(filing_ops.StepError) as exc:
        filing_ops.move_pdf(world.config, inv.documents[0].path,
                            filing_ops.rel_path(world.config, dst), sha, "test")
    assert "both names" in str(exc.value)


def test_the_same_sap_number_may_be_on_invoices_of_two_companies_not_one(api, world):
    same = [i for i in world.store.list_invoices(statuses=[Status.READY])]
    by_company = {}
    for i in same:
        by_company.setdefault(i.company, []).append(i)
    companies = [c for c, v in by_company.items()]
    assert len(companies) >= 2
    a, b = by_company[companies[0]][0], by_company[companies[1]][0]
    assert confirm(api, a)["sap_doc"] == "5500000758"
    assert confirm(api, b)["sap_doc"] == "5500000758"  # another company code: SAP numbers repeat
    if len(by_company[companies[0]]) > 1:
        c = by_company[companies[0]][1]
        assert is_error(confirm(api, c), "duplicate_number")


def test_the_batch_keys_a_sap_number_on_the_company(api, world):
    by_company = {}
    for i in world.store.list_invoices(statuses=[Status.READY]):
        by_company.setdefault(i.company, i)
    a, b = list(by_company.values())[:2]
    r = api.record_batch_pair("\n".join([_line(a, "5500000758"), _line(b, "5500000758")]))
    assert [p["status"] for p in r["pairs"]] == ["matched", "matched"]


def test_batch_vendor_names_ignore_spaces_and_punctuation_but_never_the_number(api, world):
    a = ready(world)
    world.store.update_invoice(a.id, {"invoice_number": "5674"}, by=USER)
    name = a.vendor_name.replace(" ", "").replace(".", "")
    r = api.record_batch_pair(_line(a, "5500000758", vendor=name, inv_no="5674"))
    assert r["pairs"][0]["status"] == "matched"
    r = api.record_batch_pair(_line(a, "5500000758", vendor=name, inv_no="5675"))
    assert r["pairs"][0]["status"] == "not_found"


def test_the_batch_stops_when_a_confirm_was_left_unfinished(api, world, monkeypatch):
    a, b = ready(world, 0), ready(world, 1)

    def boom(*a, **k):
        raise RuntimeError("power cut")
    monkeypatch.setattr(world.store, "replace_document", boom)
    r = api.record_batch_confirm("\n".join([_line(a, "5500000758"), _line(b, "5500000759")]),
                                 USER, "2026-11-23")
    assert len(r["results"]) == 1 and r["failed"] == 1
    assert world.store.get_invoice(b.id).status == Status.READY
    assert pdf_of(world, b).exists() and stamp_of(pdf_of(world, b)).sap_doc is None


def test_editing_what_the_gr_depends_on_sets_the_invoice_to_pending(api, world):
    inv = ready(world)
    r = api.record_edit(inv.id, "amount", "999.99")
    assert r["invoice"]["status"] == "Pending" and r["can_record"] is False
    now = world.store.get_invoice(inv.id)
    assert now.status == Status.PENDING
    assert any("Changed after it was Ready" in (f.note or "") for f in now.flags)
    status = [h for h in world.store.history(inv.id) if h.action.value == "status"][-1]
    assert status.by == "AP" and status.new == "Pending"
    assert inv.id not in [x["id"] for x in api.record_list()["invoices"]]


def test_editing_something_else_or_not_changing_it_keeps_the_invoice_ready(api, world):
    inv = ready(world)
    api.record_edit(inv.id, "invoice_number", "ABC-1")
    api.record_edit(inv.id, "amount", str(inv.amount))  # the same value
    api.record_edit_po(inv.id, 1, inv.lines[0].po, str(inv.lines[0].amount))
    assert world.store.get_invoice(inv.id).status == Status.READY
    api.record_edit(inv.id, "company", inv.company)
    assert world.store.get_invoice(inv.id).status == Status.READY


@pytest.mark.parametrize("field,value", [("company", "1279"), ("vendor_id", "999999"),
                                         ("currency", "CAD")])
def test_editing_company_vendor_or_currency_sets_pending(api, world, field, value):
    inv = next(i for i in world.store.list_invoices(statuses=[Status.READY])
               if getattr(i, field) != value)
    api.record_edit(inv.id, field, value)
    assert world.store.get_invoice(inv.id).status == Status.PENDING


def test_editing_a_po_line_sets_pending(api, world):
    inv = ready(world)
    r = api.record_edit_po(inv.id, 1, "4500111222", str(inv.lines[0].amount))
    assert r["invoice"]["status"] == "Pending"
    assert world.store.get_invoice(inv.id).status == Status.PENDING


def test_undo_restores_ready_only_if_nothing_the_gr_depends_on_changed(api, world):
    a, b = ready(world, 0), ready(world, 1)
    confirm(api, a)
    confirm(api, b, "5500000759")
    world.store.update_invoice(b.id, {"amount": Decimal("1.00")}, by=USER)
    assert api.record_undo(a.id)["undone"] is True
    assert world.store.get_invoice(a.id).status == Status.READY
    assert api.record_undo(b.id)["undone"] is True
    now = world.store.get_invoice(b.id)
    assert now.status == Status.PENDING
    assert any("Changed after it was Ready" in (f.note or "") for f in now.flags)


def test_the_entry_rules_are_data():
    rules = record_service.load_sap_entry()
    assert [b.key for b in rules.box][0] == "company_code"
    assert [c.key for c in rules.gl_column] == [
        "gl", "amount", "text", "cost_center", "assignment", "tax"]
