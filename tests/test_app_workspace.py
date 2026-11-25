"""The demo folder (Decisions 50) and the folder layout: which folders are refused, what is made
(only the missing ones, nothing touched), where its database lives (outside the folder), the
third mode of the Api, and an invoice walked through the four folders end to end with every
move inside the picked folder and nothing overwritten."""

from __future__ import annotations

import hashlib
import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from ap.app import workspace
from ap.app.bridge import Api
from ap.app.layout import (
    FLAT_FOLDERS,
    CompanyLayout,
    FlatLayout,
    MissingFolder,
    layout_of,
)
from ap.app.sample import invoice_pdf
from ap.config import Config, Paths, User
from ap.record import Status

TODAY = date(2026, 11, 23)
USER = "Pat Example"


@pytest.fixture(autouse=True)
def local(tmp_path, monkeypatch):
    """The Windows folders as the environment names them, pointed at folders of their own in
    tmp_path that do NOT hold the test folders (on a Windows runner tmp_path itself is under the
    real AppData, which check_pick rightly refuses). Returns %LOCALAPPDATA%."""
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
    """The person's own config: a sandbox inside a live ``Accounts Payable`` folder."""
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
    """Every file under ``root`` with its sha256."""
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def err(r, code=None):
    assert "error" in r, r
    if code:
        assert r["error"]["code"] == code, r
    return r["error"]["message"]


# -- the layout --------------------------------------------------------------------------------

def test_layout_of_follows_the_config(real, pick):
    assert isinstance(layout_of(real), CompanyLayout)
    flat = layout_of(workspace.folder_config(pick, USER))
    assert isinstance(flat, FlatLayout) and flat.needs_vendor_folder is False
    assert [d.path.name for d in flat.inbox_dirs()] == ["Inbox"]
    assert flat.inbox_dirs()[0].company is None
    assert flat.pending_dir("1391") == pick / "Pending Invoices"
    assert flat.paid_dir("1391", None, TODAY) == pick / "Paid Invoices"
    assert flat.app_dir() == pick / "AP App"
    with pytest.raises(MissingFolder):
        flat.recorded_dir(None)  # never made by the layout
    assert not (pick / "Recorded Invoices").exists()


def test_the_demo_folder_config_keeps_app_files_under_ap_app(pick, local):
    cfg = workspace.folder_config(pick, USER)
    assert cfg.sandbox_root == pick
    for p in (cfg.agent_state_dir, cfg.sap_exports_dir, cfg.backups_dir, cfg.tracker_path,
              cfg.automation_dir / "AP App"):
        assert p.relative_to(pick).parts[0] == "AP App" or p == pick
    assert cfg.automation_dir == pick
    db = cfg.database_path
    assert db.is_relative_to(local) and not db.is_relative_to(pick)


def test_company_layout_is_todays_folders(real):
    lay = CompanyLayout(real)
    assert lay.needs_vendor_folder is True
    keys = [d.key for d in lay.inbox_dirs()]
    assert keys == [d.company for d in lay.inbox_dirs()] and "1391" in keys
    assert all(d.path.name == "AP Inbox" for d in lay.inbox_dirs())
    assert lay.pending_dir("1391").name == "1 To Record"
    month = lay.paid_dir("1391", "Acme", TODAY)
    assert month.parts[-3:] == ("Acme", "2026", "11 2026")
    assert lay.paid_dir("1280", "Acme", TODAY).parts[-2:] == ("2026", "11")
    with pytest.raises(MissingFolder):
        lay.recorded_dir("1391")
    with pytest.raises(MissingFolder):
        lay.paid_dir("1391", None, TODAY)


# -- which folders are refused -----------------------------------------------------------------

def test_a_plain_folder_is_accepted(pick, real, local):
    assert workspace.check_pick(str(pick), real) == pick.resolve()
    assert workspace.check_pick(str(pick), None) == pick.resolve()


@pytest.mark.parametrize("value", [None, "", "relative/folder", "x" * 401, "a\x00b"])
def test_bad_input_is_refused(value, real, local):
    with pytest.raises(workspace.WorkspaceProblem):
        workspace.check_pick(value, real)


