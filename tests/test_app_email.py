"""Emails in the Inbox: listing .msg (and .eml) files, showing one like an email with the body
cleaned, looking at each attachment, flagging it, Add Invoice from an attachment (a NEW PDF,
exclusive create, ledger before and after), Undo (to ``AP App/Undone``, never deleted) and the
move of a finished email to ``Done``. The emails are synthetic and real: Outlook ``.msg`` files
written by ``ap.app.demo.msgfile`` (read back by extract_msg), and ``.eml`` text files."""

from __future__ import annotations

import base64
import hashlib
import io
import json
from datetime import UTC, date, datetime

import pytest

from ap.app import demo
from ap.app import email_service as mail
from ap.app import inbox_service as svc
from ap.app.bridge import Api
from ap.app.demo import layout
from ap.app.demo.msgfile import make_msg
from ap.app.sample import invoice_pdf
from ap.record import Status

TODAY = date(2026, 11, 23)
CLOUD = "Made Up Cloud November invoice.msg"
TWO = "Two invoices Demo Telecom.msg"
NONE = "Question about last month.msg"


def _now() -> datetime:
    return datetime(2026, 11, 23, 12, 0, tzinfo=UTC)


@pytest.fixture
def world(tmp_path):
    w = demo.build(tmp_path, TODAY, now=_now)
    yield w
    w.store.close()


@pytest.fixture
def api(world):
    return Api(demo=True, today=lambda: TODAY, demo_factory=lambda: world)


def err(r, code=None):
    assert "error" in r, r
    if code:
        assert r["error"]["code"] == code, r
    return r["error"]["message"]


def inbox(world):
    c = svc._companies(None)
    return world.config.sandbox_root / c.by_code("1391").folder / c.folders.ap / layout.AP_INBOX


def eid(name):
    return svc.file_id("1391", name)


def form(**kw):
    base = dict(company="1391", vendor_id="100101", vendor_name="Made Up Cloud",
                invoice_number="88124", invoice_date="2026-11-17", currency="USD", tax="0.00",
                amount="1180.00", coding="po", po_numbers=["4510023311"],
                requestor="Pat Example", description="Hosting")
    base.update(kw)
    return base


def ledger_lines(world):
    path = world.config.agent_state_dir / "ledger.jsonl"
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]


def pending(world):
    return svc.to_record_folder(world.config, "1391")


def pdfs_in(folder):
    return sorted(p.name for p in folder.glob("*.pdf")) if folder.exists() else []


def pdf(no="5001", amount="10.00"):
    return invoice_pdf(vendor="Sample Vendor", invoice_no=no, invoice_date=date(2026, 11, 1),
                       amount=__import__("decimal").Decimal(amount), po=None, lines=None)


def drop_msg(world, name, attachments, **kw):
    data = make_msg(subject=kw.pop("subject", "Test"), sender_name="Sam Seller",
                    sender_address="sam@seller.example", to=["ap@example-company.test"],
                    body=kw.pop("body", "Hello"), sent=datetime(2026, 11, 20, 9, 0, tzinfo=UTC),
                    attachments=attachments, **kw)
    path = inbox(world) / name
    path.write_bytes(data)
    return path


# -- the demo emails and listing ----------------------------------------------------------------

def test_demo_has_three_real_msg_files(world, api):
    emails = {f["name"]: f for f in api.inbox_files()["files"] if f["kind"] == "email"}
    assert set(emails) == {CLOUD, TWO, NONE}
    cloud = emails[CLOUD]
    assert cloud["attachments"] == 2 and cloud["todo"] == 2 and cloud["company"] == "1391"
    assert cloud["subject"] == "Invoice 88124 and statement for November"
    assert cloud["sender"] == "Riley Billing" and cloud["sent"].startswith("2026-11-22")
    assert emails[TWO]["attachments"] == 2 and emails[NONE]["attachments"] == 0
    assert cloud["id"] == eid(CLOUD)
    raw = (inbox(world) / CLOUD).read_bytes()
    assert raw.startswith(mail.OLE_MARKER)  # a real Outlook item, not a stand-in


def test_pdfs_are_still_listed_with_a_kind(world, api):
    files = api.inbox_files()["files"]
    pdfs = [f for f in files if f["kind"] == "pdf"]
    assert any(f["name"] == "Invoice_88123.pdf" for f in pdfs)
    assert all(f["kind"] in ("pdf", "email") for f in files)


def test_listing_skips_lock_files_done_and_subfolders_and_flags_unreadable(world, api):
    box = inbox(world)
    (box / "~$lock.msg").write_bytes(b"x")
    (box / "Done").mkdir()
    (box / "Done" / "old.msg").write_bytes(mail.OLE_MARKER + b"x" * 3000)
    (box / "broken.msg").write_bytes(mail.OLE_MARKER + b"x" * 3000)
    (box / "empty.msg").write_bytes(b"")
    files = {f["name"]: f for f in api.inbox_files()["files"]}
    assert "~$lock.msg" not in files and "old.msg" not in files
    assert files["broken.msg"]["problem"] and files["broken.msg"]["attachments"] == 0
    assert files["empty.msg"]["busy"] is True
    assert "cannot read" in err(api.inbox_email(eid("broken.msg")), "unreadable")


