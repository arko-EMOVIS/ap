"""The Reminders screens on the made-up answers (``?mock``). They need no Python behind them; the
bridge's own reminders are tested with the real ``Api`` elsewhere."""

from __future__ import annotations

import functools
import http.server
import threading

import pytest

from .conftest import UI


class _Files(http.server.SimpleHTTPRequestHandler):
    extensions_map = {
        **http.server.SimpleHTTPRequestHandler.extensions_map,
        ".js": "text/javascript", ".mjs": "text/javascript",
    }

    def log_message(self, *args):
        pass


class _Server(http.server.ThreadingHTTPServer):
    request_queue_size = 128
    daemon_threads = True


@pytest.fixture(scope="module")
def address():
    server = _Server(("127.0.0.1", 0), functools.partial(_Files, directory=str(UI)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/index.html?mock"
    server.shutdown()


@pytest.fixture
def reminders(browser, address):
    """Opens the screen; ``extra`` adds to the address (``&refuse``: nothing can be saved)."""
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    page = context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))

    def start(extra: str = ""):
        page.goto(address + extra)
        page.locator('.s4-nav-rail [data-view="reminders"]').click()
        page.locator("#rem-table tbody").first.wait_for()
        page.wait_for_function("() => !AP.store.refreshing")
        return page

    yield start
    context.close()
    assert errors == []


def calls(page, name):
    return page.evaluate("n => AP.mockCalls.filter(c => c[0] === n)", name)


def tick(page, invoice):
    return page.locator(f'#rem-table [data-tick^="{invoice}|"]')


def person(page, name):
    return page.locator(f'#rem-table tbody[data-group="p:{name}"]')


def test_list_ticks_one_a_range_and_a_person(reminders):
    page = reminders()
    dana = person(page, "Dana Whitlock")
    whole = dana.locator("[data-all]")
    assert whole.evaluate("b => b.indeterminate")
    assert "Hotel is still checking the receipt" in dana.inner_text()
    assert dana.locator(".am-rem-row[data-on=false]").count() == 2
    look = page.locator('#rem-table tbody[data-group="check"]')
    assert look.locator("[data-tick]").count() == 0
    assert "Nobody to ask: no requestor." in look.inner_text()

    # partly ticked, then every one, then none
    whole.click()
    assert dana.locator(".am-rem-row[data-on=false]").count() == 0
    whole.click()
    rows = dana.locator(".am-rem-row").count()
    assert dana.locator(".am-rem-row[data-on=false]").count() == rows
    assert calls(page, "set_ticks")[-1][2] is False

    # a range with Shift, and the keyboard
    boxes = dana.locator("[data-tick]")
    boxes.nth(0).click()
    boxes.nth(3).click(modifiers=["Shift"])
    assert dana.locator(".am-rem-row[data-on=true]").count() == 4
    page.keyboard.press("ArrowDown")
    page.keyboard.press("Space")
    assert boxes.nth(4).is_checked()
    assert boxes.nth(4).evaluate("b => b === document.activeElement")


def test_tick_that_cannot_be_saved_comes_back(reminders):
    page = reminders("&refuse")
    tick(page, "TP-6128").click()
    page.get_by_text("Not saved").first.wait_for()
    assert tick(page, "TP-6128").is_checked()


def test_scroll_and_focus_survive_a_refresh(reminders):
    page = reminders()
    box = tick(page, "PS-7337")
    box.scroll_into_view_if_needed()
    box.click()
    where = page.evaluate("document.getElementById('rem-wrap').scrollTop")
    assert where > 0
    page.keyboard.press("F5")
    page.wait_for_function("() => AP.store.refreshing")
    page.wait_for_function("() => !AP.store.refreshing")
    page.wait_for_timeout(300)
    assert page.evaluate("document.getElementById('rem-wrap').scrollTop") == where
    assert box.evaluate("b => b === document.activeElement")
    assert not box.is_checked()


