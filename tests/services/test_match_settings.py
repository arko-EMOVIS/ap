"""``ap-settings.json``: made from ap-setup.json, kept safe, and changed one item at a time."""

from __future__ import annotations

import json
import shutil
from datetime import date

import pytest

import ap.engine
from ap import claude_run
from ap.app.bridge import Api
from ap.demo import build_world
from ap.engine.util import tolerance
from ap.errors import APError, FileBusy, NotSaved
from ap.folders import Folders
from ap.io.safe import WriteArea
from ap.match_settings import SettingsStore, other_settings
from ap.model import Act, EngineInput, Mark, Setup

from .conftest import KEY, NOW

PO, PR = "4599990033", "2099990044"
OWNER = {"owner": "Dana Whitlock", "po": PO, "coding": "", "accounts": ["media-prod"]}
SETUP = {
    "version": 1,
    "closed_wbs": ["1320-900001"],
    "current_wbs": ["1320-900002"],
    "cloud_vendor_ids": ["900107"],
    "cloud_groups": [
        {"key": "A", "owner": "Priya Nair", "po": "4599990011", "coding": "6 / 1",
         "accounts": ["a1", "a2"]},
        {"key": "B", "owner": "Marcus Hale", "po": "4599990022", "accounts": ["b1"]},
    ],
    "vendor_folders": {"1391": {"Halden Fiber": "Halden Fiber Co"}},
    "tax_gl": {"GST": 44990001},
}  # fmt: skip


@pytest.fixture
def folder(root):
    data = root / "AP Matching Data"
    data.mkdir()
    (data / "ap-setup.json").write_text(json.dumps(SETUP), encoding="utf-8")
    return data


@pytest.fixture
def make(root, folder, tmp_path):
    def quiet(s):
        pass

    def store() -> SettingsStore:
        area = WriteArea(tmp_path / "cache", folder, sleep=quiet)
        return SettingsStore(
            area, folder, tmp_path / "cache" / "backups", now=lambda: NOW,
            setup=lambda: claude_run.load_setup(Folders(root), quiet),
        )  # fmt: skip

    return store


@pytest.fixture
def store(make):
    out = make()
    out.prepare()
    return out


def raw(folder):
    return json.loads((folder / "ap-settings.json").read_text(encoding="utf-8"))


def write(folder, text):
    """As a newer AP on another computer writes it."""
    text["revision"] += 1
    (folder / "ap-settings.json").write_text(json.dumps(text))


def old_way(folder):
    return Setup.model_validate_json((folder / "ap-setup.json").read_text(encoding="utf-8"))


# -- the first start -------------------------------------------------------------------------------
def test_the_first_start_makes_it_from_the_setup(store, folder):
    before = (folder / "ap-setup.json").read_bytes()
    made = raw(folder)
    assert made["version"] == 1
    assert store.load() == old_way(folder) == Setup.model_validate(made["settings"])
    assert (made["settings"]["tolerance_percent"], made["settings"]["tolerance_cap"]) == (0.5, 25)
    assert (made["settings"]["po_age_days"], made["settings"]["notes"]) == (180, [])
    assert made["settings"]["tax_gl"] == {"GST": "44990001"}
    assert (folder / "ap-setup.json").read_bytes() == before
    assert store.warnings == []
    # it is made once
    at = (folder / "ap-settings.json").stat().st_mtime_ns
    store.prepare()
    assert (folder / "ap-settings.json").stat().st_mtime_ns == at


@pytest.mark.parametrize("content", [None, "{half", '{"closed_wbs": 5}'])
def test_without_a_setup_no_file_is_made(make, folder, content):
    (folder / "ap-setup.json").unlink()
    if content:
        (folder / "ap-setup.json").write_text(content)
    store = make()
    store.prepare()
    assert not (folder / "ap-settings.json").exists()
    assert store.load() == Setup() and "ap-setup.json" in store.warnings[0]
    with pytest.raises(NotSaved, match="ap-setup.json"):
        store.change("number", "tolerance_percent", "1")
    assert not (folder / "ap-settings.json").exists()


