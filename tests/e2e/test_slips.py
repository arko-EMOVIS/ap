"""What a person presses goes to the item they were looking at, or nowhere."""

from __future__ import annotations

import pytest

from .test_acting import MARKS, current, row, today  # noqa: F401

pytestmark = pytest.mark.e2e

GONE = """id => { const s = JSON.parse(JSON.stringify(AP.store.snap));
    s.changes = s.changes.filter(c => c.invoice_id !== id); AP.emit('snapshot', {snapshot: s}); }"""
TWO = """() => { const by = {};
    AP.store.pending().filter(c => c.sure).forEach(c => (by[c.invoice_id] ||= []).push(c));
    return Object.keys(by).find(k => by[k].length === 2); }"""


@pytest.fixture
def page(today):  # noqa: F811
    today.evaluate("""() => { window.sent = []; const real = AP.api.set_mark;
        AP.api.set_mark = (k, s, n) => { window.sent.push([k, s, n]); return real(k, s, n); }; }""")
    return today


def test_a_note_never_types_into_the_next_item(page):
    page.keyboard.press("w")
    page.locator("#today-wrong textarea").wait_for()
    page.wait_for_function("document.activeElement.tagName === 'TEXTAREA'")
    page.keyboard.type("The PO ")
    page.evaluate(GONE, current(page))
    page.wait_for_timeout(1500)
    page.keyboard.type("does not match, wrong", delay=20)
    page.wait_for_timeout(700)
    assert page.evaluate("sent") == []
    assert page.locator("#today-wrong").is_hidden()
    page.keyboard.press("ArrowDown")  # the person chooses: the keys work again
    page.keyboard.press("d")
    page.wait_for_function("sent.length === 1")


def test_done_just_after_a_refresh_swapped_the_item(page):
    was = current(page)
    page.evaluate(GONE, was)
    assert current(page) != was
    page.keyboard.press("d")
    page.locator("#today-done").click()
    page.wait_for_timeout(700)
    assert page.evaluate("sent") == []
    page.wait_for_timeout(1300)
    page.keyboard.press("d")
    page.wait_for_function("sent.length === 1")


def test_letters_stay_out_of_an_open_menu(page):
    page.locator(".s4-menubar button", has_text="View").click()
    page.locator("[role=menu]:visible").wait_for()
    page.keyboard.press("d")
    page.wait_for_timeout(700)
    assert page.evaluate("sent") == []


def test_possible_pos_are_a_choice(page):
    page.evaluate("""() => { const s = JSON.parse(JSON.stringify(AP.store.snap));
        const c = s.changes.find(c => c.sure && c.field === 'PR/PO');
        ['4599000001', '4599000002'].forEach(n => s.changes.push(Object.assign({}, c,
            {sure: false, to: n, key: c.key.replace(/[^|]+$/, n)})));
        AP.emit('snapshot', {snapshot: s}); }""")
    page.locator("#today-list [role=option]", has_text="PR/PO 4599000002").click()
    page.keyboard.press("d")
    page.wait_for_function("sent.length > 0")
    page.wait_for_timeout(300)
    assert [k.rsplit("|", 1)[1] for k, _, _ in page.evaluate("sent")] == ["4599000002"]
    assert page.locator("#today-list [role=option]", has_text="PR/PO 4599000001").count() == 1


def test_a_copy_that_failed_goes_nowhere(page):
    page.evaluate("S4.copy.write = async () => false")
    page.keyboard.press("Enter")
    page.get_by_text("Not copied. Try again.").wait_for()
    assert page.evaluate("went") == []


def test_excel_ends_on_the_cell_of_what_was_copied_last(page):
    row(page, page.evaluate(TWO)).click()
    page.evaluate("""() => { AP.api.go_to_cell = (id, field) => new Promise(r => setTimeout(() => {
        window.went.push(field); r({cell: field, hidden: false}); }, 700)); }""")
    page.locator("#today-copy").click()
    page.locator("#today-work [data-line]").nth(1).click()
    page.wait_for_function("went.join() === 'PR/PO,GR'")
    page.get_by_text("Copied, GR is selected in Excel.").wait_for()


def test_a_refresh_keeps_what_was_unticked_as_wrong(page):
    value = page.evaluate(TWO)
    row(page, value).click()
    page.keyboard.press("w")
    page.locator("#today-wrong [data-wrong-parts] button", has_text="PR/PO").click()
    page.locator("#today-wrong textarea").fill("only the GR")
    page.evaluate("""id => { const s = JSON.parse(JSON.stringify(AP.store.snap));
        s.changes.filter(c => c.invoice_id === id).forEach(c => c.why += ' More.');
        AP.emit('snapshot', {snapshot: s}); }""", value)
    page.keyboard.press("Enter")
    page.wait_for_function("sent.length > 0")
    page.wait_for_timeout(300)
    assert [k.split("|")[-2] for k, _, _ in page.evaluate("sent")] == ["GR"]


@pytest.mark.parametrize("keys", ["u", "Control+z"])
def test_undo_at_once_takes_back_this_one(page, keys):
    first = current(page)
    page.keyboard.press("d")
    page.wait_for_function("v => document.querySelector('#today-list [aria-selected=true]')"
                           ".dataset.value !== v", arg=first)
    page.wait_for_timeout(600)
    second, count = current(page), page.evaluate(MARKS)
    page.keyboard.press("d")
    page.keyboard.press(keys)
    page.wait_for_function("sent.length === 2")
    row(page, second).wait_for(timeout=30_000)
    page.wait_for_function(f"{MARKS} === {count}", timeout=30_000)
    assert row(page, first).count() == 0


@pytest.mark.parametrize("fails", [False, True])
def test_emails_wait_for_what_is_being_saved(page, fails):
    page.evaluate("""fails => { window.log = []; AP.api.set_ticks = () => new Promise(r =>
            setTimeout(() => { log.push('saved');
                r(fails ? {error: {code: 'busy', message: 'In use.'}} : {}); }, 500));
        AP.api.open_reminder = async () => { log.push('opened'); return {warnings: []}; };
        AP.go('reminders'); }""", fails)
    page.locator("#rem-people [data-toggle]").first.click()
    page.locator("#rem-people [data-tick]:visible").first.click()
    page.evaluate("""() => { const b = document.querySelector('#rem-people [data-one]');
        b.removeAttribute('aria-disabled'); b.disabled = false; b.click(); }""")
    page.locator("#behind [data-close=go-on]").click()
    page.wait_for_function("log.length > 0")
    page.wait_for_timeout(300)
    assert page.evaluate("log") == (["saved"] if fails else ["saved", "opened"])


def test_a_refresh_between_done_and_gone_does_not_block_undo(page):
    first, count = current(page), page.evaluate(MARKS)
    page.keyboard.press("d")
    page.evaluate("AP.emit('snapshot', {snapshot: JSON.parse(JSON.stringify(AP.store.snap))})")
    page.wait_for_function("sent.length === 1")
    page.keyboard.press("u")
    row(page, first).wait_for(timeout=30_000)
    page.wait_for_function(f"{MARKS} === {count}", timeout=30_000)
