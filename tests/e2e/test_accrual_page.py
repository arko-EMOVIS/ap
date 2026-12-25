"""Accrual in the page: opening, ticking, a coding, an amount, a split, the month, copy and keys."""

from __future__ import annotations

import json
import re
import time
from datetime import date

import pytest
from playwright.sync_api import expect

from ap.accrual_desk import default_month, month_name, shifted
from ap.errors import APError

M = default_month(date.today())


@pytest.fixture
def screen(app, page):
    page.set_viewport_size({"width": 1536, "height": 912})
    page.goto(app.url)
    page.wait_for_function("window.AP && AP.store.phase === 'ready'", timeout=30_000)
    page.wait_for_function("!AP.store.refreshing", timeout=60_000)
    page.keyboard.press("Control+8")
    expect(page.locator(".am-acc-row").first).to_be_visible(timeout=20_000)
    return page


def month(app) -> dict:
    return app.api.accrual(None)["accrual"]


def data(app, number: str) -> dict:
    (r,) = [r for r in month(app)["rows"] if r["number"] == number]
    return r


def row(page, number: str):
    return page.locator(".am-acc-row").filter(has=page.get_by_text(number, exact=True))


def total(page, company: str):
    return page.locator(".am-acc-group", has_text=company).locator(".s4-num").last


def money(n: float) -> str:
    return f"{n:,.2f}"


def plain(app) -> dict:
    """An invoice with two codings to select from, and one line."""
    return next(r for r in month(app)["rows"] if r["on"] and len(r["lines"]) == 1
                and len(r["lines"][0]["options"]) == 2 and r["match"] == "Matched")  # fmt: skip


def test_the_month_by_company_with_its_totals(app, screen):
    expect(screen.locator("#acc-month")).to_have_text(month_name(M))
    a = month(app)
    for t in a["totals"]:
        sign = {"USD": "$", "CAD": "CAD$"}[t["currency"]]
        expect(total(screen, t["company"])).to_have_text(sign + money(t["to_accrue"]))
    on = sum(r["on"] for r in a["rows"])
    expect(screen.locator('#acc-show [value="on"]')).to_have_text(f"Accrue{on}")
    expect(screen.locator("#acc-detail")).to_be_hidden()
    assert screen.locator('.s4-nav-item[data-view="accrual"] .am-count').count() == 0


def test_a_tick_changes_the_total_and_undo_takes_it_back(app, screen):
    was = total(screen, "1280").inner_text()
    row(screen, "HF34544").locator(".s4-checkbox").click()
    expect(total(screen, "1280")).not_to_have_text(was)
    screen.wait_for_function("!AP.store.saving")
    now = next(t["to_accrue"] for t in month(app)["totals"] if t["company"] == "1280")
    expect(total(screen, "1280")).to_have_text("$" + money(now))
    assert not data(app, "HF34544")["on"]
    expect(screen.locator("#acc-detail")).to_be_hidden()
    screen.keyboard.press("u")
    expect(total(screen, "1280")).to_have_text(was)
    assert data(app, "HF34544")["on"]
    assert not screen.evaluate("AP.store.refreshing")  # the tracker is not read again for it
    screen.evaluate("AP.go('history')")
    expect(screen.locator(".am-hist-row", has_text="HF34544").first).to_be_visible()


def test_another_coding_is_one_click_and_restore_another(app, screen):
    r = plain(app)
    row(screen, r["number"]).click()
    options = screen.locator(".am-acc-option")
    expect(options).to_have_count(2)
    expect(options.nth(0)).to_have_attribute("aria-pressed", "true")
    options.nth(1).click()
    expect(options.nth(1)).to_have_attribute("aria-pressed", "true")  # and it did not move
    expect(options).to_have_count(2)
    want = r["lines"][0]["options"][1]["coding"]
    assert data(app, r["number"])["lines"][0]["coding"] == want
    expect(row(screen, r["number"])).to_contain_text(want["gl"])
    screen.locator("[data-acc-restore]").click()
    expect(options.nth(0)).to_have_attribute("aria-pressed", "true")


