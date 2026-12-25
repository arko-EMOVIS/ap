"""Settings, Updates, and the button in the title bar once a new version is ready."""

from __future__ import annotations

import pytest

pytest.importorskip("playwright")

from playwright.sync_api import expect  # noqa: E402

from tests.services.test_updates import KEY, GitHub, Keys, make  # noqa: E402

from .test_smoke import ready  # noqa: E402

pytestmark = pytest.mark.e2e


def test_the_key_the_update_and_the_restart(app, page, tmp_path):
    exe = tmp_path / "apps" / "AP-Beta.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"the old exe")
    keys = Keys()
    up = make(exe, GitHub(private=True), keys=keys)
    up._tell = app.api._updates._tell
    app.api._updates = up
    ready(app, page)
    button = page.locator("#update-ready")
    expect(button).to_be_hidden()

    page.evaluate("AP.settings.show('updates')")
    panel = page.locator("#settings-open")
    page.locator("#update-check").click()
    expect(panel).to_contain_text("The AP repository is private")
    # news of the check that arrives now leaves the key box alone
    page.locator("#key-box").focus()
    page.evaluate("window.box = document.activeElement")
    page.evaluate("s => AP.emit('update', s)", {**up.status(), "state": "checking", "message": ""})
    expect(panel).to_contain_text("Checking for updates.")
    assert page.evaluate("document.activeElement === box && box.isConnected")
    page.evaluate("s => AP.emit('update', s)", up.status())
    page.locator("#key-box").fill("hello")
    panel.get_by_role("button", name="Save Key").click()
    expect(page.locator(".s4-snackbar").last).to_contain_text("not a GitHub key")
    expect(page.locator("#key-box")).to_have_value("hello")
    page.locator("#key-box").fill(KEY)
    panel.get_by_role("button", name="Save Key").click()
    expect(panel).to_contain_text("Key Saved")
    expect(panel).to_contain_text("AP Beta 200 is ready")
    assert keys.key == KEY and KEY not in page.content()

    for width in (1920, 1280, 960):
        page.set_viewport_size({"width": width, "height": 800})
        expect(button).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    button.click()
    page.wait_for_function("() => true")
    for _ in range(50):
        if up._restart:
            break
        page.wait_for_timeout(100)
    assert up._restart and up.finish() and up.opened == [exe]


def test_from_the_source_there_is_no_update_page(app, page):
    ready(app, page)
    page.evaluate("AP.go('settings')")
    expect(page.locator('[data-tab="about"]')).to_be_visible()
    expect(page.locator('[data-tab="updates"]')).to_have_count(0)
