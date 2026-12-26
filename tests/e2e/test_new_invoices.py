"""New Invoices: from an email in the folder to a PDF in Pending and a row for the tracker."""

from __future__ import annotations

import re
import shutil
import time
from pathlib import Path

import pytest
from playwright.sync_api import expect

from tests.msg_file import File, Mail
from tests.services.paper import pdf

from .test_smoke import ready

pytestmark = pytest.mark.e2e

COPIED = """() => { window.copied = [];
    S4.copy.write = t => { copied.push(t); return Promise.resolve(true); }; }"""


def row(page, text):
    return page.locator("#new-list [role=option]", has_text=text).first


def field(page, name):
    return page.locator(f"#new-{name}")


def under(page, name):
    return page.locator(f'[data-field="{name}"] .am-new-under')


def told(page):
    return page.locator("#new-told")


def pending(home: Path, name: str) -> list[Path]:
    return list(home.parent.parent.glob(f"*/Accounts Payable/*Not Recorded*/{name}"))


@pytest.fixture
def emails(tmp_path, home) -> Path:
    return tmp_path / "world" / "Invoice Emails"


@pytest.fixture
def new(app, page, emails):
    """The screen, with the email folder chosen on it and everything read."""
    ready(app, page)
    page.wait_for_function("!AP.store.refreshing", timeout=60_000)
    page.keyboard.press("Control+2")
    expect(page.locator("#new-finished h2")).to_have_text("Choose the Email Folder")
    app.window.dialog_answer = [str(emails)]
    page.locator("#new-finished [data-choose-emails]").click()
    expect(page.locator("#count-new")).to_have_text("9", timeout=30_000)
    page.evaluate(COPIED)
    page.wait_for_timeout(1000)
    return page


def pick(page, text):
    row(page, text).click()
    page.wait_for_timeout(1100)  # past the guard against a double click


def test_save_opens_the_next_one_and_undo_brings_it_back(new, home, emails):
    page, before = new, {p.name: p.read_bytes() for p in emails.iterdir()}
    pick(page, "HF-30702")
    expect(page.locator(".am-new-name")).to_contain_text("Halden Fiber Inv. HF-30702")
    name = page.locator(".am-new-name").inner_text()
    assert not pending(home, name)
    page.keyboard.press("Enter")
    expect(row(page, "10-2026")).to_have_attribute("aria-selected", "true")
    page.keyboard.press("Enter")  # at once: meant for the one that left
    page.wait_for_timeout(300)
    assert len(pending(home, name)) == 1 and "1320" in str(pending(home, name)[0])
    expect(page.locator("#count-new")).to_have_text("8")
    expect(page.locator("#bar-note")).to_have_text("8 to save, 1 to enter in the tracker")
    page.locator(".s4-snackbar button", has_text="Undo").click()
    expect(page.locator("#count-new")).to_have_text("9")
    expect(row(page, "HF-30702")).to_have_attribute("aria-selected", "true")
    assert not pending(home, name)
    assert {p.name: p.read_bytes() for p in emails.iterdir()} == before


def test_undo_on_the_saved_one_and_from_history(new, home):
    page = new
    for way in ("item", "history"):
        pick(page, "HF-30702")
        page.locator("#new-save").click()
        expect(page.locator("#count-new")).to_have_text("8")
        if way == "item":
            pick(page, "HF-30702")
            page.locator("#new-work button", has_text="Undo Save").click()
        else:
            page.evaluate("AP.go('history')")
            page.locator("#history").get_by_role("button", name="Undo Save").first.click()
            page.evaluate("AP.go('new')")
        expect(page.locator("#count-new")).to_have_text("9")
        assert not pending(home, "*HF-30702*")


def test_copy_row_and_copy_all_rows(new):
    page = new
    for number in ("HF-30702", "10-2026"):
        pick(page, number)
        page.locator("#new-save").click()
        expect(page.locator(f'#new-list li:has-text("Enter in Tracker") ~ li:has-text("{number}")')
               ).to_have_count(1)
    pick(page, "HF-30702")
    page.keyboard.press("Enter")
    page.wait_for_function("copied.length === 1")
    cells = page.evaluate("copied[0]").split("\t")
    assert len(cells) == 29 and cells[4] == "HF-30702" and cells[10] == "4599.00"
    expect(told(page)).to_contain_text("first empty row")
    pick(page, "10-2026")
    expect(page.locator("#new-work")).to_contain_text("Excel would change this invoice number")
    copy = page.locator("#new-work .s4-copy")
    assert copy.get_attribute("data-copy-value") == "'10-2026"
    page.locator("#new-copy-all").click()
    page.wait_for_function("copied.length === 2")
    lines = page.evaluate("copied[1]").split("\r\n")
    assert [line.split("\t")[4] for line in lines] == ["HF-30702", ""]