def test_a_coding_typed_for_one_without(app, screen):
    r = next(r for r in month(app)["rows"] if r["on"] and r["match"] == "No Match")
    screen.locator('#acc-show [value="check"]').click()
    row(screen, r["number"]).click()
    screen.get_by_role("button", name="Other Coding").click()
    screen.keyboard.type("<b>")
    screen.keyboard.press("Enter")
    expect(screen.get_by_text("That GL is not valid.")).to_be_visible()
    expect(screen.locator("#acc-gl")).to_have_value("<b>")  # still there to correct
    screen.locator("#acc-gl").fill("604000")
    screen.locator("#acc-cost").fill(f"{r['company']}-300001")
    screen.keyboard.press("Enter")
    expect(screen.locator(".am-acc-option[aria-pressed=true]")).to_contain_text("604000 /")
    got = data(app, r["number"])["lines"][0]["coding"]
    assert (got["gl"], got["wbs"]) == ("604000", f"{r['company']}-300001")
    expect(row(screen, r["number"])).to_be_visible()  # it stays while it is open
    screen.keyboard.press("Escape")
    expect(row(screen, r["number"])).to_have_count(0)


def test_an_amount_typed_and_taken_back(app, screen):
    r = plain(app)
    row(screen, r["number"]).click()
    field = screen.locator("#acc-amount")
    expect(field).to_have_value(money(r["to_accrue"]))
    field.fill("abc")
    field.press("Enter")
    expect(screen.locator('.am-acc-amounts [data-error^="Enter an amount"]')).to_be_visible()
    field.fill("1,000.25")
    field.press("Enter")
    expect(row(screen, r["number"]).locator(".am-acc-to")).to_have_text("1,000.25")
    assert data(app, r["number"])["to_accrue"] == 1000.25
    screen.locator("#acc-amount-back").click()
    expect(field).to_have_value(money(r["to_accrue"]))


def test_a_gr_that_came_after_a_typed_amount_is_said(app, screen):
    r = data(app, "HT59343")
    assert r["gr"] > 0 and r["match"] == "Matched"
    row(screen, "HT59343").click()
    screen.locator("#acc-amount").fill("5,000")
    screen.keyboard.press("Enter")
    expect(row(screen, "HT59343").locator(".am-acc-to")).to_have_text("5,000.00")
    screen.wait_for_function("!AP.store.saving")
    file = app.api._current().folders.data / "ap-accrual.json"
    raw = json.loads(file.read_text(encoding="utf-8"))
    (one,) = raw["months"][M].values()
    kept = one["choice"]
    assert kept["gr_was"] == r["gr"]
    kept["gr_was"] = 0  # as if it was typed before that GR
    file.write_text(json.dumps(raw), encoding="utf-8")
    screen.evaluate("AP.store.reload()")
    expect(row(screen, "HT59343")).to_contain_text("Check")
    expect(row(screen, "HT59343").locator(".am-acc-to")).to_have_text(money(r["to_accrue"]))
    expect(screen.locator("#acc-work .am-warn, #acc-work .am-acc-reason").filter(
        has_text="GR in SAP was $0.00 when you chose")).to_be_visible()  # fmt: skip
    expect(screen.locator('#acc-amount')).to_have_value(money(r["to_accrue"]))


def test_a_split_has_to_add_up_and_shows_its_lines(app, screen):
    r = plain(app)
    row(screen, r["number"]).click()
    screen.locator("#acc-split").click()
    screen.locator("#acc-s-amount-0").fill("1")
    expect(screen.locator("#acc-s-left")).to_contain_text(money(r["to_accrue"] - 1) + " left")
    screen.locator("#acc-s-save").click()
    expect(screen.locator("#acc-s-problem")).not_to_be_empty()
    screen.locator("#acc-s-gl-1").fill("616000")
    screen.locator("#acc-s-cost-1").fill("E999999001")
    screen.locator("#acc-s-amount-1").focus()  # takes what is left
    expect(screen.locator("#acc-s-left")).to_contain_text("Adds up")
    screen.locator("#acc-s-save").click()
    parts = screen.locator(f'.am-acc-part[data-of="{r["id"]}"]')
    expect(parts).to_have_count(2)
    expect(parts.nth(1)).to_contain_text("E999999001")
    now = data(app, r["number"])
    assert [x["amount"] for x in now["lines"]] == [1, round(r["to_accrue"] - 1, 2)]
    screen.locator("#acc-unsplit").click()
    expect(parts).to_have_count(0)


def test_the_parts_of_a_shared_invoice(app, screen):
    r = data(app, "5990001234")
    live = [x for x in r["lines"] if x["amount"]]
    expect(screen.locator(f'.am-acc-part[data-of="{r["id"]}"]')).to_have_count(len(live))
    row(screen, "5990001234").click()
    expect(screen.locator(".am-acc-fold")).to_have_count(len(r["lines"]))
    screen.locator(".am-acc-fold").nth(1).click()
    screen.locator(".am-acc-option").nth(1).click()
    expect(screen.locator(".am-acc-option").nth(1)).to_have_attribute("aria-pressed", "true")
    now = data(app, "5990001234")
    assert now["lines"][1]["coding"] == r["lines"][1]["options"][1]["coding"]
    assert now["to_accrue"] == r["to_accrue"]


