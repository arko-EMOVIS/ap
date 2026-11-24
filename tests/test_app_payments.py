"""Payments: the list, the vendor folder rule, Confirm Paid and Undo with every failure path
(no folder, clash, locked file, stamp check failing, a crash between steps, undo after a later
change). Made-up demo world in tmp_path."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from ap.app import demo, filing_ops, payments_service
from ap.app.bridge import Api
from ap.io.files import FileBusyError
from ap.record import Status
from ap.stamp import read_stamp

TODAY = date(2026, 11, 23)
USER = "Pat Example"
NUMBER = "1500000321"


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


def rows(api):
    return {r["id"]: r for r in api.payments_list()["invoices"]}


def pick(api, state, company=None):
    for r in api.payments_list()["invoices"]:
        if r["folder"]["state"] == state and (company is None or r["company"] == company):
            return r
    raise AssertionError(f"no recorded invoice with folder state {state}")


def pdf_of(world, inv):
    return world.config.sandbox_root.joinpath(*inv.documents[0].path.split("/"))


def is_error(r, code=None):
    return "error" in r and (code is None or r["error"]["code"] == code)


def pay(api, inv_id, number=NUMBER, **kw):
    return api.payments_pay([inv_id], "2026-11-23", USER, number, **kw)


# -- the list -------------------------------------------------------------------------------

def test_list_is_recorded_invoices_oldest_first_with_match_and_folder_state(api, world):
    data = api.payments_list()
    inv = data["invoices"]
    assert len(inv) == 14 and {r["status"] for r in inv} == {"Recorded"}
    recorded = [r["date_recorded"] for r in inv]
    assert recorded == sorted(recorded)
    assert {r["sap_status"] for r in inv} == {"Matched", "Pending Match"}
    assert {r["folder"]["state"] for r in inv} == {"ready", "confirm", "needed"}
    assert data["vendor_items_loaded"] is True and data["hint"] is None
    assert data["payment_date"] == "2026-11-23" and data["paid_by"] == USER
    assert data["paid_by_choices"] == [USER, "AUTOPAY"]
    assert all(r["status"] == "Paid" for r in data["paid"]) and data["paid"]
    assert data["counts"]["matched"] + data["counts"]["pending"] == 14


def test_without_an_export_everything_is_pending_match_with_a_hint(api, world):
    for f in world.config.sap_exports_dir.glob("*.xlsx"):
        f.rename(f.with_suffix(".bak"))
    data = api.payments_list()
    assert {r["sap_status"] for r in data["invoices"]} == {"Pending Match"}
    assert "Vendor Items" in data["hint"]


def test_no_database_and_bad_input():
    api = Api(today=lambda: TODAY)
    assert is_error(api.payments_list(), "no_database")
    assert is_error(api.payments_pay([1], "2026-11-23", USER, NUMBER), "no_database")
    assert is_error(api.payments_undo(1), "no_database")


def test_bad_input_is_a_sentence(api):
    assert is_error(api.payments_pay([], "2026-11-23", USER, NUMBER), "invalid_input")
    assert is_error(api.payments_pay("x", "2026-11-23", USER, NUMBER), "invalid_input")
    assert is_error(api.payments_pick_folder(1, ""), "invalid_input")
    assert is_error(api.payments_folder("x"), "invalid_input")
    assert is_error(api.payments_undo(0), "invalid_input")
    assert is_error(api.payments_folder(99999), "not_found")


# -- Confirm Paid ---------------------------------------------------------------------------

def test_pay_stamps_the_payment_and_files_it_by_vendor_year_and_month(api, world):
    row = pick(api, "ready", "1391")
    inv = world.store.get_invoice(row["id"])
    src = pdf_of(world, inv)
    r = pay(api, inv.id)
    assert r["paid"] == 1 and r["results"][0]["ok"] and r["results"][0]["stamped"] is True
    now = world.store.get_invoice(inv.id)
    assert now.status == Status.PAID and now.sap_payment == NUMBER
    assert now.paid_by == USER and now.payment_date == TODAY
    assert len(now.documents) == 1 and not src.exists()
    path = pdf_of(world, now)
    vendor_files = path.parents[2]
    assert path.parts[-4] == row["folder"]["folder"]
    assert path.parent.name == "11 2026" and path.parent.parent.name == "2026"
    assert vendor_files.name == row["folder"]["folder"]
    info = read_stamp(path.read_bytes())
    assert info.sap_doc == inv.sap_doc and info.sap_payment == NUMBER
    assert now.documents[0].sha256 == filing_ops.sha256(path.read_bytes())
    assert inv.id not in rows(api)
    assert [h.note for h in world.store.history(inv.id) if h.field == "payment_date"]


def test_1280_files_into_year_and_two_digit_month(api, world):
    row = next(r for r in api.payments_list()["invoices"] if r["company"] == "1280")
    vendor_files = (world.config.sandbox_root / "1280 - Emovis Operations NA (Puerto Rico)"
                    / "Accounts Payable" / "Vendors' Files (Invoices & Payments)")
    # Windows cannot keep a trailing dot or space in a folder name ("Example Freight Co." is
    # "Example Freight Co" there), so the folder is made under that name and then picked, which
    # is the same on every system. A person's pick is what makes a close name usable.
    name = row["vendor_name"].rstrip(". ")
    (vendor_files / name).mkdir(exist_ok=True)
    picked = api.payments_pick_folder(row["id"], name)
    assert picked["state"] == "ready" and picked["folder"] == name
    inv = world.store.get_invoice(row["id"])
    r = pay(api, inv.id)
    assert r["paid"] == 1, r
    path = pdf_of(world, world.store.get_invoice(inv.id))
    assert path.parent.name == "11" and path.parent.parent.name == "2026"
    assert path.parts[-4] == name


def test_no_demo_vendor_folder_name_ends_with_a_dot_or_space(world):
    """Windows drops a trailing dot or space from a folder name, so a demo folder that kept
    one would be found on Linux and not on Windows."""
    for folder in world.config.sandbox_root.rglob("*"):
        if folder.is_dir():
            assert folder.name == folder.name.rstrip(". "), folder.name


def test_a_vendor_with_no_folder_waits_and_no_folder_is_made(api, world):
    row = pick(api, "needed")
    inv = world.store.get_invoice(row["id"])
    src = pdf_of(world, inv)
    vendor_files = src.parents[1] / "Vendors' Files (Invoices & Payments)"
    before = sorted(p.name for p in vendor_files.iterdir())
    r = pay(api, inv.id)
    assert r["paid"] == 0 and r["results"][0]["code"] == "folder_needed"
    assert sorted(p.name for p in vendor_files.iterdir()) == before
    assert src.exists() and read_stamp(src.read_bytes()).sap_doc is None
    assert world.store.get_invoice(inv.id).status == Status.RECORDED
    info = api.payments_folder(inv.id)
    assert info["state"] == "needed" and info["candidates"] == list(info["candidates"])


def test_picking_a_folder_that_exists_lets_the_invoice_go(api, world):
    row = pick(api, "needed", "1391")
    inv = world.store.get_invoice(row["id"])
    vendor_files = (world.config.sandbox_root / "1391 - Emovis US, Inc" / "Accounts Payable"
                    / "Vendors' Files (Invoices & Payments)")
    assert is_error(api.payments_pick_folder(inv.id, "Nope"), "no_folder")
    assert not (vendor_files / "Nope").exists()  # never made
    (vendor_files / "Pretend Power Co").mkdir()
    r = api.payments_pick_folder(inv.id, "pretend power co")
    assert r["state"] == "ready" and r["folder"] == "Pretend Power Co"
    assert world.store.records("payments", "vendor_folder")
    out = pay(api, inv.id)
    assert out["paid"] == 1
    assert pdf_of(world, world.store.get_invoice(inv.id)).parts[-4] == "Pretend Power Co"


def test_a_close_folder_is_proposed_but_waits_for_a_person(api, world):
    row = pick(api, "confirm")
    assert row["folder"]["folder"]
    inv = world.store.get_invoice(row["id"])
    assert pay(api, inv.id)["results"][0]["code"] == "folder_needed"
    r = api.payments_pick_folder(inv.id, row["folder"]["folder"])
    assert r["state"] == "ready"
    assert pay(api, inv.id)["paid"] == 1


def test_payment_number_checks(api, world):
    inv_id = pick(api, "ready")["id"]
    assert pay(api, inv_id, "1500")["results"][0]["code"] == "invalid_number"
    bad = pay(api, inv_id, "15x0000321")
    assert bad["paid"] == 0 and bad["results"][0]["code"] == "invalid_number"
    warn = pay(api, inv_id, "2000000321")
    assert warn["results"][0]["code"] == "warning"
    assert world.store.get_invoice(inv_id).status == Status.RECORDED
    ok = pay(api, inv_id, "2000000321", accept_warning=True)
    assert ok["paid"] == 1 and ok["results"][0]["stamped"] is False
    now = world.store.get_invoice(inv_id)
    assert read_stamp(pdf_of(world, now).read_bytes()).sap_payment is None
    assert now.sap_payment == "2000000321"


def test_paid_by_na_is_refused_and_autopay_is_kept_as_typed(api, world):
    ids = [r["id"] for r in api.payments_list()["invoices"] if r["folder"]["state"] == "ready"]
    na = api.payments_pay([ids[0]], "2026-11-23", "N/A", NUMBER)
    assert na["results"][0]["code"] == "invalid_input"
    assert api.payments_pay([ids[0]], "2026-11-23", "", NUMBER)["results"][0]["ok"] is False
    assert api.payments_pay([ids[0]], "31/11/2026", USER, NUMBER)["results"][0]["ok"] is False
    auto = api.payments_pay([ids[0]], "2026-11-23", "AUTOPAY", NUMBER)
    assert auto["paid"] == 1
    assert world.store.get_invoice(ids[0]).paid_by == "AUTOPAY"
    assert any(r["paid_by"] == "AUTOPAY" for r in api.payments_list()["paid"])


def test_a_selection_is_paid_with_one_number_and_one_failure_does_not_stop_the_rest(api, world):
    rr = api.payments_list()["invoices"]
    ready_ids = [r["id"] for r in rr if r["folder"]["state"] == "ready"][:2]
    needed = pick(api, "needed")["id"]
    out = api.payments_pay([ready_ids[0], needed, ready_ids[1]], "2026-11-23", USER, NUMBER)
    assert (out["paid"], out["failed"]) == (2, 1)
    assert {world.store.get_invoice(i).sap_payment for i in ready_ids} == {NUMBER}
    assert world.store.get_invoice(needed).status == Status.RECORDED


def test_only_a_recorded_invoice_can_be_paid(api, world):
    paid = world.store.list_invoices(statuses=[Status.PAID])[0]
    ready = world.store.list_invoices(statuses=[Status.READY])[0]
    for inv in (paid, ready):
        assert pay(api, inv.id)["results"][0]["code"] == "not_recorded"


def test_a_clash_at_the_target_changes_nothing(api, world):
    inv = world.store.get_invoice(pick(api, "ready")["id"])
    src = pdf_of(world, inv)
    before = src.read_bytes()
    vendor_dir = src.parents[1] / "Vendors' Files (Invoices & Payments)" / pick(
        api, "ready")["folder"]["folder"]
    month = vendor_dir / "2026" / "11 2026"
    month.mkdir(parents=True, exist_ok=True)
    (month / src.name).write_bytes(b"someone else's file")
    r = pay(api, inv.id)
    assert r["results"][0]["code"] == "name_taken"
    assert src.read_bytes() == before
    assert (month / src.name).read_bytes() == b"someone else's file"
    assert world.store.get_invoice(inv.id).status == Status.RECORDED


def test_a_locked_pdf_changes_nothing(api, world, monkeypatch):
    inv_id = pick(api, "ready")["id"]

    def busy(*a, **k):
        raise FileBusyError("locked")
    monkeypatch.setattr(filing_ops, "read_pdf_file", busy)
    r = pay(api, inv_id)
    assert r["results"][0]["code"] == "busy"
    assert world.store.get_invoice(inv_id).status == Status.RECORDED


def test_the_stamp_check_failing_changes_nothing(api, world, monkeypatch):
    inv = world.store.get_invoice(pick(api, "ready")["id"])
    src = pdf_of(world, inv)
    before = src.read_bytes()
    monkeypatch.setattr("ap.stamp.verify_stamp", lambda *a, **k: ("the check failed",))
    r = pay(api, inv.id)
    assert r["results"][0]["code"] == "stamp_failed"
    assert src.read_bytes() == before
    assert world.store.get_invoice(inv.id).status == Status.RECORDED


def test_a_crash_between_steps_is_finished_by_paying_again(api, world, monkeypatch):
    inv = world.store.get_invoice(pick(api, "ready")["id"])
    src = pdf_of(world, inv)
    real = filing_ops.move_pdf

    def boom(*a, **k):
        raise RuntimeError("power cut")
    monkeypatch.setattr(filing_ops, "move_pdf", boom)
    first = pay(api, inv.id)
    assert first["paid"] == 0 and first["results"][0]["code"] == "failed"
    assert src.exists() and read_stamp(src.read_bytes()).sap_payment == NUMBER
    assert world.store.get_invoice(inv.id).status == Status.RECORDED
    monkeypatch.setattr(filing_ops, "move_pdf", real)
    assert pay(api, inv.id)["paid"] == 1
    assert world.store.get_invoice(inv.id).status == Status.PAID


def test_a_crash_after_the_move_before_the_record_is_finished_by_paying_again(
        api, world, monkeypatch):
    inv = world.store.get_invoice(pick(api, "ready")["id"])
    real = world.store.replace_document

    def boom(*a, **k):
        raise RuntimeError("power cut")
    monkeypatch.setattr(world.store, "replace_document", boom)
    r = pay(api, inv.id)
    assert r["results"][0]["code"] == "unfinished"
    now = world.store.get_invoice(inv.id)
    assert now.status == Status.RECORDED and now.sap_payment is None
    monkeypatch.setattr(world.store, "replace_document", real)
    assert pay(api, inv.id)["paid"] == 1
    now = world.store.get_invoice(inv.id)
    assert now.status == Status.PAID and len(now.documents) == 1
    assert pdf_of(world, now).exists()


# -- Undo -----------------------------------------------------------------------------------

def test_undo_puts_the_invoice_back_and_keeps_the_payment_on_the_pdf(api, world):
    inv = world.store.get_invoice(pick(api, "ready")["id"])
    src = pdf_of(world, inv)
    pay(api, inv.id)
    r = api.payments_undo(inv.id)
    assert r["undone"] is True and r["stamp_stays"] is True
    now = world.store.get_invoice(inv.id)
    assert now.status == Status.RECORDED
    assert (now.payment_date, now.paid_by, now.sap_payment) == (None, None, None)
    assert pdf_of(world, now) == src and src.exists() and len(now.documents) == 1
    assert read_stamp(src.read_bytes()).sap_payment == NUMBER  # cannot be removed
    assert inv.id in rows(api)
    assert is_error(api.payments_undo(inv.id), "nothing_to_undo")
    assert pay(api, inv.id)["paid"] == 1  # the same number again: the stamp is already there
    other = world.store.get_invoice(pick(api, "ready")["id"])
    assert other.id != inv.id


def test_undo_after_a_later_change_is_refused(api, world):
    inv_id = pick(api, "ready")["id"]
    pay(api, inv_id)
    world.store.update_invoice(inv_id, {"sap_payment": "1500000999"}, by=USER)
    assert is_error(api.payments_undo(inv_id), "changed_since")
    world.store.update_invoice(inv_id, {"sap_payment": NUMBER}, by=USER)
    now = world.store.get_invoice(inv_id)
    path = pdf_of(world, now)
    with path.open("ab") as fh:
        fh.write(b"\n% changed\n")
    assert is_error(api.payments_undo(inv_id), "changed_since")
    assert world.store.get_invoice(inv_id).status == Status.PAID


def test_undo_when_the_old_name_is_taken(api, world):
    inv = world.store.get_invoice(pick(api, "ready")["id"])
    src = pdf_of(world, inv)
    pay(api, inv.id)
    src.write_bytes(b"someone else's file")
    assert is_error(api.payments_undo(inv.id), "name_taken")
    assert src.read_bytes() == b"someone else's file"
    assert world.store.get_invoice(inv.id).status == Status.PAID


def test_undo_for_an_invoice_that_was_never_paid_here(api, world):
    paid = world.store.list_invoices(statuses=[Status.PAID])[0]
    assert is_error(api.payments_undo(paid.id), "nothing_to_undo")


# -- review fixes ---------------------------------------------------------------------------

def _month_target(world, inv, row):
    src = pdf_of(world, inv)
    vendor_dir = src.parents[1] / "Vendors' Files (Invoices & Payments)" / row["folder"]["folder"]
    month = vendor_dir / "2026" / "11 2026"
    month.mkdir(parents=True, exist_ok=True)
    return src, month / src.name


def test_a_resume_never_adopts_a_file_that_is_not_this_invoices(api, world):
    row = pick(api, "ready", "1391")
    inv = world.store.get_invoice(row["id"])
    src, target = _month_target(world, inv, row)
    data = src.read_bytes()
    src.rename(src.with_name("moved-away.pdf"))
    target.write_bytes(data + b"\n% hand filed, unstamped\n")
    r = pay(api, inv.id)
    assert r["results"][0]["ok"] is False
    assert world.store.get_invoice(inv.id).status == Status.RECORDED
    assert world.store.get_invoice(inv.id).sap_payment is None


def test_a_resume_for_a_number_that_cannot_be_stamped_needs_the_same_bytes(api, world):
    row = pick(api, "ready", "1391")
    inv = world.store.get_invoice(row["id"])
    src, target = _month_target(world, inv, row)
    data = src.read_bytes()
    src.rename(src.with_name("moved-away.pdf"))
    target.write_bytes(data + b"\n% another invoice's file\n")
    assert pay(api, inv.id, "2000000321", accept_warning=True)["results"][0]["ok"] is False
    target.write_bytes(data)
    out = pay(api, inv.id, "2000000321", accept_warning=True)
    assert out["results"][0]["ok"] is True and out["results"][0]["stamped"] is False


def test_a_resume_records_stamped_from_what_was_read(api, world, monkeypatch):
    inv = world.store.get_invoice(pick(api, "ready")["id"])
    real = filing_ops.move_pdf

    def boom(*a, **k):
        raise RuntimeError("power cut")
    monkeypatch.setattr(filing_ops, "move_pdf", boom)
    pay(api, inv.id)
    monkeypatch.setattr(filing_ops, "move_pdf", real)
    out = pay(api, inv.id)
    assert out["results"][0]["stamped"] is True
    state = world.store.records("payments", "paid", key=str(inv.id))[-1].data
    assert state["stamped"] is True


def test_a_pdf_changed_since_recording_is_refused(api, world):
    inv = world.store.get_invoice(pick(api, "ready")["id"])
    src = pdf_of(world, inv)
    with src.open("ab") as fh:
        fh.write(b"\n% changed by somebody\n")
    r = pay(api, inv.id)
    assert r["results"][0]["code"] == "changed" and src.exists()
    assert world.store.get_invoice(inv.id).status == Status.RECORDED


def test_a_pdf_stamped_by_hand_with_its_own_sap_number_is_accepted(api, world):
    inv = world.store.get_invoice(pick(api, "ready")["id"])
    path = pdf_of(world, inv)
    filing_ops.stamp_pdf(world.config, inv.documents[0].path, sap_doc=inv.sap_doc,
                         sap_payment=None, company=inv.company, tracker_row=inv.id,
                         subject=path.name)
    assert filing_ops.sha256(path.read_bytes()) != inv.documents[0].sha256
    assert pay(api, inv.id)["results"][0]["ok"] is True


def test_a_different_number_on_the_pdf_is_refused_even_when_not_stampable(api, world):
    inv = world.store.get_invoice(pick(api, "ready")["id"])
    path = pdf_of(world, inv)
    filing_ops.stamp_pdf(world.config, inv.documents[0].path, sap_doc=inv.sap_doc,
                         sap_payment="1500000111", company=inv.company, tracker_row=inv.id,
                         subject=path.name)
    r = pay(api, inv.id, "2000000321", accept_warning=True)
    assert r["results"][0]["ok"] is False and "never replaced" in r["results"][0]["message"]


def test_undo_stopped_after_the_move_back_is_finished_by_undoing_again(api, world, monkeypatch):
    inv = world.store.get_invoice(pick(api, "ready")["id"])
    src = pdf_of(world, inv)
    pay(api, inv.id)
    real = world.store.replace_document

    def boom(*a, **k):
        raise RuntimeError("power cut")
    monkeypatch.setattr(world.store, "replace_document", boom)
    r = api.payments_undo(inv.id)
    assert is_error(r, "unfinished") and "again" in r["error"]["message"]
    assert src.exists() and world.store.get_invoice(inv.id).status == Status.PAID
    monkeypatch.setattr(world.store, "replace_document", real)
    assert api.payments_undo(inv.id)["undone"] is True
    assert world.store.get_invoice(inv.id).status == Status.RECORDED


def test_undo_restores_the_payment_date_that_was_there(api, world):
    inv = world.store.get_invoice(pick(api, "ready")["id"])
    world.store.update_invoice(inv.id, {"payment_date": date(2026, 11, 1)}, by=USER)
    pay(api, inv.id)
    assert world.store.get_invoice(inv.id).payment_date == TODAY
    api.payments_undo(inv.id)
    assert world.store.get_invoice(inv.id).payment_date == date(2026, 11, 1)


def test_a_vendor_folder_that_is_a_link_is_refused(api, world, tmp_path):
    row = pick(api, "ready", "1391")
    inv = world.store.get_invoice(row["id"])
    src = pdf_of(world, inv)
    before = src.read_bytes()
    base = src.parents[1] / "Vendors' Files (Invoices & Payments)"
    folder = base / row["folder"]["folder"]
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    folder.rename(base / "moved aside")
    folder.symlink_to(outside, target_is_directory=True)
    r = pay(api, inv.id)
    assert r["results"][0]["ok"] is False
    assert src.read_bytes() == before and not list(outside.iterdir())
    assert world.store.get_invoice(inv.id).status == Status.RECORDED


def test_a_year_folder_that_cannot_be_made_is_a_sentence(api, world):
    row = pick(api, "ready", "1391")
    inv = world.store.get_invoice(row["id"])
    src = pdf_of(world, inv)
    vendor_dir = src.parents[1] / "Vendors' Files (Invoices & Payments)" / row["folder"]["folder"]
    (vendor_dir / "2026").write_bytes(b"a file where the year folder should be")
    r = pay(api, inv.id)
    assert r["results"][0]["ok"] is False and "folder" in r["results"][0]["message"]
    assert world.store.get_invoice(inv.id).status == Status.RECORDED
    assert src.exists() and stamp_of(src).sap_payment is None


def stamp_of(path):
    return read_stamp(path.read_bytes())


def test_pay_stops_when_a_confirm_was_left_unfinished(api, world, monkeypatch):
    ids = [r["id"] for r in api.payments_list()["invoices"] if r["folder"]["state"] == "ready"][:2]

    def boom(*a, **k):
        raise RuntimeError("power cut")
    monkeypatch.setattr(world.store, "replace_document", boom)
    out = api.payments_pay(ids, "2026-11-23", USER, NUMBER)
    assert len(out["results"]) == 1 and out["failed"] == 1
    assert world.store.get_invoice(ids[1]).status == Status.RECORDED


def test_the_vendor_folder_is_never_created_by_the_engine_helpers(tmp_path):
    vendor = tmp_path / "Vendor"
    month = tmp_path / "Vendor" / "2026" / "11 2026"
    with pytest.raises(filing_ops.StepError):
        payments_service._make_period_folders(month)
    assert not Path(vendor).exists()