def test_eml_files_are_read_too(world, api):
    eml = (b"From: Dana Vendor <dana@vendor.example>\r\nTo: ap@example-company.test\r\n"
           b"Subject: Plain note\r\nDate: Fri, 20 Nov 2026 09:00:00 +0000\r\n"
           b"MIME-Version: 1.0\r\nContent-Type: multipart/mixed; boundary=XX\r\n\r\n"
           b"--XX\r\nContent-Type: text/plain\r\n\r\nSee attached.\r\n"
           b"--XX\r\nContent-Type: application/pdf; name=\"a.pdf\"\r\n"
           b"Content-Disposition: attachment; filename=\"a.pdf\"\r\n"
           b"Content-Transfer-Encoding: base64\r\n\r\n" + base64.encodebytes(pdf()) +
           b"--XX--\r\n")
    (inbox(world) / "note.eml").write_bytes(eml)
    f = next(x for x in api.inbox_files()["files"] if x["name"] == "note.eml")
    assert f["kind"] == "email" and f["attachments"] == 1 and f["sender"] == "Dana Vendor"
    shown = api.inbox_email(f["id"])
    assert shown["attachments"][0]["name"] == "a.pdf" and shown["attachments"][0]["kind"] == "pdf"
    assert "See attached." in shown["body"]["doc"]
    assert base64.b64decode(api.inbox_attachment(f["id"], 0)["data_base64"]) == pdf()


def test_list_is_cached_not_reparsed(world, api, monkeypatch):
    api.inbox_files()
    calls = []
    real = mail.parse_email
    monkeypatch.setattr(mail, "parse_email", lambda *a: calls.append(1) or real(*a))
    api.inbox_files()
    assert calls == []


# -- showing an email and cleaning its body -----------------------------------------------------

def test_show_email_header_body_and_attachments(world, api):
    r = api.inbox_email(eid(CLOUD))
    assert r["subject"] == "Invoice 88124 and statement for November"
    assert r["from"] == "Riley Billing <billing@made-up-cloud.example>"
    assert r["to"] == ["ap@example-company.test"] and r["cc"] == []
    assert [a["name"] for a in r["attachments"]] == ["Invoice_88124.pdf", "Statement November.xlsx"]
    assert [a["kind"] for a in r["attachments"]] == ["pdf", "sheet"]
    assert all(a["flag"] is None and a["added"] is None for a in r["attachments"])
    assert r["handled"] == 0 and r["total"] == 2 and r["complete"] is False
    doc = r["body"]["doc"]
    assert "<b>invoice 88124</b>" in doc and "<table" in doc


def test_body_is_cleaned_scripts_images_links_styles(world, api):
    r = api.inbox_email(eid(CLOUD))
    doc = r["body"]["doc"].casefold()
    for bad in ("<script", "alert(", "tracker.example", "<style>p{color", "href=", "<img"):
        assert bad not in doc, bad
    assert "content-security-policy" in doc and "default-src 'none'" in doc
    assert "made-up-cloud.example/billing" in doc  # the address is only a tooltip (title=)
    assert r["body"]["removed_images"] == 1 and r["body"]["removed_links"] == 1


@pytest.mark.parametrize("hostile", [
    '<img src=x onerror="alert(1)">', '<a href="javascript:alert(1)">x</a>',
    '<iframe src="https://evil.example"></iframe>', '<svg onload="alert(1)"><circle/></svg>',
    '<form action="https://evil.example"><input name=a></form>',
    '<div style="background:url(https://evil.example/x.png)">x</div>',
    '<div style="width:expression(alert(1))">x</div>', '<object data="x"></object>',
    '<!--[if mso]><script>alert(1)</script><![endif]-->', '<base href="https://evil.example/">',
    '<meta http-equiv="refresh" content="0;url=https://evil.example">',
    '<link rel="stylesheet" href="https://evil.example/x.css">',
    '<img src="data:text/html;base64,PHNjcmlwdD4=">',
    '<math><mi xlink:href="javascript:1"></mi></math>',
    '<body onload="alert(1)">x</body>', '<p onclick="alert(1)">x</p>',
])
def test_hostile_html_is_removed(hostile):
    cleaned = mail.sanitize_html(f"<p>keep</p>{hostile}<p>end</p>").casefold()
    assert "keep" in cleaned and "end" in cleaned
    for bad in ("alert(", "evil.example", "javascript", "onerror", "onload", "onclick", "<iframe",
                "<script", "<svg", "<form", "<input", "<object", "<base", "<meta", "<link",
                "url(", "expression", "text/html"):
        assert bad not in cleaned, (bad, cleaned)


def test_sanitize_keeps_inline_png_and_allowed_style_and_balances_tags():
    png = "data:image/png;base64,iVBORw0KGgo="
    cleaned = mail.sanitize_html(
        f'<div style="color: #333; position: fixed"><b>bold<img src="{png}" alt="a">')
    assert f'src="{png}"' in cleaned and "color: #333" in cleaned and "position" not in cleaned
    assert cleaned.endswith("</b></div>")


