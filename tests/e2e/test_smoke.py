"""The app starts: the page loads, reaches Python and shows the made-up invoices."""

from __future__ import annotations

import pytest
from openpyxl import load_workbook

from ap.app.selftest import refresh_once

from .harness import SHIM

pytestmark = pytest.mark.e2e


def test_the_page_shows_what_python_found(app, page):
    snapshot = refresh_once(app.api)
    waiting = {c["invoice_id"] for c in snapshot["changes"]}
    vendors = sorted({i["vendor"] for i in snapshot["invoices"] if i["id"] in waiting})
    assert vendors
    page.goto(app.url)
    page.wait_for_function(
        "names => names.some(n => document.body.innerText.includes(n))", arg=vendors,
        timeout=30_000)
    assert any(name == "snapshot" for name, _ in app.calls)


def test_without_python_the_page_never_shows_made_up_invoices(browser, app):
    """Made-up answers are for ``?mock`` only: a slow start must not pass them off as real."""
    context = browser.new_context()
    page = context.new_page()
    asked = []
    page.on("request", lambda r: asked.append(r.url))
    page.clock.install()
    page.goto(app.url)
    page.clock.run_for(5_000)
    assert page.evaluate("AP.backend") is None
    page.clock.run_for(20_000)
    page.get_by_text("AP Did Not Start Properly").wait_for(timeout=10_000)
    assert not [u for u in asked if "/mock/" in u]
    context.close()


def test_python_that_arrives_late_is_still_used(browser, app):
    context = browser.new_context()
    page = context.new_page()
    page.goto(app.url)
    page.wait_for_timeout(2_500)
    page.add_script_tag(path=str(SHIM))
    page.wait_for_function("AP.backend === 'python'", timeout=10_000)
    context.close()


def test_export_to_excel_writes_the_rows_on_screen(app, page):
    """It once saved headings only on four screens: the page sent an empty list for "all"."""
    snapshot = refresh_once(app.api)
    page.goto(app.url)
    page.wait_for_function("window.AP && AP.store.phase === 'ready'", timeout=30_000)
    have = {
        "today": snapshot["changes"],
        "orders": snapshot["pos"],
        "files": snapshot["files"],
        "shared": snapshot["shared"],
        "invoices": snapshot["invoices"],
        "metrics": snapshot["metrics"]["people"],
    }
    folder = app.api._current().folders.data / "Exports"
    for view, rows in have.items():
        assert rows, view
        before = set(folder.glob("*.xlsx"))
        page.evaluate("v => AP.go(v)", view)
        page.wait_for_timeout(500)
        page.evaluate("document.querySelector('[data-cmd=export]').click()")
        for _ in range(50):
            if new := set(folder.glob("*.xlsx")) - before:
                break
            page.wait_for_timeout(100)
        assert len(new) == 1, view
        book = load_workbook(new.pop())
        assert book.worksheets[0].max_row > 1, view
        assert book.worksheets[0]["A2"].value, view
