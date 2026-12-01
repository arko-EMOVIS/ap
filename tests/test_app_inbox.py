"""The Inbox screen's Python side (AP_Design.md §5.2): listing, suggestions, the form's checks,
Add Invoice, Not an Invoice and both Undos. File moves are the point: a name clash, a locked
file, a file gone between listing and add, an undo after the file was moved elsewhere, a path
that escapes the sandbox. Everything runs on a demo world built in tmp_path."""

from __future__ import annotations

import base64
import hashlib
import json
import os
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from ap.app import demo
from ap.app import inbox_service as svc
from ap.app.bridge import Api
from ap.app.demo import layout
from ap.record import FlagCode, Status

TODAY = date(2026, 11, 23)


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


def pick(api, name):
    files = api.inbox_files()["files"]
    return next(f for f in files if f["name"] == name)


def form(**kw):
    base = dict(company="1391", vendor_id="100101", vendor_name="Made Up Cloud",
                invoice_number="88123", invoice_date="2026-11-20", currency="USD", tax="0.00",
                amount="$2,140.00", coding="po", po_numbers=["4510023311"],
                requestor="Pat Example", description="Hosting")
    base.update(kw)
    return base


def folder(world, code, name):
    c = svc._companies(None)
    return world.config.sandbox_root / c.by_code(code).folder / c.folders.ap / name


def ledger_text(world):
    return (world.config.agent_state_dir / "ledger.jsonl").read_text(encoding="utf-8")


# -- listing and ids ---------------------------------------------------------------------------

def test_files_lists_every_company_and_skips_not_invoices(world, api):
    sub = folder(world, "1391", layout.AP_INBOX) / "Not Invoices"
    sub.mkdir()
    (sub / "old.pdf").write_bytes(b"%PDF-1.4 x")
    (folder(world, "1391", layout.AP_INBOX) / "notes.txt").write_text("x")
    r = api.inbox_files()
    names = {f["name"] for f in r["files"]}
    assert "Invoice_88123.pdf" in names and "Facture 3391.pdf" in names
    assert "old.pdf" not in names and "notes.txt" not in names
    assert len(r["companies"]) == 4
    one = pick(api, "Invoice_88123.pdf")
    assert one["company"] == "1391" and one["size"] > 0 and one["busy"] is False
    assert one["id"] == svc.file_id("1391", "Invoice_88123.pdf")
    assert api.inbox_files()["files"] == r["files"]  # stable


def test_empty_file_is_listed_as_waiting(world, api):
    (folder(world, "1391", layout.AP_INBOX) / "syncing.pdf").write_bytes(b"")
    f = pick(api, "syncing.pdf")
    assert f["busy"] is True
    assert "empty" in err(api.inbox_pdf(f["id"]))


def test_unknown_or_hostile_ids_are_refused(world, api):
    for bad in ["x", "1391", "9999.QQ", "1391.!!", "1391." + base64.urlsafe_b64encode(
            b"../x.pdf").decode().rstrip("="), "1391." + base64.urlsafe_b64encode(
            b"a/b.pdf").decode().rstrip("="), "1391." + base64.urlsafe_b64encode(
            b"x.txt").decode().rstrip("=")]:
        assert err(api.inbox_pdf(bad)) , bad
    assert err(api.inbox_pdf(None), "invalid_input")
    assert err(api.inbox_pdf("a b"), "invalid_input")
    gone = svc.file_id("1391", "never existed.pdf")
    assert err(api.inbox_pdf(gone), "not_found")


def test_pdf_is_base64_of_the_file(world, api):
    f = pick(api, "Invoice_88123.pdf")
    r = api.inbox_pdf(f["id"])
    raw = base64.b64decode(r["data_base64"])
    assert raw == (folder(world, "1391", layout.AP_INBOX) / "Invoice_88123.pdf").read_bytes()
    assert r["name"] == "Invoice_88123.pdf"


@pytest.mark.skipif(os.name == "nt", reason="needs symlinks")
def test_symlink_out_of_the_sandbox_is_not_served(world, api, tmp_path):
    outside = tmp_path / "secret.pdf"
    outside.write_bytes(b"%PDF-1.4 secret")
    link = folder(world, "1391", layout.AP_INBOX) / "link.pdf"
    link.symlink_to(outside)
    assert "link.pdf" not in {f["name"] for f in api.inbox_files()["files"]}
    assert err(api.inbox_pdf(svc.file_id("1391", "link.pdf")), "not_found")


# -- suggestions -------------------------------------------------------------------------------

def test_suggest_reads_the_pdf_text_and_marks_sources(world, api):
    f = pick(api, "Invoice_88123.pdf")
    s = api.inbox_suggest(f["id"])
    assert s["vendor"]["name"] == "Made Up Cloud" and s["vendor"]["id"] == "100101"
    assert s["invoice_number"]["value"] == "88123"
    assert s["invoice_date"]["value"] == (TODAY.replace(day=TODAY.day - 4)).isoformat()
    assert s["amount"]["value"] == "2140.00"
    assert [p["value"] for p in s["po_numbers"]] == ["4510023311"]
    assert all(s[k]["source"] for k in ("vendor", "invoice_number", "invoice_date", "amount"))


def test_suggest_credit_memo_and_unreadable_pdf(world, api):
    f = pick(api, "Credit note 3312.pdf")
    s = api.inbox_suggest(f["id"])
    assert s["amount"]["value"] == "-412.50" and s["credit"] is True
    junk = folder(world, "1391", layout.AP_INBOX) / "scan.pdf"
    junk.write_bytes(b"%PDF-1.4 not really a pdf")
    s = api.inbox_suggest(svc.file_id("1391", "scan.pdf"))
    assert s["vendor"] is None and "by hand" in s["note"]


@pytest.mark.parametrize("text,value", [
    ("$1,234.56", "1234.56"), ("(1,234.56)", "-1234.56"), ("-12.5", "-12.50"), ("-12.50", "-12.50"),
    ("CAD$ 1 200.00", "1200.00"), ("12,50", None), ("12,5", None), ("1,2345", None),
    ("1 2", None), ("1,234", "1234.00"),
    ("1,234,567.89", "1234567.89"), ("abc", None),
    ("", None), ("0.001", None), ("1.2.3", None), ("(0.00)", "0.00")])
def test_parse_money_is_exact(text, value):
    got = svc.parse_money(text)
    assert (None if got is None else format(got, "f")) == value
    assert got is None or isinstance(got, Decimal)