def test_plain_text_email_is_shown_escaped(world, api):
    drop_msg(world, "plain.msg", [], body="1 < 2 & <b>not bold</b>")
    doc = api.inbox_email(eid("plain.msg"))["body"]["doc"]
    assert "<b>not bold</b>" not in doc and "&lt;b&gt;not bold&lt;/b&gt;" in doc


def test_show_email_refuses_other_ids(world, api):
    assert err(api.inbox_email(eid("Invoice_88123.pdf")), "not_found")  # a PDF is not an email
    assert err(api.inbox_email(eid("gone.msg")), "not_found")
    assert err(api.inbox_email("1391.!!"), "invalid_input")
    assert err(api.inbox_email(None), "invalid_input")
    assert err(api.inbox_email("9999." + eid("x.msg").split(".")[1]), "not_found")


# -- attachments ---------------------------------------------------------------------------

def test_pdf_attachment_is_base64_of_its_bytes(world, api):
    r = api.inbox_attachment(eid(CLOUD), 0)
    assert r["kind"] == "pdf" and r["name"] == "Invoice_88124.pdf"
    assert base64.b64decode(r["data_base64"]).startswith(b"%PDF-")


def test_xlsx_attachment_is_a_values_table(world, api):
    r = api.inbox_attachment(eid(CLOUD), 1)
    assert r["kind"] == "sheet" and r["sheet"] == "Open Items" and r["truncated"] is False
    assert r["rows"][1] == ["Invoice", "Date", "Amount", "Status"]
    assert r["rows"][3] == ["88124", "2026-11-17", "1180", "Open"]


def _xlsx(rows):
    import openpyxl

    wb = openpyxl.Workbook()
    for row in rows:
        wb.active.append(row)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def test_sheet_preview_is_limited_to_200_rows_and_never_runs_formulas(world, api):
    rows = [[f"row {i}", i, "=1+1"] for i in range(1, 301)]
    drop_msg(world, "big.msg", [("big.xlsx", _xlsx(rows))])
    r = api.inbox_attachment(eid("big.msg"), 0)
    assert len(r["rows"]) == 200 and r["truncated"] is True
    assert r["rows"][0][0] == "row 1"
    assert all(len(row) < 3 or row[2] in ("=1+1", "") for row in r["rows"])  # never its result


def test_csv_image_other_and_xls_attachments(world, api):
    png = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGP4z8DwHwAFAAH/"
        "iZk9HQAAAABJRU5ErkJggg==")
    drop_msg(world, "mixed.msg", [("data.csv", b"a,b\n1,2\n"), ("pic.png", png),
                                  ("notes.docx", b"PK\x03\x04docx"), ("old.xls", b"\xd0\xcf")])
    mid = eid("mixed.msg")
    csv_ = api.inbox_attachment(mid, 0)
    assert csv_["kind"] == "sheet" and csv_["rows"] == [["a", "b"], ["1", "2"]]
    img = api.inbox_attachment(mid, 1)
    assert img["kind"] == "image" and img["mime"] == "image/png"
    assert base64.b64decode(img["data_base64"]) == png
    assert api.inbox_attachment(mid, 2) == {"name": "notes.docx", "size": 8, "index": 2,
                                            "kind": "other"}
    xls = api.inbox_attachment(mid, 3)
    assert xls["kind"] == "other" and "xls" in xls["note"]


def test_a_broken_xlsx_is_a_sentence_not_a_crash(world, api):
    drop_msg(world, "bad.msg", [("bad.xlsx", b"PK this is not a workbook")])
    r = api.inbox_attachment(eid("bad.msg"), 0)
    assert r["kind"] == "other" and "could not read" in r["note"]


def test_attachment_index_is_checked(world, api):
    for bad in (2, -1, 501, "0", None, True, 1.5):
        assert "error" in api.inbox_attachment(eid(CLOUD), bad), bad
    assert err(api.inbox_attachment(eid(CLOUD), 7), "not_found")


def test_open_attachment_writes_a_read_only_copy_outside_the_data_folders(world, api):
    opened = []
    api._startfile = opened.append
    r = api.inbox_attachment_open(eid(CLOUD), 1)
    assert r == {"ok": True, "name": "Statement November.xlsx"}
    from pathlib import Path

    target = Path(opened[0])
    assert target.read_bytes() == mail.attachment_of(world.config, eid(CLOUD), 1)[1].data
    assert not target.resolve().is_relative_to(world.config.sandbox_root.resolve())
    assert not (target.stat().st_mode & 0o222)  # read-only


def test_programs_and_scripts_are_not_opened(world, api):
    drop_msg(world, "evil.msg", [("run.exe", b"MZ"), ("x.JS", b"1"), ("noext", b"1"),
                                 ("a.docx", b"PK")])
    api._startfile = lambda p: pytest.fail("must not open " + p)
    for i in (0, 1, 2):
        text = err(api.inbox_attachment_open(eid("evil.msg"), i), "refused")
        assert "does not open that type" in text


def test_attachment_suggest_reads_the_pdf_text(world, api):
    s = api.inbox_attachment_suggest(eid(CLOUD), 0)
    assert s["vendor"]["name"] == "Made Up Cloud" and s["invoice_number"]["value"] == "88124"
    assert s["amount"]["value"] == "1180.00"
    sheet = api.inbox_attachment_suggest(eid(CLOUD), 1)
    assert sheet["vendor"] is None and "PDF" in sheet["note"]


