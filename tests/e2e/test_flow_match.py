"""Step 3 of the demo: today's made-up SAP exports loaded on SAP Data, then the PO and its GR
picked in Match, from the Inbox (Match Now) and from the invoice page: Ready to Record."""

from __future__ import annotations

from playwright.sync_api import expect

from .conftest import TODAY
from .flow import (
    EMAILS,
    PO,
    PO2,
    VENDOR_ID,
    add_invoice,
    added_by_api,
    drop_emails,
    fill_invoice,
    flag,
    go,
    msg,
    open_email,
    open_tab,
    pdf,
    reload,
    shot,
    write_exports,
)

MU1001 = EMAILS["Invoice MU-1001.msg"]


def exports(folder):
    return write_exports(folder / "AP App" / "SAP Exports", TODAY)


def load_on_sap_data(page):
    go(page, "sapdata")
    page.locator('.s4-view[data-view=sapdata] [data-cmd="exports.load"]').click()
    expect(page.locator(".s4-snackbar").last).to_contain_text("Loaded.")


def status_of(api, inv_id):
    return api.invoice(inv_id)["invoice"]["status"]


def use_this_match(page, root):
    """Tick the PO's goods receipt, then Use This Match (the PO line is ticked with it)."""
    root.locator(f'[data-mp-rec^="{PO}|"]').first.check(force=True)
    expect(root.locator("[data-mp-check]")).to_contain_text("Covers")
    root.locator("[data-mp-use]").click()


def test_load_todays_exports_on_sap_data(page, folder, scratch):
    exports(folder)
    load_on_sap_data(page)
    table = page.locator(".s4-view[data-view=sapdata] .ap-sd-table")
    for kind in ("Purchase Order List", "Material Documents", "Requisition to Procurement"):
        expect(table.locator("tr", has_text=kind)).to_contain_text("Loaded")
        expect(table.locator("tr", has_text=kind)).to_contain_text("Today")
    expect(page.locator(".s4-statusbar")).to_contain_text("SAP Exports: 11/30/2026")
    shot(page, scratch, "sapdata-loaded")


def _add_from_the_inbox(page, folder):
    drop_emails(folder / "Inbox")
    open_email(page, MU1001)
    open_tab(page, "MU-1001.pdf")
    flag(page, 0, "invoice")
    fill_invoice(page)
    add_invoice(page)


def test_match_now_from_the_inbox_makes_it_ready(page, api, folder, scratch):
    exports(folder)
    load_on_sap_data(page)
    _add_from_the_inbox(page, folder)
    box = page.locator("[data-in-match]")
    box.locator("[data-mp-open]").click()
    expect(box.locator("[data-mp-check]")).to_be_visible()
    shot(page, scratch, "match-now-inbox")
    expect(box.locator("[data-mp-check]")).not_to_contain_text("another supplier")
    # no SAP vendor ID on the invoice: Match says so and offers the PO's vendor; a person accepts it
    expect(box.locator("[data-mp-vendor]")).to_contain_text("Vendor ID missing")
    expect(box.locator("[data-mp-vendor]")).to_contain_text(VENDOR_ID)
    expect(box.locator("[data-mp-check]")).to_contain_text("Vendor ID missing")
    box.locator("[data-mp-vendor-use]").click()
    expect(page.locator(".s4-snackbar").last).to_contain_text("Vendor ID set to " + VENDOR_ID)
    expect(box.locator("[data-mp-vendor]")).to_have_count(0)
    shot(page, scratch, "match-now-inbox-vendor-set")
    use_this_match(page, box)
    expect(page.locator(".s4-snackbar").last).to_contain_text("Ready to Record")


def test_match_now_from_the_inbox_with_a_known_vendor(page, api, folder, scratch):
    """The same, once the vendor and its SAP ID are in the record (an earlier invoice): the PDF's
    vendor is suggested with its ID and Match Now makes the new one Ready to Record."""
    exports(folder)
    # MU-1001 added earlier on the other PO, with vendor ID 100777 (via the bridge)
    added_by_api(api, folder, po_numbers=[PO2])
    reload(page)
    load_on_sap_data(page)
    # a second invoice from the same vendor arrives
    (folder / "Inbox" / "Second.msg").write_bytes(
        msg("Invoice MU-1002", [("MU-1002.pdf", pdf("MU-1002", "1000.00"))]))
    open_email(page, "Invoice MU-1002")
    open_tab(page, "MU-1002.pdf")
    flag(page, 0, "invoice")
    expect(page.locator("[data-in-field=vendor_name]")).to_contain_text("SAP vendor ID 100777")
    page.select_option("#in-company", "1391")
    add_invoice(page)
    box = page.locator("[data-in-match]")
    box.locator("[data-mp-open]").click()
    expect(box.locator("[data-mp-check]")).to_be_visible()
    shot(page, scratch, "match-now-known-vendor")
    use_this_match(page, box)
    expect(page.locator(".s4-snackbar").last).to_contain_text(
        "Ready to Record: the picked GR covers it.")
    inv = max(r["id"] for r in api.invoices()["invoices"])
    assert status_of(api, inv) == "Ready to Record"


def _open_invoice_page(page, label="MU-1001"):
    go(page, "invoices")
    page.locator("#inv-table tbody tr", has_text=label).locator("[data-page-open]").click()
    expect(page.locator(".s4-subpage[data-page=invoice]")).to_be_visible()
    expect(page.locator("[data-inv-details]")).to_contain_text("Vendor ID")


