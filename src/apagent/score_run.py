"""``apagent score``: read what the program produced and score it against the tracker.

The reading is here (config, tracker, checks, filing plan, the review workbook built in memory);
the judging is in ``scorecard`` and is pure. Nothing is written except the question files that
``gather_checks`` and triage already write and, with ``--write``, one NEW scorecard workbook in
the ``Scoring`` folder under the automation folder (opened "xb": never overwritten). The tracker
is only read.

The review is built from the tracker as it was before the backtest (``backtest_rows``), so a
new invoice never competes with its own answer-key row for its PO or goods receipt.
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from apagent.config import DEFAULT_CONFIG, OutsideSandboxError, load_config
from apagent.review_rules import ReviewRules
from apagent.review_sheet import ReviewBook
from apagent.scorecard import (
    EmailSeen,
    NewRowOut,
    ProgramDoc,
    answer_key,
    backtest_rows,
    email_range,
    load_scorecard_rules,
    pair,
    score,
    scorecard_book,
    summary_lines,
)

SCORING_FOLDER = "Scoring"


class ScoreInputError(Exception):
    """An input the scorecard cannot do without; the message is for a person."""


class ScoreFileExistsError(Exception):
    """The scorecard file for this run already exists; nothing was written."""


class ScoreFolderMissingError(Exception):
    """The folder above ``Scoring`` is not there."""


def _norm(header: str) -> str:
    return " ".join(header.split()).casefold()


def _col(headers: Sequence[str], name: str) -> int:
    for i, h in enumerate(headers):
        if _norm(h) == _norm(name):
            return i
    raise ScoreInputError(f"The review workbook has no column {name!r}; nothing was scored.")


def gr_facts(
    *, tracker, exports, items: Sequence, planned: Sequence, companies, matching,
    rules: ReviewRules, today: date, pos_read: bool, exception_rules: str = "",
) -> dict[str, tuple[bool, bool]]:
    """(gr_checked, gr_flagged) for each "new" item (by sha256), from the same structured facts
    ``review_sheet`` uses, never from the workbook's text.

    gr_checked: the exports are fresh and the invoice had a match result (what ``gr_cell``
    sees). gr_flagged: the program wrote GR No and told a person: the result was undecided, or a
    blocking flag stopped a Yes or Partial, or a tracker row may already count the receipt
    (``lone_po_holds``). These are the conditions of ``review_sheet._new_rows_sheet``."""
    from apagent.exports import summarize_pos
    from apagent.match_run import run_match
    from apagent.review_sheet import gr_cell, lone_po_holds, prepare_new

    fresh = exports.is_fresh(today)
    pos = None
    if fresh and pos_read:
        try:
            pos = summarize_pos(exports.po_lines)
        except ValueError:
            pos = None
    news = prepare_new(items, planned, pos, companies)
    run = run_match(tracker.rows, exports, companies, matching, today, exception_rules)
    combined = run_match(tracker.rows, exports, companies, matching, today, exception_rules,
                         extra_invoices=[n.invoice for n in news if n.invoice is not None])
    keys = [n.invoice.key for n in news if n.invoice is not None]
    results = dict(zip(keys, combined.extra, strict=True))
    held = lone_po_holds(tracker.rows, run, combined, news, matching, exports.conversions)
    blockers_codes = set(rules.new_rows.no_yes_flags)
    out: dict[str, tuple[bool, bool]] = {}
    for n in news:
        result = results.get(n.invoice.key) if n.invoice else None
        gr, _, undecided = gr_cell(result, combined.fresh)
        checked = combined.fresh and result is not None and gr is not None
        flagged = False
        if checked:
            blocked = any(f.severity == "stop" or f.code in blockers_codes for f in n.item.flags)
            flagged = undecided or (gr in ("Yes", "Partial") and (
                blocked or (n.invoice is not None and n.invoice.key in held)))
        out[n.item.sha256] = (checked, flagged)
    return out


def new_row_outs(book: ReviewBook, items: Sequence, rules: ReviewRules,
                 facts: dict[str, tuple[bool, bool]]) -> dict[str, NewRowOut]:
    """What New Rows says for each "new" item (by sha256). The sheet holds one row per new
    item in the order of ``items``; a different count, or a row whose Invoice # is not the
    item's, is refused (a row could be read as another invoice's). ``facts``: ``gr_facts``."""
    news = [i for i in items if i.status == "new"]
    sheet = book.sheet(rules.sheets.new_rows)
    heads = [c.header for c in sheet.columns]
    if len(sheet.rows) != len(news):
        raise ScoreInputError(
            f"New Rows has {len(sheet.rows)} rows for {len(news)} new invoices; nothing was "
            "scored.")
    pr_po, gr = _col(heads, "PR/PO"), _col(heads, "GR")
    number = _col(heads, "Invoice #")
    out: dict[str, NewRowOut] = {}
    for item, row in zip(news, sheet.rows, strict=True):
        if str(row[number] or "").strip() != (item.invoice_number or "").strip():
            raise ScoreInputError(
                f"New Rows does not line up with the invoices: row for {row[number]!r} where "
                f"{item.invoice_number!r} was expected; nothing was scored.")
        gr_text = None if row[gr] in (None, "") else str(row[gr])
        if item.sha256 not in facts:
            raise ScoreInputError(
                f"No GR facts for invoice {item.invoice_number!r}; nothing was scored.")
        checked, flagged = facts[item.sha256]
        # The facts repeat the review's own GR logic. If they ever disagree with what the
        # workbook wrote, a GR could go unscored (a wrong Yes hidden): refuse instead.
        written = (gr_text or "").casefold()
        if (written in ("yes", "partial") and not checked) or (gr_text is None and checked):
            raise ScoreInputError(
                f"New Rows wrote GR {gr_text!r} for invoice {item.invoice_number!r}, but the "
                f"scorecard's own GR check says {'checked' if checked else 'not checked'}; "
                "nothing was scored.")
        out[item.sha256] = NewRowOut(
            pr_po=None if row[pr_po] in (None, "") else str(row[pr_po]),
            gr=gr_text, gr_flagged=flagged and gr_text is not None and gr_text.casefold() == "no",
            gr_checked=checked and gr_text is not None)
    return out


def _sent_day(sent: str | None) -> date | None:
    if not sent:
        return None
    try:
        when = datetime.fromisoformat(sent)
    except ValueError:
        try:
            return date.fromisoformat(sent[:10])
        except ValueError:
            return None
    return (when.astimezone() if when.tzinfo else when).date()


def emails_seen(triage_report, read_report) -> list[EmailSeen]:
    """One ``EmailSeen`` per email. An email Claude answered whose invoice document then could
    not be read or answered keeps that read outcome, so it is not counted as accounted for."""
    records = {r.record_id: r for r in triage_report.records}
    read_by_email: dict[str, list[str]] = {}
    for item in read_report.items:
        for c in item.carriers:
            read_by_email.setdefault(c.record_id, []).append(item.outcome)
    out = []
    for t in triage_report.items:
        record = records.get(t.record_id)
        names: tuple[str, ...] = ()
        if record is not None:
            names = tuple(str(a.get("name") or a.get("label") or "")
                          for a in record.email.get("attachments", []))
        outcome = t.outcome
        if outcome == "answered":
            for o in read_by_email.get(t.record_id, []):
                if o not in ("answered", "flagged"):
                    outcome = o
                    break
        out.append(EmailSeen(
            record_id=t.record_id, sent=_sent_day(t.sent), subject=t.subject,
            attachment_names=tuple(n for n in names if n), outcome=outcome,
            email_type=t.answer.email_type.value if t.answer is not None else None))
    return out


def _example_numbers(store, question_file: str | None) -> tuple[tuple[str, ...], bool]:
    """The invoice numbers of the vendor examples in a read question, and whether the question
    could be read."""
    if not question_file:
        return (), False
    try:
        data = json.loads(store.read_bytes(question_file))
        examples = data["data"]["vendor_examples"]
        return tuple(str(e["invoice_number"]) for e in examples if e.get("invoice_number")), True
    except Exception:
        return (), False


def write_scorecard(book: ReviewBook, formats, folder: Path, when: datetime) -> Path:
    """Create ``Scorecard <date time>.xlsx`` in ``folder`` (made if its parent is there);
    refuse if the file exists. Never overwrites."""
    from apagent.io.review_book import render

    if not folder.parent.is_dir():
        raise ScoreFolderMissingError(str(folder.parent))
    data = render(book, formats)  # build everything first: a failure writes nothing
    folder.mkdir(exist_ok=True)
    target = folder / f"Scorecard {when:%Y-%m-%d %H%M}.xlsx"
    try:
        with target.open("xb") as fh:
            fh.write(data)
    except FileExistsError:
        raise ScoreFileExistsError(str(target)) from None
    return target


@dataclass(frozen=True)
class Scored:
    lines: list[str]
    code: int
    book: ReviewBook | None = None


def collect_score(config_path: Path, today: date, show_list: bool) -> Scored:
    """Read everything, score it, and return the words and the workbook (nothing written but
    question files)."""
    from apagent.check_inputs import gather_checks
    from apagent.filing import list_existing, plan_filing
    from apagent.io.export_files import load_exports
    from apagent.io.files import FileBusyError, LocalFileStore
    from apagent.io.pdf import read_pdf
    from apagent.io.tracker import read_tracker
    from apagent.ledger import Ledger
    from apagent.questions import QuestionDesk
    from apagent.read import _load_pages
    from apagent.review_rules import load_review
    from apagent.review_run import assemble
    from apagent.rules import (
        RULES_DIR,
        load_companies,
        load_export_rules,
        load_intake,
        load_matching,
        load_naming,
        load_triage_rules_text,
    )
    from apagent.triage import run_triage

    cfg = load_config(config_path)
    companies = load_companies()
    try:
        tracker = read_tracker(cfg.tracker_path, companies)
    except FileBusyError:
        raise
    except Exception as exc:
        raise ScoreInputError(
            f"The tracker could not be read ({type(exc).__name__}: {str(exc)[:100]}). Nothing "
            "was scored.") from exc
    exports = load_exports(cfg.sap_exports_dir, load_export_rules(), companies)
    read_report, checks, pos_read, problems = gather_checks(config_path, tracker)

    store = LocalFileStore(cfg.agent_state_dir)
    desk = QuestionDesk(store, Ledger(store))
    triage_report = run_triage(store, Ledger(store), desk, read_pdf, load_intake(),
                               load_triage_rules_text())
    emails = emails_seen(triage_report, read_report)
    span = email_range(emails)
    if span is None:
        raise ScoreInputError("No email has a sent date, so there is nothing to score.")
    start, end = span

    key = answer_key(tracker.rows, start, end)
    earlier = tracker.model_copy(update={"rows": tuple(backtest_rows(tracker.rows, start))})
    ap_store = LocalFileStore(cfg.sandbox_root, make_folders=False)
    existing = list_existing(ap_store, companies)
    planned = plan_filing(checks.items, existing.files, companies, load_naming())
    rules_text = (RULES_DIR / "exception.md").read_text(encoding="utf-8")
    review_rules = load_review()
    book = assemble(
        tracker=earlier, exports=exports, items=checks.items, planned=planned,
        companies=companies, matching=load_matching(), rules=review_rules, today=today,
        pos_read=pos_read, exception_rules=rules_text,
    )
    facts = gr_facts(
        tracker=earlier, exports=exports, items=checks.items, planned=planned,
        companies=companies, matching=load_matching(), rules=review_rules, today=today,
        pos_read=pos_read, exception_rules=rules_text)
    outs = new_row_outs(book, checks.items, review_rules, facts)
    name_of = {p.sha256: p.name for p in planned}
    answers = {i.sha256: i for i in read_report.items if i.answer is not None}
    docs: list[ProgramDoc] = []
    unreadable_questions = 0
    unreadable_pdfs = 0
    for item in checks.items:
        ri = answers.get(item.sha256)
        try:
            pages = _load_pages(store, read_pdf, item.sha256)
            text: str | None = "\n".join(pages)
        except Exception:
            text, unreadable_pdfs = None, unreadable_pdfs + 1
        numbers, ok = _example_numbers(store, ri.question_file if ri else None)
        unreadable_questions += 0 if ok else 1
        docs.append(ProgramDoc(
            item=item, read=ri.answer if ri else None, page_text=text, example_numbers=numbers,
            planned_name=name_of.get(item.sha256), new_row=outs.get(item.sha256)))

    gr_measurable = exports.is_fresh(today)
    card = score(pair(key, docs), docs, key, tracker.rows, emails, load_scorecard_rules(),
                 gr_measurable)
    lines = [f"Tracker: {cfg.tracker_path.name}, saved {tracker.modified:%Y-%m-%d %H:%M}, "
             f"{len(tracker.rows)} rows; the review was built from the {len(earlier.rows)} "
             "rows received before the first email."]
    lines += [f"Not read: {p}" for p in problems]
    if unreadable_questions:
        lines.append(f"{unreadable_questions} document(s) had no readable read question, so "
                     "'saw its own row' could not be checked for them.")
    if unreadable_pdfs:
        lines.append(f"{unreadable_pdfs} PDF(s) could not be read for the text test (causes "
                     "for those are 'rule unclear').")
    lines += summary_lines(card, show_list)
    return Scored(lines, 0, scorecard_book(card))


def add_parser(subparsers) -> argparse.ArgumentParser:
    parser = subparsers.add_parser(
        "score",
        help="compare what the program produced from the sandbox emails with the team's own "
        "tracker rows, field by field, and say per plan 6.6 criterion pass, fail or not "
        "measured. A trial run prints the summary; --write creates a NEW Scorecard workbook "
        "in the Scoring folder (never overwrites; the tracker is only read; it runs triage, "
        "read and the checks first, which write question files)",
    )
    parser.add_argument("--write", action="store_true",
                        help="WRITES a new Scorecard workbook named with today's date and time")
    parser.add_argument("--today", type=date.fromisoformat, default=None,
                        help="the day the exports must be from, YYYY-MM-DD (default: today)")
    parser.add_argument("--list", action="store_true",
                        help="also list every miss, unpaired row and document")
    return parser


def run(args: argparse.Namespace) -> int:
    from apagent.io.files import FileBusyError
    from apagent.review_rules import load_review

    config_path = Path(getattr(args, "config", None) or DEFAULT_CONFIG)
    today = args.today or date.today()
    try:
        scored = collect_score(config_path, today, bool(args.list))
    except ScoreInputError as exc:
        print(f"REFUSED: {exc}")
        return 1
    except FileBusyError as exc:
        print(f"A file is busy or not synced yet ({exc}); try again.")
        return 1
    for line in scored.lines:
        print(line)
    if not args.write:
        print("TRIAL RUN: no scorecard was written. Add --write to create it. (Question files "
              "may have been written into _agent, as `apagent file` does.)")
        return scored.code
    cfg = load_config(config_path)
    assert scored.book is not None
    try:
        folder = cfg.guard(cfg.automation_dir / SCORING_FOLDER)
        path = write_scorecard(scored.book, load_review().formats, folder, datetime.now())
    except OutsideSandboxError as exc:
        print(f"REFUSED: {exc}")
        return 1
    except ScoreFileExistsError as exc:
        print(f"REFUSED: this file already exists, nothing was written: {exc}")
        return 1
    except ScoreFolderMissingError as exc:
        print(f"REFUSED: the folder is not there, nothing was written: {exc}")
        return 1
    print(f"Written: {path}")
    return scored.code