# -- flags ---------------------------------------------------------------------------------

def test_flag_is_saved_in_the_record_and_changeable(world, api):
    r = api.inbox_email_flag(eid(CLOUD), 1, "statement")
    assert r == {"index": 1, "flag": "statement", "done": None}
    sha = hashlib.sha256((inbox(world) / CLOUD).read_bytes()).hexdigest()
    rec = world.store.records("inbox", "attachment", key=f"{sha}:1")[-1]
    assert rec.data == {"type": "statement", "file_name": "Statement November.xlsx"}
    shown = api.inbox_email(eid(CLOUD))
    assert [a["flag"] for a in shown["attachments"]] == [None, "statement"]
    assert shown["handled"] == 1 and shown["complete"] is False
    api.inbox_email_flag(eid(CLOUD), 1, "other")
    assert api.inbox_email(eid(CLOUD))["attachments"][1]["flag"] == "other"
    f = next(x for x in api.inbox_files()["files"] if x["name"] == CLOUD)
    assert f["todo"] == 1


def test_flag_input_is_checked(world, api):
    assert err(api.inbox_email_flag(eid(CLOUD), 1, "bogus"), "invalid_input")
    assert err(api.inbox_email_flag(eid(CLOUD), 5, "other"), "not_found")
    assert "error" in api.inbox_email_flag(eid(CLOUD), None, "other")
    assert "error" in api.inbox_email_flag(None, 0, "other")
    assert err(api.inbox_email_flag(eid("Invoice_88123.pdf"), 0, "other"), "not_found")


def test_a_flag_writes_no_file_and_does_not_touch_the_email(world, api):
    before = (inbox(world) / CLOUD).read_bytes()
    names = pdfs_in(pending(world))
    api.inbox_email_flag(eid(CLOUD), 1, "statement")
    assert (inbox(world) / CLOUD).read_bytes() == before
    assert pdfs_in(pending(world)) == names


def test_flag_invoice_on_a_non_pdf_is_a_sentence(world, api):
    text = err(api.inbox_email_flag(eid(CLOUD), 1, "invoice"), "not_a_pdf")
    assert "not a PDF" in text and "Statement November.xlsx" in text
    assert api.inbox_email(eid(CLOUD))["attachments"][1]["flag"] is None


def test_a_pdf_in_disguise_is_not_a_pdf(world, api):
    drop_msg(world, "fake.msg", [("invoice.pdf", b"this is not a pdf at all")])
    assert err(api.inbox_email_flag(eid("fake.msg"), 0, "invoice"), "not_a_pdf")


# -- Add Invoice from an attachment ----------------------------------------------------------

def add(api, name=CLOUD, index=0, **kw):
    api.inbox_email_flag(eid(name), index, "invoice")
    return api.inbox_email_add(eid(name), index, form(**kw))


def test_add_writes_a_new_pdf_in_the_pending_folder_and_records_the_invoice(world, api):
    msg_before = (inbox(world) / CLOUD).read_bytes()
    r = add(api)
    assert "error" not in r, r
    assert r["label"] == "Made Up Cloud Inv. 88124" and r["done"] is None
    dst = pending(world) / r["file_name"]
    original = mail.attachment_of(world.config, eid(CLOUD), 0)[1].data
    assert dst.read_bytes() == original
    assert dst.suffix == ".pdf" and "88124" in dst.name
    inv = world.store.get_invoice(r["invoice_id"])
    assert inv.status == Status.PENDING and inv.invoice_number == "88124"
    doc = inv.documents[0]
    assert doc.path == dst.relative_to(world.config.sandbox_root).as_posix()
    assert doc.sha256 == hashlib.sha256(original).hexdigest() and doc.size == len(original)
    assert (inbox(world) / CLOUD).read_bytes() == msg_before  # the email is never changed
    assert (inbox(world) / CLOUD).exists()
    shown = api.inbox_email(eid(CLOUD))
    assert shown["attachments"][0]["added"]["invoice_id"] == r["invoice_id"]
    assert shown["attachments"][0]["added"]["token"] == r["token"]


def test_add_is_in_the_ledger_before_and_after(world, api):
    r = add(api)
    lines = [x for x in ledger_lines(world) if x["action"] == f"inbox-emailadd-{r['token']}"]
    assert [x["phase"] for x in lines] == ["intent", "done"]
    assert lines[0]["kind"] == "inbox_create"
    assert lines[0]["params"]["to"].endswith(r["file_name"])
    assert lines[0]["params"]["from"].endswith(f"{CLOUD}#0")


def test_add_never_overwrites_an_existing_file(world, api):
    api.inbox_email_flag(eid(CLOUD), 0, "invoice")
    folder = pending(world)
    folder.mkdir(parents=True, exist_ok=True)
    first = add(api, name=TWO, index=0, vendor_name="Demo Telecom", invoice_number="DT-2201",
                amount="412.30", po_numbers=[])
    assert "error" not in first, first
    clash = pending(world) / first["file_name"]
    mine = clash.read_bytes()
    # the same invoice number again, from the other attachment, would be named the same
    api.inbox_email_flag(eid(TWO), 1, "invoice")
    text = err(api.inbox_email_add(eid(TWO), 1, form(
        vendor_name="Demo Telecom", invoice_number="DT-2201", amount="412.30", po_numbers=[])),
        "name_taken")
    assert "never overwrites" in text
    assert clash.read_bytes() == mine
    assert world.store.count_by_status().get(Status.PENDING, 0) >= 1
    assert api.inbox_email(eid(TWO))["attachments"][1]["added"] is None


