"""``ap import-tracker`` on a synthetic tracker and sandbox."""

from __future__ import annotations

import argparse
import hashlib
from datetime import date

import pytest
from tests.tracker_fixture import make_row, put_pdf, write_config, write_tracker

from ap import cli_import
from ap.__main__ import main
from ap.io.store_sqlite import SQLiteStore
from ap.record import FlagCode, Status


@pytest.fixture
def world(tmp_path):
    root, cfg = write_config(tmp_path)
    put_pdf(root, "1391", "p-ready", data=b"%PDF ready\n")
    put_pdf(root, "1391", "p-paid", key="vendor_files", sub="Acme/2026/10 2026",
            data=b"%PDF paid\n")
    rows = [
        make_row(invoice_number="1", file_name="p-ready"),
        make_row(invoice_number="2", status="Paid", paid_by="Ann", payment_date=date(2026, 10, 9),
                 sap_payment="1500000001", sap_doc="5500000002", file_name="p-paid"),
        make_row(invoice_number="3", status="Review", reviewed_by=None, pr_po="No",
                 file_name="not there"),
        make_row(invoice_number="4", status="N/A", paid_by="N/A", file_name=None),
    ]
    tracker = write_tracker(root / "tracker.xlsx", rows)
    return root, cfg, tracker, tmp_path / "db" / "AP.sqlite"


def args(cfg, db, **kw):
    base = {"config": cfg, "database": db, "write": False, "list": False}
    return argparse.Namespace(**{**base, **kw})


def test_trial_run_prints_the_report_and_writes_nothing(world, capsys):
    root, cfg, tracker, db = world
    before = sorted((p, p.stat().st_mtime_ns) for p in root.rglob("*") if p.is_file())
    assert cli_import.run(args(cfg, db, list=True)) == 0
    out = capsys.readouterr().out
    assert "Rows read: 4; invoices planned: 4" in out
    assert "TRIAL RUN" in out and "COUNTS" not in out
    assert "PDF Not Found: 1" in out
    assert "row 5: Acme Supplies 3 [Pending]" in out
    assert not db.exists() and not db.parent.exists()
    after = sorted((p, p.stat().st_mtime_ns) for p in root.rglob("*") if p.is_file())
    assert before == after


def test_write_fills_the_database_in_one_import(world, capsys):
    root, cfg, tracker, db = world
    tracker_bytes = tracker.read_bytes()
    pdf_bytes = {p: p.read_bytes() for p in root.rglob("*.pdf")}
    assert cli_import.run(args(cfg, db, write=True)) == 0
    out = capsys.readouterr().out
    assert "COUNTS EQUAL" in out and "Invoices added: 4 of 4 rows read" in out

    store = SQLiteStore.open(db)
    try:
        invoices = store.list_invoices()
        assert [i.source_row for i in invoices] == [3, 4, 5, 6]
        assert [i.status for i in invoices] == [
            Status.READY, Status.PAID, Status.PENDING, Status.VOID]
        (imp,) = store.imports()
        assert (imp.rows_read, imp.invoices_added, imp.by) == (4, 4, "Test User")
        assert imp.source_sha256 == hashlib.sha256(tracker_bytes).hexdigest()
        assert {i.import_id for i in invoices} == {imp.id}
        assert invoices[0].documents[0].sha256 == hashlib.sha256(b"%PDF ready\n").hexdigest()
        assert FlagCode.NOT_REVIEWED in [f.code for f in invoices[2].flags]
        assert FlagCode.PDF_NOT_FOUND in [f.code for f in invoices[2].flags]
        assert store.history(invoices[0].id)[0].by == "Test User"
        counts = store.count_by_status()
        assert {k: v for k, v in counts.items() if v} == {
            Status.READY: 1, Status.PAID: 1, Status.PENDING: 1, Status.VOID: 1}
    finally:
        store.close()
    # The tracker and the PDFs are exactly as they were.
    assert tracker.read_bytes() == tracker_bytes
    assert {p: p.read_bytes() for p in root.rglob("*.pdf")} == pdf_bytes


