"""Each screen's own append-only records (``Store.add_record`` / ``records``)."""

from __future__ import annotations

import sqlite3
from datetime import date
from decimal import Decimal

import pytest
from tests.test_store import Clock, aws

from ap.io.store import NotFoundError, StoreError
from ap.io.store_sqlite import MIGRATIONS, SQLiteStore


@pytest.fixture
def store(tmp_path):
    s = SQLiteStore.open(tmp_path / "AP.sqlite", clock=Clock())
    yield s
    s.close()


def test_latest_per_key_wins_and_the_older_ones_are_kept(store):
    store.add_record("settings", "person", "Pat Example", {"email": "pat@example.invalid"},
                     by="Pat Example")
    store.add_record("settings", "person", "Sam Sample", {"email": "sam@example.invalid"},
                     by="Pat Example")
    store.add_record("settings", "person", "Pat Example", {"email": "pat2@example.invalid"},
                     by="Sam Sample", note="new address")
    latest = store.records("settings", "person")
    assert [(r.key, r.data["email"]) for r in latest] == [
        ("Sam Sample", "sam@example.invalid"), ("Pat Example", "pat2@example.invalid")]
    every = store.records("settings", "person", key="Pat Example", latest_only=False)
    assert [r.data["email"] for r in every] == ["pat@example.invalid", "pat2@example.invalid"]
    assert every[-1].by == "Sam Sample" and every[-1].note == "new address"


def test_money_and_dates_are_kept_as_exact_text(store):
    r = store.add_record("payments", "batch", "b1",
                         {"total": Decimal("1234.50"), "on": date(2026, 11, 23)}, by="AP")
    assert r.data == {"total": "1234.50", "on": "2026-11-23"}


def test_floats_that_are_not_numbers_and_odd_types_are_refused(store):
    with pytest.raises(StoreError):
        store.add_record("a", "k", "x", {"v": float("nan")}, by="AP")
    with pytest.raises(StoreError):
        store.add_record("a", "k", "x", {"v": object()}, by="AP")
    with pytest.raises(StoreError):
        store.add_record("a", "k", " ", {}, by="AP")
    with pytest.raises(StoreError):
        store.add_record("a", "k", "x", {}, by=" ")
    assert store.records("a", "k", latest_only=False) == []


def test_records_about_an_invoice(store):
    inv = store.add_invoice(aws(), by="Pat Example")
    store.add_record("reminders", "sent", f"{inv.id}:1", {"to": "Pat Example"}, by="AP",
                     invoice_id=inv.id)
    store.add_record("reminders", "sent", "other", {"to": "Sam"}, by="AP")
    assert [r.key for r in store.records("reminders", "sent", invoice_id=inv.id)] == [f"{inv.id}:1"]
    with pytest.raises(NotFoundError):
        store.add_record("reminders", "sent", "x", {}, by="AP", invoice_id=999)


def test_records_are_never_changed_or_deleted(store, tmp_path):
    store.add_record("a", "k", "x", {"v": 1}, by="AP")
    raw = sqlite3.connect(tmp_path / "AP.sqlite")
    with pytest.raises(sqlite3.DatabaseError):
        raw.execute("DELETE FROM app_records")
    with pytest.raises(sqlite3.DatabaseError):
        raw.execute("UPDATE app_records SET data = '{}'")
    raw.close()


def test_a_version_1_database_is_migrated_with_its_invoices(tmp_path):
    path = tmp_path / "AP.sqlite"
    old = SQLiteStore.open(path, migrations=MIGRATIONS[:1], clock=Clock())
    old.add_invoice(aws(), by="Pat Example")
    old.close()
    s = SQLiteStore.open(path, clock=Clock())
    assert s.schema_version() == len(MIGRATIONS) and len(s.list_invoices()) == 1
    s.add_record("a", "k", "x", {}, by="AP")
    s.close()
    backups = [p for p in tmp_path.iterdir() if p.name.startswith("AP before schema 2")]
    assert len(backups) == 1  # the copy made before migrating
    before = SQLiteStore.open(backups[0], migrations=MIGRATIONS[:1], clock=Clock())
    assert before.schema_version() == 1 and len(before.list_invoices()) == 1
    before.close()


def test_floats_are_refused_even_nested_and_decimals_are_exact(store):
    for data in ({"amt": 0.1 + 0.2}, {"lines": [{"amt": 1.5}]}, {"x": {"y": 2.0}},
                 {"amt": Decimal("NaN")}, {"amt": Decimal("Infinity")}, {1: "x"}):
        with pytest.raises(StoreError):
            store.add_record("a", "k", "x", data, by="AP")
    r = store.add_record("a", "k", "x", {"amt": Decimal("-0.00"), "n": [Decimal("1.10")]},
                         by="AP")
    assert r.data == {"amt": "0.00", "n": ["1.10"]}
    with pytest.raises(StoreError):
        store.add_record("a", "k", "y", {}, by="AP", note=123)


def test_a_newer_entry_on_another_invoice_is_the_current_one(store):
    a = store.add_invoice(aws(), by="Pat Example")
    b = store.add_invoice(aws(invoice_number="2"), by="Pat Example")
    store.add_record("reminders", "sent", "R1", {"v": 1}, by="AP", invoice_id=a.id)
    store.add_record("reminders", "sent", "R1", {"v": 2}, by="AP", invoice_id=b.id)
    assert store.records("reminders", "sent", invoice_id=a.id) == []
    assert [r.data["v"] for r in store.records("reminders", "sent", invoice_id=b.id)] == [2]
    assert len(store.records("reminders", "sent", invoice_id=a.id, latest_only=False)) == 1