def test_the_same_answers_on_the_made_up_company(tmp_path):
    """The whole result of the engine, with ap-setup.json read as before and with the new file."""
    today = date(2026, 12, 22)
    home = build_world(tmp_path / "world", today)
    data = home / "AP Matching Data"
    folders = Folders(home)
    store = SettingsStore(
        WriteArea(tmp_path / "cache", data), data, tmp_path / "cache" / "backups",
        setup=lambda: claude_run.load_setup(folders, lambda s: None),
    )  # fmt: skip
    results = json.loads((data / "ap-results.json").read_text(encoding="utf-8"))
    marks = json.loads((data / "ap-marks.json").read_text(encoding="utf-8"))["marks"]

    def review(setup, offered):
        return ap.engine.review(EngineInput(
            tracker=str(folders.tracker(today)), exports=str(home / "SAP Exports"), today=today,
            state=results["state"], claude_suggestions=offered, setup=setup,
            marks={k: Mark.model_validate(v) for k, v in marks.items()},
        ))  # fmt: skip

    store.prepare()
    assert (data / "ap-settings.json").is_file()
    new = store.load()
    for offered in (results["suggestions"], None):
        before = review(old_way(data), offered)
        assert before.changes and before.shared and before.pos
        assert review(new, offered).model_dump() == before.model_dump()
    # and the settings do reach the engine
    assert not any(s.unassigned for s in before.shared)
    gone = new.cloud_groups[1]
    store.change("owner", gone.key, None)
    changed = review(store.load(), None)
    assert {x.item for s in changed.shared for x in s.unassigned} >= set(gone.accounts)


# -- a broken, missing or newer file ---------------------------------------------------------------
def spoil(good, **more):
    """The file with some fields changed; None takes one out."""
    settings = {**good["settings"], **more}
    return json.dumps(
        {**good, "settings": {k: v for k, v in settings.items() if v is not None}}
    )


OWNER_CUT = {"key": "A", "owner": "Priya Nair", "po": "4599990011", "accounts": ["a1"]}
BROKEN = [
    lambda good: "{half",
    lambda good: "[]",
    lambda good: json.dumps({"version": 1, "settings": {}}),
    lambda good: json.dumps({"settings": good["settings"]}),
    lambda good: json.dumps({**good, "version": "2"}),
    lambda good: spoil(good, po_age_days=5),
    lambda good: spoil(good, po_age_days=True),
    lambda good: spoil(good, tolerance_percent=float("nan")),
    lambda good: spoil(good, tolerance_percent=True),
    lambda good: spoil(good, tolerance_percent="0.4"),
    lambda good: spoil(good, tolerance_percent=None),
    lambda good: spoil(good, tolerance_percent=None, tolerence_percent=0.4),
    lambda good: spoil(good, closed_wbs=None),
    lambda good: spoil(good, cloud_groups=[OWNER_CUT]),
]


@pytest.mark.parametrize("bad", BROKEN)
@pytest.mark.parametrize("again", [False, True])
def test_a_broken_file_is_kept_and_the_last_good_one_used(store, make, folder, bad, again):
    store.change("number", "tolerance_percent", "1.5")
    good = raw(folder)
    bad = bad(good)
    (folder / "ap-settings.json").write_text(bad)
    if again:  # AP was started again meanwhile
        store = make()
    for _ in range(2):  # a refresh leaves the file: OneDrive may still be bringing a newer one
        store.prepare()
        assert store.load().tolerance_percent == 1.5 and "this computer's copy" in store.warnings[0]
        assert (folder / "ap-settings.json").read_text() == bad
        assert not list(folder.glob("ap-settings unreadable*.json"))
        with pytest.raises(NotSaved, match="Nothing was saved. .* Restore This Copy"):
            store.change("number", "po_age_days", "90")
    assert store.choices == ["restore"]
    assert store.choose("restore") == ("Restored the settings file", None)
    assert raw(folder) == {**good, "revision": 2}
    (kept,) = folder.glob("ap-settings unreadable*.json")
    assert kept.read_text() == bad
    store.load()
    assert store.choices == [] and store.choose("restore") is None
    assert len(store.warnings) == 1 and kept.name in store.warnings[0]


