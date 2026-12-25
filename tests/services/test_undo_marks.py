"""Undo of marks: the way back is one step at a time, and never takes more than its own."""

import json
import os
from datetime import timedelta

import pytest

from ap.errors import APError, FileBusy
from tests.services.conftest import KEY, NOW, save_workbook


class Clock:
    def __init__(self):
        self.t = NOW

    def __call__(self):
        self.t += timedelta(minutes=1)
        return self.t


@pytest.fixture
def ws(make_ws):
    ws = make_ws(now=Clock())
    ws.refresh_now()
    return ws


def state(ws):
    mark = ws.current_marks().get(KEY)
    return (mark.status, mark.note) if mark else None


@pytest.mark.parametrize("second", [("wrong", "x"), ("done", "")])
def test_two_marks_go_back_one_at_a_time(ws, second):
    first, last = ws.mark(KEY, "done", "")[1], ws.mark(KEY, *second)[1]
    ws.activity.undo(last.id)
    assert state(ws) == ("done", "")
    ws.activity.undo(first.id)
    assert state(ws) is None


def test_the_middle_one_waits_for_the_newest(ws):
    ws.mark(KEY, "done", "")
    middle, last = ws.mark(KEY, "wrong", "x")[1], ws.mark(KEY, "done", "")[1]
    with pytest.raises(APError, match="newer one first"):
        ws.activity.undo(middle.id)
    ws.activity.undo(last.id)
    assert state(ws) == ("wrong", "x")


def type_in(ws, root, status, note="", read=True):
    book = root / "AP Matching.xlsx"
    save_workbook(
        book, marks=[(KEY, status, note)], keys=[KEY], state={"run": "2026-12-22", "wrong_keys": []}
    )
    at = (ws.now() + timedelta(minutes=5)).timestamp()
    os.utime(book, (at, at))
    ws.now.t += timedelta(minutes=10)
    if read:
        ws.refresh_now()


@pytest.mark.parametrize("read", [True, False])
def test_a_mark_typed_in_the_workbook_since_stays(ws, root, read):
    act = ws.mark(KEY, "done", "")[1]
    type_in(ws, root, "Wrong", "their reason", read=read)
    ws.activity.undo(act.id)
    ws.refresh_now()
    assert state(ws) == ("wrong", "their reason")
    assert ws.marks.still_wrong({KEY: (ws.now() - timedelta(minutes=30)).isoformat()}) or not read


def test_a_mark_typed_since_beats_the_one_before(ws, root):
    ws.mark(KEY, "emailed", "")
    act = ws.mark(KEY, "done", "")[1]
    type_in(ws, root, "Wrong", "no")
    ws.activity.undo(act.id)
    assert state(ws) == ("wrong", "no")


def test_a_mark_that_was_in_the_workbook_all_along_is_not_since(ws, root):
    type_in(ws, root, "Emailed")
    ws.mark(KEY, "done", "")
    last = ws.mark(KEY, "wrong", "x")[1]
    ws.activity.undo(last.id)
    assert state(ws)[0] == "done"


def test_undoing_wrong_forgets_what_claude_learned(ws):
    act = ws.mark(KEY, "wrong", "x")[1]
    learned = ws.now().isoformat()
    ws.activity.undo(act.id)
    assert state(ws) is None and not ws.marks.still_wrong({KEY: learned})


def test_undo_while_the_history_is_locked_does_not_stick(ws, monkeypatch):
    first, last = ws.mark(KEY, "done", "")[1], ws.mark(KEY, "wrong", "x")[1]
    real = ws.activity.doc.update

    def busy(change):
        raise FileBusy("in use")

    monkeypatch.setattr(ws.activity.doc, "update", busy)
    assert ws.activity.undo(last.id).undone
    ws.activity.undo(first.id)
    assert state(ws) is None
    monkeypatch.setattr(ws.activity.doc, "update", real)
    ws.activity.add("export", "Later")
    raw = json.loads(ws.activity.doc.path.read_text("utf-8"))
    assert [bool(x["undone"]) for x in raw["acts"]] == [True, True, False]


def test_a_mark_made_elsewhere_since_stays(ws):
    act = ws.mark(KEY, "done", "")[1]
    ws.marks.set(KEY, "wrong", "other window")
    with pytest.raises(APError, match="marked again"):
        ws.activity.undo(act.id)
    assert state(ws) == ("wrong", "other window")


def test_put_back_closes_its_acts(ws):
    ws.mark(KEY, "done", "")
    ws.clear_mark(KEY)
    assert all(a.undone for a in ws.activity.load())
