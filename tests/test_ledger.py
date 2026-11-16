"""Ledger: a run that stops halfway is finished by the next one, never done twice."""

import json
import os
import subprocess
import sys
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from apagent.io.files import FileBusyError, LocalFileStore
from apagent.ledger import (
    ABSENT,
    PRESENT,
    UNCLEAR,
    ActionBlockedError,
    ActionNotVerifiedError,
    Ledger,
    LedgerConflictError,
    LedgerCorruptError,
    LedgerUnavailableError,
)

WORKER = Path(__file__).with_name("ledger_worker.py")
INTENT_B = (
    b'{"seq": 3, "at": "2026-11-14T09:30:00", "action": "b", "phase": "intent", '
    b'"kind": "k", "params": {}}'
)


class Killed(BaseException):
    """Stands in for the process dying: nothing after it runs."""


def clock():
    return datetime(2026, 11, 14, 9, 30, 0)


def open_ledger(tmp_path) -> Ledger:
    return Ledger(LocalFileStore(tmp_path), "ledger.jsonl", clock=clock)


def lines(tmp_path) -> list[dict]:
    out = []
    for x in (tmp_path / "ledger.jsonl").read_text(encoding="utf-8").splitlines():
        if not x.strip():
            continue
        try:
            out.append(json.loads(x))
        except json.JSONDecodeError:
            out.append({"phase": "TORN"})
    return out


def phases(tmp_path) -> list[str]:
    return [e["phase"] for e in lines(tmp_path)]


class Effect:
    """A fake file action that counts how often it really happened."""

    def __init__(self, state=ABSENT, becomes=PRESENT):
        self.times = 0
        self.state = state
        self.becomes = becomes

    def do(self):
        self.times += 1
        self.state = self.becomes
        return {"bytes": 5}

    def check(self):
        return self.state


def test_action_is_logged_before_and_after(tmp_path):
    led, fx = open_ledger(tmp_path), Effect()
    seen = []

    def do():
        seen.append(phases(tmp_path))
        return fx.do()

    out = led.run("stamp:1", "stamp", {"file": "a.pdf"}, do, fx.check)
    assert (out.status, out.result) == ("done", {"bytes": 5})
    assert seen == [["intent"]]  # the intent was on disk before the action ran
    assert [(e["seq"], e["phase"], e["action"]) for e in lines(tmp_path)] == [
        (1, "intent", "stamp:1"),
        (2, "done", "stamp:1"),
    ]
    assert lines(tmp_path)[0]["params"] == {"file": "a.pdf"}


def test_intent_is_flushed_to_disk_before_the_action_runs(tmp_path, monkeypatch):
    synced = []
    real = os.fsync
    monkeypatch.setattr(os, "fsync", lambda fd: (synced.append(1), real(fd))[1])
    led, fx = open_ledger(tmp_path), Effect()
    at_do = []

    def do():
        at_do.append(len(synced))
        return fx.do()

    led.run("a", "k", {}, do, fx.check)
    assert at_do == [1] and len(synced) == 2


def test_done_action_is_never_repeated_even_after_reopening(tmp_path):
    fx = Effect()
    open_ledger(tmp_path).run("a", "k", {}, fx.do, fx.check)
    fx.state = ABSENT  # even if the file has since been moved on
    out = open_ledger(tmp_path).run("a", "k", {}, fx.do, fx.check)
    assert (out.status, out.result, fx.times) == ("skipped", {"bytes": 5}, 1)
    assert len(lines(tmp_path)) == 2


def test_numbering_continues_after_reopening(tmp_path):
    fx = Effect()
    open_ledger(tmp_path).run("a", "k", {}, fx.do, fx.check)
    open_ledger(tmp_path).run("b", "k", {}, Effect().do, Effect(PRESENT).check)
    assert [e["seq"] for e in lines(tmp_path)] == [1, 2, 3, 4]


