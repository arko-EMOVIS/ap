"""Narrow and low windows: large Windows scaling and large text leave the page few CSS pixels."""

from __future__ import annotations

import pytest
from playwright.sync_api import expect

from .test_smoke import ready

pytestmark = pytest.mark.e2e


def test_one_pane_shows_the_open_item_without_the_list_over_it(app, page):
    page.set_viewport_size({"width": 733, "height": 467})  # the least width, text at 150%
    ready(app, page)
    page.locator("#today-list [role=option]").nth(1).click()
    expect(page.locator("#today-work")).to_be_visible()
    expect(page.locator("#today-split > .am-list")).to_be_hidden()


def test_history_filters_stay_below_the_title_bar_when_they_wrap(app, page):
    page.set_viewport_size({"width": 853, "height": 462})
    ready(app, page)
    page.evaluate("AP.go('history')")
    first = page.locator("#bar-actions [data-kind]").first
    expect(first).to_be_visible()
    bar = page.locator(".s4-titlebar").bounding_box()
    assert first.bounding_box()["y"] >= bar["y"] + bar["height"]
