"""One working pass: ``apagent run`` (plan §4.1, §6.1 "Each run").

The order, each step wrapped so that a failure is reported and the run stops safely:

    start (lock)  ->  intake (collect --keep, triage, read; stops when questions have no
    answer yet)  ->  checks  ->  filing  ->  stamp  ->  moves  ->  sweep  ->  folders  ->
    exception questions  ->  review workbook  ->  report  ->  end

Every step is a callable in ``Steps``, so the tests replace them with fakes. The real ones
(``default_steps``) are thin adapters over the commands that already exist. Without ``write``
nothing is copied, stamped or written to the AP folders and no workbook is made; the question
files and the lines of ``runs.jsonl`` may still be written into the program's state folder
(``_agent``), as the commands ``file`` and ``review`` already do.

This module never deletes, overwrites or moves a file and never writes the tracker. It only
adds lines to ``runs.jsonl`` and creates the report file as a new file; everything else is
written by the existing steps.
"""

from __future__ import annotations

import contextlib
import inspect
import io
import json
import uuid
from collections import Counter
from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from apagent.io.files import FileBusyError, FileStore
from apagent.io.run_lock import LOCKED_MESSAGE, RunLockedError
from apagent.report import StepOutcome, build_report
from apagent.review_items import ForYouItem
from apagent.run_rules import RunRules, load_run_rules

EXIT_OK = 0
EXIT_REFUSED = 1  # another run is going, or the run could not start
EXIT_FAILED = 2  # a step failed; the run stopped
EXIT_QUESTIONS = 3  # questions have no valid answer yet; answer them and run again

MAX_LINES_SHOWN = 15


@dataclass
class StepResult:
    """What one step hands back. ``code`` 0 means it did its work; anything else means it
    refused or stopped. ``note`` marks a finished step whose lines a person should read."""

    code: int = 0
    lines: list[str] = field(default_factory=list)
    items: tuple[ForYouItem, ...] = ()
    facts: dict[str, Any] = field(default_factory=dict)
    summary: str = ""
    note: bool = False


@dataclass
class ExceptionStage:
    """What the exception step hands to the run: the suggestions for Agent Suggestion and how
    many questions were asked now / are still waiting (None when the step does not say)."""

    suggestions: Any = ()
    asked: int | None = None
    waiting: int | None = None
    lines: list[str] = field(default_factory=list)
    rejected: tuple[str, ...] = ()  # answers that were refused, with the file for a new one
    stale: bool = False  # the SAP exports are not today's: no questions were asked


@dataclass
class Steps:
    """Every step of a run. Each takes the config path (and ``write`` or ``today`` where it
    needs them) and returns a ``StepResult``."""

    keep: Callable[[Path], StepResult]
    questions: Callable[[Path], StepResult]
    checks: Callable[[Path], StepResult]
    filing: Callable[[Path, bool], StepResult]
    stamp: Callable[[Path, bool], StepResult]
    moves: Callable[[Path, bool], StepResult]
    sweep: Callable[[Path], StepResult]
    folders: Callable[[Path], StepResult]
    # None: apagent.exceptions_run is not built yet.
    exceptions: Callable[[Path, date], ExceptionStage | None]
    review: Callable[..., Any]  # run_review(config_path, today, extra_items, log_lines, ...)
    book_counts: Callable[[Any], dict[str, Any]]
    write_book: Callable[[Any, Path], str]
    ready_rows: Callable[[Path], int | None]
    export_lines: Callable[[Path, date], list[str]]


def call_review(
    review: Callable[..., Any],
    config_path: Path,
    today: date,
    extra_items: Sequence[ForYouItem],
    log_lines: Sequence[str],
    suggestions: Any = None,
) -> Any:
    """Call ``run_review``; pass ``suggestions`` only if it accepts that parameter (it does
    once the exception step is merged), so this works before and after."""
    kwargs: dict[str, Any] = {"extra_items": extra_items, "log_lines": log_lines}
    if suggestions is not None:
        params = inspect.signature(review).parameters
        if "suggestions" in params or any(
            p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()
        ):
            kwargs["suggestions"] = suggestions
    return review(config_path, today, **kwargs)


# --- the run's own record (runs.jsonl) -------------------------------------------------


