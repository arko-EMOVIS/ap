"""Copy, Done, Wrong and Undo on Today and Files: a slip never marks anything, and every mark can be
taken back."""

from __future__ import annotations

import pytest

from .test_smoke import ready

pytestmark = pytest.mark.e2e

MARKS = "Object.keys(AP.store.marks).length"


@pytest.fixture
def today(app, page):
    ready(app, page)
    page.wait_for_function("!AP.store.refreshing", timeout=30_000)
    page.evaluate("""() => { window.went = []; AP.api.go_to_cell = async (id, field) => {
        window.went.push(field); return { cell: 'N314', hidden: false }; }; }""")
    return page


def current(page):
    return page.locator("#today-list [aria-selected=true]").get_attribute("data-value")


def row(page, value):
    return page.locator(f'#today-list [data-value="{value}"]')


def test_a_double_click_on_copy_never_marks_done(today):
    page = today
    before, first = page.evaluate(MARKS), current(page)
    page.locator("#today-copy").dblclick()
    page.locator("#today-done").click()  # a third press that lands on Done
    page.get_by_text("Copied, N314 is selected in Excel.").wait_for()
    assert (page.evaluate("window.went.length"), current(page)) == (1, first)
    assert page.evaluate(MARKS) == before


def test_enter_only_ever_copies(today):
    page = today
    before, first = page.evaluate(MARKS), current(page)
    row(page, first).focus()
    page.keyboard.press("Enter")
    page.keyboard.press("Enter")
    page.wait_for_timeout(600)
    page.keyboard.press("Enter")
    page.wait_for_timeout(600)
    assert (page.evaluate("window.went.length"), current(page)) == (2, first)
    assert page.evaluate(MARKS) == before


def test_nothing_moves_under_the_pointer_after_copy(today):
    page = today
    was = [page.locator(b).bounding_box() for b in ("#today-copy", "#today-bad", "#today-done")]
    page.locator("#today-copy").click()
    page.get_by_text("Copied, N314 is selected in Excel.").wait_for()
    assert was == [
        page.locator(b).bounding_box() for b in ("#today-copy", "#today-bad", "#today-done")]


def test_done_then_undo_from_the_snackbar(today):
    page = today
    before, first = page.evaluate(MARKS), current(page)
    page.locator("#today-done").click()
    page.wait_for_function(f"{MARKS} > {before}")
    row(page, first).wait_for(state="detached")
    page.locator(".s4-snackbar button", has_text="Undo").last.click()
    row(page, first).wait_for(timeout=30_000)
    page.wait_for_function("""v => document.querySelector('#today-list [aria-selected=true]')
        ?.dataset.value === v""", arg=first)
    assert page.evaluate(MARKS) == before


def test_done_then_undo_from_done_today(today):
    page = today
    before, first = page.evaluate(MARKS), current(page)
    number = page.evaluate("v => AP.store.inv[v.replace(/^late:|:maybe$/g, '')]?.number", first)
    page.locator("#today-done").click()
    done = page.locator("#today-foot li", has_text=number or "").first
    done.get_by_role("button", name="Undo").click()
    row(page, first).wait_for(timeout=30_000)
    assert page.evaluate(MARKS) == before


def test_two_changes_on_one_invoice(today):
    """Enter copies one, then the other. Done marks both, and one Undo takes both back."""
    page = today
    value = page.evaluate("""() => { const by = {};
        AP.store.pending().filter(c => c.sure).forEach(c => (by[c.invoice_id] ||= []).push(c));
        return Object.keys(by).find(k => by[k].length === 2); }""")
    row(page, value).click()
    before = page.evaluate(MARKS)
    page.keyboard.press("Enter")
    page.wait_for_function("document.querySelectorAll('#today-work [data-line]')[1]"
                           ".dataset.on === 'true'")
    page.wait_for_timeout(500)
    page.keyboard.press("Enter")
    page.wait_for_function("window.went.join() === 'PR/PO,GR'")
    page.keyboard.press("d")
    page.wait_for_function(f"{MARKS} === {before + 2}")
    page.locator(".s4-snackbar button", has_text="Undo").last.click()
    row(page, value).wait_for(timeout=30_000)
    page.wait_for_function(f"{MARKS} === {before}", timeout=30_000)


def test_only_one_of_two_changes_is_wrong(today):
    page = today
    value = page.evaluate("""() => { const by = {};
        AP.store.pending().filter(c => c.sure).forEach(c => (by[c.invoice_id] ||= []).push(c));
        return Object.keys(by).find(k => by[k].length === 2); }""")
    row(page, value).click()
    page.keyboard.press("w")
    note = page.locator("#today-wrong")
    note.locator("textarea").fill("the PO is right")
    assert note.locator("textarea").bounding_box()["height"] >= 40
    note.locator("[data-wrong-parts] button", has_text="PR/PO").click()  # leaves the GR alone
    note.get_by_role("button", name="Mark Wrong").click()
    page.locator("#today-foot li", has_text="the PO is right").wait_for()
    marks = page.evaluate(
        "v => AP.store.snap.changes.filter(c => c.invoice_id === v).map(c => "
        "[c.field, (AP.store.marks[c.key] || {}).status || ''])", value)
    assert sorted(marks) == [["GR", "wrong"], ["PR/PO", ""]]


def test_a_misplaced_pdf_is_only_shown_never_moved(today, home):
    page = today
    files = sorted(p.relative_to(home) for p in home.rglob("*.pdf"))
    page.evaluate("""() => { window.shown = 0;
        AP.api.show_in_folder = async () => { window.shown++; return {}; }; }""")
    page.evaluate("AP.go('files')")
    assert page.locator("[data-view=files]").get_by_role("button", name="Move").count() == 0
    page.locator("#files-list [aria-selected=true]").focus()
    before, count = page.evaluate(MARKS), page.locator("#files-list [role=option]").count()
    page.keyboard.press("Enter")
    page.keyboard.press("Enter")
    page.wait_for_timeout(600)
    assert page.evaluate(MARKS) == before
    page.keyboard.press("d")
    page.wait_for_function(
        "n => document.querySelectorAll('#files-list [role=option]').length < n", arg=count)
    page.locator("#files-foot [data-take-back]").first.click()
    page.wait_for_function(
        "n => document.querySelectorAll('#files-list [role=option]').length === n", arg=count,
        timeout=30_000)
    assert sorted(p.relative_to(home) for p in home.rglob("*.pdf")) == files
