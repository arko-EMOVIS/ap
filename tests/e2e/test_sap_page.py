"""Invoice Filing, as a person uses it: paste, look, stamp and move, and take it back."""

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
    assert page.locator("#sap-rows tbody tr:not(.am-slot)").count() == 2
    assert page.locator("#sap-rows input:checked").count() == 2
    assert "what is this" in page.locator("#sap-rows").inner_text()
    page.locator("#sap-side .am-viewer-pages canvas").first.wait_for()
    page.locator("#sap-rows tbody .s4-checkbox").nth(1).click()
    button = page.locator("#sap-run")
    assert "File 1 Invoice" in button.inner_text()

    button.dblclick()
    page.locator(".s4-snackbar", has_text="Filed 1 invoice").wait_for()
    new = Path(old.replace(PENDING, RECORDED))
    assert fillsign.look(new.read_bytes()).stamp.numbers == ("5599000000", "")
    assert not Path(old).exists() and Path(other).exists()
    page.locator("[data-enter]").wait_for()  # its date is for the tracker now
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
    page.locator("#sap-side", has_text="Move Stamp").wait_for()
    page.locator("#sap-run").click()
    page.locator(".s4-snackbar", has_text="Filed 1 invoice").wait_for()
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


def put(page, text):
    page.evaluate("AP.go('sap')")
    page.locator("#sap-lines").fill(text)


def quiet(page):
    page.wait_for_function(
        "!document.querySelector('[data-busy]') && !AP.store.refreshing && !AP.store.saving"
    )


def paid(n, amount, vendor):
    from datetime import date

    d = date.today()
    return f"159900{n:04}\t{d.month}/{d.day}/{d.year}\t{amount:,.2f}-\tPayment to {vendor}"


def folder(app, number):
    """The folder an invoice's PDF is in now. AP refreshes by itself after filing and gives the
    PDFs new ids, so the id and its place are read with no refresh in between."""
    ws = app.api._need()
    with ws._lock:
        i = next(i for i in ws.snapshot_json()["invoices"] if i["number"] == number)
        return ws.pdf_path(i["file_id"])  # the page can show it wherever it is now


def test_payments_pick_tick_stamp_and_put_one_back(app, page):
    ready(app, page)
    page.wait_for_function("!AP.store.refreshing", timeout=30_000)
    text = [paid(1, 1980, "Gull Bay Cleaning"), paid(2, 6489.48, "Saffron Catering")]
    snap = app.api.snapshot()["snapshot"]
    osprey = next(i for i in snap["invoices"] if i["stage"] == "to_pay" and i["company"] == "1391"
                  and i["vendor"] == "Osprey Insurance")  # fmt: skip
    text[1] = paid(2, osprey["amount"], osprey["vendor"])
    put(page, "\n".join(text))
    page.locator("#sap-company-row").wait_for()
    assert page.locator("#sap-run").is_disabled()
    page.locator('#sap-company [value="1391"]').click()
    pays = page.locator(".am-pay")
    pays.nth(1).wait_for()
    quiet(page)
    gull, other = pays.nth(0), pays.nth(1)
    assert gull.locator("input:checked").count() == 4  # three invoices less the credit memo
    assert other.locator("input:checked").count() == 1

    gull.locator("tr", has_text="GB-702").locator(".s4-checkbox").click()
    gull.locator(".s4-status", has_text="$815.50 Short").wait_for()
    quiet(page)
    page.locator("#bar-note", has_text="1 payment to review").wait_for()
    assert "File 4 Invoices" in page.locator("#sap-run").inner_text()
    gull.locator("tr", has_text="GB-702").locator(".s4-checkbox").click()
    gull.locator(".s4-status", has_text="Matched").wait_for()
    quiet(page)
    page.locator("#sap-run").click()
    page.locator(".s4-snackbar", has_text="Filed 5 invoices").wait_for()
    page.wait_for_function("document.querySelector('#sap-lines').value === ''")
    page.locator("#sap-after [data-enter]").nth(4).wait_for()
    assert folder(app, "GB-703").parent.parent.parent.name == "Gull Bay Cleaning"
    assert fillsign.look(folder(app, "GB-703").read_bytes()).stamp.numbers[1] == "1599000001"

    page.evaluate("AP.open('invoice', AP.store.snap.invoices.find(i => i.number === 'GB-703').id)")
    page.locator("#invoice-work", has_text="Paid. Enter the Payment Date").wait_for()
    page.locator("#invoice-side .am-viewer-pages canvas").first.wait_for()
    page.evaluate("AP.go('sap')")

    # one of them was not paid after all: it goes back by itself, however many came after it
    quiet(page)
    page.locator("#sap-after [data-enter]", has_text="GB-703").get_by_role(
        "button", name="Remove Stamp").click()  # fmt: skip
    page.wait_for_function("document.querySelectorAll('#sap-after [data-enter]').length === 4")
    quiet(page)
    assert folder(app, "GB-703").parent.name == RECORDED
    assert folder(app, "GB-701").parent.name != RECORDED

    # and the rest of that press together, from History
    page.evaluate("AP.go('history')")
    page.locator("[data-undo-batch]", has_text="Undo All 4").click()
    page.locator(".s4-snackbar", has_text="Undone").wait_for()
    quiet(page)
    assert folder(app, "GB-701").parent.name == RECORDED
    page.locator(".am-hist-group", has_text="Undone").first.wait_for()


