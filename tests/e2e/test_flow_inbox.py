"""Step 2 of the demo: emails in the demo folder's Inbox, shown like emails; attachments as tabs;
flags; the intake form; Add Invoice (PDF to Pending Invoices, email to Inbox/Done); Undo; a file
dropped in while the Inbox is open."""

from __future__ import annotations

import base64

import pytest
from playwright.sync_api import expect

from .flow import (
    EMAILS,
    VENDOR,
    VENDOR_ID,
    add_invoice,
    added_by_api,
    drop_emails,
    eml,
    fill_invoice,
    flag,
    go,
    msg,
    open_email,
    open_tab,
    page_errors,
    pdf,
    reload,
    shot,
    tree_item,
)

MU1001, TWO, NONE, EML = (EMAILS[k] for k in EMAILS)
# the contrast of an element's text on its own background, any CSS colour format (a canvas reads
# it back), the text's alpha and the element's opacity counted
CONTRAST = """sel => {
  const el = document.querySelector(sel), cs = getComputedStyle(el);
  const cv = document.createElement('canvas'); cv.width = cv.height = 1;
  const cx = cv.getContext('2d', { willReadFrequently: true });
  const px = c => { cx.clearRect(0, 0, 1, 1); cx.fillStyle = c; cx.fillRect(0, 0, 1, 1);
                    return Array.from(cx.getImageData(0, 0, 1, 1).data); };
  const bg = px(cs.backgroundColor), fg = px(cs.color), a = fg[3] / 255 * Number(cs.opacity);
  const mix = [0, 1, 2].map(i => fg[i] * a + bg[i] * (1 - a));
  const lum = c => { const l = c.map(v => { v /= 255;
      return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; });
    return 0.2126 * l[0] + 0.7152 * l[1] + 0.0722 * l[2]; };
  const x = lum(mix), y = lum(bg.slice(0, 3));
  return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05);
}"""
PENDING_NAME = "Made Up Supplies Inv. MU-1001 11-20-2026 $1,250.00.pdf"


@pytest.fixture
def inbox(folder):
    drop_emails(folder / "Inbox")
    return folder / "Inbox"


def _add_mu1001(page):
    open_email(page, MU1001)
    open_tab(page, "MU-1001.pdf")
    flag(page, 0, "invoice")
    fill_invoice(page)
    add_invoice(page)


def test_every_email_shows_like_an_email(page, inbox, scratch):
    go(page, "inbox")
    expect(page.locator("[data-in-count]")).to_have_text("4 Waiting")
    for subject, tabs in ((MU1001, ["Email", "MU-1001.pdf", "MU-1001 lines.xlsx"]),
                          (TWO, ["Email", "MU-2001.pdf", "MU-2002.pdf"]),
                          (EML, ["Email", "MU-3001.pdf"])):
        open_email(page, subject)
        meta = page.locator("[data-in-pane=email] .ap-em-meta")
        expect(meta).to_contain_text("From")
        expect(meta).to_contain_text("seller.example")
        expect(page.locator("[data-in-tabs] [data-in-tab]")).to_have_text(tabs)
        expect(page.locator("[data-in-atts] [data-in-att-row]")).to_have_count(len(tabs) - 1)
        expect(page.frame_locator("iframe.ap-em-body").locator("body")).not_to_be_empty()
    open_email(page, MU1001)
    expect(page.frame_locator("iframe.ap-em-body").locator("b")).to_have_text("November")
    shot(page, scratch, "inbox-email-html")
    open_email(page, NONE)
    expect(page.locator("[data-in-atts]")).to_contain_text("This email has no attachment.")
    expect(page.locator("[data-in-done]")).to_be_visible()
    expect(page.frame_locator("iframe.ap-em-body").get_by_text("invoice 77")).to_be_visible()


def test_attachment_tabs_show_the_pdf_and_the_sheet(page, inbox, scratch):
    open_email(page, MU1001)
    open_tab(page, "lines.xlsx")
    sheet = page.locator("[data-in-pane=sheet]")
    expect(sheet).to_be_visible()
    expect(sheet).to_contain_text("Widget (made up)")
    expect(sheet).to_contain_text("Values Only")
    shot(page, scratch, "inbox-xlsx")
    open_tab(page, "MU-1001.pdf")
    expect(page.locator("[data-in-viewer]")).to_be_visible()
    expect(page.locator("[data-in-viewer] .ap-viewer-text")).to_contain_text("MU-1001")
    expect(sheet).to_be_hidden()
    open_tab(page, "Email")
    expect(page.locator("[data-in-pane=email]")).to_be_visible()


