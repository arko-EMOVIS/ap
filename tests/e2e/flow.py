"""Step helpers for the end-to-end demo flow (``test_flow_*.py``): made-up data and the clicks a
person makes. Everything is invented and written under the test's own tmp_path at test time;
nothing here is real data and no .pdf/.msg/.xlsx is ever committed.
"""

from __future__ import annotations

import io
from datetime import UTC, date, datetime
from decimal import Decimal
from email.message import EmailMessage
from pathlib import Path

from openpyxl import Workbook
from playwright.sync_api import Page, expect

from ap.app.demo.msgfile import make_msg
from ap.app.demo.seed_30_sapdata import PLANTS, _Day, _Po, _write
from ap.app.sample import invoice_pdf

# The page errors of glitches found (each has its own strict xfail test that asserts there is
# none); other tests of the flow tolerate only these.
KNOWN_PAGE_ERRORS = {
    "GLITCH-2": "Cannot set properties of null (setting 'innerHTML')",
    "GLITCH-4": "Cannot read properties of null (reading 'querySelectorAll')",
    "GLITCH-11": "Cannot read properties of undefined (reading 'id')",
}

# -- the made-up world ------------------------------------------------------------------------

VENDOR = "Made Up Supplies"
VENDOR_ID = "100777"
PO = "4510099001"
PO2 = "4510099002"
SENT = datetime(2026, 11, 20, 9, 0, tzinfo=UTC)


def pdf(invoice_no: str, amount: str, po: str | None = PO, vendor: str = VENDOR) -> bytes:
    return invoice_pdf(vendor=vendor, invoice_no=invoice_no, invoice_date=date(2026, 11, 20),
                       amount=Decimal(amount), po=po, lines=None)


