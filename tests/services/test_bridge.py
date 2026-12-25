from __future__ import annotations

import base64
import inspect
import json
import os
import shutil
import threading
import tomllib
from pathlib import Path

import pytest

import ap
from ap.app import bridge
from ap.app.bridge import Api
from ap.app.bridge_base import BRIDGE_MARK, Turns, at_work
from ap.model import FileIssue, Snapshot

from .conftest import (
    AWAITING,
    HEADERS,
    KEY,
    NOW,
    TODAY,
    VENDOR_FILES,
    fake_engine,
    save_exports,
    save_tracker,
    tree,
)
from .conftest import ROWS as WORLD
from .test_excel import ROWS, WEB, Book, Door

PUBLIC = {
    "page_missed",
    "app_info", "window_action", "setup_status", "choose_folder", "snapshot", "refresh",
    "set_mark", "clear_mark", "go_to_cell", "open_tracker", "pdf", "open_file", "show_in_folder",
    "open_issue_folder",
    "export_excel", "open_export", "show_export", "export_info", "choose_export_folder",
    "set_demo", "line_rules", "assign_line", "remove_line_rule",
    "reminders", "save_person", "remove_person",
    "set_ticks", "set_reminder_settings", "reminder_message", "open_reminder", "check_sent",
    "open_reminders",
    "mark_sent", "import_reminders", "set_zoom", "activity", "undo_act",
    "stamp_look", "stamp", "look_moves", "move_pdfs", "look_renames", "rename_pdf",
    "stamp_pdfs", "stamp_folders", "assign_reminder",
    "set_recorded", "undo_batch", "match_settings", "change_setting", "choose_settings",
    "accrual", "choose_accrual", "accrual_table",
    "new_invoices", "email_folder", "choose_email_folder", "new_invoice_choices", "open_email",
    "type_new_invoice", "set_not_invoice", "save_new_invoice",
    "update_status", "check_updates", "save_update_key", "remove_update_key", "restart_to_update",
}  # fmt: skip


class Window:
    def __init__(self):
        self.scripts, self.did = [], []

    def evaluate_js(self, script):
        self.scripts.append(script)

    def __getattr__(self, name):
        if name in ("minimize", "maximize", "restore", "destroy"):
            return lambda: self.did.append(name)
        raise AttributeError(name)

    def events(self, name):
        head = f'window.AP && AP.emit("{name}", '
        return [json.loads(s[len(head) : -2]) for s in self.scripts if s.startswith(head)]


def small_world(folder: Path, today) -> Path:
    root = folder / "Finance NA - General" / "1391 - Demo" / "Accounts Payable"
    root.mkdir(parents=True)
    save_tracker(root / "2026 Accounts Payable.xlsx")
    save_exports(root / "SAP Exports" / f"{today.month} {today.day} {today.year}")
    return root


@pytest.fixture
def make_api(home, tmp_path):
    made = []

    def make(**kw) -> Api:
        kw.setdefault("home", home)
        kw.setdefault("local", tmp_path / "local")
        kw.setdefault("engine", fake_engine)
        kw.setdefault("build_world", small_world)
        opened = kw.pop("opened", [])
        kw.setdefault("open_file", opened.append)
        kw.setdefault("show_file", lambda p: opened.append(("folder", p)))
        api = Api(today=lambda: TODAY, now=lambda: NOW, sleep=lambda s: None, **kw)
        made.append(api)
        return api

    yield make
    for api in made:
        api._close()


def refreshed(api: Api) -> dict:
    assert api.refresh() == {"started": True}
    assert api._current().wait(20)
    return api.snapshot()["snapshot"]


def failed(answer) -> str:
    json.dumps(answer)
    assert set(answer) == {"error"} and answer["error"]["message"].endswith((".", "?"))
    return answer["error"]["code"]


def test_the_public_methods_are_the_agreed_ones(make_api):
    api = make_api()
    names = {n for n in dir(api) if not n.startswith("_")}
    assert names == PUBLIC
    for n in names:
        assert getattr(getattr(Api, n), BRIDGE_MARK, False)
        assert callable(getattr(api, n))


JUNK = [None, 0, -1, 1.5, True, "", "x", "../..", "a" * 5000, [], [1], {}, {"a": None}, "\ud800",
        "a|b|GR|\x00"]  # fmt: skip


