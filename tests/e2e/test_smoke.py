"""The app starts: the page loads, reaches Python and shows the made-up invoices."""

from __future__ import annotations

import pytest
from openpyxl import load_workbook
from playwright.sync_api import expect

from ap.app.selftest import refresh_once

from .harness import SHIM

pytestmark = pytest.mark.e2e


def test_the_page_shows_what_python_found(app, page):
    snapshot = refresh_once(app.api)
    waiting = {c["invoice_id"] for c in snapshot["changes"]}
    vendors = sorted({i["vendor"] for i in snapshot["invoices"] if i["id"] in waiting})
    assert vendors
    page.goto(app.url)
    page.wait_for_function(
        "names => names.some(n => document.body.innerText.includes(n))", arg=vendors,
        timeout=30_000)
    assert any(name == "snapshot" for name, _ in app.calls)


def test_search_finds_an_invoice_and_opens_it(app, page):
    snapshot = ready(app, page)
    paid = next(i for i in snapshot["invoices"] if i["stage"] == "paid")
    page.keyboard.press("Control+f")
    page.keyboard.type(paid["number"])
    page.locator("#search-results [aria-selected=true]", has_text=paid["number"]).wait_for()
    page.keyboard.press("Enter")
    page.locator("[data-page=invoice]", has_text=paid["vendor"]).wait_for()


def test_the_title_bar_takes_a_mark_back(app, page):
    ready(app, page)
    page.locator("#today-list [aria-selected=true]").focus()
    first = page.evaluate("document.activeElement.dataset.value")
    page.keyboard.press("d")
    page.locator("#undo[aria-disabled=false]").click()
    page.locator(f'#today-list [data-value="{first}"]').wait_for()
    page.locator("#undo[aria-disabled=true]").wait_for()


def test_without_python_the_page_never_shows_made_up_invoices(browser, app):
    """A slow start says so; it never fills the page with something else."""
    context = browser.new_context()
    page = context.new_page()
    page.clock.install()
    page.goto(app.url)
    page.clock.run_for(5_000)
    assert page.evaluate("AP.backend") is None
    page.clock.run_for(20_000)
    page.get_by_text("AP Did Not Start Properly").wait_for(timeout=10_000)
    context.close()


def test_python_that_arrives_late_is_still_used(browser, app):
    context = browser.new_context()
    page = context.new_page()
    page.goto(app.url)
    page.wait_for_timeout(2_500)
    page.add_script_tag(path=str(SHIM))
    page.wait_for_function("AP.backend === 'python'", timeout=10_000)
    context.close()


def test_export_to_excel_writes_the_rows_on_screen(app, page):
    """It once saved headings only on four screens: the page sent an empty list for "all"."""
    snapshot = refresh_once(app.api)
    page.goto(app.url)
    page.wait_for_function("window.AP && AP.store.phase === 'ready'", timeout=30_000)
    have = {
        "today": ("Today", snapshot["changes"]),
        "orders": ("Purchase Orders", snapshot["pos"]),
        "files": ("Files to Fix", snapshot["files"]),
        "shared": ("Shared Invoices", snapshot["shared"]),
        "metrics": ("Metrics", snapshot["metrics"]["people"]),
        "invoices": ("Open Invoices", snapshot["invoices"]),
    }
    folder = app.api._current().folders.data / "Exports"
    window = page.locator("#export")
    for view, (name, rows) in have.items():
        assert rows, view
        page.evaluate("v => AP.go(v)", "today" if view == "invoices" else view)
        page.wait_for_timeout(500)
        page.keyboard.press("Control+e")
        if view == "invoices":
            window.get_by_role("button", name="All Open Invoices").click()
        expect(page.locator("#export-name")).to_have_value(f"{name}.xlsx")
        window.get_by_role("button", name="Export", exact=True).click()
        expect(window).to_be_hidden()
        book = load_workbook(folder / f"{name}.xlsx")
        assert book.worksheets[0].max_row > 1, view
        assert book.worksheets[0]["A2"].value, view

    # again: the same file, said before it is replaced, and Enter is enough
    page.evaluate("AP.go('today')")
    page.keyboard.press("Control+e")
    expect(page.locator("#export-state")).to_contain_text("Replaces the one from")
    page.keyboard.press("Enter")
    expect(window).to_be_hidden()
    assert len(list(folder.glob("*.xlsx"))) == len(have)
    # the tracker's name is refused, in words
    page.keyboard.press("Control+e")
    page.locator("#export-name").fill("2026 Accounts Payable")
    expect(page.locator("#export-state")).to_contain_text("AP never saves over")
    expect(page.locator("#export-go")).to_have_attribute("aria-disabled", "true")


