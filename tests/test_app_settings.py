"""Settings: Folders and People (AP_Design.md §5.10). Made-up data only."""

from __future__ import annotations

import os
from datetime import date
from pathlib import Path

import pytest

from ap.app import demo
from ap.app import settings_service as svc
from ap.app.bridge import Api
from ap.rules import load_companies

TODAY = date(2026, 11, 23)


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    w = demo.build(tmp_path_factory.mktemp("settings"), TODAY)
    yield w
    w.store.close()


def make(world, opened=None):
    return Api(demo=True, today=lambda: TODAY, demo_factory=lambda: world,
               startfile=None if opened is None else opened.append)


@pytest.fixture
def fresh(tmp_path):
    w = demo.build(tmp_path, TODAY)
    yield w
    w.store.close()


# -- folders -------------------------------------------------------------------------------------

def test_folders_state_in_the_demo(world):
    res = make(world).settings_folders()
    assert res["root_status"] == "Present" and res["missing"] == 0
    assert [c["company"] for c in res["companies"]] == ["1279", "1280", "1320", "1391"]
    names = [f["name"] for f in res["companies"][0]["folders"]]
    assert names[:3] == ["AP Inbox", "1 To Record", "2 Awaiting Payment"]
    assert names[3].startswith("Vendors' Files")
    assert all(f["status"] == "Present" for c in res["companies"] for f in c["folders"])
    assert "local.toml" in res["note"]
    assert Path(res["root"]) == world.config.sandbox_root


def test_folders_without_paths_leaves_the_machine_out(world):
    res = make(world).settings_folders(False)
    text = str(res)
    assert str(world.root) not in text and res["root"] == world.config.sandbox_root.name


def test_missing_folder_is_shown_and_create_makes_only_it(fresh):
    api = make(fresh)
    victim = fresh.config.sandbox_root / "1320 - Emovis Technologies Quebec" / (
        "Accounts Payable") / "2 Awaiting Payment"
    victim.rename(victim.with_name("moved away"))
    state = api.settings_folders()
    assert state["missing"] == 1
    missing = [f for c in state["companies"] for f in c["folders"] if f["status"] == "Missing"]
    assert [f["name"] for f in missing] == ["2 Awaiting Payment"]
    before = sorted(p for p in fresh.config.sandbox_root.rglob("*"))
    res = api.create_missing_folders()
    assert len(res["made"]) == 1 and victim.is_dir() and res["folders"]["missing"] == 0
    after = sorted(p for p in fresh.config.sandbox_root.rglob("*"))
    assert set(after) - set(before) == {victim}  # nothing else touched
    # logged in the store
    assert [r.key for r in fresh.store.records("settings", "folders_made")] == res["made"]
    assert api.create_missing_folders()["made"] == []  # idempotent, never touches existing


def test_create_never_leaves_the_sandbox_or_makes_the_root(tmp_path):
    root = tmp_path / "does-not-exist"
    from ap.config import Config, Paths, StoreSettings, User

    config = Config(paths=Paths(sandbox_root=root, automation=Path("a"), tracker=Path("t.xlsx")),
                    store=StoreSettings(database=tmp_path / "d" / "AP.sqlite"), user=User(name="P"))
    api = Api(config=config, today=lambda: TODAY)
    res = api.create_missing_folders()
    assert res["error"]["code"] == "refused" and not root.exists()
    assert api.settings_folders()["root_status"] == "Missing"


def test_create_keeps_an_existing_file_where_a_folder_should_be(fresh):
    ap = fresh.config.sandbox_root / "1279 - Emovis Technologies US" / "Accounts Payable"
    (ap / "AP Inbox").rename(ap / "moved away")
    (ap / "AP Inbox").write_text("a file, not a folder")
    res = make(fresh).create_missing_folders()
    assert res["made"] == [] and (ap / "AP Inbox").read_text() == "a file, not a folder"


def test_no_config():
    api = Api()
    for call in (api.settings_folders, api.create_missing_folders, api.show_folder):
        assert call()["error"]["code"] == "no_config"


def test_show_folder_opens_only_a_folder_inside_the_sandbox(world):
    opened: list[str] = []
    api = make(world, opened)
    assert api.show_folder("1391", "inbox")["ok"]
    assert api.show_folder(None, "root")["ok"]
    assert Path(opened[0]).name == "AP Inbox"
    assert Path(opened[0]).is_relative_to(world.config.sandbox_root.resolve())
    assert Path(opened[1]) == world.config.sandbox_root.resolve()
    for company, key in (("1391", "../.."), ("9999", "inbox"), ("1391", None), (5, 5),
                         ("1391", "C:/Windows")):
        assert api.show_folder(company, key)["error"]["code"] == "not_found"
    assert len(opened) == 2


def test_show_folder_missing_and_not_windows(fresh, monkeypatch):
    api = make(fresh)
    path = next(f["path"] for c in svc.folder_plan(fresh.config, load_companies())
                if c["company"] == "1279" for f in c["folders"] if f["key"] == "to_record")
    Path(path).rename(Path(path).with_name("moved away"))
    assert api.show_folder("1279", "to_record")["error"]["code"] == "not_found"
    monkeypatch.delattr(os, "startfile", raising=False)
    world_api = Api(demo=True, today=lambda: TODAY, demo_factory=lambda: fresh)
    res = world_api.show_folder("1279", "inbox")
    assert res["error"]["code"] == "not_available" and "Windows only" in res["error"]["message"]


