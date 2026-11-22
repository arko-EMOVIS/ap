"""The store (AP_Plan.md §9.1): exact money, dates, history, no deletes, migrations, backups."""

from __future__ import annotations

import sqlite3
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from ap.io.store import BackupExistsError, NotFoundError, SchemaTooNewError, StoreError
from ap.io.store_sqlite import MIGRATIONS, SQLiteStore
from ap.record import (
    DocumentFields,
    FlagCode,
    FlagFields,
    HistoryAction,
    LineFields,
    NewImport,
    NewInvoice,
    Status,
)


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 11, 22, 9, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        self.now += timedelta(seconds=1)
        return self.now


@pytest.fixture
def store(tmp_path):
    s = SQLiteStore.open(tmp_path / "AP.sqlite", clock=Clock())
    yield s
    s.close()


def aws(**over) -> NewInvoice:
    data = dict(
        company="1391", vendor_id="100200", vendor_name="Made Up Cloud", invoice_number="82737",
        invoice_date=date(2026, 11, 2), date_received=date(2026, 11, 3), currency="USD",
        amount=Decimal("13428.10"), tax=Decimal("0.00"), pr_po="4500000001/4500000002",
        requestor="Pat Example", gr="No",
        lines=(LineFields(po="4500000001", amount=Decimal("13000.05"), requestor="Pat Example"),
               LineFields(po="4500000002", amount=Decimal("428.05"), requestor="Sam Example")),
    )
    return NewInvoice(**(data | over))


def test_a_new_database_is_at_the_latest_schema(store):
    assert store.schema_version() == len(MIGRATIONS)


def test_add_and_read_back_exactly(store):
    inv = store.add_invoice(aws(), by="Arko")
    again = store.get_invoice(inv.id)
    assert again == inv
    assert again.amount == Decimal("13428.10") and str(again.amount) == "13428.10"
    assert again.tax == Decimal("0.00") and str(again.tax) == "0.00"
    assert again.invoice_date == date(2026, 11, 2)
    assert again.status is Status.PENDING
    assert [ln.line_no for ln in again.lines] == [1, 2]
    assert sum(ln.amount for ln in again.lines) == again.amount
    assert again.lines[1].requestor == "Sam Example"


def test_money_is_stored_as_exact_text(store, tmp_path):
    inv = store.add_invoice(aws(amount=Decimal("0.10"), gst=Decimal("1234567890.99")), by="Arko")
    raw = sqlite3.connect(tmp_path / "AP.sqlite")
    row = raw.execute("SELECT amount, gst, invoice_date FROM invoices WHERE id = ?",
                      (inv.id,)).fetchone()
    raw.close()
    assert row == ("0.10", "1234567890.99", "2026-11-02")


def test_float_money_is_refused():
    with pytest.raises(ValueError):
        aws(amount=0.1)
    with pytest.raises(ValueError):
        aws(amount=Decimal("1.005"))


def test_created_is_in_the_history(store):
    inv = store.add_invoice(aws(source_row=812), by="Arko")
    (entry,) = store.history(inv.id)
    assert entry.action is HistoryAction.CREATED
    assert entry.by == "Arko" and entry.new == "Pending" and entry.note == "tracker row 812"


def test_update_writes_one_history_entry_per_changed_field(store):
    inv = store.add_invoice(aws(), by="Arko")
    after = store.update_invoice(
        inv.id, {"notes": "Asked Pat", "amount": "13428.10", "gl": "600100"}, by="Arko"
    )
    assert after.notes == "Asked Pat" and after.gl == "600100"
    edits = [h for h in store.history(inv.id) if h.action is HistoryAction.EDITED]
    assert {(h.field, h.old, h.new) for h in edits} == {
        ("notes", None, "Asked Pat"), ("gl", None, "600100")}  # amount did not change
    assert after.updated_at > inv.updated_at


def test_update_records_old_and_new_money_exactly(store):
    inv = store.add_invoice(aws(), by="Arko")
    store.update_invoice(inv.id, {"amount": Decimal("13428.00")}, by="Arko")
    (edit,) = [h for h in store.history(inv.id) if h.field == "amount"]
    assert (edit.old, edit.new) == ("13428.10", "13428.00")


def test_nothing_changed_writes_nothing(store):
    inv = store.add_invoice(aws(), by="Arko")
    assert store.update_invoice(inv.id, {"notes": None}, by="Arko") == inv
    assert len(store.history(inv.id)) == 1