def test_drive_root_home_and_missing_are_refused(tmp_path, real, local, monkeypatch):
    with pytest.raises(workspace.WorkspaceProblem, match="whole drive"):
        workspace.check_pick(Path(tmp_path.anchor), real)
    (tmp_path / "Documents").mkdir()
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "Documents"))
    with pytest.raises(workspace.WorkspaceProblem, match="user folder"):
        workspace.check_pick(str(tmp_path / "Documents"), real)
    with pytest.raises(workspace.WorkspaceProblem, match="not there"):
        workspace.check_pick(str(tmp_path / "nope"), real)
    f = tmp_path / "a.txt"
    f.write_text("x")
    with pytest.raises(workspace.WorkspaceProblem, match="not a folder"):
        workspace.check_pick(str(f), real)


def test_system_and_app_data_folders_are_refused(tmp_path, real, local, monkeypatch):
    win = tmp_path / "Windows" / "Temp"
    win.mkdir(parents=True)
    monkeypatch.setenv("SystemRoot", str(tmp_path / "Windows"))
    with pytest.raises(workspace.WorkspaceProblem, match="system"):
        workspace.check_pick(str(win), real)
    inside_local = local / "Stuff"
    inside_local.mkdir()
    with pytest.raises(workspace.WorkspaceProblem, match="system"):
        workspace.check_pick(str(inside_local), real)


def test_live_ap_data_is_refused_but_the_sandbox_is_not(tmp_path, real, local):
    sandbox = real.paths.sandbox_root
    beside = sandbox.parent / "Not Recorded In SAP"
    beside.mkdir()
    other = tmp_path / "Elsewhere" / "Accounts Payable 2025" / "Demo"
    other.mkdir(parents=True)
    company = sandbox.parent.parent  # holds the live Accounts Payable folder
    for folder in (beside, other, sandbox.parent, company, tmp_path / "Live"):
        with pytest.raises(workspace.WorkspaceProblem, match="live AP data"):
            workspace.check_pick(str(folder), real)
    inside = sandbox / "Demo Here"
    inside.mkdir()
    assert workspace.check_pick(str(inside), real) == inside.resolve()
    assert workspace.check_pick(str(sandbox), real) == sandbox.resolve()
    # with no config, any Accounts Payable part is still refused
    with pytest.raises(workspace.WorkspaceProblem, match="live AP data"):
        workspace.check_pick(str(inside), None)


def test_a_link_is_refused(tmp_path, real, local):
    target = tmp_path / "Real"
    target.mkdir()
    link = tmp_path / "Link"
    link.symlink_to(target, target_is_directory=True)
    with pytest.raises(workspace.WorkspaceProblem, match="link"):
        workspace.check_pick(str(link), real)
    live = real.paths.sandbox_root.parent / "Live Folder"
    live.mkdir()
    sneaky = tmp_path / "Documents" / "Sneaky"
    sneaky.parent.mkdir(exist_ok=True)
    sneaky.symlink_to(live, target_is_directory=True)
    inner = tmp_path / "Documents" / "via"
    inner.symlink_to(real.paths.sandbox_root.parent, target_is_directory=True)
    with pytest.raises(workspace.WorkspaceProblem):
        workspace.check_pick(str(inner / "Live Folder"), real)  # resolved: live data


# -- set up and open ---------------------------------------------------------------------------

