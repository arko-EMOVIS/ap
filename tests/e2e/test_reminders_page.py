"""The Reminders screen, People and Emails and the email text, on the real Python and the made-up
company. Outlook is a stand-in: nothing is ever opened or sent."""

from __future__ import annotations

import threading

import pytest

from ap import outlook
from ap.app.selftest import refresh_once
from ap.errors import APError
from ap.model import Person

from .harness import ANSWERED, at_rest

pytestmark = pytest.mark.e2e

NOBODY = "Theo Lindqvist"  # left without an address
BOSS = {"manager": "Rosa Lindgren", "manager_email": "rosa@example.com"}


@pytest.fixture
def opened(monkeypatch):
    """What would have been shown in Outlook."""
    seen: list = []
    monkeypatch.setattr(outlook, "open_message", lambda message, files, tag: seen.append(message))
    return seen


@pytest.fixture
def ready(app, page, opened):
    refresh_once(app.api)
    store = app.api._current().reminder_store
    for p in app.api.reminders()["reminders"]["people"]:
        name = p["person"]["name"]
        if name != NOBODY:
            email = f"{name.split()[0].lower()}@example.com"
            store.save_person(Person(name=name, email=email, **BOSS))
    page.goto(app.url)
    at_rest(app, page)
    page.locator('.s4-nav-rail [data-view="reminders"]').click()
    page.locator(".am-per").first.wait_for()
    return page


def people(app):
    return app.api.reminders()["reminders"]["people"]


def card(page, name):
    return page.locator(f'.am-per[data-name="{name}"]')


def open_card(page, name):
    card(page, name).locator(".am-per-name").click()
    card(page, name).locator("[data-tick]").first.wait_for()
    settle(page)  # it slides open: a click on something that still moves can miss
    return card(page, name)


def names(page):
    return page.locator(".am-per").evaluate_all("list => list.map(x => x.dataset.name)")


def saved(app, row_id):
    return next(r for p in people(app) for r in p["rows"] if r["id"] == row_id)


def settle(page):
    page.wait_for_timeout(600)
    page.wait_for_function(ANSWERED)  # what was saved is saved


def answer_tracker_question(page):
    box = page.locator("#behind")
    box.wait_for()
    box.locator("[data-close=go-on]").click()


def test_one_line_a_person_all_ticked_but_what_the_rules_hold_back(app, ready):
    page = ready
    assert page.locator(".am-per-body:not([hidden])").count() == 0
    for p in people(app):
        name = p["person"]["name"]
        box = card(page, name).locator("[data-all]")
        held = [r for r in p["rows"] if r["held"]]
        assert all(r["on"] != r["held"] for r in p["rows"])
        assert box.evaluate("b => b.indeterminate") == bool(held)
    one = open_card(page, "Marcus Hale")
    assert one.locator("[data-tick]").count() == len(people(app)[0]["rows"])
    assert "line-through" not in page.locator("#rem-people").evaluate(
        "x => [...x.querySelectorAll('*')].map(e => getComputedStyle(e).textDecorationLine).join()")


def test_a_tick_changes_in_place_and_nothing_moves(app, ready):
    page = ready
    before = names(page)
    one = open_card(page, "Priya Nair")
    open_card(page, "Dana Whitlock")
    box = one.locator("[data-tick]:checked").last
    row = box.get_attribute("data-tick")
    box.scroll_into_view_if_needed()
    box.evaluate("b => { b.dataset.same = '1'; }")
    where = page.evaluate("AP.$('rem-scroll').scrollTop")
    box.click()
    settle(page)
    box = one.locator(f'[data-tick="{row}"]')
    assert box.get_attribute("data-same") == "1" and not box.is_checked()  # not drawn again
    assert page.evaluate("AP.$('rem-scroll').scrollTop") == where and names(page) == before
    assert not saved(app, row)["on"]

    whole = card(page, "Priya Nair").locator("[data-all]")
    whole.click()  # everything that would be ticked by itself, again
    settle(page)
    assert saved(app, row)["on"]
    whole.click()  # then nothing
    settle(page)
    assert names(page) == before and "None selected" in card(page, "Priya Nair").inner_text()
    mine = next(p for p in people(app) if p["person"]["name"] == "Priya Nair")
    assert not any(r["on"] for r in mine["rows"])