def test_find_pending_approval_and_deadline(reminders):
    page = reminders()
    before = page.locator("#rem-table .am-rem-row").count()
    page.locator("#rem-pa").check(force=True)
    page.wait_for_function("n => document.querySelectorAll('#rem-table .am-rem-row').length > n",
                           arg=before)
    assert "Approval" in page.locator("#rem-table").inner_text()
    page.locator("#rem-deadline").uncheck(force=True)
    page.locator("#rem-dayno").wait_for(state="detached")
    assert calls(page, "set_reminder_settings")[-1][1]["gr_deadline_day"] is None
    page.locator("#rem-find").fill("hugo")
    assert page.locator("#rem-table tbody").count() == 1
    page.locator("#rem-find").fill("nothing like this")
    page.locator("#rem-none").get_by_text("Nothing Found").wait_for()


def test_email_added_where_it_is_missing(reminders):
    page = reminders()
    elena = person(page, "Elena Voss")
    elena.get_by_role("button", name="Add Email").click()
    field = elena.locator("input[name=email]")
    field.fill("not an address")
    field.press("Enter")
    assert calls(page, "save_person") == []
    field.fill("elena.voss@example.com")
    field.press("Enter")
    elena.get_by_text("No Email Address").wait_for(state="detached")
    assert calls(page, "save_person")[0][1]["email"] == "elena.voss@example.com"


def test_one_person_after_the_other_to_the_end(reminders):
    page = reminders()
    page.locator("#rem-review").click()
    page.locator("#behind [data-close=go-on]").click()  # the tracker is behind SAP
    page.locator("#rem-head h2").wait_for()
    head, parts = page.locator("#rem-head"), page.locator("#rem-parts")
    assert "Dana Whitlock" in head.inner_text()
    assert "rosa.lindgren@example.com" in head.inner_text()
    assert "Missing GR" in parts.inner_text() and "Part of Nimbus Cloud" in parts.inner_text()
    assert page.locator("iframe").count() == 0
    assert calls(page, "reminder_message") == []  # drawn from the list, not from the email

    # an invoice can still be left out here, and the manager
    parts.locator('[data-tick^="TP-6128|"]').click()
    assert calls(page, "set_ticks")[-1][1:] == [["TP-6128|917418"], False]
    head.locator("[data-cc]").click()
    assert "rosa.lindgren@example.com" not in head.inner_text()

    page.locator("#rem-open").click()
    page.get_by_text("Opened in Outlook. Press Send there.").wait_for()
    assert calls(page, "open_reminder") == [["open_reminder", "Dana Whitlock", False]]
    page.locator("#rem-sent").click()
    page.wait_for_function(
        "() => /1 of \\d/.test(document.getElementById('rem-progress').innerText)")
    assert "Dana Whitlock" not in head.locator("h2").inner_text()

    for _ in range(12):
        if page.locator("#rem-done").is_visible():
            break
        name = head.locator("h2").inner_text()
        if page.locator("#rem-skip").is_visible():
            page.locator("#rem-skip").click()
        elif page.locator("#rem-sent").is_visible():
            page.locator("#rem-sent").click()
        page.wait_for_function(
            "n => document.getElementById('rem-head').hidden ||"
            " document.querySelector('#rem-head h2').textContent !== n", arg=name)
    done = page.locator("#rem-done").inner_text()
    assert "reminded today" in done and "skipped" in done and "Back to the List" in done


def test_last_tick_can_go_back_on_one_person(reminders):
    page = reminders()
    person(page, "Hugo Lang").locator("[data-to]").click()
    box = page.locator("#rem-parts [data-tick]")
    box.click()
    assert page.locator("#rem-open").is_disabled()
    assert page.locator("#rem-head h2").inner_text() == "Hugo Lang"
    box.click()
    assert page.locator("#rem-open").is_enabled()


