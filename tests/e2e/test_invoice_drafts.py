"""The Invoice List Drafts (ui/app/views/invoices_drafts.js): a click selects a row and a panel
beside the list shows it (never the invoice page); the arrow keys move the selection; the PDF loads
in the panel; Enter opens the invoice page. Everything made up, in the test's own tmp_path."""

from __future__ import annotations

import re

import pytest
from playwright.sync_api import expect

from .flow import FORM, HTML, PO, VENDOR_ID, msg, pdf, set_up_demo_folder

VENDORS = ["Made Up Supplies", "Birch Tooling Co", "Lakeside Hosting", "Northwind Freight",
           "Orchard Office Goods"]
DRAFTS = {
    "a": ("inv-draft-a", "#dr-a-table tbody tr[data-n]"),
    "b": ("inv-draft-b", "#dr-b-table tbody tr[data-n]"),
    "c": ("inv-draft-c", ".ap-dr-list .s4-list-item"),
}
# a canvas of the viewer in this draft's section has been drawn (dark pixels in it)
DRAWN = """(sel) => {
  const c = document.querySelector(sel + ' .ap-viewer-page canvas');
  if (!c || !c.width || !c.offsetWidth) return false;
  const d = c.getContext('2d').getImageData(0, 0, c.width, Math.min(c.height, 300)).data;
  for (let i = 0; i < d.length; i += 4) if (d[i] < 128) return true;
  return false;
}"""


def _add_several(api, folder, n: int = 5) -> list[dict]:
    """``n`` invoices from different vendors, each with its PDF, added through the bridge."""
    made = []
    for i in range(n):
        no = f"DR-{1001 + i}"
        vendor = VENDORS[i % len(VENDORS)]
        name = f"Invoice {no}.msg"
        (folder / "Inbox" / name).write_bytes(msg(
            f"Invoice {no}", [(f"{no}.pdf", pdf(no, f"{(i + 1) * 310}.00", PO, vendor))],
            html=HTML))
        f = next(x for x in api.inbox_files()["files"] if x["name"] == name)
        assert "error" not in api.inbox_email_flag(f["id"], 0, "invoice")
        form = dict(FORM, vendor_name=vendor, vendor_id=VENDOR_ID, invoice_number=no,
                    amount=f"{(i + 1) * 310}.00", description=f"Order {i + 1}")
        r = api.inbox_email_add(f["id"], 0, form)
        assert "error" not in r, r
        made.append({"id": r["invoice_id"], "no": no, "vendor": vendor})
    return made


@pytest.fixture
def invoices(page, harness, demo_dir, api):
    set_up_demo_folder(page, harness, demo_dir)
    made = _add_several(api, demo_dir)
    page.reload()
    page.wait_for_function("window.AP && AP.backend === 'pywebview' && AP.mode === 'folder'")
    return made


def _open(page, key: str):
    """The draft by its address, as a screenshot would: the sidebar shows it too."""
    view, rows = DRAFTS[key]
    page.evaluate(f"location.hash = '#{view}'")
    page.reload()
    page.wait_for_function("window.AP && AP.backend === 'pywebview' && AP.mode === 'folder'")
    section = page.locator(f'.s4-view[data-view="{view}"]')
    expect(section).to_be_visible()
    expect(page.locator(rows).first).to_be_visible(timeout=10000)
    return section, rows


def _vendor(section):
    return section.locator(".ap-dr-vendor")


@pytest.mark.parametrize("key", ["a", "b", "c"])
def test_rows_load_and_the_first_is_selected(page, invoices, key):
    section, rows = _open(page, key)
    assert page.locator(rows).count() == len(invoices)
    expect(_vendor(section)).to_be_visible()
    assert _vendor(section).inner_text() in VENDORS
    expect(section.get_by_text("Open Invoice")).to_be_visible()


@pytest.mark.parametrize("key", ["a", "b", "c"])
def test_a_click_selects_and_never_opens_the_page(page, invoices, key):
    section, rows = _open(page, key)
    first = _vendor(section).inner_text()
    row = page.locator(rows).nth(1)
    wanted = row.inner_text()
    row.click()
    page.wait_for_timeout(300)
    expect(section).to_be_visible()
    expect(page.locator('.s4-subpage[data-page="invoice"]')).to_be_hidden()
    shown = _vendor(section).inner_text()
    assert shown in wanted
    assert key == "c" or shown != first or len({r["vendor"] for r in invoices}) == 1
    # the plain invoice number: no link in the row
    if key != "c":
        assert page.locator(f"{rows} [data-page-open]").count() == 0


