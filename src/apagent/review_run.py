"""Gather the inputs of the review workbook and build it (plan §6.4).

``assemble`` takes everything already read and is pure; ``run_review`` does the reading
(tracker, exports, the checks, the filing plan). Nothing is written to any file here: the
workbook is written by ``io.review_book.write_review``, and the tracker is never written.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from pathlib import Path

from apagent.check import CheckedInvoice
from apagent.config import Config, load_config
from apagent.exports import ExportSet, PoSummary, summarize_pos
from apagent.filing import Planned
from apagent.io.tracker import TrackerRead
from apagent.match_run import run_match
from apagent.remind import chase_list
from apagent.remind_rules import RemindRules, load_remind
from apagent.review_items import ForYouItem
from apagent.review_rules import ReviewRules, load_review
from apagent.review_sheet import ReviewBook, build_review, prepare_new
from apagent.rules import CompanyRules, MatchingRules


def assemble(
    *,
    tracker: TrackerRead,
    exports: ExportSet,
    items: Sequence[CheckedInvoice],
    planned: Sequence[Planned],
    companies: CompanyRules,
    matching: MatchingRules,
    rules: ReviewRules,
    today: date,
    pos_read: bool = True,
    exception_rules: str = "",
    extra_items: Sequence[ForYouItem] = (),
    log_lines: Sequence[str] = (),
    remind_rules: RemindRules | None = None,
    paste_headers: Sequence[str] = (),
    suggestions: Mapping[str, str] = {},  # noqa: B006 - read only
) -> ReviewBook:
    """``remind_rules``: given, the Chase List is built (from the tracker-only run, with the
    reminder workbook's ``paste_headers``); None leaves that sheet header only. ``suggestions``:
    Claude's texts by ``MatchResult.key``, shown in Agent Suggestion / For You only."""
    fresh = exports.is_fresh(today)
    pos: dict[str, PoSummary] | None = None
    if fresh and pos_read:
        try:
            pos = summarize_pos(exports.po_lines)
        except ValueError:  # a PO whose lines disagree: the list cannot be trusted
            pos = None
    news = prepare_new(items, planned, pos, companies)
    # Two runs. The tracker's own rows are judged alone, exactly as `apagent match` does, so a
    # new invoice can never take a receipt the team already gave a tracker row. The new
    # invoices take their result from the combined run, and build_review holds back any whose
    # receipt a tracker row may already count.
    run = run_match(tracker.rows, exports, companies, matching, today, exception_rules)
    new_run = run_match(
        tracker.rows, exports, companies, matching, today, exception_rules,
        extra_invoices=[n.invoice for n in news if n.invoice is not None],
    )
    chase = None
    notes = list(log_lines)
    if remind_rules is not None:
        chase = chase_list(
            tracker.rows, run, pos, exports.conversions, today, remind_rules, matching=matching,
            paste_headers=paste_headers, tracker_headers=tracker.headers or None,
        )
        line = (f"Chase list: {len(chase.rows)} to remind, {chase.not_due} not due yet "
                f"(chased in the last {remind_rules.rules.days_between} days)")
        if chase.settled:
            line += f", {chase.settled} left out because the goods receipt is already complete"
        notes.append(line + ".")
    return build_review(
        items=items, news=news, run=run, new_run=new_run, tracker=tracker, rules=rules,
        companies=companies, matching=matching, conversions=exports.conversions, pos=pos,
        extra_items=extra_items, log_lines=notes, chase=chase, suggestions=suggestions,
    )


class ReviewInputError(Exception):
    """An input the review cannot do without could not be read; the message is for a person."""


def problem_items(problems: Sequence[str]) -> list[ForYouItem]:
    """One For You item for each input that could not be read (Vendor Items, PO list, AWS map,
    remembered names): the review is built without it and says so."""
    return [
        ForYouItem(source="exports", kind="input_unreadable", company=None, subject="Inputs",
                   text=f"{problem} The review was built without it.")
        for problem in problems
    ]


def reminder_headers(
    config: Config, rules: RemindRules
) -> tuple[tuple[str, ...], list[ForYouItem]]:
    """The paste columns from the reminder workbook (read only). When it cannot be read (or its
    path leaves the sandbox) the list in rules/remind.toml is used and a For You item says so."""
    from apagent.config import OutsideSandboxError
    from apagent.io.reminder_book import ReminderBookError, read_paste_headers, reminder_book_path

    def fallback(why: str) -> tuple[tuple[str, ...], list[ForYouItem]]:
        item = ForYouItem(
            source="exports", kind="reminder_book_unreadable", company=None,
            subject="AP Reminder Emails",
            text=f"The AP Reminder Emails workbook could not be read ({why}), so the Chase List "
                 "uses the usual paste columns. Check they still match the tool's table.")
        return rules.workbook.fallback_headers, [item]

    try:
        path = reminder_book_path(config, rules.workbook)
    except OutsideSandboxError:
        return fallback("its path in rules/remind.toml is outside the sandbox")
    try:
        headers = read_paste_headers(path, rules.workbook)
    except ReminderBookError as exc:
        return fallback(str(exc))
    norm = [" ".join(h.split()).casefold() for h in headers]
    usual = [" ".join(h.split()).casefold() for h in rules.workbook.fallback_headers]
    if norm == usual:
        return headers, []
    return headers, [ForYouItem(
        source="exports", kind="reminder_book_layout_differs", company=None,
        subject="AP Reminder Emails",
        text="The reminder workbook's paste columns differ from the usual ones; the chase list "
             "follows the workbook.")]


def run_review(
    config_path: Path,
    today: date,
    extra_items: Sequence[ForYouItem] = (),
    log_lines: Sequence[str] = (),
    suggestions: Mapping[str, str] = {},  # noqa: B006 - read only
) -> ReviewBook:
    """Read everything and build the review book. Like ``checks`` and ``file`` it first makes
    sure the triage and read question files exist (the only thing written).

    The tracker is read once and handed to the checks. If it cannot be read the review is
    refused (``ReviewInputError``): without it every tracker invoice would look new."""
    from apagent.check_inputs import gather_checks
    from apagent.filing import list_existing, plan_filing
    from apagent.io.export_files import load_exports
    from apagent.io.files import FileBusyError, LocalFileStore
    from apagent.io.tracker import read_tracker
    from apagent.rules import (
        RULES_DIR,
        load_companies,
        load_export_rules,
        load_matching,
        load_naming,
    )

    cfg = load_config(config_path)
    companies = load_companies()
    try:
        tracker = read_tracker(cfg.tracker_path, companies)
    except FileBusyError:
        raise
    except Exception as exc:
        raise ReviewInputError(
            f"The tracker could not be read ({type(exc).__name__}: {str(exc)[:100]}). Nothing "
            "was built: without the tracker every invoice would look new."
        ) from exc
    exports = load_exports(cfg.sap_exports_dir, load_export_rules(), companies)
    _, checks, pos_read, problems = gather_checks(config_path, tracker)
    notes = list(log_lines)
    notes.append(f"Tracker: {cfg.tracker_path.name}, saved {tracker.modified:%Y-%m-%d %H:%M}, "
                 f"{len(tracker.rows)} rows.")
    for f in exports.files:
        notes.append(f"Export: {f.file_name}, saved {f.modified:%Y-%m-%d %H:%M}, "
                     f"{f.rows_kept} rows of our companies.")
    notes += [f"Export problem: {p}" for p in exports.problems]
    notes += [f"Not read: {p}" for p in problems]
    ap_store = LocalFileStore(cfg.sandbox_root, make_folders=False)
    existing = list_existing(ap_store, companies)
    for folder in existing.missing:
        notes.append(f"This folder is not there: {folder}; the check for copies the team "
                     "already has is incomplete.")
    planned = plan_filing(checks.items, existing.files, companies, load_naming())
    rules_text = (RULES_DIR / "exception.md").read_text(encoding="utf-8")
    remind_rules = load_remind()
    paste_headers, reminder_items = reminder_headers(cfg, remind_rules)
    return assemble(
        tracker=tracker, exports=exports, items=checks.items, planned=planned,
        companies=companies, matching=load_matching(), rules=load_review(), today=today,
        pos_read=pos_read, exception_rules=rules_text,
        extra_items=[*problem_items(problems), *reminder_items, *extra_items], log_lines=notes,
        remind_rules=remind_rules, paste_headers=paste_headers, suggestions=suggestions,
    )
