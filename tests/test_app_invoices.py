"""The Invoices screen's bridge: the register, the invoice page, Notes, PDFs. Made-up data only."""

from __future__ import annotations

import base64
import json
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from ap.app import services, window
from ap.app.bridge import Api
from ap.app.sample import sample_pdf
from ap.config import Config, Paths, StoreSettings, User
from ap.io.store_sqlite import SQLiteStore
from ap.record import DocumentFields, FlagCode, FlagFields, LineFields, NewInvoice, Status

TODAY = date(2026, 11, 22)


@pytest.fixture
def config(tmp_path: Path) -> Config:
    root = tmp_path / "sandbox"
    (root / "auto").mkdir(parents=True)
    return Config(
        paths=Paths(sandbox_root=root, automation=Path("auto"), tracker=Path("t.xlsx")),
        store=StoreSettings(database=tmp_path / "data" / "AP.sqlite"),
        user=User(name="Pat Example"),
    )


@pytest.fixture
def store(config: Config):
    s = SQLiteStore.open(config.database_path)
    yield s
    s.close()


def _pdf(config: Config, rel: str, data: bytes | None = None) -> None:
    path = config.sandbox_root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(sample_pdf() if data is None else data)


@pytest.fixture
def seeded(config: Config, store):
    _pdf(config, "1391/Made Up Cloud Inv. 82737.pdf")
    a = store.add_invoice(
        NewInvoice(
            date_received=date(2026, 11, 2), company="1391", vendor_id="100001",
            vendor_name="Made Up Cloud", invoice_number="82737", invoice_date=date(2026, 10, 30),
            currency="USD", amount=Decimal("13428.10"), pr_po="4500000001", requestor="Pat Example",
            description="Hosting", gl="600100", follow_up_attempts=2,
            lines=(LineFields(po="4500000001", amount=Decimal("13428.10")),),
            flags=(FlagFields(code=FlagCode.NO_GR, note="Not received yet"),),
            documents=(DocumentFields(path="1391/Made Up Cloud Inv. 82737.pdf"),),
            status=Status.PENDING,
        ),
        by="Pat Example",
    )
    b = store.add_invoice(
        NewInvoice(
            date_received=date(2026, 11, 20), company="1279", vendor_name="Sample Supplies",
            invoice_number="CM-7", currency="CAD", amount=Decimal("-0.05"), status=Status.READY,
            flags=(FlagFields(code=FlagCode.PDF_NOT_FOUND, note="No file named like it"),),
        ),
        by="Pat Example",
    )
    return a, b


def make(config, store, **kw):
    return Api(config=config, store=store, today=lambda: TODAY, **kw)


def test_register_rows_and_counts(config, store, seeded):
    out = make(config, store).invoices()
    json.dumps(out)
    assert [r["id"] for r in out["invoices"]] == [seeded[0].id, seeded[1].id]
    row = out["invoices"][0]
    assert row["amount"] == "13428.10"
    assert out["invoices"][1]["amount"] == "-0.05"
    assert row["age_days"] == 20
    assert row["company"] == "1391" and row["company_label"]
    assert row["invoice_date"] == "2026-10-30"
    assert row["flags"] == [{"code": "no_gr", "label": "No GR", "note": "Not received yet",
                             "manual": False}]
    assert row["has_pdf"] is True and out["invoices"][1]["has_pdf"] is False
    assert row["gl"] == "600100" and row["follow_up_attempts"] == 2
    assert out["counts"]["Pending"] == 1 and out["counts"]["Ready to Record"] == 1
    assert out["database"]["present"] is True and out["database"]["invoices"] == 2
    assert out["database"]["file"] == "AP.sqlite"


def test_no_database_is_an_empty_state_not_an_error():
    api = Api(today=lambda: TODAY)
    out = api.invoices()
    json.dumps(out)
    assert out["invoices"] == [] and out["database"]["present"] is False
    assert "error" not in out and out["database"]["message"]
    assert api.invoice(1)["error"]["code"] == "no_database"
    assert api.app_info()["database"]["present"] is False


def test_app_info_database_state(config, store, seeded):
    info = make(config, store).app_info()
    json.dumps(info)
    db = info["database"]
    assert db["present"] is True and db["invoices"] == 2 and db["last_import"] is None
    assert "/" not in db["file"] and "\\" not in db["file"]