def test_parse_date_forms():
    assert svc.parse_date("November 2, 2026") == date(2026, 11, 2)
    assert svc.parse_date("11/02/2026") == date(2026, 11, 2)
    assert svc.parse_date("2026-11-02") == date(2026, 11, 2)
    assert svc.parse_date("13/45/2026") is None
    assert svc.parse_date("soon") is None


def test_inbox_parse_for_selected_text(api):
    assert api.inbox_parse("date", "November 2, 2026") == {"value": "2026-11-02"}
    assert api.inbox_parse("amount", "$1,234.56") == {"value": "1234.56"}
    assert api.inbox_parse("po", "PO 4510023311 rev") == {"value": "4510023311"}
    assert api.inbox_parse("invoice_no", "  INV  123 ") == {"value": "INV 123"}
    assert err(api.inbox_parse("date", "hello"), "not_a_date")
    assert err(api.inbox_parse("amount", "hello"), "not_an_amount")
    assert err(api.inbox_parse("po", "12"), "not_a_po")
    assert err(api.inbox_parse("nope", "x"), "invalid_input")
    assert err(api.inbox_parse("date", 5), "invalid_input")


# -- lookups -----------------------------------------------------------------------------------

def test_lookup_vendors_and_people(api):
    r = api.inbox_lookup_vendors("made")
    assert [v["name"] for v in r["vendors"]] == ["Made Up Cloud"]
    assert r["vendors"][0]["id"] == "100101"
    assert api.inbox_lookup_vendors("100102")["vendors"][0]["name"] == "Sample Supplies Ltd."
    assert len(api.inbox_lookup_vendors("")["vendors"]) >= 12
    assert api.inbox_lookup_vendors("zzzz")["vendors"] == []
    assert {"name": "Pat Example"} in api.inbox_lookup_people("pat")["people"]
    assert err(api.inbox_lookup_vendors("x" * 500), "invalid_input")


def test_lookup_uses_sapdata_vendor_records_when_present(world, api):
    world.store.add_record("sapdata", "vendor", "200500", {"id": "200500", "name": "Zeta Parts"},
                           by="AP")
    assert api.inbox_lookup_vendors("zeta")["vendors"][0]["id"] == "200500"


# -- checks ------------------------------------------------------------------------------------

def codes(r):
    return [w["code"] for w in r["warnings"]]


def test_check_possible_duplicate(world, api):
    inv = next(i for i in world.store.list_invoices() if i.company == "1391" and i.vendor_name
               and i.status != Status.VOID)
    r = api.inbox_check(form(vendor_id=inv.vendor_id, vendor_name=inv.vendor_name,
                             invoice_number=inv.invoice_number))
    assert "duplicate_number" in codes(r)
    assert "Possible duplicate" in r["warnings"][0]["text"]


def test_check_duplicate_by_amount_and_date_under_another_number(world, api):
    inv = next(i for i in world.store.list_invoices() if i.vendor_name and i.amount
               and i.invoice_date and i.status != Status.VOID)
    r = api.inbox_check(form(vendor_id=inv.vendor_id, vendor_name=inv.vendor_name,
                             invoice_number="ZZ-OTHER-1", amount=format(inv.amount, "f"),
                             invoice_date=inv.invoice_date.isoformat(), company=inv.company))
    assert "duplicate_amount" in codes(r)


def test_check_future_date_and_taxes(api):
    r = api.inbox_check(form(invoice_date="2026-12-24", invoice_number="NEW-1"))
    assert "date_future" in codes(r)
    r = api.inbox_check(form(invoice_number="NEW-2", tax="5000.00", amount="100.00"))
    assert "totals_taxes_exceed_total" in codes(r)


def test_check_never_blocks_and_reports_problems_by_field(api):
    r = api.inbox_check(form(amount="abc", invoice_date="someday", po_numbers=["123"]))
    assert set(r["problems"]) >= {"amount", "invoice_date", "po_numbers"}
    assert api.inbox_check({})["warnings"] == []
    assert api.inbox_check(None)["problems"] == {}
    assert api.inbox_check(form(vendor_id=""))["vendor_not_set_up"] is True


def test_gst_only_for_1320(api):
    assert "gst" in api.inbox_check(form(gst="10.00"))["problems"]
    assert "gst" not in api.inbox_check(form(company="1320", gst="10.00", qst="20.00"))["problems"]


# -- Add Invoice -------------------------------------------------------------------------------

def test_add_invoice_moves_names_and_records(world, api):
    f = pick(api, "Invoice_88123.pdf")
    src = folder(world, "1391", layout.AP_INBOX) / f["name"]
    sha = hashlib.sha256(src.read_bytes()).hexdigest()
    r = api.inbox_add(f["id"], form(invoice_number="88123-NEW"))
    assert r["message"] == "Made Up Cloud Inv. 88123-NEW added"
    assert r["file_name"] == "Made Up Cloud Inv. 88123-NEW 11-20-2026 $2,140.00.pdf"
    dst = folder(world, "1391", layout.TO_RECORD) / r["file_name"]
    assert dst.is_file() and not src.exists()
    assert hashlib.sha256(dst.read_bytes()).hexdigest() == sha
    inv = world.store.get_invoice(r["invoice_id"])
    assert inv.status == Status.PENDING
    assert inv.amount == Decimal("2140.00") and inv.date_received == TODAY
    assert inv.pr_po == "4510023311" and inv.requestor == "Pat Example"
    doc = inv.documents[0]
    assert doc.sha256 == sha and doc.size == dst.stat().st_size
    assert doc.path == dst.relative_to(world.config.sandbox_root).as_posix()
    assert [ln.po for ln in inv.lines] == ["4510023311"]
    assert inv.lines[0].amount == Decimal("2140.00")
    assert inv.flags == ()
    assert f["id"] not in {x["id"] for x in api.inbox_files()["files"]}
    text = ledger_text(world)
    assert '"phase": "intent"' in text and '"phase": "done"' in text


def test_add_invoice_flags_no_po_and_vendor_not_set_up(world, api):
    f = pick(api, "Brand New Vendor invoice 7.pdf")
    r = api.inbox_add(f["id"], form(vendor_id="", vendor_name="Brand New Vendor Ltd.",
                                    invoice_number="BNV-7", po_numbers=[], amount="1180.00"))
    inv = world.store.get_invoice(r["invoice_id"])
    assert {fl.code for fl in inv.flags} == {FlagCode.NO_PO, FlagCode.VENDOR_NOT_SET_UP}
    assert inv.pr_po == ""


