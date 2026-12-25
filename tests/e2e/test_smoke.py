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
    page.get_by_text("AP Could Not Start").wait_for(timeout=10_000)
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
        "files": ("File Issues", snapshot["files"]),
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
    expect(page.locator("#export-name")).to_have_value("Today.xlsx")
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
    row = page.locator("#today-foot li", has_text="not this one")
    row.get_by_role("button", name="Undo").click()
    row.wait_for(state="detached", timeout=30_000)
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
    page.wait_for_timeout(600)
    size = page.evaluate("""() => ({ list: document.querySelector('#today-list').clientHeight,
        scrolled: document.querySelector('.s4-app-body').scrollTop })""")
    assert size["list"] > 50 and size["scrolled"] == 0
    assert "done today" not in page.locator(".am-bar-note").inner_text()  # a Wrong is no change
    buttons = page.locator("#today-foot [data-take-back]")
    assert "GRON" not in page.locator("#today-foot").inner_text()
    left = buttons.count()
    assert left >= 5
    buttons.nth(0).click()
    page.wait_for_function(
        "n => document.querySelectorAll('#today-foot [data-take-back]').length < n", arg=left)
    page.wait_for_function("document.activeElement.matches('[data-take-back]')")


def test_a_refused_folder_says_why(app, page):
    ready(app, page)
    page.evaluate("""() => { AP.store.setup = { ready: false, folder: null, refused: true,
        problems: ['That is not the 1391 Accounts Payable folder.'] };
        AP.store.phase = 'first-run'; AP.emit('state'); }""")
    text = page.locator("#cover").inner_text()
    assert "Incorrect Folder" in text and "not the 1391" in text


