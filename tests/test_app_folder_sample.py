"""Fill With Sample Data (``ap.app.demo.folder_sample``): five made-up emails and today's made-up
SAP exports written into a demo folder, the exports loaded so Match works at once; only new
files, a second run skips everything, nothing outside the folder, refused outside a demo folder.
Everything under tmp_path."""

from __future__ import annotations

import hashlib
from datetime import date
from pathlib import Path

import pytest

from ap.app import workspace
from ap.app.bridge import Api
from ap.app.demo import folder_sample as fs
from ap.config import Config, Paths, User
from ap.record import FlagCode, Status

TODAY = date(2026, 11, 23)
USER = "Pat Example"


@pytest.fixture(autouse=True)
def local(tmp_path, monkeypatch):
    base = tmp_path / "local"
    base.mkdir()
    home = tmp_path / "home"
    (home / "AppData").mkdir(parents=True)
    monkeypatch.setenv("LOCALAPPDATA", str(base))
    monkeypatch.setenv("APPDATA", str(home / "AppData" / "Roaming"))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("HOME", str(home))
    for k in ("SystemRoot", "WINDIR", "ProgramFiles", "ProgramFiles(x86)", "ProgramW6432",
              "ProgramData", "HOMEDRIVE", "HOMEPATH"):
        monkeypatch.delenv(k, raising=False)
    return base


@pytest.fixture
def real(tmp_path):
    sandbox = tmp_path / "Live" / "1391 Company" / "Accounts Payable" / "AP Sandbox"
    sandbox.mkdir(parents=True)
    return Config(paths=Paths(sandbox_root=sandbox, automation=Path("Automation"),
                              tracker=Path("t.xlsx")), user=User(name=USER))


@pytest.fixture
def pick(tmp_path):
    p = tmp_path / "Documents" / "AP Demo"
    p.mkdir(parents=True)
    return p


def snapshot(root: Path) -> dict[str, str]:
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def api_for(real, pick, sample=True):
    api = Api(config=real, today=lambda: TODAY)
    r = api.demo_folder_setup(str(pick), sample)
    assert r["ok"] is True, r
    return api, r


def eid(name):
    from ap.app.inbox_service import file_id
    from ap.app.layout import FLAT_INBOX_KEY

    return file_id(FLAT_INBOX_KEY, name)


def inbox_emails(api):
    return {f["name"]: f for f in api.inbox_files()["files"] if f["kind"] == "email"}


EMAILS = ["Sample 1 Lakeside Hosting invoice.msg",
          "Sample 2 Brightside Cleaning two invoices.msg",
          "Sample 3 Northwind Freight invoice and statement.msg",
          "Sample 4 Harbor Office Supply invoice.msg",
          "Sample 5 Pinewood Printing question.msg"]


def form(inv, **kw):
    base = dict(company="1391", vendor_id=inv.vendor.id, vendor_name=inv.vendor.name,
                invoice_number=inv.number,
                invoice_date=(date.fromordinal(TODAY.toordinal() - inv.days_before)).isoformat(),
                currency="USD", tax="0.00", amount=f"{inv.amount:,.2f}", coding="po",
                po_numbers=[inv.po], requestor="Sam Sample", description=inv.what)
    base.update(kw)
    return base


def add_invoice(api, email, index, inv):
    assert "error" not in api.inbox_email_flag(eid(email), index, "invoice")
    r = api.inbox_email_add(eid(email), index, form(inv))
    assert "error" not in r, r
    return r["invoice_id"]


def picks_for(api, invoice_id, po):
    m = api.sapdata_match_candidates(invoice_id)
    assert "error" not in m, m
    block = next(b for b in m["pos"] if b["po"] == po)
    return {"lines": [{"po": po, "item": ln["item"]} for ln in block["lines"]],
            "receipts": [{"po": po, "ref": r["ref"]} for r in block["receipts"]
                         if r["movement_type"] == "101"]}


# -- what is written -------------------------------------------------------------------------

def test_setup_with_sample_writes_five_emails_and_four_exports(real, pick):
    api, r = api_for(real, pick)
    root = pick.resolve()
    rep = r["sample"]
    assert rep["emails"] == 5 and rep["exports"] == 4 and rep["skipped"] == []
    assert rep["loaded"] is True and rep["load_note"] is None
    assert rep["message"] == "Added 5 sample emails and today's sample SAP exports."
    assert sorted(p.name for p in (root / "Inbox").iterdir()) == sorted(EMAILS)
    exports = sorted(p.name for p in (root / "AP App" / "SAP Exports").iterdir())
    assert exports == ["Material Documents 11-23-2026.xlsx",
                       "Minor Purchasing 11-23-2026.xlsx",
                       "Purchase Order list 11-23-2026.xlsx",
                       "Requisition to Procurement 11-23-2026.xlsx"]
    assert sorted(rep["written"]) == sorted(
        [f"Inbox/{n}" for n in EMAILS] + [f"AP App/SAP Exports/{n}" for n in exports])
    state = api.sapdata_state()  # the exports are today's and were loaded
    assert state["folder"]["today"] is True and state["last_load"]["as_of"] == TODAY.isoformat()
    assert all(f["state"] == "Loaded" for f in state["folder"]["files"] if f["required"])
    assert api.invoices()["invoices"] == []  # no invoice is made by the fill


