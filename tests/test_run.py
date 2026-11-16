"""``apagent run``: the order of the steps, the stops, the lock, trial versus real run.

Every step is a fake; nothing reads a real folder. Only the run's own record (runs.jsonl) and
the report file are written, into a temporary state folder."""

import contextlib
import os
import subprocess
import sys
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

import apagent
from apagent import cli_run
from apagent.io.files import LocalFileStore
from apagent.io.run_lock import RunLockedError, run_lock
from apagent.report import StepOutcome
from apagent.review_items import ForYouItem
from apagent.run import (
    EXIT_FAILED,
    EXIT_OK,
    EXIT_QUESTIONS,
    EXIT_REFUSED,
    ExceptionStage,
    StepResult,
    Steps,
    call_review,
    read_events,
    run_all,
    save_report,
)
from apagent.run_rules import RunRules, load_run_rules

NOW = datetime(2026, 11, 16, 9, 30, tzinfo=UTC)
TODAY = date(2026, 11, 16)
CFG = "config-not-used.toml"
RULES = RunRules(ready_status="Ready", runs_file="runs.jsonl",
                 reports_folder="reports")


def item(source="sweep", text="look"):
    return ForYouItem(source=source, kind="k", company="1391", subject="S", text=text)


class Fake:
    """Records every call (name and the write / today it was given) in order."""

    def __init__(self, *, waiting=0, fail=None, exceptions=None, items=True):
        self.calls: list[tuple] = []
        self.waiting, self.fail, self.exceptions = waiting, fail, exceptions
        self.items = items
        self.review_kwargs: dict = {}

    def _do(self, name, *args, **facts):
        self.calls.append((name, *args))
        if self.fail == name:
            raise RuntimeError(f"{name} blew up")
        return StepResult(
            summary=f"{name} done", facts=facts,
            items=(item(name),) if self.items and name in ("stamp", "moves", "sweep") else (),
        )

    def steps(self) -> Steps:
        def questions(cfg):
            self.calls.append(("questions",))
            if self.fail == "questions":
                raise RuntimeError("questions blew up")
            return StepResult(summary="asked", facts={"waiting_questions": self.waiting,
                                                      "questions_dir": "_agent\\questions"})

        def exceptions(cfg, today):
            self.calls.append(("exceptions", today))
            if self.fail == "exceptions":
                raise RuntimeError("exceptions blew up")
            return self.exceptions

        def review(cfg, today, extra_items=(), log_lines=(), **kw):
            self.calls.append(("review", today))
            if self.fail == "review":
                raise RuntimeError("review blew up")
            self.review_kwargs = {"extra_items": tuple(extra_items),
                                  "log_lines": tuple(log_lines), **kw}
            return "BOOK"

        def write_book(book, cfg):
            self.calls.append(("write_book", book))
            return "AP Review 2026.xlsx"

        def book_counts(book):
            return {"new_rows": 4, "updates": 2, "chase_rows": 1, "for_you_rows": 3,
                    "for_you_by_source": {"sweep": 2, "stamp": 1}}

        def export_lines(cfg, today):
            self.calls.append(("export_lines", today))
            return ["PO list: saved 2026-11-16 08:00", "All from 2026-11-16: yes"]

        return Steps(
            keep=lambda cfg: self._do("collect"),
            questions=questions,
            checks=lambda cfg: self._do("checks", documents=7),
            filing=lambda cfg, write: self._do("filing", write),
            stamp=lambda cfg, write: self._do("stamp", write, stamped=2, would_stamp=2),
            moves=lambda cfg, write: self._do("moves", write, moves_by_company={"1391": 3}),
            sweep=lambda cfg: self._do("sweep"),
            folders=lambda cfg: self._do("folders"),
            exceptions=exceptions,
            review=review,
            book_counts=book_counts,
            write_book=write_book,
            ready_rows=lambda cfg: 5,
            export_lines=export_lines,
        )

    @property
    def names(self):
        return [c[0] for c in self.calls]


@pytest.fixture
def store(tmp_path):
    return LocalFileStore(tmp_path / "_agent")


def go(fake, store, *, write=False, today=TODAY, now=NOW, lines=None):
    out = (lines if lines is not None else []).append
    code = run_all(CFG, today, write, fake.steps(), store, rules=RULES, now=lambda: now,
                   out=out)
    return code


def events(store):
    return read_events(store, "runs.jsonl")