@pytest.mark.parametrize("setup", [True, False])
def test_a_broken_file_and_no_copy(make, folder, setup):
    (folder / "ap-settings.json").write_text("{half")
    if not setup:
        (folder / "ap-setup.json").unlink()
    store = make()
    store.prepare()
    assert store.load() == (old_way(folder) if setup else Setup())
    assert ("ap-setup.json" if setup else "standard values") in store.warnings[0]
    assert (folder / "ap-settings.json").read_text() == "{half"


def test_a_locked_file_and_no_copy_says_what_is_true(store, make, folder, monkeypatch):
    shutil.rmtree(store.backups)

    def locked(*a, **kw):
        raise FileBusy("The settings file is in use.")

    monkeypatch.setattr("ap.io.jsondoc.read_steady", locked)
    store = make()
    store.prepare()
    assert store.load() == old_way(folder)
    (said,) = store.warnings
    assert "is in use" in said and "free again" in said and "beside" not in said
    with pytest.raises(FileBusy):
        store.change("number", "po_age_days", "90")
    assert raw(folder)["settings"]["po_age_days"] == 180


# -- two computers ---------------------------------------------------------------------------------
@pytest.fixture
def other(root, folder, tmp_path):
    """AP on another computer: the same folder, a cache of its own."""
    def start(name="other", **more):
        cache = tmp_path / name
        return SettingsStore(
            WriteArea(cache, folder, sleep=lambda s: None), folder, cache / "backups",
            now=lambda: NOW, setup=lambda: claude_run.load_setup(Folders(root), lambda s: None),
            **more,
        )  # fmt: skip

    return start


