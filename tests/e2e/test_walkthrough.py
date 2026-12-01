"""One made-up invoice through the whole demo, screenshot by screenshot (Arko: "Show me a
screenshot by screenshot of processing one invoice").

At 1920×1080, device scale 2 (a person looks at these). Screenshots are saved, in order, to the
folder named by ``AP_WALKTHROUGH_DIR`` (nothing is saved when it is unset): ``01-setup.png`` …
``08-history.png``, with ``04-folders.txt``, ``06-folders.txt`` and ``07-folders.txt`` listing the
demo folder, and ``steps.txt`` saying what each step showed and which ones were broken. A broken
step is screenshotted as it is and the walk carries on the way a person would get round it (each
glitch has its own strict-xfail test in ``test_flow_*.py``); the test fails only if the walk
cannot reach the end.
"""

from __future__ import annotations

import os
from pathlib import Path

from playwright.sync_api import expect

from .conftest import TODAY
from .flow import (
    EMAILS,
    HTML,
    KNOWN_PAGE_ERRORS,
    PO,
    VENDOR_ID,
    fill_invoice,
    flag,
    go,
    menu,
    msg,
    open_email,
    open_tab,
    pdf,
    tree,
    write_exports,
)

SUBJECT = EMAILS["Invoice MU-1001.msg"]
NAME = "Made Up Supplies Inv. MU-1001 11-20-2026 $1,250.00.pdf"


class Walk:
    def __init__(self, page, out: Path | None, folder: Path):
        self.page, self.out, self.folder = page, out, folder
        self.notes: list[str] = []

    def shot(self, name: str) -> None:
        self.page.wait_for_timeout(350)  # let the motion settle, as a person's eye does
        if self.out:
            self.page.screenshot(path=str(self.out / name))

    def folders(self, name: str) -> None:
        if self.out:
            (self.out / name).write_text(tree(self.folder), encoding="utf-8")

    def note(self, step: str, ok: bool, text: str) -> None:
        self.notes.append(f"{step}: {'OK' if ok else 'BROKEN'}: {text}")

    def check(self, step: str, fn, text: str) -> bool:
        """Run one expectation; a failure is noted (the step is broken), never raised."""
        try:
            fn()
        except AssertionError as exc:
            self.note(step, False, f"{text} ({str(exc).splitlines()[0]})")
            return False
        return True


def _reload(page) -> None:
    page.reload()
    page.wait_for_function("window.AP && AP.backend === 'pywebview' && AP.mode === 'folder'")


def test_one_invoice_screenshot_by_screenshot(browser, harness, api, demo_dir):
    where = os.environ.get("AP_WALKTHROUGH_DIR")
    out = Path(where) if where else None
    if out:
        out.mkdir(parents=True, exist_ok=True)
    ctx = browser.new_context(viewport={"width": 1920, "height": 1080}, device_scale_factor=2)
    ctx.add_init_script(path=str(Path(__file__).with_name("shim.js")))
    ctx.grant_permissions(["clipboard-read", "clipboard-write"])
    page = ctx.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(harness.url)
    page.wait_for_function("window.AP && AP.backend === 'pywebview'")
    w = Walk(page, out, demo_dir)
    try:
        _walk(w, harness, api, demo_dir)
    finally:
        known = [e for e in errors if any(k in e for k in KNOWN_PAGE_ERRORS.values())]
        if known:
            w.notes.append(f"Page errors seen on the way (known glitches): {len(known)}")
        if out:
            (out / "steps.txt").write_text("\n".join(w.notes) + "\n", encoding="utf-8")
        ctx.close()
    unknown = [e for e in errors if not any(k in e for k in KNOWN_PAGE_ERRORS.values())]
    assert not unknown, unknown
    assert (demo_dir / "Paid Invoices" / NAME).is_file(), w.notes


