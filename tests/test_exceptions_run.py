"""Asking for PO suggestions on unclear rows (plan §4.1 #8). Made-up data only."""

import json

from tests.test_match_run import PO1, PO2, TODAY, exports, po, row

from apagent.answers import ExceptionAnswer
from apagent.exceptions_run import ask_cases, plan_exceptions, suggestion_text
from apagent.io.files import LocalFileStore
from apagent.match_run import run_match
from apagent.rules import load_companies, load_matching

RULES = load_matching()


def setup(rows, lines, saved=TODAY):
    ex = exports(lines, saved=saved)
    run = run_match(rows, ex, load_companies(), RULES, TODAY, "rules v1")
    return plan_exceptions(run, ex, rows, RULES, "rules v1"), run


def open_rows():
    return [row(3, "No", pr_po="No"), row(4, "No", pr_po="No", vendor_id="999")]


def test_one_question_per_unclear_row_with_a_shortlist():
    cases, _ = setup(open_rows(), [po(PO1), po(PO2)])
    by_row = {c.row.row: c for c in cases}
    assert by_row[3].question is not None
    assert set(by_row[3].question.data["candidate_pos"]) == {PO1, PO2}
    assert by_row[4].question is None  # this vendor has no open PO


def test_nothing_for_a_row_that_matched():
    cases, _ = setup([row(5, "Yes")], [po()])
    assert cases == ()


def test_stale_exports_give_no_questions(tmp_path):
    cases, run = setup(open_rows(), [po(PO1)], saved=TODAY.replace(day=13))
    assert cases == ()
    out = ask_cases(cases, LocalFileStore(tmp_path), stale=not run.fresh)
    assert out.stale and out.asked == 0
    assert not (tmp_path / "questions").exists()


def files(tmp_path):
    return sorted(p.name for p in (tmp_path / "questions").glob("*"))


def test_rerun_writes_nothing_new_and_a_changed_question_is_a_new_file(tmp_path):
    store = LocalFileStore(tmp_path)
    cases, _ = setup(open_rows(), [po(PO1), po(PO2)])
    first = ask_cases(cases, store)
    assert first.asked == 1 and first.waiting == 1 and first.no_shortlist == 1
    again = ask_cases(cases, store)
    assert again.asked == 0 and again.waiting == 1
    assert len(files(tmp_path)) == 1
    cases2, _ = setup(open_rows(), [po(PO1), po(PO2, to_invoice="50.00")])
    assert ask_cases(cases2, store).asked == 1
    assert len(files(tmp_path)) == 2


def answer(tmp_path, question, body, name=None):
    path = tmp_path / "answers" / (name or f"{question.id}.answer.json")
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps({"question_id": question.id, "answer": body}), encoding="utf-8")


def good(allocs, suggestion="po", reasons=("Used before",)):
    return {"suggestion": suggestion, "allocations": allocs, "reasons": list(reasons),
            "confidence": "medium"}


def test_valid_answer_becomes_a_suggestion_and_nothing_else(tmp_path):
    store = LocalFileStore(tmp_path)
    rows = open_rows()
    cases, _ = setup(rows, [po(PO1), po(PO2)])
    q = cases[0].question
    answer(tmp_path, q, good([{"po": PO2, "amount": "1000.00"}]))
    out = ask_cases(cases, store)
    assert out.suggestions == {"row3": f"PO {PO2} (confidence medium): Used before."}
    assert out.waiting == 0 and out.rejected == ()
    # nothing was put into the row's PR/PO, and the result's GR is the calculation's
    assert cases[0].row.pr_po == "No" and cases[0].result.gr != "Yes"


def test_po_off_the_shortlist_is_rejected_with_the_retry_file(tmp_path):
    store = LocalFileStore(tmp_path)
    cases, _ = setup(open_rows(), [po(PO1), po(PO2)])
    q = cases[0].question
    answer(tmp_path, q, good([{"po": "4599999999", "amount": "1000.00"}]))
    out = ask_cases(cases, store)
    assert out.suggestions == {} and len(out.rejected) == 1
    assert "not on the shortlist" in out.rejected[0]
    assert f"answers/{q.id}.answer.2.json" in out.rejected[0]


def test_split_that_does_not_add_up_is_rejected(tmp_path):
    store = LocalFileStore(tmp_path)
    cases, _ = setup(open_rows(), [po(PO1), po(PO2)])
    q = cases[0].question
    body = good([{"po": PO1, "amount": "600.00"}, {"po": PO2, "amount": "300.00"}], "split")
    answer(tmp_path, q, body)
    out = ask_cases(cases, store)
    assert out.suggestions == {} and "add up" in out.rejected[0]


# --- Text ---------------------------------------------------------------------------


def parsed(body):
    return ExceptionAnswer.model_validate(body)


def test_text_for_po_split_and_cannot_tell():
    po_text = suggestion_text(parsed(good([{"po": PO1, "amount": "1000.00"}])), None)
    assert po_text == f"PO {PO1} (confidence medium): Used before."
    split = good([{"po": PO1, "amount": "600"}, {"po": PO2, "amount": "400"}], "split",
                 ("Two deliveries.", "Second"))
    assert suggestion_text(parsed(split), None) == (
        f"Split: PO {PO1} $600.00, PO {PO2} $400.00 (confidence medium): Two deliveries."
    )
    cannot = suggestion_text(parsed(good([], "cannot_tell", ("Too thin",))), None)
    assert cannot == "Cannot tell: Too thin."


def test_formula_looking_text_is_neutralised_and_long_text_cut():
    a = parsed(good([{"po": PO1, "amount": "10"}], reasons=("=HYPERLINK(\"x\")\nline two",)))
    text = suggestion_text(a, None)
    assert "\n" not in text and not text.startswith(("=", "+", "-", "@"))
    assert ": HYPERLINK" in text
    long = parsed(good([{"po": PO1, "amount": "10"}], reasons=("word " * 200,)))
    assert len(suggestion_text(long, None)) <= 300