def test_set_up_makes_only_the_missing_folders_and_touches_nothing(pick, real, local):
    (pick / "Inbox").mkdir()
    (pick / "Inbox" / "keep.pdf").write_bytes(b"%PDF-1.4 mine")
    (pick / "notes.txt").write_text("mine")
    before = snapshot(pick)
    ws, made = workspace.set_up(str(pick), real, USER)
    try:
        assert made == ["Pending Invoices", "Recorded Invoices", "Paid Invoices"]
        assert all((pick / n).is_dir() for n in FLAT_FOLDERS)
        assert snapshot(pick) == before  # no file added, changed or removed
        assert sorted(p.name for p in pick.iterdir()) == sorted(
            [*FLAT_FOLDERS, "notes.txt"])
        db = ws.config.database_path
        assert db.is_file() and db.is_relative_to(local / "AP" / "Demo Folders")
        assert ws.store.list_invoices() == []
        recs = ws.store.records("settings", "folders_made")
        assert {r.key for r in recs} == set(made)
    finally:
        ws.store.close()
    # again: nothing made, the same database opened
    ws2, made2 = workspace.set_up(str(pick), real, USER)
    ws2.store.close()
    assert made2 == [] and ws2.config.database_path == db
    rec = workspace.recent()
    assert len(rec) == 1 and rec[0]["name"] == "AP Demo" and rec[0]["present"] is True
    assert rec[0]["created"] and rec[0]["last_opened"] >= rec[0]["created"]
    lines = (local / "AP" / "demo-folders.jsonl").read_text().splitlines()
    assert [json.loads(x)["event"] for x in lines] == ["created", "opened"]


def test_set_up_refuses_a_link_where_a_folder_would_be(tmp_path, pick, real, local):
    out = tmp_path / "Outside"
    out.mkdir()
    (pick / "Paid Invoices").symlink_to(out, target_is_directory=True)
    with pytest.raises(workspace.WorkspaceProblem):
        workspace.set_up(str(pick), real, USER)
    assert list(out.iterdir()) == []


def test_open_needs_a_folder_set_up_before(pick, real, local):
    with pytest.raises(workspace.WorkspaceProblem) as exc:
        workspace.open_folder(str(pick), real, USER)
    assert exc.value.code == "not_set_up"
    assert list(pick.iterdir()) == []  # nothing made by Open
    ws, _ = workspace.set_up(str(pick), real, USER)
    ws.store.close()
    ws2 = workspace.open_folder(str(pick), real, USER)
    ws2.store.close()
    assert ws2.root == pick.resolve()


# -- the Api's third mode ----------------------------------------------------------------------

class Boom:
    """A real store or config that must never be used while another mode is on."""

    def __getattr__(self, name):
        raise AssertionError(f"the real data was used: {name}")


def test_api_switches_to_the_demo_folder_and_back(pick, real, local):
    api = Api(config=real, store=None, today=lambda: TODAY)
    assert api.app_info()["mode"] == "real" and api.app_info()["folder"] is None
    r = api.demo_folder_setup(str(pick))
    assert r["ok"] is True and r["folder"]["name"] == "AP Demo"
    assert r["made"] == list(FLAT_FOLDERS)
    info = api.app_info()
    assert info["mode"] == "folder" and info["demo"] is False
    assert info["folder"]["path"] == str(pick.resolve())
    assert info["database"]["present"] is True
    assert api._config.paths.layout == "flat" and api._config.user_name == USER
    assert api.invoices()["invoices"] == []
    assert api.demo_folders_recent()["folders"][0]["name"] == "AP Demo"
    assert api.set_demo(False) == {"ok": True, "demo": False}
    assert api.app_info()["mode"] == "real"
    assert api._real_config is real and api._real_store is None
    r = api.demo_folder_open(str(pick))
    assert r["ok"] is True and r["made"] == [] and api.app_info()["mode"] == "folder"


def test_api_refusals_are_sentences(tmp_path, real, local):
    api = Api(config=real, today=lambda: TODAY)
    assert "AP window" in err(api.demo_folder_setup(), "not_available")
    assert "live AP data" in err(api.demo_folder_setup(str(real.paths.sandbox_root.parent)),
                                 "refused")
    err(api.demo_folder_open(str(tmp_path / "Nope")), "not_found")
    err(api.demo_folder_setup(12), "invalid_input")
    assert api.app_info()["mode"] == "real"


class FakeWindow:
    def __init__(self, answer):
        self.answer, self.asked = answer, 0

    def create_file_dialog(self, kind):
        self.asked += 1
        return self.answer