def test_add_invoice_keeps_a_warning_as_a_flag_with_a_note(world, api):
    f = pick(api, "Future dated 9917.pdf")
    r = api.inbox_add(f["id"], form(
        company="1320", invoice_number="9917", invoice_date="2026-12-24", currency="CAD",
        amount="955.10", po_numbers=["4510027744"]))
    assert [w["code"] for w in r["warnings"]] == ["date_future"]
    inv = world.store.get_invoice(r["invoice_id"])
    flag = next(fl for fl in inv.flags if fl.code == FlagCode.MANUAL)
    assert "in the future" in flag.note and flag.manual is False
    assert (folder(world, "1320", layout.TO_RECORD) / r["file_name"]).is_file()
    assert "CAD$955.10" in r["file_name"]


def test_add_credit_memo_is_negative_and_named_in_brackets(world, api):
    f = pick(api, "Credit note 3312.pdf")
    r = api.inbox_add(f["id"], form(vendor_id="100102", vendor_name="Sample Supplies Ltd.",
                                    invoice_number="CN-3312", amount="(412.50)",
                                    po_numbers=["4510025501"]))
    assert world.store.get_invoice(r["invoice_id"]).amount == Decimal("-412.50")
    assert r["file_name"].endswith("$(412.50).pdf")


def test_add_with_several_po_and_pr_numbers(world, api):
    f = pick(api, "INV-55120 Placeholder Labs.pdf")
    r = api.inbox_add(f["id"], form(vendor_id="100104", vendor_name="Placeholder Labs",
                                    invoice_number="55120", amount="12950.00",
                                    po_numbers=["4510029876", "2000123456", "PR 2000123457"]))
    inv = world.store.get_invoice(r["invoice_id"])
    assert inv.pr_po == "4510029876/PR 2000123456/PR 2000123457"
    assert [(ln.po, ln.pr) for ln in inv.lines] == [
        ("4510029876", None), (None, "2000123456"), (None, "2000123457")]
    assert all(ln.amount is None for ln in inv.lines)


def test_add_no_po_needed_with_gl_lines_must_add_up(world, api):
    f = pick(api, "Pretend Power 10-2026.pdf")
    base = form(vendor_id="100110", vendor_name="Pretend Power & Light", invoice_number="PPL-77801",
                amount="1932.47", coding="no_po", po_numbers=[])
    bad = api.inbox_add(f["id"], {**base, "gl_lines": [
        {"gl": "6100", "cost_center": "CC10", "amount": "1000.00"}]})
    assert "Left to allocate: 932.47" in err(bad, "invalid_input")
    assert (folder(world, "1391", layout.AP_INBOX) / f["name"]).exists()
    ok = api.inbox_add(f["id"], {**base, "gl_lines": [
        {"gl": "6100", "cost_center": "CC10", "amount": "1000.00"},
        {"gl": "6200", "cost_center": "WBS-1", "kind": "wbs", "amount": "932.47"}]})
    inv = world.store.get_invoice(ok["invoice_id"])
    assert inv.pr_po == "N/A" and inv.gl == "6100, 6200"
    assert [(ln.gl, ln.no_po_needed) for ln in inv.lines] == [("6100", True), ("6200", True)]
    assert FlagCode.NO_PO not in {fl.code for fl in inv.flags}


def test_add_refuses_bad_form_without_moving(world, api):
    f = pick(api, "Invoice_88123.pdf")
    src = folder(world, "1391", layout.AP_INBOX) / f["name"]
    for bad in (form(vendor_name=""), form(invoice_number=""), form(amount=""),
                form(invoice_date=""), form(company="9999"), form(amount="12.345"),
                form(po_numbers=["abc"]), form(currency="dollars")):
        assert err(api.inbox_add(f["id"], bad), "invalid_input")
    to_record = folder(world, "1391", layout.TO_RECORD)
    assert src.exists() and not list(to_record.glob("Made Up Cloud Inv. 88123*"))
    assert err(api.inbox_add("nonsense id", form()), "invalid_input")
    assert err(api.inbox_add(f["id"], {"company": ["x"]}), "invalid_input")


def test_add_name_clash_is_refused_and_nothing_is_overwritten(world, api):
    f = pick(api, "Invoice_88123.pdf")
    src = folder(world, "1391", layout.AP_INBOX) / f["name"]
    target = (folder(world, "1391", layout.TO_RECORD)
              / "Made Up Cloud Inv. 88123 11-20-2026 $2,140.00.pdf")
    target.write_bytes(b"%PDF-1.4 somebody else's file")
    before = src.read_bytes()
    msg = err(api.inbox_add(f["id"], form()), "name_taken")
    assert "never overwrites" in msg and target.name in msg
    assert target.read_bytes() == b"%PDF-1.4 somebody else's file"
    assert src.read_bytes() == before
    assert not [i for i in world.store.list_invoices() if i.invoice_number == "88123"
                and i.vendor_name == "Made Up Cloud" and i.date_received == TODAY
                and i.created_at.date() == TODAY and i.documents and
                i.documents[0].path.endswith(target.name)]


def test_move_never_replaces_even_if_the_target_appears_at_the_last_moment(world, tmp_path):
    src = folder(world, "1391", layout.AP_INBOX) / "Invoice_88123.pdf"
    dst = folder(world, "1391", layout.TO_RECORD) / "late.pdf"
    dst.write_bytes(b"%PDF-1.4 late")
    with pytest.raises(FileExistsError):
        svc.move_no_overwrite(src, dst)
    assert dst.read_bytes() == b"%PDF-1.4 late" and src.exists()


def test_add_file_gone_between_listing_and_add(world, api):
    f = pick(api, "Invoice_88123.pdf")
    (folder(world, "1391", layout.AP_INBOX) / f["name"]).rename(
        folder(world, "1391", layout.AP_INBOX).parent / "moved by hand.pdf")
    assert err(api.inbox_add(f["id"], form()), "not_found")
    assert not [i for i in world.store.list_invoices() if i.invoice_number == "88123"
                and i.documents and "Inv. 88123" in i.documents[0].path]


def test_add_locked_file_changes_nothing(world, api, monkeypatch):
    f = pick(api, "Invoice_88123.pdf")
    src = folder(world, "1391", layout.AP_INBOX) / f["name"]

    def locked(a, b):
        raise PermissionError("locked by OneDrive")

    monkeypatch.setattr(svc, "move_no_overwrite", locked)
    msg = err(api.inbox_add(f["id"], form(invoice_number="LOCKED-1")), "busy")
    assert "locked" in msg and "Nothing was moved" in msg
    assert src.exists()
    assert not [i for i in world.store.list_invoices() if i.invoice_number == "LOCKED-1"]
    # the ledger says it failed, so nothing is repeated blindly; a later try works
    monkeypatch.undo()
    r = api.inbox_add(f["id"], form(invoice_number="LOCKED-1"))
    assert "error" not in r and not src.exists()