def xlsx_bytes() -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Lines"
    ws.append(["Item", "Qty", "Price"])
    ws.append(["Widget (made up)", 10, 125])
    ws.append(["Total", None, "=B2*C2"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def msg(subject: str, attachments: list[tuple[str, bytes]], *, html: str | None = None,
        body: str = "Please find our invoice attached.") -> bytes:
    return make_msg(subject=subject, sender_name="Sam Seller", sender_address="sam@seller.example",
                    to=["ap@example-company.test"], body=body, html=html, sent=SENT,
                    attachments=attachments)


def eml(subject: str, attachments: list[tuple[str, bytes]],
        body: str = "Invoice attached (sent as .eml).") -> bytes:
    m = EmailMessage()
    m["From"] = "Eve Example <eve@seller.example>"
    m["To"] = "ap@example-company.test"
    m["Subject"] = subject
    m["Date"] = "Fri, 20 Nov 2026 10:00:00 +0000"
    m.set_content(body)
    for name, data in attachments:
        m.add_attachment(data, maintype="application", subtype="pdf", filename=name)
    return bytes(m)


HTML = ("<html><body><p>Hello AP team,</p>"
        "<p>Please find our <b>November</b> invoice and the line detail attached.</p>"
        "<p>Thanks,<br>Sam</p></body></html>")

EMAILS = {
    # name on disk -> (subject, attachments) ; the first has HTML body + PDF + xlsx
    "Invoice MU-1001.msg": "Invoice MU-1001 for November",
    "Two invoices.msg": "Two invoices MU-2001 and MU-2002",
    "No attachment.msg": "Question about our account",
    "Invoice MU-3001.eml": "Invoice MU-3001",
}


def drop_emails(inbox: Path) -> None:
    """The four made-up emails of the Inbox step."""
    (inbox / "Invoice MU-1001.msg").write_bytes(msg(
        EMAILS["Invoice MU-1001.msg"], [("MU-1001.pdf", pdf("MU-1001", "1250.00")),
                                        ("MU-1001 lines.xlsx", xlsx_bytes())], html=HTML))
    (inbox / "Two invoices.msg").write_bytes(msg(
        EMAILS["Two invoices.msg"], [("MU-2001.pdf", pdf("MU-2001", "300.00", PO2)),
                                     ("MU-2002.pdf", pdf("MU-2002", "450.00", PO2))]))
    (inbox / "No attachment.msg").write_bytes(msg(
        EMAILS["No attachment.msg"], [], body="Can you tell us when invoice 77 will be paid?"))
    (inbox / "Invoice MU-3001.eml").write_bytes(eml(
        EMAILS["Invoice MU-3001.eml"], [("MU-3001.pdf", pdf("MU-3001", "99.00", None))]))


def write_exports(folder: Path, on: date, *, net: Decimal = Decimal("1250.00")) -> list[Path]:
    """Made-up SAP exports (PO list, Material Documents, Requisitions, Minor Purchasing) dated
    ``on``, in the formats rules/exports.toml reads (the demo seed's own writer): PO ``PO``
    for ``VENDOR`` with a goods receipt that covers ``net``; ``PO2`` with no receipt yet."""
    folder.mkdir(parents=True, exist_ok=True)
    day = _Day()
    day.pos.append(_Po(po=PO, company="1391", supplier=VENDOR_ID, supplier_name=VENDOR,
                       currency="USD", text="Widgets (made up)", ordered=net * 3,
                       delivered=net, invoiced=Decimal("0"),
                       receipts=[(net, "101", 3)]))
    day.pos.append(_Po(po=PO2, company="1391", supplier=VENDOR_ID, supplier_name=VENDOR,
                       currency="USD", text="Services (made up)", ordered=Decimal("5000"),
                       delivered=Decimal("0"), invoiced=Decimal("0")))
    for k, rec in enumerate(day.pos):
        day.prs.append((str(2000600000 + k), rec.po, "Approved", rec.company))
    for code in PLANTS:
        day.prs.append((str(2000609000 + int(code)), None, "Cancelled", code))
    return _write(None, day, on, folder)  # type: ignore[arg-type]


# -- clicks -----------------------------------------------------------------------------------

def menu(page: Page, top: str, item: str) -> None:
    """Click a menu bar menu, then one of its items, as a person does."""
    page.locator(".s4-menubar .s4-menubar-item", has_text=top).first.click()
    page.locator(".s4-menu:visible .s4-menu-item", has_text=item).first.click()


def go(page: Page, view: str) -> None:
    """Click the sidebar destination."""
    page.locator(f'#rail a.s4-nav-item[data-view="{view}"]').click()
    expect(page.locator(f'.s4-view[data-view="{view}"]')).to_be_visible()


def set_up_demo_folder(page: Page, harness, folder: Path, *, sample: bool = False) -> None:
    """File → Set Up a Demo Folder…, the folder dialog answered with ``folder``; the page
    reloads into folder mode. ``sample``: the Fill With Sample Data switch (Settings → Demo
    Folder), off here so each test brings its own made-up files."""
    page.evaluate("on => localStorage.setItem('ap-demo-sample', on ? '1' : '0')", sample)
    harness.window.dialog_answer = [str(folder)]
    with page.expect_navigation():
        menu(page, "File", "Set Up a Demo Folder")
    page.wait_for_function("window.AP && AP.backend === 'pywebview' && AP.mode === 'folder'")


def snackbar(page: Page):
    return page.locator(".s4-snackbar")


def shot(page: Page, scratch: Path, name: str) -> Path:
    path = scratch / f"{name}.png"
    page.screenshot(path=str(path))
    return path


def tree_item(page: Page, text: str):
    return page.locator("#inbox-files .s4-tree-item", has_text=text)


def open_email(page: Page, subject: str) -> None:
    go_if_needed(page, "inbox")
    tree_item(page, subject).click()
    expect(page.locator("[data-in-pane=email] .ap-em-subject")).to_have_text(subject)


def go_if_needed(page: Page, view: str) -> None:
    if page.locator(f'.s4-view[data-view="{view}"]').is_hidden():
        go(page, view)


def flag(page: Page, index: int, what: str) -> None:
    """Flag attachment ``index`` as invoice / statement / other (the segmented buttons)."""
    page.locator(f'[data-in-flag="{index}"][value="{what}"]').click()
    expect(page.locator(f'[data-in-flag="{index}"][value="{what}"]')).to_have_attribute(
        "aria-pressed", "true")


def open_tab(page: Page, name: str) -> None:
    page.locator("[data-in-tabs] [data-in-tab]", has_text=name).click()


def fill_invoice(page: Page, *, company: str = "1391", vendor: str = VENDOR,
                 requestor: str = "Pat Example", po: str | None = None) -> None:
    """Fill what the suggestions leave empty, as a person types it."""
    page.locator("#in-invoice_number").wait_for()
    expect(page.locator("[data-in-field=invoice_number]")).to_have_class(
        "s4-text-field ap-suggested")  # the PDF's suggestions arrived
    page.select_option("#in-company", company)
    page.fill("#in-vendor_name", vendor)
    page.keyboard.press("Escape")
    if po:
        page.fill("#in-po_numbers", po)
        page.keyboard.press("Enter")
    page.fill("#in-requestor", requestor)
    page.keyboard.press("Escape")


def add_invoice(page: Page) -> None:
    page.locator("[data-in-add]").click()
    expect(page.locator(".s4-snackbar").last).to_contain_text("added")


def tree(root: Path) -> str:
    """A text listing of a folder, for a person to read."""
    out = [root.name + "/"]
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root)
        out.append("    " * (len(rel.parts)) + p.name + ("/" if p.is_dir() else ""))
    return "\n".join(out) + "\n"


def page_errors(page: Page, request) -> list[str]:
    """The page's errors so far, checked in the test (so a known glitch can be xfail) and not
    again at teardown."""
    request.node.allow_page_errors = True
    return list(page.errors)


FORM = dict(company="1391", vendor_id=VENDOR_ID, vendor_name=VENDOR, invoice_number="MU-1001",
            invoice_date="2026-11-20", currency="USD", tax="0.00", amount="1250.00",
            coding="po", po_numbers=[PO], requestor="Pat Example", description="Widgets")


def added_by_api(api, folder: Path, *, ready: bool = False, **form) -> int:
    """A precondition, set up through the bridge (the steps before are tested on their own):
    one email in the Inbox, its PDF added with ``FORM``; with ``ready`` the exports are loaded
    and the PO and its GR picked (Ready to Record). Returns the invoice id."""
    (folder / "Inbox" / "Invoice MU-1001.msg").write_bytes(msg(
        EMAILS["Invoice MU-1001.msg"], [("MU-1001.pdf", pdf("MU-1001", "1250.00"))], html=HTML))
    f = next(x for x in api.inbox_files()["files"] if x["name"] == "Invoice MU-1001.msg")
    assert "error" not in api.inbox_email_flag(f["id"], 0, "invoice")
    r = api.inbox_email_add(f["id"], 0, dict(FORM, **form))
    assert "error" not in r, r
    inv = r["invoice_id"]
    if ready:
        write_exports(folder / "AP App" / "SAP Exports", api._today())
        assert api.sapdata_load()["ok"]
        m = api.sapdata_match_candidates(inv)
        block = next(b for b in m["pos"] if b["po"] == PO)
        picks = {"lines": [{"po": PO, "item": ln["item"]} for ln in block["lines"]],
                 "receipts": [{"po": PO, "ref": x["ref"]} for x in block["receipts"]]}
        out = api.sapdata_match_pick(inv, picks)
        assert out["result"]["status"] == "Ready to Record", out
    return inv


def reload(page: Page) -> None:
    page.reload()
    page.wait_for_function("window.AP && AP.backend === 'pywebview' && AP.mode === 'folder'")