def test_invoice_in_full_with_history(config, store, seeded):
    out = make(config, store).invoice(seeded[0].id)
    json.dumps(out)
    inv = out["invoice"]
    assert inv["amount"] == "13428.10" and inv["vendor_name"] == "Made Up Cloud"
    assert inv["lines"][0]["amount"] == "13428.10" and inv["lines"][0]["po"] == "4500000001"
    assert inv["documents"][0]["doc_id"].startswith("doc-")
    assert inv["documents"][0]["name"] == "Made Up Cloud Inv. 82737.pdf"
    assert inv["flags"][0]["label"] == "No GR"
    assert out["history"] and out["history"][0]["action"] == "created"
    assert out["history"] == sorted(out["history"], key=lambda h: h["id"])


def test_invoice_validates_input(config, store, seeded):
    api = make(config, store)
    for bad in (None, "x", 0, -1, 1.5, True):
        assert api.invoice(bad)["error"]["code"] == "invalid_input"
    assert api.invoice(9999)["error"]["code"] == "not_found"


def test_notes_edit_writes_history_with_the_users_name(config, store, seeded):
    api = make(config, store)
    out = api.update_notes(seeded[0].id, "  Called the vendor  ")
    json.dumps(out)
    assert out["invoice"]["notes"] == "Called the vendor"
    last = out["history"][-1]
    assert (last["by"], last["field"], last["field_label"]) == ("Pat Example", "notes", "Notes")
    assert last["old"] is None and last["new"] == "Called the vendor"
    out = api.update_notes(seeded[0].id, "")
    assert out["invoice"]["notes"] is None
    assert out["history"][-1]["old"] == "Called the vendor"


def test_notes_input_is_checked(config, store, seeded):
    api = make(config, store)
    assert api.update_notes("1", "x")["error"]["code"] == "invalid_input"
    assert api.update_notes(seeded[0].id, 5)["error"]["code"] == "invalid_input"
    assert api.update_notes(seeded[0].id, "x" * 5000)["error"]["code"] == "invalid_input"
    assert api.update_notes(9999, "x")["error"]["code"] == "not_found"


def test_status_cannot_be_changed_through_the_bridge(config, store, seeded):
    api = make(config, store)
    assert not hasattr(api, "update_invoice") and not hasattr(api, "set_status")
    # a smuggled field is refused by the signature, not applied
    with pytest.raises(TypeError):
        api.update_notes(seeded[0].id, "n", status="Paid")  # type: ignore[call-arg]
    assert store.get_invoice(seeded[0].id).status is Status.PENDING


def test_pdf_of_a_document(config, store, seeded):
    api = make(config, store)
    doc = api.invoice(seeded[0].id)["invoice"]["documents"][0]["doc_id"]
    out = api.pdf(doc)
    json.dumps(out)
    assert base64.b64decode(out["data_base64"]) == sample_pdf()
    assert out["name"] == "Made Up Cloud Inv. 82737.pdf"
    assert api.pdf("sample")["name"].endswith("(made up).pdf")
    assert api.pdf("doc-999")["error"]["code"] == "not_found"
    assert api.pdf("doc-x")["error"]["code"] == "not_found"
    assert api.pdf("../x")["error"]["code"] == "invalid_input"


def test_pdf_outside_the_sandbox_is_refused(config, store, tmp_path):
    secret = tmp_path / "outside.pdf"
    secret.write_bytes(b"%PDF-1.4 secret")
    inv = store.add_invoice(
        NewInvoice(documents=(DocumentFields(path="../outside.pdf"),)), by="Pat Example")
    inv2 = store.add_invoice(
        NewInvoice(documents=(DocumentFields(path=secret.as_posix()),)), by="Pat Example")
    api = make(config, store)
    for i in (inv, inv2):
        d = api.invoice(i.id)["invoice"]["documents"][0]["doc_id"]
        for call in (api.pdf, api.open_external):
            out = call(d)
            assert out["error"]["code"] == "not_found" and "outside" in out["error"]["message"]