def _walk(w: Walk, harness, api, folder: Path) -> None:
    page = w.page

    # 1. File → Set Up a Demo Folder…
    page.evaluate("localStorage.setItem('ap-demo-sample', '0')")  # its own made-up files
    harness.window.dialog_answer = [str(folder)]
    with page.expect_navigation():
        menu(page, "File", "Set Up a Demo Folder")
    page.wait_for_function("window.AP && AP.mode === 'folder'")
    expect(page.locator(".s4-snackbar")).to_contain_text("Demo folder ready")
    w.shot("01-setup.png")
    w.note("1 Set up", True, "File → Set Up a Demo Folder…: four folders made, status bar shows "
           "'Demo Folder: AP Demo'.")

    # the morning's SAP exports, loaded on SAP Data (no screenshot: not one invoice's step)
    write_exports(folder / "AP App" / "SAP Exports", TODAY)
    go(page, "sapdata")
    page.locator('.s4-view[data-view=sapdata] [data-cmd="exports.load"]').click()
    expect(page.locator(".s4-snackbar").last).to_contain_text("Loaded.")

    # 2. the email arrives in the Inbox
    (folder / "Inbox" / "Invoice MU-1001.msg").write_bytes(msg(
        SUBJECT, [("MU-1001.pdf", pdf("MU-1001", "1250.00"))], html=HTML))
    go(page, "inbox")
    open_email(page, SUBJECT)
    page.frame_locator("iframe.ap-em-body").get_by_text("Please find our").wait_for()
    w.shot("02-email.png")
    w.note("2 Email", True, "The email: header, its body, the PDF as a tab and in Attachments.")

    # 3. flag the PDF as Invoice and fill in the form
    open_tab(page, "MU-1001.pdf")
    flag(page, 0, "invoice")
    fill_invoice(page)
    page.locator("#in-requestor").blur()
    w.shot("03-form.png")
    w.note("3 Form", True, "Flagged Invoice; Invoice No., Date, Amount and PO suggested from the "
           "PDF; Company and Vendor filled in.")

    # 4. Add Invoice: the PDF goes to Pending Invoices, the email to Inbox/Done
    page.locator("[data-in-add]").click()
    expect(page.locator(".s4-snackbar").last).to_contain_text("added")
    page.wait_for_timeout(500)
    w.shot("04-pending.png")
    w.folders("04-folders.txt")
    ok = (folder / "Pending Invoices" / NAME).is_file()
    w.note("4 Add", ok, "PDF named and filed in Pending Invoices; email moved to Inbox/Done.")

    # 5. Match: pick the PO and its GR (today's exports were loaded first thing)
    box = page.locator("[data-in-match]")
    box.locator("[data-mp-open]").click()
    expect(box.locator("[data-mp-check]")).to_be_visible()
    covers = w.check("5 Match", lambda: expect(box.locator("[data-mp-check]")).not_to_contain_text(
        "another supplier", timeout=1500),
        "Match Now in the Inbox: 'No GR check: the PO is for another supplier'; the invoice has "
        "no SAP vendor ID and the Inbox had no way to give one (GLITCH-1)")
    if not covers:
        if w.out:
            page.screenshot(path=str(w.out / "05-match-inbox-dead-end.png"))
        # the way round: type the vendor ID on the invoice page, then Match from there
        _reload(page)
        go(page, "invoices")
        page.locator("#inv-table tbody tr", has_text="MU-1001").locator("[data-page-open]").click()
        page.locator('[data-inv-details] .s4-inline-edit[data-field="vendor_id"]').click()
        page.keyboard.type(VENDOR_ID)
        page.keyboard.press("Enter")
        expect(page.locator(".s4-snackbar").last).to_contain_text("changed")
        page.locator('.s4-subpage[data-page=invoice] [data-cmd="invoice.match"]').click()
        box = page.locator(".s4-subpage[data-page=match] [data-m-panel]")
        w.check("5 Match", lambda: expect(page.locator(".s4-subpage[data-page=invoice]")
                                          ).to_be_hidden(timeout=1500),
                "Match from the invoice page opens UNDER the invoice page, both on screen "
                "(GLITCH-12)")
    if box.locator("[data-mp-vendor-use]").count():  # no vendor ID: a person accepts the PO's
        box.locator("[data-mp-vendor-use]").click()
        expect(page.locator(".s4-snackbar").last).to_contain_text("Vendor ID set to")
    box.locator(f'[data-mp-rec^="{PO}|"]').first.check(force=True)
    expect(box.locator("[data-mp-check]")).to_contain_text("Covers")
    box.locator("[data-mp-use]").click()
    expect(page.locator(".s4-snackbar").last).to_contain_text("Ready to Record")
    if not covers:
        page.locator(".s4-subpage[data-page=match]").scroll_into_view_if_needed()
    w.shot("05-match.png")
    inv_id = max(r["id"] for r in api.invoices()["invoices"])
    w.note("5 Match", api.invoice(inv_id)["invoice"]["status"] == "Ready to Record",
           "PO line and GR ticked, Use This Match: 'Ready to Record: the picked GR covers it.'")

    # 6. Record in SAP: copy boxes, the SAP document number, Confirm Recorded
    go(page, "record")
    listed = w.check("6 Record", lambda: expect(
        page.locator(".s4-view[data-view=record] [data-page-open]", has_text="MU-1001")
    ).to_be_visible(timeout=1500), "Record in SAP still shows the list from when the app "
        "opened: the invoice just made Ready is not there until the app is reloaded (GLITCH-18)")
    if not listed:
        _reload(page)
        go(page, "record")
    page.locator(".s4-view[data-view=record] [data-page-open]", has_text="MU-1001").click()
    boxes = page.locator(".s4-subpage[data-page=record-invoice] .ap-copy")
    for i in range(3):
        boxes.nth(i).click()
    page.fill("#rec-sapdoc", "5500001234")
    expect(page.locator("[data-rec-confirm]")).to_be_enabled()
    w.shot("06-record.png")
    page.locator("[data-rec-confirm]").click()
    expect(page.locator(".s4-snackbar").last).to_contain_text("Recorded 5500001234")
    w.folders("06-folders.txt")
    w.note("6 Record", (folder / "Recorded Invoices" / NAME).is_file(),
           "Three boxes copied (Next moves down), SAP Document # typed, Confirm Recorded: PDF "
           "stamped and moved to Recorded Invoices; the snackbar offers Undo.")

    # the Record Invoice page closes itself (back through history) after the last Ready
    # invoice; a person sees it close before clicking on, so wait as they would
    expect(page.locator(".s4-subpage[data-page=record-invoice]")).to_be_hidden()
    expect(page.locator(".s4-view[data-view=record]")).to_be_visible()

    # 7. Payments: Mark Paid with the payment number typed
    go(page, "payments")
    expect(page.locator(".s4-view[data-view=record]")).to_be_hidden()  # one screen at a time
    shown = w.check("7 Pay", lambda: expect(page.locator("#pay-table tbody tr", has_text="MU-1001")
                                            ).to_be_visible(timeout=1500),
                    "Payments does not show the invoice just recorded until the app is reloaded "
                    "(GLITCH-15)")
    if not shown:
        _reload(page)
        go(page, "payments")
    page.locator("#pay-table tbody tr", has_text="MU-1001").locator("label.s4-checkbox").click()
    page.locator("[data-pay-open]").click()
    page.fill("#pay-num", "1500004321")
    expect(page.locator("[data-pay-confirm]")).to_be_enabled()
    w.shot("07-pay.png")
    page.locator("[data-pay-confirm]").click()
    expect(page.locator(".s4-snackbar").last).to_contain_text("paid")
    w.shot("07-paid.png")
    w.folders("07-folders.txt")
    w.note("7 Pay", (folder / "Paid Invoices" / NAME).is_file(),
           "Selected, Pay Selected…, payment number typed, Confirm Paid: stamped and moved to "
           "Paid Invoices.")

    # 8. the invoice's History
    go(page, "invoices")
    row = page.locator("#inv-table tbody tr", has_text="MU-1001")
    fresh = w.check("8 History", lambda: expect(row).to_contain_text("Paid", timeout=1500),
                    "The Invoices list still says Recorded after paying (GLITCH-6)")
    if not fresh:
        _reload(page)
        go(page, "invoices")
    row.locator("[data-page-open]").click()
    page.locator("#inv-tab-history").click()
    expect(page.locator("[data-inv-history] li").first).to_be_visible()
    w.shot("08-history.png")
    w.note("8 History", True, "History on the invoice page, every step with who and when.")
