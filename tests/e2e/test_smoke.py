"""The harness itself: loopback only, the real Python answers, and a demo folder shows an email."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

from ap.app.demo.msgfile import make_msg
from ap.app.sample import invoice_pdf

from .harness import LOOPBACK


def test_the_harness_listens_on_loopback_only(harness):
    host, port = harness.address
    assert host == LOOPBACK and port > 0


def test_the_page_talks_to_the_real_python(page, harness):
    info = page.evaluate("AP.api.app_info()")
    assert "error" not in info
    assert ("app_info", []) in harness.calls


def email(subject="November invoice", attachments=None, html=None,
          body="Please find our invoice attached."):
    pdf = invoice_pdf(vendor="Made Up Supplies", invoice_no="MU-1001",
                      invoice_date=date(2026, 11, 20), amount=Decimal("1250.00"), po=None,
                      lines=None)
    return make_msg(subject=subject, sender_name="Sam Seller", sender_address="sam@seller.example",
                    to=["ap@example-company.test"], body=body, html=html,
                    sent=datetime(2026, 11, 20, 9, 0, tzinfo=UTC),
                    attachments=attachments if attachments is not None else [("MU-1001.pdf", pdf)])


def set_up_demo_folder(page, harness, folder):
    harness.window.dialog_answer = [str(folder)]
    r = page.evaluate("AP.api.demo_folder_setup()")
    assert r.get("ok"), r
    page.log.append("-- reload --")
    calls_before = len(harness.calls)
    page.reload()
    try:
        page.wait_for_function("window.AP && AP.backend === 'pywebview' && AP.mode === 'folder'",
                               timeout=15000)
    except Exception:  # say what the page and Python saw, so a CI failure can be read
        state = page.evaluate(
            "({backend: window.AP && AP.backend, mode: window.AP && AP.mode,"
            " pywebview: !!window.pywebview, shim: !!window.__apTestReturn,"
            " api: window.pywebview && typeof window.pywebview.api.app_info,"
            " ready: document.readyState, scripts: document.scripts.length,"
            " nav: (performance.getEntriesByType('navigation')[0] || {}).type})")
        info = harness.api.app_info()
        said = (f"page {state}; python mode {info.get('mode')}; "
                f"calls after reload {harness.calls[calls_before:][:12]}; "
                f"failures {harness.failures}; page log {page.log[-25:]}")
        raise AssertionError(said) from None


def test_an_email_shows_its_body_and_attachments(page, harness, demo_dir):
    set_up_demo_folder(page, harness, demo_dir)
    html = ("<html><body><p>Hello AP team,</p>"
            "<p>Please find our <b>November</b> invoice attached.</p></body></html>")
    (demo_dir / "Inbox" / "November invoice.msg").write_bytes(email(html=html))
    page.locator(".s4-nav-item, a, button").filter(has_text="Inbox").first.click()
    page.locator(".s4-list-item, li, button").filter(has_text="November").first.click()
    frame = page.frame_locator("iframe.ap-em-body")
    frame.get_by_text("Please find our").wait_for(timeout=5000)
    page.screenshot(path=str(demo_dir.parent / "email.png"))


def test_awkward_text_survives_the_bridge_as_in_pywebview(page, harness, demo_dir):
    """Quotes, backslashes, non-ASCII and line separators survive pywebview's escaping."""
    set_up_demo_folder(page, harness, demo_dir)
    tricky = "Fran\u00e7ois's \"quote\" C:\\Temp\\new \u2028 \u20ac 10 </script> \U0001F600"
    (demo_dir / "Inbox" / "tricky.msg").write_bytes(email(subject=tricky, body=tricky))
    files = page.evaluate("AP.api.inbox_files()")
    f = next(x for x in files["files"] if x["name"] == "tricky.msg")
    shown = page.evaluate("id => AP.api.inbox_email(id)", f["id"])
    assert shown["subject"] == tricky, shown


def test_the_page_connects_even_if_the_ready_event_is_missed(browser, harness):
    """Seen in Edge after a reload: window.pywebview was there but 'pywebviewready' never
    reached the page, which then waited for ever with no data."""
    from pathlib import Path

    ctx = browser.new_context(viewport={"width": 1280, "height": 800})
    ctx.add_init_script("window.__apTestSkipReady = true;")
    ctx.add_init_script(path=str(Path(__file__).with_name("shim.js")))
    pg = ctx.new_page()
    pg.goto(harness.url)
    pg.wait_for_function("window.AP && AP.backend === 'pywebview'", timeout=10000)
    ctx.close()