def test_write_refuses_a_database_that_already_holds_invoices(world, capsys):
    root, cfg, tracker, db = world
    assert cli_import.run(args(cfg, db, write=True)) == 0
    capsys.readouterr()
    before = db.read_bytes()
    assert cli_import.run(args(cfg, db, write=True)) == 1
    out = capsys.readouterr().out
    assert "REFUSED" in out and "--database" in out and "new file name" in out
    assert db.read_bytes() == before
    store = SQLiteStore.open(db)
    try:
        assert len(store.list_invoices()) == 4 and len(store.imports()) == 1
    finally:
        store.close()


def test_write_into_an_existing_empty_database_is_allowed(world, capsys):
    _, cfg, _, db = world
    SQLiteStore.open(db).close()
    assert cli_import.run(args(cfg, db, write=True)) == 0
    assert "COUNTS EQUAL" in capsys.readouterr().out


def test_counts_differ_when_a_status_is_blank(world, capsys):
    root, cfg, tracker, db = world
    write_tracker(tracker, [make_row(invoice_number="1", status=None, file_name="p-ready")])
    assert cli_import.run(args(cfg, db, write=True)) == 2
    out = capsys.readouterr().out
    assert "COUNTS DIFFER" in out and "Invoices added: 1 of 1 rows read" in out


def test_a_tracker_that_cannot_be_read_gives_a_message(world, capsys):
    root, cfg, tracker, db = world
    tracker.unlink()
    assert cli_import.run(args(cfg, db, write=True)) == 1
    assert "could not be read" in capsys.readouterr().out
    assert not db.exists()


def test_through_main_with_the_run_lock(world, capsys):
    root, cfg, tracker, db = world
    assert main(["--config", str(cfg), "import-tracker", "--database", str(db)]) == 0
    assert not db.exists()
    assert main(["--config", str(cfg), "import-tracker", "--database", str(db), "--write"]) == 0
    assert "COUNTS EQUAL" in capsys.readouterr().out
    assert db.exists()


def test_extra_columns_are_printed_and_stop_a_write(world, capsys):
    root, cfg, tracker, db = world
    from tests.tracker_fixture import HEADER
    write_tracker(tracker, [make_row(file_name="p-ready")], header=[*HEADER, "Zebra"])
    assert cli_import.run(args(cfg, db)) == 0
    assert "no place for: Zebra" in capsys.readouterr().out
    assert cli_import.run(args(cfg, db, write=True)) == 1
    assert "REFUSED" in capsys.readouterr().out
    assert not db.exists()


def test_database_inside_the_sandbox_is_refused_and_nothing_is_created(world, capsys):
    root, cfg, tracker, db = world
    inside = root / "auto" / "AP.sqlite"
    assert cli_import.run(args(cfg, inside, write=True)) == 1
    assert "REFUSED" in capsys.readouterr().out
    assert not inside.exists()


def test_a_file_that_is_not_an_ap_database_is_refused(world, capsys):
    import sqlite3
    _, cfg, _, db = world
    db.parent.mkdir()
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE other (x)")
    conn.commit()
    conn.close()
    before = db.read_bytes()
    assert cli_import.run(args(cfg, db, write=True)) == 1
    assert "not an AP database" in capsys.readouterr().out
    assert db.read_bytes() == before


def test_a_tracker_that_changes_while_read_is_refused(world, capsys, monkeypatch):
    root, cfg, tracker, db = world
    import ap.io.tracker as tracker_mod
    real = tracker_mod.read_tracker

    def changing(path, companies, **kw):
        result = real(path, companies, **kw)
        write_tracker(path, [make_row(invoice_number="9")])
        return result

    monkeypatch.setattr(tracker_mod, "read_tracker", changing)
    assert cli_import.run(args(cfg, db, write=True)) == 1
    assert "changed while" in capsys.readouterr().out
    assert not db.exists()