def test_add_rolls_the_file_back_when_the_record_fails(world, api, monkeypatch):
    f = pick(api, "Invoice_88123.pdf")
    src = folder(world, "1391", layout.AP_INBOX) / f["name"]

    def boom(*a, **k):
        raise RuntimeError("database trouble")

    monkeypatch.setattr(type(world.store), "add_invoice", boom)
    r = api.inbox_add(f["id"], form(invoice_number="ROLL-1"))
    assert err(r, "failed")
    assert src.exists()
    rolled = (folder(world, "1391", layout.TO_RECORD)
              / "Made Up Cloud Inv. ROLL-1 11-20-2026 $2,140.00.pdf")
    assert not rolled.exists()
    assert '"rollback' in ledger_text(world) or "inbox-rollback" in ledger_text(world)


def test_add_without_a_database(world, tmp_path):
    api = Api(demo=True, today=lambda: TODAY, demo_factory=lambda: world)
    f = pick(api, "Invoice_88123.pdf")
    plain = Api(today=lambda: TODAY)
    assert err(plain.inbox_add(f["id"], form()), "no_database")
    assert err(plain.inbox_files(), "no_config")
    assert plain.inbox_lookup_vendors("x") == {"vendors": []}


def test_file_name_with_forbidden_characters_is_made_safe(world, api):
    f = pick(api, "Pretend Power 10-2026.pdf")
    r = api.inbox_add(f["id"], form(vendor_id="100110", vendor_name="Pretend Power & Light",
                                    invoice_number="PPL/77801", amount="1932.47",
                                    po_numbers=["4510029876"]))
    assert "/" not in r["file_name"]
    assert (folder(world, "1391", layout.TO_RECORD) / r["file_name"]).is_file()


def test_a_missing_destination_folder_is_made_by_the_move(world):
    src = folder(world, "1391", layout.AP_INBOX) / "Invoice_88123.pdf"
    dst = folder(world, "1391", "A New Folder") / "x.pdf"
    sha = hashlib.sha256(src.read_bytes()).hexdigest()
    svc._move(world.config, src, dst, sha, "inbox-test-1", "test")
    assert dst.is_file() and not src.exists()


# -- Undo add ----------------------------------------------------------------------------------

def test_undo_add_moves_back_and_voids(world, api):
    f = pick(api, "Invoice_88123.pdf")
    src = folder(world, "1391", layout.AP_INBOX) / f["name"]
    original = src.read_bytes()
    r = api.inbox_add(f["id"], form(invoice_number="UNDO-1"))
    dst = folder(world, "1391", layout.TO_RECORD) / r["file_name"]
    u = api.inbox_undo_add(r["token"])
    assert "error" not in u and u["file_id"] == f["id"]
    assert src.read_bytes() == original and not dst.exists()
    inv = world.store.get_invoice(r["invoice_id"])
    assert inv.status == Status.VOID
    notes = [h.note for h in world.store.history(inv.id) if h.action.value == "status"]
    assert any("Add undone" in (n or "") for n in notes)
    assert "already undone" in err(api.inbox_undo_add(r["token"]), "already")
    # the same file can be added again: a fresh ledger action, not "skipped"
    again = api.inbox_add(f["id"], form(invoice_number="UNDO-2"))
    assert "error" not in again and not src.exists()
    assert (folder(world, "1391", layout.TO_RECORD) / again["file_name"]).is_file()


def test_undo_after_the_file_was_moved_elsewhere_is_refused(world, api):
    f = pick(api, "Invoice_88123.pdf")
    r = api.inbox_add(f["id"], form(invoice_number="UNDO-3"))
    dst = folder(world, "1391", layout.TO_RECORD) / r["file_name"]
    moved = dst.parent.parent / "somewhere else.pdf"
    dst.rename(moved)
    msg = err(api.inbox_undo_add(r["token"]), "gone")
    assert "no longer where AP put it" in msg and moved.exists()
    assert world.store.get_invoice(r["invoice_id"]).status == Status.PENDING


def test_undo_when_the_old_name_is_taken_again_is_refused(world, api):
    f = pick(api, "Invoice_88123.pdf")
    src = folder(world, "1391", layout.AP_INBOX) / f["name"]
    r = api.inbox_add(f["id"], form(invoice_number="UNDO-4"))
    src.write_bytes(b"%PDF-1.4 a new scan with the old name")
    msg = err(api.inbox_undo_add(r["token"]), "name_taken")
    assert "never overwrites" in msg
    assert src.read_bytes() == b"%PDF-1.4 a new scan with the old name"
    assert (folder(world, "1391", layout.TO_RECORD) / r["file_name"]).exists()
    assert world.store.get_invoice(r["invoice_id"]).status == Status.PENDING


def test_undo_after_the_invoice_moved_on_is_refused(world, api):
    f = pick(api, "Invoice_88123.pdf")
    r = api.inbox_add(f["id"], form(invoice_number="UNDO-5"))
    world.store.set_status(r["invoice_id"], Status.READY, by="AP")
    assert "Ready to Record" in err(api.inbox_undo_add(r["token"]), "moved_on")
    assert (folder(world, "1391", layout.TO_RECORD) / r["file_name"]).exists()


def test_undo_tokens_are_checked(api):
    assert err(api.inbox_undo_add("zz"), "invalid_input")
    assert err(api.inbox_undo_add("0" * 16), "not_found")
    assert err(api.inbox_undo_not_invoice("0" * 16), "not_found")
    assert err(api.inbox_undo_add(None), "invalid_input")


def test_a_record_path_that_escapes_the_sandbox_is_not_followed(world, api):
    f = pick(api, "Invoice_88123.pdf")
    r = api.inbox_add(f["id"], form(invoice_number="ESC-1"))
    rec = world.store.records("inbox", "move", key=r["token"])[-1].data
    bad = "../../outside.pdf"
    world.store.add_record("inbox", "move", r["token"], {**rec, "to": bad}, by="AP")
    assert "outside" in err(api.inbox_undo_add(r["token"])).lower()
    world.store.add_record("inbox", "move", r["token"], {**rec, "from": bad}, by="AP")
    assert "outside" in err(api.inbox_undo_add(r["token"])).lower()