@pytest.mark.parametrize("key", ["a", "b", "c"])
def test_arrow_keys_move_the_selection_and_the_panel(page, invoices, key):
    section, rows = _open(page, key)
    page.locator(rows).first.click()
    page.keyboard.press("ArrowDown")
    page.wait_for_timeout(300)
    second = page.locator(rows).nth(1)
    expect(_vendor(section)).to_have_text(
        next(v for v in VENDORS if v in second.inner_text()))
    expect(page.locator('.s4-subpage[data-page="invoice"]')).to_be_hidden()


@pytest.mark.parametrize("key", ["a", "b", "c"])
def test_the_pdf_loads_in_the_panel(page, invoices, key):
    section, rows = _open(page, key)
    view = DRAFTS[key][0]
    if key == "a":
        section.get_by_role("tab", name="PDF").click()
    page.wait_for_function(DRAWN, arg=f'.s4-view[data-view="{view}"]', timeout=15000)
    # another row: its PDF replaces it, and the tab stays
    page.locator(rows).nth(2).click()
    page.wait_for_timeout(600)
    page.wait_for_function(DRAWN, arg=f'.s4-view[data-view="{view}"]', timeout=15000)
    if key == "a":
        expect(section.get_by_role("tab", name="PDF")).to_have_attribute("aria-selected", "true")


def test_draft_a_shows_the_history_and_a_next_step(page, invoices):
    section, _ = _open(page, "a")
    expect(section.locator("[data-dr-details]")).to_contain_text("Next Step")
    section.get_by_role("tab", name="History").click()
    expect(section.locator("[data-dr-history]")).to_contain_text("Invoice Added")


@pytest.mark.parametrize("key", ["a", "b", "c"])
def test_enter_opens_the_invoice_page(page, invoices, key):
    section, rows = _open(page, key)
    row = page.locator(rows).nth(1)
    row.click()
    row.focus()
    page.keyboard.press("Enter")
    invoice_page = page.locator('.s4-subpage[data-page="invoice"]')
    expect(invoice_page).to_be_visible(timeout=5000)
    # the page fills in once Python answers: wait for an invoice number, do not read it at once
    any_number = re.compile("|".join(re.escape(r["no"]) for r in invoices))
    expect(invoice_page).to_contain_text(any_number, timeout=10000)


@pytest.mark.parametrize("key", ["a", "c"])
def test_open_invoice_button_opens_the_page(page, invoices, key):
    section, _ = _open(page, key)
    section.get_by_role("button", name="Open Invoice").click()
    expect(page.locator('.s4-subpage[data-page="invoice"]')).to_be_visible(timeout=5000)


@pytest.mark.parametrize("key", ["a", "b", "c"])
def test_a_click_on_a_copy_box_copies_the_detail(page, invoices, key):
    section, _ = _open(page, key)
    box = section.locator('.ap-copy[data-copy-key="inv-no"]')
    expect(box).to_be_visible()
    number = box.get_attribute("data-copy")
    assert number in {r["no"] for r in invoices}
    # the same formats as Record in SAP: MM/DD/YYYY, and 1,234.56 with no currency sign
    assert section.locator('.ap-copy[data-copy-key="inv-date"]').get_attribute(
        "data-copy") == "11/20/2026"
    assert section.locator('.ap-copy[data-copy-key="amount"]').get_attribute(
        "data-copy") in {"310.00", "620.00", "930.00", "1,240.00", "1,550.00"}
    box.locator("[data-copy-go]").click()
    expect(page.locator(".s4-snackbar").last).to_contain_text("Copied Invoice No.")
    expect(box).to_have_attribute("data-copied", "")


def test_the_view_menu_shows_and_hides_the_drafts(page, invoices):
    from .flow import menu

    nav = page.locator("#rail a.s4-nav-item[data-draft]")
    expect(nav.first).to_be_hidden()
    menu(page, "View", "Show Invoice List Drafts")
    expect(nav).to_have_count(3)
    expect(nav.first).to_be_visible()
    assert page.evaluate("localStorage.getItem('ap-invoice-drafts')") == "1"
    menu(page, "View", "Show Invoice List Drafts")
    expect(nav.first).to_be_hidden()
