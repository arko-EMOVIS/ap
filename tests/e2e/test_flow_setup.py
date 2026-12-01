"""Step 1 of the demo: File → Set Up a Demo Folder… makes the four folders and switches to it."""

from __future__ import annotations

from playwright.sync_api import expect

from .flow import set_up_demo_folder, shot

FOUR = ("Inbox", "Pending Invoices", "Recorded Invoices", "Paid Invoices")


def test_set_up_a_demo_folder_from_the_file_menu(page, harness, demo_dir, scratch):
    page.locator(".s4-menubar .s4-menubar-item", has_text="File").first.click()
    expect(page.locator(".s4-menu:visible .s4-menu-item", has_text="Set Up a Demo Folder")
           ).to_be_enabled()
    shot(page, scratch, "setup-file-menu")
    page.keyboard.press("Escape")
    set_up_demo_folder(page, harness, demo_dir)
    assert harness.window.dialogs == 1
    assert sorted(p.name for p in demo_dir.iterdir()) == sorted(FOUR)
    expect(page.locator("#sb-demo")).to_be_visible()
    expect(page.locator("#sb-demo")).to_contain_text("Demo Folder: AP Demo")
    expect(page.locator(".s4-snackbar")).to_contain_text(
        "Demo folder ready: AP Demo (4 folders made)")
    expect(page.locator("#sb-db-text")).to_contain_text("0 Invoices")
    shot(page, scratch, "setup-done")


def test_settings_shows_the_demo_folder_open_now(page, folder):
    page.locator('#rail a.s4-nav-item[data-view="settings"]').click()
    expect(page.locator(".s4-view[data-view=settings]")).to_contain_text("Demo Folder: AP Demo")
    expect(page.locator(".s4-view[data-view=settings]")).to_contain_text("Open Now")


def test_a_cancelled_dialog_changes_nothing(page, harness, demo_dir):
    harness.window.dialog_answer = None
    page.locator(".s4-menubar .s4-menubar-item", has_text="File").first.click()
    page.locator(".s4-menu:visible .s4-menu-item", has_text="Set Up a Demo Folder").click()
    page.wait_for_timeout(300)
    assert harness.window.dialogs == 1
    assert list(demo_dir.iterdir()) == []
    expect(page.locator("#sb-demo")).to_be_hidden()