# -- Not an Invoice ----------------------------------------------------------------------------

def test_not_an_invoice_moves_to_not_invoices_and_back(world, api):
    f = pick(api, "statement november.pdf")
    inbox = folder(world, "1391", layout.AP_INBOX)
    r = api.inbox_not_invoice(f["id"], "Statement")
    assert (inbox / "Not Invoices" / "statement november.pdf").is_file()
    assert not (inbox / f["name"]).exists()
    assert f["id"] not in {x["id"] for x in api.inbox_files()["files"]}
    rec = world.store.records("inbox", "move", key=r["token"])[-1]
    assert rec.data["reason"] == "Statement"
    u = api.inbox_undo_not_invoice(r["token"])
    assert u["file_id"] == f["id"] and (inbox / f["name"]).is_file()
    assert err(api.inbox_undo_not_invoice(r["token"]), "already")


def test_not_an_invoice_never_overwrites_a_same_named_file(world, api):
    inbox = folder(world, "1391", layout.AP_INBOX)
    f = pick(api, "statement november.pdf")
    (inbox / "Not Invoices").mkdir()
    (inbox / "Not Invoices" / f["name"]).write_bytes(b"%PDF-1.4 earlier one")
    api.inbox_not_invoice(f["id"], "Duplicate of Inv. 5")
    assert (inbox / "Not Invoices" / f["name"]).read_bytes() == b"%PDF-1.4 earlier one"
    assert (inbox / "Not Invoices" / "statement november (2).pdf").is_file()


def test_not_an_invoice_reasons_and_errors(world, api):
    f = pick(api, "statement november.pdf")
    assert err(api.inbox_not_invoice(f["id"], "Because"), "invalid_input")
    assert err(api.inbox_not_invoice(f["id"], ""), "invalid_input")
    assert err(api.inbox_not_invoice(svc.file_id("1391", "ghost.pdf"), "Not AP"), "not_found")
    for reason in svc.NOT_INVOICE_REASONS:  # every offered reason is accepted
        assert reason.split()[0] in {"Statement", "Remittance", "Reminder", "Not", "Duplicate"}
    assert (folder(world, "1391", layout.AP_INBOX) / f["name"]).exists()


def test_not_invoice_locked_file_is_left_alone(world, api, monkeypatch):
    f = pick(api, "statement november.pdf")

    def locked(a, b):
        raise PermissionError

    monkeypatch.setattr(svc, "move_no_overwrite", locked)
    assert err(api.inbox_not_invoice(f["id"], "Statement"), "busy")
    assert (folder(world, "1391", layout.AP_INBOX) / f["name"]).exists()
    assert not (folder(world, "1391", layout.AP_INBOX) / "Not Invoices" / f["name"]).exists()


def test_every_move_is_written_to_the_ledger_before_and_after(world, api):
    f = pick(api, "statement november.pdf")
    api.inbox_not_invoice(f["id"], "Reminder")
    lines = [ln for ln in ledger_text(world).splitlines() if "inbox-notinv" in ln]
    phases = [json.loads(ln)["phase"] for ln in lines]
    assert phases == ["intent", "done"]


def test_demo_world_shows_every_warning_state(world, api):
    names = {f["name"] for f in api.inbox_files()["files"]}
    assert {"Brand New Vendor invoice 7.pdf", "Credit note 3312.pdf", "Future dated 9917.pdf",
            "Resend 2nd copy.pdf"} <= names
    s = api.inbox_suggest(pick(api, "Resend 2nd copy.pdf")["id"])
    r = api.inbox_check(form(vendor_id=s["vendor"]["id"], vendor_name=s["vendor"]["name"],
                             invoice_number=s["invoice_number"]["value"],
                             amount=s["amount"]["value"], invoice_date=s["invoice_date"]["value"]))
    assert "duplicate_number" in codes(r)


# -- review fixes: failures after the rename, rollbacks, links, recovery, long names ---------------

class LateFailLedger:
    """A ledger that does the move, then cannot write the "done" line."""

    def __init__(self, *a, **k):
        pass

    def run(self, action_id, kind, params, do, check):
        do()
        raise PermissionError("the ledger is locked")


def test_ledger_failure_after_the_rename_still_records_the_invoice(world, api, monkeypatch):
    f = pick(api, "Invoice_88123.pdf")
    monkeypatch.setattr(svc, "Ledger", LateFailLedger)
    r = api.inbox_add(f["id"], form(invoice_number="LATE-1"))
    assert "error" not in r and "last line" in r["notice"]
    dst = folder(world, "1391", layout.TO_RECORD) / r["file_name"]
    assert dst.is_file() and not (folder(world, "1391", layout.AP_INBOX) / f["name"]).exists()
    inv = world.store.get_invoice(r["invoice_id"])
    assert inv.documents[0].path.endswith(r["file_name"])
    assert world.store.records("inbox", "move", key=r["token"])[-1].data["ledger_written"] is False


def test_ledger_failure_after_the_rename_for_not_invoice(world, api, monkeypatch):
    f = pick(api, "statement november.pdf")
    monkeypatch.setattr(svc, "Ledger", LateFailLedger)
    r = api.inbox_not_invoice(f["id"], "Statement")
    assert "error" not in r and r["undo_available"] is True and r["notice"]
    assert (folder(world, "1391", layout.AP_INBOX) / "Not Invoices" / f["name"]).is_file()


@pytest.mark.skipif(os.name == "nt", reason="links work differently")
def test_old_name_that_cannot_be_removed_is_reported_as_both_names(world, api, monkeypatch):
    f = pick(api, "Invoice_88123.pdf")

    def link_then_fail(src, dst):
        os.link(src, dst)
        raise PermissionError("cannot remove the old name")

    monkeypatch.setattr(svc, "move_no_overwrite", link_then_fail)
    msg = err(api.inbox_add(f["id"], form(invoice_number="BOTH-1")), "both_names")
    assert "under both names" in msg and "Invoice_88123.pdf" in msg and "Inv. BOTH-1" in msg
    assert not [i for i in world.store.list_invoices() if i.invoice_number == "BOTH-1"]


