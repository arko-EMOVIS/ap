import json
from datetime import UTC, datetime, timedelta

import pytest

from ap.activity import NAME, Activity
from ap.errors import APError, FileBusy
from ap.io.safe import WriteArea


class Clock:
    at = datetime(2026, 12, 23, 9, 0, tzinfo=UTC)

    def __call__(self):
        Clock.at += timedelta(seconds=1)
        return Clock.at


@pytest.fixture
def log(tmp_path):
    data = tmp_path / "ap" / "AP Matching Data"
    data.mkdir(parents=True)
    area = WriteArea(tmp_path / "cache", data)
    return Activity(area, data, tmp_path / "cache" / "backups", now=Clock())


def test_newest_first_and_undo_once(log):
    seen = []
    log.undoers["thing"] = seen.append
    first = log.add("done", "One", {"do": "thing", "n": 1})
    log.add("export", "Two")
    assert [a.text for a in log.load()] == ["Two", "One"]
    assert log.undo(first.id).undone
    log.undo(first.id)
    assert seen == [{"do": "thing", "n": 1}]
    assert log.load()[1].undone


def test_of_two_at_the_same_moment_the_later_one_is_first(log):
    log.now = lambda: datetime(2026, 12, 23, 9, 0, tzinfo=UTC)
    for text in ("One", "Two", "Three"):
        log.add("done", text)
    assert [a.text for a in log.load()] == ["Three", "Two", "One"]


def test_what_has_no_undo_says_so(log):
    act = log.add("export", "Exported a file")
    with pytest.raises(APError, match="cannot be undone"):
        log.undo(act.id)
    with pytest.raises(APError):
        log.undo("0" * 16)


def test_a_failed_undo_can_be_tried_again(log):
    def no(_):
        raise APError("busy", "The file is in use.")

    log.undoers["thing"] = no
    act = log.add("line", "Gave a line away", {"do": "thing"})
    with pytest.raises(APError, match="in use"):
        log.undo(act.id)
    assert log.load()[0].undone is None


def test_a_locked_file_loses_nothing(log, monkeypatch):
    real = log.doc.update

    def busy(change):
        raise FileBusy("in use")

    monkeypatch.setattr(log.doc, "update", busy)
    log.add("done", "While locked")
    assert log.load()[0].text == "While locked"
    monkeypatch.setattr(log.doc, "update", real)
    log.add("done", "After")
    assert [a.text for a in log.load()] == ["After", "While locked"]
    assert NAME in str(log.doc.path) and "While locked" in log.doc.path.read_text()


def test_acts_older_than_a_year_go(log):
    log.add("done", "Old")
    Clock.at += timedelta(days=401)
    log.add("done", "New")
    assert [a.text for a in log.load()] == ["New"]


def test_the_newest_of_an_item_first(log):
    log.undoers["thing"] = lambda _: None
    first = log.add("done", "One", {"do": "thing", "key": "a"})
    other = log.add("done", "Other", {"do": "thing", "key": "b"})
    second = log.add("wrong", "Two", {"do": "thing", "key": "a"})
    with pytest.raises(APError, match="newer one first"):
        log.undo(first.id)
    assert log.undo(other.id).undone
    assert log.undo(second.id).undone and log.undo(first.id).undone


def test_onedrives_second_file_is_read(log):
    act = log.add("done", "Here")
    raw = json.loads(log.doc.path.read_text("utf-8"))
    theirs = {**raw["acts"][0], "id": "f" * 16, "text": "On the other PC"}
    raw["acts"] = [{**raw["acts"][0], "undone": raw["acts"][0]["at"]}, theirs]
    log.doc.path.with_name("ap-activity-PC2.json").write_text(json.dumps(raw), "utf-8")
    assert {a.text: bool(a.undone) for a in log.load()} == {"Here": True, "On the other PC": False}
    log.add("done", "Later")
    assert "On the other PC" in log.doc.path.read_text("utf-8") and act.id in str(log.load())