def test_flagging_shows_the_form_with_suggestions(page, inbox, scratch):
    open_email(page, MU1001)
    open_tab(page, "MU-1001.pdf")
    expect(page.locator("[data-in-form]")).to_contain_text("Flag this PDF as an Invoice")
    flag(page, 0, "invoice")
    expect(page.locator("#in-invoice_number")).to_have_value("MU-1001")
    expect(page.locator("#in-amount")).to_have_value("1250.00")
    expect(page.locator("[data-in-att-row='0']")).to_contain_text("To Add")
    shot(page, scratch, "inbox-flagged")


def test_flagging_suggests_the_po_printed_on_the_pdf(page, inbox):
    open_email(page, MU1001)
    open_tab(page, "MU-1001.pdf")
    flag(page, 0, "invoice")
    expect(page.locator("#in-invoice_number")).to_have_value("MU-1001")
    page.wait_for_timeout(500)
    tags = page.evaluate("S4.tagInput.values(document.querySelector('[data-in-field=po_numbers]'))")
    assert tags == ["4510099001"]


def test_company_is_not_guessed_as_1279(page, inbox):
    open_email(page, MU1001)
    open_tab(page, "MU-1001.pdf")
    flag(page, 0, "invoice")
    expect(page.locator("#in-invoice_number")).to_have_value("MU-1001")
    assert page.locator("#in-company").input_value() != "1279"


def test_add_invoice_files_the_pdf_in_pending_invoices(page, inbox, request, scratch):
    _add_mu1001(page)
    assert (inbox.parent / "Pending Invoices" / PENDING_NAME).is_file()
    row = page.locator("[data-in-att-row='0']")
    expect(row).to_contain_text("Added")
    expect(page.locator("[data-in-match]")).to_contain_text("is added. Match it")
    # the xlsx is not handled yet: the email stays in the Inbox
    assert (inbox / "Invoice MU-1001.msg").is_file()
    shot(page, scratch, "inbox-added")
    page_errors(page, request)  # the page error after Add is GLITCH-2, checked below


def test_add_invoice_raises_no_page_error(page, inbox, request):
    _add_mu1001(page)
    page.wait_for_timeout(800)
    assert page_errors(page, request) == []


def test_added_flag_stays_readable(page, inbox, request):
    _add_mu1001(page)
    page.wait_for_timeout(500)
    ratio = page.evaluate(CONTRAST, '[data-in-flag="0"][value="invoice"]')
    page_errors(page, request)
    assert ratio >= 3, ratio


def test_email_moves_to_done_once_every_attachment_is_handled(page, inbox, request, scratch):
    _add_mu1001(page)
    page.locator('[data-in-flag="1"][value="other"]').click()
    expect(page.locator(".s4-snackbar").last).to_contain_text("Done")
    assert not (inbox / "Invoice MU-1001.msg").exists()
    assert (inbox / "Done" / "Invoice MU-1001.msg").is_file()
    expect(tree_item(page, "Invoice MU-1001")).to_have_count(0)
    expect(page.locator("[data-in-count]")).to_have_text("3 Waiting")
    shot(page, scratch, "inbox-done")
    page_errors(page, request)


def test_two_pdfs_in_one_email_are_two_invoices(page, inbox, request):
    open_email(page, TWO)
    for i, name, no in ((0, "MU-2001.pdf", "MU-2001"), (1, "MU-2002.pdf", "MU-2002")):
        open_tab(page, name)
        flag(page, i, "invoice")
        expect(page.locator("#in-invoice_number")).to_have_value(no)
        fill_invoice(page, po="4510099002")
        page.locator("[data-in-add]").click()
        expect(page.locator(f"[data-in-att-row='{i}']")).to_contain_text("Added") if i == 0 \
            else expect(page.locator(".s4-snackbar").last).to_contain_text("Done")
    pending = sorted(p.name for p in (inbox.parent / "Pending Invoices").iterdir())
    assert [n.split(" ")[4] for n in pending] == ["MU-2001", "MU-2002"], pending
    assert (inbox / "Done" / "Two invoices.msg").is_file()
    page_errors(page, request)


