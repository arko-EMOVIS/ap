"""The local file store: never overwrites, never leaves its root."""

import pytest

from apagent.io.files import FileBusyError, LocalFileStore, OutsideRootError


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