def test_half_a_file_on_one_computer_loses_nothing_of_the_other(store, other, folder):
    b = other()
    b.load()
    store.change("note", "", {"ref": PO, "text": "For March"})
    whole = (folder / "ap-settings.json").read_bytes()
    (folder / "ap-settings.json").write_bytes(whole[: len(whole) // 2])
    b.prepare()
    assert b.load().notes == [] and b.warnings
    (folder / "ap-settings.json").write_bytes(whole)
    b.prepare()
    assert [n.text for n in b.load().notes] == ["For March"] and b.warnings == []
    assert (folder / "ap-settings.json").read_bytes() == whole


def busy():
    raise FileBusy("It is in use.")


def setting_act(change):
    return Act(id=change.item, at=NOW, kind="setting", text="x", undo=change.undo)


def test_no_first_file_when_some_computer_had_one(store, other, folder):
    note = store.change("note", "", {"ref": PO, "text": "For March"})
    used = raw(folder)["settings"]
    (folder / "ap-settings.json").unlink()
    knows = [
        ({"used": lambda: used}, "last run used one"),
        ({"used": lambda: {"tolerance_percent": 1}}, "last run used one"),
        ({"used": busy}, "results cannot be read"),
        ({"acts": lambda: [setting_act(note)]}, "History has a change"),
        ({"acts": busy}, "history cannot be read"),
    ]
    for n, (more, why) in enumerate(knows):
        b = other(f"pc{n}", **more)
        b.prepare()
        assert not (folder / "ap-settings.json").exists()
        assert [x.text for x in b.load().notes] == (["For March"] if n == 0 else [])
        assert "not found" in b.warnings[0] and why in b.warnings[0]
        assert ("Claude's last run," if n == 0 else "ap-setup.json") in b.warnings[0]
        with pytest.raises(NotSaved, match="Nothing was saved"):
            b.change("number", "po_age_days", "90")
        assert not (folder / "ap-settings.json").exists()
    b = other("pc0", used=lambda: used)
    b.load()
    assert b.choose("restore") and raw(folder) == {"version": 1, "revision": 1, "settings": used}


def percent(folder):
    return raw(folder)["settings"]["tolerance_percent"]


def test_each_change_raises_the_revision(store, folder):
    assert raw(folder)["revision"] == 0
    done = store.change("number", "tolerance_percent", "1")
    store.change("number", "tolerance_percent", "1.00")  # no change
    assert raw(folder)["revision"] == 1
    store.undo(done.undo)
    assert raw(folder)["revision"] == 2 and percent(folder) == 0.5


@pytest.mark.parametrize("bad", ["2", 1.5, -1, True, None])
def test_a_revision_that_is_no_whole_number_is_not_read(store, folder, bad):
    (folder / "ap-settings.json").write_text(json.dumps({**raw(folder), "revision": bad}))
    store.load()
    assert "cannot be read" in store.warnings[0]


def two_changes(store, b, folder):
    """0.5% to 1% to 2%, read on the other computer after each; then the 1% file arrives."""
    b.load()
    store.change("number", "tolerance_percent", "1")
    old = (folder / "ap-settings.json").read_bytes()
    assert b.load().tolerance_percent == 1
    store.change("number", "tolerance_percent", "2")
    assert b.load().tolerance_percent == 2 and b.warnings == []
    (folder / "ap-settings.json").write_bytes(old)
    return old


@pytest.mark.parametrize("again", [False, True])
def test_an_older_file_is_a_question(store, other, folder, again):
    b = other()
    old = two_changes(store, b, folder)
    if again:
        b = other()
    for _ in range(2):
        b.prepare()
        assert b.load().tolerance_percent == 2
        (said,) = b.warnings
        assert "is older than this computer's copy" in said and said.count(".") == 1
    assert b.choices == ["restore", "use"]
    with pytest.raises(NotSaved, match="Nothing was saved. .* is older than"):
        b.change("number", "po_age_days", "90")
    assert (folder / "ap-settings.json").read_bytes() == old


def test_restore_this_copy_and_undo(store, other, folder):
    b = other()
    two_changes(store, b, folder)
    b.load()
    text, undo = b.choose("restore")
    assert "this computer's copy" in text
    assert (percent(folder), raw(folder)["revision"]) == (2, 3)
    assert b.load().tolerance_percent == store.load().tolerance_percent == 2
    assert b.warnings == store.warnings == []
    b.undo_choice(json.loads(json.dumps(undo)))
    assert (percent(folder), raw(folder)["revision"]) == (1, 4)
    assert store.load().tolerance_percent == 1 and store.warnings == []


def test_use_the_file_and_undo(store, other, folder):
    b = other()
    old = two_changes(store, b, folder)
    b.load()
    _, undo = b.choose("use")
    assert (folder / "ap-settings.json").read_bytes() == old
    assert b.load().tolerance_percent == 1 and b.warnings == b.choices == []
    b.undo_choice(undo)
    assert (percent(folder), raw(folder)["revision"]) == (2, 2)
    b.change("number", "tolerance_percent", "3")
    with pytest.raises(APError, match="changed again since"):
        b.undo_choice(undo)


def test_the_same_revision_with_other_content_is_a_question(store, other, folder):
    b = other()
    b.load()
    base = (folder / "ap-settings.json").read_bytes()
    store.change("number", "tolerance_percent", "1")
    (folder / "ap-settings.json").write_bytes(base)
    b.change("number", "tolerance_percent", "2")  # at the same time, on the other computer
    assert store.load().tolerance_percent == 1 and "differs from" in store.warnings[0]
    store.choose("restore")
    assert (percent(folder), raw(folder)["revision"]) == (1, 2)
    assert b.load().tolerance_percent == 1 and b.warnings == []


def test_an_older_file_after_an_account_moved_and_a_project_removed(store, folder):
    old = (folder / "ap-settings.json").read_bytes()
    store.change("owner", "A", {**OWNER, "accounts": ["a1"]})
    store.change("owner", "B", {**OWNER, "accounts": ["b1", "a2"]})
    store.change("closed", "1320-900001", None)
    new = raw(folder)
    (folder / "ap-settings.json").write_bytes(old)
    assert store.load().closed_wbs == [] and store.choices
    assert store.choose("restore")
    assert raw(folder) == {**new, "revision": 4}


def test_the_question_goes_when_the_right_file_arrives(store, other, folder):
    b = other()
    two_changes(store, b, folder)
    b.load()
    whole = {**raw(folder), "revision": 5}
    (folder / "ap-settings.json").write_text(json.dumps(whole))
    assert b.choose("restore") is None and raw(folder) == whole
    assert b.load().tolerance_percent == 1 and b.choices == []


def test_without_a_copy_the_file_counts_as_it_is(store, other, folder):
    text = raw(folder)
    del text["revision"]
    (folder / "ap-settings.json").write_text(json.dumps(text))
    b = other()
    assert b.load() == old_way(folder) and b.warnings == []
    b.change("number", "tolerance_percent", "1")
    assert raw(folder)["revision"] == 1


@pytest.mark.parametrize("kind", ["owner", "note"])
def test_undo_of_a_removal_keeps_what_a_newer_ap_wrote(store, folder, kind):
    store.change("note", "", {"ref": PO, "text": "For March"})
    now = raw(folder)
    for name in ("cloud_groups", "notes"):
        now["settings"][name][0]["later"] = 1
    write(folder, now)
    done = store.change(kind, "A" if kind == "owner" else f"PO|{PO}", None)
    store.undo(json.loads(json.dumps(done.undo)))
    assert raw(folder)["settings"] == now["settings"]


@pytest.mark.parametrize("again", [False, True])
def test_a_missing_file_goes_on_from_the_last_good_copy(store, make, folder, again):
    store.change("number", "po_age_days", "90")
    good = raw(folder)
    (folder / "ap-settings.json").unlink()
    if again:
        store = make()
    store.prepare()
    assert store.load().po_age_days == 90
    (said,) = store.warnings
    assert "own copy" in said and "removed" not in said
    assert not (folder / "ap-settings.json").exists()  # OneDrive may still bring it
    store.change("number", "tolerance_cap", "30")
    good["settings"]["tolerance_cap"], good["revision"] = 30, 2
    assert raw(folder) == good and store.load().po_age_days == 90 and store.warnings == []


def test_missing_with_no_setup_is_the_same(store, folder):
    store.change("number", "po_age_days", "90")
    (folder / "ap-settings.json").unlink()
    (folder / "ap-setup.json").unlink()
    store.prepare()
    assert store.load().po_age_days == 90 and "own copy" in store.warnings[0]


@pytest.mark.parametrize("setup", [True, False])
def test_a_broken_file_with_no_copy_can_be_replaced(make, folder, setup):
    (folder / "ap-settings.json").write_text("{half")
    if not setup:
        (folder / "ap-setup.json").unlink()
    store = make()
    with pytest.raises(NotSaved, match="Restore This Copy"):
        store.change("number", "po_age_days", "90")
    assert store.choose("restore")
    (kept,) = folder.glob("ap-settings unreadable*.json")
    assert kept.read_text() == "{half" and raw(folder)["revision"] == 1
    store.change("number", "po_age_days", "90")
    assert store.load().closed_wbs == (["1320-900001"] if setup else [])


@pytest.mark.parametrize("settings", [{"po_age_days": 90, "later": 1}, {"po_age_days": "ninety"}])
def test_a_file_from_a_newer_ap_is_never_written(store, folder, settings):
    store.change("number", "po_age_days", "60")
    settings = {**raw(folder)["settings"], **settings}
    text = json.dumps({"version": 2, "revision": 2, "settings": settings})
    (folder / "ap-settings.json").write_text(text)
    store.prepare()
    assert store.load().po_age_days == (90 if settings["po_age_days"] == 90 else 60)
    assert "newer version" in store.warnings[0]
    with pytest.raises(NotSaved, match="newer version"):
        store.change("number", "po_age_days", "70")
    assert (folder / "ap-settings.json").read_text() == text


def test_an_older_file_from_a_newer_ap_is_not_written_over(store, folder):
    text = json.dumps({**raw(folder), "version": 2})
    store.change("number", "po_age_days", "60")
    (folder / "ap-settings.json").write_text(text)
    assert store.load().po_age_days == 60
    with pytest.raises(NotSaved, match="newer version"):
        store.choose("restore")
    assert (folder / "ap-settings.json").read_text() == text


def test_a_second_file_from_onedrive_is_said(store, folder):
    shutil.copy(folder / "ap-settings.json", folder / "ap-settings-LAPTOP3.json")
    store.load()
    assert "ap-settings-LAPTOP3.json" in store.warnings[0]


# -- changing --------------------------------------------------------------------------------------
CHANGES = [
    ("number", "tolerance_percent", "1.25", "Changed the tolerance from 0.5% to 1.25%"),
    ("number", "tolerance_cap", "0", "from 25 to 0"),
    ("number", "po_age_days", "365", "from 180 days to 365 days"),
    ("tax_gl", "GST", "", "Changed the GST GL from 44990001 to none"),
    ("tax_gl", "QST", "44990002", "from none to 44990002"),
    ("cloud_vendor", "", "900108", "Added cloud vendor ID 900108"),
    ("cloud_vendor", "900107", None, "Removed cloud vendor ID 900107"),
    ("closed", "", "1391-900005", "Added closed project 1391-900005"),
    ("current", "1320-900002", None, "Removed replacement project"),
    ("owner", "", OWNER, "Added cloud account owner Dana Whitlock, PO 4599990033"),
    ("owner", "A", OWNER, "Changed cloud account owner Dana Whitlock"),
    ("owner", "A", None, "Removed cloud account owner Priya Nair"),
    ("folder", "", {"company": "1279", "vendor": "Tessera Print", "folder": "Tessera"}, "Added"),
    ("folder", "1391|Halden Fiber", {"folder": "Halden"}, "Changed the 1391 folder"),
    ("folder", "1391|Halden Fiber", None, "Removed the 1391 folder of Halden Fiber"),
    ("note", "", {"ref": f"PO {PO}", "text": "for March"}, f"Added the note about PO {PO}"),
]


@pytest.mark.parametrize(("kind", "key", "value", "said"), CHANGES)
def test_each_change_is_said_and_can_be_undone(store, folder, kind, key, value, said):
    before = raw(folder)["settings"]
    done = store.change(kind, key, value)
    after = raw(folder)["settings"]
    assert after != before and said in done.text
    undo = json.loads(json.dumps(done.undo))
    store.undo(undo)
    assert raw(folder)["settings"] == before
    store.undo(undo)  # twice does no harm
    assert raw(folder)["settings"] == before and raw(folder)["revision"] == 2


@pytest.mark.parametrize(
    ("kind", "key", "value", "why"),
    [
        ("number", "tolerance_percent", "50", "from 0 to 5"),
        ("number", "tolerance_percent", "-1", "from 0 to 5"),
        ("number", "tolerance_percent", "0,5", "from 0 to 5"),
        ("number", "tolerance_percent", "nan", "from 0 to 5"),
        ("number", "tolerance_percent", "٣", "from 0 to 5"),
        ("number", "tolerance_percent", None, "from 0 to 5"),
        ("number", "tolerance_cap", "500.01", "from 0 to 500"),
        ("number", "po_age_days", "29", "whole number from 30 to 1,095"),
        ("number", "po_age_days", "90.5", "whole number"),
        ("number", "version", "2", "does not know"),
        ("tax_gl", "GST", "12", "4 to 10 digits"),
        ("tax_gl", "HST", "44990001", "does not know"),
        ("cloud_vendor", "", "900107", "Cloud vendor ID 900107 is in the list already"),
        ("cloud_vendor", "", "nimbus", "4 to 10 digits"),
        ("closed", "", "1", "the company"),
        ("closed", "", "9999-900001", "starts with its company"),
        ("closed", "", "1320-9000", "where replacements are raised"),
        ("current", "", "1320-9000015", "is a closed project"),
        ("owner", "", {**OWNER, "owner": " "}, "who posts the GR"),
        ("owner", "", {**OWNER, "po": PR}, "starting with 45"),
        ("owner", "", {**OWNER, "accounts": [" "]}, "at least one account"),
        ("owner", "A", {**OWNER, "accounts": ["b1"]}, "Account b1 is with Marcus Hale already"),
        ("owner", "", None, "who posts the GR"),
        ("folder", "", {"company": "1", "vendor": "V", "folder": "F"}, "Select a company"),
        ("folder", "", {"company": "1391", "vendor": "V", "folder": "..\\F"}, "only the folder"),
        ("folder", "", {"company": "1391", "vendor": "V", "folder": ".."}, "only the folder"),
        ("folder", "", {"company": "1391", "vendor": "Halden Fiber", "folder": "F"}, "already"),
        ("note", "", {"ref": "45999", "text": "x"}, "10 digits"),
        ("note", "", {"ref": PO, "text": " "}, "Enter the note"),
        ("note", "", {"ref": PO, "text": "x" * 301}, "at most 300"),
        ("owner", "", "text", "who posts the GR"),
    ],
)  # fmt: skip
def test_what_is_refused_says_why_and_saves_nothing(store, folder, kind, key, value, why):
    before = raw(folder)
    with pytest.raises(APError, match=why):
        store.change(kind, key, value)
    assert raw(folder) == before


def test_a_later_different_change_is_not_lost(store):
    first = store.change("number", "tolerance_percent", "1")
    store.change("number", "tolerance_percent", "2")
    with pytest.raises(APError, match="changed again"):
        store.undo(first.undo)
    assert store.load().tolerance_percent == 2
    # another setting changed since is no reason
    third = store.change("number", "po_age_days", "90")
    store.change("cloud_vendor", "", "900108")
    store.undo(third.undo)
    now = store.load()
    assert (now.po_age_days, now.cloud_vendor_ids) == (180, ["900107", "900108"])


def test_undo_brings_no_account_to_two_people(store):
    gone = store.change("owner", "A", None)
    store.change("owner", "B", {**OWNER, "accounts": ["b1", "a1"]})
    with pytest.raises(APError, match="a1 is with Dana Whitlock"):
        store.undo(gone.undo)
    assert [g.key for g in store.load().cloud_groups] == ["B"]


def test_an_owner_keeps_the_key_the_marks_have(store):
    store.change("owner", "A", OWNER)
    store.change("owner", "", {**OWNER, "accounts": ["x"]})
    store.change("owner", "", {**OWNER, "accounts": ["y"]})
    assert [g.key for g in store.load().cloud_groups] == [
        "A", "B", "DANA WHITLOCK", "DANA WHITLOCK 2",
    ]  # fmt: skip


def test_what_ap_does_not_know_stays_in_the_file(store, folder):
    text = raw(folder)
    text["settings"]["later"] = 1
    text["settings"]["cloud_groups"][0]["later"] = 2
    write(folder, text)
    store.change("owner", "A", OWNER)
    now = raw(folder)["settings"]
    assert (now["later"], now["cloud_groups"][0]["later"]) == (1, 2)
    assert now["cloud_groups"][0]["owner"] == "Dana Whitlock"


# -- in the app ------------------------------------------------------------------------------------
@pytest.fixture
def ws(folder, make_ws):
    out = make_ws()
    out.refresh_now()
    return out


def test_history_undo_and_the_note_on_screen(ws, folder):
    act = ws.change_setting("note", "", {"ref": "halden fiber", "text": "Pays late", "vendors": {}})
    assert act.kind == "setting" and act.text.endswith("Halden Fiber in Settings: Pays late")
    (note,) = ws.snapshot().notes
    assert (note.about, note.ref, note.name) == ("vendor", "900001", "Halden Fiber")
    with pytest.raises(APError, match="vendor as the tracker has it"):
        ws.change_setting("note", "", {"ref": "Nobody", "text": "x", "vendors": {"1": "Nobody"}})
    ws.activity.undo(act.id)
    assert ws.snapshot().notes == [] and ws.activity.load()[0].undone


def test_a_refresh_follows_a_change_and_uses_it(ws, folder):
    seen = []
    real = ws.engine
    ws.engine = lambda inp, say: (seen.append(inp.setup), real(inp, say))[1]
    before = ws.signature()
    ws.change_setting("number", "tolerance_cap", "100")
    assert ws.signature() != before
    ws.refresh_now()
    assert seen[0].tolerance_cap == 100 and seen[0].closed_wbs == ["1320-900001"]
    assert tolerance(1_000_000) == 25  # nothing is left behind on this thread
    assert ws.change_setting("number", "tolerance_cap", "100.00") is None


def test_the_choice_is_in_history(ws, folder):
    before = (folder / "ap-settings.json").read_bytes()
    ws.change_setting("note", "", {"ref": PO, "text": "For March"})
    (folder / "ap-settings.json").write_bytes(before)
    assert any("is older than" in w for w in ws.snapshot().run.warnings)
    act = ws.choose_settings("restore")
    assert len(raw(folder)["settings"]["notes"]) == 1 and ws.choose_settings("restore") is None
    ws.activity.undo(act.id)
    assert ws.snapshot().notes == [] and raw(folder)["revision"] == 3


def test_a_half_synced_history_makes_no_first_file(ws, folder, make_ws):
    ws.change_setting("closed", "", "1320-777777")
    (folder / "ap-settings.json").unlink()
    acts = folder / "ap-activity.json"
    whole = acts.read_bytes()
    acts.write_bytes(whole[: len(whole) // 2])
    shutil.rmtree(ws.cache)
    for _ in range(2):
        b = make_ws()
        b.refresh_now()
        assert not (folder / "ap-settings.json").exists()
        assert any("AP makes no new one" in w for w in b.snapshot().run.warnings)
        acts.write_bytes(whole)


def test_only_a_folder_that_is_there(ws):
    new = {"company": "1391", "vendor": "Tessera Print", "folder": "tessera print co"}
    act = ws.change_setting("folder", "", new)
    assert "“Tessera Print Co”" in act.text
    with pytest.raises(APError, match="1391 has no vendor folder"):
        ws.change_setting("folder", "1391|Tessera Print", {"folder": "Tesera"})


def test_the_page_gets_a_sentence_for_the_field(home, folder, tmp_path):
    today = date(2026, 12, 22)
    api = Api(home=home, local=tmp_path / "l", today=lambda: today, sleep=lambda s: None)
    api._current().settings.prepare()
    got = api.change_setting("number", "tolerance_percent", "50")
    assert got["error"]["message"] == "Enter a number from 0 to 5%, such as 0.5."
    assert api.change_setting("note", "", {"ref": PO, "text": ""})["error"]["field"] == "text"
    got = api.change_setting("number", "tolerance_percent", "1")
    assert got["act"] and got["settings"]["tolerance_percent"] == 1 and got["warnings"] == []
    assert "error" in api.change_setting("anything", "", 1)
    assert api.undo_act(got["act"])["act"]["undone"]
    assert api.match_settings()["settings"]["tolerance_percent"] == 0.5


# -- what Claude's run used ------------------------------------------------------------------------
def test_other_settings_are_said(store, folder):
    now = store.load()
    same = raw(folder)["settings"]
    assert other_settings(None, now) == other_settings(same, now) == other_settings({}, now) == ""
    turned = {**same, "cloud_groups": same["cloud_groups"][::-1], "later": 1}
    turned["cloud_groups"][0] = {**turned["cloud_groups"][0], "later": 1}
    assert other_settings(turned, now) == ""
    store.change("number", "tolerance_cap", "30")
    store.change("number", "tolerance_percent", "1")
    store.change("note", "", {"ref": PO, "text": "x"})
    said = other_settings(same, store.load())
    assert "used other settings (tolerance and notes about a PO or PR)" in said
    assert "cannot read" in other_settings({"closed_wbs": 5}, now)
    assert "cannot read" in other_settings({"tolerance_percent": "0.5"}, now)
    assert "cannot read" in other_settings("text", now)


def test_the_run_says_what_it_used(ws, folder):
    def run(**more):
        run_at = NOW.isoformat()
        text = {"version": 1, "run_at": run_at, "state": {}, "suggestions": [KEY], **more}
        (folder / "ap-results.json").write_text(json.dumps(text))
        ws.refresh_now()
        return [w for w in ws.snapshot().run.warnings if "settings" in w]

    assert run() == [] == run(settings=raw(folder)["settings"])
    assert "(PO age limit)" in run(settings={"po_age_days": 60})[0]


def test_nothing_else_in_the_folder_changes(ws, folder):
    before = {p.name: p.read_bytes() for p in folder.iterdir()}
    ws.settings.change("number", "po_age_days", "90")
    after = {p.name: p.read_bytes() for p in folder.iterdir()}
    assert {k for k in after if after[k] != before.get(k)} == {"ap-settings.json"}