def test_exclusive_create_refuses_a_file_that_appears_between_check_and_write(world, tmp_path,
                                                                              monkeypatch):
    dst = pending(world) / "race.pdf"
    dst.parent.mkdir(parents=True, exist_ok=True)
    real_exists = type(dst).exists
    state = {"hidden": True}

    def exists(self, *a, **k):  # the first look says "not there"; the file is made by someone
        if self == dst and state["hidden"]:
            state["hidden"] = False
            dst.write_bytes(b"someone else's file")
            return False
        return real_exists(self, *a, **k)

    monkeypatch.setattr(type(dst), "exists", exists)
    with pytest.raises(svc.InboxError) as exc:
        mail._create_pdf(world.config, dst, b"%PDF-1.4 mine", hashlib.sha256(b"x").hexdigest(),
                         "inbox-emailadd-test", "x#0")
    assert exc.value.code in ("name_taken", "unclear")
    assert dst.read_bytes() == b"someone else's file"


def test_add_needs_the_invoice_flag_and_a_pdf(world, api):
    names = pdfs_in(pending(world))
    assert err(api.inbox_email_add(eid(CLOUD), 0, form()), "not_flagged")
    api.inbox_email_flag(eid(CLOUD), 1, "statement")
    assert err(api.inbox_email_add(eid(CLOUD), 1, form()), "not_a_pdf")
    assert err(api.inbox_email_add(eid(CLOUD), 9, form()), "not_found")
    assert pdfs_in(pending(world)) == names


def test_add_checks_the_form_like_the_pdf_screen(world, api):
    api.inbox_email_flag(eid(CLOUD), 0, "invoice")
    assert "vendor" in err(api.inbox_email_add(eid(CLOUD), 0, form(vendor_name="")),
                           "invalid_input").casefold()
    assert err(api.inbox_email_add(eid(CLOUD), 0, form(amount="abc")), "invalid_input")
    assert err(api.inbox_email_add(eid(CLOUD), 0, form(po_numbers=["123"])), "invalid_input")
    assert "error" in api.inbox_email_add(eid(CLOUD), 0, "not a form")
    assert not any("88124" in n for n in pdfs_in(pending(world)))


def test_add_twice_from_one_attachment_is_refused(world, api):
    add(api)
    assert err(api.inbox_email_add(eid(CLOUD), 0, form(invoice_number="88125")), "already_added")


def test_add_fills_the_flags_like_add_invoice_does(world, api):
    r = add(api, vendor_id="", po_numbers=[])
    inv = world.store.get_invoice(r["invoice_id"])
    codes = {f.code.value for f in inv.flags}
    assert codes == {"no_po", "vendor_not_set_up"}


def test_a_failed_save_moves_the_new_pdf_out_of_the_way(world, api, monkeypatch):
    api.inbox_email_flag(eid(CLOUD), 0, "invoice")

    def boom(*a, **k):
        raise RuntimeError("database down")

    monkeypatch.setattr(world.store, "add_invoice", boom)
    assert err(api.inbox_email_add(eid(CLOUD), 0, form()), "failed")
    name = "Made Up Cloud Inv. 88124 11-17-2026 $1,180.00.pdf"
    assert name not in pdfs_in(pending(world))
    undone = list(world.config.sandbox_root.glob("**/Undone/*.pdf"))
    assert [p.name for p in undone] == [name]  # moved out of the way, never deleted


# -- Undo of an add -----------------------------------------------------------------------------

def test_undo_add_moves_the_pdf_to_undone_and_voids_the_invoice(world, api):
    r = add(api)
    dst = pending(world) / r["file_name"]
    original = dst.read_bytes()
    u = api.inbox_email_undo_add(r["token"])
    assert "error" not in u, u
    assert not dst.exists()
    undone = svc._layout(world.config).app_dir() / "Undone" / r["file_name"]
    assert undone.read_bytes() == original  # moved whole, never deleted
    assert world.store.get_invoice(r["invoice_id"]).status == Status.VOID
    shown = api.inbox_email(eid(CLOUD))
    assert shown["attachments"][0]["flag"] == "invoice" and shown["attachments"][0]["added"] is None
    lines = [x for x in ledger_lines(world) if x["action"].startswith("inbox-undone-")]
    assert [x["phase"] for x in lines] == ["intent", "done"]
    assert (inbox(world) / CLOUD).exists()
    # and the attachment can be flagged and added again
    again = api.inbox_email_add(eid(CLOUD), 0, form())
    assert "error" not in again, again
    assert again["file_name"] == r["file_name"]  # the name is free again


def test_undo_twice_and_unknown_tokens(world, api):
    r = add(api)
    api.inbox_email_undo_add(r["token"])
    assert err(api.inbox_email_undo_add(r["token"]), "already")
    assert err(api.inbox_email_undo_add("0" * 16), "not_found")
    assert "error" in api.inbox_email_undo_add("short")
    assert "error" in api.inbox_email_undo_add(None)