@pytest.mark.parametrize("changes", [{"status": "Ready to Record"}, {"id": 5}, {"lines": []},
                                     {"created_at": "x"}])
def test_status_and_unknown_fields_cannot_be_typed(store, changes):
    inv = store.add_invoice(aws(), by="Arko")
    with pytest.raises(StoreError):
        store.update_invoice(inv.id, changes, by="Arko")
    assert store.get_invoice(inv.id) == inv


@pytest.mark.parametrize("changes", [{"amount": 12.5}, {"amount": "1.234"},
                                     {"invoice_date": "soon"}, {"follow_up_attempts": -1}])
def test_bad_values_are_refused_and_nothing_changes(store, changes):
    inv = store.add_invoice(aws(), by="Arko")
    with pytest.raises(StoreError):
        store.update_invoice(inv.id, changes, by="Arko")
    assert store.get_invoice(inv.id) == inv
    assert len(store.history(inv.id)) == 1


@pytest.mark.parametrize("by", ["", "   ", None])
def test_every_change_needs_a_name(store, by):
    with pytest.raises(StoreError):
        store.add_invoice(aws(), by=by)
    assert store.list_invoices() == []


def test_set_status_and_void(store):
    inv = store.add_invoice(aws(), by="Arko")
    store.set_status(inv.id, Status.VOID, by="Arko", note="sent twice")
    assert store.get_invoice(inv.id).status is Status.VOID
    status = [h for h in store.history(inv.id) if h.action is HistoryAction.STATUS]
    assert [(h.old, h.new, h.note) for h in status] == [("Pending", "Void", "sent twice")]
    assert store.count_by_status()[Status.VOID] == 1
    assert store.list_invoices(statuses=[Status.PENDING]) == []
    assert len(store.list_invoices()) == 1  # a voided invoice is kept


def test_nothing_can_be_deleted_even_in_raw_sql(store, tmp_path):
    inv = store.add_invoice(aws(), by="Arko")
    store.add_import(NewImport(source="t.xlsx", rows_read=1), by="Arko")
    raw = sqlite3.connect(tmp_path / "AP.sqlite")
    for table in ("invoices", "invoice_lines", "history", "imports", "schema_version"):
        with pytest.raises(sqlite3.DatabaseError, match="nothing is deleted"):
            raw.execute(f"DELETE FROM {table}")
    with pytest.raises(sqlite3.DatabaseError, match="never changed"):
        raw.execute("UPDATE history SET new = 'x'")
    raw.close()
    assert store.get_invoice(inv.id) == inv


def test_the_store_has_no_delete_method(store):
    assert not [m for m in dir(store) if "delete" in m.lower() or "remove" in m.lower()]


def test_lines_are_replaced_but_kept(store, tmp_path):
    inv = store.add_invoice(aws(), by="Arko")
    one = (LineFields(po="4500000001", amount=Decimal("13428.10"), requestor="Pat Example"),)
    after = store.set_lines(inv.id, one, by="Arko")
    assert len(after.lines) == 1 and after.lines[0].line_no == 1
    raw = sqlite3.connect(tmp_path / "AP.sqlite")
    assert raw.execute("SELECT COUNT(*) FROM invoice_lines").fetchone()[0] == 3
    raw.close()
    (entry,) = [h for h in store.history(inv.id) if h.action is HistoryAction.LINES]
    assert "4500000002" in entry.old and "4500000002" not in entry.new
    assert store.set_lines(inv.id, one, by="Arko") == after  # same lines: nothing written


def test_flags_raise_and_clear_with_history(store):
    inv = store.add_invoice(aws(flags=(FlagFields(code=FlagCode.NO_GR),)), by="AP")
    after = store.set_flags(inv.id, [FlagFields(code=FlagCode.PDF_NOT_FOUND, note="no file")],
                            by="AP")
    assert [f.code for f in after.flags] == [FlagCode.PDF_NOT_FOUND]
    flags = [(h.old, h.new) for h in store.history(inv.id) if h.action is HistoryAction.FLAGS]
    assert flags == [("No GR", None), (None, "PDF Not Found")]
    assert store.set_flags(inv.id, [FlagFields(code=FlagCode.PDF_NOT_FOUND, note="no file")],
                           by="AP") == after