@pytest.mark.skipif(os.name == "nt", reason="symlinks need rights on Windows")
def test_show_folder_refuses_a_link_leading_out(fresh, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    inbox = fresh.config.sandbox_root / "1280 - Emovis Operations NA (Puerto Rico)" / (
        "Accounts Payable") / "AP Inbox"
    inbox.rename(inbox.with_name("moved away"))
    inbox.symlink_to(outside, target_is_directory=True)
    opened: list[str] = []
    res = make(fresh, opened).show_folder("1280", "inbox")
    assert res["error"]["code"] == "refused" and opened == []


# -- people --------------------------------------------------------------------------------------

def test_demo_directory(world):
    res = make(world).people_list()
    people = res["people"]
    assert 9 <= len(people) <= 12
    assert all(p["email"].endswith("@example.invalid") for p in people)
    assert people[-1]["active"] is False  # inactive last
    assert any(p["manager"] for p in people) and "Finance" in res["departments"]
    recs = world.store.records("settings", "person")
    assert {r.key for r in recs} == {p["name"] for p in people}


def test_add_edit_and_remove_a_person(fresh):
    api = make(fresh)
    n = len(api.people_list()["people"])
    res = api.person_add({"name": "  New  Person ", "email": "new@example.invalid",
                          "manager": "Pat Example", "department": "IT"})
    assert len(res["people"]) == n + 1
    mine = next(p for p in res["people"] if p["name"] == "New Person")
    assert mine["active"] is True and mine["manager"] == "Pat Example"
    res = api.person_update("New Person", {"department": "Finance", "email": ""})
    mine = next(p for p in res["people"] if p["name"] == "New Person")
    assert mine["department"] == "Finance" and mine["email"] is None
    res = api.person_update("New Person", {"active": False})
    assert next(p for p in res["people"] if p["name"] == "New Person")["active"] is False
    res = api.person_update("New Person", {"active": True})  # Undo is another entry
    assert next(p for p in res["people"] if p["name"] == "New Person")["active"] is True
    entries = fresh.store.records("settings", "person", key="New Person", latest_only=False)
    assert [e.note for e in entries] == ["Person added", "Person changed", "Marked inactive",
                                         "Marked active"]
    assert all(e.by == "Pat Example" for e in entries)


@pytest.mark.parametrize("person", [
    {"name": ""}, {"name": "   "}, {}, {"name": "x" * 101}, {"name": None}, {"name": 5},
    {"name": "A", "email": "not-an-email"}, {"name": "A", "email": "a b@c.d"},
    {"name": "A", "email": "a@b"}, {"name": "A", "manager": "Nobody Here"},
    {"name": "A", "active": "yes"}, {"name": "A", "department": 3},
    {"name": "A", "surprise": 1}, {"name": "pat example"}, "text", None,
])
def test_bad_person_changes_nothing(fresh, person):
    api = make(fresh)
    before = fresh.store.records("settings", "person", latest_only=False)
    assert "error" in api.person_add(person)
    assert fresh.store.records("settings", "person", latest_only=False) == before


def test_bad_update_changes_nothing(fresh):
    api = make(fresh)
    before = fresh.store.records("settings", "person", latest_only=False)
    for name, changes in (("Nobody", {"email": "a@b.cd"}), ("Pat Example", {"email": "bad"}),
                          ("Pat Example", {"manager": "Pat Example"}),
                          ("Pat Example", {"manager": "Sam Sample"}),  # Sam reports to Pat: loop
                          ("Pat Example", {"name": "Other"}), ("Pat Example", {"active": 1}),
                          (None, {}), ("Pat Example", "x")):
        assert "error" in api.person_update(name, changes), (name, changes)
    assert fresh.store.records("settings", "person", latest_only=False) == before


def test_manager_is_stored_with_the_directorys_spelling(fresh):
    api = make(fresh)
    api.person_add({"name": "Newbie", "manager": "pat example"})
    mine = next(p for p in api.people_list()["people"] if p["name"] == "Newbie")
    assert mine["manager"] == "Pat Example"
    assert "error" in api.person_update("Pat Example", {"manager": "sam SAMPLE"})  # still a loop


def test_unchanged_update_adds_no_entry(fresh):
    api = make(fresh)
    before = len(fresh.store.records("settings", "person", latest_only=False))
    api.person_update("Pat Example", {"department": "Accounts Payable"})
    assert len(fresh.store.records("settings", "person", latest_only=False)) == before


def test_people_need_a_database():
    api = Api()
    for call in (api.people_list, lambda: api.person_add({"name": "A"}),
                 lambda: api.person_update("A", {})):
        assert call()["error"]["code"] == "no_database"


@pytest.mark.skipif(os.name == "nt", reason="symlinks need rights on Windows")
def test_create_never_writes_through_a_link_inside_the_sandbox(fresh, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    company = fresh.config.sandbox_root / "1320 - Emovis Technologies Quebec"
    company.rename(company.with_name("moved away"))
    company.symlink_to(outside, target_is_directory=True)
    res = make(fresh).create_missing_folders()
    assert res["error"]["code"] == "refused"
    assert list(outside.iterdir()) == []  # nothing was made outside
