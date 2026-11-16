"""Ask Claude for a PO suggestion on the open rows the rules cannot settle (plan §4.1 #8).

Advice only (CLAUDE.md hard rule 4): an answer becomes a short text for the
"Agent Suggestion" column and nothing else. It never goes into PR/PO and never
touches GR. An answer is used only after it fits the format and the checks
(the PO is on the question's shortlist, the amounts add up to the net amount).

``plan_exceptions`` and ``suggestion_text`` are pure; ``ask_exceptions`` does
the reading and writes only question files into the agent folder.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from apagent.answers import ExceptionAnswer
from apagent.exports import ExportSet, summarize_pos
from apagent.io.files import FileStore
from apagent.io.tracker import TrackerRow
from apagent.ledger import Ledger
from apagent.match_exceptions import QUESTION_PROBLEMS, Candidate, exception_question, shortlist
from apagent.match_rules import MatchResult, parse_pr_po
from apagent.match_run import MatchRun
from apagent.questions import Question, QuestionDesk, question_path
from apagent.rules import MatchingRules
from apagent.vendors import past_pos, to_invoice

MAX_TEXT = 300


@dataclass(frozen=True)
class ExceptionCase:
    """One open row the rules cannot settle. ``question`` is None when the vendor
    has no open PO to suggest from."""

    key: str  # MatchResult.key
    row: TrackerRow
    result: MatchResult
    candidates: tuple[Candidate, ...]
    question: Question | None


@dataclass(frozen=True)
class ExceptionOutcome:
    suggestions: dict[str, str] = field(default_factory=dict)  # by MatchResult.key
    asked: int = 0  # question files written in this run
    waiting: int = 0  # questions with no usable answer yet
    rejected: tuple[str, ...] = ()  # plain reasons, with the file name for a corrected answer
    no_shortlist: int = 0  # open rows with nothing to suggest from
    stale: bool = False  # exports not from today: no questions at all
    cases: tuple[ExceptionCase, ...] = ()


def plan_exceptions(
    match: MatchRun,
    exports: ExportSet,
    tracker_rows: Sequence[TrackerRow],
    rules: MatchingRules,
    rules_text: str,
) -> tuple[ExceptionCase, ...]:
    """The rows that would get a question (``Compared.has_question``), plus the open
    rows with a problem a suggestion could help with but no PO to suggest from."""
    if not match.fresh:
        return ()
    pos = summarize_pos(exports.po_lines)

    def po_numbers(cell: str | None) -> list[str]:
        return [ref.number for ref in parse_pr_po(cell, rules.pr_po).refs if ref.kind == "po"]

    history = past_pos(tracker_rows, po_numbers)
    cases = []
    for compared in match.compared:
        asks = compared.has_question
        if not asks and not QUESTION_PROBLEMS.intersection(compared.result.problems):
            continue
        invoice = to_invoice(compared.row)
        if invoice is None:  # cannot happen for a matched row
            continue
        row, result = compared.row, compared.result
        vendor = (invoice.vendor_id or "").strip().lstrip("0")
        candidates = shortlist(
            invoice, result.net_amount, pos, history.get((invoice.company, vendor), ()),
            rules.shortlist, description=row.description or "", named=po_numbers(row.pr_po),
        )
        question = exception_question(
            invoice, result, candidates, rules_text, description=row.description or ""
        )
        cases.append(ExceptionCase(result.key, row, result, candidates, question))
    return tuple(cases)


def _plain(text: str) -> str:
    """One line, and nothing a spreadsheet would read as a formula."""
    line = " ".join(text.split())
    return line.lstrip("=+-@ \t")


def _money(value) -> str:
    return f"${value:,.2f}"


def suggestion_text(answer: ExceptionAnswer, case: ExceptionCase | None = None) -> str:
    """The text for Agent Suggestion: one line, at most about 300 characters."""
    reason = _plain(answer.reasons[0]) if answer.reasons else ""
    if answer.suggestion == "po":
        head = f"PO {_plain(answer.allocations[0].po)} (confidence {answer.confidence.value})"
    elif answer.suggestion == "split":
        parts = ", ".join(f"PO {_plain(a.po)} {_money(a.amount)}" for a in answer.allocations)
        head = f"Split: {parts} (confidence {answer.confidence.value})"
    else:
        head = "Cannot tell"
    text = f"{head}: {reason}" if reason else head
    text = text.rstrip(".") + "."
    if len(text) > MAX_TEXT:
        text = text[: MAX_TEXT - 3].rstrip() + "..."
    return text


def ask_cases(
    cases: Sequence[ExceptionCase], store: FileStore, *, stale: bool = False
) -> ExceptionOutcome:
    """Write each missing question file, then read and check the answers."""
    if stale:
        return ExceptionOutcome(stale=True)
    desk = QuestionDesk(store, Ledger(store))
    suggestions: dict[str, str] = {}
    asked = waiting = no_shortlist = 0
    rejected: list[str] = []
    for case in cases:
        question = case.question
        if question is None:
            no_shortlist += 1
            continue
        before = store.exists(question_path(question.id))
        desk.ask(question)
        asked += 0 if before else 1
        outcome = desk.collect(question)
        if outcome.status == "ok" and isinstance(outcome.answer, ExceptionAnswer):
            suggestions[case.key] = suggestion_text(outcome.answer, case)
        elif outcome.status == "rejected":
            reasons = "; ".join(outcome.problems)[:300]
            rejected.append(
                f"row {case.row.row} ({question.id}): {reasons}. "
                f"Write a corrected answer as {outcome.retry_file}"
            )
        else:
            waiting += 1
    return ExceptionOutcome(
        suggestions=suggestions, asked=asked, waiting=waiting, rejected=tuple(rejected),
        no_shortlist=no_shortlist, cases=tuple(cases),
    )


def ask_exceptions(config_path: Path, today: date) -> ExceptionOutcome:
    """Read the tracker and the exports, match, and ask about the unclear rows."""
    from apagent.config import load_config
    from apagent.io.export_files import load_exports
    from apagent.io.files import LocalFileStore
    from apagent.io.tracker import read_tracker
    from apagent.match_run import run_match
    from apagent.rules import RULES_DIR, load_companies, load_export_rules, load_matching

    cfg = load_config(config_path)
    companies = load_companies()
    matching = load_matching()
    exports = load_exports(cfg.sap_exports_dir, load_export_rules(), companies)
    tracker = read_tracker(cfg.tracker_path, companies)
    rules_text = (RULES_DIR / "exception.md").read_text(encoding="utf-8")
    run = run_match(tracker.rows, exports, companies, matching, today, rules_text)
    store = LocalFileStore(cfg.agent_state_dir)
    cases = plan_exceptions(run, exports, tracker.rows, matching, rules_text)
    return ask_cases(cases, store, stale=not run.fresh)
