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


# Arko's screens, December 2026, less the taskbar: a 14-inch laptop of 1920 x 1200 at 150% and at
# 125%, a 1080p and a 1440p monitor
SCREENS = [(1280, 752), (1536, 912), (1920, 1032), (2560, 1392)]
VIEWS = ("today", "new", "reminders", "files", "shared", "orders", "record", "sap", "accrual",
         "metrics", "history", "settings")  # fmt: skip
CUT = """() => [...document.querySelectorAll('button, a[href], input, textarea')].filter(e => {
  const r = e.getBoundingClientRect();
  return r.width && r.height && e.checkVisibility({visibilityProperty: true}) &&
    (r.left < -1 || r.right > innerWidth + 1);
}).map(e => e.id || e.textContent.trim() || e.className)"""


@pytest.mark.parametrize("size", SCREENS)
def test_every_view_fits_the_screens_in_use(app, page, size):
    page.set_viewport_size({"width": size[0], "height": size[1]})
    ready(app, page)
    for view in VIEWS:
        page.evaluate("v => AP.go(v)", view)
        page.wait_for_timeout(400)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), view
        assert page.evaluate(CUT) == [], view


@pytest.mark.parametrize("size", SCREENS)
def test_each_summary_in_reminders_stays_on_one_line(app, page, size):
    page.set_viewport_size({"width": size[0], "height": size[1]})
    ready(app, page)
    page.evaluate("AP.go('reminders')")
    expect(page.locator(".am-per-top").first).to_be_visible()
    owes = page.locator('.am-per-top > [data-part="owes"], .am-per-notes.am-muted')
    heights = owes.evaluate_all("a => a.map(e => e.offsetHeight)")
    assert len(heights) > 4 and len(set(heights)) == 1


@pytest.mark.parametrize("width", [1200, 1240, 1280])
def test_a_long_refresh_text_keeps_the_window_buttons_in_the_window(app, page, width):
    page.set_viewport_size({"width": width, "height": 752})
    ready(app, page)
    fits = page.evaluate("""() => {
      document.getElementById('made-up').hidden = false;
      const fresh = document.getElementById('fresh');
      const busy = '<span class="am-busy"></span><span role="status"></span>';
      fresh.innerHTML = busy;
      fresh.lastChild.textContent = 'Reading Requisition to Procurement and Minor Purchasing';
      const last = document.querySelector('#window-controls').lastElementChild;
      return last.getBoundingClientRect().right <= innerWidth + 1;
    }""")
    assert fits