def test_api_uses_the_folder_dialog_and_a_cancel_changes_nothing(pick, real, local,
                                                                 monkeypatch):
    import sys
    import types

    fake = types.SimpleNamespace(FOLDER_DIALOG=20)
    monkeypatch.setitem(sys.modules, "webview", fake)
    api = Api(config=real, today=lambda: TODAY)
    api._attach(FakeWindow(None))
    assert api.demo_folder_setup() == {"ok": False, "cancelled": True}
    assert list(pick.iterdir()) == []
    api._attach(FakeWindow((str(pick),)))
    assert api.demo_folder_setup()["ok"] is True
    assert api._window.asked == 1 and api.app_info()["mode"] == "folder"


# -- an invoice walked through the four folders ------------------------------------------------

FORM = dict(company="1391", vendor_id="100101", vendor_name="Made Up Cloud",
            invoice_number="DF-1001", invoice_date="2026-11-20", currency="USD", tax="0.00",
            amount="$1,250.00", coding="po", po_numbers=["4510023311"],
            requestor="Pat Example", description="Hosting")


def test_an_invoice_walks_pending_ready_recorded_paid_inside_the_folder(tmp_path, pick, real,
                                                                      local):
    outside = tmp_path / "Live"
    live_before = snapshot(outside)
    api = Api(config=real, store=Boom(), today=lambda: TODAY)
    assert api.demo_folder_setup(str(pick))["ok"] is True
    root = pick.resolve()
    pdf = invoice_pdf(vendor="Made Up Cloud", invoice_no="DF-1001", invoice_date=TODAY,
                      amount=Decimal("1250.00"), bill_to="Sample Company (made up)")
    (root / "Inbox" / "scan 1.pdf").write_bytes(pdf)

    files = api.inbox_files()["files"]
    assert [(f["name"], f["company"]) for f in files] == [("scan 1.pdf", None)]
    added = api.inbox_add(files[0]["id"], FORM)
    assert "error" not in added, added
    inv_id = added["invoice_id"]
    pending = root / "Pending Invoices" / added["file_name"]
    assert pending.is_file() and not (root / "Inbox" / "scan 1.pdf").exists()
    assert hashlib.sha256(pending.read_bytes()).hexdigest() == hashlib.sha256(pdf).hexdigest()

    ready = api.set_status_by_hand(inv_id, "Ready to Record", "demo")
    assert ready["invoice"]["status"] == "Ready to Record", ready
    assert ready["done"] == {"status": "Ready to Record", "moved_to": None}  # already there

    rec = api.record_confirm(inv_id, "5500001234", USER, TODAY.isoformat())
    assert "error" not in rec, rec
    recorded = root / "Recorded Invoices" / added["file_name"]
    assert recorded.is_file() and not pending.exists()

    rows = api.payments_list()["invoices"]
    assert rows[0]["folder"]["state"] == "ready"
    paid = api.payments_pay([inv_id], TODAY.isoformat(), USER, "1500004321")
    assert paid["results"][0]["ok"] is True, paid
    final = root / "Paid Invoices" / added["file_name"]
    assert final.is_file() and not recorded.exists()
    inv = api._store.get_invoice(inv_id)
    assert inv.status == Status.PAID
    assert inv.documents[0].path == f"Paid Invoices/{added['file_name']}"

    # nothing outside the picked folder but AP's own data folder; nothing overwritten
    assert snapshot(outside) == live_before
    top = sorted(p.name for p in root.iterdir())
    assert top == sorted([*FLAT_FOLDERS, "AP App"])
    every_pdf = [p for p in root.rglob("*.pdf") if "AP App" not in p.parts]
    assert every_pdf == [final]
    originals = list((root / "AP App" / "Originals").glob("*.pdf"))
    assert hashlib.sha256(pdf).hexdigest() in {p.stem for p in originals}

    # Undo puts it back in Recorded Invoices (the payment stamp stays, so recording itself is
    # then no longer undone by AP alone, as in the company folders)
    assert api.payments_undo(inv_id).get("undone") is True
    assert recorded.is_file() and not final.exists()


