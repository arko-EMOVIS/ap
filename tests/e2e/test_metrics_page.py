"""Metrics in the page: the numbers are Python's, and what is not known yet is never a 0%."""

from __future__ import annotations

import pytest

from .test_smoke import ready

pytestmark = pytest.mark.e2e


def pane(page, name):
    return page.locator(f'#metrics-dash > [aria-label="{name}"]')


def test_the_dashboard_is_one_screen_of_charts(app, page):
    page.set_viewport_size({"width": 1920, "height": 1040})
    metrics = ready(app, page)["metrics"]
    period = metrics["periods"][0]
    page.evaluate("AP.go('metrics')")
    for chart in ("m-flow", "m-days", "m-age"):
        page.wait_for_selector(f"#{chart} svg")
    page.wait_for_timeout(600)
    box = "(() => { const e = document.querySelector('#metrics-dash');"
    assert page.evaluate(box + " return e.scrollHeight - e.clientHeight; })()") <= 1

    top = pane(page, "Key numbers").inner_text()
    assert str(sum(s["count"] for s in metrics["stages"])) in top
    first = period["everyone"]["po_first"]
    assert f"{first['yes']} of {first['of']}" in top

    waits = {
        p["name"]: n
        for p in period["people"]
        if (n := sum(w["missing"] in ("PO", "PA", "GR") for w in p["waiting"]))
    }
    rows = pane(page, "Invoices by Owner").locator(".am-bars > li")
    shown = dict(
        rows.evaluate_all(
            "x => x.map(r => [r.querySelector('.am-link').textContent,"
            " +r.querySelector('.am-bars-value b').textContent])"
        )
    )
    assert shown == waits and list(shown.values()) == sorted(waits.values(), reverse=True)
    rates = pane(page, "PO Before the Invoice").locator(".am-bars-value b").all_inner_texts()
    assert rates == sorted(rates, key=lambda t: int(t.rstrip("%")))

    page.click("#metrics-period")
    page.click('[data-period="3"]')
    page.wait_for_function(
        "document.querySelector('#metrics-period').textContent.includes('3 Months')"
    )
    page.wait_for_selector("#m-flow svg")


def test_a_name_opens_the_person(app, page):
    snapshot = ready(app, page)
    marcus = next(
        p for p in snapshot["metrics"]["periods"][0]["people"] if p["name"] == "Marcus Hale"
    )
    page.evaluate("AP.go('metrics')")
    page.locator('#metrics-dash [data-page-id="Marcus Hale"]').first.click()
    work = page.locator("#person-work")
    work.locator('section[aria-label="Waiting Now"]').wait_for()
    waiting = work.locator('section[aria-label="Waiting Now"] tbody tr')
    assert waiting.count() == len(marcus["waiting"])
    page.evaluate("""() => { window.copied = '';
        S4.copy.write = async t => { window.copied = String(t); return true; }; }""")
    page.click("#person-copy")
    page.wait_for_function("copied !== ''")
    first = marcus["po_first"]
    assert (
        f"{first['of'] - first['yes']} of {first['of']} invoices were received without a PR or PO"
        in page.evaluate("copied")
    )
    work.locator("[data-page-open=invoice]").first.click()
    page.wait_for_selector('.s4-subpage[data-page="invoice"]:not([hidden])')


def test_the_first_day(app, page):
    (app.api._current().folders.data / "ap-progress.json").unlink()
    snapshot = ready(app, page)
    assert snapshot["metrics"]["watched_since"] == snapshot["run"]["today"]
    page.evaluate("AP.go('metrics')")
    text = page.locator("#metrics-dash").inner_text()
    assert "Since " in text and "NaN" not in text and "undefined" not in text
    assert "0%" not in pane(page, "PO Before the Invoice").inner_text()
