"""Ledger: a run that stops halfway is finished by the next one, never done twice."""

import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest

from apagent.io.files import LocalFileStore
from apagent.ledger import (
    ActionNotVerifiedError,
    Ledger,
    LedgerConflictError,
    LedgerCorruptError,
)

WORKER = Path(__file__).with_name("ledger_worker.py")


class Killed(BaseException):
    """Stands in for the process dying: nothing after it runs."""


def clock():
    return datetime(2026, 11, 14, 9, 30, 0)


def open_ledger(tmp_path) -> Ledger:
    return Ledger(LocalFileStore(tmp_path), "ledger.jsonl", clock=clock)


def lines(tmp_path) -> list[dict]:
    text = (tmp_path / "ledger.jsonl").read_text(encoding="utf-8")
    return [json.loads(x) for x in text.splitlines() if x.strip()]


class Effect:
    """A fake file action that counts how often it really happened."""

    def __init__(self):
        self.times = 0
        self.in_place = False

    def do(self):
        self.times += 1
        self.in_place = True
        return {"bytes": 5}

    def verify(self):
        return self.in_place


def test_action_is_logged_before_and_after(tmp_path):
    led, fx = open_ledger(tmp_path), Effect()
    seen = []

    def do():
        seen.append([e["phase"] for e in lines(tmp_path)])
        return fx.do()

    out = led.run("stamp:1", "stamp", {"file": "a.pdf"}, do, fx.verify)
    assert (out.status, out.result) == ("done", {"bytes": 5})
    assert seen == [["intent"]]  # the intent was on disk before the action ran
    assert [(e["seq"], e["phase"], e["action"]) for e in lines(tmp_path)] == [
        (1, "intent", "stamp:1"),
        (2, "done", "stamp:1"),
    ]
    assert lines(tmp_path)[0]["params"] == {"file": "a.pdf"}


def test_done_action_is_never_repeated_even_after_reopening(tmp_path):
    fx = Effect()
    open_ledger(tmp_path).run("a", "k", {}, fx.do, fx.verify)
    out = open_ledger(tmp_path).run("a", "k", {}, fx.do, lambda: False)
    assert (out.status, out.result, fx.times) == ("skipped", {"bytes": 5}, 1)
    assert len(lines(tmp_path)) == 2


def test_killed_before_the_action_happened_is_redone_once(tmp_path):
    fx = Effect()

    def dies():
        raise Killed

    with pytest.raises(Killed):
        open_ledger(tmp_path).run("a", "k", {}, dies, fx.verify)
    led = open_ledger(tmp_path)
    assert [a.action_id for a in led.unfinished()] == ["a"]
    out = led.run("a", "k", {}, fx.do, fx.verify)
    assert (out.status, fx.times) == ("done", 1)
    assert led.unfinished() == []
    assert open_ledger(tmp_path).run("a", "k", {}, fx.do, fx.verify).status == "skipped"
    assert fx.times == 1


def test_killed_after_the_action_but_before_it_was_logged_is_not_redone(tmp_path):
    fx = Effect()

    def does_then_dies():
        fx.do()
        raise Killed

    with pytest.raises(Killed):
        open_ledger(tmp_path).run("a", "k", {}, does_then_dies, fx.verify)
    assert [e["phase"] for e in lines(tmp_path)] == ["intent"]
    out = open_ledger(tmp_path).run("a", "k", {}, fx.do, fx.verify)
    assert (out.status, fx.times) == ("recovered", 1)
    assert [e["phase"] for e in lines(tmp_path)] == ["intent", "done"]
    assert lines(tmp_path)[-1]["result"] == {"recovered": True}


def test_error_is_logged_as_failed_and_retried_next_run(tmp_path):
    fx = Effect()

    def boom():
        raise PermissionError("locked")

    with pytest.raises(PermissionError):
        open_ledger(tmp_path).run("a", "k", {}, boom, fx.verify)
    assert [e["phase"] for e in lines(tmp_path)] == ["intent", "failed"]
    assert "locked" in lines(tmp_path)[-1]["error"]
    led = open_ledger(tmp_path)
    assert led.status("a") == "failed"
    assert led.run("a", "k", {}, fx.do, fx.verify).status == "done"
    assert [e["phase"] for e in lines(tmp_path)] == ["intent", "failed", "intent", "done"]