def test_setup_without_sample_stays_empty(real, pick):
    api, r = api_for(real, pick, sample=False)
    assert "sample" not in r
    assert list((pick.resolve() / "Inbox").iterdir()) == []
    api2 = Api(config=real, today=lambda: TODAY)
    assert api2.demo_folder_setup(str(pick), "yes")["error"]["code"] == "invalid_input"


def test_the_inbox_lists_the_five_emails_with_their_attachments(real, pick):
    api, _ = api_for(real, pick)
    found = inbox_emails(api)
    assert sorted(found) == sorted(EMAILS)
    assert [found[n]["attachments"] for n in EMAILS] == [1, 2, 3, 1, 0]
    assert all(f["subject"].startswith("Sample:") for f in found.values())
    for name in EMAILS:  # invented addresses only
        assert ".example" in api.inbox_email(eid(name))["from"]
    one = api.inbox_email(eid(EMAILS[0]))
    assert one["body"]["kind"] == "html" and one["attachments"][0]["name"].endswith(".pdf")
    three = api.inbox_email(eid(EMAILS[2]))
    assert [a["name"] for a in three["attachments"]] == [
        "Invoice NF-7781.pdf", "Statement of Account.pdf", "Statement.xlsx"]
    sheet = api.inbox_attachment(eid(EMAILS[2]), 2)
    assert sheet["kind"] == "sheet" and any("NF-7781" in str(c) for row in sheet["rows"]
                                            for c in row)
    five = api.inbox_email(eid(EMAILS[4]))
    assert five["attachments"] == [] and "Could you tell me" in five["body"]["doc"]


def test_every_pdf_says_made_up_sample_and_the_form_is_suggested(real, pick):
    api, _ = api_for(real, pick)
    from ap.app import email_service as mail

    for name, index, inv in ((EMAILS[0], 0, fs.A), (EMAILS[1], 0, fs.B1),
                             (EMAILS[1], 1, fs.B2), (EMAILS[2], 0, fs.C),
                             (EMAILS[3], 0, fs.D)):
        s = api.inbox_attachment_suggest(eid(name), index)
        assert s["vendor"]["name"] == inv.vendor.name and s["vendor"]["id"] == inv.vendor.id, s
        assert s["invoice_number"]["value"] == inv.number
        assert s["amount"]["value"] == f"{inv.amount:.2f}"
        assert [p["value"] for p in s["po_numbers"]] == [inv.po]
        assert s["invoice_date"]["value"] == form(inv)["invoice_date"]
        _, att = mail.attachment_of(api._config, eid(name), index)
        assert fs.MARK.encode() in att.data or fs.MARK in _text(att.data)
    _, statement = mail.attachment_of(api._config, eid(EMAILS[2]), 1)
    assert fs.MARK in _text(statement.data)


def _text(data: bytes) -> str:
    import pymupdf

    with pymupdf.open(stream=data, filetype="pdf") as doc:
        return "\n".join(p.get_text() for p in doc)


# -- never overwrites ----------------------------------------------------------------------------

def test_a_second_fill_skips_everything_and_changes_nothing(real, pick):
    api, _ = api_for(real, pick)
    root = pick.resolve()
    before = snapshot(root)
    rep = api.demo_folder_fill_sample()
    assert rep["ok"] is True and rep["written"] == [] and rep["emails"] == 0
    assert rep["exports"] == 0 and len(rep["skipped"]) == 9
    assert sorted(rep["skipped"]) == sorted(before_keys(before))
    assert rep["loaded"] is True and rep["load_note"] == "Today's exports were already loaded."
    assert rep["message"].startswith("The sample data is already in this folder")
    assert snapshot(root) == before
    assert len(api._store.records("sapdata", "vendor")) == 5  # not added twice


def before_keys(before):
    return [k for k in before if k.startswith(("Inbox/", "AP App/SAP Exports/"))]


def test_a_name_that_is_there_is_skipped_and_the_rest_written(real, pick):
    api, _ = api_for(real, pick, sample=False)
    root = pick.resolve()
    mine = root / "Inbox" / EMAILS[2]
    mine.write_bytes(b"my own file")
    rep = api.demo_folder_fill_sample()
    assert rep["emails"] == 4 and rep["skipped"] == [f"Inbox/{EMAILS[2]}"]
    assert mine.read_bytes() == b"my own file"
    assert "1 file was already there and left alone" in rep["message"]