def test_ctrl_f_reaches_the_search_from_any_screen(app, page):
    ready(app, page)
    page.keyboard.press("Control+f")
    page.wait_for_timeout(700)
    assert page.evaluate("document.activeElement.id") == "search-box"
    page.keyboard.type("halden")
    page.keyboard.press("Escape")
    assert page.locator("#search-box").input_value() == ""
    assert page.locator("#search-results").is_hidden()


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
        await S.mark(key, 'done'); window.doneKey = key;
    }""")
    # one of AP's own may have begun before the mark, and Refresh does nothing while it runs
    app.api._need().wait(30)
    page.wait_for_timeout(500)  # its result is on its way to the page
    page.evaluate("""async () => {
        const S = AP.store;
        while (S.refreshing) await new Promise(ok => setTimeout(ok, 50));
        window.again = false;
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


@pytest.mark.parametrize("name", ["app/today.css", "vendor/orion/orion.min.css", "app/today.js"])
def test_a_file_of_the_page_that_did_not_arrive_is_asked_for_again(app, browser, name):
    """On Arko's computer today.css once did not load, and Today was drawn without it."""
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    context.add_init_script(path=str(SHIM))
    page, lost = context.new_page(), []

    def lose(route):
        lost.append(route.request.url)
        route.abort() if len(lost) == 1 else route.continue_()

    page.route(f"**/{name}*", lose)
    page.goto(app.url)
    with_rules = """([n, js]) => window.AP && AP.store && AP.store.phase === 'ready'
        && !window.apMissed.length && (js || [...document.styleSheets].some(
            s => (s.href || '').includes(n + '?again') && s.cssRules.length))"""
    page.wait_for_function(with_rules, arg=[name, name.endswith(".js")], timeout=20_000)
    page.locator("#today-list [aria-selected=true]").wait_for()
    assert len(lost) == 2
    for _ in range(100):  # the page is ready before its message to Python has arrived
        told = [list(a[0]) for n, a in app.calls if n == "page_missed"]
        if told:
            break
        page.wait_for_timeout(100)
    assert [name] in told
    context.close()


@pytest.mark.parametrize("width", [1100, 1240, 1500])
def test_the_title_bar_and_the_pdf_bar_fit(app, page, width):
    page.set_viewport_size({"width": width, "height": 700})
    ready(app, page)
    bars = [".s4-titlebar"]
    if width > 1100:  # the narrowest window has no PDF beside the work
        page.locator("#today-side .am-viewer-bar").wait_for()
        bars.append("#today-side .am-viewer-bar")
    tops = page.eval_on_selector_all(
        ".s4-titlebar > .s4-menubar > *",
        "els => els.map(e => Math.round(e.getBoundingClientRect().top))")
    assert len(set(tops)) == 1
    room = page.evaluate("""() => { document.getElementById('made-up').hidden = false;
        return [...document.querySelectorAll('.s4-titlebar-spacer')].map(
            e => e.getBoundingClientRect().toJSON()); }""")
    assert all(r["width"] >= 60 for r in room)  # to take hold of the window
    assert room[0]["left"] < 470 and room[0]["right"] > 500  # where test_native_window.py does
    for bar in bars:
        assert page.eval_on_selector(
            bar, "b => Math.max(...[...b.querySelectorAll('button')].map("
            "x => x.getBoundingClientRect().right)) <= b.getBoundingClientRect().right + 1"), bar


@pytest.mark.parametrize("width", [607, 640, 733, 853, 880, 1010])
def test_the_window_buttons_stay_with_large_text(app, page, width):
    """The narrowest window is 1100 wide, and 911 on a small screen; at 150% text that is 733 and
    607 of the page's pixels."""
    page.set_viewport_size({"width": width, "height": 560})
    page.goto(app.url)
    page.locator("#window-controls").wait_for()  # there before the first answer from Python
    ready(app, page)
    right = page.eval_on_selector(
        "[data-window-action=close]", "e => e.getBoundingClientRect().right")
    assert right <= width + 1
    room = page.eval_on_selector_all(
        ".s4-titlebar-spacer", "els => els.map(e => e.getBoundingClientRect().width)")
    assert sum(room) >= 24


def test_the_top_edge_asks_windows_to_resize(app, page):
    ready(app, page)
    box = page.locator("#edge").bounding_box()
    assert box and 2 <= box["height"] <= 6 and box["y"] == 0
    page.mouse.move(400, 1)
    page.mouse.down()
    page.mouse.up()
    page.wait_for_timeout(200)
    asked = [args for name, args in app.calls if name == "window_action"]
    assert asked == [["resize"]]
    page.evaluate("document.documentElement.setAttribute('data-window-state', 'maximized')")
    assert not page.locator("#edge").is_visible()  # nothing above a maximized window


def test_today_is_one_click_away_after_several_invoices(app, page):
    ready(app, page)
    ids = page.evaluate("AP.store.snap.invoices.slice(0, 3).map(i => i.id)")
    for one in ids:
        page.evaluate("id => AP.open('invoice', id)", one)
        page.wait_for_function("id => (S4.pages.current(AP.app()) || {}).id === id", arg=one)
    page.locator('.s4-nav-rail [data-view="today"]').click()
    page.wait_for_function("!S4.pages.current(AP.app())", timeout=3000)
    page.locator("#today-list").wait_for()


def test_an_and_sign_reads_as_one(app, page, monkeypatch):
    ready(app, page)
    page.wait_for_function("!AP.store.refreshing")
    ws = app.api._need()  # a refresh would put the real invoice back
    monkeypatch.setattr(ws, "refresh", lambda: False)
    ws.wait(30)
    page.wait_for_timeout(500)  # its result is on its way to the page
    page.wait_for_function("!AP.store.refreshing")
    page.evaluate("""() => { const i = AP.store.snap.invoices.find(i => i.record && i.record.ready);
        i.vendor = 'Halden & Son <b>'; i.number = 'HF-12345678901234'; AP.emit('data');
        AP.go('record'); }""")
    page.locator("#record-list [role=option]", has_text="HF-12345678901234").click()
    box = page.locator("#record-work .s4-copy", has_text="Description")
    box.wait_for()
    page.wait_for_timeout(400)
    assert "Halden & Son <b> Inv. HF-12345678901234" in box.inner_text().replace("\u200b", "")


def test_a_tracker_missing_for_a_moment_can_be_tried_again(app, page, home):
    ready(app, page)
    page.wait_for_function("!AP.store.refreshing")
    tracker = next(p for p in home.glob("*Accounts Payable*.xlsx"))
    away = tracker.with_name("away.tmp")
    tracker.rename(away)
    page.goto("about:blank")
    page.goto(app.url)
    cover = page.locator("#cover")
    cover.get_by_role("button", name="Try Again").wait_for()
    assert "Tracker Not Found" in cover.inner_text()
    cover.get_by_role("button", name="Try Again").click()
    page.wait_for_function("document.body.innerText.includes('still not there')")
    away.rename(tracker)
    cover.get_by_role("button", name="Try Again").click()
    page.wait_for_function("AP.store.phase === 'ready'", timeout=20000)


def test_tracker_not_found_stays_when_something_ends_in_the_background(app, page, home):
    snapshot = ready(app, page)
    page.wait_for_function("!AP.store.refreshing")
    tracker = next(p for p in home.glob("*Accounts Payable*.xlsx"))
    away = tracker.with_name("away.tmp")
    tracker.rename(away)
    page.goto("about:blank")
    page.goto(app.url)
    again = page.locator("#cover").get_by_role("button", name="Try Again")
    again.wait_for()
    page.evaluate("AP.emit('taxes', { done: true, changed: 1 })")
    page.evaluate("s => AP.emit('snapshot', { snapshot: s })", snapshot)
    page.evaluate("AP.emit('refresh_failed', { message: 'It could not be read.' })")
    page.wait_for_timeout(500)
    page.evaluate("AP.emit('state')")
    assert again.is_visible() and "Tracker Not Found" in page.locator("#cover").inner_text()
    away.rename(tracker)  # it is back, and AP read it by itself
    page.evaluate("s => AP.emit('snapshot', { snapshot: s })", snapshot)
    page.wait_for_function("AP.store.phase === 'ready' && document.getElementById('cover').hidden")
