"""The app starts: the page loads, reaches Python and shows the made-up invoices."""

from __future__ import annotations

import pytest

from ap.app.selftest import refresh_once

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