def test_failed_rollback_says_where_the_file_is(world, api, monkeypatch):
    f = pick(api, "Invoice_88123.pdf")
    real_move, calls = svc._move, []

    def move(*a, **k):
        calls.append(1)
        if len(calls) == 2:
            raise svc.InboxError("The file is locked.", "busy")
        return real_move(*a, **k)

    def boom(*a, **k):
        raise RuntimeError("database trouble")

    monkeypatch.setattr(svc, "_move", move)
    monkeypatch.setattr(type(world.store), "add_invoice", boom)
    msg = err(api.inbox_add(f["id"], form(invoice_number="RB-1")), "failed")
    assert "could not be put back" in msg and "1 To Record" in msg and "Inv. RB-1" in msg
    kept = (folder(world, "1391", layout.TO_RECORD)
            / "Made Up Cloud Inv. RB-1 11-20-2026 $2,140.00.pdf")
    assert kept.is_file()


@pytest.mark.skipif(os.name == "nt", reason="needs symlinks")
def test_a_linked_destination_folder_is_refused(world, api, tmp_path):
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (folder(world, "1391", layout.AP_INBOX) / "Not Invoices").symlink_to(outside)
    f = pick(api, "statement november.pdf")
    assert "link" in err(api.inbox_not_invoice(f["id"], "Statement"), "refused")
    assert list(outside.iterdir()) == []
    assert (folder(world, "1391", layout.AP_INBOX) / f["name"]).exists()


def test_undo_refuses_a_file_whose_content_changed(world, api):
    f = pick(api, "Invoice_88123.pdf")
    r = api.inbox_add(f["id"], form(invoice_number="CHG-1"))
    dst = folder(world, "1391", layout.TO_RECORD) / r["file_name"]
    dst.write_bytes(b"%PDF-1.4 somebody replaced it")
    assert "not the file AP put there" in err(api.inbox_undo_add(r["token"]), "changed")
    assert dst.read_bytes() == b"%PDF-1.4 somebody replaced it"
    assert world.store.get_invoice(r["invoice_id"]).status == Status.PENDING


def test_a_failed_undo_move_puts_the_record_back(world, api, monkeypatch):
    f = pick(api, "Invoice_88123.pdf")
    r = api.inbox_add(f["id"], form(invoice_number="UF-1"))
    dst = folder(world, "1391", layout.TO_RECORD) / r["file_name"]

    def locked(a, b):
        raise PermissionError("locked")

    monkeypatch.setattr(svc, "move_no_overwrite", locked)
    msg = err(api.inbox_undo_add(r["token"]), "busy")
    assert "Pending again" in msg and "1 To Record" in msg
    assert dst.is_file()
    assert world.store.get_invoice(r["invoice_id"]).status == Status.PENDING
    monkeypatch.undo()
    assert "error" not in api.inbox_undo_add(r["token"])  # the record said "added" again
    assert world.store.get_invoice(r["invoice_id"]).status == Status.VOID


def test_files_moved_without_a_record_are_listed_as_needing_a_look(world, api):
    assert api.inbox_files()["needs_look"] == []
    f = pick(api, "Invoice_88123.pdf")
    src = folder(world, "1391", layout.AP_INBOX) / f["name"]
    dst = folder(world, "1391", layout.TO_RECORD) / "orphan.pdf"
    svc._move(world.config, src, dst, hashlib.sha256(src.read_bytes()).hexdigest(),
              "inbox-add-" + "a" * 16, "add invoice")  # a stop before the record was written
    look = api.inbox_files()["needs_look"]
    assert [x["name"] for x in look] == ["Invoice_88123.pdf"]
    assert look[0]["where"].endswith("1 To Record/orphan.pdf") and "add it again" in look[0]["what"]
    # a normal add leaves nothing to look at
    g = pick(api, "Facture 3391.pdf")
    api.inbox_add(g["id"], form(
        company="1320", vendor_id="100105", vendor_name="Fictional Fasteners",
        invoice_number="3391", currency="CAD", amount="2614.33", po_numbers=["4510027744"]))
    assert len(api.inbox_files()["needs_look"]) == 1


def test_not_invoice_when_the_record_cannot_be_written(world, api, monkeypatch):
    f = pick(api, "statement november.pdf")

    def boom(*a, **k):
        raise RuntimeError("database trouble")

    monkeypatch.setattr(type(world.store), "add_record", boom)
    r = api.inbox_not_invoice(f["id"], "Statement")
    assert r["undo_available"] is False and r["token"] is None
    assert "Undo is not available" in r["message"] and "Not Invoices" in r["message"]
    assert (folder(world, "1391", layout.AP_INBOX) / "Not Invoices" / f["name"]).is_file()


def test_accepted_suggestions_are_written_in_the_history_note(world, api):
    f = pick(api, "Invoice_88123.pdf")
    r = api.inbox_add(f["id"], form(invoice_number="SUG-1",
                                    suggested=["vendor_name", "amount", "x"]))
    created = world.store.history(r["invoice_id"])[0]
    assert created.note == "Added from the Inbox. Accepted suggestions on Add: vendor, amount"
    r2 = api.inbox_add(pick(api, "statement november.pdf")["id"],
                       form(invoice_number="SUG-2", vendor_name="Demo Telecom", vendor_id="100106"))
    assert world.store.history(r2["invoice_id"])[0].note == "Added from the Inbox"


def test_long_vendor_names_are_cut_and_long_numbers_refused(world, api, monkeypatch):
    f = pick(api, "Invoice_88123.pdf")
    r = api.inbox_add(f["id"], form(vendor_name="V" * 190, vendor_id="", invoice_number="LONG-1"))
    stem = r["file_name"][:-4]
    full = folder(world, "1391", layout.TO_RECORD) / r["file_name"]
    assert len(stem) <= svc.NAME_MAX and len(str(full)) <= svc.MAX_PATH
    assert " Inv. LONG-1 11-20-2026 $2,140.00" in stem
    g = pick(api, "statement november.pdf")
    monkeypatch.setattr(svc, "NAME_MAX", 60)  # a long number cannot be saved by cutting the vendor
    assert "too long" in err(api.inbox_add(g["id"], form(invoice_number="9" * 55)),
                             "name_too_long")
    assert (folder(world, "1391", layout.AP_INBOX) / g["name"]).exists()


def test_a_path_too_long_for_windows_is_refused_with_its_own_sentence(world, api):
    f = pick(api, "Invoice_88123.pdf")
    src = folder(world, "1391", layout.AP_INBOX) / f["name"]
    dst = folder(world, "1391", layout.TO_RECORD) / ("x" * 100 + "/" * 0) / ("y" * 200 + ".pdf")
    with pytest.raises(svc.InboxError) as e:
        svc._move(world.config, src, dst, "0" * 64, "inbox-test-long", "test")
    assert e.value.code == "name_too_long" and src.exists()


