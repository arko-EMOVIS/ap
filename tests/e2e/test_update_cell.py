"""Update Cell on the page, down to a stand-in for Excel on the made-up company's own tracker."""

from __future__ import annotations

import threading

import pytest
from openpyxl import load_workbook

from ap import excel
from tests.services.test_entering import Desk, Sheet

from .test_smoke import ready

pytestmark = pytest.mark.e2e

MARKS = "Object.keys(AP.store.marks).length"
SINGLE = """() => { const by = {};
    AP.store.pending().forEach(c => (by[c.invoice_id] ||= []).push(c));
    return Object.values(by).find(b => b.length === 1 && b[0].sure && !AP.store.marks[b[0].key])[0];
}"""
TWO = """() => { const by = {};
    AP.store.pending().filter(c => c.sure).forEach(c => (by[c.invoice_id] ||= []).push(c));
    return Object.values(by).find(b => b.length === 2); }"""


@pytest.fixture
def book(app):
    """The demo tracker, as the workbook that is open."""
    path = app.api._current().folders.tracker(app.api._today())
    ws = load_workbook(path)[excel.SHEET]
    # Excel hands out every number as a float
    rows = [[float(v) if type(v) is int else v for v in r] for r in ws.iter_rows(values_only=True)]
    got = Sheet(rows=rows[1:], head=rows[0], title=False, full=str(path))
    app.api._door = lambda: Desk(got)
    return got


@pytest.fixture
def today(app, book, page):
    ready(app, page)
    page.wait_for_function("!AP.store.refreshing", timeout=30_000)
    return page


def opened(page, c):
    page.locator(f'#today-list [data-value="{c["invoice_id"]}"]').click()
    page.locator("#today-update").wait_for()


def test_update_leaves_the_list_and_undo_brings_it_back(today, book):
    page, c = today, today.evaluate(SINGLE)
    before = page.evaluate(MARKS)
    opened(page, c)
    page.locator("#today-update").click()
    row = page.locator(f'#today-list [data-value="{c["invoice_id"]}"]')
    row.wait_for(state="detached")
    page.wait_for_function(f"{MARKS} === {before + 1}")
    assert len(book.wrote) == 1
    cell = book.wrote[0][0]
    assert cell == f"{c['column']}{c['row']}"
    page.locator(".s4-snackbar", has_text=f"Updated {cell}").wait_for()
    assert excel.plain(book.cell(cell)) == excel.plain(c["to"])
    # from the list of what was done, not only from the snackbar
    page.evaluate("AP.go('history')")
    page.get_by_text(f"Updated {cell}: ").first.wait_for()
    page.get_by_role("button", name="Restore").first.click()
    page.wait_for_function(f"{MARKS} === {before}")
    assert excel.plain(book.cell(cell)) == excel.plain(c["now"])


def test_ctrl_enter_once_is_one_cell(today, book):
    page, c = today, today.evaluate(SINGLE)
    opened(page, c)
    for _ in range(3):
        page.keyboard.press("Control+Enter")
    page.wait_for_function("k => AP.store.marks[k]", arg=c["key"])
    page.wait_for_timeout(400)
    assert len(book.wrote) == 1


def test_enter_alone_never_updates(today, book):
    page, c = today, today.evaluate(SINGLE)
    opened(page, c)
    page.keyboard.press("Enter")
    page.wait_for_timeout(500)
    assert book.wrote == []


def test_two_changes_are_two_clicks(today, book):
    page, two = today, today.evaluate(TWO)
    opened(page, two[0])
    page.locator("#today-update").click()
    page.wait_for_function("k => k.some(x => AP.store.marks[x])", arg=[c["key"] for c in two])
    assert len(book.wrote) == 1
    row = page.locator(f'#today-list [data-value="{two[0]["invoice_id"]}"]')
    assert row.count() == 1
    page.wait_for_timeout(1000)
    page.locator("#today-update").click()
    row.wait_for(state="detached")
    page.wait_for_function("k => k.every(x => AP.store.marks[x])", arg=[c["key"] for c in two])
    assert len(book.wrote) == 2


def test_a_cell_that_changed_stays_on_the_list(today, book):
    page, c = today, today.evaluate(SINGLE)
    opened(page, c)
    page.locator("#today-update").click()
    page.wait_for_function("k => AP.store.marks[k]", arg=c["key"])
    cell = book.wrote[0][0]
    page.locator(".s4-snackbar button", has_text="Undo").last.click()
    page.wait_for_function("k => !AP.store.marks[k]", arg=c["key"])
    r = int("".join(ch for ch in cell if ch.isdigit())) - 1
    k = [i for i, v in enumerate(book.rows[r]) if excel.plain(v) == excel.plain(c["now"])]
    assert k
    for i in k:
        book.rows[r][i] = "Someone else"
    n = len(book.wrote)
    page.wait_for_timeout(900)
    opened(page, c)
    page.locator("#today-update").click()
    page.locator("#today-work", has_text="Someone else").wait_for()
    assert len(book.wrote) == n and not page.evaluate("k => !!AP.store.marks[k]", c["key"])


def test_tracker_not_open(today, app):
    page, c = today, today.evaluate(SINGLE)
    app.api._door = lambda: Desk()
    opened(page, c)
    page.locator("#today-update").click()
    page.locator(".s4-snackbar button", has_text="Open Tracker").wait_for()
    assert not page.evaluate("k => !!AP.store.marks[k]", c["key"])


@pytest.mark.parametrize("width", [840, 1000, 1200, 1280, 1366, 1440, 1536, 1680, 1920])
def test_the_buttons_fit_at_every_window_size(today, width):
    page = today
    opened(page, page.evaluate(SINGLE))
    page.set_viewport_size({"width": width, "height": 800})
    page.wait_for_timeout(400)
    over = page.evaluate("""() => { const box = document.querySelector('#today-work .am-buttons');
        const r = box.getBoundingClientRect().right;
        return Math.max(...[...box.children].map(b => b.getBoundingClientRect().right - r)); }""")
    assert over <= 0.5


def test_excel_that_hangs_frees_the_page_and_says_so_when_it_answers(app, book, page):
    page.clock.install()
    ready(app, page)
    page.wait_for_function("!AP.store.refreshing", timeout=30_000)
    c = page.evaluate(SINGLE)
    gate = threading.Event()
    app.api._door = lambda: Slow(book, gate)
    opened(page, c)
    page.locator("#today-update").click()
    page.get_by_text("Updating").wait_for()
    page.clock.fast_forward(26_000)
    page.get_by_text("Excel does not answer. Check the cell in the tracker.").wait_for()
    page.wait_for_function("AP.store.saving === 0")
    gate.set()
    page.locator(".s4-snackbar", has_text="Excel answered: updated").wait_for()
    page.wait_for_function("k => AP.store.marks[k]", arg=c["key"])


def Slow(book, gate):
    desk = Desk(book)
    desk.before = lambda b: gate.wait(20)
    return desk