def test_left_out_has_the_reason_and_one_can_be_added(app, screen):
    screen.locator('#acc-show [value="out"]').click()
    out = next(r for r in month(app)["rows"] if r["left_out"] == "full_gr")
    expect(row(screen, out["number"])).to_contain_text(out["reason"])
    screen.locator("#acc-add-open").click()
    ids = {r["id"] for r in month(app)["rows"]}
    snap = app.api.snapshot()["snapshot"]
    other = next(i for i in snap["invoices"] if i["stage"] == "paid" and i["id"] not in ids)
    number = str(other["number"])
    screen.keyboard.type(f"{other['vendor']} {number}")
    expect(screen.locator("#acc-add [data-pick]").first).to_contain_text(number)
    screen.keyboard.press("Enter")
    expect(row(screen, number)).to_be_visible()
    expect(screen.locator("#acc-detail")).to_contain_text(number)
    assert data(app, number)["on"]


def test_another_month(app, screen):
    screen.locator("#acc-month").click()
    before = shifted(M, -2)
    screen.locator(f'#acc-months [data-month="{before}"]').click()
    expect(screen.locator("#acc-month")).to_have_text(month_name(before))
    want = sum(r["on"] for r in app.api.accrual(before)["accrual"]["rows"])
    expect(screen.locator('#acc-show [value="on"]')).to_have_text(f"Accrue{want}")
    screen.keyboard.press("Control+e")
    expect(screen.locator("#export-name")).to_have_value(f"Accrual {month_name(before)}.xlsx")


def test_copy_table_and_export(app, screen):
    screen.context.grant_permissions(["clipboard-read", "clipboard-write"])
    screen.locator("#acc-copy").click()
    want = app.api.accrual_table(M)
    expect(screen.get_by_text(f"{want['lines']} lines copied")).to_be_visible()
    text = screen.evaluate("navigator.clipboard.readText()")
    assert text.splitlines() == want["text"].splitlines()
    kinds = screen.evaluate("navigator.clipboard.read().then(a => a[0].types)")
    assert "text/html" in kinds
    screen.keyboard.press("Control+e")
    expect(screen.locator("#export-count")).to_contain_text(re.compile("have no coding"))
    screen.keyboard.press("Enter")
    expect(screen.locator("#export")).to_be_hidden()
    folder = app.api._current().folders.data / "Exports"
    assert (folder / f"Accrual {month_name(M)}.xlsx").is_file()


def slow(app, monkeypatch, seconds=0.6):
    """Saving a choice takes a while."""
    ws = app.api._current()
    real = ws.choose_accrual

    def later(*args):
        time.sleep(seconds)
        return real(*args)

    monkeypatch.setattr(ws, "choose_accrual", later)


def copied(screen) -> list[list[str]]:
    expect(screen.get_by_text(re.compile("lines copied")).first).to_be_visible(timeout=15_000)
    text = screen.evaluate("navigator.clipboard.readText()")
    return [x.split("\t") for x in text.splitlines()]


def test_copy_waits_for_what_was_just_typed(app, screen, monkeypatch):
    screen.context.grant_permissions(["clipboard-read", "clipboard-write"])
    number = plain(app)["number"]
    slow(app, monkeypatch)
    row(screen, number).click()
    screen.locator("#acc-amount").fill("1,000.25")
    screen.locator("#acc-copy").click()
    (line,) = [x for x in copied(screen) if x[3] == number]
    assert line[7] == "1000.25"


def test_copy_and_export_wait_for_an_untick(app, screen, monkeypatch):
    screen.context.grant_permissions(["clipboard-read", "clipboard-write"])
    on = sum(r["on"] for r in month(app)["rows"])
    slow(app, monkeypatch)
    row(screen, "HF34544").locator(".s4-checkbox").click()
    screen.locator("#acc-copy").click()
    assert not [x for x in copied(screen) if x[3] == "HF34544"]
    row(screen, "KC46060").locator(".s4-checkbox").click()
    screen.keyboard.press("Control+e")
    expect(screen.locator("#export-count")).to_contain_text(f"{on - 2} invoices", timeout=15_000)