ORDER = ["collect", "questions", "checks", "sweep", "filing", "stamp", "moves", "folders",
         "exceptions", "review", "export_lines"]


def test_steps_run_in_order_and_the_record_has_start_and_end(store):
    fake = Fake()
    assert go(fake, store, write=True) == EXIT_OK
    assert fake.names == [*ORDER, "write_book"]
    ev = events(store)
    assert [e["event"] for e in ev] == ["start", "end"]
    assert ev[0]["write"] is True and ev[0]["run_id"] == ev[1]["run_id"]
    assert ev[0]["at"] == "2026-11-16T09:30:00Z" and ev[1]["outcome"] == "finished"


def test_pending_questions_stop_the_run_and_nothing_after_is_called(store):
    fake = Fake(waiting=3)
    lines: list[str] = []
    assert go(fake, store, write=True, lines=lines) == EXIT_QUESTIONS
    assert fake.names == ["collect", "questions"]
    text = "\n".join(lines)
    assert "3 question(s) have no valid answer yet" in text
    assert "_agent\\questions" in text and "Answer them, then run again" in text
    ev = events(store)
    assert [e["event"] for e in ev] == ["start", "stopped"]


def test_a_failing_step_stops_later_writing_steps_and_is_in_the_report(store):
    fake = Fake(fail="stamp")
    lines: list[str] = []
    assert go(fake, store, write=True, lines=lines) == EXIT_FAILED
    # filing wrote before the failure; nothing that writes comes after it
    assert fake.names == ["collect", "questions", "checks", "sweep", "filing", "stamp"]
    text = "\n".join(lines)
    assert "Stamping: FAILED" in text and "RuntimeError: stamp blew up" in text
    assert "Errors" in text and "No later step that writes was started" in text
    assert events(store)[-1]["event"] == "end"
    assert events(store)[-1]["outcome"].startswith("failed")
    report = next((store.root / "reports").glob("run *.txt")).read_text()
    assert "Stamping: FAILED" in report


def test_a_step_that_returns_a_failure_code_also_stops(store):
    fake = Fake()
    steps = fake.steps()
    steps.filing = lambda cfg, write: StepResult(code=1, lines=["REAL RUN REFUSED: x"],
                                                  summary="refused")
    out: list[str] = []
    code = run_all(CFG, TODAY, True, steps, store, rules=RULES, now=lambda: NOW, out=out.append)
    assert code == EXIT_FAILED
    assert "stamp" not in fake.names and "review" not in fake.names
    assert any("REAL RUN REFUSED: x" in ln for ln in out)


def test_a_run_refused_by_the_lock_does_nothing(store):
    @contextlib.contextmanager
    def taken():
        raise RunLockedError
        yield

    fake = Fake()
    lines: list[str] = []
    code = run_all(CFG, TODAY, True, fake.steps(), store, rules=RULES, now=lambda: NOW,
                   out=lines.append, lock=taken)
    assert code == EXIT_REFUSED
    assert fake.calls == []
    assert "working right now" in "\n".join(lines)
    assert events(store) == []


def test_the_lock_is_held_for_the_whole_run_and_let_go_after(store):
    seen = []

    @contextlib.contextmanager
    def lock():
        seen.append("in")
        yield
        seen.append("out")

    fake = Fake()
    steps = fake.steps()
    steps.sweep = lambda cfg: (seen.append("sweep"), StepResult())[1]
    run_all(CFG, TODAY, False, steps, store, rules=RULES, now=lambda: NOW, out=lambda s: None,
            lock=lock)
    assert seen == ["in", "sweep", "out"]


def test_a_half_written_last_line_does_not_swallow_the_new_start(store):
    store.append_text("runs.jsonl", '{"event": "start", "run_id": "x", "at": "2026-')
    assert go(Fake(), store) == EXIT_OK
    raw = (store.root / "runs.jsonl").read_text().splitlines()
    assert raw[0].startswith('{"event": "start", "run_id": "x"')
    assert [e["event"] for e in events(store)] == ["start", "end"]  # the damaged line is skipped


def test_ctrl_c_writes_a_stopped_line_and_goes_on_up(store):
    fake = Fake()
    steps = fake.steps()

    def interrupted(cfg, write):
        raise KeyboardInterrupt

    steps.stamp = interrupted
    with pytest.raises(KeyboardInterrupt):
        run_all(CFG, TODAY, True, steps, store, rules=RULES, now=lambda: NOW,
                out=lambda s: None)
    last = events(store)[-1]
    assert last["event"] == "stopped" and last["outcome"] == "interrupted"
    assert "moves" not in fake.names