def test_nothing_is_deleted_moved_or_written_outside_the_folder(tmp_path, real, pick, local):
    live_before = snapshot(tmp_path / "Live")
    api, _ = api_for(real, pick, sample=False)
    root = pick.resolve()
    (root / "Inbox" / "my scan.pdf").write_bytes(b"%PDF-1.4 mine")
    (root / "Pending Invoices" / "kept.pdf").write_bytes(b"%PDF-1.4 kept")
    tree_before = snapshot(tmp_path)
    assert api.demo_folder_fill_sample()["ok"] is True
    tree_after = snapshot(tmp_path)
    added = {k for k in tree_after if k not in tree_before}
    changed = {k for k in tree_before if tree_after.get(k) != tree_before[k]}
    # every new file is under the demo folder (or the database, which is binary and may change)
    for k in added:
        assert (k.startswith(f"Documents{'/' if '/' in k else chr(92)}AP Demo")
                or k.startswith("local")), k
    for k in changed:
        assert k.startswith("local"), k  # only the demo database
    assert snapshot(tmp_path / "Live") == live_before
    assert (root / "Inbox" / "my scan.pdf").read_bytes() == b"%PDF-1.4 mine"
    assert (root / "Pending Invoices" / "kept.pdf").read_bytes() == b"%PDF-1.4 kept"
    assert sorted(p.name for p in root.iterdir()) == sorted(
        ["Inbox", "Pending Invoices", "Recorded Invoices", "Paid Invoices", "AP App"])


def test_refused_outside_a_demo_folder(real, tmp_path):
    api = Api(config=real, today=lambda: TODAY)
    out = api.demo_folder_fill_sample()
    assert out["error"]["code"] == "not_folder" and out["error"]["message"].endswith(".")
    assert not (real.paths.sandbox_root / "Inbox").exists()
    demo = Api(demo=True, today=lambda: TODAY, demo_factory=lambda: (_ for _ in ()).throw(
        AssertionError("no demo world")))
    assert demo.demo_folder_fill_sample()["error"]["code"] in ("not_folder", "failed")


def test_fill_refuses_a_root_that_is_not_the_configs(pick, tmp_path, local):
    cfg = workspace.folder_config(pick.resolve(), USER)
    with pytest.raises(ValueError):
        fs.fill(tmp_path / "elsewhere", cfg, TODAY)


def test_fill_without_a_store_writes_files_only(pick, local):
    cfg = workspace.folder_config(pick.resolve(), USER)
    rep = fs.fill(pick.resolve(), cfg, TODAY)
    assert rep.emails == 5 and rep.exports == 4 and rep.loaded is False
    assert "no database" in rep.message


# -- the story: Match works at once ---------------------------------------------------------------

def test_email_a_picked_with_its_po_and_gr_is_ready_to_record(real, pick):
    api, _ = api_for(real, pick)
    inv_id = add_invoice(api, EMAILS[0], 0, fs.A)
    assert api._store.get_invoice(inv_id).status == Status.PENDING
    picks = picks_for(api, inv_id, fs.A.po)
    assert picks["receipts"], "the PO has a goods receipt to tick"
    out = api.sapdata_match_pick(inv_id, picks)
    assert "error" not in out, out
    assert out["result"]["ready"] is True and out["result"]["status"] == "Ready to Record"
    assert api._store.get_invoice(inv_id).status == Status.READY


def test_email_b_two_invoices_are_both_ready(real, pick):
    api, _ = api_for(real, pick)
    ids = [add_invoice(api, EMAILS[1], 0, fs.B1), add_invoice(api, EMAILS[1], 1, fs.B2)]
    for inv_id, inv in zip(ids, (fs.B1, fs.B2), strict=True):
        assert api.sapdata_match_pick(inv_id, picks_for(api, inv_id, inv.po))["result"]["ready"]
    assert {api._store.get_invoice(i).status for i in ids} == {Status.READY}


def test_email_c_invoice_statement_and_sheet(real, pick):
    api, _ = api_for(real, pick)
    inv_id = add_invoice(api, EMAILS[2], 0, fs.C)
    assert api.inbox_email_flag(eid(EMAILS[2]), 1, "statement")["flag"] == "statement"
    done = api.inbox_email_flag(eid(EMAILS[2]), 2, "other")
    assert done["done"], done  # the last attachment handled: the email moves to Done
    assert (pick.resolve() / "Inbox" / "Done" / EMAILS[2]).is_file()
    assert api.sapdata_match_pick(inv_id, picks_for(api, inv_id, fs.C.po))["result"]["ready"]


def test_email_d_without_a_gr_stays_pending_with_no_gr(real, pick):
    api, _ = api_for(real, pick)
    inv_id = add_invoice(api, EMAILS[3], 0, fs.D)
    out = api.sapdata_match_pick(inv_id, {"lines": [{"po": fs.D.po, "item": "10"}],
                                          "receipts": []})
    assert "error" not in out, out
    assert out["result"]["ready"] is False and out["result"]["status"] == "Pending"
    inv = api._store.get_invoice(inv_id)
    assert inv.status == Status.PENDING
    assert FlagCode.NO_GR in {f.code for f in inv.flags}


def test_email_e_has_no_attachment_and_can_be_marked_done(real, pick):
    api, _ = api_for(real, pick)
    out = api.inbox_email_done(eid(EMAILS[4]))
    assert "error" not in out and out["token"], out
    assert (pick.resolve() / "Inbox" / "Done" / EMAILS[4]).is_file()
    assert not (pick.resolve() / "Inbox" / EMAILS[4]).exists()
