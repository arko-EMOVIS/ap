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
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def api_for(real, pick, sample=True):
    api = Api(config=real, today=lambda: TODAY)
    r = api.demo_folder_setup(str(pick), sample)
    assert r["ok"] is True, r
    if sample:
        assert "error" not in r["sample"] and r["sample"]["emails"] == 5, r["sample"]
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
    assert len(before_keys(before)) == 9  # keys use "/" on every system, Windows included
    assert sorted(rep["skipped"]) == sorted(before_keys(before))
    assert rep["loaded"] is False and rep["load_note"] == fs.LOAD_LATER  # not a fresh folder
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


def tree(root: Path) -> dict[str, str]:
    """Every file with its hash and every folder (new empty folders count)."""
    out = {}
    for p in sorted(root.rglob("*")):
        key = str(p.relative_to(root)).replace("\\", "/")
        out[key] = "dir" if p.is_dir() else hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def test_nothing_is_deleted_moved_or_written_outside_the_folder(tmp_path, real, pick, local):
    api, _ = api_for(real, pick, sample=False)
    root = pick.resolve()
    (root / "Inbox" / "my scan.pdf").write_bytes(b"%PDF-1.4 mine")
    (root / "Pending Invoices" / "kept.pdf").write_bytes(b"%PDF-1.4 kept")
    before = tree(tmp_path)
    assert api.demo_folder_fill_sample()["ok"] is True
    after = tree(tmp_path)
    own = "Documents/AP Demo/"
    for k in before:  # nothing deleted, and nothing changed but the demo database
        assert k in after, k
        if after[k] != before[k]:
            assert k.startswith("local/AP/Demo Folders/"), k
    for k in after:
        if k not in before:
            assert (k.startswith(own) or k.startswith("local/AP/Demo Folders/")
                    or k == "local/AP/demo-folders.jsonl"), k
    assert not [k for k in after if k.endswith(".partial")]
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
    assert demo.demo_folder_fill_sample()["error"]["code"] == "not_folder"


def test_refused_in_the_real_sandbox(real):
    inside = real.paths.sandbox_root / "demo"
    inside.mkdir()
    api = Api(config=real, today=lambda: TODAY)
    r = api.demo_folder_setup(str(inside), True)
    assert r["ok"] is True and r["sample"]["error"]["code"] == "refused"
    assert "sandbox" in r["sample"]["error"]["message"]
    out = api.demo_folder_fill_sample()
    assert out["error"]["code"] == "refused"
    assert not (inside.resolve() / "Inbox" / EMAILS[0]).exists()
    assert not (inside.resolve() / "AP App" / "SAP Exports").exists()


# -- partial writes, links, and loading only when safe ---------------------------------------------

def _cfg(pick):
    cfg = workspace.folder_config(pick.resolve(), USER)
    (pick.resolve() / "Inbox").mkdir(exist_ok=True)
    return cfg


def test_a_failed_write_leaves_no_partial_and_no_final(pick, local, monkeypatch):
    cfg = _cfg(pick)
    report = fs.Report()

    def boom(partial, final):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(fs, "_publish", boom)
    path = pick.resolve() / "Inbox" / "a.msg"
    assert fs._new_file(cfg, path, b"data", __import__("datetime").datetime.now(), report) is False
    assert report.failed and "could not write Inbox/a.msg" in report.failed[0]
    assert list((pick.resolve() / "Inbox").iterdir()) == []


def test_a_write_that_fails_halfway_removes_only_its_own_partial(pick, local, monkeypatch):
    cfg = _cfg(pick)
    report = fs.Report()
    real_open = Path.open

    def bad_open(self, mode="r", *a, **k):
        fh = real_open(self, mode, *a, **k)
        if self.name.endswith(".partial"):
            fh.write = lambda data: (_ for _ in ()).throw(OSError(28, "No space left"))
        return fh

    monkeypatch.setattr(Path, "open", bad_open)
    path = pick.resolve() / "Inbox" / "a.msg"
    assert fs._new_file(cfg, path, b"data", __import__("datetime").datetime.now(), report) is False
    monkeypatch.undo()
    assert list((pick.resolve() / "Inbox").iterdir()) == []
    assert "could not write" in report.failed[0]


def test_a_name_that_appears_meanwhile_is_never_overwritten(pick, local, monkeypatch):
    cfg = _cfg(pick)
    report = fs.Report()
    path = pick.resolve() / "Inbox" / "a.msg"
    real_publish = fs._publish

    def late(partial, final):
        final.write_bytes(b"theirs")  # someone saved it between our check and the move
        real_publish(partial, final)

    monkeypatch.setattr(fs, "_publish", late)
    assert fs._new_file(cfg, path, b"ours", __import__("datetime").datetime.now(), report) is False
    assert path.read_bytes() == b"theirs" and report.skipped == ["Inbox/a.msg"]
    assert [p.name for p in (pick.resolve() / "Inbox").iterdir()] == ["a.msg"]