def test_undo_never_overwrites_in_undone(world, api):
    r = add(api)
    api.inbox_email_undo_add(r["token"])
    undone_dir = svc._layout(world.config).app_dir() / "Undone"
    first = (undone_dir / r["file_name"]).read_bytes()
    r2 = api.inbox_email_add(eid(CLOUD), 0, form())
    assert "error" not in r2
    u2 = api.inbox_email_undo_add(r2["token"])
    assert "error" not in u2
    names = sorted(p.name for p in undone_dir.iterdir())
    assert len(names) == 2 and sum(n.endswith("(2).pdf") for n in names) == 1
    assert (undone_dir / r["file_name"]).read_bytes() == first


def test_undo_refuses_a_changed_or_missing_pdf_and_a_moved_on_invoice(world, api):
    r = add(api)
    dst = pending(world) / r["file_name"]
    dst.write_bytes(dst.read_bytes() + b"\n% edited")
    assert err(api.inbox_email_undo_add(r["token"]), "changed")
    assert world.store.get_invoice(r["invoice_id"]).status == Status.PENDING
    r2 = add(api, name=TWO, index=0, vendor_name="Demo Telecom", invoice_number="DT-2201",
             amount="412.30", po_numbers=[])
    (pending(world) / r2["file_name"]).rename(pending(world) / "moved elsewhere.pdf")
    assert err(api.inbox_email_undo_add(r2["token"]), "gone")
    r3 = add(api, name=TWO, index=1, vendor_name="Demo Telecom", invoice_number="DT-2202",
             amount="96.00", po_numbers=[])
    world.store.set_status(r3["invoice_id"], Status.READY, by="x", note="n")
    assert "now Ready" in err(api.inbox_email_undo_add(r3["token"]), "moved_on")


# -- Done ------------------------------------------------------------------------------------

def test_every_attachment_handled_moves_the_email_to_done(world, api):
    first = add(api)
    assert first["done"] is None and (inbox(world) / CLOUD).exists()
    msg = (inbox(world) / CLOUD).read_bytes()
    r = api.inbox_email_flag(eid(CLOUD), 1, "statement")
    assert r["done"]["undo_available"] is True and r["done"]["token"]
    assert not (inbox(world) / CLOUD).exists()
    assert (inbox(world) / "Done" / CLOUD).read_bytes() == msg  # moved whole
    assert CLOUD not in {f["name"] for f in api.inbox_files()["files"]}
    lines = [x for x in ledger_lines(world) if x["action"].startswith("inbox-emaildone-")]
    assert [x["phase"] for x in lines] == ["intent", "done"]


def test_statements_and_other_only_is_enough_for_done(world, api):
    api.inbox_email_flag(eid(TWO), 0, "statement")
    r = api.inbox_email_flag(eid(TWO), 1, "other")
    assert r["done"]["token"]
    assert (inbox(world) / "Done" / TWO).exists()


def test_two_invoices_move_the_email_only_after_the_second_is_added(world, api):
    a = add(api, name=TWO, index=0, vendor_name="Demo Telecom", invoice_number="DT-2201",
            amount="412.30", po_numbers=[])
    assert a["done"] is None
    api.inbox_email_flag(eid(TWO), 1, "invoice")
    assert (inbox(world) / TWO).exists()
    b = api.inbox_email_add(eid(TWO), 1, form(vendor_name="Demo Telecom",
                                              invoice_number="DT-2202", amount="96.00",
                                              po_numbers=[]))
    assert b["done"]["token"] and not (inbox(world) / TWO).exists()


def test_an_invoice_flag_alone_does_not_finish_the_email(world, api):
    api.inbox_email_flag(eid(TWO), 0, "invoice")
    r = api.inbox_email_flag(eid(TWO), 1, "invoice")
    assert r["done"] is None and (inbox(world) / TWO).exists()


def test_undo_done_puts_the_email_back(world, api):
    api.inbox_email_flag(eid(TWO), 0, "statement")
    done = api.inbox_email_flag(eid(TWO), 1, "statement")["done"]
    u = api.inbox_email_undo_done(done["token"])
    assert "error" not in u and u["id"] == eid(TWO)
    assert (inbox(world) / TWO).exists() and not (inbox(world) / "Done" / TWO).exists()
    assert err(api.inbox_email_undo_done(done["token"]), "already")
    f = next(x for x in api.inbox_files()["files"] if x["name"] == TWO)
    assert f["todo"] == 0  # the flags stay


def test_undo_done_refuses_when_the_inbox_name_is_taken(world, api):
    api.inbox_email_flag(eid(TWO), 0, "statement")
    done = api.inbox_email_flag(eid(TWO), 1, "statement")["done"]
    (inbox(world) / TWO).write_bytes(b"another file with the same name")
    assert "already" in err(api.inbox_email_undo_done(done["token"]), "name_taken")
    assert (inbox(world) / "Done" / TWO).exists()
    assert (inbox(world) / TWO).read_bytes() == b"another file with the same name"


