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
