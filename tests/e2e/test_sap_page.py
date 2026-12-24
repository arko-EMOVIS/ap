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


@pytest.mark.parametrize("turn", [0, 90])
def test_a_person_picks_the_spot_and_the_color(app, page, lines, turn):
    from pathlib import Path

    import pymupdf

    (one, _, path), _ = lines
    with pymupdf.open(path) as doc:
        blue = (0.1, 0.2, 0.4)
        doc[0].draw_rect(doc[0].rect, fill=blue, color=None, overlay=False)
        doc[0].set_rotation(turn)
        data = doc.tobytes()
    Path(path).write_bytes(data)
    paste(page, one)
    assert page.locator("#sap-rows input").count() == 0
    page.locator("#sap-rows", has_text="no clear space").wait_for()
    page.locator("#sap-rows [data-spot]").click()
    ghost = page.locator(".am-stamp-ghost")
    ghost.wait_for()
    page.keyboard.press("Escape")
    ghost.wait_for(state="detached")

    page.locator("#sap-side [data-spot]").click()
    ghost.wait_for()
    page.locator('#sap-color button[value="white"]').click()
    page.locator(".am-stamp-ghost[data-white]").wait_for()
    box = page.locator("#sap-side .am-viewer-page").first.bounding_box()
    assert (box["width"] > box["height"]) == (turn == 90)
    page.mouse.click(box["x"] + box["width"] * 0.7, box["y"] + box["height"] * 0.3)
    page.locator("#sap-rows input:checked").wait_for(state="attached")
    page.locator("#sap-side", has_text="Pick Another Spot").wait_for()
    page.locator("#sap-run").click()
    page.locator(".s4-snackbar", has_text="Stamped and moved 1 PDF").wait_for()
    new = Path(path.replace(PENDING, RECORDED))
    assert new.read_bytes()[: len(data)] == data and b"1 1 1 rg" in new.read_bytes()
    with pymupdf.open(new) as doc:
        seen = fillsign._drawn(doc, fillsign._boxes(doc, doc[0])[0])
        middle, whole = (seen.tl + seen.br) / 2, doc[0].rect
        assert abs(middle.x - whole.width * 0.7) < 3 and abs(middle.y - whole.height * 0.3) < 3


def test_the_arrows_place_it_and_ap_s_spot_comes_back(page, lines):
    (one, _, _), _ = lines
    paste(page, one)
    page.locator("#sap-side [data-spot]").click()
    page.locator(".am-stamp-ghost").wait_for()
    for _ in range(3):
        page.keyboard.press("Shift+ArrowDown")
    page.keyboard.press("Enter")
    page.locator("#sap-auto").click()
    page.locator("#sap-auto").wait_for(state="detached")
    assert page.locator("#sap-rows input:checked").count() == 1


def pick(page, down):
    page.locator("#sap-side [data-spot]").click()
    page.locator(".am-stamp-ghost").wait_for()
    for _ in range(down):
        page.keyboard.press("Shift+ArrowDown")
    page.keyboard.press("Enter")


def test_an_unticked_pdf_stays_unticked_whatever_its_spot(page, lines):
    (one, _, _), _ = lines
    paste(page, one)
    page.locator("#sap-rows .s4-checkbox").click()
    ticked = page.locator("#sap-rows input:checked")
    pick(page, 20)
    page.locator("#sap-auto").wait_for()
    assert ticked.count() == 0
    page.locator('#sap-color button[value="white"]').click()  # white on white: refused
    page.locator("#sap-rows", has_text="does not show there").wait_for()
    page.locator('#sap-color button[value="black"]').click()
    page.locator("#sap-rows tr[data-state=ready]").wait_for()
    assert ticked.count() == 0 and page.locator("#sap-rows input").count() == 1


def test_the_window_can_change_size_while_picking(page, lines):
    (one, _, _), _ = lines
    paste(page, one)
    page.locator("#sap-side [data-spot]").click()
    ghost = page.locator(".am-stamp-ghost")
    ghost.wait_for()
    size = page.viewport_size
    page.set_viewport_size({"width": size["width"] - 120, "height": size["height"] - 60})
    page.wait_for_timeout(700)
    assert ghost.count() == 1
    page.keyboard.press("Enter")
    page.locator("#sap-auto").wait_for()