def test_everyone_never_ticks_what_is_held_back(app, ready):
    page = ready
    page.locator("#rem-all").click()  # clear everyone
    settle(page)
    assert not any(r["on"] for p in people(app) for r in p["rows"])
    assert page.locator("#rem-open-all").get_attribute("aria-disabled") == "true"
    page.locator("#rem-all").click()
    settle(page)
    assert all(r["on"] != r["held"] for p in people(app) for r in p["rows"])


def test_a_range_with_shift_and_the_arrows(ready):
    page = ready
    boxes = open_card(page, "Priya Nair").locator("[data-tick]")
    boxes.nth(0).click()
    boxes.nth(3).click(modifiers=["Shift"])
    assert not any(boxes.nth(i).is_checked() for i in range(4))
    page.keyboard.press("ArrowDown")
    assert boxes.nth(4).evaluate("b => b === document.activeElement")


def test_a_tick_that_cannot_be_saved_comes_back(app, ready, monkeypatch):
    def refuse(*args, **kwargs):
        raise APError("locked", "The file is in use.")

    monkeypatch.setattr(app.api._current().reminder_store, "set_ticks", refuse)
    box = open_card(ready, "Priya Nair").locator("[data-tick]:checked").first
    box.click()
    ready.get_by_text("Not saved").first.wait_for()
    assert box.is_checked()


def test_one_press_opens_every_ticked_person(app, ready, opened, monkeypatch):
    page = ready
    real = outlook.open_message

    def one_fails(message, files, tag):
        if message.name == "Elena Voss":
            raise APError("outlook_error", "Outlook did not accept it.")
        real(message, files, tag)

    monkeypatch.setattr(outlook, "open_message", one_fails)
    sendable = [p["person"]["name"] for p in people(app)
                if not p["problem"] and any(r["on"] for r in p["rows"])]
    button = page.locator("#rem-open-all")
    assert button.inner_text() == f"Open {len(sendable)} in Outlook"
    button.click()
    answer_tracker_question(page)
    page.locator("#rem-result").get_by_text("Elena Voss: Outlook did not accept it.").wait_for()
    assert sorted(m.name for m in opened) == sorted(set(sendable) - {"Elena Voss"})
    assert "Opened today" in card(page, "Priya Nair").inner_text()
    assert "Opened today" not in card(page, "Elena Voss").inner_text()
    acts = [a["text"] for a in app.api.activity()["acts"]]
    assert acts == [f"Opened {len(sendable) - 1} reminders"]
    assert "sent" not in page.locator("#rem-people").inner_text().lower()


def test_one_person_alone_and_no_second_press_while_busy(app, ready, opened, monkeypatch):
    page = ready
    inside, go = threading.Event(), threading.Event()

    def slow(message, files, tag):
        opened.append(message)
        inside.set()
        assert go.wait(10)

    monkeypatch.setattr(outlook, "open_message", slow)
    one = open_card(page, "Priya Nair")
    one.locator("[data-one]").click()
    answer_tracker_question(page)
    assert inside.wait(10)
    one.locator("[data-one][aria-disabled=true]").wait_for()
    one.locator("[data-one]").click(force=True)
    page.locator("#rem-open-all").click(force=True)
    go.set()
    page.get_by_text("Opened the email for Priya Nair in Outlook").wait_for()
    assert [m.name for m in opened] == ["Priya Nair"]


def test_the_demo_never_opens_outlook(app, ready, opened):
    page = ready
    app.api.set_demo(True)
    refresh_once(app.api)
    page.reload()
    at_rest(app, page)
    app.api._current().reminder_store.save_person(
        Person(name="Priya Nair", email="priya@example.com"))
    page.evaluate("AP.store.load()")
    page.locator('.s4-nav-rail [data-view="reminders"]').click()
    page.locator("#rem-open-all[aria-disabled=false]").click()
    answer_tracker_question(page)
    page.get_by_text("AP does not open Outlook here").wait_for()
    assert opened == []


def test_the_manager_and_an_address_added_where_it_is_missing(app, ready, opened):
    page = ready
    theo = open_card(page, NOBODY)
    assert "No email address" in theo.inner_text()
    assert theo.locator("[data-one]").get_attribute("aria-disabled") == "true"
    theo.get_by_role("button", name="Add Email").click()
    field = theo.locator("input[name=email]")
    field.fill("not an address")
    field.press("Enter")
    assert field.is_visible()
    field.fill("theo@example.com")
    field.press("Enter")
    theo.locator("[data-one][aria-disabled=false]").wait_for()

    priya = open_card(page, "Priya Nair")
    priya.locator("[data-cc]").check(force=True)
    priya.locator("[data-one]").click()
    answer_tracker_question(page)
    page.get_by_text("Opened the email for Priya Nair").wait_for()
    assert opened[-1].cc == "rosa@example.com"