def test_an_eml_invoice_can_be_added(page, inbox, request):
    open_email(page, EML)
    open_tab(page, "MU-3001.pdf")
    flag(page, 0, "invoice")
    fill_invoice(page, po="4510099001")
    page.locator("[data-in-add]").click()
    expect(page.locator(".s4-snackbar").last).to_contain_text("Done")
    assert (inbox / "Done" / "Invoice MU-3001.eml").is_file()
    assert any("MU-3001" in p.name for p in (inbox.parent / "Pending Invoices").iterdir())
    page_errors(page, request)


def test_an_email_with_no_attachment_is_marked_done(page, inbox, request):
    open_email(page, NONE)
    page.locator("[data-in-done]").click()
    expect(page.locator(".s4-snackbar").last).to_contain_text("Done")
    assert (inbox / "Done" / "No attachment.msg").is_file()
    expect(page.locator("[data-in-count]")).to_have_text("3 Waiting")


def test_undo_add_takes_the_invoice_back(page, inbox, request, scratch):
    _add_mu1001(page)
    pending = inbox.parent / "Pending Invoices" / PENDING_NAME
    assert pending.is_file()
    page.locator("[data-in-att-undo]").click()
    expect(page.locator("[data-in-att-row='0']")).not_to_contain_text("Added")
    assert not pending.exists()
    assert (inbox / "Invoice MU-1001.msg").is_file()
    shot(page, scratch, "inbox-undone")
    page_errors(page, request)


def test_undo_add_also_takes_back_the_match_offer(page, inbox, request):
    _add_mu1001(page)
    page.locator("[data-in-att-undo]").click()
    expect(page.locator("[data-in-att-row='0']")).not_to_contain_text("Added")
    page_errors(page, request)
    expect(page.locator("[data-in-match]")).to_be_empty()


@pytest.mark.xfail(strict=True, reason="GLITCH-6: the Invoices list still shows 'The Register "
                   "Is Empty' after an invoice is added (it only loads at start)")
def test_the_invoices_list_shows_the_invoice_just_added(page, inbox, request, scratch):
    go(page, "invoices")  # opened once before, as a person clicking around does
    _add_mu1001(page)
    page_errors(page, request)
    go(page, "invoices")
    shot(page, scratch, "invoices-after-add")
    expect(page.locator("#inv-table tbody tr", has_text="MU-1001")).to_be_visible(timeout=3000)


@pytest.mark.xfail(strict=True, reason="GLITCH-7: the status bar keeps '0 Invoices' after an "
                   "invoice is added")
def test_the_status_bar_counts_the_invoice_just_added(page, inbox, request):
    _add_mu1001(page)
    page_errors(page, request)
    expect(page.locator("#sb-db-text")).to_contain_text("1 Invoice", timeout=3000)


def test_a_file_dropped_in_while_the_inbox_is_open_appears(page, inbox, request):
    go(page, "inbox")
    expect(page.locator("[data-in-count]")).to_have_text("4 Waiting")
    (inbox / "Late arrival.msg").write_bytes(
        msg("Late invoice MU-4001", [("MU-4001.pdf", pdf("MU-4001", "10.00"))]))
    # the Inbox re-reads the folder every 5 seconds while it is open
    expect(tree_item(page, "Late invoice MU-4001")).to_be_visible(timeout=7000)
    expect(page.locator("[data-in-count]")).to_have_text("5 Waiting")


def test_a_file_dropped_in_meanwhile_shows_on_coming_back(page, inbox, request):
    go(page, "inbox")
    expect(page.locator("[data-in-count]")).to_have_text("4 Waiting")
    go(page, "overview")
    (inbox / "Late arrival.msg").write_bytes(
        msg("Late invoice MU-4001", [("MU-4001.pdf", pdf("MU-4001", "10.00"))]))
    go(page, "inbox")
    expect(tree_item(page, "Late invoice MU-4001")).to_be_visible(timeout=2000)


def test_the_sidebar_lists_waiting_files_before_the_inbox_is_opened(page, inbox, scratch):
    # the emails arrived after the page loaded; the person is on Overview and looks at the rail
    page.reload()
    page.wait_for_function("window.AP && AP.mode === 'folder'")
    page.wait_for_timeout(1500)
    shot(page, scratch, "rail-before-inbox")
    expect(tree_item(page, "Invoice MU-1001")).to_be_visible(timeout=2000)
    assert VENDOR  # (made-up data only)


