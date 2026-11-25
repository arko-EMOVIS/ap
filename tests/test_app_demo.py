"""Demo mode: the real Python on a made-up world (ap.app.demo), the argument parsing and the
versions fallback. No GUI needed; everything is written under tmp_path."""

from __future__ import annotations

import base64
import json
import sys
import types
from datetime import UTC, date, datetime
from decimal import Decimal
from importlib import metadata
from pathlib import Path

import pymupdf
import pytest

from ap.app import bridge, demo, services, window
from ap.app.bridge import Api
from ap.app.demo import layout
from ap.app.sample import MARKER
from ap.config import OutsideSandboxError
from ap.record import FlagCode, Status
from ap.rules import load_companies

TODAY = date(2026, 11, 23)


def _now() -> datetime:
    return datetime(2026, 11, 23, 12, 0, tzinfo=UTC)


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    w = demo.build(tmp_path_factory.mktemp("demo"), TODAY, now=_now)
    yield w
    w.store.close()


class Boom:
    """A store or config that fails the test when anything on it is used."""

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        raise AssertionError(f"demo mode touched the real data: {name}")


def _files(root: Path) -> set[str]:
    return {p.relative_to(root).as_posix() for p in root.rglob("*")}


# -- the world -----------------------------------------------------------------------------

def test_the_world_is_laid_out_like_the_sandbox(world):
    sandbox = world.config.sandbox_root
    assert sandbox == world.root / layout.SANDBOX
    companies = load_companies()
    for company in companies.company:
        ap = sandbox / company.folder / companies.folders.ap
        for name in (layout.AP_INBOX, layout.TO_RECORD, layout.AWAITING_PAYMENT,
                     companies.folders.vendor_files):
            assert (ap / name).is_dir(), (company.code, name)
    assert world.config.sap_exports_dir.is_dir()
    assert world.config.automation_dir.parent.parent.name.startswith("1391")


def test_the_database_is_beside_the_sandbox_not_in_it(world):
    db = world.config.database_path
    assert db == world.root / layout.DATABASE and db.is_file()
    with pytest.raises(OutsideSandboxError):
        world.config.guard(db)
    assert world.store.path == db


def test_every_build_is_a_new_folder_and_nothing_is_reused(tmp_path):
    first = demo.build(tmp_path, TODAY, now=_now)
    second = demo.build(tmp_path, TODAY, now=_now)  # the same second: a counter is added
    try:
        assert first.root != second.root
        assert first.root.name.startswith("Demo 2026-11-23 120000")
        assert second.root.name.endswith("(2)")
        assert sorted(p.name for p in tmp_path.iterdir()) == sorted(
            [first.root.name, second.root.name])
        assert first.store.count_by_status() == second.store.count_by_status()
    finally:
        first.store.close()
        second.store.close()


def test_builds_are_the_same_every_time(tmp_path, world):
    again = demo.build(tmp_path, TODAY, now=_now)
    try:
        def rows(w):
            return services.invoices(w.store, TODAY)["invoices"]

        assert rows(again) == rows(world)
        assert _files(again.config.sandbox_root) == _files(world.config.sandbox_root)
    finally:
        again.store.close()


def test_about_sixty_invoices_over_every_status_and_flag(world):
    invoices = world.store.list_invoices()
    assert 55 <= len(invoices) <= 65
    counts = world.store.count_by_status()
    assert all(counts.get(s, 0) > 0 for s in Status)
    flags = {f.code for i in invoices for f in i.flags}
    for code in (FlagCode.NO_PO, FlagCode.NO_GR, FlagCode.PR_PENDING_APPROVAL,
                 FlagCode.PO_PENDING_APPROVAL, FlagCode.VENDOR_NOT_SET_UP, FlagCode.PARTIAL_GR,
                 FlagCode.NEW_PO_NEEDED, FlagCode.PDF_NOT_FOUND):
        assert code in flags, code
    assert any(len(i.lines) > 1 for i in invoices)
    assert any(i.amount is not None and i.amount < 0 for i in invoices)
    assert {"USD", "CAD", "EUR"} <= {i.currency for i in invoices}
    assert all(i.currency in ("USD", "CAD") for i in invoices if i.company == "1320")
    for inv in invoices:
        assert isinstance(inv.amount, Decimal)
        if inv.status in (Status.RECORDED, Status.PAID):
            assert inv.sap_doc and inv.sap_doc.startswith("5500")
        if inv.status == Status.PAID:
            assert inv.sap_payment and inv.sap_payment.startswith("1500")
            assert inv.payment_date and inv.payment_date <= TODAY


