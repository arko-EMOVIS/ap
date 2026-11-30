"""Steps 4 and 5 of the demo: Record in SAP (copy boxes, the SAP document number typed, Confirm
Recorded: stamped, moved to Recorded Invoices) and Payments (Mark Paid with the payment number
typed: moved to Paid Invoices). The invoice before each step is set up through the bridge."""

from __future__ import annotations

import pytest
from playwright.sync_api import expect

from ap.io.pdf import read_pdf

from .flow import added_by_api, go, page_errors, reload, shot

NAME = "Made Up Supplies Inv. MU-1001 11-20-2026 $1,250.00.pdf"
SAP_DOC = "5500001234"
SAP_PAY = "1500004321"


def text_of(path):
    return " ".join(read_pdf(path.read_bytes()).page_texts)


@pytest.fixture
def ready(page, api, folder):
    inv = added_by_api(api, folder, ready=True)
    reload(page)
    return inv


@pytest.fixture
def recorded(page, api, folder):
    inv = added_by_api(api, folder, ready=True)
    assert "error" not in api.record_confirm(inv, SAP_DOC, "Pat Example", "2026-11-30")
    reload(page)
    return inv


def open_record_page(page):
    go(page, "record")
    expect(page.locator("[data-rec-count]")).to_have_text(
        "1 invoice is Ready to Record, oldest first.")
    page.locator(".s4-view[data-view=record] [data-page-open]", has_text="MU-1001").click()
    expect(page.locator(".s4-subpage[data-page=record-invoice]")).to_be_visible()


def confirm_recorded(page):
    page.fill("#rec-sapdoc", SAP_DOC)
    expect(page.locator("[data-rec-confirm]")).to_be_enabled()
    page.locator("[data-rec-confirm]").click()
    expect(page.locator(".s4-snackbar").last).to_contain_text(f"Recorded {SAP_DOC}")


def test_copy_boxes_copy_in_order(page, ready, scratch):
    open_record_page(page)
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    boxes = page.locator(".s4-subpage[data-page=record-invoice] .ap-copy")
    expect(boxes.first).to_contain_text("Company Code")
    expect(boxes.first).to_have_attribute("data-next", "")
    boxes.first.click()
    expect(page.locator(".s4-snackbar").last).to_contain_text("Copied Company Code")
    assert page.evaluate("navigator.clipboard.readText()") == "1391"
    # the next box down is marked Next
    expect(boxes.nth(1)).to_have_attribute("data-next", "")
    expect(boxes.nth(1)).to_contain_text("100777")
    shot(page, scratch, "record-copy")


def test_confirm_recorded_stamps_and_moves_the_pdf(page, api, ready, folder, request, scratch):
    open_record_page(page)
    assert (folder / "Pending Invoices" / NAME).is_file()
    confirm_recorded(page)
    moved = folder / "Recorded Invoices" / NAME
    assert moved.is_file() and not (folder / "Pending Invoices" / NAME).exists()
    assert SAP_DOC in text_of(moved)  # the stamp
    assert api.invoice(ready)["invoice"]["status"] == "Recorded"
    expect(page.locator(".s4-view[data-view=record]")).to_be_visible()  # back on the list
    shot(page, scratch, "record-confirmed")
    page_errors(page, request)


def test_the_record_list_empties_after_the_last_one(page, ready, request, scratch):
    open_record_page(page)
    confirm_recorded(page)
    page.wait_for_timeout(800)
    shot(page, scratch, "record-list-after")
    errors = page_errors(page, request)
    expect(page.locator(".s4-view[data-view=record] [data-rec-count]")).to_have_text("")
    expect(page.locator("#rec-states, .s4-view[data-view=record] .s4-states").first
           ).to_have_attribute("data-state", "empty")
    assert errors == []


def test_recording_the_last_one_still_offers_undo(page, ready, request):
    open_record_page(page)
    confirm_recorded(page)
    page.wait_for_timeout(500)
    page_errors(page, request)
    expect(page.locator(".s4-snackbar").last.get_by_role("button", name="Undo")).to_be_visible()


def test_payments_shows_the_invoice_just_recorded(page, ready, request, scratch):
    go(page, "payments")  # looked at once before, while nothing was recorded
    expect(page.locator(".s4-view[data-view=payments]")).to_contain_text("No Payments Waiting")
    open_record_page(page)
    confirm_recorded(page)
    page_errors(page, request)
    go(page, "payments")
    shot(page, scratch, "payments-after-record")
    expect(page.locator("#pay-table tbody tr", has_text="MU-1001")).to_be_visible(timeout=3000)