def test_clicking_another_email_in_the_list_is_clean(page, inbox, request):
    go(page, "inbox")
    expect(page.locator("[data-in-count]")).to_have_text("4 Waiting")
    tree_item(page, "Two invoices").click()
    expect(page.locator("[data-in-pane=email] .ap-em-subject")).to_have_text(TWO)
    errors = page_errors(page, request)
    focused = page.evaluate("document.activeElement && document.activeElement.closest"
                            "('#inbox-files') !== null")
    assert errors == [] and focused, (errors, focused)


# -- the Vendor ID field (GLITCH-1, the Inbox side) ----------------------------------------------

def _open_flagged(page, subject, att):
    open_email(page, subject)
    open_tab(page, att)
    flag(page, 0, "invoice")
    page.locator("#in-invoice_number").wait_for()
    expect(page.locator("[data-in-field=invoice_number]")).to_have_class(
        "s4-text-field ap-suggested")


def _saved_vendor_id(api):
    inv = max(r["id"] for r in api.invoices()["invoices"])
    return api.invoice(inv)["invoice"]["vendor_id"]


def test_vendor_id_is_suggested_from_a_known_vendor_record_and_saved(page, api, inbox):
    """A vendor record (SAP Data) knows the vendor: typing the name suggests its SAP number."""
    api._store.add_record("sapdata", "vendor", VENDOR_ID, {"id": VENDOR_ID, "name": VENDOR},
                          by="Pat Example")
    page.reload()
    page.wait_for_function("window.AP && AP.mode === 'folder'")
    (inbox / "Other.msg").write_bytes(
        msg("Invoice XY-1", [("XY-1.pdf", pdf("XY-1", "10.00", vendor="Printed Name Co"))]))
    _open_flagged(page, "Invoice XY-1", "XY-1.pdf")
    expect(page.locator("#in-vendor_id")).to_have_value("")  # the PDF's name is not a known one
    page.select_option("#in-company", "1391")
    page.fill("#in-vendor_name", VENDOR)
    page.keyboard.press("Escape")
    expect(page.locator("#in-vendor_id")).to_have_value(VENDOR_ID)
    field = page.locator("[data-in-field=vendor_id]")
    expect(field).to_have_class("s4-text-field ap-suggested")
    expect(field).to_contain_text("Suggested")
    page.fill("#in-requestor", "Pat Example")
    page.keyboard.press("Escape")
    add_invoice(page)
    assert _saved_vendor_id(api) == VENDOR_ID


def test_vendor_id_is_suggested_from_an_earlier_invoice(page, api, folder):
    added_by_api(api, folder)  # MU-1001 with vendor ID 100777
    reload(page)
    (folder / "Inbox" / "Second.msg").write_bytes(
        msg("Invoice MU-1002", [("MU-1002.pdf", pdf("MU-1002", "10.00", po=None))]))
    _open_flagged(page, "Invoice MU-1002", "MU-1002.pdf")
    expect(page.locator("#in-vendor_id")).to_have_value(VENDOR_ID)  # named on the PDF
    expect(page.locator("[data-in-field=vendor_id]")).to_have_class("s4-text-field ap-suggested")
    page.fill("#in-vendor_name", "Somebody Else")  # another name: the number goes
    page.keyboard.press("Escape")
    expect(page.locator("#in-vendor_id")).to_have_value("")
    page.fill("#in-vendor_name", VENDOR)
    page.keyboard.press("Escape")
    expect(page.locator("#in-vendor_id")).to_have_value(VENDOR_ID)


def test_an_unknown_vendor_has_no_id_and_a_typed_one_is_saved(page, api, inbox):
    _open_flagged(page, MU1001, "MU-1001.pdf")
    expect(page.locator("#in-vendor_id")).to_have_value("")
    page.select_option("#in-company", "1391")
    page.fill("#in-vendor_name", "Brand New Vendor")
    page.keyboard.press("Escape")
    page.wait_for_timeout(600)
    expect(page.locator("#in-vendor_id")).to_have_value("")
    page.fill("#in-vendor_id", "200123")
    expect(page.locator("[data-in-field=vendor_id]")).not_to_have_class(
        "s4-text-field ap-suggested")
    page.fill("#in-requestor", "Pat Example")
    page.keyboard.press("Escape")
    add_invoice(page)
    assert _saved_vendor_id(api) == "200123"


