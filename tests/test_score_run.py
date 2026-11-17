"""The reading side of the scorecard: New Rows mapping, emails, the workbook. Made-up data."""

from __future__ import annotations

from datetime import date, datetime
from types import SimpleNamespace

import openpyxl
import pytest

from apagent.answers import EmailType, TriageAnswer
from apagent.rules import load_matching
from apagent.score_run import (
    ScoreFileExistsError,
    ScoreFolderMissingError,
    ScoreInputError,
    emails_seen,
    gr_facts,
    new_row_outs,
    write_scorecard,
)
from apagent.scorecard import scorecard_book
from apagent.triage import Carrier, TriageItem
from review_fixtures import (
    COMPANIES,
    PO1,
    RULES,
    TODAY,
    book,
    exports,
    flag,
    item,
    planned_for,
    po,
    tracker,
    trow,
)

WHEN = datetime(2026, 11, 17, 9, 30)


def facts_of(items, lines, rows, saved=TODAY):
    return gr_facts(
        tracker=tracker(rows), exports=exports(lines, saved=saved), items=items,
        planned=[planned_for(i) for i in items], companies=COMPANIES, matching=load_matching(),
        rules=RULES, today=TODAY, pos_read=True)


def outs(items, lines, rows, saved=TODAY):
    b = book(items=items, lines=lines, rows=rows, saved=saved)
    return new_row_outs(b, items, RULES, facts_of(items, lines, rows, saved))


def test_new_row_outs_reads_pr_po_and_gr_by_header():
    items = [item("INV-1", status="new", printed_pos=(PO1,))]
    out = outs(items, [po(PO1, delivered="1000.00")], [])[items[0].sha256]
    assert out.pr_po == PO1
    assert out.gr in ("Yes", "Partial", "No")
    assert out.gr_checked and not out.gr_flagged


def test_only_new_items_get_a_row_and_a_count_mismatch_is_refused():
    items = [item("INV-1"), item("INV-2", status="known", tracker_row=1)]
    b = book(items=items, lines=[po(PO1)], rows=[trow(1)])
    facts = facts_of(items, [po(PO1)], [trow(1)])
    assert list(new_row_outs(b, items, RULES, facts)) == [items[0].sha256]
    with pytest.raises(ScoreInputError):
        new_row_outs(b, [item("INV-1"), item("INV-3")], RULES, facts)


def test_a_row_for_another_invoice_number_is_refused():
    items = [item("INV-1")]
    b = book(items=items, lines=[po(PO1)], rows=[])
    other = [item("INV-2")]
    with pytest.raises(ScoreInputError, match="line up"):
        new_row_outs(b, other, RULES, facts_of(other, [po(PO1)], []))


def test_gr_facts_that_disagree_with_the_workbook_are_refused():
    items = [item("INV-1", status="new", printed_pos=(PO1,))]
    lines, rows = [po(PO1, delivered="1000.00")], []
    b = book(items=items, lines=lines, rows=rows)
    facts = facts_of(items, lines, rows)
    with pytest.raises(ScoreInputError, match="No GR facts"):
        new_row_outs(b, items, RULES, {})
    sha = items[0].sha256
    written = new_row_outs(b, items, RULES, facts)[sha].gr
    assert written == "Yes"
    with pytest.raises(ScoreInputError, match="GR check says"):
        new_row_outs(b, items, RULES, {sha: (False, False)})


def test_gr_not_checked_when_the_exports_are_not_from_today():
    items = [item("INV-1")]
    out = outs(items, [po(PO1)], [trow(1)], saved=date(2026, 11, 10))[items[0].sha256]
    assert out.gr == "No" and not out.gr_checked


def test_gr_checked_ignores_agent_notes_text():
    # Claude's reading notes land in Agent Notes; they must never decide gr_checked
    items = [item("INV-1", read_notes="GR not checked, please look")]
    out = outs(items, [po(PO1)], [])[items[0].sha256]
    assert out.gr_checked