def ready(app, page):
    snapshot = refresh_once(app.api)
    page.goto(app.url)
    page.wait_for_function("window.AP && AP.store.phase === 'ready'", timeout=30_000)
    return snapshot


def test_the_window_buttons_are_wider_than_tall(app, page):
    ready(app, page)
    bar = page.locator(".s4-titlebar").bounding_box()["height"]
    for box in page.locator(".s4-window-control").all():
        size = box.evaluate("""e => { const s = getComputedStyle(e, '::before');
            return [parseFloat(s.width), parseFloat(s.height)]; }""")
        assert size == [38, 32]  # Orion's own
        assert box.bounding_box()["height"] == bar  # the whole height of the bar presses it


def test_the_pdf_viewers_measuring_canvas_is_never_seen(app, page):
    ready(app, page)
    page.evaluate("""() => { const c = document.createElement('canvas');
        c.className = 'hiddenCanvasElement'; document.body.append(c); }""")
    shown = page.evaluate(
        "getComputedStyle(document.querySelector('.hiddenCanvasElement')).visibility")
    assert shown == "hidden"


def test_what_was_marked_wrong_can_be_put_back(app, page):
    snapshot = ready(app, page)
    key = snapshot["changes"][0]["key"]
    before = set(app.api.snapshot()["snapshot"]["marks"])
    page.evaluate("k => AP.store.mark(k, 'wrong', 'not this one')", key)
    page.locator("[data-expand=wrongs]").click()
    row = page.locator("#wrongs li", has_text="not this one")
    row.get_by_role("button", name="Put Back").click()
    row.wait_for(state="detached")  # at once: it is saved after that, and then AP says so
    page.get_by_text("Put back.").first.wait_for()
    page.wait_for_function("!AP.store.refreshing", timeout=30_000)
    now = app.api.snapshot()["snapshot"]
    assert key not in now["marks"] and before <= set(now["marks"]) | {key}
    assert key in {c["key"] for c in now["changes"]}


def test_a_shared_invoice_shows_each_persons_lines_and_gr(app, page):
    snapshot = ready(app, page)
    shared = max(snapshot["shared"], key=lambda s: len(s["shares"]))
    page.evaluate("id => AP.sharedView.open(id)", shared["invoice_id"])
    table = page.locator(".am-split-table")
    table.wait_for()
    assert table.locator("tbody").count() == len(shared["shares"])
    for share in shared["shares"]:
        band = table.locator("tbody").filter(
            has=page.locator(f'[data-share-copy="{share["key"]}"]'))
        text = band.inner_text()
        assert share["person"] in text
        assert all(line["item"] in text for line in share["lines"])
        assert (f"{share['to_post']:,.2f}" if share["to_post"] > 0 else "Posted") in text


def test_many_marked_wrong_leave_the_queue_its_room(app, page):
    snapshot = ready(app, page)
    for change in snapshot["changes"][:-1]:
        page.evaluate("k => AP.store.mark(k, 'wrong', '')", change["key"])
    assert "Done" not in page.locator("#today-of").inner_text()  # a Wrong is no change made
    page.locator("[data-expand=wrongs]").click()
    page.wait_for_timeout(600)
    size = page.evaluate("""() => ({ list: document.querySelector('#today-list').clientHeight,
        scrolled: document.querySelector('.s4-app-body').scrollTop })""")
    assert size["list"] > 100 and size["scrolled"] == 0
    buttons = page.locator("#wrongs [data-put-back]")
    assert "GRON" not in page.locator("#wrongs").inner_text()
    left = buttons.count()
    buttons.nth(0).click()
    page.wait_for_function("n => document.querySelectorAll('#wrongs [data-put-back]').length < n",
                           arg=left)
    assert not page.locator("#wrongs").evaluate("e => e.hidden")  # the list stays open
    assert page.evaluate("document.activeElement.matches('[data-put-back]')")