HOLDER = """
import sys
from pathlib import Path
from apagent.io.run_lock import run_lock
with run_lock(Path(sys.argv[1])):
    print("ready", flush=True)
    sys.stdin.read()
"""


def _holder(tmp_path, agent=None):
    script = tmp_path / "holder.py"
    script.write_text(HOLDER, encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": str(Path(apagent.__file__).parent.parent)}
    proc = subprocess.Popen(
        [sys.executable, str(script), str(agent or tmp_path / "_agent")],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE, text=True, env=env,
    )
    assert proc.stdout.readline().strip() == "ready"
    return proc


def test_second_process_is_refused_while_the_first_holds_the_lock(tmp_path):
    proc = _holder(tmp_path)
    try:
        with pytest.raises(RunLockedError) as err:
            with run_lock(tmp_path / "_agent"):
                pass
        assert "working right now" in str(err.value)
    finally:
        proc.kill()
        proc.wait()


def test_the_lock_is_free_after_the_first_process_is_killed(tmp_path):
    proc = _holder(tmp_path)
    proc.kill()  # no clean exit: the system must still let the lock go
    proc.wait()
    with run_lock(tmp_path / "_agent"):
        pass
    with run_lock(tmp_path / "_agent"):  # and again: nothing is left behind to clear
        pass
    assert (tmp_path / "_agent" / "run.lock").exists()  # created once, never removed


def test_an_existing_lock_file_is_left_as_it_is(tmp_path):
    (tmp_path / "_agent").mkdir()
    lock_file = tmp_path / "_agent" / "run.lock"
    lock_file.write_bytes(b"keep me")
    with run_lock(tmp_path / "_agent"):
        pass
    assert lock_file.read_bytes() == b"keep me"


def test_trial_run_passes_write_false_everywhere_and_makes_no_workbook(store):
    fake = Fake()
    lines: list[str] = []
    assert go(fake, store, write=False, lines=lines) == EXIT_OK
    for call in fake.calls:
        if call[0] in ("filing", "stamp", "moves"):
            assert call[1] is False
    assert "write_book" not in fake.names
    assert not (store.root / "reports").exists()  # no report file in a trial
    assert "TRIAL RUN" in "\n".join(lines)
    assert events(store)[0]["write"] is False


def test_real_run_passes_write_true_and_makes_the_workbook_and_report(store):
    fake = Fake()
    assert go(fake, store, write=True) == EXIT_OK
    for call in fake.calls:
        if call[0] in ("filing", "stamp", "moves"):
            assert call[1] is True
    assert ("write_book", "BOOK") in fake.calls
    assert len(list((store.root / "reports").glob("run 2026-11-16 0930Z.txt"))) == 1


def test_today_reaches_every_step_that_uses_it(store):
    fake = Fake(exceptions=ExceptionStage())
    other = date(2026, 11, 13)
    go(fake, store, today=other)
    uses = {c[0]: c[1] for c in fake.calls if c[0] in ("exceptions", "review", "export_lines")}
    assert uses == {"exceptions": other, "review": other, "export_lines": other}


def test_items_and_one_line_per_step_go_to_the_review(store):
    fake = Fake()
    go(fake, store)
    kw = fake.review_kwargs
    assert sorted(i.source for i in kw["extra_items"]) == ["moves", "stamp", "sweep"]
    assert any(ln.startswith("Stamping:") for ln in kw["log_lines"])
    assert any(ln.startswith("Collect emails:") for ln in kw["log_lines"])


def test_the_exception_step_missing_is_said_in_the_report(store):
    fake = Fake(exceptions=None)
    lines: list[str] = []
    assert go(fake, store, lines=lines) == EXIT_OK
    assert "exception questions: not built yet" in "\n".join(lines)
    assert "suggestions" not in fake.review_kwargs


def test_suggestions_are_handed_to_the_review_when_it_takes_them(store):
    fake = Fake(exceptions=ExceptionStage(suggestions=("s1",), asked=2, waiting=1))
    lines: list[str] = []
    assert go(fake, store, lines=lines) == EXIT_OK
    assert fake.review_kwargs["suggestions"] == ("s1",)
    text = "\n".join(lines)
    assert "2 asked" in text and "1 still waiting" in text


def test_call_review_without_the_parameter_does_not_pass_it():
    seen = {}

    def old(config_path, today, extra_items=(), log_lines=()):
        seen.update(extra_items=extra_items, log_lines=log_lines)
        return "B"

    assert call_review(old, CFG, TODAY, (item(),), ["l"], suggestions=("s",)) == "B"
    assert seen["log_lines"] == ["l"]


def test_call_review_with_the_parameter_passes_it():
    seen = {}

    def new(config_path, today, extra_items=(), log_lines=(), suggestions=None):
        seen["suggestions"] = suggestions
        return "B"

    call_review(new, CFG, TODAY, (), [], suggestions=("s",))
    assert seen["suggestions"] == ("s",)
    seen.clear()
    call_review(new, CFG, TODAY, (), [], suggestions=None)  # nothing to hand over
    assert seen["suggestions"] is None


def test_report_file_is_new_and_never_overwrites(store):
    first = save_report(store, "reports", NOW, "one")
    second = save_report(store, "reports", NOW, "two")
    third = save_report(store, "reports", NOW, "three")
    assert first == "reports/run 2026-11-16 0930Z.txt"
    assert second == "reports/run 2026-11-16 0930Z (2).txt"
    assert third == "reports/run 2026-11-16 0930Z (3).txt"
    assert (store.root / first).read_text() == "one"
    assert (store.root / second).read_text() == "two"


def test_a_crash_outside_the_steps_is_reported_and_closes_the_record(store):
    fake = Fake()
    steps = fake.steps()
    steps.book_counts = lambda book: (_ for _ in ()).throw(ValueError("odd sheet"))
    lines: list[str] = []
    code = run_all(CFG, TODAY, True, steps, store, rules=RULES, now=lambda: NOW,
                   out=lines.append)
    assert code == EXIT_FAILED
    assert "ValueError: odd sheet" in "\n".join(lines)
    assert "write_book" not in fake.names
    assert events(store)[-1]["event"] == "end"


def test_the_report_of_a_full_run(store):
    lines: list[str] = []
    assert go(Fake(exceptions=ExceptionStage(asked=1, waiting=0)), store, write=True,
              lines=lines) == EXIT_OK
    report = next((store.root / "reports").glob("run *.txt")).read_text()
    assert "Outcome: finished" in report
    assert "Mode: REAL RUN" in report
    assert "New invoices read and checked: 7" in report
    assert "New Rows waiting for review: 4" in report
    assert "Updates proposed to existing rows: 2" in report
    assert "Tracker rows with Status Ready: 5" in report
    assert "Chase list rows: 1" in report
    assert "Items for you (For You sheet): 3" in report
    assert "from sweep: 2" in report and "from stamp: 1" in report
    assert "Stamps made: 2" in report
    assert "Moves prepared (batch files written): 3" in report and "1391: 3" in report
    assert "Exception questions: 1 asked, 0 waiting" in report
    assert "All from 2026-11-16: yes" in report
    assert "Stamping: done" in report


def test_the_report_of_a_stopped_run(store):
    lines: list[str] = []
    go(Fake(waiting=2), store, write=True, lines=lines)
    report = next((store.root / "reports").glob("run *.txt")).read_text()
    assert "Outcome: stopped: 2 question(s) waiting for an answer" in report
    assert "STOPPED HERE" in report
    assert "Stamping: not run" in report
    assert "New Rows waiting for review: not known" in report


def test_rules_file_loads():
    rules = load_run_rules()
    assert rules.ready_status == "Ready"


def test_the_command_is_registered_with_write_and_today():
    import argparse

    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command")
    cli_run.add_parser(sub)
    ns = parser.parse_args(["run", "--write", "--today", "2026-11-13"])
    assert ns.write is True and ns.today == date(2026, 11, 13)
    assert parser.parse_args(["run"]).write is False


def test_step_outcome_is_plain_data():
    assert StepOutcome("a", "A", "ok").facts == {}


def test_rejected_answers_and_stale_exports_reach_the_report(store):
    stage = ExceptionStage(asked=0, waiting=0, rejected=("answer for q1 refused; write q1.retry",))
    lines: list[str] = []
    go(Fake(exceptions=stage), store, lines=lines)
    text = "\n".join(lines)
    assert "Answer refused: answer for q1 refused; write q1.retry" in text
    lines = []
    go(Fake(exceptions=ExceptionStage(stale=True)), store, lines=lines)
    assert "not asked: the SAP exports are not today's" in "\n".join(lines)


def test_the_trial_banner_says_what_may_be_written_in_agent(store):
    lines: list[str] = []
    go(Fake(), store, lines=lines)
    banner = lines[0]
    for word in ("emails and PDFs", "ledger lines", "learned vendor names", "question files",
                 "run record"):
        assert word in banner


def test_a_failed_moves_step_gives_no_clean_count(store):
    fake = Fake()
    steps = fake.steps()
    steps.moves = lambda cfg, write: StepResult(
        code=1, summary="the step failed; check the batch files written",
        facts={"moves_by_company": {"1391": 3}})
    lines: list[str] = []
    run_all(CFG, TODAY, True, steps, store, rules=RULES, now=lambda: NOW, out=lines.append)
    text = "\n".join(lines)
    assert "Moves: the step failed; check the batch files written" in text
    assert "1391: 3" not in text


def test_nested_lock_in_one_process_is_fine_and_released_at_the_end(tmp_path):
    agent = tmp_path / "_agent"
    with run_lock(agent):
        with run_lock(agent):
            pass
        with run_lock(agent):
            pass
    proc = _holder(tmp_path)  # a real second process can take it only after all are released
    proc.kill()
    proc.wait()


def test_an_error_on_the_lock_file_is_a_try_again_message_not_a_traceback(tmp_path, monkeypatch):
    agent = tmp_path / "_agent"
    agent.mkdir()

    def denied(*a, **k):
        raise PermissionError("sync")

    monkeypatch.setattr(os, "open", denied)
    with pytest.raises(RunLockedError) as err:
        with run_lock(agent):
            pass
    assert "try again" in str(err.value)


def test_an_os_error_inside_the_block_is_not_turned_into_a_lock_error(tmp_path):
    with pytest.raises(PermissionError):
        with run_lock(tmp_path / "_agent"):
            with run_lock(tmp_path / "_agent"):
                raise PermissionError("not the lock")


def _config(tmp_path):
    root = tmp_path / "sb"
    (root / "auto").mkdir(parents=True)
    cfg = tmp_path / "local.toml"
    cfg.write_text(
        f"[paths]\nsandbox_root = '{root}'\nautomation = 'auto'\ntracker = 'tracker.xlsx'\n",
        encoding="utf-8",
    )
    return cfg, root / "auto" / "_agent"


@pytest.mark.parametrize("command", [["triage"], ["read"], ["checks"], ["review"],
                                     ["collect", "--keep"], ["file"], ["stamp", "--write"]])
def test_a_command_that_writes_is_refused_while_another_process_holds_the_lock(tmp_path,
                                                                                command):
    cfg, agent = _config(tmp_path)
    proc = _holder(tmp_path, agent)
    try:
        env = {**os.environ, "PYTHONPATH": str(Path(apagent.__file__).parent.parent)}
        done = subprocess.run(
            [sys.executable, "-m", "apagent", "--config", str(cfg), *command],
            capture_output=True, text=True, env=env, timeout=60,
        )
        assert done.returncode == 1
        assert "working right now" in done.stdout
    finally:
        proc.kill()
        proc.wait()


def test_the_read_only_commands_need_no_lock():
    import argparse

    from apagent.__main__ import _writes_state

    def ns(command, **kw):
        return argparse.Namespace(command=command, **kw)

    for command in ("check", "match", "posted", "sweep"):
        assert not _writes_state(ns(command))
    assert not _writes_state(ns("collect", keep=False))
    assert _writes_state(ns("collect", keep=True))
    assert not _writes_state(ns("folders", approve=[]))
    assert _writes_state(ns("folders", approve=["1391:1"]))
    for command in ("triage", "read", "checks", "file", "stamp", "moves", "review", "run"):
        assert _writes_state(ns(command))


def test_ctrl_c_while_the_report_is_printed_still_writes_one_stopped_line(store):
    fake = Fake()
    calls = []

    def out(text):
        calls.append(text)
        if text.startswith("AP Agent run report"):
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        run_all(CFG, TODAY, True, fake.steps(), store, rules=RULES, now=lambda: NOW, out=out)
    kinds = [e["event"] for e in events(store)]
    assert kinds == ["start", "stopped"]