def test_two_possible_dates_are_offered_and_marked_on_the_page(new):
    page = new
    pick(page, "CT-61877")
    expect(field(page, "invoice_date")).to_have_value("")
    offered = page.locator("[data-new-option=invoice_date]")
    expect(offered).to_have_count(2)
    page.locator("#new-save").click()
    expect(told(page)).to_contain_text("invoice date")
    offered.first.focus()
    expect(page.locator(".am-viewer-spot")).to_be_visible()
    offered.first.click()
    expect(field(page, "invoice_date")).to_have_value(re.compile(r"\d\d/\d\d/\d{4}"))
    expect(under(page, "invoice_date")).to_contain_text("Edited")
    under(page, "invoice_date").get_by_role("button", name="Restore").click()
    expect(field(page, "invoice_date")).to_have_value("")
    expect(offered).to_have_count(2)


def test_a_scan_typed_and_saved_from_the_keyboard(new, home):
    page = new
    pick(page, "Cinder Valley Water")
    for name, text in (("number", "CVW-5602"), ("invoice_date", "12/1/2026"),
                       ("amount", "$1,212.35")):
        field(page, name).focus()
        page.keyboard.type(text)
    field(page, "company").evaluate(
        "e => { e.value = [...e.options].find(o => o.value.startsWith('1391')).value;"
        " e.dispatchEvent(new Event('change', {bubbles: true})); }")
    field(page, "currency").evaluate(
        "e => { e.value = 'USD'; e.dispatchEvent(new Event('change', {bubbles: true})); }")
    field(page, "description").focus()
    page.keyboard.type("Cooler bottles")
    page.keyboard.press("Control+Enter")  # what was just typed counts
    # saved, or the reason it was not: a failure shows which
    page.wait_for_function("""() => AP.$('count-new').textContent === '8'
        || (AP.$('new-told') || {}).textContent""", timeout=20_000)
    said = page.locator("#new-told")
    assert (said.inner_text() if said.count() else "") == ""
    expect(page.locator("#count-new")).to_have_text("8")
    assert len(pending(home, "Cinder Valley Water Inv. CVW-5602 12-1-2026 $1,212.35.pdf")) == 1
    pick(page, "CVW-5602")
    expect(page.locator("#new-work .s4-dl")).to_contain_text("Cooler bottles")


def test_a_wrong_amount_is_said_and_stops_the_save(new, home):
    page = new
    pick(page, "HF-30702")
    field(page, "amount").fill("12,34")
    page.locator("#new-save").click()
    expect(page.locator('[data-field="amount"] [data-error]')).to_be_visible()
    expect(told(page)).to_have_text("Correct the amount first.")
    assert not pending(home, "*HF-30702*")
    field(page, "amount").press("Escape")
    expect(field(page, "amount")).to_have_value("4,599.00")
    expect(page.locator('[data-field="amount"] [data-error]')).to_have_count(0)


def test_typing_and_the_open_item_stay_through_a_refresh_and_new_emails(new, emails):
    page = new
    pick(page, "QM-0931")
    field(page, "description").fill("")
    field(page, "description").press_sequentially("Half a sen")
    time.sleep(0.01)
    shutil.copy(emails / "Quill & Marrow LLP, Retainer and extra hours.msg", emails / "copy.msg")
    (emails / "late.msg").write_bytes(Mail(
        subject="Late", sender="Gull Bay Cleaning", attached=[File("late.pdf", pdf(
            "Gull Bay Cleaning INVOICE\nInvoice Number: GB-9917\nInvoice Date: December 1, 2026\n"
            "Total Due USD 90.00"))]).bytes())
    page.evaluate("AP.store.refresh()")
    expect(row(page, "GB-9917")).to_be_visible(timeout=60_000)
    expect(row(page, "QM-0931")).to_have_attribute("aria-selected", "true")
    expect(page.locator("#new-head")).to_contain_text("1 other email")
    expect(field(page, "description")).to_be_focused()
    page.keyboard.type("tence")
    page.keyboard.press("Enter")
    expect(under(page, "description")).to_contain_text("Edited")
    page.reload()
    page.wait_for_function("AP.store.phase === 'ready'")
    page.evaluate("AP.go('new')")
    row(page, "QM-0931").click()
    expect(field(page, "description")).to_have_value("Half a sentence")