def test_documents(store):
    inv = store.add_invoice(aws(), by="Arko")
    doc = DocumentFields(path="1391 - Co/Accounts Payable/x & y/Inv 1.pdf", sha256="a" * 64,
                         size=10)
    after = store.add_document(inv.id, doc, by="Arko")
    assert after.documents[0].path == doc.path and after.documents[0].added_by == "Arko"
    assert store.history(inv.id)[-1].new == doc.path


def test_not_found(store):
    with pytest.raises(NotFoundError):
        store.get_invoice(99)
    with pytest.raises(NotFoundError):
        store.history(99)


def test_a_failed_transaction_keeps_nothing(store):
    with pytest.raises(RuntimeError), store.transaction():
        store.add_invoice(aws(), by="Arko")
        store.add_invoice(aws(invoice_number="2"), by="Arko")
        raise RuntimeError("stop")
    assert store.list_invoices() == []


def test_list_many_loads_lines_flags_and_documents(store):
    for n in range(30):
        store.add_invoice(aws(invoice_number=str(n),
                              flags=(FlagFields(code=FlagCode.NO_GR),),
                              documents=(DocumentFields(path=f"a/{n}.pdf"),)), by="AP")
    invs = store.list_invoices()
    assert [i.invoice_number for i in invs] == [str(n) for n in range(30)]
    assert all(len(i.lines) == 2 and len(i.flags) == 1 and len(i.documents) == 1 for i in invs)
    assert invs[7].documents[0].path == "a/7.pdf"


def test_imports_are_recorded_and_finished_once(store):
    imp = store.add_import(NewImport(source="Tracker.xlsx", rows_read=3), by="Arko")
    done = store.finish_import(imp.id, 3)
    assert done.invoices_added == 3 and store.imports() == [done]
    with pytest.raises(StoreError):
        store.finish_import(imp.id, 4)


def test_reopening_keeps_everything(tmp_path):
    path = tmp_path / "AP.sqlite"
    s = SQLiteStore.open(path, clock=Clock())
    inv = s.add_invoice(aws(), by="Arko")
    s.close()
    s = SQLiteStore.open(path, clock=Clock())
    assert s.get_invoice(inv.id) == inv
    s.close()


def test_a_newer_database_is_refused(tmp_path):
    path = tmp_path / "AP.sqlite"
    SQLiteStore.open(path, migrations=(*MIGRATIONS, ("CREATE TABLE extra (x INTEGER)",))).close()
    with pytest.raises(SchemaTooNewError):
        SQLiteStore.open(path)


def test_migrating_a_database_with_data_backs_it_up_first(tmp_path):
    path = tmp_path / "AP.sqlite"
    s = SQLiteStore.open(path, clock=Clock())
    s.add_invoice(aws(), by="Arko")
    s.close()
    s = SQLiteStore.open(path, clock=Clock(),
                         migrations=(*MIGRATIONS, ("CREATE TABLE extra (x INTEGER)",)))
    assert s.schema_version() == len(MIGRATIONS) + 1
    s.close()
    (backup,) = [p for p in tmp_path.iterdir() if "before schema" in p.name]
    old = SQLiteStore.open(backup)
    assert old.schema_version() == len(MIGRATIONS) and len(old.list_invoices()) == 1
    old.close()


def test_daily_backup_is_a_new_dated_file_never_overwritten(store, tmp_path):
    store.add_invoice(aws(), by="Arko")
    folder = tmp_path / "AP App" / "Backups"
    path, made = store.daily_backup(folder, date(2026, 11, 22))
    assert made and path.name == "AP Backup 2026-11-22.sqlite"
    copy = SQLiteStore.open(path)
    assert len(copy.list_invoices()) == 1
    copy.close()
    before = path.read_bytes()
    store.add_invoice(aws(invoice_number="2"), by="Arko")
    again, made = store.daily_backup(folder, date(2026, 11, 22))
    assert again == path and not made and path.read_bytes() == before
    nxt, made = store.daily_backup(folder, date(2026, 11, 23))
    assert made and nxt != path


def test_backup_to_an_existing_file_is_refused(store, tmp_path):
    target = tmp_path / "taken.sqlite"
    target.write_bytes(b"someone else's file")
    with pytest.raises(BackupExistsError):
        store.backup_to(target)
    assert target.read_bytes() == b"someone else's file"
    with pytest.raises(BackupExistsError):
        store.backup_to(Path(store.path))


def test_no_backup_in_the_middle_of_a_change(store, tmp_path):
    with pytest.raises(StoreError), store.transaction():
        store.backup_to(tmp_path / "mid.sqlite")
    assert not (tmp_path / "mid.sqlite").exists()