def test_someone_elses_partial_file_is_left_alone(pick, local):
    cfg = _cfg(pick)
    report = fs.Report()
    theirs = pick.resolve() / "Inbox" / "a.msg.partial"
    theirs.write_bytes(b"theirs")
    path = pick.resolve() / "Inbox" / "a.msg"
    assert fs._new_file(cfg, path, b"ours", __import__("datetime").datetime.now(), report) is False
    assert theirs.read_bytes() == b"theirs" and not path.exists() and report.failed


def test_a_failed_date_is_said_but_the_file_is_kept(pick, local, monkeypatch):
    cfg = _cfg(pick)
    report = fs.Report()

    def no(*a, **k):
        raise OSError(1, "Operation not permitted")

    monkeypatch.setattr(fs.os, "utime", no)
    path = pick.resolve() / "Inbox" / "a.msg"
    assert fs._new_file(cfg, path, b"ours", __import__("datetime").datetime.now(), report) is True
    assert path.read_bytes() == b"ours" and report.written == ["Inbox/a.msg"]
    assert "could not set the date" in report.failed[0]


def test_a_report_with_failures_is_partial_and_said(real, pick, monkeypatch):
    api, _ = api_for(real, pick, sample=False)
    real_new = fs._new_file

    def flaky(config, path, data, when, report):
        if "Harbor" in path.name:
            report.failed.append(f"could not write Inbox/{path.name}: disk full")
            return False
        return real_new(config, path, data, when, report)

    monkeypatch.setattr(fs, "_new_file", flaky)
    rep = api.demo_folder_fill_sample()
    assert rep["emails"] == 4 and len(rep["failed"]) == 1
    assert "Could not write Inbox/Sample 4 Harbor" in rep["message"]


def test_a_link_that_leads_outside_the_folder_is_refused(tmp_path, real, pick):
    api, _ = api_for(real, pick, sample=False)
    outside = tmp_path / "Elsewhere"
    outside.mkdir()
    try:
        (pick.resolve() / "AP App").symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks cannot be made here")
    rep = api.demo_folder_fill_sample()
    assert "error" not in rep
    assert rep["emails"] == 5 and rep["exports"] == 0 and len(rep["failed"]) == 4
    assert all("leads outside the demo folder" in f for f in rep["failed"])
    assert list(outside.iterdir()) == []


def test_a_folder_that_already_has_invoices_is_not_loaded(real, pick):
    api, _ = api_for(real, pick, sample=False)
    from decimal import Decimal

    from ap.app.sample import invoice_pdf

    pdf = invoice_pdf(vendor="Made Up Cloud", invoice_no="DF-1001", invoice_date=TODAY,
                      amount=Decimal("1250.00"), bill_to="Sample Company (made up)")
    (pick.resolve() / "Inbox" / "scan.pdf").write_bytes(pdf)
    fid = next(f["id"] for f in api.inbox_files()["files"] if f["kind"] == "pdf")
    added = api.inbox_add(fid, dict(company="1391", vendor_id="100101",
                                    vendor_name="Made Up Cloud", invoice_number="DF-1001",
                                    invoice_date=TODAY.isoformat(), currency="USD", tax="0.00",
                                    amount="1,250.00", coding="po", po_numbers=["4510023311"],
                                    requestor="Pat Example", description="Hosting"))
    assert "error" not in added, added
    rep = api.demo_folder_fill_sample()
    assert rep["emails"] == 5 and rep["exports"] == 4  # the files are still added
    assert rep["loaded"] is False and rep["load_note"] == fs.LOAD_LATER
    assert api.sapdata_state()["last_load"] is None  # nothing was loaded
    assert rep["message"].endswith(fs.LOAD_LATER)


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


def test_a_folder_reached_through_a_link_in_its_path_still_fills_and_skips(tmp_path, real):
    """Like Windows' short temp names (RUNNER~1): the picked path differs from its real one."""
    target = tmp_path / "RealParent"
    target.mkdir()
    link = tmp_path / "SHORT~1"
    try:
        link.symlink_to(target, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks cannot be made here")
    (target / "AP Demo").mkdir()
    api = Api(config=real, today=lambda: TODAY)
    r = api.demo_folder_setup(str(link / "AP Demo"), True)
    assert r["ok"] is True and r["sample"]["emails"] == 5 and "error" not in r["sample"]
    again = api.demo_folder_fill_sample()
    assert again["written"] == [] and len(again["skipped"]) == 9