def test_paid_by_hand_moves_to_paid_invoices_and_undo_brings_it_back(pick, real, local):
    api = Api(config=real, today=lambda: TODAY)
    api.demo_folder_setup(str(pick))
    root = pick.resolve()
    pdf = invoice_pdf(vendor="Made Up Cloud", invoice_no="DF-1001", invoice_date=TODAY,
                      amount=Decimal("1250.00"), bill_to="Sample Company (made up)")
    (root / "Inbox" / "a.pdf").write_bytes(pdf)
    added = api.inbox_add(api.inbox_files()["files"][0]["id"], FORM)
    inv_id = added["invoice_id"]
    r = api.set_status_by_hand(inv_id, "Paid", "paid outside AP")
    assert r["done"] == {"status": "Paid", "moved_to": "Paid Invoices"}
    assert (root / "Paid Invoices" / added["file_name"]).is_file()
    h = r["history"]
    status = [x for x in h if x["action"] == "status"][-1]
    assert status["note"] == "Set by hand: paid outside AP" and status["by"] == USER
    assert status["old"] == "Pending" and status["new"] == "Paid"
    u = api.undo_status_by_hand(inv_id)
    assert u["invoice"]["status"] == "Pending" and u["done"]["moved_to"] == "Pending Invoices"
    assert (root / "Pending Invoices" / added["file_name"]).is_file()
    assert not (root / "Paid Invoices" / added["file_name"]).exists()
    err(api.undo_status_by_hand(inv_id), "nothing_to_undo")


# -- the real shape of the live folders (review of d1-workspace) -------------------------------

LIBRARY = "Finance NA - General"
C1391, C1279 = "1391 - Emovis US, Inc", "1279 - Emovis Technologies US"


@pytest.fixture
def arko(tmp_path):
    """Arko's real layout: the sandbox deep inside the 1391 company folder of the library."""
    lib = tmp_path / "Users" / "Arko" / "Emovis Operations Ireland" / LIBRARY
    sandbox = lib / C1391 / "Accounts Payable" / "Claude Automation" / "AP Folders"
    (sandbox / C1391 / "Accounts Payable").mkdir(parents=True)  # the sandbox mirrors it
    (lib / C1279 / "Accounts Payable").mkdir(parents=True)
    (lib / "Other Team").mkdir()
    cfg = Config(paths=Paths(sandbox_root=sandbox, automation=Path("Automation"),
                             tracker=Path("t.xlsx")), user=User(name=USER))
    return cfg, lib, sandbox


@pytest.mark.parametrize("where", [
    lambda lib: lib / C1279,                       # a sibling company folder
    lambda lib: lib / "Other Team",                 # another team's folder in the library
    lambda lib: lib,                                # the library root itself
    lambda lib: lib.parent,                         # a folder that holds the library
])
def test_live_company_folders_and_the_library_are_refused(arko, local, where):
    cfg, lib, _ = arko
    folder = where(lib)
    folder.mkdir(parents=True, exist_ok=True)
    for real in (cfg, None):
        with pytest.raises(workspace.WorkspaceProblem, match="live AP data"):
            workspace.check_pick(str(folder), real)
        with pytest.raises(workspace.WorkspaceProblem):
            workspace.set_up(str(folder), real, USER)
    assert not any((folder / n).exists() for n in FLAT_FOLDERS)


def test_a_onedrive_shortcut_to_the_library_is_refused(tmp_path, arko, local):
    cfg, _, _ = arko
    short = tmp_path / "Users" / "Arko" / "OneDrive - Emovis" / LIBRARY / C1391 / "Demo"
    short.mkdir(parents=True)
    other = tmp_path / "Users" / "Arko" / "OneDrive - Emovis" / "Shared" / "1279 - Emovis Tech"
    other.mkdir(parents=True)
    for real in (cfg, None):
        for folder in (short, short.parent, other):
            with pytest.raises(workspace.WorkspaceProblem, match="live AP data"):
                workspace.check_pick(str(folder), real)