def test_action_that_does_not_verify_is_never_marked_done(tmp_path):
    led = open_ledger(tmp_path)
    with pytest.raises(ActionNotVerifiedError):
        led.run("a", "k", {}, lambda: None, lambda: False)
    assert led.status("a") == "failed"
    assert [e["phase"] for e in lines(tmp_path)] == ["intent", "failed"]


def test_same_id_with_different_details_is_refused(tmp_path):
    led, fx = open_ledger(tmp_path), Effect()
    led.run("a", "stamp", {"file": "a.pdf"}, fx.do, fx.verify)
    with pytest.raises(LedgerConflictError):
        led.run("a", "stamp", {"file": "b.pdf"}, fx.do, fx.verify)
    with pytest.raises(LedgerConflictError):
        led.run("a", "move", {"file": "a.pdf"}, fx.do, fx.verify)
    assert fx.times == 1


def test_half_written_last_line_is_healed_and_action_recovered(tmp_path):
    fx = Effect()
    open_ledger(tmp_path).run("a", "k", {}, fx.do, fx.verify)
    # The process died while writing the "done" line of a second action.
    with (tmp_path / "ledger.jsonl").open("ab") as fh:
        fh.write(b'{"seq": 3, "at": "2026-11-14T09:30:00", "action": "b", "phase": "intent", '
                 b'"kind": "k", "params": {}}\n{"seq": 4, "at": "2026-11-14T09:3')
    fx_b = Effect()
    fx_b.in_place = True
    led = open_ledger(tmp_path)
    assert led.status("a") == "done"
    assert led.status("b") == "intent"
    assert led.run("b", "k", {}, fx_b.do, fx_b.verify).status == "recovered"
    assert fx_b.times == 0
    # Reopening works: the torn line is marked, later lines are intact.
    led = open_ledger(tmp_path)
    assert (led.status("a"), led.status("b")) == ("done", "done")
    phases = [e["phase"] for e in lines_tolerant(tmp_path)]
    assert phases == ["intent", "done", "intent", "TORN", "torn", "done"]


def test_half_written_intent_means_the_action_never_started(tmp_path):
    (tmp_path / "ledger.jsonl").write_bytes(b'{"seq": 1, "at": "2026-11-14T09:30:00", "acti')
    led, fx = open_ledger(tmp_path), Effect()
    assert led.status("a") is None
    assert led.run("a", "k", {}, fx.do, fx.verify).status == "done"
    assert open_ledger(tmp_path).status("a") == "done"


def test_complete_last_line_without_newline_is_kept(tmp_path):
    (tmp_path / "ledger.jsonl").write_bytes(
        b'{"seq": 1, "at": "2026-11-14T09:30:00", "action": "a", "phase": "intent", '
        b'"kind": "k", "params": {}}'
    )
    led, fx = open_ledger(tmp_path), Effect()
    assert led.status("a") == "intent"
    led.run("a", "k", {}, fx.do, fx.verify)
    assert open_ledger(tmp_path).status("a") == "done"


def test_damage_in_the_middle_stops_the_run(tmp_path):
    fx = Effect()
    led = open_ledger(tmp_path)
    led.run("a", "k", {}, fx.do, fx.verify)
    led.run("b", "k", {}, fx.do, fx.verify)
    path = tmp_path / "ledger.jsonl"
    rows = path.read_bytes().split(b"\n")
    rows[1] = rows[1][:20]
    damaged = tmp_path / "damaged"
    damaged.mkdir()
    (damaged / "ledger.jsonl").write_bytes(b"\n".join(rows))
    with pytest.raises(LedgerCorruptError):
        open_ledger(damaged)


def lines_tolerant(tmp_path) -> list[dict]:
    out = []
    for x in (tmp_path / "ledger.jsonl").read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(x))
        except json.JSONDecodeError:
            out.append({"phase": "TORN"})
    return out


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
