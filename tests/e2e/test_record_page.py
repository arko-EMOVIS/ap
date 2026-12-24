"""Record in SAP, as a person uses it: copy box by box, say it is recorded, paste the numbers."""

from __future__ import annotations

import pytest

from .test_smoke import ready

pytestmark = pytest.mark.e2e

BOXES = "#record-work .am-rec-boxes .s4-copy"
PARTS = "#record-work .am-rec-part .s4-copy"


@pytest.fixture
def record(app, page):
    ready(app, page)
    page.wait_for_function("!AP.store.refreshing", timeout=30_000)
    page.evaluate("AP.go('record')")
    page.locator(BOXES).first.wait_for()
    return page


def choose(page, number):
    page.locator("#record-list [role=option]", has_text=number).click()
    page.locator("#record-work h2 + p", has_text=number).wait_for()


def shown(page, where=BOXES):
    return page.locator(where).evaluate_all(
        "all => all.map(b => [b.querySelector('.s4-copy-label').textContent, b.dataset.copyValue])"
    )


def current(page):
    return page.evaluate(
        "document.querySelector('#record-list [aria-selected=true]').dataset.value"
    )


def test_the_boxes_are_in_saps_order(record):
    choose(record, "FT-2208")
    assert shown(record) == [
        ["Company", "1320"], ["Vendor ID", shown(record)[1][1]],
        ["Invoice Date", shown(record)[2][1]], ["Invoice Number", "FT-2208"],
        ["Amount", "1149.75"], ["Currency", "CAD"],
        ["Description", "Falconer Translation Inv. FT-2208"],
        ["GL 1 of 2", "622600"], ["Cost Center 1 of 2", "13200300"],
        ["GL 2 of 2", "622700"], ["WBS 2 of 2", "1320-160004"],
    ]  # fmt: skip
    assert shown(record)[1][1].isdigit()
    assert shown(record, PARTS) == [
        ["GST GL", "44990001"], ["GST Amount", "50.00"],
        ["QST GL", "44990002"], ["QST Amount", "99.75"],
    ]  # fmt: skip
    row = record.locator("#record-list [aria-selected=true]").inner_text()
    assert "FT-2208" in row and "days" not in row and shown(record)[2][1] in row
    titles = record.locator("#record-list .s4-list-subheader").all_inner_texts()
    assert titles == sorted(titles)  # by company, with a PO first
    assert any("1391 With PO" in t for t in titles) and any("1391 Without PO" in t for t in titles)


def test_a_box_copies_and_nothing_points_at_the_next(record):
    choose(record, "CT-60411")
    before = record.locator("#record-work").inner_html()
    record.locator(BOXES).nth(3).click()
    record.locator("#record-list [aria-selected=true]").focus()
    record.keyboard.press("Enter")
    record.wait_for_timeout(2500)  # the flash of a copied box is over
    assert record.locator("#record-work [data-next], #record-work [data-copied]").count() == 0
    assert record.locator("#record-work").inner_text() and "am-rec-n" not in before


def test_the_coding_of_the_po_is_apart(record):
    record.evaluate(
        """() => { var i = AP.store.snap.invoices.find(x => x.number === 'KC-881'), r = i.record;
             r.pos = ['4599000001', '4599000002']; r.unlisted = ['4599000002'];
             r.gl = ['604000']; r.cost = ['E320099001']; r.differs = ['WBS 1391-160004'];
             var c = (lines, gl, wbs, cost_center) =>
               ({ po: '4599000001', lines, gl, wbs, cost_center });
             r.coding = [c([10, 20], '622600', '', 'E320099001'),
                         c([30], '622700', '1391-1-2', '')];
             AP.emit('data'); }"""
    )
    choose(record, "KC-881")
    labels = [b[0] for b in shown(record)]
    assert labels[-4:] == ["PO 1 of 2", "PO 2 of 2", "GL", "Cost Center"]
    assert "Vendor ID" not in labels
    assert shown(record, PARTS) == [
        ["Lines 10, 20 GL", "622600"], ["Lines 10, 20 Cost Center", "E320099001"],
        ["Line 30 GL", "622700"], ["Line 30 WBS", "1391-1-2"],
    ]  # fmt: skip
    text = record.locator("#record-work").inner_text()
    assert "4599000002 is not in SAP" in text and "The tracker has WBS 1391-160004" in text


def test_the_buttons_stay_in_sight(record):
    record.set_viewport_size({"width": 1280, "height": 700})
    choose(record, "FT-2208")
    record.wait_for_function(
        """() => { var b = document.querySelector('#record-done').getBoundingClientRect();
             return b.bottom <= innerHeight && b.top > 0; }"""
    )


