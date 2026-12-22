from __future__ import annotations

import json
import subprocess
import sys
import threading
from datetime import timedelta
from pathlib import Path

import pytest

from ap.errors import APError, FileBusy
from ap.io import safe
from ap.io.safe import WriteArea
from ap.marks import MarkStore, Typed
from ap.model import Mark

from .conftest import NOW

A, B = "77120|900001|GR|YES", "77031|900002|PR/PO|4599000003/PR2099000001"


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    (tmp_path / "ap").mkdir()
    return tmp_path / "ap" / "AP Matching Data"


@pytest.fixture
def store(folder, tmp_path):
    return make(folder, tmp_path / "cache")


def make(folder: Path, cache: Path, now=lambda: NOW) -> MarkStore:
    area = WriteArea(cache, folder, sleep=lambda s: None)
    return MarkStore(area, folder, cache / "backups", now=now)


def raw(folder: Path) -> dict:
    return json.loads((folder / "ap-marks.json").read_text(encoding="utf-8"))


def test_reading_makes_no_folder(store, folder):
    assert store.load() == {} and not folder.exists() and store.warnings == []


def test_mark_and_undo(store, folder):
    mark = store.set(A, "wrong", "  Not this PO  ", "Halden Fiber 77120: GR No to Yes")
    assert mark.note == "Not this PO" and store.load() == {A: mark}
    assert raw(folder)["marks"][A]["label"].startswith("Halden")
    store.clear(A)
    assert store.load() == {} and list(raw(folder)["cleared"]) == [A]
    store.set(A, "done")
    assert store.load()[A].status == "done" and raw(folder)["cleared"] == {}


def test_what_ap_does_not_know_stays_in_the_file(store, folder):
    folder.mkdir()
    old = {
        "version": 1,
        "written_by": "someone",
        "marks": {
            A: {"status": "done", "note": "", "at": "2026-12-01T10:00:00", "colour": "blue"},
            "1|2|GR|YES": {"status": "maybe", "at": "2026-12-01T10:00:00"},
            "3|4|GR|YES": "odd",
        },
    }
    (folder / "ap-marks.json").write_text(json.dumps(old), encoding="utf-8")
    assert list(store.load()) == [A]
    assert "2 marks" in store.warnings[0]
    store.set(B, "done")
    store.set(A, "wrong")
    now = raw(folder)
    assert now["version"] == 1 and now["written_by"] == "someone"
    assert now["marks"]["1|2|GR|YES"] == old["marks"]["1|2|GR|YES"]
    assert now["marks"]["3|4|GR|YES"] == "odd"
    assert now["marks"][A]["colour"] == "blue" and now["marks"][A]["status"] == "wrong"


@pytest.mark.parametrize("junk", [b"", b'{"marks": {"77120|9', b"[]", b'{"marks": []}', b"\xff"])
def test_an_unreadable_file_is_set_aside_never_emptied(store, folder, tmp_path, junk):
    store.set(A, "done", "mine")
    (folder / "ap-marks.json").write_bytes(junk)
    assert store.load()[A].note == "mine"  # AP's own copy
    assert "cannot be read" in store.warnings[0]
    assert (folder / "ap-marks.json").read_bytes() == junk  # reading changes nothing
    store.set(B, "wrong")
    assert set(store.load()) == {A, B}
    kept = [p for p in folder.iterdir() if "unreadable" in p.name]
    assert len(kept) == 1 and kept[0].read_bytes() == junk
    assert kept[0].name in store.warnings[0]


def test_an_unreadable_file_without_a_copy(folder, tmp_path):
    folder.mkdir()
    (folder / "ap-marks.json").write_bytes(b"{half")
    store = make(folder, tmp_path / "other")
    assert store.load() == {}
    store.set(A, "done")
    assert set(store.load()) == {A}
    assert [p.read_bytes() for p in folder.glob("*unreadable*")] == [b"{half"]


def test_a_missing_file_comes_back_from_the_copy(store, folder):
    store.set(A, "done")
    (folder / "ap-marks.json").unlink()
    assert set(store.load()) == {A} and "missing" in store.warnings[0]
    store.set(B, "done")
    assert set(raw(folder)["marks"]) == {A, B}