def test_nothing_raises_whatever_the_page_sends(make_api, home):
    door = Door()
    api = make_api(door=lambda: door, pick_folder=lambda w, s: None)
    refreshed(api)
    before = tree(home)
    for name in sorted(PUBLIC - {"refresh", "set_demo"}):
        method = getattr(api, name)
        count = len(inspect.signature(method).parameters)
        for junk in JUNK:
            for args in ([junk] * max(count, 1), [junk] * (count + 2), []):
                answer = method(*args)
                assert isinstance(answer, dict)
                json.dumps(answer, allow_nan=False)
    assert tree(home) == before


def test_a_first_start(make_api, tmp_path):
    api = make_api(home=tmp_path / "local")
    status = api.setup_status()
    assert status["ready"] is False and status["folder"] is None and status["problems"]
    assert api.snapshot() == {"snapshot": None, "refreshing": False}
    assert failed(api.refresh()) == "no_folder" and failed(api.set_mark(KEY, "done", "")) == (
        "no_folder"
    )


def test_the_whole_way(make_api, root):
    api = make_api()
    window = Window()
    api._attach(window)
    status = api.setup_status()
    assert status["ready"] and status["folder"] == str(root) and status["problems"] == []
    assert status["tracker"].endswith("2026 Accounts Payable.xlsx") and status["results"] is None
    snap = refreshed(api)
    Snapshot.model_validate(snap)
    assert window.events("snapshot")[0]["snapshot"]["run"] == snap["run"]
    assert window.events("progress")[0] == {"step": 1, "steps": 6, "label": "Reading the tracker"}

    mark = api.set_mark(KEY, "wrong", "not mine")["mark"]
    assert mark["status"] == "wrong" and mark["label"].startswith("Halden Fiber 77120")
    assert api.snapshot()["snapshot"]["marks"] == {KEY: mark}
    assert api.clear_mark(KEY) == {"cleared": True}
    assert api.snapshot()["snapshot"]["marks"] == {}

    # the next start: at once, and the folder is remembered
    again = make_api(home=root)
    assert again.snapshot()["snapshot"]["invoices"] == snap["invoices"]


def test_choosing_the_folder(make_api, tmp_path, root, home):
    picks = [None, home, root.parent]
    api = make_api(home=tmp_path / "local", pick_folder=lambda w, s: picks.pop(0))
    assert failed(api.choose_folder()) == "no_window"
    api._window = Window()
    assert api.choose_folder() == {"cancelled": True}
    wrong = api.choose_folder()
    assert not wrong["ready"] and "not the 1391" in wrong["problems"][0]
    assert api.choose_folder()["folder"] == str(root)
    assert make_api(home=tmp_path / "local").setup_status()["folder"] == str(root)


def test_a_missing_folder_is_said_and_never_swapped_for_another(make_api, tmp_path, root, home):
    assert make_api().setup_status()["ready"]
    # OneDrive is off, and another folder that looks right is there
    away = root.parent.parent.parent / "away"
    general = root.parent.parent
    general.rename(away)
    other = home / "Backup" / "Finance NA - General" / "1391 - US, Inc" / "Accounts Payable"
    shutil.copytree(away / "1391 - US, Inc" / "Accounts Payable", other)
    api = make_api()
    status = api.setup_status()
    assert not status["ready"] and status["folder"] == str(root)
    assert "OneDrive" in status["problems"][0] and "choose the folder" in status["problems"][0]
    assert failed(api.set_mark(KEY, "done", "")) and not general.exists()
    settings = json.loads((tmp_path / "local" / "settings.json").read_text(encoding="utf-8"))
    assert settings["folder"] == str(root)
    # Try Again, once OneDrive runs
    away.rename(general)
    assert api.setup_status()["ready"] and refreshed(api)["invoices"]


def test_settings_that_cannot_be_read_do_not_start_a_search(make_api, tmp_path):
    (tmp_path / "local").mkdir()
    (tmp_path / "local" / "settings.json").write_text("{half")
    status = make_api().setup_status()
    assert not status["ready"] and status["folder"] is None and "Choose" in status["problems"][0]


