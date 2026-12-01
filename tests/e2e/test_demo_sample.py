"""The demo as docs/DEMO.md tells it: a new demo folder filled with the sample data, the
Lakeside Hosting email, its invoice added with the Vendor ID suggested, Match from the Inbox,
Ready to Record. Everything made up (ap.app.demo.folder_sample)."""

from __future__ import annotations

from playwright.sync_api import expect

from .conftest import TODAY
from .flow import flag, go, open_email, set_up_demo_folder

SUBJECT = "Sample: Invoice SL-2026-1101 for November hosting"
PO = "4510900001"
VENDOR_ID = "100901"


def test_the_sample_story_reaches_ready_to_record(page, harness, demo_dir, api):
    assert TODAY  # the sample exports are dated the app's today
    set_up_demo_folder(page, harness, demo_dir, sample=True)
    assert len(list((demo_dir / "Inbox").glob("*.msg"))) == 5
    assert len(list((demo_dir / "AP App" / "SAP Exports").glob("*.xlsx"))) == 4

    go(page, "inbox")
    open_email(page, SUBJECT)
    page.locator("[data-in-tabs] [data-in-tab]", has_text=".pdf").first.click()
    flag(page, 0, "invoice")
    expect(page.locator("#in-vendor_id")).to_have_value(VENDOR_ID, timeout=5000)
    if not page.locator("#in-company").input_value():
        page.select_option("#in-company", "1391")
    page.fill("#in-requestor", "Pat Example")
    page.keyboard.press("Escape")
    page.locator("[data-in-add]").click()
    expect(page.locator(".s4-snackbar").last).to_contain_text("added")
    assert len(list((demo_dir / "Pending Invoices").glob("*.pdf"))) == 1

    box = page.locator("[data-in-match]")
    box.locator("[data-mp-open]").click()
    expect(box.locator("[data-mp-check]")).to_be_visible()
    expect(box.locator("[data-mp-vendor-use]")).to_have_count(0)  # the vendor ID is known
    box.locator(f'[data-mp-rec^="{PO}|"]').first.check(force=True)
    expect(box.locator("[data-mp-check]")).to_contain_text("Covers")
    box.locator("[data-mp-use]").click()
    expect(page.locator(".s4-snackbar").last).to_contain_text("Ready to Record")
    inv = max(api.invoices()["invoices"], key=lambda r: r["id"])
    assert api.invoice(inv["id"])["invoice"]["status"] == "Ready to Record"
