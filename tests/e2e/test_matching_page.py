"""Settings, Matching: a value is saved or refused at its field, a note is shown where its number
is and stops the suggestion, and both can be taken back."""

from __future__ import annotations

import json
import os

import pytest
from playwright.sync_api import expect

from ap.app.selftest import refresh_once

pytestmark = pytest.mark.e2e


def test_change_refuse_note_and_undo(app, page):
    snapshot = refresh_once(app.api)
    data = app.api._current().folders.data
    offered = next(c for c in snapshot["changes"] if c["field"] == "PR/PO" and c["to"].isdigit())
    po, invoice = offered["to"], offered["invoice_id"]

    def saved():
        return json.loads((data / "ap-settings.json").read_text(encoding="utf-8"))["settings"]

    def rest():
        page.wait_for_function("!AP.store.refreshing && !AP.store.again", timeout=60_000)

    page.goto(app.url)
    page.wait_for_function("window.AP && AP.store.phase === 'ready' && !AP.store.refreshing",
                           timeout=30_000)
    page.evaluate("AP.settings.show('matching')")
    field = page.get_by_label("Tolerance, %")
    expect(field).to_have_value("0.5")
    field.fill("50")
    field.press("Enter")
    expect(page.get_by_text("Enter a number from 0 to 5%, such as 0.5.")).to_be_visible()
    assert saved()["tolerance_percent"] == 0.5
    field.fill("1.50")
    field.press("Enter")
    expect(page.get_by_text("Enter a number from 0 to 5%")).to_have_count(0)
    expect(field).to_have_value("1.5")
    assert saved()["tolerance_percent"] == 1.5

    notes = page.locator('[data-list="note"]')
    notes.get_by_role("button", name="Add Note").click()
    notes.get_by_label("PO, PR or Vendor").fill("45")
    notes.get_by_label("Note", exact=True).fill("For <b>March</b> only")
    notes.get_by_role("button", name="Add", exact=True).click()
    expect(notes.get_by_text("Enter a PO or PR of 10 digits")).to_be_visible()
    notes.get_by_label("PO, PR or Vendor").fill(po)
    notes.get_by_role("button", name="Add", exact=True).click()
    expect(notes.locator("li")).to_contain_text(f"PO {po}")
    expect(notes.locator("li")).to_contain_text("For <b>March</b> only")  # as typed, not as HTML
    rest()
    left = app.api.snapshot()["snapshot"]["changes"]
    assert not [c for c in left if c["invoice_id"] == invoice and c["to"] == po]
    if shot := os.environ.get("AP_E2E_SHOT"):
        page.wait_for_timeout(6_000)
        page.screenshot(path=shot)
    page.evaluate("n => AP.open('order', n)", po)
    expect(page.locator("#order-work .am-noted")).to_have_text(f"PO {po} For <b>March</b> only")
    page.evaluate("AP.go('history')")
    row = page.locator("#history .am-hist-row", has_text=f"Added the note about PO {po}")
    row.get_by_role("button").click()
    expect(row).to_contain_text("Undone")
    assert saved()["notes"] == [] and saved()["tolerance_percent"] == 1.5
    # the match that follows brings the suggestion back
    page.wait_for_function(
        "([i, po]) => AP.store.snap.changes.some(c => c.invoice_id === i && c.to === po)",
        arg=[invoice, po], timeout=60_000)
    rest()
    page.evaluate("AP.settings.show('matching')")
    expect(notes).to_contain_text("No notes.")


def test_a_slow_answer_leaves_the_other_fields_alone(app, page):
    refresh_once(app.api)
    page.goto(app.url)
    page.wait_for_function("window.AP && AP.store.phase === 'ready' && !AP.store.refreshing",
                           timeout=30_000)
    page.evaluate("AP.settings.show('matching')")
    percent = page.get_by_label("Tolerance, %")
    cap, age = page.get_by_label("Tolerance Cap"), page.get_by_label("PO Age Limit, Days")
    expect(cap).to_have_value("25")
    # saving is at once, its answer comes 400 ms later
    page.evaluate("""() => {
      const real = AP.api.change_setting; AP.store.recheck = () => {}; window.answers = 0;
      AP.api.change_setting = (...a) => real(...a).then(r => new Promise(done =>
        setTimeout(() => { window.answers++; done(r); }, 400)));
    }""")
    percent.fill("1.50")
    cap.fill("900")
    age.fill("90")
    percent.click()
    page.wait_for_function("window.answers === 3")
    expect(page.get_by_text("Enter a number from 0 to 500")).to_be_visible()
    expect(cap).to_have_value("900")
    expect(age).to_have_value("90")
    percent.fill("2.0")
    cap.fill("40.0")
    age.click()
    page.wait_for_function("window.answers === 5")
    expect(percent).to_have_value("2")
    expect(cap).to_have_value("40")
    expect(page.get_by_text("Enter a number from 0 to 500")).to_have_count(0)
    now = app.api.match_settings()["settings"]
    assert (now["tolerance_percent"], now["tolerance_cap"], now["po_age_days"]) == (2, 40, 90)


def test_an_older_file_is_restored(app, page):
    refresh_once(app.api)
    file = app.api._current().folders.data / "ap-settings.json"
    before = file.read_bytes()
    app.api._need().change_setting("closed", "", "1391-900005")
    file.write_bytes(before)
    page.goto(app.url)
    page.wait_for_function("window.AP && AP.store.phase === 'ready' && !AP.store.refreshing",
                           timeout=30_000)
    page.evaluate("AP.settings.show('matching')")
    warn = page.locator("#match-warn")
    expect(warn).to_contain_text("is older than this computer's copy")
    expect(warn.get_by_role("button", name="Use the File")).to_be_visible()
    if shot := os.environ.get("AP_E2E_SHOT_OLDER"):
        page.wait_for_timeout(1_000)
        page.screenshot(path=shot)
    warn.get_by_role("button", name="Restore This Copy").click()
    expect(warn).to_be_empty()
    expect(page.locator('[data-list="closed"]')).to_contain_text("1391-900005")
    assert "1391-900005" in json.loads(file.read_text(encoding="utf-8"))["settings"]["closed_wbs"]