def test_go_to_one_row_of_a_duplicate(make_api, root):
    first = WORLD[0]
    second = [*first[:7], 99.0, *first[8:]]
    save_tracker(root / "2026 Accounts Payable.xlsx", rows=[first, second])

    def engine(inp, progress):
        review = fake_engine(inp, progress)
        review.invoices[1] = review.invoices[1].model_copy(update={"id": "77120|900001|2"})
        return review

    book = Book(full=WEB, rows=[second, first], head=list(HEADERS))  # sorted since
    api = make_api(door=lambda: Door(book), engine=engine)
    snap = refreshed(api)
    assert snap["duplicates"][0]["invoice_ids"] == ["77120|900001", "77120|900001|2"]
    assert api.go_to_cell("77120|900001|2", "GR")["cell"] == "K3"
    assert api.go_to_cell("77120|900001", "GR")["cell"] == "K4"
    # not a duplicate, a person said: gone until another row comes; Undo brings it back
    key = snap["duplicates"][0]["key"]
    assert key == "77120|900001|DUP|2"
    assert "2 times" in api.set_mark(key, "wrong", "")["mark"]["label"]
    assert api.snapshot()["snapshot"]["duplicates"] == []
    api.clear_mark(key)
    assert len(api.snapshot()["snapshot"]["duplicates"]) == 1


def test_a_company_folder_that_is_not_synced(make_api, root):
    shutil.rmtree(root.parent.parent / "1280 - Rico")
    status = make_api().setup_status()
    assert status["ready"] and "1280" in status["problems"][0]


def test_pdfs(make_api, root):
    opened = []
    api = make_api(opened=opened)
    snap = refreshed(api)
    file_id = snap["invoices"][0]["file_id"]
    got = api.pdf(file_id)
    assert got["name"].startswith("Halden") and base64.b64decode(got["data"]).startswith(b"%PDF")
    assert api.open_file(file_id) == {"ok": True} == api.show_in_folder(file_id)
    assert opened[0] == opened[1][1] and opened[0].name == got["name"]
    assert failed(api.pdf(str(root / "2026 Accounts Payable.xlsx"))) == "invalid_input"
    assert failed(api.open_file("p123")) == "not_found"
    assert failed(api.open_issue_folder("nothing")) == "not_found"

    def broken(path):
        raise OSError("no app")

    api._open_file = broken
    assert failed(api.open_file(file_id)) == "open_failed"


def test_go_to_cell(make_api):
    book = Book(full=WEB, rows=ROWS)
    api = make_api(door=lambda: Door(book))
    refreshed(api)
    got = api.go_to_cell("77120|900001", "GR")
    assert got["cell"] == "F3" and got["hidden"] is False and book.selected == ["F3"]
    assert failed(api.go_to_cell("1|1", "GR")) == "not_found"
    api._door = lambda: Door()
    assert failed(api.go_to_cell("77120|900001", "GR")) == "tracker_not_open"
    if os.name != "nt":
        assert failed(make_api().go_to_cell("77120|900001", "GR")) == "not_available"


def test_open_tracker(make_api, root):
    opened = []
    api = make_api(opened=opened)
    assert api.open_tracker() == {"ok": True}
    assert opened == [root / "2026 Accounts Payable.xlsx"]


def test_exporting_again_replaces_the_file(make_api, root):
    opened = []
    api = make_api(opened=opened)
    assert failed(api.export_excel("today", None)) == "no_data"
    assert failed(api.open_export()) == "file_missing"
    refreshed(api)
    folder = root / "AP Matching Data" / "Exports"
    info = api.export_info("today", None)
    assert info["name"] == "Today.xlsx" and info["folder"] == str(folder) and not info["exists"]
    assert info["count"] > 0 and info["noun"].startswith("change") and not info["problem"]
    one, two = api.export_excel("today", None), api.export_excel("today", [KEY])
    assert one["name"] == two["name"] == "Today.xlsx" and two["count"] == 1
    assert [p.name for p in folder.iterdir()] == ["Today.xlsx"]
    info = api.export_info("today", None)
    assert info["exists"] and info["saved_at"] and not info["problem"]
    assert api.open_export() == {"ok": True} and api.show_export() == {"ok": True}
    assert opened == [folder / "Today.xlsx", ("folder", folder / "Today.xlsx")]
    acts = api.activity()["acts"]
    assert acts[0]["kind"] == "export" and acts[0]["undo"] is None
    assert acts[0]["text"] == "Exported 1 change to Today.xlsx"
    assert failed(api.export_excel("today", [])) == "nothing"


def test_the_page_cannot_name_a_folder_of_its_own(make_api, root, tmp_path):
    api = make_api()
    refreshed(api)
    other = tmp_path / "elsewhere"
    other.mkdir()
    for bad in (str(other), str(root), str(root / "SAP Exports"), "..", "/"):
        assert failed(api.export_excel("today", None, "x", bad)) == "not_allowed", bad
    assert list(other.iterdir()) == []