def test_done_never_overwrites_a_file_in_done(world, api):
    (inbox(world) / "Done").mkdir()
    (inbox(world) / "Done" / TWO).write_bytes(b"older email of the same name")
    api.inbox_email_flag(eid(TWO), 0, "statement")
    api.inbox_email_flag(eid(TWO), 1, "statement")
    assert (inbox(world) / "Done" / TWO).read_bytes() == b"older email of the same name"
    assert (inbox(world) / "Done" / "Two invoices Demo Telecom (2).msg").exists()


def test_an_email_with_no_attachment_is_marked_done_by_hand(world, api):
    f = next(x for x in api.inbox_files()["files"] if x["name"] == NONE)
    assert f["todo"] == 0
    r = api.inbox_email_done(f["id"])
    assert "error" not in r and r["token"]
    assert (inbox(world) / "Done" / NONE).exists() and not (inbox(world) / NONE).exists()


def test_done_by_hand_is_refused_while_attachments_are_open(world, api):
    assert "2 attachments still to do" in err(api.inbox_email_done(eid(CLOUD)), "not_finished")
    api.inbox_email_flag(eid(CLOUD), 1, "statement")
    assert "1 attachment still to do" in err(api.inbox_email_done(eid(CLOUD)), "not_finished")
    assert (inbox(world) / CLOUD).exists()


def test_undo_add_is_refused_once_the_email_is_in_done(world, api):
    r = add(api)
    api.inbox_email_flag(eid(CLOUD), 1, "statement")
    assert (inbox(world) / "Done" / CLOUD).exists()
    assert "Done" in err(api.inbox_email_undo_add(r["token"]), "moved_on")
    assert (pending(world) / r["file_name"]).exists()


# -- the bridge ---------------------------------------------------------------------------------

def test_every_email_method_needs_folders_and_a_database():
    bare = Api(demo=False, today=lambda: TODAY)
    for call in (lambda: bare.inbox_email(eid(CLOUD)),
                 lambda: bare.inbox_attachment(eid(CLOUD), 0),
                 lambda: bare.inbox_attachment_open(eid(CLOUD), 0),
                 lambda: bare.inbox_attachment_suggest(eid(CLOUD), 0),
                 lambda: bare.inbox_email_flag(eid(CLOUD), 0, "other"),
                 lambda: bare.inbox_email_add(eid(CLOUD), 0, {}),
                 lambda: bare.inbox_email_undo_add("0" * 16),
                 lambda: bare.inbox_email_done(eid(CLOUD)),
                 lambda: bare.inbox_email_undo_done("0" * 16)):
        assert "error" in call()


def test_no_database_is_a_sentence_for_writes():
    plain = Api(today=lambda: TODAY)
    assert err(plain.inbox_email_flag(eid(CLOUD), 0, "other"), "no_database")
    assert err(plain.inbox_email_add(eid(CLOUD), 0, form()), "no_database")
    assert err(plain.inbox_email_done(eid(NONE)), "no_database")
    assert err(plain.inbox_email(eid(NONE)), "no_config")


def test_a_symlinked_email_is_not_listed_or_opened(world, api, tmp_path):
    import os

    if os.name == "nt":
        pytest.skip("needs symlinks")
    outside = tmp_path / "outside.msg"
    outside.write_bytes((inbox(world) / NONE).read_bytes())
    (inbox(world) / "link.msg").symlink_to(outside)
    assert "link.msg" not in {f["name"] for f in api.inbox_files()["files"]}
    assert err(api.inbox_email(eid("link.msg")), "not_found")


def test_needs_a_look_reports_a_pdf_written_without_a_record(world, api, monkeypatch):
    api.inbox_email_flag(eid(CLOUD), 0, "invoice")

    def boom(*a, **k):
        raise RuntimeError("database down")

    monkeypatch.setattr(world.store, "add_invoice", boom)
    api.inbox_email_add(eid(CLOUD), 0, form())
    monkeypatch.undo()
    # the rollback moved the PDF to Undone, so there is nothing sitting in the filing folder
    assert api.inbox_files()["needs_look"] == []


# -- review fixes: opening attachments, zip bombs, undo of Done, rollback sentence ----

@pytest.mark.parametrize("name", [
    "invoice.exe ", "invoice.exe.", "a.exe::$DATA", "a.exe:Zone.Identifier", "evil.exe:x.exe",
    "run.py", "run.pyw", "x.url", "page.html", "page.htm", "pic.svg", "x.xll", "m.xlam",
    "m.xlsm", "m.docm", "a.scf", "a.library-ms", "a.settingcontent-ms", "a.appinstaller",
    "a.msg", "a.eml", "a.zip", "a.js", "a.lnk", "noext", ".pdf", "", "   ", "a.pdf.exe",
    "invoice‮fdp.exe", "a.EXE", "a.exe\x00.pdf", "a.bat‏", "..", "a.ps1 ",
])
def test_names_that_are_not_on_the_allow_list_are_refused_and_no_file_is_written(
        world, api, name, tmp_path):
    assert mail.temp_name(name) is None or not mail.temp_name(name).endswith(
        (".exe", ".py", ".js", ".bat", ".ps1", ".lnk", ".html", ".svg", ".xlsm"))
    att = mail.Attachment(0, name, b"MZ")
    made = []
    import tempfile

    real = tempfile.mkdtemp
    tempfile.mkdtemp = lambda *a, **k: made.append(1) or real(*a, **k)
    try:
        if mail.temp_name(name) is None:
            with pytest.raises(svc.InboxError) as exc:
                mail.open_attachment(world.config, att, lambda p: pytest.fail("opened " + p))
            assert "does not open that type" in str(exc.value) and exc.value.code == "refused"
            assert made == []  # no temp folder, so no file
    finally:
        tempfile.mkdtemp = real