def test_killed_before_the_action_happened_is_redone_once(tmp_path):
    fx = Effect()

    def dies():
        raise Killed

    with pytest.raises(Killed):
        open_ledger(tmp_path).run("a", "k", {}, dies, fx.check)
    led = open_ledger(tmp_path)
    assert [a.action_id for a in led.unfinished()] == ["a"]
    out = led.run("a", "k", {}, fx.do, fx.check)
    assert (out.status, fx.times) == ("done", 1)
    assert led.unfinished() == []
    assert open_ledger(tmp_path).run("a", "k", {}, fx.do, fx.check).status == "skipped"
    assert fx.times == 1


def test_killed_after_the_action_but_before_it_was_logged_is_not_redone(tmp_path):
    fx = Effect()

    def does_then_dies():
        fx.do()
        raise Killed

    with pytest.raises(Killed):
        open_ledger(tmp_path).run("a", "k", {}, does_then_dies, fx.check)
    assert phases(tmp_path) == ["intent"]
    out = open_ledger(tmp_path).run("a", "k", {}, fx.do, fx.check)
    assert (out.status, fx.times) == ("recovered", 1)
    assert phases(tmp_path) == ["intent", "done"]
    assert lines(tmp_path)[-1]["result"] == {"recovered": True}


def test_error_before_anything_happened_is_logged_and_retried_next_run(tmp_path):
    fx = Effect()

    def boom():
        raise PermissionError("locked")

    with pytest.raises(PermissionError):
        open_ledger(tmp_path).run("a", "k", {}, boom, fx.check)
    assert phases(tmp_path) == ["intent", "failed"]
    assert "locked" in lines(tmp_path)[-1]["error"]
    led = open_ledger(tmp_path)
    assert led.status("a") == "failed"
    assert led.run("a", "k", {}, fx.do, fx.check).status == "done"
    assert phases(tmp_path) == ["intent", "failed", "intent", "done"]


@pytest.mark.parametrize("left_behind", [UNCLEAR, ABSENT])
def test_action_that_does_not_come_out_right_is_never_marked_done(tmp_path, left_behind):
    led, fx = open_ledger(tmp_path), Effect(becomes=left_behind)
    with pytest.raises(ActionNotVerifiedError):
        led.run("a", "k", {}, fx.do, fx.check)
    assert led.status("a") == "failed"
    assert phases(tmp_path) == ["intent", "failed"]


def test_action_that_went_wrong_halfway_is_not_done_again_on_top(tmp_path):
    # A stamp that landed in the wrong place must not be stamped over next run.
    fx = Effect(becomes=UNCLEAR)
    with pytest.raises(ActionNotVerifiedError):
        open_ledger(tmp_path).run("a", "k", {}, fx.do, fx.check)
    for _ in range(3):
        led = open_ledger(tmp_path)
        with pytest.raises(ActionBlockedError):
            led.run("a", "k", {}, fx.do, fx.check)
        assert led.status("a") == "blocked"
    assert fx.times == 1
    assert phases(tmp_path) == ["intent", "failed", "blocked"]  # logged once, not every run
    # A person fixes the file: the next run sees it finished and closes it.
    fx.state = PRESENT
    assert open_ledger(tmp_path).run("a", "k", {}, fx.do, fx.check).status == "recovered"
    assert fx.times == 1


def test_error_raised_halfway_through_is_blocked_next_run(tmp_path):
    fx = Effect()

    def half():
        fx.state = UNCLEAR
        raise OSError("disk full")

    with pytest.raises(OSError):
        open_ledger(tmp_path).run("a", "k", {}, half, fx.check)
    with pytest.raises(ActionBlockedError):
        open_ledger(tmp_path).run("a", "k", {}, fx.do, fx.check)
    assert fx.times == 0


def test_unknown_action_already_in_place_is_not_done_again(tmp_path):
    # The ledger was lost, or the file was put there by hand.
    led, fx = open_ledger(tmp_path), Effect(state=PRESENT)
    assert led.run("a", "k", {}, fx.do, fx.check).status == "recovered"
    assert fx.times == 0
    assert phases(tmp_path) == ["intent", "done"]
    assert open_ledger(tmp_path).status("a") == "done"