def test_a_stop_flag_that_stops_a_yes_is_flagged():
    items = [item("INV-1", flags=(flag("stop", "bad company", code="company_unclear"),))]
    out = outs(items, [po(PO1)], [])[items[0].sha256]
    assert out.gr == "No" and out.gr_flagged


def test_a_blocking_flag_that_forces_gr_no_is_flagged():
    copy = flag("flag", "maybe a copy", code="duplicate_tracker_probable")
    items = [item("INV-1", flags=(copy,))]
    out = outs(items, [po(PO1, delivered="1000.00")], [trow(1)])[items[0].sha256]
    assert out.gr_flagged and out.gr == "No"


def test_a_plain_no_is_not_flagged():
    items = [item("INV-1")]
    out = outs(items, [po(PO1, delivered="0.00")], [])[items[0].sha256]
    assert out.gr == "No" and out.gr_checked and not out.gr_flagged


def _triage(record_id, outcome, subject, email_type=None, sent="2026-11-12T09:00:00"):
    answer = None
    if email_type:
        answer = TriageAnswer(email_type=EmailType(email_type), confidence="high", reason="r")
    return TriageItem(record_id=record_id, outcome=outcome, sent=sent, subject=subject,
                      answer=answer)


def test_emails_seen_uses_the_triage_outcome_and_read_outcomes():
    triage = SimpleNamespace(
        items=[_triage("a", "answered", "Inv 1", "invoice"),
               _triage("b", "answered", "Inv 2", "invoice"),
               _triage("c", "waiting", "Inv 3")],
        records=[SimpleNamespace(record_id="a", email={"attachments": [{"name": "a.pdf"}]}),
                 SimpleNamespace(record_id="b", email={"attachments": [{"label": "b1"}]})])
    reads = SimpleNamespace(items=[
        SimpleNamespace(outcome="answered", carriers=(Carrier("a", "x", None),)),
        SimpleNamespace(outcome="unavailable", carriers=(Carrier("b", "y", None),)),
    ])
    seen = {e.record_id: e for e in emails_seen(triage, reads)}
    assert seen["a"].outcome == "answered" and seen["a"].attachment_names == ("a.pdf",)
    assert seen["a"].email_type == "invoice" and seen["a"].sent == date(2026, 11, 12)
    assert seen["b"].outcome == "unavailable" and seen["b"].attachment_names == ("b1",)
    assert seen["c"].outcome == "waiting"


def make_card():
    from test_scorecard import krow, pdoc, run

    return run([krow(1)], [pdoc(currency="CAD")])


def test_writes_three_sheets_into_a_new_scoring_folder(tmp_path):
    folder = tmp_path / "Scoring"
    path = write_scorecard(scorecard_book(make_card()), RULES.formats, folder, WHEN)
    assert path == folder / "Scorecard 2026-11-17 0930.xlsx"
    wb = openpyxl.load_workbook(path)
    assert wb.sheetnames == ["Summary", "Misses", "Unpaired"]
    assert wb["Misses"].max_row == 2  # header plus the one miss


def test_refuses_to_overwrite_and_leaves_the_file_alone(tmp_path):
    folder = tmp_path / "Scoring"
    b = scorecard_book(make_card())
    path = write_scorecard(b, RULES.formats, folder, WHEN)
    before = path.read_bytes()
    with pytest.raises(ScoreFileExistsError):
        write_scorecard(b, RULES.formats, folder, WHEN)
    assert path.read_bytes() == before
    assert len(list(folder.iterdir())) == 1
    write_scorecard(b, RULES.formats, folder, datetime(2026, 11, 17, 9, 31))
    assert len(list(folder.iterdir())) == 2


def test_missing_parent_folder_writes_nothing(tmp_path):
    with pytest.raises(ScoreFolderMissingError):
        write_scorecard(scorecard_book(make_card()), RULES.formats,
                        tmp_path / "nope" / "Scoring", WHEN)
    assert list(tmp_path.iterdir()) == []