def test_the_tracker_first(app, ready, opened):
    page = ready
    assert "SAP is ahead of the tracker" in page.locator("#rem-behind").inner_text()
    open_card(page, "Priya Nair").locator("[data-one]").click()
    box = page.locator("#behind")
    box.wait_for()
    assert " to " in box.locator("li span").first.inner_text()
    page.keyboard.press("Escape")
    settle(page)
    assert opened == []
    card(page, "Priya Nair").locator("[data-one]").click()  # asked once for the same invoices
    page.get_by_text("Opened the email for Priya Nair").wait_for()
    page.locator("#rem-behind-open").click()
    page.locator('section[data-view="today"]').wait_for()


def test_find_need_a_look_and_pending_approval(ready):
    page = ready
    page.locator("#rem-find").fill("priya")
    assert [n for n in names(page) if n != " check"] == ["Priya Nair"]
    page.locator("#rem-find").fill("nothing like this")
    page.locator("#rem-none").get_by_text("No Results").wait_for()
    page.locator("#rem-find").fill("")
    page.locator('.am-per[data-name=" check"] .am-per-name').click()
    assert page.locator('.am-per[data-name=" check"] [data-tick]').count() == 0
    page.locator("#rem-expand").click()
    settle(page)
    before = page.locator("#rem-people .am-rem-row").count()
    page.locator("#rem-pa").check(force=True)
    page.wait_for_function(
        "n => document.querySelectorAll('#rem-people .am-rem-row').length > n", arg=before)


def test_people_and_emails_edit_undo_add_remove(app, ready):
    page = ready
    page.locator(".am-rem-bar [data-page-open=directory]").click()
    row = page.locator('#dir-rows tr[data-name="Priya Nair"]')
    field = row.locator("input").nth(2)
    field.fill("Owen Achterberg")
    field.press("Enter")
    settle(page)
    page.locator(".s4-snackbar-action").last.click()
    settle(page)
    assert field.input_value() == "Rosa Lindgren"
    count = page.locator("#dir-rows tr").count()
    page.locator("#dir-add").click()
    page.locator("#new-name").fill("Ada <b>Test</b>")
    page.locator("#new-name").press("Enter")
    page.wait_for_function("n => document.querySelectorAll('#dir-rows tr').length === n + 1",
                           arg=count)
    assert page.locator("#dir-rows b").count() == 0
    page.locator('#dir-rows tr[data-name="Ada <b>Test</b>"] [data-remove]').click()
    page.wait_for_function("n => document.querySelectorAll('#dir-rows tr').length === n",
                           arg=count)


def settings_of(app):
    return app.api.reminders()["reminders"]["settings"]


def test_the_email_text(app, ready):
    page = ready
    page.locator("#rem-text").click()
    greeting = page.locator("#mail-greeting")
    greeting.wait_for()
    assert page.locator("#mail-intro").evaluate("t => t.offsetHeight") > 30
    assert page.locator("#mail-reset").get_attribute("aria-disabled") == "true"
    page.wait_for_function("() => AP.$('mail-view').srcdoc.includes('Hello ')")

    greeting.fill("Hi  there")
    greeting.evaluate("t => t.setSelectionRange(3, 3)")
    page.locator('[data-hole="FirstName"]').click()
    page.locator("#mail-saved", has_text="Saved").wait_for()
    assert settings_of(app)["greeting"] == "Hi {FirstName} there"
    page.wait_for_function("() => /Hi \\w+ there/.test(AP.$('mail-view').srcdoc)")

    greeting.fill("Hello {Frist},")
    assert "{Frist} is not a placeholder" in page.locator('[data-field="greeting"]').inner_text()
    page.locator('[data-reset="greeting"]').click()
    settle(page)
    assert settings_of(app)["greeting"] == "Hello {FirstName},"
    page.get_by_role("button", name="Undo", exact=True).last.click()
    settle(page)
    assert settings_of(app)["greeting"] == "Hello {Frist},"
    page.locator("#mail-reset").click()
    settle(page)
    assert settings_of(app)["greeting"] == "Hello {FirstName},"