def test_unknown_action_with_something_unexpected_in_place_is_blocked(tmp_path):
    led, fx = open_ledger(tmp_path), Effect(state=UNCLEAR)
    with pytest.raises(ActionBlockedError):
        led.run("a", "k", {"file": "a.pdf"}, fx.do, fx.check)
    assert fx.times == 0
    assert phases(tmp_path) == ["blocked"]
    again = open_ledger(tmp_path)
    assert [(a.action_id, a.phase, a.params) for a in again.unfinished()] == [
        ("a", "blocked", {"file": "a.pdf"})
    ]


@pytest.mark.parametrize("answer", [True, False, None, "yes", 1])
def test_check_must_answer_with_one_of_the_three_states(tmp_path, answer):
    led, fx = open_ledger(tmp_path), Effect()
    with pytest.raises(TypeError):
        led.run("a", "k", {}, fx.do, lambda: answer)
    assert fx.times == 0 and not (tmp_path / "ledger.jsonl").exists()


def test_same_id_with_different_details_is_refused(tmp_path):
    led, fx = open_ledger(tmp_path), Effect()
    led.run("a", "stamp", {"file": "a.pdf"}, fx.do, fx.check)
    with pytest.raises(LedgerConflictError):
        led.run("a", "stamp", {"file": "b.pdf"}, fx.do, fx.check)
    with pytest.raises(LedgerConflictError):
        led.run("a", "move", {"file": "a.pdf"}, fx.do, fx.check)
    assert fx.times == 1


def test_details_are_copied_and_must_be_plain_data(tmp_path):
    led, fx = open_ledger(tmp_path), Effect()

    def dies():
        raise Killed

    params = {"file": "a.pdf"}
    with pytest.raises(Killed):
        led.run("a", "k", params, dies, fx.check)
    params["file"] = "changed later.pdf"
    assert led.run("a", "k", {"file": "a.pdf"}, fx.do, fx.check).status == "done"
    for bad in ({"amount": Decimal("1.00")}, {"day": date(2026, 1, 1)}, {"path": Path("x")}):
        with pytest.raises(TypeError):
            led.run("b", "k", bad, fx.do, fx.check)
    assert led.status("b") is None and fx.times == 1


# --- a damaged or unreadable ledger file ---------------------------------------


def test_half_written_last_line_is_healed_and_action_recovered(tmp_path):
    fx = Effect()
    open_ledger(tmp_path).run("a", "k", {}, fx.do, fx.check)
    # The process died while writing the "done" line of a second action.
    with (tmp_path / "ledger.jsonl").open("ab") as fh:
        fh.write(INTENT_B + b'\n{"seq": 4, "at": "2026-11-14T09:3')
    fx_b = Effect(state=PRESENT)
    led = open_ledger(tmp_path)
    assert (led.status("a"), led.status("b")) == ("done", "intent")
    assert led.run("b", "k", {}, fx_b.do, fx_b.check).status == "recovered"
    assert fx_b.times == 0
    # Reopening works: the torn line is marked, later lines are intact.
    led = open_ledger(tmp_path)
    assert (led.status("a"), led.status("b")) == ("done", "done")
    assert phases(tmp_path) == ["intent", "done", "intent", "TORN", "torn", "done"]


def test_half_written_intent_means_the_action_never_started(tmp_path):
    (tmp_path / "ledger.jsonl").write_bytes(b'{"seq": 1, "at": "2026-11-14T09:30:00", "acti')
    led, fx = open_ledger(tmp_path), Effect()
    assert led.status("a") is None
    assert led.run("a", "k", {}, fx.do, fx.check).status == "done"
    assert open_ledger(tmp_path).status("a") == "done"


def test_complete_last_line_without_newline_is_kept(tmp_path):
    (tmp_path / "ledger.jsonl").write_bytes(INTENT_B)
    led, fx = open_ledger(tmp_path), Effect()
    assert led.status("b") == "intent"
    led.run("b", "k", {}, fx.do, fx.check)
    assert open_ledger(tmp_path).status("b") == "done"


