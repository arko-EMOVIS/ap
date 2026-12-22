from __future__ import annotations

import os
from pathlib import Path

import pytest

from ap.errors import APError, FileBroken, FileBusy
from ap.io import safe
from ap.io.safe import OutsideArea, WriteArea, read_steady


@pytest.fixture
def area(tmp_path: Path) -> WriteArea:
    (tmp_path / "ap").mkdir()
    return WriteArea(tmp_path / "cache", tmp_path / "ap" / "data", sleep=lambda s: None)


def test_writes_only_inside_its_folders(area, tmp_path):
    area.write_bytes(tmp_path / "ap" / "data" / "a.json", b"1")
    area.write_bytes(tmp_path / "cache" / "x" / "b.json", b"2")
    outside = [
        tmp_path / "ap" / "2026 Accounts Payable.xlsx",
        tmp_path / "ap" / "data" / ".." / "x.json",
        tmp_path / "ap" / "data-2" / "x.json",
        tmp_path / "ap" / "data",
    ]
    for path in outside:
        for write in (area.write_bytes, area.write_new):
            with pytest.raises(OutsideArea):
                write(path, b"no")
        with pytest.raises(OutsideArea):
            area.set_aside(path, "now")
    assert sorted(p.name for p in (tmp_path / "ap").rglob("*")) == ["a.json", "data"]


@pytest.mark.skipif(os.name == "nt", reason="links need rights on Windows")
def test_a_link_out_is_refused(area, tmp_path):
    (tmp_path / "live").mkdir()
    (tmp_path / "ap" / "data").mkdir()
    (tmp_path / "ap" / "data" / "Exports").symlink_to(tmp_path / "live")
    with pytest.raises(OutsideArea):
        area.write_new(tmp_path / "ap" / "data" / "Exports" / "x.xlsx", b"no")
    linked = WriteArea(tmp_path / "cache", tmp_path / "ap" / "linked")
    (tmp_path / "ap" / "linked").symlink_to(tmp_path / "live")
    with pytest.raises(OutsideArea):
        linked.write_bytes(tmp_path / "ap" / "linked" / "ap-marks.json", b"no")
    assert list((tmp_path / "live").iterdir()) == []


def test_removing_is_for_the_cache_only(area, tmp_path):
    kept = tmp_path / "ap" / "data" / "a.json"
    area.write_bytes(kept, b"1")
    for remove in (area.remove_file, area.remove_tree):
        with pytest.raises(OutsideArea):
            remove(kept)
    with pytest.raises(OutsideArea):
        area.remove_tree(tmp_path / "ap" / "data")
    assert kept.read_bytes() == b"1"


def test_write_new_never_overwrites(area, tmp_path):
    path = tmp_path / "ap" / "data" / "Exports" / "A.xlsx"
    assert area.write_new(path, b"1").name == "A.xlsx"
    assert area.write_new(path, b"2").name == "A (2).xlsx"
    assert path.read_bytes() == b"1"


def test_a_locked_file_is_retried_then_said(area, tmp_path, monkeypatch):
    path = tmp_path / "ap" / "data" / "a.json"
    area.write_bytes(path, b"old")
    real, left = os.replace, [3]

    def held(a, b):
        if left[0]:
            left[0] -= 1
            raise PermissionError(13, "in use")
        real(a, b)

    monkeypatch.setattr(safe.os, "replace", held)
    area.write_bytes(path, b"new")
    assert path.read_bytes() == b"new"
    left[0] = 99
    with pytest.raises(FileBusy, match="in use"):
        area.write_bytes(path, b"newer")
    assert path.read_bytes() == b"new"
    assert [p.name for p in path.parent.iterdir()] == ["a.json"]  # no temporary file left


def test_read_steady_waits_for_a_whole_file(tmp_path):
    path = tmp_path / "a.txt"
    path.write_bytes(b"")
    sleeps = []

    def sleep(s):
        sleeps.append(s)
        path.write_bytes(b"half" if len(sleeps) == 1 else b"whole")

    data, _ = read_steady(path, "It", check=lambda b: b == b"whole", sleep=sleep)
    assert data == b"whole" and len(sleeps) == 2


def test_read_steady_says_what_is_wrong(tmp_path, monkeypatch):
    path = tmp_path / "a.txt"
    with pytest.raises(APError, match="It was not found"):
        read_steady(path, "It", sleep=lambda s: None)
    path.write_bytes(b"")
    with pytest.raises(FileBroken, match="is empty"):
        read_steady(path, "It", sleep=lambda s: None)

    def held(*a, **k):
        raise PermissionError(13, "in use")

    monkeypatch.setattr("builtins.open", held)
    with pytest.raises(FileBusy, match="is in use"):
        read_steady(path, "It", sleep=lambda s: None)