def _stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def read_events(store: FileStore, name: str) -> list[dict[str, Any]]:
    """The lines of runs.jsonl that can be read; a damaged line is skipped."""
    if not store.exists(name):
        return []
    events: list[dict[str, Any]] = []
    for raw in store.read_bytes(name).decode("utf-8", errors="replace").splitlines():
        try:
            event = json.loads(raw)
        except ValueError:
            continue
        if isinstance(event, dict):
            events.append(event)
    return events


def _append(store: FileStore, name: str, event: dict[str, Any]) -> None:
    """Add one line to the record. A half-written last line (a crash) gets its newline first,
    so the new line is never swallowed by it."""
    lead = ""
    if store.exists(name):
        data = store.read_bytes(name)
        if data and not data.endswith(b"\n"):
            lead = "\n"
    store.append_text(name, lead + json.dumps(event, ensure_ascii=False) + "\n")


def save_report(store: FileStore, folder: str, now: datetime, text: str) -> str:
    """Write the report as a NEW file ``run <YYYY-MM-DD HHMM>Z.txt``; if the name is taken the
    next free " (2)", " (3)" ... is used. Never overwrites. Returns the path."""
    base = f"run {now.astimezone(UTC):%Y-%m-%d %H%M}Z"
    data = text.encode("utf-8")
    n = 1
    while True:
        path = f"{folder}/{base}{'' if n == 1 else f' ({n})'}.txt"
        if not store.exists(path):
            try:
                store.write_new(path, data)
                return path
            except FileExistsError:  # made by someone between the check and the write
                pass
        n += 1
        if n > 99:
            raise RuntimeError(f"too many report files for {base}")


# --- the run ---------------------------------------------------------------------------


def _short(lines: Sequence[str]) -> tuple[str, ...]:
    shown = [ln for ln in lines if ln.strip()][:MAX_LINES_SHOWN]
    more = sum(1 for ln in lines if ln.strip()) - len(shown)
    if more > 0:
        shown.append(f"({more} more lines)")
    return tuple(shown)


def _item_counts(items: Sequence[ForYouItem]) -> dict[str, int]:
    return dict(Counter(i.source for i in items))


class _Run:
    """The state of one run: what has happened so far and whether it may go on."""

    def __init__(self, out: Callable[[str], None]) -> None:
        self.outcomes: list[StepOutcome] = []
        self.items: list[ForYouItem] = []
        self.out = out
        self.stop: str | None = None  # why the run stopped, when it did
        self.exit_code = EXIT_OK

    def step(self, name: str, label: str, fn: Callable[[], StepResult]) -> StepResult | None:
        """Run one step. An exception or a non-zero code stops the run (the caller checks
        ``self.stop``); the outcome is recorded either way."""
        if self.stop is not None:
            self.outcomes.append(StepOutcome(name, label, "skipped"))
            return None
        try:
            result = fn()
        except Exception as exc:
            msg = f"{type(exc).__name__}: {str(exc)[:200]}"
            self.outcomes.append(StepOutcome(name, label, "failed", msg))
            self.out(f"{label}: FAILED. {msg}")
            self.stop, self.exit_code = f"{label} failed", EXIT_FAILED
            return None
        facts = dict(result.facts)
        if result.items:
            facts.setdefault("items_by_source", _item_counts(result.items))
            self.items.extend(result.items)
        if result.code != 0:
            summary = result.summary or "it refused or stopped; the lines below say why"
            # a step that failed gives no counts: they may be partial
            facts = {k: v for k, v in facts.items() if k == "items_by_source"}
            self.outcomes.append(StepOutcome(name, label, "failed", summary, facts,
                                             _short(result.lines)))
            self.out(f"{label}: FAILED. {summary}")
            self.stop, self.exit_code = f"{label} failed", EXIT_FAILED
            return result
        status = "note" if result.note else "ok"
        self.outcomes.append(StepOutcome(name, label, status, result.summary, facts,
                                         _short(result.lines) if result.note else ()))
        self.out(f"{label}: {result.summary or 'done'}")
        return result


def run_all(
    config_path: Path,
    today: date,
    write: bool,
    steps: Steps,
    store: FileStore,
    *,
    rules: RunRules | None = None,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
    out: Callable[[str], None] = print,
    lock: Callable[[], AbstractContextManager[None]] | None = None,
) -> int:
    """Do one run. ``store`` is the program's state folder (``_agent``); ``lock`` makes the
    operating-system lock held for the whole run (None: no lock, for tests). Returns 0
    (finished), 1 (refused: another writer is working), 2 (a step failed), 3 (questions need
    answers). The run record (runs.jsonl) is only a record; the lock is what keeps two
    writers apart, and the system releases it when the process ends, however it ends."""
    rules = rules or load_run_rules()
    try:
        with lock() if lock is not None else nullcontext():
            return _locked_run(config_path, today, write, steps, store, rules, now, out)
    except RunLockedError:
        out(f"REFUSED: {LOCKED_MESSAGE}")
        return EXIT_REFUSED


