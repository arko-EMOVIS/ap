"""The PDF viewer on a 20-page made-up PDF: only pages near the screen are drawn, the rest are
boxes of the right size; text, search and zoom still work (ui/app/elements/viewer.js)."""

from __future__ import annotations

import pymupdf
import pytest

PAGES = 20
VIEWER = "#preview-viewer"
AREA = f"{VIEWER} .ap-viewer-pages"
# page n's canvas exists and has dark pixels in it (it has been drawn, not just made)
DRAWN = """(n) => {
  const c = document.querySelector(`[data-pdf-page="${n}"] canvas`);
  if (!c || !c.width) return false;
  const d = c.getContext('2d').getImageData(0, 0, c.width, Math.min(c.height, 300)).data;
  for (let i = 0; i < d.length; i += 4) if (d[i] < 128) return true;
  return false;
}"""
CANVASES = f"document.querySelectorAll('{AREA} canvas').length"


@pytest.fixture
def pdf(tmp_path):
    doc = pymupdf.open()
    for n in range(1, PAGES + 1):
        p = doc.new_page(width=612, height=792)
        p.insert_text((72, 72), f"Page {n} of {PAGES}", fontsize=18)
        p.insert_text((72, 100), f"Marker{n:02d} is on this page", fontsize=12)
        if n == 18:
            p.insert_text((72, 130), "zebrafish", fontsize=14)
        for row in range(40):
            p.insert_text((72, 160 + row * 14), f"{row + 1:02d} invoice vendor amount total",
                          fontsize=9)
    path = tmp_path / "twenty.pdf"
    doc.save(str(path))
    return path


@pytest.fixture
def viewer(page, pdf):
    page.set_input_files("#pdf-input", str(pdf))  # opens PDF Preview by itself
    page.wait_for_function(DRAWN, arg=1, timeout=15000)
    page.wait_for_function(
        f"document.querySelectorAll('{VIEWER} .ap-viewer-page').length === {PAGES}")
    return page


def pageno(page):
    return page.locator(f"{VIEWER} .ap-viewer-pageno").inner_text()


def test_only_a_few_pages_are_drawn_at_first(viewer):
    page = viewer
    page.wait_for_timeout(500)  # whatever it was going to draw
    assert page.evaluate(CANVASES) <= 5
    # every page has its box, so the scrollbar is right from the start
    sizes = page.evaluate(f"[...document.querySelectorAll('{VIEWER} .ap-viewer-page')]"
                          ".map(b => [b.offsetWidth, b.offsetHeight])")
    assert len(sizes) == PAGES and all(w > 0 and h > 0 for w, h in sizes)
    box = page.evaluate(f"""() => {{ const a = document.querySelector('{AREA}');
      return [a.scrollHeight, a.clientHeight]; }}""")
    assert box[0] > box[1] * 10
    assert pageno(page) == f"Page 1 of {PAGES}"


def test_scrolling_to_the_end_draws_the_last_page_and_drops_far_ones(viewer):
    page = viewer
    page.locator(AREA).hover()
    for _ in range(120):
        page.mouse.wheel(0, 400)
        page.wait_for_timeout(10)
    page.wait_for_function(DRAWN, arg=PAGES, timeout=15000)
    page.wait_for_timeout(500)
    assert pageno(page) == f"Page {PAGES} of {PAGES}"
    assert page.evaluate(CANVASES) <= 12  # bounded: never all 20
    assert not page.evaluate("!!document.querySelector('[data-pdf-page=\"1\"] canvas')")


def test_text_on_a_visible_page_can_be_selected(viewer):
    page = viewer
    span = page.locator(f"{VIEWER} [data-pdf-page='1'] .ap-viewer-text span",
                        has_text="Marker01").first
    span.wait_for()
    span.click(click_count=3)
    assert "Marker01" in page.evaluate("window.getSelection().toString()")


def test_search_finds_a_word_on_a_page_not_drawn_yet_and_scrolls_to_it(viewer):
    page = viewer
    assert not page.evaluate("!!document.querySelector('[data-pdf-page=\"18\"] canvas')")
    page.locator(f"{VIEWER} input[data-act='search']").fill("zebrafish")
    page.wait_for_function(
        f"document.querySelector('{VIEWER} .ap-viewer-hits').textContent === '1 of 1'")
    page.wait_for_selector(f"{VIEWER} [data-pdf-page='18'] mark.ap-hit[data-current]",
                           state="attached", timeout=15000)
    page.wait_for_timeout(300)
    # the match is centred, so page 18's top may still be just below the reading line
    assert pageno(page) in (f"Page 17 of {PAGES}", f"Page 18 of {PAGES}")
    inside = page.evaluate(f"""() => {{
      const m = document.querySelector('{VIEWER} mark[data-current]').getBoundingClientRect();
      const a = document.querySelector('{AREA}').getBoundingClientRect();
      return m.top >= a.top && m.bottom <= a.bottom; }}""")
    assert inside
    # a word that is not there
    page.locator(f"{VIEWER} input[data-act='search']").fill("nothinglikethis")
    page.wait_for_function(
        f"document.querySelector('{VIEWER} .ap-viewer-hits').textContent === 'No Matches'")


def test_zoom_keeps_the_reading_position_and_redraws_only_what_is_near(viewer):
    page = viewer
    page.evaluate("AP.viewer.active().go(10)")
    page.wait_for_function(DRAWN, arg=10, timeout=15000)
    page.wait_for_timeout(300)
    before = page.evaluate(f"document.querySelector('{VIEWER} [data-pdf-page=\"10\"]').offsetWidth")
    assert pageno(page) == f"Page 10 of {PAGES}"
    page.locator(f"{VIEWER} [data-act='zoom-in']").click()
    page.wait_for_timeout(100)
    # the old picture is stretched at once (no blank page) ...
    assert page.evaluate("!!document.querySelector('[data-pdf-page=\"10\"] canvas')")
    after = page.evaluate(f"document.querySelector('{VIEWER} [data-pdf-page=\"10\"]').offsetWidth")
    assert after > before
    page.wait_for_function(
        """() => { const c = document.querySelector('[data-pdf-page="10"] canvas'),
          b = document.querySelector('[data-pdf-page="10"]');
          return c && c.width >= b.offsetWidth; }""", timeout=15000)
    # ... then redrawn sharp; still on page 10, and not every page drawn
    assert pageno(page) == f"Page 10 of {PAGES}"
    assert page.evaluate(CANVASES) <= 8