def test_a_locked_file_saves_nothing_and_says_so(store, folder, monkeypatch):
    store.set(A, "done")
    before = (folder / "ap-marks.json").read_bytes()

    def held(a, b):
        raise PermissionError(13, "in use")

    monkeypatch.setattr(safe.os, "replace", held)
    with pytest.raises(FileBusy, match="nothing was saved"):
        store.set(B, "done")
    assert (folder / "ap-marks.json").read_bytes() == before
    assert len(list(folder.iterdir())) == 1


def test_a_file_locked_for_reading_is_never_set_aside(store, folder, monkeypatch):
    store.set(A, "done")
    real = safe.open_shared

    def held(path):
        if str(path).endswith("ap-marks.json"):
            raise PermissionError(13, "in use")
        return real(path)

    monkeypatch.setattr(safe, "open_shared", held)
    assert set(store.load()) == {A} and "in use" in store.warnings[0]
    with pytest.raises(FileBusy):
        store.set(B, "done")
    assert [p.name for p in folder.iterdir()] == ["ap-marks.json"]


def test_two_marks_at_once(store, folder, tmp_path):
    """pywebview answers each call on its own thread."""
    keys = [f"{n}|900001|GR|YES" for n in range(24)]
    errors = []

    def mark(key):
        try:
            store.set(key, "done")
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=mark, args=(k,)) for k in keys]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors and set(raw(folder)["marks"]) == set(keys)


def test_a_mark_from_another_pc_between_read_and_write_is_kept(store, folder, tmp_path):
    store.set(A, "done")
    other = make(folder, tmp_path / "pc2")
    change_once = [True]
    real = store.doc._daily_copy, store.doc._stat

    def stat():
        if change_once.pop() if change_once else False:
            other.set(B, "wrong", "from the other PC")
        return real[1]()

    store.doc._stat = stat
    store.set("5|6|GR|YES", "done")
    assert set(raw(folder)["marks"]) == {A, B, "5|6|GR|YES"}


def test_onedrives_conflict_copy_is_merged(store, folder):
    store.set(A, "done")
    store.set("9|9|GR|YES", "done")
    later = (NOW + timedelta(minutes=5)).isoformat()
    earlier = (NOW - timedelta(days=2)).isoformat()
    copy = {
        "version": 1,
        "marks": {
            B: {"status": "wrong", "note": "other PC", "at": later, "label": ""},
            A: {"status": "wrong", "note": "older", "at": earlier, "label": ""},
        },
        "cleared": {"9|9|GR|YES": later},
    }
    path = folder / "ap-marks-LAPTOP2.json"
    path.write_text(json.dumps(copy), encoding="utf-8")
    now = store.load()
    assert now[B].note == "other PC" and now[A].status == "done" and "9|9|GR|YES" not in now
    store.set("5|6|GR|YES", "done")
    assert set(raw(folder)["marks"]) == {A, B, "5|6|GR|YES"} and path.exists()
    # Undo holds, although the copy still has the mark and its PC's clock ran ahead
    store.clear(B)
    assert B not in store.load()


RUN = NOW - timedelta(hours=9)  # the day of the run began
HOUR = timedelta(hours=1)


def typed(status="done", note="", at=NOW, since=RUN, carried=False) -> Typed:
    return Typed(Mark(status=status, note=note, at=at), since, carried)


def test_the_newer_of_a_workbook_mark_and_an_ap_mark_wins(folder, tmp_path):
    clock = [NOW]
    store = make(folder, tmp_path / "cache", now=lambda: clock[0])
    store.set(A, "wrong", "in AP")
    # the workbook was last saved before: AP's is newer
    now = store.load({A: typed("done", at=NOW - HOUR)})
    assert (now[A].status, store.warnings) == ("wrong", [])
    # typed in a workbook made after AP's mark: the workbook's is newer
    now = store.load({A: typed("done", at=NOW + 30 * HOUR, since=NOW + 20 * HOUR)})
    assert (now[A].status, store.warnings) == ("done", [])
    assert now[A].note == "in AP"  # a note is never dropped