def test_missing_locked_and_empty_files_are_sentences(config, store, seeded, monkeypatch):
    api = make(config, store)
    doc = api.invoice(seeded[0].id)["invoice"]["documents"][0]["doc_id"]
    real = Path.read_bytes

    def locked(self):
        raise PermissionError("locked")

    monkeypatch.setattr(Path, "read_bytes", locked)
    out = api.pdf(doc)
    assert out["error"]["code"] == "unreadable" and "locked" in out["error"]["message"]
    monkeypatch.setattr(Path, "read_bytes", real)

    _pdf(config, "1391/Made Up Cloud Inv. 82737.pdf", b"")
    out = api.pdf(doc)
    assert out["error"]["code"] == "unreadable" and "empty" in out["error"]["message"]

    (config.sandbox_root / "1391/Made Up Cloud Inv. 82737.pdf").unlink()
    out = api.pdf(doc)
    assert out["error"]["code"] == "unreadable" and "not there" in out["error"]["message"]


def test_open_external_uses_the_injected_opener(config, store, seeded):
    opened: list[str] = []
    api = make(config, store, startfile=opened.append)
    doc = api.invoice(seeded[0].id)["invoice"]["documents"][0]["doc_id"]
    out = api.open_external(doc)
    assert out["ok"] is True
    assert Path(opened[0]) == config.sandbox_root / "1391" / "Made Up Cloud Inv. 82737.pdf"


def test_open_external_off_windows_is_a_sentence(config, store, seeded, monkeypatch):
    monkeypatch.delattr("os.startfile", raising=False)
    api = make(config, store)
    doc = api.invoice(seeded[0].id)["invoice"]["documents"][0]["doc_id"]
    out = api.open_external(doc)
    assert out["error"]["code"] == "not_available" and "Windows" in out["error"]["message"]
    assert api.open_external("sample")["error"]["code"] == "not_available"


def test_open_external_opener_failure_is_a_sentence(config, store, seeded):
    def boom(_p):
        raise OSError("no app")

    api = make(config, store, startfile=boom)
    doc = api.invoice(seeded[0].id)["invoice"]["documents"][0]["doc_id"]
    assert api.open_external(doc)["error"]["code"] == "not_available"


# ---------- start-up helpers and the installed app's rules ----------

def test_open_store_never_creates_a_database(config):
    store, notice = services.open_store(config)
    assert store is None and notice is None
    assert not config.database_path.exists()
    assert services.open_store(None) == (None, None)


def test_open_store_opens_an_existing_database_and_backs_it_up(config, store):
    store.close()
    opened, notice = services.open_store(config)
    assert opened is not None and notice is None
    assert services.daily_backup(config, opened, TODAY) is None
    assert any(config.backups_dir.glob("*.sqlite"))
    assert services.daily_backup(config, opened, TODAY) is None  # already made today: no error
    opened.close()


def test_a_backup_failure_is_shown_not_raised(config, store, monkeypatch):
    def boom(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(store, "daily_backup", boom)
    assert "backup was not made" in services.daily_backup(config, store, TODAY)


def test_find_config_looks_in_local_app_data_first(tmp_path, monkeypatch, config):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "lad"))
    (tmp_path / "lad" / "AP").mkdir(parents=True)
    monkeypatch.setattr(services, "DEFAULT_CONFIG", tmp_path / "nope.toml")
    assert services.find_config() is None
    toml = tmp_path / "lad" / "AP" / "local.toml"
    toml.write_text(f"[paths]\nsandbox_root = '{config.paths.sandbox_root}'\n"
                    "automation = 'auto'\ntracker = 't.xlsx'\n", encoding="utf-8")
    found = services.find_config()
    assert found is not None and found.paths.automation == Path("auto")
    toml.write_text("not toml [", encoding="utf-8")
    assert services.find_config() is None  # unreadable: run without data, no crash


def test_rules_root_prefers_a_pyinstaller_bundle(tmp_path, monkeypatch):
    from ap.rules import RULES_DIR, rules_root

    assert (rules_root() / "companies.toml").is_file() and rules_root() == RULES_DIR
    (tmp_path / "rules").mkdir()
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    assert rules_root() == tmp_path / "rules"


def test_packaging_spec_ships_rules():
    spec = (Path(window.__file__).resolve().parents[3] / "packaging" / "ap.spec").read_text()
    assert '"rules"' in spec


def test_every_result_is_json_safe(config, store, seeded):
    api = make(config, store)
    doc = api.invoice(seeded[0].id)["invoice"]["documents"][0]["doc_id"]
    for out in (api.invoices(), api.invoice(seeded[1].id), api.update_notes(seeded[1].id, "n"),
                api.pdf(doc), api.app_info(), api.invoice(0)):
        json.dumps(out)
