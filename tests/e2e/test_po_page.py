"""The Purchase Orders page says what the engine says: the headline, the bar and the table's last
line all come to the engine's own numbers, and every amount is in its own currency."""

from __future__ import annotations

import datetime as dt
import json

import pytest

from tests.engine.world import World

from .test_smoke import ready

pytestmark = pytest.mark.e2e

PO = 4500111222
NOV, DEC = dt.date(2026, 11, 1), dt.date(2026, 12, 1)

READ = """no => {
    const of = html => { const d = document.createElement('div'); d.innerHTML = String(html);
        return d; }, P = AP.proof, p = AP.store.po[no], page = of(P.order(no));
    return { head: P.headline(p).join(' '), page: page.textContent,
        bar: [...of(P.bar(p)).querySelectorAll('li')].map(
            x => [x.dataset.part, x.firstChild.textContent, x.lastChild.textContent]),
        rows: [...of(P.story(p)).querySelectorAll('tbody tr')].map(
            r => [...r.cells].map(c => c.textContent)),
        asks: page.querySelectorAll('[data-ask], [data-copy-text^="PO "]').length };
}"""


@pytest.fixture
def order(app, page, tmp_path):
    """The page of the PO in a small made-up world that ``fill`` writes."""
    ready(app, page)
    page.wait_for_function("!AP.store.refreshing", timeout=30_000)

    def show(fill, no=PO):
        folder = tmp_path / fill.__name__
        folder.mkdir()
        world = World(folder)
        fill(world)
        review = world.run().model_dump(mode="json")
        # in one step: the app's own refresh could put its snapshot back between showing and reading
        got = page.evaluate("""([r, no]) => { const s = JSON.parse(JSON.stringify(AP.store.snap));
            for (const k of ['pos', 'prs', 'invoices', 'changes', 'shared']) s[k] = r[k];
            Object.assign(s, { duplicates: [], files: [], checked: [], marks: {} });
            AP.emit('snapshot', { snapshot: s });
            return (""" + READ + """)(no); }""", [review, str(no)])
        engine = next(p for p in review["pos"] if p["number"] == str(no))
        return engine, got

    return show


def balances(got):
    return [r[4] for r in got["rows"] if r[4]]


def recorded(w, amount=8000):
    w.gr(PO, amount, day=NOV)
    w.inv("A1", amount, str(PO), "Yes", date=NOV, recorded=NOV)


def test_a_line_closed_by_sap_is_no_room(order):
    def closed(w):
        w.po(PO, 10000, 8000, 8000, closed=True)
        recorded(w)
        w.inv("A2", 1500, str(PO), date=DEC)

    engine, got = order(closed)
    assert (engine["left"], engine["left_after"]) == (0, -1500)
    assert "A2 needs $1,500.00 more" in got["head"]
    assert balances(got)[-1] == "$1,500.00 short"
    assert ["gone", "Closed by SAP", "$2,000.00"] in got["bar"]
    assert [b[2] for b in got["bar"] if b[0] == "over"] == ["$1,500.00"]
    assert not [b for b in got["bar"] if b[0] == "left"]
    assert any(r[1].startswith("Closed by SAP") and r[3] == "$2,000.00" for r in got["rows"])


def test_a_closed_line_beside_an_open_one(order):
    def closed(w):
        w.po(PO, 10000, 8000, 8000, closed=True)
        w.po(PO, 20000, line=20)
        recorded(w)
        w.inv("A2", 1500, str(PO), date=DEC)

    engine, got = order(closed)
    assert engine["left_after"] == 18500
    assert "$18,500.00 is left" in got["head"]
    assert balances(got)[-1] == "$18,500.00"
    assert got["bar"][-1] == ["left", "Left", "$18,500.00"]


def test_invoiced_above_its_gr_is_no_reason_for_another_po(order):
    def over(w):
        w.po(PO, 10000, 1000, 1500)
        w.gr(PO, 1000, day=NOV)
        w.inv("A1", 1500, str(PO), "Yes", date=NOV, recorded=NOV)
        w.inv("A2", 800, str(PO), date=DEC)

    engine, got = order(over)
    assert (engine["lane"], engine["left_after"]) == ("short", 7700)
    assert "invoiced $500.00 more than it received" in got["page"]
    assert "not enough" not in got["head"].lower() and "another PO" not in got["page"]
    assert got["asks"] == 0
    assert balances(got)[-1] == "$7,700.00"


def test_a_netted_credit_memo_has_its_own_line(app, page):
    snapshot = ready(app, page)
    engine = next(p for p in snapshot["pos"] if p["number"] == "4599634971")
    assert engine["left_after"] == 4150
    got = page.evaluate(READ, engine["number"])
    assert "$4,150.00 is left" in got["head"]
    assert balances(got)[-1] == "$4,150.00"
    assert any("LJ-1010-CM" in r[2] and r[3] == "($150.00)" for r in got["rows"])
    assert ["wait", "Waiting, Less Credit", "$850.00"] in got["bar"]


def test_an_invoice_in_another_currency_keeps_its_own(order):
    def cad(w):
        w.po(PO, 10000, 1000, 1000)
        w.gr(PO, 1000, day=NOV)
        w.inv("A1", 1400, str(PO), "Yes", date=NOV, recorded=NOV, cur="CAD")
        w.inv("A2", 800, str(PO), date=DEC)

    engine, got = order(cad)
    row = next(r for r in got["rows"] if r[2] == "A1")
    assert row[3] == "CAD$1,400.00" and row[4] == ""
    assert engine["left_after"] == 8200 and balances(got)[-1] == "$8,200.00"


def test_running_low_never_asks_for_another_po(order):
    def low(w):
        w.po(PO, 1000, 500, 500)
        recorded(w, 500)
        w.inv("A2", 300, str(PO), date=DEC)

    engine, got = order(low)
    assert engine["lane"] == "low"
    assert "$200.00 is left" in got["head"] and got["asks"] == 0
    assert "another PO" not in got["page"]


def test_every_po_of_the_made_up_company_agrees_with_the_engine(app, page):
    snapshot = ready(app, page)
    wrong = []
    for p in snapshot["pos"]:
        got = page.evaluate(READ, p["number"])
        after = p["left_after"]
        want = page.evaluate("([n, c]) => AP.money(n, c)", [abs(after), p["currency"]])
        said = [b[2] for b in got["bar"] if b[0] == ("over" if after < 0 else "left")]
        last = want + (" short" if after < 0 else "")
        if balances(got)[-1] != last or (after and said != [want]):
            wrong.append(json.dumps([p["number"], want, got["bar"], got["rows"]]))
    assert wrong == []


def test_a_monthly_po_shows_its_months(app, page):
    snapshot = ready(app, page)
    found = {p["vendor"].upper(): p for p in snapshot["pos"] if (p["by_month"] or {}).get("usual")}
    low = found["QUILL & MARROW LLP"]
    read = """no => { const d = document.createElement('div');
        d.innerHTML = String(AP.proof.months(AP.store.po[no]));
        return [d.textContent, [...d.querySelectorAll('li')].map(x => x.dataset.state)]; }"""
    text, states = page.evaluate(read, low["number"])
    assert "Covers about 1 more month" in text
    assert states == [m["state"] for m in low["by_month"]["months"]] + ["ahead", "over"]
    text, states = page.evaluate(read, found["JUNIPER SOFTWARE"]["number"])
    assert "Nothing left after" in text and "none" in states and states[-1] == "over"
    once = next(p for p in snapshot["pos"] if not p["by_month"])
    assert page.evaluate(read, once["number"])[0] == ""