def test_ledger_cut_off_at_any_point_never_repeats_an_action(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    led = open_ledger(src)
    for name in ("a", "b", "c"):
        fx = Effect()
        led.run(name, "k", {"file": f"{name} é.pdf"}, fx.do, fx.check)
    whole = (src / "ledger.jsonl").read_bytes()
    for cut in range(1, len(whole)):
        folder = tmp_path / f"cut{cut}"
        folder.mkdir()
        (folder / "ledger.jsonl").write_bytes(whole[:cut])
        led = open_ledger(folder)
        for name in ("a", "b", "c"):
            before = led.status(name)
            # The files are in fact there: whatever the ledger lost, nothing is redone.
            fx = Effect(state=PRESENT)
            out = led.run(name, "k", {"file": f"{name} é.pdf"}, fx.do, fx.check)
            assert fx.times == 0, (cut, name)
            assert out.status == ("skipped" if before == "done" else "recovered"), (cut, name)
        again = open_ledger(folder)
        assert [again.status(n) for n in ("a", "b", "c")] == ["done"] * 3, cut


def test_damage_in_the_middle_stops_the_run(tmp_path):
    led = open_ledger(tmp_path)
    led.run("a", "k", {}, Effect().do, Effect(PRESENT).check)
    led.run("b", "k", {}, Effect().do, Effect(PRESENT).check)
    rows = (tmp_path / "ledger.jsonl").read_bytes().split(b"\n")
    rows[1] = rows[1][:20]
    damaged = tmp_path / "damaged"
    damaged.mkdir()
    (damaged / "ledger.jsonl").write_bytes(b"\n".join(rows))
    with pytest.raises(LedgerCorruptError):
        open_ledger(damaged)


@pytest.mark.parametrize(
    "content",
    [
        # "done" for an action that was never started
        b'{"seq": 1, "at": "x", "action": "a", "phase": "done"}\n',
        # the same line number twice
        INTENT_B + b"\n" + INTENT_B + b"\n",
    ],
)
def test_ledger_that_does_not_add_up_stops_the_run(tmp_path, content):
    (tmp_path / "ledger.jsonl").write_bytes(content)
    with pytest.raises(LedgerCorruptError):
        open_ledger(tmp_path)


def test_done_stays_done_whatever_is_written_after_it(tmp_path):
    fx = Effect()
    open_ledger(tmp_path).run("a", "k", {}, fx.do, fx.check)
    with (tmp_path / "ledger.jsonl").open("ab") as fh:  # as a second, overlapping run would
        fh.write(b'{"seq": 3, "at": "x", "action": "a", "phase": "intent", "kind": "k", '
                 b'"params": {}}\n{"seq": 4, "at": "x", "action": "a", "phase": "failed"}\n')
    led = open_ledger(tmp_path)
    assert led.status("a") == "done"
    assert led.run("a", "k", {}, fx.do, fx.check).status == "skipped"
    assert fx.times == 1


def test_empty_ledger_file_is_not_taken_for_a_fresh_start(tmp_path):
    # A zero-byte file is a sync placeholder, not "nothing was ever done".
    (tmp_path / "ledger.jsonl").write_bytes(b"")
    with pytest.raises(LedgerUnavailableError):
        open_ledger(tmp_path)
    assert (tmp_path / "ledger.jsonl").read_bytes() == b""


def test_locked_ledger_file_stops_the_run(tmp_path, monkeypatch):
    open_ledger(tmp_path).run("a", "k", {}, Effect().do, Effect(PRESENT).check)

    def locked(self, path):
        raise FileBusyError(path)

    monkeypatch.setattr(LocalFileStore, "read_bytes", locked)
    with pytest.raises(LedgerUnavailableError):
        open_ledger(tmp_path)


def test_ledger_saved_with_a_byte_order_mark_still_reads(tmp_path):
    open_ledger(tmp_path).run("a", "k", {}, Effect().do, Effect(PRESENT).check)
    path = tmp_path / "ledger.jsonl"
    path.write_bytes(b"\xef\xbb\xbf" + path.read_bytes())
    assert open_ledger(tmp_path).status("a") == "done"


def test_after_a_failed_ledger_write_nothing_more_is_done(tmp_path, monkeypatch):
    led, fx = open_ledger(tmp_path), Effect()
    led.run("a", "k", {}, fx.do, fx.check)
    real = LocalFileStore.append_text

    def half_then_fail(self, path, text):
        real(self, path, text[: len(text) // 2])
        raise OSError("disk full")

    monkeypatch.setattr(LocalFileStore, "append_text", half_then_fail)
    fx_b = Effect()
    with pytest.raises(OSError):
        led.run("b", "k", {}, fx_b.do, fx_b.check)
    monkeypatch.setattr(LocalFileStore, "append_text", real)
    fx_c = Effect()
    with pytest.raises(LedgerUnavailableError):
        led.run("c", "k", {}, fx_c.do, fx_c.check)
    assert (fx_b.times, fx_c.times) == (0, 0)
    # The next run heals the half line and carries on.
    led = open_ledger(tmp_path)
    assert (led.status("a"), led.status("b")) == ("done", None)
    assert led.run("b", "k", {}, fx_b.do, fx_b.check).status == "done"
    assert open_ledger(tmp_path).status("b") == "done"


# --- A real process killed halfway (os._exit, no cleanup) ---------------------


def run_worker(folder: Path, kill_at: str = "") -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(WORKER), str(folder), kill_at],
        capture_output=True, text=True, timeout=60, check=False,
    )


@pytest.mark.parametrize(
    ("kill_at", "second_run"),
    [
        # Killed after file 2 was written but before the ledger said "done".
        ("after-effect:2", "1=skipped 2=recovered 3=done 4=done"),
        # Killed after the ledger said "about to", before file 2 was written.
        ("before-effect:2", "1=skipped 2=done 3=done 4=done"),
        # Killed right after "done" was logged.
        ("after-done:2", "1=skipped 2=skipped 3=done 4=done"),
    ],
)
def test_process_killed_halfway_is_finished_by_the_next_run(tmp_path, kill_at, second_run):
    first = run_worker(tmp_path, kill_at)
    assert first.returncode == 9, first.stderr
    assert not (tmp_path / "out" / "3.txt").exists()

    second = run_worker(tmp_path)
    assert second.returncode == 0, second.stderr
    assert second.stdout.strip() == second_run

    # Every file exists exactly once with the right content; none was written twice.
    for n in (1, 2, 3, 4):
        assert (tmp_path / "out" / f"{n}.txt").read_text() == f"file {n}"
    writes = (tmp_path / "writes.log").read_text().split()
    assert sorted(writes) == ["1", "2", "3", "4"]

    third = run_worker(tmp_path)
    assert third.stdout.strip() == "1=skipped 2=skipped 3=skipped 4=skipped"
    assert sorted((tmp_path / "writes.log").read_text().split()) == ["1", "2", "3", "4"]


def test_action_returns_a_copy_of_what_the_ledger_holds(tmp_path):
    ledger = open_ledger(tmp_path)
    assert ledger.action("a") is None
    fx = Effect()
    ledger.run("a", "k", {"path": "x"}, lambda: {**fx.do(), "size": 3}, fx.check)
    got = ledger.action("a")
    assert (got.kind, got.params, got.phase, got.result, got.error) == (
        "k", {"path": "x"}, "done", {"bytes": 5, "size": 3}, None
    )
    got.params["path"] = "changed"
    got.phase = "failed"
    again = ledger.action("a")
    assert again.params == {"path": "x"} and again.phase == "done"
    assert open_ledger(tmp_path).action("a").phase == "done"


def test_actions_lists_copies_of_one_kind_in_ledger_order(tmp_path):
    ledger = open_ledger(tmp_path)
    for name, kind in (("b", "k"), ("a", "other"), ("c", "k")):
        fx = Effect()
        ledger.run(name, kind, {"n": name}, fx.do, fx.check)
    got = ledger.actions("k")
    assert [a.action_id for a in got] == ["b", "c"]
    assert ledger.actions("none") == []
    got[0].params["n"] = "changed"
    assert ledger.actions("k")[0].params == {"n": "b"}
