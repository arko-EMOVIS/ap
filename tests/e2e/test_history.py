"""The History screen: what was done, its filters, and Undo in place."""

from __future__ import annotations

import pytest

pytest.importorskip("playwright")

from playwright.sync_api import expect  # noqa: E402

from .test_smoke import ready  # noqa: E402

pytestmark = pytest.mark.e2e


def test_history_lists_filters_and_undoes(app, page):
    ready(app, page)
    keys = page.evaluate("AP.store.pending().slice(0, 2).map(c => c.key)")
    ws = app.api._current()
    ws.mark(keys[0], "done", "")
    ws.mark(keys[1], "wrong", "")
    ws.activity.add("export", "Exported 3 changes to Today.xlsx")
    page.evaluate("AP.go('history')")

    rows = page.locator(".am-hist-row")
    expect(rows).to_have_count(3)
    expect(rows.first).to_contain_text("Exported 3 changes")
    expect(rows.first.get_by_role("button", name="Show File")).to_be_visible()
    expect(page.locator("#bar-note")).to_have_text("3 actions")

    page.get_by_role("button", name="Changes", exact=True).click()
    expect(rows).to_have_count(2)
    expect(page.locator("#bar-note")).to_have_text("2 of 3 actions")
    page.locator("#history-find").fill("marked wrong")
    expect(rows).to_have_count(1)
    page.locator("#history-find").fill("nothing at all")
    page.get_by_role("button", name="Show Everything").click()
    expect(rows).to_have_count(3)
    expect(page.locator("#history-find")).to_have_value("")
    expect(page.get_by_role("button", name="All", exact=True)).to_have_attribute(
        "aria-pressed", "true"
    )

    done = rows.filter(has_text="Marked done")
    done.evaluate("e => { e.dataset.same = 'yes' }")
    done.get_by_role("button", name="Undo").click()
    expect(done).to_contain_text("Undone")
    expect(done).to_have_attribute("data-same", "yes")  # the row changed, it was not drawn again
    assert keys[0] not in ws.current_marks()

    rows.filter(has_text="Marked wrong").locator(".am-hist-time").click()
    expect(page.locator('.s4-subpage[data-page="invoice"]')).to_be_visible()


def test_undo_while_saving_takes_back_the_newest(app, page):
    ready(app, page)
    kept = page.evaluate("""async () => {
        const [a, b] = AP.store.pending().map(c => c.key);
        AP.store.mark(a, 'done'); AP.store.mark(b, 'done');
        await AP.store.undo();
        return [!!AP.store.marks[a], !!AP.store.marks[b]];
    }""")
    assert kept == [True, False]