def test_a_folder_holding_live_folders_is_refused(tmp_path, arko, local):
    cfg, _, _ = arko
    holds_ap = tmp_path / "Docs" / "Copy"
    (holds_ap / "accounts payable").mkdir(parents=True)
    holds_company = tmp_path / "Docs" / "Copy2"
    (holds_company / C1279).mkdir(parents=True)
    for real in (cfg, None):
        for folder in (holds_ap, holds_company):
            with pytest.raises(workspace.WorkspaceProblem, match="live AP data"):
                workspace.check_pick(str(folder), real)


def test_a_plain_documents_folder_and_the_sandbox_are_fine(tmp_path, arko, local):
    cfg, _, sandbox = arko
    docs = tmp_path / "Users" / "x" / "Documents" / "AP Demo"
    docs.mkdir(parents=True)
    assert workspace.check_pick(str(docs), cfg) == docs.resolve()
    assert workspace.check_pick(str(docs), None) == docs.resolve()
    inside = sandbox / "Demo Here"
    inside.mkdir()
    assert workspace.check_pick(str(inside), cfg) == inside.resolve()
    with pytest.raises(workspace.WorkspaceProblem):  # without the config, the names still count
        workspace.check_pick(str(inside), None)


def test_open_refuses_a_link_among_the_four_folders(tmp_path, pick, real, local):
    ws, _ = workspace.set_up(str(pick), real, USER)
    ws.store.close()
    out = tmp_path / "Outside"
    out.mkdir()
    (pick / "Paid Invoices").rename(tmp_path / "moved away")
    (pick / "Paid Invoices").symlink_to(out, target_is_directory=True)
    with pytest.raises(workspace.WorkspaceProblem, match="link"):
        workspace.open_folder(str(pick), real, USER)


def test_pay_says_so_when_the_paid_folder_is_missing(pick, real, local):
    api = Api(config=real, today=lambda: TODAY)
    api.demo_folder_setup(str(pick))
    root = pick.resolve()
    pdf = invoice_pdf(vendor="Made Up Cloud", invoice_no="DF-1001", invoice_date=TODAY,
                      amount=Decimal("1250.00"), bill_to="Sample Company (made up)")
    (root / "Inbox" / "a.pdf").write_bytes(pdf)
    added = api.inbox_add(api.inbox_files()["files"][0]["id"], FORM)
    inv_id = added["invoice_id"]
    api.set_status_by_hand(inv_id, "Ready to Record")
    assert "error" not in api.record_confirm(inv_id, "5500001234", USER, TODAY.isoformat())
    (root / "Paid Invoices").rename(root.parent / "paid elsewhere")
    r = api.payments_pay([inv_id], TODAY.isoformat(), USER, "1500004321")
    res = r["results"][0]
    assert res["ok"] is False and res["code"] == "no_folder" and "Paid Invoices" in res["message"]


def test_folders_under_the_environments_appdata_are_still_refused(tmp_path, real, local,
                                                                 monkeypatch):
    home = tmp_path / "home"
    for folder in (home / "AppData" / "Roaming" / "Demo", home / "AppData" / "Other" / "Demo"):
        folder.mkdir(parents=True)
        with pytest.raises(workspace.WorkspaceProblem, match="system"):
            workspace.check_pick(str(folder), real)
    # a folder merely NAMED AppData somewhere else is not refused for its name
    elsewhere = tmp_path / "Projects" / "AppData Tools" / "Demo"
    elsewhere.mkdir(parents=True)
    assert workspace.check_pick(str(elsewhere), real) == elsewhere.resolve()
    # Windows' way when USERPROFILE is not set: HOMEDRIVE + HOMEPATH
    monkeypatch.delenv("USERPROFILE")
    monkeypatch.setenv("HOMEDRIVE", "")
    monkeypatch.setenv("HOMEPATH", "")
    monkeypatch.setenv("HOME", str(home))
    with pytest.raises(workspace.WorkspaceProblem, match="system"):
        workspace.check_pick(str(home / "AppData" / "Other" / "Demo"), real)