def test_a_batch_from_recorded_to_the_tracker(app, record):
    page, snap = record, app.api.snapshot()["snapshot"]
    paths = app.api._need()._paths
    batch = [
        i for i in snap["invoices"]
        if i["record"] and i["amount"] > 0 and i["file_name"] in paths.get(i["file_id"], "")
    ][:2]  # fmt: skip
    for i in batch:
        choose(page, i["number"])
        page.locator("#record-done").dblclick()  # a slip does not record the next one too
        page.locator(".s4-snackbar", has_text=i["number"]).wait_for()
        page.wait_for_function("!AP.store.saving")
        page.wait_for_timeout(1000)  # nothing is taken from the next one in the first second
    waiting = app.api.snapshot()["snapshot"]["recorded"]
    assert set(waiting) == {i["id"] for i in batch}
    assert current(page) not in waiting  # the next one is open

    page.locator("#undo").click()
    page.locator(".s4-snackbar", has_text="Undone").wait_for()
    page.wait_for_function("id => !AP.store.snap.recorded[id]", arg=batch[1]["id"])
    page.wait_for_function(
        "id => document.querySelector('#record-list [aria-selected=true]').dataset.value === id",
        arg=batch[1]["id"],
    )
    page.locator("#record-done").click()
    page.wait_for_function("id => AP.store.snap.recorded[id]", arg=batch[1]["id"])

    page.locator("[data-record-paste]").click()
    page.wait_for_function("document.activeElement.id === 'sap-lines'")
    lines = []
    for n, i in enumerate(batch):
        y, m, d = i["invoice_date"].split("-")
        what = f"{i['vendor']} Inv. {i['number']}"
        lines.append(f"559900{n:04}\tRE\t{m}/{d}/{y}\t{what}\t{i['amount']:,.2f}-")
    page.locator("#sap-lines").fill("\n".join(lines))
    page.locator("#sap-rows tbody tr").nth(1).wait_for()
    page.wait_for_function("!document.querySelector('#sap-rows[data-busy]')")
    page.locator("#sap-run").click()
    page.locator("#sap-enter").click()
    page.locator("#record-date").wait_for()
    assert "5599" in page.locator(".am-rec-state").inner_text()
    page.wait_for_function(  # the open invoice is in sight, above the Paste button
        """() => { var a = document.querySelector('#record-list [aria-selected=true]')
             .getBoundingClientRect(), b = document.querySelector('#record-list')
             .closest('.am-scroll').getBoundingClientRect();
             return a.top >= b.top - 1 && a.bottom <= b.bottom + 1; }"""
    )
    assert "2 to enter in the tracker" in page.locator("#bar-note").inner_text()
    page.locator("#record-not").click()  # reversed in SAP: back to the start, and Undo
    page.locator(".s4-snackbar", has_text="Not recorded").wait_for()
    page.wait_for_function("Object.keys(AP.store.snap.recorded).length === 1")
    page.locator("#undo").click()
    page.wait_for_function("Object.keys(AP.store.snap.recorded).length === 2")
    assert {r["sap"] for r in app.api.snapshot()["snapshot"]["recorded"].values()} == {
        "5599000000", "5599000001"}  # fmt: skip


def test_keys_skip_and_record(app, record):
    first = current(record)
    record.locator("#record-list [aria-selected=true]").focus()
    record.keyboard.press("s")
    second = current(record)
    assert second != first and app.api.snapshot()["snapshot"]["recorded"] == {}
    record.keyboard.press("r")
    record.wait_for_function("id => (AP.store.snap.recorded[id] || {}).act", arg=second)
    record.locator("#record-list [role=option]", has_text=second.split("|")[0]).click()
    record.locator("#record-not").click()
    record.wait_for_function("id => !AP.store.snap.recorded[id]", arg=second)


def test_an_error_puts_it_back(app, record, monkeypatch):
    from ap.errors import APError

    def no(*a, **k):
        raise APError("not_saved", "The history could not be saved.")

    monkeypatch.setattr(app.api._need().activity, "add", no)
    record.locator("#record-done").click()
    record.locator(".s4-snackbar", has_text="could not be saved").wait_for()
    assert record.evaluate("Object.keys(AP.store.snap.recorded).length") == 0


def test_what_the_tracker_lacks_is_no_box(record):
    choose(record, "FT-2208")
    record.evaluate(
        """() => { var i = AP.store.inv[document.querySelector('#record-list [aria-selected=true]')
             .dataset.value]; i.record.missing = ['currency', 'amount']; i.record.filed = true;
             i.record.gl = ['', '622700']; AP.emit('data'); }"""
    )
    record.locator(".am-rec-warn", has_text="no currency").wait_for()
    labels = [b[0] for b in shown(record)]
    assert "Currency" not in labels and "Amount" not in labels
    assert labels[-3:] == ["Cost Center 1 of 2", "GL 2 of 2", "WBS 2 of 2"]
    assert record.locator(".am-rec-warn", has_text="past Pending").count() == 1


def test_a_slow_double_click_records_one(app, record):
    record.locator("#record-done").click()
    record.wait_for_timeout(600)
    record.locator("#record-done").click()
    record.wait_for_timeout(700)
    assert len(app.api.snapshot()["snapshot"]["recorded"]) == 1


def test_the_order_is_company_po_vendor_date_number(record):
    seen = record.evaluate(
        """() => {
          var all = AP.store.snap.invoices.filter(i => i.record), one = all.filter(
            i => i.company === '1391' && i.record.pos.length);
          [['beta', '2026-12-02', 'A-10'], ['Beta', '2026-12-02', 'A-9'],
           ['Beta', '2026-12-01', 'Z-1'], ['Alpha', '2026-12-09', '5'], ['Alpha', null, '1']]
            .forEach((v, n) => Object.assign(one[n],
              { vendor: v[0], invoice_date: v[1], number: v[2], days: n }));
          AP.emit('data');
          var list = document.querySelector('#record-list'), out = {}, at = '';
          list.querySelectorAll('.s4-list-subheader, [role=option]').forEach(x => {
            if (x.matches('.s4-list-subheader')) out[at = x.firstChild.textContent.trim()] = [];
            else out[at].push(AP.store.inv[x.dataset.value].number);
          });
          return out;
        }"""
    )
    assert seen["1391 With PO"] == ["5", "1", "Z-1", "A-9", "A-10"]
    groups = list(seen)
    assert groups == sorted(groups)  # "1391 With PO" before "1391 Without PO"