# -- the company in a demo folder (GLITCH-9) -----------------------------------------------------

def test_the_last_company_picked_is_suggested_next_time(page, inbox):
    _open_flagged(page, MU1001, "MU-1001.pdf")
    expect(page.locator("#in-company")).to_have_value("")
    page.select_option("#in-company", "1320")
    page.reload()
    page.wait_for_function("window.AP && AP.mode === 'folder'")
    _open_flagged(page, TWO, "MU-2001.pdf")
    expect(page.locator("#in-company")).to_have_value("1320")
    expect(page.locator("[data-in-field=company]")).to_have_class("s4-text-field ap-suggested")


def test_adding_without_a_company_asks_for_one(page, inbox):
    _open_flagged(page, MU1001, "MU-1001.pdf")
    page.fill("#in-vendor_name", VENDOR)
    page.keyboard.press("Escape")
    page.locator("[data-in-add]").click()
    expect(page.locator("[data-in-field=company]")).to_have_attribute(
        "data-error", "Choose the company.")
    assert not list((inbox.parent / "Pending Invoices").glob("*.pdf"))


# -- wording in a demo folder ----------------------------------------------------------------------

def test_the_empty_inbox_talks_about_the_demo_folder(page, folder, scratch):
    go(page, "inbox")
    expect(page.locator("[data-in-empty]")).to_contain_text("the demo folder’s Inbox")
    expect(page.locator("[data-in-empty]")).not_to_contain_text("company’s AP Inbox")
    expect(page.locator("#inbox-files-empty")).to_contain_text("the demo folder’s Inbox")
    shot(page, scratch, "inbox-empty")


# -- emails and PDFs put in by hand ----------------------------------------------------------

def _drop(page, selector, files):
    """Drop real File objects (name, mime, bytes) on ``selector``, as the browser does for a drag
    from the desktop or Outlook."""
    payload = [[n, m, base64.b64encode(b).decode("ascii")] for n, m, b in files]
    page.evaluate("""([sel, files]) => {
      const dt = new DataTransfer();
      for (const [n, m, b] of files) {
        const bin = atob(b), a = new Uint8Array(bin.length);
        for (let i = 0; i < bin.length; i++) a[i] = bin.charCodeAt(i);
        dt.items.add(new File([a], n, { type: m }));
      }
      const el = document.querySelector(sel);
      for (const t of ['dragenter', 'dragover', 'drop'])
        el.dispatchEvent(new DragEvent(t, { dataTransfer: dt, bubbles: true, cancelable: true }));
    }""", [selector, payload])


def test_a_msg_dropped_on_the_inbox_is_added_and_opened(page, folder, scratch):
    go(page, "inbox")
    expect(page.locator("[data-in-empty]")).to_be_visible()
    data = msg("Dropped in by hand", [("DR-1.pdf", pdf("DR-1", "55.00"))])
    _drop(page, '.s4-view[data-view="inbox"] [data-in-empty]',
          [("From Outlook.msg", "application/vnd.ms-outlook", data)])
    expect(page.locator("[data-in-pane=email] .ap-em-subject")).to_have_text("Dropped in by hand")
    assert (folder / "Inbox" / "From Outlook.msg").read_bytes() == data
    expect(tree_item(page, "Dropped in by hand")).to_be_visible()
    expect(page.locator(".s4-snackbar").last).to_contain_text(
        "From Outlook.msg added to the Inbox")
    # the PDF Preview did not take the drop
    expect(page.locator(".s4-snackbar")).not_to_contain_text("Only PDF files")
    shot(page, scratch, "inbox-dropped-msg")


def test_a_drop_never_replaces_a_file_and_other_types_are_refused(page, inbox, request):
    go(page, "inbox")
    original = (inbox / "Invoice MU-1001.msg").read_bytes()
    new = msg("Same name, other mail", [])
    _drop(page, '.s4-view[data-view="inbox"]',
          [("Invoice MU-1001.msg", "application/octet-stream", new),
           ("notes.txt", "text/plain", b"hello")])
    expect(page.locator(".s4-snackbar").last).to_contain_text("Not added: notes.txt")
    assert (inbox / "Invoice MU-1001.msg").read_bytes() == original
    assert (inbox / "Invoice MU-1001 (2).msg").read_bytes() == new
    assert not (inbox / "notes.txt").exists()
    expect(page.locator("[data-in-pane=email] .ap-em-subject")).to_have_text(
        "Same name, other mail")