def _locked_run(config_path: Path, today: date, write: bool, steps: Steps, store: FileStore,
                rules: RunRules, now: Callable[[], datetime],
                out: Callable[[str], None]) -> int:
    began = now()
    run_id = f"{began.astimezone(UTC):%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:6]}"

    # a. start
    try:
        _append(store, rules.runs_file, {"event": "start", "run_id": run_id,
                                         "at": _stamp(began), "write": write})
    except (FileBusyError, OSError) as exc:
        out(f"REFUSED: the run record could not be written ({type(exc).__name__}); nothing "
            "was started.")
        return EXIT_REFUSED

    run = _Run(out)
    run.outcomes.append(StepOutcome(
        "start", "Start", "ok", f"run {run_id}, {'real run' if write else 'trial run'}"))
    if write:
        out(f"Run {run_id}: REAL RUN (--write)")
    else:
        out(f"Run {run_id}: TRIAL RUN. No PDF is copied, stamped or written to the AP folders "
            "and no workbook is made. A trial run may still write into _agent: the emails and "
            "PDFs it keeps, ledger lines, learned vendor names, question files and the run "
            "record.")

    closed = False  # True once the run's last line is in the record
    try:
        outcome_text = "finished"
        final_event = "end"
        try:
            outcome_text, final_event = _steps(run, config_path, today, write, steps)
        except Exception as exc:  # the run's own code failed: report it, stop
            run.outcomes.append(StepOutcome("run", "Run", "failed",
                                            f"{type(exc).__name__}: {str(exc)[:200]}"))
            run.stop, run.exit_code = "the run itself failed", EXIT_FAILED
            outcome_text, final_event = f"failed: {run.stop}", "end"
        if run.stop is not None and final_event == "end":
            outcome_text = f"failed: {run.stop}"

        # g. report
        text = build_report(run.outcomes, run_id=run_id, at=_stamp(began), write=write,
                            today=f"{today:%Y-%m-%d}", outcome=outcome_text)
        out("")
        out(text)
        if write:
            try:
                path = save_report(store, rules.reports_folder, began, text)
                out(f"Report saved: {store.root / path if hasattr(store, 'root') else path}")
            except Exception as exc:  # the run is over; say so, do not crash
                out(f"The report could not be saved ({type(exc).__name__}); it is printed above.")

        # h. end
        try:
            event = {"event": final_event, "run_id": run_id, "at": _stamp(now()),
                     "outcome": outcome_text}
            _append(store, rules.runs_file, event)
        except (FileBusyError, OSError) as exc:
            out(f"The end of the run could not be recorded ({type(exc).__name__}).")
        closed = True
    except BaseException:  # Ctrl-C and the like, anywhere up to the end line
        if not closed:
            with contextlib.suppress(Exception):
                _append(store, rules.runs_file, {"event": "stopped", "run_id": run_id,
                                                 "at": _stamp(now()),
                                                 "outcome": "interrupted"})
        raise
    return run.exit_code