def test_words_that_were_not_saved_stay_in_the_box(app, ready):
    page = ready
    page.locator("#rem-text").click()
    greeting = page.locator("#mail-greeting")
    greeting.wait_for()
    page.evaluate("""() => { window.real = AP.api.set_reminder_settings;
        AP.api.set_reminder_settings = async () => ({ error: { code: 'x', message: 'No' } }); }""")
    greeting.fill("Good morning {FirstName},")
    greeting.press("Tab")
    page.locator("#mail-saved", has_text="Not saved").wait_for()
    settle(page)
    assert greeting.input_value() == "Good morning {FirstName},"
    page.evaluate("AP.api.set_reminder_settings = real")
    page.evaluate("window.dispatchEvent(new Event('blur'))")  # the next save has them too
    page.locator("#mail-saved", has_text="Saved").wait_for()
    settle(page)
    assert settings_of(app)["greeting"] == "Good morning {FirstName},"


def test_the_reminders_own_settings(app, ready):
    page = ready
    page.evaluate("AP.settings.show('reminders')")
    sender = page.locator("#set-sender")
    sender.fill("not an address")
    sender.press("Tab")
    settle(page)
    assert settings_of(app)["sender"] == ""
    sender.fill("ap@example.com")
    sender.press("Tab")
    page.locator("#set-pa").check(force=True)
    settle(page)
    assert settings_of(app)["sender"] == "ap@example.com"
    assert settings_of(app)["pending_approval"] is True


HOLD = """() => { const real = AP.api.set_reminder_settings; window.held = []; window.asked = [];
    AP.api.set_reminder_settings = c => { asked.push(c);
        return real(c).then(r => new Promise(ok => {
        const no = { error: { code: 'x', message: 'No' } };
        held.push(() => ok(window.refuse ? no : r)); })); }; }"""


def test_a_setting_stays_as_set_while_an_earlier_one_is_saved(app, ready):
    page = ready
    page.evaluate("AP.settings.show('reminders')")
    page.evaluate(HOLD)  # every answer waits until it is let go
    page.locator("#set-sender").fill("ap@example.com")
    page.locator("#set-sender").press("Tab")
    page.wait_for_function("held.length === 1")
    box = page.locator("#set-pa")
    box.check(force=True)
    page.wait_for_timeout(200)
    assert page.evaluate("asked.length") == 1  # one after the other: their order is certain
    page.evaluate("held[0]()")
    page.wait_for_function("held.length === 2")
    assert box.is_checked()
    page.evaluate("held[1]()")
    page.wait_for_timeout(200)
    assert box.is_checked() and settings_of(app)["pending_approval"] is True
    assert settings_of(app)["sender"] == "ap@example.com"
    # refused: the page shows what the file has
    page.evaluate("window.refuse = true")
    page.evaluate("""() => { const real = AP.api.set_reminder_settings;
        AP.api.set_reminder_settings = c => real({}); }""")
    page.locator("#set-cc").fill("boss@example.com")
    page.locator("#set-cc").press("Tab")
    box.uncheck(force=True)
    page.wait_for_function("held.length === 3")
    page.evaluate("held[2]()")
    page.wait_for_function("held.length === 4")
    page.evaluate("held[3]()")
    page.wait_for_function("document.getElementById('set-pa').checked")
    page.wait_for_function("document.getElementById('set-cc').value === ''")


def test_undo_of_the_default_text_right_after_typing(app, ready):
    page = ready
    page.locator("#rem-text").click()
    greeting = page.locator("#mail-greeting")
    greeting.wait_for()
    # the answer to the first save is slower than the answer to the second
    page.evaluate("""() => { const real = AP.api.set_reminder_settings; let n = 0;
        AP.api.set_reminder_settings = c => { const wait = n++ ? 0 : 500;
            return real(c).then(r => new Promise(ok => setTimeout(() => ok(r), wait))); }; }""")
    greeting.fill("Hello {Frist},")
    page.locator('[data-reset="greeting"]').click()
    page.wait_for_timeout(1000)
    settle(page)
    assert settings_of(app)["greeting"] == "Hello {FirstName},"
    page.get_by_role("button", name="Undo", exact=True).last.click()
    settle(page)
    assert settings_of(app)["greeting"] == "Hello {Frist},"
    assert greeting.input_value() == "Hello {Frist},"


