"""Step 6 of the demo: a status set by hand from the Invoices list's row menu (History says "Set by
hand" with the person), and the Reminders screen's draft for the requestor."""

from __future__ import annotations

import pytest
from playwright.sync_api import expect

from .conftest import PERSON
from .flow import added_by_api, go, page_errors, reload, shot


@pytest.fixture
def flagged(page, api, folder):
    """MU-1001, received 28 days ago, typed with no SAP vendor ID (flag Vendor Not Set Up), so
    its requestor is due a reminder."""
    inv = added_by_api(api, folder, date_received="2026-11-02", vendor_id="")
    reload(page)
    return inv


def mark_by_hand(page, status):
    go(page, "invoices")
    row = page.locator("#inv-table tbody tr", has_text="MU-1001")
    row.click(button="right")
    page.locator("#inv-row-menu .s4-menu-item", has_text=f"Mark {status}…").click()
    form = page.locator("[data-status-form]")
    expect(form).to_be_visible()
    expect(form.locator("[data-status-text]")).to_contain_text(
        f"Mark this invoice {status} by hand?")
    form.locator("[data-status-note]").fill("demo")
    form.locator("[data-status-go]").click()
    expect(page.locator(".s4-snackbar").last).to_contain_text(f"Marked {status}")


def test_mark_ready_by_hand_from_the_row_menu(page, api, flagged, scratch):
    mark_by_hand(page, "Ready to Record")
    assert api.invoice(flagged)["invoice"]["status"] == "Ready to Record"
    expect(page.locator(".s4-subpage[data-page=invoice] [data-inv-meta]")).to_contain_text(
        "Ready to Record")
    page.locator("#inv-tab-history").click()
    item = page.locator("[data-inv-history] li", has_text="Status Set by Hand")
    expect(item).to_contain_text("Pending → Ready to Record · Set by hand: demo")
    expect(item).to_contain_text(PERSON)
    shot(page, scratch, "history-set-by-hand")


def test_mark_paid_by_hand_moves_the_pdf(page, api, flagged, folder):
    mark_by_hand(page, "Paid")
    assert api.invoice(flagged)["invoice"]["status"] == "Paid"
    assert [p.name for p in (folder / "Paid Invoices").iterdir()] == [
        "Made Up Supplies Inv. MU-1001 11-20-2026 $1,250.00.pdf"]
    assert list((folder / "Pending Invoices").iterdir()) == []


def test_the_list_shows_the_status_set_by_hand_on_going_back(page, api, flagged):
    mark_by_hand(page, "Ready to Record")
    page.go_back()
    row = page.locator("#inv-table tbody tr", has_text="MU-1001")
    expect(row).to_contain_text("Ready to Record", timeout=1000)


def test_reminders_show_a_draft_for_the_requestor(page, flagged, scratch):
    go(page, "reminders")
    view = page.locator(".s4-view[data-view=reminders]")
    expect(view.locator("[data-rem-people]")).to_contain_text(PERSON)
    expect(view.locator("[data-rem-people]")).to_contain_text("1 Vendor Setup")
    expect(view.locator("[data-rem-email]")).to_contain_text(f"Hello {PERSON},")
    expect(view.locator("[data-rem-email]")).to_contain_text("MU-1001")
    shot(page, scratch, "reminders-draft")


def test_reminders_drop_an_invoice_paid_since(page, flagged, request, scratch):
    go(page, "reminders")
    expect(page.locator("[data-rem-people]")).to_contain_text(PERSON)
    mark_by_hand(page, "Paid")
    go(page, "reminders")
    shot(page, scratch, "reminders-after-paid")
    page_errors(page, request)
    view = page.locator(".s4-view[data-view=reminders]")
    expect(view).to_contain_text("Nobody Is Due a Reminder", timeout=3000)
    expect(view).not_to_contain_text(PERSON)


def test_reminders_counts_are_plain_english(page, flagged):
    go(page, "reminders")
    expect(page.locator(".s4-view[data-view=reminders]")).to_contain_text("1 to check")
    expect(page.locator(".s4-view[data-view=reminders]")).not_to_contain_text("1 lines")


def open_invoice_page(page):
    go(page, "invoices")
    page.locator("#inv-table tbody tr", has_text="MU-1001").locator("[data-page-open]").click()
    meta = page.locator(".s4-subpage[data-page=invoice] [data-inv-meta]")
    expect(meta).to_contain_text("Pending")
    return meta


def test_the_invoice_page_follows_a_change_made_elsewhere(page, api, flagged):
    meta = open_invoice_page(page)
    assert "error" not in api.set_status_by_hand(flagged, "Ready to Record", "elsewhere", True)
    page.evaluate("AP.emit('record-changed', { source: 'test' })")
    expect(meta).to_contain_text("Ready to Record", timeout=3000)


def test_the_invoice_page_is_current_when_shown_again(page, api, flagged):
    meta = open_invoice_page(page)
    page.evaluate("document.querySelector('[data-page=invoice]').hidden = true")
    assert "error" not in api.set_status_by_hand(flagged, "Ready to Record", "elsewhere", True)
    page.evaluate("AP.emit('record-changed', { source: 'test' })")
    page.evaluate("document.querySelector('[data-page=invoice]').hidden = false")
    expect(meta).to_contain_text("Ready to Record", timeout=3000)
