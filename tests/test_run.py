"""``apagent run``: the order of the steps, the stops, the lock, trial versus real run.

Every step is a fake; nothing reads a real folder. Only the run's own record (runs.jsonl) and
the report file are written, into a temporary state folder."""

import json
from datetime import UTC, date, datetime, timedelta

import pytest

from apagent import cli_run
from apagent.io.files import LocalFileStore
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
    unfinished_start,
)
from apagent.run_rules import RunRules, load_run_rules

NOW = datetime(2026, 11, 16, 9, 30, tzinfo=UTC)
TODAY = date(2026, 11, 16)
CFG = "config-not-used.toml"
RULES = RunRules(stale_hours=6, ready_status="Ready", runs_file="runs.jsonl",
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


ORDER = ["collect", "questions", "checks", "filing", "stamp", "moves", "sweep", "folders",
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
    assert fake.names == ["collect", "questions", "checks", "filing", "stamp"]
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


def test_the_lock_refuses_a_second_run_and_writes_nothing(store):
    store.append_text("runs.jsonl", json.dumps(
        {"event": "start", "run_id": "old", "at": "2026-11-16T08:00:00Z", "write": True}) + "\n")
    fake = Fake()
    lines: list[str] = []
    assert go(fake, store, lines=lines) == EXIT_REFUSED
    assert fake.calls == []
    assert "Two runs at once are not allowed" in "\n".join(lines)
    assert len(events(store)) == 1  # no new start line


def test_a_start_that_has_ended_is_no_lock(store):
    for e in ({"event": "start", "run_id": "a", "at": "2026-11-16T09:00:00Z"},
              {"event": "end", "run_id": "a", "at": "2026-11-16T09:10:00Z"}):
        store.append_text("runs.jsonl", json.dumps(e) + "\n")
    assert go(Fake(), store) == EXIT_OK
    store.append_text("runs.jsonl", json.dumps(
        {"event": "start", "run_id": "b", "at": "2026-11-16T09:20:00Z"}) + "\n")
    assert unfinished_start(events(store))["run_id"] == "b"


def test_a_stopped_line_releases_the_lock(store):
    for e in ({"event": "start", "run_id": "a", "at": "2026-11-16T09:00:00Z"},
              {"event": "stopped", "run_id": "a", "at": "2026-11-16T09:10:00Z"}):
        store.append_text("runs.jsonl", json.dumps(e) + "\n")
    assert go(Fake(), store) == EXIT_OK


def test_a_stale_lock_is_reported_and_the_run_goes_ahead(store):
    old = (NOW - timedelta(hours=7)).strftime("%Y-%m-%dT%H:%M:%SZ")
    store.append_text("runs.jsonl", json.dumps(
        {"event": "start", "run_id": "crashed", "at": old}) + "\n")
    lines: list[str] = []
    assert go(Fake(), store, lines=lines) == EXIT_OK
    text = "\n".join(lines)
    assert "crashed" in text and "never finished" in text
    assert [e["event"] for e in events(store)] == ["start", "start", "end"]


def test_a_damaged_line_in_the_record_is_skipped(store):
    store.append_text("runs.jsonl", "not json\n")
    assert go(Fake(), store) == EXIT_OK


def test_the_record_cannot_be_read_means_refuse(store, monkeypatch):
    from apagent import run as run_module
    from apagent.io.files import FileBusyError

    def busy(*a, **k):
        raise FileBusyError("runs.jsonl")

    monkeypatch.setattr(run_module, "read_events", busy)
    fake = Fake()
    assert go(fake, store) == EXIT_REFUSED
    assert fake.calls == []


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
    assert rules.stale_hours == 6 and rules.ready_status == "Ready"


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