def test_an_invoice_is_paid_by_one_payment(app, page):
    ready(app, page)
    page.wait_for_function("!AP.store.refreshing", timeout=30_000)
    put(page, paid(1, 640, "Gull Bay Cleaning") + "\n" + paid(2, 640, "Gull Bay Cleaning"))
    page.locator('#sap-company [value="1391"]').click()
    pays = page.locator(".am-pay")
    pays.nth(1).wait_for()
    quiet(page)
    assert pays.locator("input:checked").count() == 0  # two fit: AP does not guess
    pays.nth(0).locator("tr", has_text="GB-701").locator(".s4-checkbox").click()
    pays.nth(1).locator("tr", has_text="GB-701").get_by_text("Selected for 1599000001").wait_for()
    quiet(page)
    # it was the other payment after all: selecting it there moves it
    pays.nth(1).locator("tr", has_text="GB-701").locator(".s4-checkbox").click()
    pays.nth(0).locator("tr", has_text="GB-701").get_by_text("Selected for 1599000002").wait_for()
    quiet(page)
    assert pays.nth(0).locator("tr", has_text="GB-701").locator("input:checked").count() == 0
    assert pays.nth(1).locator("tr", has_text="GB-701").locator("input:checked").count() == 1


def test_invoices_and_payments_in_one_paste(app, page, lines):
    """The recorded invoices are filed first, then the payments that came with them are shown."""
    (one, _, _), _ = lines
    put(page, paid(1, 1980, "Gull Bay Cleaning") + "\n" + one)
    page.locator("#sap-rows", has_text="1 payment also pasted").wait_for()
    assert page.locator("#sap-company-row").is_hidden()
    page.get_by_role("button", name="Go to Payments").click()
    page.locator("#sap-company-row").wait_for()
    page.locator('#sap-company [value="1391"]').click()
    page.get_by_role("button", name="Go to Invoices").click()
    page.locator("#sap-rows", has_text="1 payment also pasted").wait_for()
    assert page.locator("#sap-rows input:checked").count() == 1
    page.keyboard.press("Control+Enter")
    page.locator(".s4-snackbar", has_text="Filed 1 invoice").wait_for()
    page.locator("#sap-company-row").wait_for()
    assert page.locator("#sap-lines").input_value().startswith("1599000001")
    page.locator('#sap-company [value="1391"]').click()
    page.locator(".am-pay .s4-status", has_text="Matched").wait_for()


