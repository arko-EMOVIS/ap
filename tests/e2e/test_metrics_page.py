"""Metrics in the page: the numbers are Python's, and what is not known yet is never a 0%."""

from __future__ import annotations

from .test_smoke import ready


def person(snapshot: dict, name: str) -> dict:
    return next(p for p in snapshot["metrics"]["periods"][0]["people"] if p["name"] == name)


def test_people_invoices_and_vendors(app, page):
    snapshot = ready(app, page)
    page.evaluate("AP.go('metrics')")
    rows = page.locator("#metrics-rows tr")
    people = snapshot["metrics"]["periods"][0]["people"]
    assert rows.count() == len(people)
    page.click('#metrics-rows tr[data-person="Marcus Hale"]')
    marcus = person(snapshot, "Marcus Hale")
    first = marcus["po_first"]
    side = page.locator("#metrics-person")
    assert (
        f"no PR or PO for {first['of'] - first['yes']} of {first['of']} invoices"
        in side.inner_text()
    )
    assert page.locator('#metrics-rows tr[aria-selected="true"]').count() == 1
    page.keyboard.press("ArrowDown")
    assert "Marcus Hale" not in side.locator("h2").inner_text()

    page.click("#metrics-tab-invoices")
    page.wait_for_selector("#m-flow svg")
    page.click("#metrics-tab-vendors")
    page.wait_for_selector("#m-most svg")
    vendors = snapshot["metrics"]["periods"][0]["vendors"]
    assert page.locator("#metrics-vendor-list tbody tr").count() == len(vendors)
    page.click("#metrics-period")
    page.click('[data-period="3"]')
    page.wait_for_function(
        "document.querySelector('#metrics-period').textContent.includes('3 Months')"
    )
    assert page.locator("#metrics-tab-vendors").get_attribute("aria-selected") == "true"

    page.evaluate("AP.go('today')")
    page.wait_for_function("document.querySelector('#metrics').hidden")
    page.evaluate("AP.go('metrics')")
    page.wait_for_selector("#metrics-slot #metrics-tab-people")
    page.click("#metrics-tab-people")
    page.locator("#metrics-person [data-page-open=invoice]").first.click()
    page.wait_for_selector('.s4-subpage[data-page="invoice"]:not([hidden])')


def test_the_first_day(app, page):
    (app.api._current().folders.data / "ap-progress.json").unlink()
    snapshot = ready(app, page)
    assert snapshot["metrics"]["watched_since"] == snapshot["run"]["today"]
    page.evaluate("AP.go('metrics')")
    text = page.locator("#metrics-who").inner_text()
    assert "Since " in text and "0%" not in text and "NaN" not in text