def test_a_clock_without_time_zone_is_refused(tmp_path):
    with pytest.raises(StoreError):
        SQLiteStore.open(tmp_path / "x.sqlite", clock=lambda: datetime(2026, 1, 1))


# -- from the independent review -----------------------------------------------------------

def test_a_failed_commit_keeps_nothing_and_the_store_stays_usable(store, tmp_path):
    inv = store.add_invoice(aws(), by="Arko")
    reader = sqlite3.connect(tmp_path / "AP.sqlite", timeout=0)
    reader.execute("BEGIN")
    reader.execute("SELECT COUNT(*) FROM invoices").fetchone()  # holds a shared lock
    store._conn.execute("PRAGMA busy_timeout = 0")
    with pytest.raises(sqlite3.OperationalError):
        store.update_invoice(inv.id, {"vendor_name": "B"}, by="Arko")
    reader.rollback()
    reader.close()
    assert store.get_invoice(inv.id).vendor_name == "Made Up Cloud"
    assert len(store.history(inv.id)) == 1
    assert store.update_invoice(inv.id, {"vendor_name": "C"}, by="Arko").vendor_name == "C"


def test_a_failed_inner_block_is_undone_even_when_the_error_is_caught(store):
    inv = store.add_invoice(aws(), by="Arko")
    with store.transaction():
        store.update_invoice(inv.id, {"notes": "kept"}, by="Arko")
        try:
            with store.transaction():
                store.update_invoice(inv.id, {"gl": "600100"}, by="Arko")
                raise ValueError("inner step failed")
        except ValueError:
            pass
    after = store.get_invoice(inv.id)
    assert after.notes == "kept" and after.gl is None
    assert [h.field for h in store.history(inv.id)][1:] == ["notes"]


def test_a_backup_that_fails_partway_leaves_no_dated_file(store, tmp_path, monkeypatch):
    store.add_invoice(aws(), by="Arko")
    folder = tmp_path / "Backups"
    import ap.io.store_sqlite as mod

    def broken(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(mod.shutil, "copyfileobj", broken)
    with pytest.raises(OSError):
        store.daily_backup(folder, date(2026, 11, 22))
    assert not (folder / "AP Backup 2026-11-22.sqlite").exists()
    assert not [p for p in tmp_path.iterdir() if p.name.endswith(".tmp")]  # local temp gone
    monkeypatch.undo()
    path, made = store.daily_backup(folder, date(2026, 11, 22))
    assert made and path.name == "AP Backup 2026-11-22.sqlite"


def test_a_damaged_daily_backup_is_kept_and_a_new_one_made(store, tmp_path):
    folder = tmp_path / "Backups"
    folder.mkdir()
    damaged = folder / "AP Backup 2026-11-22.sqlite"
    damaged.write_bytes(b"half a file")
    path, made = store.daily_backup(folder, date(2026, 11, 22))
    assert made and path.name == "AP Backup 2026-11-22 (2).sqlite"
    assert damaged.read_bytes() == b"half a file"
    assert store.daily_backup(folder, date(2026, 11, 22)) == (path, False)


def test_duplicate_flags_are_kept_once_and_can_be_cleared(store):
    flag = FlagFields(code=FlagCode.NO_GR)
    inv = store.add_invoice(aws(flags=(flag, flag)), by="AP")
    assert len(inv.flags) == 1
    assert store.set_flags(inv.id, [], by="AP").flags == ()


def test_negative_zero_is_stored_as_zero(store, tmp_path):
    inv = store.add_invoice(aws(tax=Decimal("-0.00")), by="Arko")
    raw = sqlite3.connect(tmp_path / "AP.sqlite")
    assert raw.execute("SELECT tax FROM invoices WHERE id = ?", (inv.id,)).fetchone()[0] == "0.00"
    raw.close()


def test_an_empty_database_file_is_refused(tmp_path):
    path = tmp_path / "AP.sqlite"
    path.write_bytes(b"")
    with pytest.raises(StoreError):
        SQLiteStore.open(path)
    assert path.read_bytes() == b""


def test_who_is_kept_in_history_and_imports(store):
    inv = store.add_invoice(aws(), by="Arko")
    assert store.history(inv.id)[0].by == "Arko"
    assert store.add_import(NewImport(source="t.xlsx", rows_read=0), by="Arko").by == "Arko"