def test_any_invoice_can_be_found_for_a_payment(app, page):
    """The vendor SAP names has nothing open: the person finds the invoice."""
    ready(app, page)
    page.wait_for_function("!AP.store.refreshing", timeout=30_000)
    put(page, paid(1, 640, "Another Name Entirely"))
    page.locator('#sap-company [value="1391"]').click()
    page.locator(".am-pay", has_text="No open invoices for this vendor").wait_for()
    page.get_by_role("button", name="Find Invoice").click()
    first = page.locator("#picker-list [data-pick]").first
    first.wait_for()
    assert "$640.00" in first.inner_text()  # the same amount comes first
    page.locator("#picker-find").fill("gb-701")
    page.keyboard.press("Enter")
    row = page.locator(".am-pay tr", has_text="GB-701")
    row.locator("input:checked").wait_for(state="attached")
    quiet(page)
    assert "Gull Bay Cleaning" in row.inner_text()  # another vendor than the payment's is said
    page.locator(".am-pay .s4-status", has_text="Matched").wait_for()
    assert page.locator("#picker-find").count() == 0


def test_a_pdf_is_selected_for_a_number_ap_cannot_place(app, page, lines):
    (_, first, _), _ = lines
    paste(page, "5599000009")
    assert page.locator("#sap-rows input:checked").count() == 0
    page.get_by_role("button", name="Select PDF").click()
    find = page.locator("#picker-find")
    page.locator("#picker-list [data-pick]").first.wait_for()
    find.fill("nothing has this name")
    page.locator("#picker-list", has_text="No results.").wait_for()
    find.press("Escape")
    assert find.count() == 0
    page.get_by_role("button", name="Select PDF").click()
    page.locator("#picker-list [data-pick]").first.wait_for()
    find.fill(first["number"])
    page.locator("#picker-list [data-pick]").first.click()
    quiet(page)
    row = page.locator("#sap-rows tbody tr", has_text=first["number"]).first
    row.locator("input:checked").wait_for(state="attached")
    page.get_by_role("button", name="Change PDF").wait_for()
    page.locator("#sap-run").click()
    page.locator(".s4-snackbar", has_text="Filed 1 invoice").wait_for()


def test_two_payments_of_one_invoice(app, page):
    ready(app, page)
    page.wait_for_function("!AP.store.refreshing", timeout=30_000)
    snap = app.api.snapshot()["snapshot"]
    osprey = next(i for i in snap["invoices"] if i["stage"] == "to_pay" and i["company"] == "1391"
                  and i["vendor"] == "Osprey Insurance")  # fmt: skip
    part = round(osprey["amount"] - 1000, 2)
    put(page, f"{paid(1, part, osprey['vendor'])}\n{paid(2, 1000, osprey['vendor'])}")
    page.locator('#sap-company [value="1391"]').click()
    first, second = page.locator(".am-pay").nth(0), page.locator(".am-pay").nth(1)
    first.get_by_text("Together with payment 1599000002").wait_for()
    quiet(page)
    first.locator("[data-hint]").click()  # one press selects it for both
    for one in (first, second):
        one.locator(".s4-status", has_text="Matched").wait_for()
    quiet(page)
    assert "File 1 Invoice" in page.locator("#sap-run").inner_text()
    second.locator("input:checked").locator("xpath=..").click()
    first.locator(".s4-status", has_text="$1,000.00 Over").wait_for()
    quiet(page)
    second.locator("tr", has_text=osprey["number"]).locator(".s4-checkbox").click()
    first.locator(".s4-status", has_text="Matched").wait_for()
    quiet(page)
    page.locator("#sap-run").click()
    page.locator(".s4-snackbar", has_text="Filed 1 invoice").wait_for()
    stamp = fillsign.look(folder(app, osprey["number"]).read_bytes()).stamp.numbers
    assert stamp[1:] == ("1599000001", "1599000002")
