"""Demo mode (made-up data only), the argument parsing and the versions fallback. No GUI needed."""

from __future__ import annotations

import json
import sys
import types
from importlib import metadata

from ap.app import bridge, window
from ap.app.bridge import Api


def test_demo_api_reports_demo_and_never_touches_data():
    class Boom:
        def __getattr__(self, name):
            raise AssertionError(f"demo mode touched the store: {name}")

    api = Api(demo=True, store=Boom(), config=Boom())
    info = api.app_info()
    assert info["demo"] is True
    assert info["database"]["present"] is False
    for result in (api.invoices(), api.invoice(1), api.update_notes(1, "x")):
        assert result["error"]["code"] == "demo"
    assert api.pdf("sample")["name"].endswith("(made up).pdf")
    assert api.pdf("doc-1-1")["error"]["code"] == "no_database"


def test_normal_api_is_not_demo():
    assert Api().app_info()["demo"] is False


def test_demo_window_never_reads_config_or_opens_a_store(monkeypatch):
    created = {}
    fake = types.ModuleType("webview")
    fake.settings = {}
    fake.create_window = lambda **kw: created.update(kw) or object()
    fake.start = lambda **kw: None
    monkeypatch.setitem(sys.modules, "webview", fake)

    def boom(*a, **k):
        raise AssertionError("demo mode touched the real data")

    monkeypatch.setattr(window.services, "find_config", boom)
    monkeypatch.setattr(window.services, "open_store", boom)
    monkeypatch.setattr(window.services, "daily_backup", boom)
    monkeypatch.setattr("ap.app.events.wire_window_events", lambda *a, **k: None)
    assert window.open_window(demo=True) == 0
    assert created["js_api"].app_info()["demo"] is True


def test_demo_argument_is_parsed(monkeypatch):
    from ap.app import __main__ as app_main

    seen = {}
    monkeypatch.setattr(app_main, "open_window", lambda **kw: seen.update(kw) or 0)
    assert app_main.main(["--demo"]) == 0
    assert seen == {"framed": False, "debug": False, "demo": True}
    app_main.main([])
    assert seen["demo"] is False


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


class _Spy:
    """A store that fails the test if anything is read or written while demo is on."""

    def __init__(self):
        self.armed = False
        self.touched = []

    def __getattr__(self, name):
        if name.startswith("__") or not self.armed:
            raise AttributeError(name)
        self.touched.append(name)
        raise AssertionError(f"touched the store: {name}")


def test_set_demo_switches_on_and_off_without_touching_the_store():
    store = _Spy()
    api = Api(store=store, config=_Spy())
    store.armed = True  # from here on, any touch of the store fails the test
    assert api.set_demo(True) == {"ok": True, "demo": True}
    assert api.app_info()["demo"] is True
    assert api._store is None and api._config is None
    for result in (api.invoices(), api.invoice(1), api.update_notes(1, "x")):
        assert result["error"]["code"] == "demo"
    assert api.pdf("doc-1-1")["error"]["code"] == "no_database"
    assert store.touched == []
    assert api.set_demo(False) == {"ok": True, "demo": False}
    assert api._demo is False
    assert api._store is store  # the real store was only ignored, never closed or replaced


def test_set_demo_rejects_non_booleans():
    api = Api()
    for bad in (None, "true", 1):
        assert api.set_demo(bad)["error"]["code"] == "invalid_input"
    assert api.app_info()["demo"] is False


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
    assert "'set_demo'" in (ui / "app/api.js").read_text(encoding="utf-8")
