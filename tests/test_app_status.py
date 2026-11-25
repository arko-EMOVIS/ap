"""Statuses set by hand (Decisions 48) on the made-up demo world (the company folders): the
history entry (by the person, "Set by hand" and the note), refused input, the PDF moved to the
status's folder only inside the layout (never overwriting, ledger before and after), and
Undo putting status and file back."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from ap.app import demo, record_service
from ap.app.bridge import Api
from ap.record import Status

TODAY = date(2026, 11, 23)
USER = demo.DEFAULT_USER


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


def err(r, code=None):
    assert "error" in r, r
    if code:
        assert r["error"]["code"] == code, r
    return r["error"]["message"]


def with_pdf(world, status):
    for inv in sorted(world.store.list_invoices(statuses=[status]), key=lambda i: i.id):
        if len(inv.documents) == 1 and pdf_of(world, inv).is_file():
            return inv
    raise AssertionError(f"no {status} invoice with a PDF in the demo")


def pdf_of(world, inv):
    return world.config.sandbox_root.joinpath(*inv.documents[0].path.split("/"))


def last_status(r):
    return [h for h in r["history"] if h["action"] == "status"][-1]


def test_ready_by_hand_is_written_with_the_person_and_the_note(api, world):
    inv = with_pdf(world, Status.PENDING)
    where = pdf_of(world, inv)
    r = api.set_status_by_hand(inv.id, "Ready to Record", "  approved   by phone ")
    assert r["invoice"]["status"] == "Ready to Record"
    h = last_status(r)
    assert (h["old"], h["new"], h["by"]) == ("Pending", "Ready to Record", USER)
    assert h["note"] == "Set by hand: approved by phone"
    assert r["done"] == {"status": "Ready to Record", "moved_to": None}  # in 1 To Record already
    assert where.is_file()
    rec = world.store.records("edit", "status_by_hand", key=str(inv.id))[-1]
    assert rec.by == USER and rec.data["from_status"] == "Pending"
    r2 = api.set_status_by_hand(inv.id, "Pending")
    assert last_status(r2)["note"] == "Set by hand"


def test_recorded_by_hand_moves_the_pdf_and_undo_moves_it_back(api, world):
    inv = with_pdf(world, Status.READY)
    src = pdf_of(world, inv)
    data = src.read_bytes()
    r = api.set_status_by_hand(inv.id, "Recorded", "recorded in SAP last week")
    assert r["done"]["moved_to"] == "2 Awaiting Payment", r
    dst = record_service.awaiting_folder(world.config, inv.company) / src.name
    assert dst.read_bytes() == data and not src.exists()  # moved, not changed or copied
    doc = world.store.get_invoice(inv.id).documents[0]
    assert doc.path == dst.relative_to(world.config.sandbox_root).as_posix()
    ledger = (world.config.agent_state_dir / "ledger.jsonl").read_text(encoding="utf-8")
    assert "status set by hand: Recorded" in ledger and '"phase": "done"' in ledger
    u = api.undo_status_by_hand(inv.id)
    assert u["invoice"]["status"] == "Ready to Record"
    assert u["done"]["moved_to"] == src.parent.name
    assert src.read_bytes() == data and not dst.exists()
    assert last_status(u)["note"] == "Set by hand undone" and last_status(u)["by"] == USER
    err(api.undo_status_by_hand(inv.id), "nothing_to_undo")


def test_without_move_only_the_status_changes(api, world):
    inv = with_pdf(world, Status.READY)
    src = pdf_of(world, inv)
    r = api.set_status_by_hand(inv.id, "Recorded", None, False)
    assert r["done"] == {"status": "Recorded", "moved_to": None} and src.is_file()
    assert api.undo_status_by_hand(inv.id)["invoice"]["status"] == "Ready to Record"


def test_paid_leaves_the_pdf_in_the_company_folders_and_void_is_refused(api, world):
    inv = with_pdf(world, Status.READY)
    src = pdf_of(world, inv)
    r = api.set_status_by_hand(inv.id, "Paid")
    assert r["done"] == {"status": "Paid", "moved_to": None} and src.is_file()
    assert "Void Invoice" in err(api.set_status_by_hand(inv.id, "Void", "duplicate"),
                                 "use_void")
    assert world.store.get_invoice(inv.id).status == Status.PAID and src.is_file()


def test_a_name_taken_in_the_target_is_refused_and_nothing_changes(api, world):
    inv = with_pdf(world, Status.READY)
    src = pdf_of(world, inv)
    target = record_service.awaiting_folder(world.config, inv.company) / src.name
    target.write_bytes(b"%PDF-1.4 someone else's")
    err(api.set_status_by_hand(inv.id, "Recorded"), "name_taken")
    assert target.read_bytes() == b"%PDF-1.4 someone else's" and src.is_file()
    assert world.store.get_invoice(inv.id).status == Status.READY


def test_a_changed_pdf_is_not_moved(api, world):
    inv = with_pdf(world, Status.READY)
    src = pdf_of(world, inv)
    with src.open("ab") as fh:
        fh.write(b"\n% changed")
    err(api.set_status_by_hand(inv.id, "Recorded"), "changed")
    assert src.is_file() and world.store.get_invoice(inv.id).status == Status.READY


def test_undo_is_refused_once_the_invoice_moved_on(api, world):
    inv = with_pdf(world, Status.PENDING)
    api.set_status_by_hand(inv.id, "Ready to Record")
    api.void_invoice(inv.id, "not ours")
    err(api.undo_status_by_hand(inv.id), "moved_on")


@pytest.mark.parametrize("args, code", [
    ((None, "Paid"), "invalid_input"),
    ((0, "Paid"), "invalid_input"),
    (("1", "Paid"), "invalid_input"),
    ((99999, "Paid"), "not_found"),
    ((1, "Done"), "invalid_input"),
    ((1, None), "invalid_input"),
    ((1, "Paid", "x" * 501), "invalid_input"),
    ((1, "Paid", 5), "invalid_input"),
    ((1, "Paid", None, "yes"), "invalid_input"),
])
def test_bad_input_is_refused(api, args, code):
    err(api.set_status_by_hand(*args), code)


def test_the_same_status_is_refused(api, world):
    inv = with_pdf(world, Status.PENDING)
    err(api.set_status_by_hand(inv.id, "pending"), "already")


def test_no_database():
    api = Api(today=lambda: TODAY)
    err(api.set_status_by_hand(1, "Paid"), "no_database")
    err(api.undo_status_by_hand(1), "no_database")