def _steps(run: _Run, config_path: Path, today: date, write: bool,
           steps: Steps) -> tuple[str, str]:
    """Steps b to f. Returns (outcome text, "end" or "stopped")."""
    # b. intake
    run.step("collect", "Collect emails", lambda: steps.keep(config_path))
    asked = run.step("questions", "Triage and read questions",
                     lambda: steps.questions(config_path))
    waiting = int(asked.facts.get("waiting_questions") or 0) if asked else 0
    if run.stop is None and waiting > 0:
        where = asked.facts.get("questions_dir", "_agent/questions") if asked else ""
        message = (f"{waiting} question(s) have no valid answer yet (question files are in "
                   f"{where}). Answer them, then run again.")
        run.outcomes[-1] = StepOutcome("questions", "Triage and read questions", "stopped",
                                       message, asked.facts if asked else {},
                                       _short(asked.lines if asked else []))
        run.out(message)
        run.stop, run.exit_code = "questions are waiting", EXIT_QUESTIONS
        for name, label in _LATER:
            run.outcomes.append(StepOutcome(name, label, "skipped"))
        return f"stopped: {waiting} question(s) waiting for an answer", "stopped"

    # c. checks and filing
    run.step("checks", "Invoice checks", lambda: steps.checks(config_path))
    # The sweep looks before filing, so this run's own new PDFs are not "files without a row".
    run.step("sweep", "Folder sweep", lambda: steps.sweep(config_path))
    run.step("filing", "Filing new PDFs", lambda: steps.filing(config_path, write))
    # d. stamp, moves, folders
    run.step("stamp", "Stamping", lambda: steps.stamp(config_path, write))
    run.step("moves", "Moves", lambda: steps.moves(config_path, write))
    run.step("folders", "Vendor folders", lambda: steps.folders(config_path))

    # e. exception questions
    suggestions: Any = None

    def ask() -> StepResult:
        nonlocal suggestions
        stage = steps.exceptions(config_path, today)
        if stage is None:
            return StepResult(summary="exception questions: not built yet",
                              facts={"asked": None, "waiting": None})
        suggestions = stage.suggestions
        bits = []
        if stage.stale:
            bits.append("not asked: the SAP exports are not today's")
        if stage.asked is not None:
            bits.append(f"{stage.asked} asked now")
        if stage.waiting is not None:
            bits.append(f"{stage.waiting} still waiting for an answer")
        lines = list(stage.lines) + [f"Answer refused: {r}" for r in stage.rejected]
        return StepResult(
            lines=lines, summary=", ".join(bits) or "done",
            facts={"asked": stage.asked, "waiting": stage.waiting, "stale": stage.stale},
            note=bool(stage.waiting or stage.rejected or stage.stale),
        )

    run.step("exceptions", "Exception questions", ask)

    # f. review
    log_lines = [f"{o.label}: {o.status}. {o.summary}".strip() for o in run.outcomes]
    book: list[Any] = []

    def review() -> StepResult:
        book.append(call_review(steps.review, config_path, today, tuple(run.items),
                                log_lines, suggestions))
        facts = dict(steps.book_counts(book[0]))
        facts["ready_rows"] = steps.ready_rows(config_path)
        facts["export_lines"] = steps.export_lines(config_path, today)
        return StepResult(
            facts=facts,
            summary=(f"{facts.get('new_rows', '?')} New Rows, {facts.get('updates', '?')} "
                     f"Updates, {facts.get('for_you_rows', '?')} For You"),
        )

    run.step("review", "Review workbook", review)

    def workbook() -> StepResult:
        if not write:
            return StepResult(summary="trial run: no workbook was made")
        return StepResult(summary=f"written: {steps.write_book(book[0], config_path)}")

    run.step("workbook", "Write the workbook", workbook)
    if run.stop is not None:
        return f"failed: {run.stop}", "end"
    return "finished" if write else "finished (trial run)", "end"


_LATER = (
    ("checks", "Invoice checks"), ("sweep", "Folder sweep"), ("filing", "Filing new PDFs"),
    ("stamp", "Stamping"), ("moves", "Moves"), ("folders", "Vendor folders"),
    ("exceptions", "Exception questions"), ("review", "Review workbook"),
    ("workbook", "Write the workbook"),
)


# --- the real steps --------------------------------------------------------------------


def _captured(fn: Callable[..., int], *args: Any) -> tuple[int, list[str]]:
    """Run one of the printing commands and keep what it printed."""
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        code = fn(*args)
    return code, buffer.getvalue().splitlines()


def _pick(lines: Sequence[str], *prefixes: str) -> str:
    found = [ln.strip() for ln in lines if ln.strip().startswith(prefixes)]
    return "; ".join(found)


def _step_keep(config_path: Path) -> StepResult:
    from apagent.__main__ import _collect_keep

    code, lines = _captured(_collect_keep, config_path)
    stopped = any("STOPPED EARLY" in ln for ln in lines)
    summary = _pick(lines, "Emails found", "kept now", "blocked")
    if code and not stopped:  # blocked emails: a person must look, the run can go on
        return StepResult(lines=lines, summary=summary, note=True)
    return StepResult(code=1 if stopped else 0, lines=lines, summary=summary)