def pay(page):
    go(page, "payments")
    row = page.locator("#pay-table tbody tr", has_text="MU-1001")
    row.locator("label.s4-checkbox").click()
    page.locator("[data-pay-open]").click()
    expect(page.locator("#pay-by")).to_have_value("Pat Example")
    expect(page.locator("#pay-date")).to_have_value("11/30/2026")
    page.fill("#pay-num", SAP_PAY)
    expect(page.locator("[data-pay-confirm]")).to_be_enabled()
    page.locator("[data-pay-confirm]").click()
    expect(page.locator(".s4-snackbar").last).to_contain_text("paid")


def test_mark_paid_moves_the_pdf_to_paid_invoices(page, api, recorded, folder, request, scratch):
    assert (folder / "Recorded Invoices" / NAME).is_file()
    pay(page)
    paid = folder / "Paid Invoices" / NAME
    assert paid.is_file() and not (folder / "Recorded Invoices" / NAME).exists()
    assert SAP_PAY in text_of(paid) and SAP_DOC in text_of(paid)
    inv = api.invoice(recorded)["invoice"]
    assert (inv["status"], inv["sap_payment"], inv["paid_by"]) == ("Paid", SAP_PAY, "Pat Example")
    shot(page, scratch, "paid")
    page_errors(page, request)


def test_the_payments_list_updates_after_paying(page, recorded, request, scratch):
    pay(page)
    page.wait_for_timeout(800)
    errors = page_errors(page, request)
    expect(page.locator("#pay-states")).to_have_attribute("data-state", "empty")
    expect(page.locator("[data-pay-count]")).to_have_text("")
    assert errors == []


def test_the_invoices_list_says_paid_after_paying(page, recorded, request):
    go(page, "invoices")
    expect(page.locator("#inv-table tbody tr", has_text="MU-1001")).to_contain_text("Recorded")
    pay(page)
    page_errors(page, request)
    go(page, "invoices")
    expect(page.locator("#inv-table tbody tr", has_text="MU-1001")).to_contain_text(
        "Paid", timeout=3000)


def test_record_in_sap_lists_an_invoice_made_ready_since(page, api, folder, request):
    inv = added_by_api(api, folder)  # Pending
    reload(page)
    go(page, "record")  # looked at once: nothing Ready yet
    expect(page.locator(".s4-view[data-view=record] [data-page-open]")).to_have_count(0)
    go(page, "invoices")
    page.locator("#inv-table tbody tr", has_text="MU-1001").click(button="right")
    page.locator("#inv-row-menu .s4-menu-item", has_text="Mark Ready to Record…").click()
    page.locator("[data-status-go]").click()
    expect(page.locator(".s4-snackbar").last).to_contain_text("Marked Ready to Record")
    assert api.invoice(inv)["invoice"]["status"] == "Ready to Record"
    go(page, "record")
    page_errors(page, request)
    expect(page.locator(".s4-view[data-view=record] [data-page-open]", has_text="MU-1001")
           ).to_be_visible(timeout=3000)


def test_a_copied_box_stays_readable(page, ready):
    from .test_flow_inbox import CONTRAST

    open_record_page(page)
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    page.locator(".s4-subpage[data-page=record-invoice] .ap-copy").first.click()
    page.wait_for_timeout(300)
    ratio = page.evaluate(CONTRAST, ".ap-copy[data-copied] .ap-copy-label")
    assert ratio >= 3, ratio


EMIT = "AP.emit('record-changed', { source: 'test' })"


def test_a_change_made_behind_the_screens_shows_without_a_reload(page, api, ready):
    go(page, "payments")
    expect(page.locator(".s4-view[data-view=payments]")).to_contain_text("No Payments Waiting")
    go(page, "invoices")
    row = page.locator("#inv-table tbody tr", has_text="MU-1001")
    expect(row).to_contain_text("Ready to Record")
    # watch the Invoices list for the grey skeleton while it reloads in front of the person
    page.evaluate("""() => {
        window.__skeleton = false;
        const s = document.getElementById('inv-states');
        new MutationObserver(() => { if (s.dataset.state === 'loading') window.__skeleton = true; })
            .observe(s, { attributes: true, attributeFilter: ['data-state'] });
    }""")
    assert "error" not in api.record_confirm(ready, SAP_DOC, "Pat Example", "2026-11-30")
    page.evaluate(EMIT)
    page.evaluate(EMIT)  # several events in one tick are one reload
    expect(row).to_contain_text("Recorded", timeout=3000)  # visible: reloaded in place
    assert page.evaluate("window.__skeleton") is False
    go(page, "payments")  # hidden when it changed: reloaded when shown
    expect(page.locator("#pay-table tbody tr", has_text="MU-1001")).to_be_visible(timeout=3000)


def test_the_status_bar_count_follows_the_record(page, api, folder):
    added_by_api(api, folder)
    page.evaluate(EMIT)
    expect(page.locator("#sb-db-text")).to_contain_text("1 Invoice", timeout=3000)