def test_directory_edit_undo_add_remove(reminders):
    page = reminders()
    page.get_by_role("button", name="Directory").click()
    row = page.locator('#dir-rows tr[data-name="Marcus Hale"]')
    field = row.locator("input").nth(2)
    field.fill("Owen Achterberg")
    field.press("Enter")
    page.wait_for_function("() => AP.mockCalls.some(c => c[0] === 'save_person')")
    assert calls(page, "save_person")[-1][1]["manager"] == "Owen Achterberg"
    page.wait_for_timeout(500)
    page.get_by_role("button", name="Undo").click()
    page.wait_for_function("() => AP.mockCalls.filter(c => c[0] === 'save_person').length === 2")
    assert calls(page, "save_person")[-1][1]["manager"] == "Rosa Lindgren"

    page.locator("#dir-add").click()
    page.locator("#new-name").fill("Ada <b>Test</b>")
    page.locator("#new-name").press("Enter")
    added = page.locator("#dir-rows tr").first
    page.wait_for_function("() => document.querySelectorAll('#dir-rows tr').length === 7")
    assert added.locator("input").first.input_value() == "Ada <b>Test</b>"
    assert page.locator("#dir-rows b").count() == 0
    added.locator("[data-remove]").click()
    page.wait_for_function("() => document.querySelectorAll('#dir-rows tr').length === 6")
    page.get_by_text("Ada <b>Test</b> removed").wait_for()
    page.get_by_role("button", name="Undo").click()
    page.wait_for_function("() => document.querySelectorAll('#dir-rows tr').length === 7")


def test_probably_sent_is_for_a_person_to_say(reminders):
    page = reminders("&probably")
    priya = person(page, "Priya Nair")
    assert "Probably Sent" in priya.inner_text()
    ready = page.evaluate("AP.remindersView.ready()")
    priya.locator("[data-to]").click()
    assert "Is it this reminder?" in page.locator("#rem-head").inner_text()
    page.locator("#rem-head").get_by_role("button", name="Not This One").click()
    page.locator("#rem-head").get_by_text("Opened in Outlook.").wait_for()
    assert calls(page, "mark_sent") == [["mark_sent", "Priya Nair", False]]
    assert page.evaluate("AP.remindersView.ready()") == ready


def test_settings_save_only_what_changed(reminders):
    page = reminders()
    page.locator('.s4-nav-rail [data-view="settings"]').click()
    page.locator("#set-sender").fill("not an address")
    page.locator("#set-sender").press("Tab")
    assert calls(page, "set_reminder_settings") == []
    page.locator("#set-sender").fill("ap@example.com")
    page.locator("#set-sender").press("Tab")
    page.locator("#set-name-0").fill("Ada Test")
    page.locator("#set-name-0").press("Tab")
    page.wait_for_function(
        "() => AP.mockCalls.filter(c => c[0] === 'set_reminder_settings').length === 2")
    assert [c[1] for c in calls(page, "set_reminder_settings")] == [
        {"sender": "ap@example.com"}, {"contacts": [{"name": "Ada Test", "email": ""}]}]