def test_match_from_the_invoice_page_shows_only_the_match_page(page, api, folder, scratch):
    exports(folder)
    added_by_api(api, folder)
    reload(page)
    load_on_sap_data(page)
    _open_invoice_page(page)
    page.locator('.s4-subpage[data-page=invoice] [data-cmd="invoice.match"]').click()
    expect(page.locator(".s4-subpage[data-page=match]")).to_be_visible()
    page.wait_for_timeout(1000)
    shot(page, scratch, "match-from-invoice-page")
    expect(page.locator(".s4-subpage[data-page=invoice]")).to_be_hidden()
    assert page.evaluate("location.hash").startswith("#invoices/match/")
    assert page.locator(".s4-subpage:not([hidden])").count() == 1
    # Back returns to the invoice page it came from
    page.locator(".s4-app-bar-back").click()
    expect(page.locator(".s4-subpage[data-page=invoice]")).to_be_visible()
    expect(page.locator(".s4-subpage[data-page=match]")).to_be_hidden()


def test_match_from_the_invoice_page_makes_it_ready(page, api, folder, scratch):
    """The demo's way through today: type the vendor's SAP ID on the invoice page (the Inbox has
    no way to), then Match → Use This Match."""
    exports(folder)
    inv = added_by_api(api, folder, vendor_id="")  # typed at intake: no SAP vendor ID
    reload(page)
    load_on_sap_data(page)
    _open_invoice_page(page)
    page.locator('[data-inv-details] .s4-inline-edit[data-field="vendor_id"]').click()
    page.keyboard.press("Control+A")
    page.keyboard.type(VENDOR_ID)
    page.keyboard.press("Enter")
    page.locator('.s4-subpage[data-page=invoice] [data-cmd="invoice.match"]').click()
    panel = page.locator(".s4-subpage[data-page=match] [data-m-panel]")
    expect(panel.locator("[data-mp-check]")).to_be_visible()
    use_this_match(page, panel)
    expect(page.locator(".s4-snackbar").last).to_contain_text(
        "Ready to Record: the picked GR covers it.")
    assert status_of(api, inv) == "Ready to Record"
    expect(page.locator(".s4-subpage[data-page=match] [data-m-meta]")).to_contain_text(
        "Ready to Record")
    shot(page, scratch, "match-ready")


def test_the_invoice_page_shows_ready_and_the_vendor_after_match(page, api, folder, scratch):
    """A Pending invoice with no vendor ID: Use This Vendor, Use This Match, then Open Invoice
    goes back to the invoice page it came from, which shows Ready to Record and the vendor ID."""
    exports(folder)
    inv = added_by_api(api, folder, vendor_id="")
    reload(page)
    load_on_sap_data(page)
    assert status_of(api, inv) == "Pending"
    _open_invoice_page(page)
    page.locator('.s4-subpage[data-page=invoice] [data-cmd="invoice.match"]').click()
    panel = page.locator(".s4-subpage[data-page=match] [data-m-panel]")
    expect(panel.locator("[data-mp-check]")).to_be_visible()
    panel.locator("[data-mp-vendor-use]").click()
    expect(page.locator(".s4-snackbar").last).to_contain_text("Vendor ID set to " + VENDOR_ID)
    use_this_match(page, panel)
    expect(page.locator(".s4-snackbar").last).to_contain_text("Ready to Record")
    assert status_of(api, inv) == "Ready to Record"
    page.locator(".s4-subpage[data-page=match] [data-m-invoice]").click()  # Open Invoice
    page.wait_for_timeout(800)
    shot(page, scratch, "invoice-after-match")
    expect(page.locator(".s4-subpage[data-page=invoice]")).to_be_visible()
    expect(page.locator(".s4-subpage[data-page=match]")).to_be_hidden()
    expect(page.locator(".s4-subpage[data-page=invoice] [data-inv-meta]")).to_contain_text(
        "Ready to Record", timeout=2000)
    expect(page.locator(".s4-subpage[data-page=invoice] #f-vendor_id")).to_have_value(VENDOR_ID)


def test_a_page_is_never_stacked_twice(page, api, folder, scratch):
    """Match of invoice A, then the link to another invoice B, then B's Match: each page is in
    the stack once and Back lands on the register, not under a stale page."""
    exports(folder)
    added_by_api(api, folder)
    reload(page)
    load_on_sap_data(page)
    _open_invoice_page(page)
    page.locator('.s4-subpage[data-page=invoice] [data-cmd="invoice.match"]').click()
    expect(page.locator(".s4-subpage[data-page=match] [data-mp-check]")).to_be_visible()
    # another invoice's page opens fresh (one invoice page element cannot hold two)
    from datetime import date

    from ap.record import NewInvoice
    other = api._store.add_invoice(NewInvoice(
        date_received=date(2026, 11, 20), company="1391", vendor_name="Other Vendor",
        invoice_number="OT-1", currency="USD"), by="test")
    page.evaluate(f"AP.sapdata.openInvoice({other.id}, 'Other')")
    expect(page.locator(f'.s4-subpage[data-page=invoice][data-page-id="{other.id}"]')
           ).to_be_visible()
    expect(page.locator(".s4-subpage:not([hidden])")).to_have_count(1)
    assert page.evaluate("document.querySelector('.s4-app')._s4pages.stack.length") == 1
    page.locator(".s4-app-bar-back").click()
    page.wait_for_timeout(600)
    expect(page.locator('.s4-view[data-view="invoices"]')).to_be_visible()
    assert page.locator(".s4-subpage:not([hidden])").count() == 0
    assert page.evaluate("document.querySelector('.s4-app')._s4pages.stack.length") == 0