def _step_questions(config_path: Path) -> StepResult:
    from apagent.config import load_config
    from apagent.io.files import LocalFileStore
    from apagent.io.pdf import read_pdf
    from apagent.io.tracker import read_tracker
    from apagent.ledger import Ledger
    from apagent.questions import QuestionDesk
    from apagent.read import run_read
    from apagent.rules import (
        load_companies,
        load_intake,
        load_read_rules_text,
        load_triage_rules_text,
    )
    from apagent.triage import run_triage

    cfg = load_config(config_path)
    store = LocalFileStore(cfg.agent_state_dir)
    ledger = Ledger(store)
    desk = QuestionDesk(store, ledger)
    rules = load_intake()
    triage = run_triage(store, ledger, desk, read_pdf, rules, load_triage_rules_text())
    lines: list[str] = []
    try:
        tracker_rows = read_tracker(cfg.tracker_path, load_companies()).rows
    except Exception as exc:  # no tracker means no examples, not a failed run
        tracker_rows = ()
        lines.append(f"The tracker could not be read, so no vendor examples are given "
                     f"({type(exc).__name__}).")
    read = run_read(store, desk, read_pdf, rules, load_read_rules_text(), triage, tracker_rows)
    waiting = 0
    for label, report in (("triage", triage), ("read", read)):
        pending = report.needs_answer
        rejected = report.with_outcome("rejected")
        waiting += len(pending) + len(rejected)
        for i in pending:
            lines.append(f"{label}: question {i.question_id} waits for an answer: "
                         f"{i.question_file}")
        for i in rejected:
            lines.append(f"{label}: answer to {i.question_id} was rejected "
                         f"({'; '.join(i.problems)[:200]}); write a corrected answer as "
                         f"{i.retry_file}")
    state = cfg.agent_state_dir.name
    return StepResult(
        lines=lines,
        facts={"waiting_questions": waiting, "questions_dir": f"{state}\\questions"},
        summary=(f"{len(triage.with_outcome('answered'))} of {len(triage.items)} emails and "
                 f"{len(read.with_outcome('answered'))} of {len(read.items)} documents "
                 f"answered, {waiting} waiting"),
    )


def _step_checks(config_path: Path) -> StepResult:
    from apagent.__main__ import _checked, _print_aliases

    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        report, result, pos_read = _checked(config_path)
        _print_aliases(config_path, result)  # saves the vendor names learned this run
    lines = buffer.getvalue().splitlines()
    items = result.items
    stops = sum(1 for i in items if any(f.severity == "stop" for f in i.flags))
    summary = f"{len(items)} documents checked, {stops} with a stop flag"
    if not pos_read:
        summary += "; the PO list could not be read, so a company may be wrong"
    return StepResult(
        lines=[ln for ln in lines if ln.strip()],
        facts={"documents": len(items)},
        summary=summary,
        note=not pos_read,
    )


def _step_filing(config_path: Path, write: bool) -> StepResult:
    from apagent.__main__ import _file

    code, lines = _captured(_file, config_path, write, False)
    looked = _pick(lines, "Invoices looked at")
    how = ("real run: the lines below say what was filed" if write
           else "trial run, nothing copied")
    return StepResult(code=code, lines=lines, summary="; ".join(x for x in (looked, how) if x),
                      note=True)


def _step_stamp(config_path: Path, write: bool) -> StepResult:
    from apagent import cli_stamp

    c = cli_stamp.collect(config_path, write)
    facts: dict[str, Any] = {}
    summary = "the step could not start"
    if c.report is not None:
        _, rep = c.report
        done = sum(1 for r in rep.results if r.outcome in ("stamped", "recovered"))
        would = sum(1 for r in rep.results if r.outcome == "would_stamp")
        facts = {"stamped": done, "would_stamp": would}
        summary = (f"{done} PDFs stamped" if write else
                   f"trial run: {would} would be stamped, nothing changed")
    return StepResult(code=c.code, lines=c.lines, items=c.items, facts=facts, summary=summary)


