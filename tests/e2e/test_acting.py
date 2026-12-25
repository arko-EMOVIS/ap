"""Copy, Done, Wrong and Undo on Today and Files: a slip never marks anything, and every mark can be
taken back."""

from __future__ import annotations

from collections import Counter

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
    # the first row was marked before and the tracker does not show it: start from one never marked
    page.locator("#today-list .s4-list-item", has_text="PO Approved").first.click()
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
    row(page, first).wait_for(state="detached")
    page.locator(".s4-snackbar button", has_text="Undo").last.click()
    row(page, first).wait_for(timeout=30_000)
    page.wait_for_function("""v => document.querySelector('#today-list [aria-selected=true]')
        ?.dataset.value === v""", arg=first)
    page.wait_for_function(f"{MARKS} === {before}")


def test_done_then_undo_from_done_today(today):
    page = today
    before, first = page.evaluate(MARKS), current(page)
    page.locator("#today-done").click()
    page.locator("#today-foot [data-take-back]").first.click()
    row(page, first).wait_for(timeout=30_000)
    page.wait_for_function(f"{MARKS} === {before}")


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
    page.keyboard.press("x")
    note = page.locator("#today-wrong")
    note.locator("textarea").fill("the PO is right")
    assert note.locator("textarea").bounding_box()["height"] >= 40
    note.locator("[data-wrong-parts] button", has_text="PR/PO").click()  # leaves the GR alone
    note.get_by_role("button", name="Dismiss").click()
    page.locator("#today-foot li", has_text="the PO is right").wait_for()
    marks = page.evaluate(
        "v => AP.store.snap.changes.filter(c => c.invoice_id === v).map(c => "
        "[c.field, (AP.store.marks[c.key] || {}).status || ''])", value)
    assert sorted(marks) == [["GR", "wrong"], ["PR/PO", ""]]


def test_a_misplaced_pdf_moves_only_when_asked(today, home):
    page = today

    def pdfs():
        return sorted(p.relative_to(home) for p in home.rglob("*.pdf"))

    files = pdfs()
    page.evaluate("AP.go('files')")
    button = page.locator("#files-copy")
    page.wait_for_function("!document.querySelector('#files-copy').disabled")
    assert "Move PDF" in button.inner_text() and pdfs() == files
    count = page.locator("#files-list [role=option]").count()
    name = page.locator("#files-work .am-place-file").inner_text()
    page.wait_for_timeout(500)
    button.dblclick()
    page.locator(".s4-snackbar", has_text="Moved 1 PDF").wait_for()
    page.wait_for_function(
        "n => document.querySelectorAll('#files-list [role=option]').length === n - 1", arg=count)
    (new,) = set(pdfs()) - set(files)
    assert new.name == name and len(pdfs()) == len(files) + 1  # it lay in another company
    page.wait_for_function("!AP.store.refreshing", timeout=30_000)  # it stays away when read again
    assert page.locator("#files-list [role=option]").count() == count - 1
    page.locator("#files-foot li", has_text="Moved").get_by_role("button").click()
    page.wait_for_function(
        "n => document.querySelectorAll('#files-list [role=option]').length === n", arg=count,
        timeout=30_000)
    assert pdfs() == files


def test_a_misnamed_pdf_is_renamed_only_when_asked(today, home):
    page = today

    def pdfs():
        return sorted(p.relative_to(home.parent.parent) for p in home.parent.parent.rglob("*.pdf"))

    files, option = pdfs(), page.locator("#files-list [role=option]", has_text="Name Differs")
    page.evaluate("AP.go('files')")
    option.click()
    button = page.locator("#files-copy", has_text="Rename PDF")
    button.wait_for()
    page.wait_for_function("!document.querySelector('#files-copy').disabled")
    old = page.locator("#files-work .am-was").inner_text().split("\n")[-1]
    new = page.locator("#files-work [data-copy-value]").get_attribute("data-copy-value")
    assert pdfs() == files and old != new and old in [p.name for p in files]
    assert page.locator("#files-work .am-warn").count() == 0
    page.wait_for_timeout(500)
    button.dblclick()
    page.locator(".s4-snackbar", has_text="Renamed 1 PDF").wait_for()
    option.wait_for(state="detached")
    (was,), (now,) = set(files) - set(pdfs()), set(pdfs()) - set(files)
    assert (was.name, now.name, was.parent) == (old, new, now.parent)
    page.wait_for_function("!AP.store.refreshing", timeout=30_000)  # it stays away when read again
    assert option.count() == 0
    page.locator("#files-foot li", has_text="Renamed").get_by_role("button").click()
    option.wait_for(timeout=30_000)
    assert pdfs() == files
    page.wait_for_function("!AP.store.refreshing", timeout=30_000)
    option.click()
    page.wait_for_function("!document.querySelector('#files-copy').disabled")
    page.wait_for_timeout(500)
    page.locator("#files-copy", has_text="Rename PDF").click()  # and back from History
    option.wait_for(state="detached")
    page.evaluate("AP.go('history')")
    page.locator("#history [data-act]", has_text="Renamed").first.get_by_role(
        "button", name="Restore Name").click()
    page.wait_for_function("AP.store.files().some(f => f.kind === 'rename')", timeout=30_000)
    assert pdfs() == files


def test_the_folders_of_a_misplaced_pdf_open(today):
    page = today
    page.evaluate("""() => { window.shown = [];
        const add = (x) => async () => { shown.push(x); return {}; };
        AP.api.show_in_folder = add('file'); AP.api.open_issue_folder = add('to'); }""")
    page.evaluate("AP.go('files')")
    page.locator("#files-work [data-place=to]").click()
    page.locator("#files-work [data-place=file]").click()
    page.wait_for_function("shown.join() === 'to,file'")
    assert page.locator("#files-work .s4-copy").count() == 0  # nothing to copy for a folder


def test_remind_on_a_po_opens_that_person(app, page):
    ready(app, page)
    page.keyboard.press("Control+5")
    ask = page.locator("[data-ask]:visible").first
    name = ask.get_attribute("data-ask")
    ask.click()
    page.locator(f'[data-toggle="{name}"][aria-expanded=true]').wait_for()


def test_done_works_again_at_once_after_an_invoice_with_two_changes(app, page):
    """Its two marks are two redraws; the second was taken for a refresh, and the keys went dead."""
    snapshot = ready(app, page)
    count = Counter(c["invoice_id"] for c in snapshot["changes"])
    page.evaluate("""ids => { const at = [...document.querySelectorAll('#today-list [role=option]')]
        .find(r => ids.includes(r.dataset.value)); at.click(); }""",
                  [i for i, n in count.items() if n == 2])
    for _ in range(2):
        page.wait_for_timeout(500)  # past the guard against a double click
        value = current(page)
        page.keyboard.press("d")
        gone = page.locator(f'#today-list [data-value="{value}"]')
        gone.wait_for(state="detached", timeout=1_100)


def test_every_mark_reaches_python_at_once(app, page):
    """AP can be closed at any moment: a mark must not wait on the page for the one before it."""
    ready(app, page)
    sent = page.evaluate("""() => {
        const sent = [], real = window.pywebview.api.set_mark;
        window.pywebview.api.set_mark = (...a) => { sent.push(a[3][1]); return real(...a); };
        AP.store.pending().slice(0, 3).forEach(c => AP.store.mark(c.key, 'done'));
        return new Promise(r => setTimeout(() => r(sent), 0));
    }""")
    assert sent == [0, 1, 2]
    page.wait_for_function("AP.store.saving === 0")