def test_a_refused_folder_says_why(app, page):
    ready(app, page)
    page.evaluate("""() => { AP.store.setup = { ready: false, folder: null, refused: true,
        problems: ['That is not the 1391 Accounts Payable folder.'] };
        AP.store.phase = 'first-run'; AP.emit('state'); }""")
    text = page.locator("#cover").inner_text()
    assert "That Is Not the Folder" in text and "not the 1391" in text


def test_ctrl_f_reaches_the_search_from_any_screen(app, page):
    ready(app, page)
    page.keyboard.press("Control+f")
    page.wait_for_timeout(700)
    assert page.evaluate("document.activeElement.id") == "search-box"


def test_undo_brings_the_focus_back_too(app, page):
    ready(app, page)
    page.locator("#today-list [aria-selected=true]").focus()
    first = page.evaluate("document.activeElement.dataset.value")
    page.keyboard.press("d")
    page.wait_for_function("v => document.activeElement.dataset.value !== v", arg=first)
    page.wait_for_timeout(300)
    page.keyboard.press("u")
    page.wait_for_function("v => document.activeElement.dataset.value === v", arg=first)


def test_the_shared_table_fits_the_smallest_window(app, page):
    snapshot = ready(app, page)
    page.set_viewport_size({"width": 1100, "height": 700})
    for shared in snapshot["shared"]:
        page.evaluate("id => AP.sharedView.open(id)", shared["invoice_id"])
        page.locator(".am-split-table").wait_for()
        page.wait_for_timeout(300)
        over = page.locator(".am-split-table").evaluate("e => e.scrollWidth - e.clientWidth")
        assert over <= 1, shared["invoice_id"]


def test_only_the_lists_scroll_never_the_window(app, page):
    ready(app, page)
    page.evaluate("""() => { const x = document.createElement('i');
        x.style.cssText = 'position:absolute;top:4000px;width:1px;height:1px';
        document.querySelector('.s4-content').append(x); }""")
    assert page.evaluate("""() => { const d = document.documentElement;
        d.scrollTop = 500; return [d.scrollHeight - innerHeight, d.scrollTop]; }""") == [0, 0]


def test_done_and_an_early_refresh_say_that_the_tracker_has_not_changed(app, page):
    """The refresh began after the mark was saved, so its check counts at once."""
    ready(app, page)
    page.wait_for_function("!AP.store.refreshing")  # the one that opening the page starts
    page.evaluate("""async () => {
        const S = AP.store, key = S.snap.changes.find(c => c.sure).key;
        await S.mark(key, 'done');
        await new Promise(ok => setTimeout(ok, 50));
        window.doneKey = key; window.again = false;
        AP.on('snapshot', () => { window.again = true; });
        S.refresh();
    }""")
    page.wait_for_function("window.again && !AP.store.refreshing")
    assert page.evaluate("AP.store.late('change').some(c => c.key === window.doneKey)")


def test_undo_works_while_the_mark_is_still_being_saved(app, page):
    ready(app, page)
    page.evaluate("""() => { const real = AP.api.set_mark;
        AP.api.set_mark = async (...a) => {
            await new Promise(ok => setTimeout(ok, 900)); return real(...a); }; }""")
    page.locator("#today-list [aria-selected=true]").focus()
    first = page.evaluate("document.activeElement.dataset.value")
    marks = page.evaluate("Object.keys(AP.store.marks).length")
    page.keyboard.press("d")
    page.wait_for_function("v => document.activeElement.dataset.value !== v", arg=first)
    page.keyboard.press("u")
    page.wait_for_function("v => document.activeElement.dataset.value === v", arg=first)
    assert page.evaluate("Object.keys(AP.store.marks).length") == marks