def test_marks_that_cannot_be_ordered_are_said_and_both_notes_kept(store):
    store.set(A, "wrong", "in AP", "Halden Fiber 77120: GR No to Yes")
    now = store.load({A: typed("done", "typed", at=NOW + HOUR)})
    assert now[A].status == "wrong"
    assert "in AP" in now[A].note and "typed" in now[A].note
    assert "Halden Fiber 77120" in store.warnings[0] and "says Done" in store.warnings[0]
    # the same answer twice is no disagreement; nor is Done in AP after a carried Emailed
    assert store.load({A: typed("wrong", at=NOW + HOUR)}) and store.warnings == []
    assert store.load({A: typed("emailed", at=NOW + HOUR, carried=True)}) and store.warnings == []


def test_undo_hides_only_the_workbook_mark_that_was_there(store):
    was = typed("wrong", "typed", at=NOW - HOUR)
    assert store.load({B: was})[B].note == "typed"
    store.clear(B, was.mark)
    assert store.load({B: was}) == {}
    # the workbook was saved again for something else: the same mark, still taken back
    assert store.load({B: typed("wrong", "typed", at=NOW + HOUR)}) == {}
    # another mark, typed after the Undo, the same day and in a later run's workbook
    assert B in store.load({B: typed("done", at=NOW + HOUR)})
    assert B in store.load({B: typed("wrong", "typed", NOW + 30 * HOUR, NOW + 20 * HOUR)})


def test_a_workbook_mark_typed_after_an_undo_counts(store):
    store.set(B, "done")
    store.clear(B)  # nothing was in the workbook then
    assert store.load({B: typed("done", at=NOW + HOUR)})[B].status == "done"


def test_conflict_copies_are_saved_into_the_file_at_a_refresh(store, folder):
    store.set(A, "done")
    later = (NOW + HOUR).isoformat()
    copy = {"version": 1, "marks": {B: {"status": "wrong", "at": later}}}
    (folder / "ap-marks-LAPTOP2.json").write_text(json.dumps(copy), encoding="utf-8")
    store.absorb()
    assert set(raw(folder)["marks"]) == {A, B}
    before = (folder / "ap-marks.json").stat().st_mtime_ns
    store.absorb()  # nothing new: not written again
    assert (folder / "ap-marks.json").stat().st_mtime_ns == before
    (folder / "ap-marks-LAPTOP3.json").write_text("{half", encoding="utf-8")
    store.load()
    assert "ap-marks-LAPTOP3.json" in store.warnings[0]


def test_a_file_from_a_newer_ap_is_shown_and_never_written(store, folder):
    folder.mkdir()
    marks = {A: {"status": "done", "at": NOW.isoformat()}}
    text = json.dumps({"version": 2, "marks": marks, "new": {"x": 1}})
    (folder / "ap-marks.json").write_text(text, encoding="utf-8")
    assert store.load()[A].status == "done" and "newer version of AP" in store.warnings[0]
    for write in (lambda: store.set(B, "done"), lambda: store.clear(A)):
        with pytest.raises(APError, match="nothing was saved"):
            write()
    store.absorb()
    assert (folder / "ap-marks.json").read_text(encoding="utf-8") == text
    assert [p.name for p in folder.iterdir()] == ["ap-marks.json"]


def test_a_mark_that_cannot_be_written_is_said(store, folder, monkeypatch):
    folder.write_text("a file where the folder belongs")
    with pytest.raises(APError, match="was not saved.*is a file, not a folder"):
        store.set(A, "done")
    folder.unlink()
    store.set(A, "done")

    def full(*a):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(safe.os, "fsync", full)
    with pytest.raises(APError, match="was not saved: the disk is full"):
        store.set(B, "done")
    assert set(raw(folder)["marks"]) == {A} and len(list(folder.iterdir())) == 1