def test_a_chosen_folder_is_remembered(make_api, root, tmp_path):
    other = tmp_path / "elsewhere"
    other.mkdir()
    api = make_api(pick_folder=lambda w, s: other)
    refreshed(api)
    api._window = Window()
    assert api.choose_export_folder(None) == {"folder": str(other)}
    api.export_excel("today", None, "Mine", str(other))
    assert (other / "Mine.xlsx").is_file()
    again = make_api()
    refreshed(again)
    assert again.export_info("today", None)["folder"] == str(other)
    assert again.export_excel("today", None, "Mine", str(other))["name"] == "Mine.xlsx"
    shutil.rmtree(other)  # gone: back to the usual place, and saving there says so
    assert again.export_info("today", None)["folder"].endswith("Exports")
    assert failed(again.export_excel("today", None, "Mine", str(other))) == "no_folder"


def test_the_sap_exports_folder_is_never_chosen(make_api, root):
    api = make_api(pick_folder=lambda w, s: root / "SAP Exports")
    refreshed(api)
    api._window = Window()
    assert failed(api.choose_export_folder(None)) == "not_allowed"


def test_the_demo_never_touches_the_real_folder(make_api, home, tmp_path):
    opened = []
    api = make_api(opened=opened)
    real = refreshed(api)
    before, settings = tree(home), (tmp_path / "local" / "settings.json").read_bytes()
    assert api.set_demo(True) == {"demo": True} and api.app_info()["demo"]
    assert api.snapshot()["snapshot"] is None
    demo = refreshed(api)
    assert demo["run"]["demo"] and not real["run"]["demo"]
    api.set_mark(KEY, "done", "in the demo")
    api.export_excel("invoices", None)
    api.open_tracker()
    assert opened[0].is_relative_to(tmp_path / "local" / "Demo")
    assert failed(api.choose_folder()) == "demo"
    assert tree(home) == before
    assert (tmp_path / "local" / "settings.json").read_bytes() == settings
    assert api.set_demo(False) == {"demo": False}
    assert api.snapshot()["snapshot"]["marks"] == {}
    # the same day: the same world, with its marks
    again = make_api(demo=True, build_world=None)
    assert again.snapshot()["snapshot"]["marks"][KEY]["note"] == "in the demo"


def test_the_demo_starts_without_looking_for_the_real_folder(make_api, home, monkeypatch):
    def never(*a):
        raise AssertionError("looked for the real folder")

    monkeypatch.setattr(bridge.folders, "search", never)
    api = make_api(demo=True)
    assert api.setup_status()["ready"] and refreshed(api)["run"]["demo"]


def test_a_demo_that_cannot_be_built(make_api):
    def broken(folder, today):
        raise RuntimeError("no")

    api = make_api(build_world=broken)
    assert failed(api.set_demo(True)) == "demo_failed" and not api.app_info()["demo"]
    assert api.snapshot()["snapshot"] is None

    api = make_api(build_world=lambda folder, today: folder.parent.parent.parent)
    assert failed(api.set_demo(True)) == "demo_failed"


def test_a_refresh_that_ends_after_the_switch_says_nothing(make_api):
    go, inside = threading.Event(), threading.Event()

    def slow(inp, progress):
        if "Demo" not in inp.tracker:
            inside.set()
            assert go.wait(20)
        return fake_engine(inp, progress)

    api = make_api(engine=slow)
    window = Window()
    api._window = window
    api.refresh()
    assert inside.wait(20)
    real = api._current()
    api.set_demo(True)
    go.set()
    real.wait(20)
    assert window.events("snapshot") == []
    refreshed(api)
    assert [e["snapshot"]["run"]["demo"] for e in window.events("snapshot")] == [True]


def test_the_window(make_api):
    api = make_api()
    assert failed(api.window_action("close")) == "no_window"
    window = Window()
    api._window = window
    assert failed(api.window_action("explode")) == "invalid_input"
    for action in ("minimize", "maximize", "maximize", "restore", "close"):
        assert api.window_action(action)["ok"]
    assert window.did == ["minimize", "maximize", "restore", "restore", "destroy"]


def test_the_top_edge_resizes_unless_it_is_maximized(make_api, monkeypatch):
    held = []
    monkeypatch.setattr("ap.app.nativeframe.resize_from_top", held.append)
    api = make_api()
    api._window = window = Window()
    assert api.window_action("resize")["ok"]
    assert held == [window]
    api.window_action("maximize")
    assert api.window_action("resize")["ok"]
    assert held == [window]


