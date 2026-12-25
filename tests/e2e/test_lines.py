"""A line of a shared invoice given to someone else, on the page and in the real files."""

from __future__ import annotations

import json

import pytest

from .test_smoke import refresh_once


@pytest.fixture
def shared(app, page, home):
    setup = home / "AP Matching Data" / "ap-setup.json"
    data = json.loads(setup.read_text(encoding="utf-8"))
    for g in data["cloud_groups"]:
        g["accounts"] = [a for a in g["accounts"] if a != "shared_audit"]  # nobody has it
    setup.write_text(json.dumps(data), encoding="utf-8")
    snap = refresh_once(app.api)
    page.goto(app.url)
    page.wait_for_function("window.AP && AP.store.phase === 'ready' && !AP.store.refreshing")
    page.evaluate("AP.go('shared')")
    number = next(i["number"] for i in snap["invoices"] if i["vendor"] == "Nimbus Cloud" and any(
        s["invoice_id"] == i["id"] for s in snap["shared"]))  # fmt: skip
    page.locator("#shared-list .s4-list-item", has_text="Nimbus Cloud").first.click()
    page.locator("#shared-work", has_text=number).wait_for()
    return page


def rules(home):
    path = home / "AP Matching Data" / "ap-lines.json"
    return json.loads(path.read_text(encoding="utf-8"))["rules"]


def band(page, person):
    return page.locator("#shared-work tbody", has=page.locator(".am-owner th", has_text=person))


def test_give_a_line_and_undo(shared, home):
    page = shared
    line = page.locator(".am-part", has_text="web_preview").first
    pencil = page.get_by_role("button", name="Give web_preview to someone else")
    line.hover()
    page.wait_for_function("b => getComputedStyle(b).opacity === '1'", arg=pencil.element_handle())
    pencil.click()
    page.get_by_role("heading", name="Reassign web_preview").wait_for()
    form = page.locator("#shared-give")
    form.get_by_role("button", name="Save").click()
    assert "Enter who" in form.inner_text()
    assert page.locator("#give-people option").count() > 1
    form.get_by_label("Person").fill("Elena Voss")
    assert form.get_by_label("PO", exact=True).input_value().startswith("45")  # her only one
    page.evaluate("AP.emit('data')")  # a refresh while typing loses nothing
    assert form.get_by_label("Person").input_value() == "Elena Voss"
    form.get_by_role("button", name="Save").click()
    band(page, "Elena Voss").locator(".am-part", has_text="web_preview").wait_for(timeout=30_000)
    (rule,) = rules(home)
    assert (rule["person"], rule["item"], rule["invoice"]) == ("Elena Voss", "web_preview", "")
    assert rule["account"] and rule["since"]
    assert "Reassigned to Elena Voss" in band(page, "Elena Voss").inner_text()
    assert "web_preview" not in band(page, "Theo Lindqvist").inner_text()

    page.get_by_role("button", name="Take back web_preview").click()
    band(page, "Theo Lindqvist").locator(".am-part", has_text="web_preview").wait_for(
        timeout=30_000
    )
    assert rules(home) == []
    page.locator(".s4-snackbar button", has_text="Undo").last.click()
    band(page, "Elena Voss").locator(".am-part", has_text="web_preview").wait_for(timeout=30_000)
    assert len(rules(home)) == 1


def test_an_account_nobody_has_with_the_keyboard_only_this_invoice(shared, home):
    page = shared
    nobody = band(page, "Unassigned")
    assert "shared_audit" in nobody.inner_text()
    page.get_by_role("button", name="Give shared_audit to someone else").focus()
    page.keyboard.press("Enter")
    page.keyboard.type("Nora Newcomer")
    page.keyboard.press("Escape")
    assert page.locator("#shared-give").count() == 0
    page.keyboard.press("Enter")  # the focus went back to the pencil
    page.keyboard.type("Nora Newcomer")
    page.keyboard.press("Tab")
    page.keyboard.type("12")
    page.keyboard.press("Enter")
    assert "10 digits" in page.locator("#shared-give").inner_text()
    page.locator("#give-po").fill("PO 4599999999")
    page.get_by_role("button", name="Only This Invoice").click()
    page.locator("#give-po").press("Enter")
    new = band(page, "Nora Newcomer")
    new.wait_for(timeout=30_000)
    assert "is not in today's PO list" in new.inner_text()
    assert "only this invoice" in new.inner_text()
    assert band(page, "Unassigned").count() == 0
    (rule,) = rules(home)
    assert (rule["po"], rule["since"]) == ("4599999999", None) and rule["invoice"]
    page.locator(".s4-snackbar button", has_text="Undo").last.click()
    band(page, "Unassigned").wait_for(timeout=30_000)
    assert rules(home) == []


def test_the_headings_stay_while_the_table_scrolls(shared):
    page = shared
    page.set_viewport_size({"width": 1100, "height": 700})
    page.wait_for_timeout(300)
    where = """e => { const pane = e.closest('.am-detail');
        return e.getBoundingClientRect().top - pane.getBoundingClientRect().top; }"""
    head = page.locator("#shared-work .am-split-table thead th").first
    assert head.evaluate(where) > 50
    scrolled = head.evaluate(
        "e => { const p = e.closest('.am-detail'); p.scrollTop = 260; return p.scrollTop; }")
    assert scrolled > 200
    assert abs(head.evaluate(where)) <= 1


def test_the_copied_table_of_someone_who_posted_everything(shared, app):
    page = shared
    mail = """id => { const s = AP.store.snap.shared.find(x => x.shares.some(p => p.key === id));
        return AP.sharedView.mail(s, s.shares.find(p => p.key === id)); }"""
    shares = [p for s in app.api.snapshot()["snapshot"]["shared"] for p in s["shares"]]
    done = page.evaluate(mail, next(p["key"] for p in shares if p["to_post"] == 0))
    last = [line.split("\t") for line in done["text"].split("\n")[-2:]]
    assert (last[0][0], last[1][0], last[1][-1]) == ("Everything is posted.", "GR to Post", "None")
    assert "$0.00" not in done["text"] and "None" in done["html"]
    owes = next(p for p in shares if p["to_post"] > 0)
    text = page.evaluate(mail, owes["key"])["text"]
    assert text.endswith(f"${owes['to_post']:,.2f}") and "Everything" not in text


def test_an_invoice_without_a_date_gets_only_this_invoice(shared):
    page = shared
    # in one step: when the page loads its data again, the date is back
    text, choices = page.evaluate("""() => { const s = AP.store, id = s.snap.shared[0].invoice_id;
        s.inv[id].invoice_date = null; AP.sharedView.open(id);
        document.querySelector('#shared-work [data-line-give]').click();
        const form = document.getElementById('shared-give');
        return [form.innerText, form.querySelectorAll('#give-when').length]; }""")
    assert "has no date" in text and choices == 0


def test_an_email_from_before_a_line_moved_is_not_shown(shared):
    said = shared.evaluate("""() => { const s = AP.store, x = s.snap.shared.find(
            s => s.shares.some(p => p.to_post > 0)), p = x.shares.find(p => p.to_post > 0),
            id = x.invoice_id;
        return [[p.billed, true], [p.billed - 0.01, false], [null, false], [null, true]].map(x => {
            s.marks[p.key] = { status: 'emailed', at: '2026-12-20T09:00:00Z', amount: x[0] };
            p.moved = x[1];
            AP.sharedView.open(id);
            const table = document.querySelector('.am-split-table');
            return table.innerText.includes('Emailed'); }); }""")
    assert said == [True, False, True, False]