def test_a_failure_is_said_and_the_tick_goes_back(app, screen, monkeypatch):
    ws = app.api._current()

    def fails(*_):
        raise APError("not_ready", "AP is reading the tracker. Try again in a moment.")

    with monkeypatch.context() as m:
        m.setattr(ws, "choose_accrual", fails)
        m.setattr(ws, "accrual_page", fails)
        row(screen, "HF34544").locator(".s4-checkbox").click()
        notes = screen.locator("#acc-notes")
        expect(notes).to_contain_text("Not up to date. AP is reading the tracker.")
        expect(row(screen, "HF34544").locator("input")).to_be_checked()
        assert data_of(screen, "HF34544")
    notes.get_by_role("button", name="Try Again").click()
    expect(notes).to_be_empty()


def data_of(screen, number: str) -> bool:
    return row(screen, number).get_attribute("data-off") == "false"


@pytest.mark.parametrize("months", [(-2,), (-1, -3, -2)])
def test_the_last_wanted_month_always_arrives(app, screen, monkeypatch, months):
    slow(app, monkeypatch, 0.4)
    tick = row(screen, "HF34544").locator(".s4-checkbox")
    tick.click()
    screen.evaluate("AP.emit('data')")
    tick.click()
    for by in months:
        screen.evaluate("""m => document.querySelector('#acc-months').dispatchEvent(
            new CustomEvent('s4-select', {detail: {item: {dataset: {month: m}}}}))""",
            shifted(M, by))  # fmt: skip
        screen.wait_for_timeout(100)
    expect(screen.locator("#acc-month")).to_have_text(month_name(shifted(M, -2)))
    want = sum(r["on"] for r in app.api.accrual(shifted(M, -2))["accrual"]["rows"])
    expect(screen.locator('#acc-show [value="on"]')).to_have_text(f"Accrue{want}", timeout=15_000)
    screen.wait_for_function("!AP.store.saving")
    assert data(app, "HF34544")["on"]


def test_the_keys(app, screen):
    rows = screen.locator(".am-acc-row")
    ids = rows.evaluate_all("a => a.map(e => e.dataset.id)")

    def at(n: int) -> None:
        screen.wait_for_function("id => document.activeElement.dataset.id === id", arg=ids[n])

    screen.keyboard.press("ArrowDown")
    screen.keyboard.press("ArrowDown")
    at(1)
    screen.keyboard.press("Enter")
    expect(screen.locator("#acc-detail")).to_be_visible()
    screen.keyboard.press("ArrowDown")
    at(2)
    expect(rows.nth(2)).to_have_attribute("aria-selected", "true")
    screen.keyboard.press("Space")
    expect(rows.nth(2).locator("input")).not_to_be_checked()
    screen.keyboard.press("Space")
    expect(rows.nth(2).locator("input")).to_be_checked()
    screen.keyboard.press("Escape")
    expect(screen.locator("#acc-detail")).to_be_hidden()
    at(2)


@pytest.mark.parametrize("size", [(1280, 752), (1536, 912), (1920, 1032), (2560, 1392)])
def test_an_open_invoice_leaves_the_table_whole(app, screen, size):
    screen.set_viewport_size({"width": size[0], "height": size[1]})
    row(screen, "HF34544").click()
    expect(screen.locator("#acc-detail")).to_be_visible()
    table = "document.querySelector('#acc-table')"
    screen.wait_for_function(f"{table}.scrollWidth <= {table}.clientWidth")
    assert screen.locator(".am-acc-vendor > span[data-tooltip]").count() == 0  # none is cut
    cut = screen.locator(".am-acc-w1.am-acc-text > span[data-tooltip]").all_inner_texts()
    assert all("," in text for text in cut)  # only several PO numbers together


def test_the_headings_line_up_with_their_amounts(app, screen):
    for name in ("am-acc-amount", "am-acc-to"):
        ends = screen.evaluate("""c => ['thead th.', 'tbody .am-acc-row td.'].map(s => {
            const x = document.querySelector('#acc-table ' + s + c);
            return x.getBoundingClientRect().right - parseFloat(getComputedStyle(x).paddingRight);
        })""", name)
        assert abs(ends[0] - ends[1]) < 1


def test_what_is_cut_has_a_tooltip(app, screen):
    screen.set_viewport_size({"width": 1280, "height": 752})
    row(screen, "HF34544").click()
    cost = row(screen, "HF-30560").locator(".am-acc-cost > span")
    expect(cost).to_have_attribute("data-tooltip", cost.inner_text())


def test_a_small_window_shows_one_at_a_time(app, screen):
    screen.set_viewport_size({"width": 1000, "height": 700})
    row(screen, "HF34544").click()
    expect(screen.locator("#acc-detail")).to_be_visible()
    expect(screen.locator("#acc-table")).to_be_hidden()
    screen.locator("#acc-close").click()
    expect(screen.locator("#acc-table")).to_be_visible()