def test_every_pdf_is_a_made_up_file_in_its_status_folder(world):
    companies = load_companies()
    without = [i for i in world.store.list_invoices() if not i.documents]
    assert len(without) == 1 and without[0].flags[0].code == FlagCode.PDF_NOT_FOUND
    for inv in world.store.list_invoices():
        for doc in inv.documents:
            path = world.config.sandbox_root.joinpath(*doc.path.split("/"))
            assert path.is_file() and path.stat().st_size == doc.size
            parts = doc.path.split("/")
            assert parts[0] == companies.by_code(inv.company).folder
            expected = {Status.PENDING: layout.TO_RECORD, Status.READY: layout.TO_RECORD,
                        Status.VOID: layout.TO_RECORD, Status.RECORDED: layout.AWAITING_PAYMENT,
                        Status.PAID: companies.folders.vendor_files}[inv.status]
            assert parts[2] == expected
            if inv.status == Status.PAID:
                year, month = parts[4], parts[5]
                assert year == f"{inv.payment_date:%Y}"
                assert month in (f"{inv.payment_date:%m}", f"{inv.payment_date:%m %Y}")
    one = next(i for i in world.store.list_invoices() if i.documents)
    path = world.config.sandbox_root.joinpath(*one.documents[0].path.split("/"))
    doc = pymupdf.open(path)
    try:
        assert all(MARKER in page.get_text() for page in doc)
    finally:
        doc.close()


def test_pdfs_wait_in_the_ap_inbox_folders(world):
    companies = load_companies()

    def waiting(code):
        folder = (world.config.sandbox_root / companies.by_code(code).folder
                  / companies.folders.ap / layout.AP_INBOX)
        return [p for p in folder.iterdir() if p.suffix == ".pdf"]

    # the Inbox seed adds a few more that show the form's warnings (seed_20_inbox)
    assert len(waiting("1391")) >= 6 and len(waiting("1320")) >= 2


def test_history_reads_as_it_happened(world):
    paid = next(i for i in world.store.list_invoices() if i.status == Status.PAID)
    history = world.store.history(paid.id)
    assert [h.new for h in history if h.action.value == "status"] == [
        "Ready to Record", "Recorded", "Paid"]
    assert history[0].at.date() == paid.date_received
    assert history[-1].at.date() == paid.payment_date
    noted = [i for i in world.store.list_invoices() if i.notes]
    assert noted and any(h.field == "notes" for h in world.store.history(noted[0].id))


def test_seed_modules_run_in_name_order():
    names = demo.seed_modules()
    assert names == sorted(names)
    assert "seed_10_invoices" in names


# -- the Api in demo mode ------------------------------------------------------------------

def test_demo_api_works_on_the_demo_world_only(world):
    api = Api(demo=True, store=Boom(), config=Boom(), today=lambda: TODAY,
              demo_factory=lambda: world)
    info = api.app_info()
    assert info["demo"] is True
    assert info["database"]["present"] is True
    assert info["database"]["file"] == layout.DATABASE
    rows = api.invoices()["invoices"]
    assert 55 <= len(rows) <= 65
    first = api.invoice(rows[0]["id"])
    assert first["invoice"]["id"] == rows[0]["id"]
    note = api.update_notes(rows[0]["id"], "Tried in demo")
    assert note["invoice"]["notes"] == "Tried in demo"
    assert note["history"][-1]["by"] == demo.DEFAULT_USER
    doc = next(r for r in rows if r["has_pdf"])
    doc_id = api.invoice(doc["id"])["invoice"]["documents"][0]["doc_id"]
    pdf = api.pdf(doc_id)
    assert base64.b64decode(pdf["data_base64"]).startswith(b"%PDF")
    assert api.pdf("sample")["name"].endswith("(made up).pdf")
    json.loads(json.dumps(info))


def test_set_demo_switches_without_touching_the_real_data(world):
    api = Api(store=Boom(), config=Boom(), demo_factory=lambda: world)
    assert api.set_demo(True) == {"ok": True, "demo": True}
    assert api._store is world.store and api._config is world.config
    assert api.invoices()["database"]["present"] is True
    assert api.set_demo(False) == {"ok": True, "demo": False}
    assert isinstance(api._real_store, Boom)  # kept, never closed or replaced


def test_the_world_is_built_once(world):
    calls = []

    def factory():
        calls.append(1)
        return world

    api = Api(demo=True, demo_factory=factory)
    api.invoices()
    api.set_demo(False)
    api.set_demo(True)
    api.app_info()
    assert calls == [1]


def test_a_failed_build_is_a_sentence_and_demo_stays_off():
    def broken():
        raise OSError("disk full")

    api = Api(demo_factory=broken)
    result = api.set_demo(True)
    assert result["error"]["code"] == "demo_failed"
    assert "disk full" in result["error"]["message"]
    assert api.app_info()["demo"] is False
    started = Api(demo=True, demo_factory=broken)
    info = started.app_info()
    assert info["database"]["present"] is False
    assert "disk full" in info["database"]["notice"]