def test_a_version_that_arrives_while_the_swap_waits_is_kept(store, folder, tmp_path, monkeypatch):
    """The marks file is locked for a moment, and what holds it is the other PC's version."""
    store.set(A, "done")
    other = make(folder, tmp_path / "pc2")
    real, tries = safe.os.replace, []

    def held(a, b):
        if str(b).endswith("ap-marks.json") and "pc2" not in str(a) and not tries:
            tries.append(1)
            monkeypatch.setattr(safe.os, "replace", real)
            other.set(B, "wrong", "from the other PC")
            raise PermissionError(13, "in use")
        real(a, b)

    monkeypatch.setattr(safe.os, "replace", held)
    store.set("5|6|GR|YES", "done")
    assert tries and set(raw(folder)["marks"]) == {A, B, "5|6|GR|YES"}


def test_a_mark_waits_for_the_other_ap_on_this_pc(store, folder, tmp_path, monkeypatch):
    monkeypatch.setattr(safe, "LOCK_WAIT", 0)
    lock = tmp_path / "cache" / "backups" / "ap-marks.lock"
    with safe.process_lock(lock, ""), pytest.raises(FileBusy, match="nothing was saved"):
        store.set(A, "done")
    store.set(A, "done")
    assert set(raw(folder)["marks"]) == {A}


def test_two_programs_lose_nothing(folder, tmp_path):
    script = (
        "import sys, pathlib\n"
        "from ap.io.safe import WriteArea\nfrom ap.marks import MarkStore\n"
        "folder, cache, who = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]), sys.argv[3]\n"
        "store = MarkStore(WriteArea(cache, folder), folder, cache / 'backups')\n"
        "for n in range(40):\n    store.set(f'{who}{n}|1|GR|YES', 'done')\n"
    )
    folder.mkdir()
    both = [
        subprocess.Popen([sys.executable, "-c", script, str(folder), str(tmp_path / "c"), who])
        for who in "ab"
    ]
    assert [p.wait(60) for p in both] == [0, 0]
    assert len(raw(folder)["marks"]) == 80


def test_odd_invoice_numbers(store):
    key = "77120\n(second part)|900001|GR|YES"
    store.set(key, "done")
    assert store.load()[key].status == "done" and key.split("|", 3)[2] == "GR"
    with pytest.raises(APError, match="has a “.” in it.*not saved") as e:
        store.set("77|120|900001|GR|YES", "done")
    assert e.value.code == "cannot_mark"
    assert store.set("77120|900001|DUP|2", "wrong").status == "wrong"


def test_a_copy_a_day(folder, tmp_path):
    clock = [NOW]
    store = make(folder, tmp_path / "cache", now=lambda: clock[0])
    store.set(A, "done")
    for n in range(1, 4):
        clock[0] = NOW + timedelta(days=n)
        store.set(f"{n}|1|GR|YES", "done")
        store.set(f"{n}|2|GR|YES", "done")
    names = sorted(p.name for p in (tmp_path / "cache" / "backups").glob("*.json"))
    days = [(NOW.date() + timedelta(days=n)).isoformat() for n in (1, 2, 3)]
    assert names == [f"ap-marks {x}.json" for x in days] + ["ap-marks last.json"]
    first = json.loads((tmp_path / "cache" / "backups" / names[1]).read_text(encoding="utf-8"))
    assert set(first["marks"]) == {A, "1|1|GR|YES", "1|2|GR|YES"}  # as the day began


@pytest.mark.parametrize("key", [None, 5, "", "a|b", "a|b|DATE|x", "a|b|GR|x\x00y", "x" * 700])
def test_bad_keys(store, folder, key):
    with pytest.raises(APError):
        store.set(key, "done")
    with pytest.raises(APError):
        store.clear(key)
    assert not folder.exists()


def test_bad_notes_and_marks(store):
    with pytest.raises(APError):
        store.set(A, "deleted")
    with pytest.raises(APError):
        store.set(A, "done", "x" * 3000)
    assert store.set(A, "done", "a\x00b\ud800c\nd").note == "abc\nd"




def test_no_ap_folder_no_phantom_copy(tmp_path):
    gone = tmp_path / "ap-gone" / "Accounts Payable" / "AP Matching Data"
    with pytest.raises(APError, match="nothing was saved"):
        make(gone, tmp_path / "cache").set(A, "done")
    assert not (tmp_path / "ap-gone").exists()