# -- putting files in by hand: inbox_import --------------------------------------------------------

def b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def put(api, name, data=b"%PDF-1.4 made up", **kw):
    return api.inbox_import(name, b64(data), kw.pop("company", "1391"), **kw)


def inbox_names(world):
    return sorted(p.name for p in folder(world, "1391", layout.AP_INBOX).iterdir())


def test_import_copies_a_new_file_into_the_inbox_and_it_is_listed(world, api):
    r = put(api, "Made Up Late Invoice.pdf", b"%PDF-1.4 abc")
    assert r["name"] == "Made Up Late Invoice.pdf" and r["size"] == 12 and not r["renamed"]
    dst = folder(world, "1391", layout.AP_INBOX) / "Made Up Late Invoice.pdf"
    assert dst.read_bytes() == b"%PDF-1.4 abc"
    assert pick(api, "Made Up Late Invoice.pdf")["id"] == r["id"]
    assert not list(dst.parent.glob("*.partial"))


@pytest.mark.parametrize("name", ["Invoice from vendor.msg", "Forwarded.eml", "UPPER.PDF"])
def test_import_takes_msg_eml_and_pdf_in_any_case(world, api, name):
    r = put(api, name, b"x" * 20)
    assert "error" not in r, r
    assert r["name"].rsplit(".", 1)[1] == name.rsplit(".", 1)[1].lower()


@pytest.mark.parametrize("name", ["run.exe", "notes.txt", "sheet.xlsx", "noextension", "x.pdf.exe",
                                  ".pdf.", "archive.zip"])
def test_import_refuses_other_types(world, api, name):
    before = inbox_names(world)
    assert err(put(api, name), "bad_type")
    assert inbox_names(world) == before


def test_import_never_overwrites_a_name_clash_gets_a_number(world, api):
    first = put(api, "Same.pdf", b"one")
    second = put(api, "Same.pdf", b"two")
    third = put(api, "same.PDF", b"three")
    assert (first["name"], second["name"], third["name"]) == (
        "Same.pdf", "Same (2).pdf", "same (3).pdf")
    assert second["renamed"] and not first["renamed"]
    box = folder(world, "1391", layout.AP_INBOX)
    assert [(box / n).read_bytes() for n in ("Same.pdf", "Same (2).pdf", "same (3).pdf")] == [
        b"one", b"two", b"three"]


def test_import_clash_with_a_file_already_in_the_inbox_keeps_it_intact(world, api):
    existing = folder(world, "1391", layout.AP_INBOX) / "Invoice_88123.pdf"
    before = existing.read_bytes()
    r = put(api, "Invoice_88123.pdf", b"different")
    assert r["name"] == "Invoice_88123 (2).pdf"
    assert existing.read_bytes() == before


def test_import_skips_a_name_whose_partial_is_there(world, api):
    box = folder(world, "1391", layout.AP_INBOX)
    (box / "Busy.pdf.partial").write_bytes(b"someone else's half file")
    r = put(api, "Busy.pdf")
    assert r["name"] == "Busy (2).pdf"
    assert (box / "Busy.pdf.partial").read_bytes() == b"someone else's half file"


@pytest.mark.parametrize("given,expected", [
    ("..\\..\\evil.pdf", "evil.pdf"),
    ("../../evil.pdf", "evil.pdf"),
    ("C:\\Users\\me\\Desktop\\a.pdf", "a.pdf"),
    ("/etc/passwd.pdf", "passwd.pdf"),
    ('we<ird>:na|me?*"x.pdf', "we ird na me x.pdf"),
    ("CON.pdf", "CON_.pdf"),
    ("nul.msg", "nul_.msg"),
    ("com1.eml", "com1_.eml"),
    ("trailing dots... .pdf", "trailing dots.pdf"),
    ("tab\tand\nnewline.pdf", "tab and newline.pdf"),
    ("\u202egnp.pdf", "gnp.pdf"),
    (" .pdf", "Imported file.pdf"),
])
def test_import_name_is_made_safe(given, expected):
    assert svc.import_name(given) == expected


def test_import_name_is_cut_to_a_length_cap():
    out = svc.import_name("a" * 400 + ".pdf")
    assert out == "a" * svc.IMPORT_NAME_MAX + ".pdf"


def test_import_a_hostile_name_stays_in_the_inbox(world, api):
    r = put(api, "../../../Pending Invoices/escape.pdf")
    assert r["name"] == "escape.pdf"
    assert (folder(world, "1391", layout.AP_INBOX) / "escape.pdf").is_file()
    assert not (folder(world, "1391", "Pending Invoices") / "escape.pdf").exists()


def test_import_size_cap_and_empty_and_bad_base64(world, api):
    before = inbox_names(world)
    assert err(put(api, "Big.pdf", b"0" * (svc.IMPORT_MAX_BYTES + 1)), "too_big")
    ok = put(api, "Edge.pdf", b"0" * svc.IMPORT_MAX_BYTES)
    assert "error" not in ok, ok
    assert err(api.inbox_import("Empty.pdf", "", "1391"), "empty")
    assert err(put(api, "Zero.pdf", b""), "empty")
    assert err(api.inbox_import("Bad.pdf", "not base64!!", "1391"), "invalid_input")
    assert err(api.inbox_import("Huge.pdf", "A" * (svc.IMPORT_MAX_BYTES * 2), "1391"),
               "invalid_input")
    assert inbox_names(world) == sorted(before + ["Edge.pdf"])


def test_import_input_is_checked(world, api):
    assert err(api.inbox_import(None, "AAAA", "1391"), "invalid_input")
    assert err(api.inbox_import("a.pdf", None, "1391"), "invalid_input")
    assert err(api.inbox_import("a.pdf", "AAAA", "../x"), "invalid_input")
    assert err(api.inbox_import("a.pdf", "AAAA", "9999"), "not_found")


def test_import_needs_to_know_which_inbox_when_there_are_several(world, api):
    before = inbox_names(world)
    assert err(api.inbox_import("a.pdf", b64(b"x")), "invalid_input")
    assert inbox_names(world) == before


def test_import_is_written_through_the_ledger_before_and_after(world, api):
    r = put(api, "Logged.pdf", b"%PDF log me")
    lines = [json.loads(x) for x in ledger_text(world).splitlines()
             if f"inbox-import-{r['token']}" in x]
    assert [x["phase"] for x in lines] == ["intent", "done"]
    assert lines[0]["kind"] == "inbox_import"
    assert lines[0]["params"]["to"].endswith("Logged.pdf")
    assert lines[0]["params"]["sha256"] == hashlib.sha256(b"%PDF log me").hexdigest()