def test_an_address_is_kept_when_ap_closes_while_it_is_typed(app, ready):
    page = ready
    page.evaluate("AP.settings.show('reminders')")
    copy = page.locator("#set-cc")
    copy.fill("half typed")
    page.evaluate("window.dispatchEvent(new Event('blur'))")
    settle(page)
    assert settings_of(app)["cc"] == ""  # not an address yet: not saved, and nothing in the way
    copy.fill("boss@example.com")
    page.evaluate("window.dispatchEvent(new Event('blur'))")
    settle(page)
    assert settings_of(app)["cc"] == "boss@example.com"
    assert page.evaluate("document.activeElement.id") == "set-cc"
    assert copy.input_value() == "boss@example.com"


def test_people_and_emails_opens_alone_from_anywhere(ready):
    """Opened over another page, two screens once stood on top of each other."""
    page = ready
    seen = """() => [...document.querySelectorAll('.s4-subpage, .s4-view')]
        .filter(e => e.offsetParent).map(e => e.dataset.page || e.dataset.view).join()"""
    page.wait_for_function("AP.remindersView.loaded()")
    page.evaluate("AP.go('today')")
    page.wait_for_function(f"({seen})() === 'today'")
    page.evaluate("AP.open('invoice', AP.store.snap.invoices[0].id)")
    page.locator("#invoice-work h2").wait_for()
    page.wait_for_timeout(600)
    page.evaluate("AP.remindersView.directory()")
    page.locator("#dir-find").wait_for()
    page.wait_for_function(f"({seen})() === 'directory'")
    page.evaluate("AP.go('metrics')")
    page.wait_for_function(f"({seen})() === 'metrics'")


def test_a_person_is_chosen_for_what_needs_review(app, ready):
    page = ready
    page.locator('.am-per[data-name=" check"] .am-per-name').click()
    button = page.locator("[data-assign]").first
    row = button.get_attribute("data-assign")
    button.click()
    page.locator("#picker-find").fill("marcus")
    page.keyboard.press("Enter")
    page.locator(".s4-snackbar", has_text="Assigned to Marcus Hale").wait_for()
    mine = card(page, "Marcus Hale").locator(f'[data-unassign="{row}"]')
    mine.wait_for()
    (marcus,) = (p for p in people(app) if p["person"]["name"] == "Marcus Hale")
    assert [r["on"] for r in marcus["rows"] if r["id"] == row] == [True]
    mine.click()
    page.locator(f'[data-assign="{row}"]').wait_for()

    # and from History, whatever came after it
    page.evaluate("AP.go('history')")
    page.locator("[data-undo]").first.wait_for()


def test_an_invoice_whose_vendor_is_not_in_sap(app, ready):
    page = ready
    rows = next(p for p in people(app) if p["person"]["name"] == "Dana Whitlock")["rows"]
    one = open_card(page, "Dana Whitlock")
    assert rows[0]["missing"] == "VENDOR"
    first = one.locator("[data-tick]").first.locator("xpath=ancestor::tr")
    assert "Vendor Setup" in first.inner_text() and first.locator("[data-tick]").is_checked()
    assert "1 vendor setup" in card(page, "Dana Whitlock").inner_text()

    page.evaluate("id => AP.open('invoice', id)", rows[0]["invoice_id"])
    page.wait_for_selector("#invoice-work .am-road")
    text = page.locator("#invoice-work").inner_text()
    assert text.count("Vendor needs to be set up in SAP") == 1 and "vendor ID" not in text
    here = page.locator("#invoice-work .am-road [aria-current=step]")
    assert here.inner_text() == "Vendor Set Up"


def test_saved_is_said_only_when_the_newest_words_are(app, ready):
    page = ready
    page.locator("#rem-text").click()
    page.locator("#mail-greeting").wait_for()
    page.evaluate("""() => {
      window.answers = [];
      const real = AP.api.set_reminder_settings;
      const hold = r => new Promise(ok => answers.push(() => ok(r)));
      AP.api.set_reminder_settings = c => real(c).then(hold);
    }""")
    page.locator("#mail-greeting").fill("Hi")
    page.wait_for_function("answers.length === 1")
    page.locator("#mail-greeting").fill("Hi there")
    page.wait_for_timeout(900)  # its save has begun, and waits for the first
    page.evaluate("answers[0]()")
    page.wait_for_function("answers.length === 2")
    page.wait_for_timeout(200)
    assert page.locator("#mail-saved").inner_text() == ""
    page.evaluate("answers[1]()")
    page.locator("#mail-saved", has_text="Saved").wait_for()
    assert settings_of(app)["greeting"] == "Hi there"
