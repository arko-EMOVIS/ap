"""SAP Numbers, as a person uses it: paste, look, stamp and move, and take it back."""

from __future__ import annotations

import pytest

from ap import fillsign

from .test_smoke import ready

pytestmark = pytest.mark.e2e

PENDING = "Vendors' Invoices Not Recorded In SAP"
RECORDED = "Vendors' Invoices Recorded in SAP Awaiting Payment"


@pytest.fixture
def lines(app, page):
    """Two ready invoices of the made-up company, as SAP would list them."""
    ready(app, page)
    page.wait_for_function("!AP.store.refreshing", timeout=30_000)
    snap = app.api.snapshot()["snapshot"]
    paths = app.api._need()._paths
    out = []
    for i in snap["invoices"]:
        path = paths.get(i["file_id"], "")
        if i["stage"] == "ready" and PENDING in path and i["file_name"] in path:
            y, m, d = i["invoice_date"].split("-")
            text = f"559900{len(out):04}\tRE\t{m}/{d}/{y}\t{i['vendor']} Inv. {i['number']}"
            out.append((text, i, path))
        if len(out) == 2:
            return out
    raise AssertionError("the made-up company has no two ready invoices with a PDF")


def paste(page, text):
    page.evaluate("AP.go('sap')")
    page.locator("#sap-lines").fill(text)
    page.locator("#sap-rows tbody tr").first.wait_for()
    page.wait_for_function("!document.querySelector('#sap-rows[data-busy]')")


def test_paste_stamp_move_and_undo(app, page, lines):
    from pathlib import Path

    (one, first, old), (two, _, other) = lines
    page.locator("#sap-lines").wait_for(state="attached")
    paste(page, f"{one}\n{two}\nwhat is this")
    assert page.locator("#sap-rows tbody tr").count() == 2
    assert page.locator("#sap-rows input:checked").count() == 2
    assert "what is this" in page.locator("#sap-rows").inner_text()
    page.locator("#sap-side .am-viewer-pages canvas").first.wait_for()
    page.locator("#sap-rows tbody .s4-checkbox").nth(1).click()
    button = page.locator("#sap-run")
    assert "Stamp and Move 1 PDF" in button.inner_text()

    button.dblclick()
    page.locator(".s4-snackbar", has_text="Stamped and moved 1 PDF").wait_for()
    new = Path(old.replace(PENDING, RECORDED))
    assert fillsign.look(new.read_bytes()).stamp.numbers == ("5599000000", "")
    assert not Path(old).exists() and Path(other).exists()
    page.locator("#sap-result", has_text="in the tracker").wait_for()  # after AP read again
    page.locator('#sap-rows tr[data-state="done"]').wait_for()

    page.wait_for_function("!AP.store.refreshing")
    assert first["file_id"] and not any(
        f["found"].endswith(new.name) for f in app.api.snapshot()["snapshot"]["files"]
    )
    page.locator("#undo").click()
    page.locator(".s4-snackbar", has_text="Undone").wait_for()
    assert Path(old).exists() and not new.exists()


def test_a_doubt_starts_without_a_tick(app, page, lines):
    (one, _, _), _ = lines
    unsure = one.replace("Inv.", "Holdings Inv.").replace(one.split("\t")[2], "01/02/2026")
    paste(page, f"{unsure}\n5599009999\tRE\t12/01/2026\tNobody Inv. ZZ-1")
    assert page.locator("#sap-rows input").count() == 1
    assert page.locator("#sap-rows input:checked").count() == 0
    assert page.locator("#sap-run").is_disabled()
    page.locator("#sap-rows tbody .s4-checkbox").click()
    assert page.locator("#sap-run").is_enabled()
    page.locator("#sap-clear").click()
    assert page.locator("#sap-rows tbody tr").count() == 0