def test_app_info(make_api):
    info = make_api(frameless=False).app_info()
    assert set(info) == {
        "version", "build", "built", "commit", "frameless", "demo", "orion",
        "zoom", "native_zoom", "windows",
    }  # fmt: skip
    project = tomllib.loads((Path(__file__).parents[2] / "pyproject.toml").read_text("utf-8"))
    assert ap.__version__ == project["project"]["version"]
    assert info["frameless"] is False and info["demo"] is False and info["version"]


def test_a_line_is_given_and_taken_back(make_api, root):
    api = make_api()
    assert api.line_rules() == {"rules": []}
    line = {"vendor_id": "900001", "item": "Web", "person": "Dana Whitlock", "po": "4599000001",
            "since": "2026-12-01"}  # fmt: skip
    bad = api.assign_line(line | {"po": "12"})
    assert bad["error"]["code"] == "invalid_input" and "10 digits" in bad["error"]["message"]
    assert "who the line" in api.assign_line(line | {"person": ""})["error"]["message"]
    assert "error" in api.assign_line() and "error" in api.remove_line_rule("x")
    rule = api.assign_line(line)["rule"]
    assert api.line_rules() == {"rules": [rule]}
    assert api.remove_line_rule(rule) == {"removed": True}
    assert api.line_rules() == {"rules": []}


def test_the_text_size_is_kept(make_api):
    api = make_api()
    assert api.app_info()["zoom"] == 100
    assert api.set_zoom(125) == {"zoom": 125, "native": False}
    assert failed(api.set_zoom(300)) == "invalid_input"
    assert make_api().app_info()["zoom"] == 125


def test_a_mark_is_undone_from_the_history(make_api):
    api = make_api()
    refreshed(api)
    act = api.set_mark("77120|900104|GR|YES", "wrong", "no")["act"]
    assert api.activity()["acts"][0]["id"] == act
    assert api.undo_act(act)["act"]["undone"]
    assert "77120|900104|GR|YES" not in api.snapshot()["snapshot"]["marks"]
    assert failed(api.undo_act("nope")) == "invalid_input"


def test_quick_marks_are_saved_in_the_order_they_were_made():
    turns, done = Turns(), []
    threads = [
        threading.Thread(target=turns.run, args=(["page", n], lambda n=n: done.append(n)))
        for n in (2, 1, 0)
    ]
    for t in threads:  # they arrive the wrong way round
        t.start()
        t.join(0.05)
    for t in threads:
        t.join(5)
    assert done == [0, 1, 2]
    assert Turns(patience=0.01).run(["page", 4], lambda: "saved") == "saved"  # 3 never came
    for odd in (None, "x", ["page"], ["page", "1"], [1, 2], ["page", True]):
        assert turns.run(odd, lambda: "saved") == "saved"


def test_a_failed_mark_does_not_hold_up_the_next():
    turns = Turns()
    with pytest.raises(ValueError):
        turns.run(["page", 0], lambda: int("x"))
    assert turns.run(["page", 1], lambda: "saved") == "saved"


def test_closing_knows_what_python_is_doing(tmp_path):
    seen = []
    api = Api(home=tmp_path, local=tmp_path / "local", now=NOW)
    api._current = lambda: seen.append(at_work())
    api.setup_status()
    assert seen and seen[0] == {"setup_status"} and not at_work()


def test_the_folder_a_pdf_belongs_in_is_opened(make_api, root, tmp_path):
    """Pending or Recorded, or the vendor's own folder in Paid. Never one outside the AP folders."""
    opened = []
    api = make_api(opened=opened)
    invoice = refreshed(api)["invoices"][0]
    ws = api._need()
    paid = root / VENDOR_FILES
    own = paid / invoice["vendor"]

    def issue(folder):
        one = FileIssue(key="FILE|1", invoice_id=invoice["id"], kind="move", severity="low",
                        title="Wrong Folder", found="", correct="", what_to_do="",
                        correct_folder=str(folder) if folder else "")  # fmt: skip
        ws._snapshot = ws._snapshot.model_copy(update={"files": [one]})
        return api.open_issue_folder("FILE|1")

    before = tree(root.parent.parent)
    assert issue(root / AWAITING) == {"ok": True} == issue(paid)
    assert opened == [root / AWAITING, paid]
    for bad in ("", tmp_path, root / "Not There", "1391, Awaiting Payment"):
        assert failed(issue(bad)) == "not_found"
    assert tree(root.parent.parent) == before
    own.mkdir()
    assert issue(paid) == {"ok": True} and opened[2:] == [own]