def test_import_refuses_an_inbox_that_is_a_link_out_of_the_root(world, api, tmp_path):
    box = folder(world, "1391", layout.AP_INBOX)
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    for p in box.iterdir():
        p.rename(outside / p.name)
    box.rmdir()
    try:
        os.symlink(outside, box, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("links cannot be made here")
    before = sorted(p.name for p in outside.iterdir())
    assert err(put(api, "Escape.pdf"), "refused")
    assert sorted(p.name for p in outside.iterdir()) == before


def test_import_does_not_make_a_missing_inbox_folder(world, api):
    box = folder(world, "1391", layout.AP_INBOX)
    for p in box.iterdir():
        p.rename(box.parent / ("moved-" + p.name))
    box.rmdir()
    assert err(put(api, "Late.pdf"), "not_found")
    assert not box.exists()


def test_import_a_failed_write_leaves_no_new_name_and_overwrites_nothing(world, api, monkeypatch):
    box = folder(world, "1391", layout.AP_INBOX)

    def boom(src, dst):
        raise PermissionError("locked")

    monkeypatch.setattr(svc, "move_no_overwrite", boom)
    before = {p.name for p in box.iterdir()}
    assert err(put(api, "Locked.pdf"), "busy")
    assert not (box / "Locked.pdf").exists()
    assert {p.name for p in box.iterdir()} - before <= {"Locked.pdf.partial"}


def test_an_imported_email_is_listed_as_an_email(world, api):
    from ap.app.demo.msgfile import make_msg

    data = make_msg(subject="Made up subject", sender_name="Sam Seller",
                    sender_address="sam@seller.example", to=["ap@example.test"], body="hi",
                    html=None, sent=datetime(2026, 11, 20, tzinfo=UTC), attachments=[])
    r = put(api, "Dropped.msg", data)
    f = pick(api, "Dropped.msg")
    assert f["kind"] == "email" and f["subject"] == "Made up subject" and f["id"] == r["id"]


# -- review fixes for inbox_import -------------------------------------------------------------

def test_import_names_with_superscript_digits_and_console_devices_are_not_reserved_names():
    for given, expected in (("COM¹.pdf", "COM¹_.pdf"), ("lpt².eml", "lpt²_.eml"),
                            ("CONIN$.msg", "CONIN$_.msg"), ("conout$.pdf", "conout$_.pdf")):
        assert svc.import_name(given) == expected


def test_import_skips_a_file_that_is_already_in_the_inbox(world, api):
    first = put(api, "Once.pdf", b"%PDF same bytes")
    before = inbox_names(world)
    again = put(api, "Renamed copy.pdf", b"%PDF same bytes")
    assert "Once.pdf" in err(again, "duplicate")
    assert first["name"] == "Once.pdf" and inbox_names(world) == before


def test_import_says_so_when_only_the_ledgers_last_line_failed(world, api, monkeypatch):
    monkeypatch.setattr(svc, "Ledger", LateFailLedger)
    r = put(api, "Late log.pdf", b"%PDF late")
    assert "error" not in r and "last line" in r["notice"]
    assert (folder(world, "1391", layout.AP_INBOX) / "Late log.pdf").read_bytes() == b"%PDF late"


def test_a_normal_import_has_no_notice(world, api):
    assert put(api, "Fine.pdf", b"%PDF fine")["notice"] is None


def test_failed_write_message_mentions_partial_only_when_one_is_left(world, api, monkeypatch):
    box = folder(world, "1391", layout.AP_INBOX)
    real_open = type(box).open

    def no_open(self, *a, **k):
        if self.name.endswith(".partial"):
            raise OSError("disk full")
        return real_open(self, *a, **k)

    monkeypatch.setattr(type(box), "open", no_open)
    msg = err(put(api, "Nowrite.pdf", b"%PDF x"), "failed")
    assert ".partial" not in msg and not list(box.glob("*.partial"))


def test_a_stopped_import_is_reported_in_needs_a_look(world, api, monkeypatch):
    box = folder(world, "1391", layout.AP_INBOX)

    def stop(src, dst):
        raise KeyboardInterrupt  # the program was stopped between the write and the rename

    monkeypatch.setattr(svc, "move_no_overwrite", stop)
    with pytest.raises(KeyboardInterrupt):
        svc.import_file(world.config, "Stopped.pdf", b"%PDF half", "1391")
    monkeypatch.undo()
    assert (box / "Stopped.pdf.partial").is_file() and not (box / "Stopped.pdf").exists()
    items = [x for x in api.inbox_files()["needs_look"] if x["action"] == "import"]
    assert len(items) == 1 and items[0]["name"] == "Stopped.pdf"
    assert items[0]["where"].endswith("Stopped.pdf.partial") and ".partial" in items[0]["what"]


def test_a_stopped_import_with_nothing_written_is_reported_too(world, api, monkeypatch):
    box = folder(world, "1391", layout.AP_INBOX)
    real_open = type(box).open

    def stop(self, *a, **k):
        if self.name.endswith(".partial"):
            raise KeyboardInterrupt
        return real_open(self, *a, **k)

    monkeypatch.setattr(type(box), "open", stop)
    with pytest.raises(KeyboardInterrupt):
        svc.import_file(world.config, "Never.pdf", b"%PDF none", "1391")
    monkeypatch.undo()
    items = [x for x in api.inbox_files()["needs_look"] if x["action"] == "import"]
    assert [x["name"] for x in items] == ["Never.pdf"] and "not there" in items[0]["what"]


def test_a_finished_or_cleanly_failed_import_is_not_in_needs_a_look(world, api, monkeypatch):
    put(api, "Fine.pdf", b"%PDF fine")
    monkeypatch.setattr(svc, "move_no_overwrite",
                        lambda s, d: (_ for _ in ()).throw(PermissionError("locked")))
    put(api, "Locked.pdf", b"%PDF locked")  # fails; leaves its .partial
    monkeypatch.undo()
    names = [x["name"] for x in api.inbox_files()["needs_look"] if x["action"] == "import"]
    assert names == ["Locked.pdf"]  # Fine.pdf is done


def test_a_real_mode_import_lands_in_the_chosen_companys_inbox(world, api):
    r = put(api, "For 1391.pdf", b"%PDF 1391", company="1391")
    f = pick(api, "For 1391.pdf")
    assert f["id"] == r["id"] and f["company"] == "1391"
