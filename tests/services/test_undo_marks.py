"""Undo of marks: the way back is one step at a time, and never takes more than its own."""

import os
from datetime import timedelta

import pytest

from ap.errors import APError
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


def test_a_mark_typed_in_the_workbook_since_stays(ws, root):
    act = ws.mark(KEY, "done", "")[1]
    book = root / "AP Matching.xlsx"
    save_workbook(
        book, marks=[(KEY, "Wrong", "their reason")], keys=[KEY],
        state={"run": "2026-12-22", "wrong_keys": []},
    )  # fmt: skip
    at = (ws.now() + timedelta(minutes=5)).timestamp()
    os.utime(book, (at, at))
    ws.now.t += timedelta(minutes=10)
    ws.refresh_now()
    ws.activity.undo(act.id)
    assert state(ws) == ("wrong", "their reason")
    ws.refresh_now()
    assert state(ws) == ("wrong", "their reason")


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
