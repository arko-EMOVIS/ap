"""GST and QST missing in the tracker, as a person sees it. Its copy here loses a few of them."""

from __future__ import annotations

import openpyxl
import pytest

pytest.importorskip("playwright")

from playwright.sync_api import expect  # noqa: E402

from .test_smoke import ready  # noqa: E402

pytestmark = pytest.mark.e2e


@pytest.fixture
def blanked(home):
    """TP-9140 and FT-2208 are open; the newest recorded one of 1320 is only listed."""
    path = next(home.glob("* Accounts Payable.xlsx"))
    wb = openpyxl.load_workbook(path)
    ws = wb["AP Invoices"]
    head = next(r for r in ws.iter_rows() if any(c.value == "Invoice #" for c in r))
    at = {c.value: c.column for c in head if c.value}
    rows = [r[0].row for r in ws.iter_rows(min_row=head[0].row + 1)]
    recorded = [n for n in rows if ws.cell(n, at["QST"]).value
                and ws.cell(n, at["Date Recorded"]).value]  # fmt: skip
    last = max(recorded, key=lambda n: ws.cell(n, at["Invoice Date"]).value)
    for n in rows:
        if n == last or ws.cell(n, at["Invoice #"]).value in ("TP-9140", "FT-2208"):
            ws.cell(n, at["GST"]).value = ws.cell(n, at["QST"]).value = None
    wb.save(path)
    return str(ws.cell(last, at["Invoice #"]).value)


@pytest.fixture
def page_(blanked, app, page):
    ready(app, page)
    page.wait_for_function(
        "!AP.store.refreshing && !AP.store.taxes && AP.store.snap.tax.recorded.length",
        timeout=40_000)
    page.evaluate("""() => { window.went = []; AP.api.go_to_cell = async (id, field) => {
        window.went.push(field); return { cell: 'Q9', hidden: false }; }; }""")
    page.recorded = blanked
    return page


def test_today_shows_the_amounts_and_copies_them(page_):
    page = page_
    expect(page.locator("#today-list")).to_contain_text("GST and QST Missing")
    page.locator("#today-list [role=option]", has_text="TP-9140").filter(
        has_text="GST and QST").click()
    work = page.locator("#today-work")
    expect(work).to_contain_text("The PDF shows GST of CAD$200.00 and QST of CAD$399.00.")
    values = "all => all.map(b => b.dataset.copyValue)"
    assert work.locator("[data-line] .s4-copy").evaluate_all(values) == ["200.00", "399.00"]
    expect(work).to_contain_text("What the PDF Shows")
    expect(work.locator("#today-no-tax")).to_have_count(0)  # the PDF proves that there is tax
    expect(work.locator("#today-update")).to_have_count(0)  # Update Cell enters no tax amounts
    page.wait_for_timeout(500)
    page.keyboard.press("Enter")
    page.wait_for_function("window.went.join() === 'GST'")
    page.wait_for_timeout(600)
    page.keyboard.press("Enter")
    page.wait_for_function("window.went.join() === 'GST,QST'")
    page.keyboard.press("d")
    expect(page.locator("#today-foot")).to_contain_text("GST 200.00, QST 399.00")
    page.locator(".s4-snackbar button", has_text="Undo").last.click()
    page.wait_for_function("AP.store.pending().filter(c => c.field === 'GST').length === 2")


def test_record_in_sap_warns_first(page_):
    page = page_
    page.evaluate("AP.go('record')")
    page.locator("#record-list [role=option]", has_text="FT-2208").click()
    warning = page.locator("#record-work .am-rec-warn", has_text="GST or QST is missing")
    expect(warning).to_contain_text("GST of CAD$50.00 and QST of CAD$99.75")
    warning.get_by_role("button", name="Show").click()
    expect(page.locator("#today-list [aria-selected=true]")).to_contain_text("FT-2208")


def test_a_recorded_one_is_folded_in_file_issues_and_a_vendor_can_be_left_out(page_):
    page = page_
    page.evaluate("AP.go('files')")
    page.get_by_role("button", name="1 Recorded Without GST or QST").click()
    page.locator("#files-taxes-list button", has_text=page.recorded).click()
    pane = page.locator("#invoice-work section[aria-label='GST and QST']")
    expect(pane).to_contain_text("on the PDF")
    pane.get_by_role("button", name="No GST or QST for This Vendor").click()
    expect(pane).to_have_count(0)
    assert page.evaluate("AP.store.untaxed().length") == 0
    page.locator(".s4-snackbar button", has_text="Undo").last.click()
    expect(pane).to_have_count(1)