def _step_moves(config_path: Path, write: bool) -> StepResult:
    from apagent import cli_moves

    c = cli_moves.collect(config_path, write)
    facts: dict[str, Any] = {}
    summary = "the step could not start"
    if c.report is not None:
        plan, batches = c.report
        if plan is not None:
            by_company = {code: len(plan.moves_for(code))
                          for code in sorted({m.company for m in plan.moves})}
            written = 0 if batches is None else sum(
                1 for r in batches.results if r.outcome in ("written", "recovered"))
            total = sum(by_company.values())
            if c.code == 0:
                facts["moves_by_company"] = by_company
                facts["batch_files"] = written
                summary = (f"{total} moves planned, {written} batch file(s) written" if write
                           else f"trial run: {total} moves planned, nothing written")
    if c.code != 0:  # no clean count: some batch files may have been written
        facts.pop("moves_by_company", None)
        summary = "the step failed; check the batch files written"
    return StepResult(code=c.code, lines=c.lines, items=c.items, facts=facts, summary=summary)


def _step_sweep(config_path: Path) -> StepResult:
    from apagent import cli_sweep

    c = cli_sweep.collect(config_path)
    return StepResult(code=c.code, lines=c.lines, items=c.items,
                      summary=_pick(c.lines, "Findings for a person"))


def _step_folders(config_path: Path) -> StepResult:
    from apagent import cli_folders

    c = cli_folders.collect(config_path)
    return StepResult(code=c.code, lines=c.lines, items=c.items,
                      summary=f"{len(c.items)} vendor folder(s) need a decision")


def _ask_exceptions(config_path: Path, today: date) -> ExceptionStage | None:
    import importlib

    try:
        module = importlib.import_module("apagent.exceptions_run")
    except ModuleNotFoundError as exc:
        if exc.name == "apagent.exceptions_run":
            return None
        raise
    result = module.ask_exceptions(config_path, today)

    def count(name: str) -> int | None:
        value = getattr(result, name, None)
        if value is None:
            return None
        return value if isinstance(value, int) else len(value)

    return ExceptionStage(
        suggestions=getattr(result, "suggestions", ()),
        asked=count("asked"), waiting=count("waiting"),
        rejected=tuple(str(r) for r in (getattr(result, "rejected", ()) or ())),
        stale=bool(getattr(result, "stale", False)),
    )


def _book_counts(book: Any) -> dict[str, Any]:
    from apagent.review_rules import load_review

    names = load_review().sheets
    counts: dict[str, Any] = {}
    for key, sheet_name in (("new_rows", names.new_rows), ("updates", names.updates),
                            ("chase_rows", names.chase_list), ("for_you_rows", names.for_you)):
        counts[key] = len(book.sheet(sheet_name).rows)
    counts["items_by_source"] = {}
    counts["for_you_by_source"] = dict(Counter(
        str(row[0]) for row in book.sheet(names.for_you).rows if row))
    return counts


def _write_book(book: Any, config_path: Path) -> str:
    from apagent.config import load_config
    from apagent.io.review_book import write_review
    from apagent.review_rules import load_review

    cfg = load_config(config_path)
    return str(write_review(book, load_review().formats, cfg.review_workbook_path,
                            datetime.now()))


def _ready_rows(config_path: Path) -> int | None:
    from apagent.config import load_config
    from apagent.io.tracker import read_tracker
    from apagent.rules import load_companies

    cfg = load_config(config_path)
    try:
        rows = read_tracker(cfg.tracker_path, load_companies()).rows
    except Exception:
        return None
    wanted = load_run_rules().ready_status.strip().casefold()
    return sum(1 for r in rows if (r.status or "").strip().casefold() == wanted)


def _export_lines(config_path: Path, today: date) -> list[str]:
    from apagent.config import load_config
    from apagent.io.export_files import load_exports
    from apagent.rules import load_companies, load_export_rules

    cfg = load_config(config_path)
    exports = load_exports(cfg.sap_exports_dir, load_export_rules(), load_companies())
    lines = [f"{f.file_name}: saved {f.modified:%Y-%m-%d %H:%M}" for f in exports.files]
    lines.append(f"All from {today:%Y-%m-%d}: {'yes' if exports.is_fresh(today) else 'NO'}"
                 + ("" if exports.is_fresh(today) else " (no GR = Yes is set from old exports)"))
    lines += [f"Problem: {p}" for p in exports.problems]
    return lines


def default_steps() -> Steps:
    from apagent.review_run import run_review

    return Steps(
        keep=_step_keep, questions=_step_questions, checks=_step_checks,
        filing=_step_filing, stamp=_step_stamp, moves=_step_moves, sweep=_step_sweep,
        folders=_step_folders, exceptions=_ask_exceptions, review=run_review,
        book_counts=_book_counts, write_book=_write_book, ready_rows=_ready_rows,
        export_lines=_export_lines,
    )
