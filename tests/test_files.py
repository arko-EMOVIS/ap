"""The local file store: never overwrites, never leaves its root."""

import os
import sys
from pathlib import Path

import pytest

from apagent.io.files import FileBusyError, LocalFileStore, NotALogError, OutsideRootError


def test_write_new_creates_folders_and_reads_back(tmp_path):
    store = LocalFileStore(tmp_path / "state & logs")
    store.write_new("questions/a.json", b"hello")
    assert store.read_bytes("questions/a.json") == b"hello"
    assert store.exists("questions/a.json")
    assert not store.exists("questions/b.json")


def test_write_new_never_overwrites(tmp_path):
    store = LocalFileStore(tmp_path)
    store.write_new("a.json", b"first")
    with pytest.raises(FileExistsError):
        store.write_new("a.json", b"second")
    with pytest.raises(FileExistsError):
        store.write_new("a.json", b"first")
    assert store.read_bytes("a.json") == b"first"


def test_append_adds_to_the_end(tmp_path):
    store = LocalFileStore(tmp_path)
    store.append_text("log.jsonl", "one\n")
    store.append_text("log.jsonl", "two\n")
    assert store.read_bytes("log.jsonl") == b"one\ntwo\n"


@pytest.mark.parametrize("bad", ["../x.json", "a/../../x.json", "C:/Windows/x.json", "/x.json"])
def test_paths_outside_the_root_are_refused(tmp_path, bad):
    store = LocalFileStore(tmp_path / "root")
    for call in (
        lambda: store.write_new(bad, b"x"),
        lambda: store.append_text(bad, "x"),
        lambda: store.read_bytes(bad),
        lambda: store.exists(bad),
    ):
        with pytest.raises(OutsideRootError):
            call()
    assert not (tmp_path / "x.json").exists()


def test_sibling_folder_with_same_prefix_is_outside(tmp_path):
    store = LocalFileStore(tmp_path / "root")
    with pytest.raises(OutsideRootError):
        store.write_new("../root copy/x.json", b"x")


def test_list_names_is_sorted_and_empty_for_a_missing_folder(tmp_path):
    store = LocalFileStore(tmp_path)
    assert store.list_names("answers", "*.json") == []
    for n in ("b.json", "a.json", "c.txt"):
        store.write_new(f"answers/{n}", b"x")
    assert store.list_names("answers", "*.json") == ["a.json", "b.json"]


def test_locked_file_is_retried_then_reported_busy(tmp_path, monkeypatch):
    store = LocalFileStore(tmp_path, retries=3, sleep=lambda s: None)
    store.write_new("a.json", b"data")
    calls = {"n": 0}
    real = type(tmp_path).read_bytes

    def flaky(self):
        calls["n"] += 1
        if calls["n"] < 3:
            raise PermissionError("locked by sync")
        return real(self)

    monkeypatch.setattr(type(tmp_path), "read_bytes", flaky)
    assert store.read_bytes("a.json") == b"data"

    def locked(self):
        raise PermissionError("locked by sync")

    monkeypatch.setattr(type(tmp_path), "read_bytes", locked)
    with pytest.raises(FileBusyError):
        store.read_bytes("a.json")


def test_only_log_files_can_be_added_to(tmp_path):
    store = LocalFileStore(tmp_path)
    store.write_new("questions/a.json", b"question")
    for path in ("questions/a.json", "notes.txt", "invoice.pdf"):
        with pytest.raises(NotALogError):
            store.append_text(path, "extra")
    assert store.read_bytes("questions/a.json") == b"question"
    assert not (tmp_path / "notes.txt").exists()


@pytest.mark.parametrize("bad", ["a.log:hidden", "C:x.log", "log.jsonl::$DATA"])
def test_colon_paths_are_refused(tmp_path, bad):
    store = LocalFileStore(tmp_path)
    store.append_text("a.log", "one\n")
    with pytest.raises(OutsideRootError):
        store.append_text(bad, "x")
    with pytest.raises(OutsideRootError):
        store.write_new(bad, b"x")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a.log"]


def test_root_check_ignores_upper_and_lower_case(tmp_path):
    (tmp_path / "Root").mkdir()
    store = LocalFileStore(tmp_path / "Root")
    store.write_new("a.json", b"x")
    other_case = LocalFileStore(Path(str(tmp_path / "Root").swapcase()))
    if other_case.exists("a.json"):  # only on a case-insensitive disk (Windows)
        assert other_case.read_bytes("a.json") == b"x"


@pytest.mark.parametrize("pattern", ["../*", "sub/*.json", "..\\*", "*/../../*"])
def test_list_pattern_cannot_leave_the_folder(tmp_path, pattern):
    store = LocalFileStore(tmp_path / "root")
    (tmp_path / "outside.json").write_bytes(b"x")
    store.write_new("answers/a.json", b"x")
    with pytest.raises(OutsideRootError):
        store.list_names("answers", pattern)


@pytest.mark.skipif(sys.platform != "win32", reason="junctions are a Windows feature")
def test_junction_leading_out_of_the_root_is_refused(tmp_path):
    import _winapi

    root, outside = tmp_path / "root", tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    (outside / "victim.log").write_bytes(b"LIVE")
    _winapi.CreateJunction(str(outside), str(root / "link"))
    store = LocalFileStore(root)
    for call in (
        lambda: store.append_text("link/victim.log", "+APPENDED"),
        lambda: store.read_bytes("link/victim.log"),
        lambda: store.write_new("link/new.json", b"x"),
        lambda: store.exists("link/victim.log"),
        lambda: store.list_names("link", "*"),
    ):
        with pytest.raises(OutsideRootError):
            call()
    assert (outside / "victim.log").read_bytes() == b"LIVE"
    assert [p.name for p in outside.iterdir()] == ["victim.log"]