def test_unticking_a_person_moves_nobody(browser, tmp_path, monkeypatch):
    """On the real ``Api``, which makes the list anew after every tick."""
    from ap.app.bridge import Api
    from ap.app.selftest import refresh_once

    from .harness import SHIM, Harness

    for name in ("LOCALAPPDATA", "HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(tmp_path / "person"))
    api = Api(frameless=True, demo=True)
    with Harness(api, UI) as app:
        refresh_once(api)
        page = browser.new_page()
        page.add_init_script(path=str(SHIM))
        page.goto(app.url)
        page.wait_for_function("window.AP && AP.store.phase === 'ready' && !AP.store.refreshing")
        page.locator('.s4-nav-rail [data-view="reminders"]').click()
        page.locator("#rem-table [data-all]").first.wait_for()
        names = """[...document.querySelectorAll('#rem-table [data-all]')]
            .map(x => x.dataset.all)"""
        before = page.evaluate(names)
        for _ in range(2):  # a mixed box ticks all first, then none
            page.locator("#rem-table [data-all]").first.click()
            page.wait_for_timeout(400)
            assert page.evaluate(names) == before
        assert not any(r["on"] for r in next(
            p for p in api.reminders()["reminders"]["people"]
            if p["person"]["name"] == before[0])["rows"])
        page.close()


def behind(page):
    return page.evaluate("document.querySelector('#rem-behind-open b')?.textContent || ''")


def test_the_tracker_first_bar_and_question(reminders):
    page = reminders()
    before = behind(page)
    assert before.startswith("Update the Tracker for ")
    page.locator("#rem-review").click()
    box = page.locator("#behind")
    box.wait_for()
    assert box.locator("li").count() >= 1 and " to " in box.locator("li span").first.inner_text()
    page.keyboard.press("Escape")  # no answer: still on the list
    page.wait_for_function("!document.getElementById('behind').open")
    assert page.locator("#rem-list").is_visible()
    page.locator("#rem-review").click()  # asked once for the same invoices
    page.locator("#rem-send").wait_for()
    page.locator("#rem-back").click()
    assert behind(page) == before  # the bar stays
    page.locator("#rem-behind-open").click()
    page.locator('[data-view="today"]#today, section[data-view="today"]').first.wait_for()
    first = page.evaluate("AP.$('today-list').querySelector('[aria-selected=true]').dataset.value")
    assert first


def test_the_question_leads_on_or_to_today(reminders):
    page = reminders()
    page.locator("#rem-review").click()
    page.locator("#behind [data-close=go-on]").click()
    page.locator("#rem-send").wait_for()
    page = reminders()
    page.reload()
    page.locator('.s4-nav-rail [data-view="reminders"]').click()
    page.locator("#rem-table tbody").first.wait_for()
    page.locator("#rem-review").click()
    page.locator("#behind [data-close=today]").click()
    page.locator('section[data-view="today"]').wait_for()


def test_the_bar_goes_once_the_changes_are_done(reminders):
    page = reminders()
    page.evaluate("""async () => { for (const c of AP.store.pending().filter(c => c.sure))
        await AP.store.mark(c.key, 'done'); }""")
    page.wait_for_function("document.getElementById('rem-behind').hidden")


def test_on_the_real_demo_world(browser, tmp_path, monkeypatch):
    """The page on the real ``Api`` in demo mode: ticks and people are kept, Outlook stays shut."""
    from ap.app.bridge import Api
    from ap.app.selftest import refresh_once

    from .harness import SHIM, Harness

    for name in ("LOCALAPPDATA", "HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(tmp_path / "person"))
    api = Api(frameless=True, demo=True)
    with Harness(api, UI) as app:
        refresh_once(api)
        context = browser.new_context(viewport={"width": 1440, "height": 900})
        context.add_init_script(path=str(SHIM))
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(app.url)
        page.wait_for_function("window.AP && AP.store.phase === 'ready'", timeout=30_000)
        page.wait_for_function("() => !AP.store.refreshing", timeout=30_000)
        page.locator('.s4-nav-rail [data-view="reminders"]').click()
        page.locator("#rem-table [data-tick]").first.wait_for()
        rows = [r["id"] for p in api.reminders()["reminders"]["people"] for r in p["rows"]]
        assert page.locator("#rem-table [data-tick]").count() == len(rows)

        box = page.locator("#rem-table [data-tick]:checked").first
        ticked = box.get_attribute("data-tick")
        box.click()
        for _ in range(50):
            now = {r["id"]: r["on"] for p in api.reminders()["reminders"]["people"]
                   for r in p["rows"]}
            if not now[ticked]:
                break
            page.wait_for_timeout(100)
        assert not now[ticked]

        name = page.evaluate("""() => { const b = document.querySelector('[data-fix=email]');
            return b && b.dataset.name; }""")
        if name:  # the demo's directory may be empty at first
            page.locator("[data-fix=email]").first.click()
            page.locator(".am-rem-form input[name=email]").fill("someone@example.com")
            page.locator(".am-rem-form input[name=email]").press("Enter")
            page.locator(".am-rem-form").wait_for(state="detached")
            people = {p["person"]["name"]: p for p in api.reminders()["reminders"]["people"]}
            assert people[name]["person"]["email"] == "someone@example.com"
            page.evaluate("""n => [...document.querySelectorAll('[data-to]')]
                .find(b => b.dataset.to === n).click()""", name)
        else:
            page.locator("#rem-review").click()
        if page.locator("#behind").is_visible():  # the tracker is behind SAP
            page.locator("#behind [data-close=go-on]").click()
        page.locator("#rem-open").click()
        page.get_by_text("AP does not open Outlook here").wait_for()
        assert page.locator("#rem-open").inner_text() == "Open in Outlook"
        context.close()
        assert errors == [] and app.failures == []
