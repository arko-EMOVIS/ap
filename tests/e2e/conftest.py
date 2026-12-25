"""The page on the real Python, on a made-up world. Each test gets its own copy of the world and
its own ``LOCALAPPDATA``; the browser is shared.

``AP_E2E_BROWSER`` may name a Chromium or Edge program; otherwise Edge is used on Windows and
Playwright's Chromium elsewhere.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import sys
from datetime import date
from pathlib import Path

import pytest

from ap.demo import build_world

from .harness import SHIM, Harness

UI = Path(__file__).resolve().parents[2] / "ui"


def _missing() -> str:
    """Why these tests cannot run here, or nothing."""
    if importlib.util.find_spec("playwright") is None:
        return "Playwright is not installed (pip install -e .[e2e])"
    if importlib.util.find_spec("ap.app.bridge") is None:
        return "the bridge (ap.app.bridge) is not in this checkout yet"
    if not (UI / "index.html").is_file():
        return "the page (ui/index.html) is not in this checkout yet"
    return ""


@pytest.fixture(scope="session")
def browser():
    if reason := _missing():
        pytest.skip(reason)
    from playwright.sync_api import Error, sync_playwright

    options: dict = {}
    if program := os.environ.get("AP_E2E_BROWSER"):
        options["executable_path"] = program
    elif sys.platform == "win32":
        options["channel"] = "msedge"
    with sync_playwright() as playwright:
        try:
            started = playwright.chromium.launch(**options)
        except Error as exc:
            if os.environ.get("CI"):
                raise  # in the build a missing browser is a failure, not a skip
            pytest.skip(f"no browser to run in: {str(exc).splitlines()[0]}")
        yield started
        started.close()


@pytest.fixture(scope="session")
def world_template(tmp_path_factory):
    folder = tmp_path_factory.mktemp("e2e-world")
    home = build_world(folder, date.today())
    return folder, home.relative_to(folder)


@pytest.fixture
def home(world_template, tmp_path, monkeypatch):
    """This test's copy of the 1391 ``Accounts Payable`` folder."""
    template, relative = world_template
    shutil.copytree(template, tmp_path / "world")
    for name in ("LOCALAPPDATA", "HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(tmp_path / "person"))
    for module in ("ap.sap_numbers", "ap.moving", "ap.io.invoice_pdfs",
                   "ap.new_invoices"):  # deep folders
        monkeypatch.setattr(f"{module}.LONGEST", 1000)
    return tmp_path / "world" / relative


@pytest.fixture
def app(browser, home):
    """``Api`` on the world, served to the page. The folder is chosen as a person would."""
    from ap.app.bridge import Api

    api = Api(frameless=True, demo=False)
    with Harness(api, UI) as harness:
        harness.window.dialog_answer = [str(home)]
        status = api.choose_folder()
        assert status.get("ready"), status
        yield harness


@pytest.fixture
def page(browser, app):
    """The page, open. Fails the test on any script error or an answer pywebview could not send."""
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    context.add_init_script(path=str(SHIM))
    opened = context.new_page()
    errors: list[str] = []
    opened.on("pageerror", lambda exc: errors.append(str(exc)))
    opened.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    yield opened
    context.close()
    assert errors == []
    assert app.failures == []