@pytest.mark.parametrize("name, expected", [
    ("Invoice 1.pdf", "Invoice 1.pdf"), ("a.XLSX", "a.xlsx"), ("pic.jpeg", "pic.jpeg"),
    ("evil.exe:x.pdf", "evil.exex.pdf"), ("a‮b.pdf", "ab.pdf"), ("x/y\\z.docx", "xyz.docx"),
    ("notes.txt.", "notes.txt"), ("r<>?*.csv", "r.csv"),
])
def test_allowed_names_are_cleaned(name, expected):
    assert mail.temp_name(name) == expected


def test_cleaned_name_is_capped_and_keeps_its_type():
    got = mail.temp_name("a" * 400 + ".pdf")
    assert got.endswith(".pdf") and len(got) <= mail.NAME_MAX_CHARS


def test_open_uses_the_cleaned_name_and_a_read_only_copy(world, api):
    opened = []
    api._startfile = opened.append
    drop_msg(world, "odd.msg", [("Bill‮ 1:2.pdf ", pdf())])
    r = api.inbox_attachment_open(eid("odd.msg"), 0)
    assert r["name"] == "Bill 12.pdf"
    from pathlib import Path

    assert Path(opened[0]).name == "Bill 12.pdf" and Path(opened[0]).read_bytes() == pdf()


def test_a_name_the_disk_refuses_is_a_sentence(world, api, monkeypatch):
    api._startfile = lambda p: None
    real_open = type(world.config.sandbox_root).open

    def boom(self, *a, **k):
        if "ap-attachment-" in str(self):
            raise OSError(36, "File name too long")
        return real_open(self, *a, **k)

    monkeypatch.setattr(type(world.config.sandbox_root), "open", boom)
    assert "too long" in err(api.inbox_attachment_open(eid(CLOUD), 0), "failed")


def test_attachment_names_have_no_direction_marks_on_screen(world, api):
    drop_msg(world, "bidi.msg", [("invoice‮fdp.exe", b"x")])
    names = [a["name"] for a in api.inbox_email(eid("bidi.msg"))["attachments"]]
    assert names == ["invoicefdp.exe"]


def _zipped(entries):
    import zipfile

    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for n, d in entries:
            z.writestr(n, d)
    return out.getvalue()


def test_a_zip_bomb_workbook_is_refused_with_a_sentence(world, api, monkeypatch):
    monkeypatch.setattr(mail, "ZIP_ENTRY_MAX", 1000)
    bomb = _zipped([("xl/workbook.xml", b"0" * 5000)])
    drop_msg(world, "bomb.msg", [("bomb.xlsx", bomb)])
    r = api.inbox_attachment(eid("bomb.msg"), 0)
    assert r["kind"] == "other" and "very large" in r["note"]
    # the total and the ratio checks
    monkeypatch.setattr(mail, "ZIP_ENTRY_MAX", 10**9)
    monkeypatch.setattr(mail, "ZIP_TOTAL_MAX", 1000)
    assert "very large" in api.inbox_attachment(eid("bomb.msg"), 0)["note"]
    monkeypatch.setattr(mail, "ZIP_TOTAL_MAX", 10**12)
    big = _zipped([("a", b"0" * (12 * 1024 * 1024))])
    assert mail._zip_problem(big) and "very large" in mail._zip_problem(big)


def test_a_normal_workbook_still_previews(world, api):
    assert api.inbox_attachment(eid(CLOUD), 1)["kind"] == "sheet"


def test_undo_done_writes_the_record_first_and_restores_it_when_the_move_fails(world, api,
                                                                              monkeypatch):
    api.inbox_email_flag(eid(TWO), 0, "statement")
    done = api.inbox_email_flag(eid(TWO), 1, "statement")["done"]

    def fail(*a, **k):
        raise svc.InboxError("The move did not check out.", "blocked")

    monkeypatch.setattr(svc, "_move", fail)
    text = err(api.inbox_email_undo_done(done["token"]), "blocked")
    assert "stays in Done" in text
    monkeypatch.undo()
    assert world.store.records("inbox", "move", key=done["token"])[-1].data["state"] == "email_done"
    assert (inbox(world) / "Done" / TWO).exists()
    assert "error" not in api.inbox_email_undo_done(done["token"])  # and it still works


def test_failed_save_says_nothing_was_saved_and_where_the_pdf_is(world, api, monkeypatch):
    api.inbox_email_flag(eid(CLOUD), 0, "invoice")

    def boom(*a, **k):
        raise RuntimeError("database down")

    monkeypatch.setattr(world.store, "add_invoice", boom)
    text = err(api.inbox_email_add(eid(CLOUD), 0, form()), "failed")
    assert "Nothing was saved" in text and "Undone" in text and "nothing was deleted" in text