def test_default_demo_folder_is_in_ap_s_app_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    api = Api(demo=True, today=lambda: TODAY)
    try:
        assert api.app_info()["database"]["present"] is True
        root = api._world.root
        assert root.parent == tmp_path / "local" / "AP" / "Demo"
        assert {p.name for p in tmp_path.iterdir()} == {"local"}
    finally:
        api._world.store.close()


def test_rejects_non_booleans():
    api = Api()
    for bad in (None, "true", 1):
        assert api.set_demo(bad)["error"]["code"] == "invalid_input"
    assert api.app_info()["demo"] is False


def test_normal_api_is_not_demo():
    assert Api().app_info()["demo"] is False


def test_demo_window_never_reads_config_or_opens_a_store(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    created = {}
    fake = types.ModuleType("webview")
    fake.settings = {}
    fake.create_window = lambda **kw: created.update(kw) or object()
    fake.start = lambda **kw: None
    monkeypatch.setitem(sys.modules, "webview", fake)
    monkeypatch.setattr(window, "storage_dir", lambda: tmp_path / "webview")

    def boom(*a, **k):
        raise AssertionError("demo mode touched the real data")

    monkeypatch.setattr(window.services, "find_config", boom)
    monkeypatch.setattr(window.services, "open_store", boom)
    monkeypatch.setattr(window.services, "daily_backup", boom)
    monkeypatch.setattr("ap.app.events.wire_window_events", lambda *a, **k: None)
    assert window.open_window(demo=True) == 0
    api = created["js_api"]
    assert api.app_info()["demo"] is True
    assert api._world.root.is_relative_to(tmp_path)
    api._world.store.close()


def test_demo_argument_is_parsed(monkeypatch):
    from ap.app import __main__ as app_main

    seen = {}
    monkeypatch.setattr(app_main, "open_window", lambda **kw: seen.update(kw) or 0)
    assert app_main.main(["--demo"]) == 0
    assert seen == {"framed": False, "debug": False, "demo": True}
    app_main.main([])
    assert seen["demo"] is False


# -- versions and build ------------------------------------------------------------------

def test_package_version_falls_back_to_the_module(monkeypatch):
    def missing(name):
        raise metadata.PackageNotFoundError(name)

    monkeypatch.setattr(bridge.metadata, "version", missing)
    assert bridge._package_version("pywebview", ("no_such_module_xyz", "json")) == json.__version__
    assert bridge._package_version("nothing", ("no_such_module_xyz",)) == "not installed"
    assert bridge._package_version("nothing") == "not installed"


def test_module_version_reads_versionbind(monkeypatch):
    fake = types.ModuleType("fake_pymupdf")
    fake.VersionBind = "1.99.0"
    monkeypatch.setitem(sys.modules, "fake_pymupdf", fake)
    assert bridge._module_version(("fake_pymupdf",)) == "1.99.0"


def test_build_is_development_without_the_build_module():
    assert Api().app_info()["build"] == "development"


def test_build_label_comes_from_the_build_module(monkeypatch):
    fake = types.ModuleType("ap._build")
    fake.BUILD, fake.COMMIT, fake.BUILT = "beta 26", "d7cae22", "2026-11-23"
    monkeypatch.setitem(sys.modules, "ap._build", fake)
    monkeypatch.setattr("ap._build", fake, raising=False)
    assert Api().app_info()["build"] == "beta 26 · d7cae22 · 2026-11-23"


def test_page_wiring_for_demo_toggle_and_status_bar():
    ui = window.ui_root()
    assert "Demo: Made-Up Data" in (ui / "index.html").read_text(encoding="utf-8")
    assert "$('sb-demo').hidden = !info.demo" in (ui / "app/ap.js").read_text(encoding="utf-8")
    commands = (ui / "app/commands.js").read_text(encoding="utf-8")
    assert "'Show Demo Data'" in commands and "'Show My Data'" in commands
    assert "set_demo(" in commands


def test_page_sends_demo_calls_to_python():
    api_js = (window.ui_root() / "app/api.js").read_text(encoding="utf-8")
    assert "!AP.demo" not in api_js  # demo is no longer routed to the mock
    assert "new Proxy(" in api_js


def test_nothing_is_written_to_the_repo(world):
    repo = Path(__file__).resolve().parents[1]
    assert not world.root.is_relative_to(repo)
    assert not any(p.suffix in (".sqlite", ".pdf") for p in (repo / "config").iterdir())