def test_vendor_po_and_requestor_from_the_lists(new):
    page = new
    pick(page, "Cinder Valley Water")
    field(page, "vendor").press("Alt+ArrowDown")
    page.locator("#picker-find").fill("tessera")
    page.keyboard.press("Enter")
    expect(field(page, "vendor")).to_have_value("Tessera Print")
    expect(field(page, "vendor_id")).to_have_value("900104")
    page.locator("[data-new-pick=prpo]").click()
    page.locator("#picker-list [role=option]", has_text="N/A").click()
    expect(field(page, "prpo")).to_have_value("N/A")
    page.locator("[data-new-pick=requestor]").click()
    page.locator("#picker-find").fill("voss")
    page.keyboard.press("Enter")
    expect(field(page, "requestor")).to_have_value("Elena Voss")
    field(page, "vendor").fill("Somebody New")  # anything else can be typed
    field(page, "vendor").press("Tab")
    expect(row(page, "Somebody New")).to_be_visible()
    expect(field(page, "vendor_id")).to_have_value("")


def test_not_an_invoice_and_put_back(new):
    page = new
    pick(page, "HF-30702")
    page.keyboard.press("x")
    expect(page.locator("#count-new")).to_have_text("8")
    expect(row(page, "HF-30702")).to_have_count(0)
    page.locator("[data-new-fold=not]").click()
    row(page, "HF-30702").click()
    page.locator("#new-back").click()
    expect(page.locator("#count-new")).to_have_text("9")
    expect(row(page, "HF-30702")).to_have_attribute("aria-selected", "true")
    row(page, "Open items").click()
    expect(page.locator("#new-work")).to_contain_text("spreadsheet")


def test_in_the_tracker_already(new):
    page = new
    expect(row(page, "PS-3318")).to_have_count(0)
    page.locator("[data-new-fold=tracked]").click()
    expect(row(page, "PS-3318")).to_have_attribute("aria-selected", "true")
    row(page, "TP-9021").click()
    page.locator("#new-marks [data-page-open=invoice]").click()
    expect(page.locator('.s4-subpage[data-page="invoice"]')).to_contain_text("TP-9021")


def test_the_choice_of_folder_is_in_settings(new, app, tmp_path):
    page, empty = new, tmp_path / "Empty"
    empty.mkdir()
    page.evaluate("AP.settings.show('folder')")
    pane = page.locator('#settings [aria-label="Email Folder"]')
    expect(pane).to_contain_text("Invoice Emails")
    app.window.dialog_answer = [str(empty)]
    pane.get_by_role("button", name="Choose Folder").click()
    expect(pane).to_contain_text("Empty")
    page.evaluate("AP.go('new')")
    expect(page.locator("#new-finished h2")).to_have_text("No New Invoices")
    assert not list(empty.iterdir())


def test_hostile_text_stays_text(new, emails):
    page, bad = new, "<img src=x onerror=window.hacked=1>"
    (emails / "bad.msg").write_bytes(Mail(
        subject=bad, sender=bad, attached=[
            File(bad.replace("<", "").replace(">", "") + ".pdf", pdf(
                f"INVOICE\nInvoice Number: X9-77\nInvoice Date: December 1, 2026\n{bad}\n"
                "Total Due USD 90.00"))]).bytes())
    page.evaluate("AP.store.refresh()")
    row(page, "X9-77").click(timeout=60_000)
    expect(page.locator("#new-head")).to_contain_text(bad)
    for name in ("vendor", "description", "requestor"):
        field(page, name).fill(bad + '"')
        field(page, name).press("Enter")
        expect(under(page, name)).to_contain_text("Edited")
    page.wait_for_timeout(500)
    assert page.evaluate("window.hacked") is None
    assert page.locator('#new-split img, #new-split [onerror]').count() == 0
