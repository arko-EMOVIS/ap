from __future__ import annotations

import json
import threading
from datetime import timedelta
from pathlib import Path

import pytest

from ap.errors import APError, FileBusy
from ap.io import safe
from ap.io.safe import WriteArea
from ap.marks import MarkStore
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
        "version": 3,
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
    assert now["version"] == 3 and now["written_by"] == "someone"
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
    real = open

    def held(path, *a, **k):
        if str(path).endswith("ap-marks.json"):
            raise PermissionError(13, "in use")
        return real(path, *a, **k)

    monkeypatch.setattr("builtins.open", held)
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


def test_workbook_marks_count_until_ap_has_its_own_word(store):
    typed = {
        A: Mark(status="done", at=NOW),
        B: Mark(status="wrong", note="typed", at=NOW),
    }
    day = NOW.date()
    assert store.load(typed, day)[B].note == "typed"
    store.set(A, "wrong", "in AP")
    store.clear(B)
    now = store.load(typed, day)
    assert now[A].note == "in AP" and B not in now
    # typed again in a workbook from a later run: that is a new word
    assert B in store.load(typed, day + timedelta(days=1))


def test_a_copy_a_day(folder, tmp_path):
    clock = [NOW]
    store = make(folder, tmp_path / "cache", now=lambda: clock[0])
    store.set(A, "done")
    for n in range(1, 4):
        clock[0] = NOW + timedelta(days=n)
        store.set(f"{n}|1|GR|YES", "done")
        store.set(f"{n}|2|GR|YES", "done")
    names = sorted(p.name for p in (tmp_path / "cache" / "backups").iterdir())
    days = [(NOW.date() + timedelta(days=n)).isoformat() for n in (1, 2, 3)]
    assert names == [f"ap-marks {x}.json" for x in days] + ["ap-marks last.json"]
    first = json.loads((tmp_path / "cache" / "backups" / names[1]).read_text(encoding="utf-8"))
    assert set(first["marks"]) == {A, "1|1|GR|YES", "1|2|GR|YES"}  # as the day began


@pytest.mark.parametrize("key", [None, 5, "", "a|b", "a|b|DATE|x", "a|b|GR|x\ny", "x" * 700])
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