def test_locked_file_is_retried_for_writes_too(tmp_path, monkeypatch):
    store = LocalFileStore(tmp_path, retries=3, sleep=lambda s: None)
    store.append_text("a.log", "one\n")
    real = Path.open
    calls = {"n": 0}

    def flaky(self, *args, **kwargs):
        calls["n"] += 1
        if calls["n"] < 3:
            raise PermissionError("locked by sync")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", flaky)
    store.append_text("a.log", "two\n")
    calls["n"] = -10
    with pytest.raises(FileBusyError):
        store.write_new("b.json", b"x")
    monkeypatch.setattr(Path, "open", real)
    assert store.read_bytes("a.log") == b"one\ntwo\n"
    assert not store.exists("b.json")


def test_list_tree_is_recursive_relative_sorted_and_empty_for_a_missing_folder(tmp_path):
    store = LocalFileStore(tmp_path)
    assert store.list_tree("nothing") == []
    for n in ("b/z.pdf", "a.pdf", "b/c/d.PDF", "b/y.txt"):
        store.write_new(f"top & more/{n}", b"x")
    store.write_new("other/e.pdf", b"x")
    assert store.list_tree("top & more") == [
        "top & more/a.pdf",
        "top & more/b/c/d.PDF",
        "top & more/b/y.txt",
        "top & more/b/z.pdf",
    ]


def test_list_tree_refuses_a_folder_outside_the_root(tmp_path):
    store = LocalFileStore(tmp_path / "root")
    with pytest.raises(OutsideRootError):
        store.list_tree("../elsewhere")


def test_list_tree_reads_no_file_contents(tmp_path, monkeypatch):
    store = LocalFileStore(tmp_path)
    store.write_new("f/a.pdf", b"x")

    def boom(self, *a, **k):
        raise AssertionError("a file was opened")

    monkeypatch.setattr(Path, "open", boom)
    monkeypatch.setattr(Path, "read_bytes", boom)
    assert store.list_tree("f") == ["f/a.pdf"]


def test_list_tree_does_not_follow_a_link_out_of_the_root(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.pdf").write_bytes(b"x")
    root = tmp_path / "root"
    (root / "f").mkdir(parents=True)
    (root / "f" / "mine.pdf").write_bytes(b"x")
    try:
        (root / "f" / "link").symlink_to(outside, target_is_directory=True)
        (root / "f" / "filelink.pdf").symlink_to(outside / "secret.pdf")
    except (OSError, NotImplementedError):
        pytest.skip("this machine does not allow links")
    assert LocalFileStore(root).list_tree("f") == ["f/mine.pdf"]


def test_list_tree_does_not_loop_on_a_link_back_into_the_root(tmp_path):
    root = tmp_path / "root"
    (root / "f" / "sub").mkdir(parents=True)
    (root / "f" / "sub" / "a.pdf").write_bytes(b"x")
    try:
        (root / "f" / "sub" / "back").symlink_to(root / "f", target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("this machine does not allow links")
    assert LocalFileStore(root).list_tree("f") == ["f/sub/a.pdf"]


def test_list_tree_that_cannot_list_a_subfolder_says_busy_not_empty(tmp_path, monkeypatch):
    store = LocalFileStore(tmp_path)
    store.write_new("f/sub/a.pdf", b"x")
    real = os.scandir

    def locked(path):
        if str(path).endswith("sub"):
            raise PermissionError("locked")
        return real(path)

    monkeypatch.setattr(os, "scandir", locked)
    with pytest.raises(FileBusyError):
        store.list_tree("f")


def test_a_store_that_may_not_make_folders_never_makes_one(tmp_path):
    store = LocalFileStore(tmp_path, make_folders=False)
    (tmp_path / "there").mkdir()
    store.write_new("there/a.pdf", b"x")
    assert store.read_bytes("there/a.pdf") == b"x"
    with pytest.raises(FileNotFoundError):
        store.write_new("missing/a.pdf", b"x")
    with pytest.raises(FileNotFoundError):
        store.append_text("missing/a.log", "x")
    assert not (tmp_path / "missing").exists()
    # the default still makes them
    LocalFileStore(tmp_path).write_new("made/a.pdf", b"x")
    assert (tmp_path / "made" / "a.pdf").exists()


def test_is_dir_tells_a_folder_from_a_file_or_nothing(tmp_path):
    store = LocalFileStore(tmp_path)
    store.write_new("d/a.pdf", b"x")
    assert store.is_dir("d")
    assert not store.is_dir("d/a.pdf")
    assert not store.is_dir("nothing")
    with pytest.raises(OutsideRootError):
        store.is_dir("../x")


def test_list_dirs_names_only_the_folders_directly_inside(tmp_path):
    store = LocalFileStore(tmp_path)
    store.write_new("Vendors/Acme & Sons, Inc/2026/a.pdf", b"x")
    store.write_new("Vendors/O'Neil (US)/b.pdf", b"x")
    store.write_new("Vendors/loose.pdf", b"x")
    assert store.list_dirs("Vendors") == ["Acme & Sons, Inc", "O'Neil (US)"]
    assert store.list_dirs("Vendors/loose.pdf") == []
    assert store.list_dirs("nothing here") == []


def test_list_dirs_refuses_paths_outside_the_root(tmp_path):
    store = LocalFileStore(tmp_path / "root")
    with pytest.raises(OutsideRootError):
        store.list_dirs("../x")