def test_a_dropped_eml_and_pdf_are_listed(page, inbox):
    go(page, "inbox")
    mail = eml("Forwarded invoice", [("F-1.pdf", pdf("F-1", "5.00"))])
    _drop(page, '.s4-view[data-view="inbox"]',
          [("Forwarded.eml", "message/rfc822", mail),
           ("Loose.pdf", "application/pdf", pdf("L-1", "6.00"))])
    expect(tree_item(page, "Forwarded invoice")).to_be_visible()
    expect(tree_item(page, "Loose")).to_be_visible()
    expect(page.locator("[data-in-count]")).to_have_text("6 Waiting")
    assert (inbox / "Forwarded.eml").is_file() and (inbox / "Loose.pdf").is_file()


def test_add_files_button_takes_files_from_the_picker(page, folder):
    go(page, "inbox")
    data = msg("Picked with the button", [])
    with page.expect_file_chooser() as chooser:
        page.locator(".ap-in-bar [data-in-addfiles]").click()
    chooser.value.set_files([{"name": "Picked.msg", "mimeType": "application/octet-stream",
                              "buffer": data}])
    expect(page.locator("[data-in-pane=email] .ap-em-subject")).to_have_text(
        "Picked with the button")
    assert (folder / "Inbox" / "Picked.msg").read_bytes() == data


# -- review fixes: the company picker, restored drafts, duplicates ------------------------

def test_with_several_inboxes_the_person_picks_the_company_first(page, folder):
    go(page, "inbox")
    page.evaluate("AP.mode = 'demo'")  # as in the real app: one Inbox per company
    data = msg("Which inbox", [])
    _drop(page, '.s4-view[data-view="inbox"]', [("Which.msg", "application/octet-stream", data)])
    pick = page.locator("[data-in-importpick]")
    expect(pick).to_contain_text("Which company")
    expect(pick.locator("[data-in-importgo]")).to_be_disabled()
    assert not (folder / "Inbox" / "Which.msg").exists()  # nothing yet, whatever file is open
    _drop(page, '.s4-view[data-view="inbox"]', [("Other.msg", "application/octet-stream", data)])
    expect(page.locator(".s4-snackbar").last).to_contain_text("Still adding the last files")
    pick.locator("select").select_option("1391")
    expect(pick.locator("[data-in-importgo]")).to_be_enabled()
    page.evaluate("AP.mode = 'folder'")
    pick.locator("[data-in-importcancel]").click()
    expect(pick).to_be_empty()
    assert not (folder / "Inbox" / "Which.msg").exists()


def test_a_dropped_file_already_in_the_inbox_is_skipped(page, inbox):
    go(page, "inbox")
    same = (inbox / "Invoice MU-1001.msg").read_bytes()
    _drop(page, '.s4-view[data-view="inbox"]',
          [("Copy of it.msg", "application/octet-stream", same)])
    expect(page.locator(".s4-snackbar").last).to_contain_text("already in the Inbox")
    assert not (inbox / "Copy of it.msg").exists()


def test_a_restored_draft_keeps_its_suggestions_and_typed_values(page, api, inbox):
    api._store.add_record("sapdata", "vendor", VENDOR_ID, {"id": VENDOR_ID, "name": VENDOR},
                          by="Pat Example")
    page.reload()
    page.wait_for_function("window.AP && AP.mode === 'folder'")
    _open_flagged(page, MU1001, "MU-1001.pdf")
    page.fill("#in-vendor_id", "555")
    page.keyboard.press("Escape")
    page.wait_for_timeout(600)
    open_email(page, TWO)  # away: the draft is saved
    open_email(page, MU1001)
    open_tab(page, "MU-1001.pdf")
    expect(page.locator("#in-vendor_id")).to_have_value("555")
    expect(page.locator("[data-in-field=invoice_number]")).to_have_class(
        "s4-text-field ap-suggested")
    page.fill("#in-vendor_name", VENDOR)  # a known vendor: its number must not replace 555
    page.keyboard.press("Escape")
    page.wait_for_timeout(900)
    expect(page.locator("#in-vendor_id")).to_have_value("555")
