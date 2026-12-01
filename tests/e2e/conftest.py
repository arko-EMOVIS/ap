"""Fixtures for the end-to-end tests: the real ``Api`` behind the page in Chromium (``harness.py``).

Skipped when Playwright is not installed (``pip install -e ".[e2e]"``). The browser:
``AP_E2E_BROWSER`` (a path to a Chromium binary, or ``msedge``), else Edge on Windows (the engine
under WebView2), else Playwright's own Chromium. Everything runs on made-up data in ``tmp_path``:
the Windows folders are pointed there, so no real AppData, config or database is read.
"""

from __future__ import annotations

import os
import sys
from datetime import date
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import Page, sync_playwright  # noqa: E402

from ap.app.bridge import Api  # noqa: E402
from ap.app.window import ui_root  # noqa: E402

from .harness import Harness  # noqa: E402

TODAY = date(2026, 11, 30)
PERSON = "Pat Example"
SIZES = {"1080p": (1920, 1080), "1440p": (2560, 1440)}


def pytest_collection_modifyitems(items):
    for item in items:
        if "/e2e/" in str(item.fspath).replace("\\", "/"):
            item.add_marker(pytest.mark.e2e)


@pytest.fixture(autouse=True)
def windows_folders(tmp_path, monkeypatch):
    """%LOCALAPPDATA% and the user folder inside tmp_path (as tests/test_app_workspace.py)."""
    base = tmp_path / "local"
    home = tmp_path / "home"
    base.mkdir()
    (home / "AppData").mkdir(parents=True)
    monkeypatch.setenv("LOCALAPPDATA", str(base))
    monkeypatch.setenv("APPDATA", str(home / "AppData" / "Roaming"))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERNAME", PERSON)
    for k in ("SystemRoot", "WINDIR", "ProgramFiles", "ProgramFiles(x86)", "ProgramW6432",
              "ProgramData", "HOMEDRIVE", "HOMEPATH"):
        monkeypatch.delenv(k, raising=False)
    return base


@pytest.fixture
def demo_dir(tmp_path) -> Path:
    """An empty folder the person will pick in File → Set Up a Demo Folder."""
    p = tmp_path / "Documents" / "AP Demo"
    p.mkdir(parents=True)
    return p


@pytest.fixture
def api() -> Api:
    """The real bridge with no config and no database: the app as a new laptop starts it."""
    return Api(frameless=True, today=lambda: TODAY, startfile=lambda p: None)


@pytest.fixture
def harness(api):
    with Harness(api, ui_root()) as h:
        yield h


def _launch(pw):
    choice = os.environ.get("AP_E2E_BROWSER")
    if choice == "msedge" or (not choice and sys.platform == "win32"):
        return pw.chromium.launch(channel="msedge")
    if choice:
        return pw.chromium.launch(executable_path=choice)
    bundled = Path("/opt/pw-browsers/chromium")
    if bundled.is_file():
        return pw.chromium.launch(executable_path=str(bundled))
    return pw.chromium.launch()


@pytest.fixture(scope="session")
def browser():
    with sync_playwright() as pw:
        b = _launch(pw)
        yield b
        b.close()


class PageErrors(list):
    """Uncaught errors and console errors seen on the page."""


@pytest.fixture
def page(browser, harness, request) -> Page:
    """The AP page at 1920×1080 on the real Python. Fails the test on any page error, console
    error or bridge call pywebview could not have answered."""
    w, h = SIZES["1080p"]
    ctx = browser.new_context(viewport={"width": w, "height": h}, device_scale_factor=1)
    ctx.add_init_script(path=str(Path(__file__).with_name("shim.js")))
    pg = ctx.new_page()
    errors = PageErrors()

    def _console(m):
        # a failed load is listed by its URL below
        if m.type == "error" and not m.text.startswith("Failed to load resource"):
            errors.append(f"console {m.type}: {m.text}")

    pg.on("pageerror", lambda e: errors.append(f"page error: {e}"))
    pg.on("console", _console)
    pg.on("response",
          lambda r: errors.append(f"HTTP {r.status}: {r.url}") if r.status >= 400 else None)
    pg.errors = errors  # type: ignore[attr-defined]
    log: list[str] = []  # everything the page said, to explain a failure on CI
    pg.on("console", lambda m: log.append(f"{m.type}: {m.text}"))
    pg.on("requestfailed", lambda r: log.append(f"request failed: {r.url} {r.failure}"))
    pg.on("framenavigated",
          lambda f: log.append(f"navigated: {f.url}") if f == pg.main_frame else None)
    pg.log = log  # type: ignore[attr-defined]
    pg.goto(harness.url)
    pg.wait_for_function("window.AP && AP.backend === 'pywebview'")
    yield pg
    ctx.close()
    if not getattr(request.node, "allow_page_errors", False):
        assert not errors, "\n".join(errors)
        assert not harness.failures, "\n".join(harness.failures)


@pytest.fixture
def scratch(tmp_path) -> Path:
    """Where a test's screenshots go: ``AP_E2E_SHOTS`` when set (to look at them), else
    tmp_path."""
    where = os.environ.get("AP_E2E_SHOTS")
    p = Path(where) if where else tmp_path / "shots"
    p.mkdir(parents=True, exist_ok=True)
    return p


@pytest.fixture
def folder(page, harness, demo_dir, request) -> Path:
    """A fresh demo folder, set up through File → Set Up a Demo Folder…, the page reloaded on
    it. Page errors of the glitches already listed (``flow.KNOWN_PAGE_ERRORS``, each with its own
    xfail test) do not fail every other test of the flow; any other page error still does."""
    from .flow import KNOWN_PAGE_ERRORS, set_up_demo_folder

    set_up_demo_folder(page, harness, demo_dir)
    yield demo_dir
    request.node.allow_page_errors = True
    unknown = [e for e in page.errors if not any(k in e for k in KNOWN_PAGE_ERRORS.values())]
    assert not unknown, "\n".join(unknown)
    assert not harness.failures, "\n".join(harness.failures)
