"""The scorecard: pairing, verdicts, causes and the §6.6 criteria. Made-up data only."""

from __future__ import annotations

from datetime import date
from decimal import Decimal as D

import pytest

from apagent.answers import ReadAnswer
from apagent.io.review_book import render
from apagent.io.tracker import TrackerRow
from apagent.review_rules import load_review
from apagent.scorecard import (
    EmailSeen,
    NewRowOut,
    ProgramDoc,
    answer_key,
    backtest_rows,
    email_range,
    pair,
    parse_rules,
    score,
    scorecard_book,
    summary_lines,
)
from apagent.scorecard import load_scorecard_rules as load_rules
from review_fixtures import flag, item, sha_of

RULES = load_rules()
DAY = date(2026, 11, 10)


def krow(n=1, number="INV-1", **over) -> TrackerRow:
    base = {
        "row": n, "date_received": DAY, "company": "1391", "company_label": "1391 - US",
        "vendor_id": "100", "vendor_name": "Northwind", "invoice_number": number,
        "invoice_date": DAY, "currency": "USD", "amount": D("100.00"), "status": "Pending",
    }
    return TrackerRow.model_validate(base | over)


def read_answer(**over) -> ReadAnswer:
    def r(v):
        return {"value": v, "confidence": "high", "page": None if v is None else 1}

    data = {
        "document_type": "invoice", "vendor_name": r("Northwind"), "invoice_number": r("INV-1"),
        "invoice_date": r("2026-11-10"), "currency": r("USD"), "total": r("100.00"),
        "tax": r(None), "gst": r(None), "qst": r(None), "billed_entity": r(None),
        "account_number": r(None), "service_period": r(None), "remit_to": r(None),
        "suggested_description": "Parts",
    }
    for k, v in over.items():
        data[k] = r(v) if k != "document_type" else v
    return ReadAnswer.model_validate(data)


def pdoc(number="INV-1", *, sha=None, read=None, text=None, examples=(), name=None,
         new_row=None, **over) -> ProgramDoc:
    it = item(number=number or "x", **({"sha256": sha} if sha else {}) | over)
    if number is None:
        it = it.model_copy(update={"invoice_number": None})
    return ProgramDoc(item=it, read=read, page_text=text, example_numbers=tuple(examples),
                      planned_name=name, new_row=new_row)


def run(rows, docs, emails=(), all_rows=None, gr_measurable=True, rules=RULES):
    return score(pair(rows, docs), docs, rows, all_rows if all_rows is not None else rows,
                 list(emails), rules, gr_measurable)


def verdicts(card, field):
    return {f.field: f for f in card.findings}.get(field)


def stat(card, field):
    return next(s for s in card.stats if s.field == field)


def criterion(card, text):
    return next(c for c in card.criteria if text in c.name)


# --- ranges and the answer key ----------------------------------------------------------------


def test_email_range_and_empty():
    emails = [EmailSeen(record_id="a", sent=date(2026, 11, 3), subject="s", attachment_names=(),
                        outcome="answered", email_type="invoice"),
              EmailSeen(record_id="b", sent=date(2026, 11, 9), subject="s", attachment_names=(),
                        outcome="answered", email_type="invoice"),
              EmailSeen(record_id="c", sent=None, subject="s", attachment_names=(),
                        outcome="answered", email_type=None)]
    assert email_range(emails) == (date(2026, 11, 3), date(2026, 11, 9))
    assert email_range([]) is None


def test_answer_key_is_inclusive_and_backtest_is_the_rest():
    rows = [krow(1, date_received=date(2026, 11, 2)), krow(2, date_received=date(2026, 11, 3)),
            krow(3, date_received=date(2026, 11, 9)), krow(4, date_received=date(2026, 11, 10)),
            krow(5, date_received=None)]
    start, end = date(2026, 11, 3), date(2026, 11, 9)
    assert [r.row for r in answer_key(rows, start, end)] == [2, 3]
    # the tracker as it was before the backtest: undated rows and rows before the start
    assert [r.row for r in backtest_rows(rows, start)] == [1, 5]


# --- pairing ----------------------------------------------------------------------------------


def test_pairs_on_the_same_normalised_number():
    p = pair([krow(1, "0012-34")], [pdoc("1234")])
    assert len(p.pairs) == 1 and p.pairs[0].how == "number"


def test_wrong_company_still_pairs_and_shows_as_wrong_company():
    rows = [krow(1, company="1280")]
    card = run(rows, [pdoc(company="1391")])
    assert len(card.pairs) == 1
    assert verdicts(card, "company").verdict == "wrong"


def test_repeat_never_pairs():
    docs = [pdoc("INV-1", status="repeat", repeat_of=sha_of("x"))]
    p = pair([krow(1)], docs)
    assert not p.pairs and len(p.repeats) == 1
    assert [r.row for r in p.unpaired_rows] == [1]


def test_one_doc_never_pairs_two_rows():
    rows = [krow(1, "INV-1", vendor_id="100"), krow(2, "INV-1", vendor_id="200")]
    p = pair(rows, [pdoc("INV-1", supplier_id="100")])
    assert [(x.row.row) for x in p.pairs] == [1]
    assert [r.row for r in p.unpaired_rows] == [2]


def test_number_group_narrowed_by_vendor_then_amount_then_date():
    rows = [krow(1, "A-1001", vendor_id="100"), krow(2, "A-1001", vendor_id="200")]
    docs = [pdoc("A-1001", sha=sha_of("1"), supplier_id="200"),
            pdoc("A-1001", sha=sha_of("2"), supplier_id="100")]
    p = pair(rows, docs)
    assert {(x.row.row, x.doc.item.supplier_id): x.how for x in p.pairs} == {
        (1, "100"): "number+vendor", (2, "200"): "number+vendor"}
    rows = [krow(1, "A-1001", amount=D("5.00")), krow(2, "A-1001", amount=D("6.00"))]
    docs = [pdoc("A-1001", sha=sha_of("1"), amount=D("6.00")),
            pdoc("A-1001", sha=sha_of("2"), amount=D("5.00"))]
    p = pair(rows, docs)
    assert sorted((x.row.row, x.doc.item.amount) for x in p.pairs) == [(1, D("5.00")),
                                                                        (2, D("6.00"))]
    assert all(x.how == "number+vendor+amount" for x in p.pairs)
    rows = [krow(1, "A-1001", invoice_date=date(2026, 11, 1)),
            krow(2, "A-1001", invoice_date=date(2026, 11, 2))]
    docs = [pdoc("A-1001", sha=sha_of("1"), invoice_date=date(2026, 11, 2)),
            pdoc("A-1001", sha=sha_of("2"), invoice_date=date(2026, 11, 1))]
    p = pair(rows, docs)
    assert len(p.pairs) == 2 and p.pairs[0].how == "number+vendor+amount+date"


def test_ambiguous_group_is_reported_and_not_scored():
    rows = [krow(1, "A-1001")]
    docs = [pdoc("A-1001", sha=sha_of("1")), pdoc("A-1001", sha=sha_of("2"))]
    p = pair(rows, docs)
    assert not p.pairs and len(p.ambiguous) == 1
    assert [r.row for r in p.ambiguous[0].rows] == [1] and len(p.ambiguous[0].docs) == 2
    # the members take no part in a later tier either
    assert not p.unpaired_rows and not p.unpaired_docs
    card = run(rows, docs)
    assert card.findings == () and all(s.scored == 0 for s in card.stats)
    assert len(card.ambiguous) == 1


def test_later_known_copy_steps_aside_for_the_first_arrival():
    # The invoice came first as new (row 1 not yet entered), then again in a reminder after the
    # team had entered it: the checks call the second "known" with tracker_row 1.
    rows = [krow(1, "A-1001")]
    first = pdoc("A-1001", sha=sha_of("1"))
    later = pdoc("A-1001", sha=sha_of("2"), status="known", tracker_row=1)
    p = pair(rows, [later, first])
    assert [(x.row.row, x.doc.item.sha256) for x in p.pairs] == [(1, sha_of("1"))]
    assert not p.ambiguous and [d.item.sha256 for d in p.unpaired_docs] == [sha_of("2")]
    card = run(rows, [later, first])
    assert "already known" in card.unpaired_docs[0].why


def test_known_copy_of_another_row_still_makes_the_group_ambiguous():
    rows = [krow(1, "A-1001")]
    docs = [pdoc("A-1001", sha=sha_of("1")),
            pdoc("A-1001", sha=sha_of("2"), status="known", tracker_row=7)]
    p = pair(rows, docs)
    assert not p.pairs and len(p.ambiguous) == 1


def test_only_known_copies_left_pair_as_before():
    # every document of the group is a known copy: nothing steps aside, the narrowing decides
    rows = [krow(1, "A-1001")]
    docs = [pdoc("A-1001", sha=sha_of("1"), status="known", tracker_row=1)]
    p = pair(rows, docs)
    assert len(p.pairs) == 1


def test_file_name_not_scored_for_a_known_invoice():
    card = run([krow(1, file_name="Northwind Inv. INV-1.pdf")],
               [pdoc(name=None, status="known", tracker_row=1)])
    assert stat(card, "file_name").not_scored == 1 and verdicts(card, "file_name") is None


def test_file_name_note_does_not_follow_pr_po_or_company():
    card = run([krow(1, file_name="Northwind Inv. INV-1.pdf", company="1279")],
               [pdoc(name="Northwind Inv. INV-l.pdf")])
    f = verdicts(card, "file_name")
    assert f.verdict == "wrong" and f.note == ""


def test_probable_number_with_same_amount_pairs():
    p = pair([krow(1, "INV-2025-142844")], [pdoc("142844")])
    assert [x.how for x in p.pairs] == ["probable number+amount"]


def test_probable_number_with_other_amount_does_not_pair():
    p = pair([krow(1, "INV-2025-142844")], [pdoc("142844", amount=D("5.00"))])
    assert not p.pairs


def test_probable_needs_a_unique_candidate_on_both_sides():
    rows = [krow(1, "INV-2025-142844"), krow(2, "XX-142844")]
    p = pair(rows, [pdoc("142844")])
    assert not p.pairs


def test_no_number_agreement_pairs_on_vendor_amount_date():
    p = pair([krow(1, "ABC")], [pdoc("ZZZ")])
    assert [x.how for x in p.pairs] == ["vendor+amount+date"]


def test_no_number_agreement_other_amount_or_date_does_not_pair():
    assert not pair([krow(1, "ABC")], [pdoc("ZZZ", amount=D("1.00"))]).pairs
    assert not pair([krow(1, "ABC")], [pdoc("ZZZ", invoice_date=date(2026, 1, 1))]).pairs


def test_no_number_agreement_uses_company_when_a_supplier_is_missing():
    p = pair([krow(1, "ABC")], [pdoc("ZZZ", supplier_id=None)])
    assert [x.how for x in p.pairs] == ["company+amount+date"]
    assert not pair([krow(1, "ABC")], [pdoc("ZZZ", supplier_id=None, company="1280")]).pairs


def test_tier3_needs_uniqueness():
    rows = [krow(1, "ABC"), krow(2, "DEF")]
    assert not pair(rows, [pdoc("ZZZ")]).pairs


def test_a_doc_with_no_number_pairs_by_tier_three():
    p = pair([krow(1, "ABC")], [pdoc(None, sha=sha_of("z"))])
    assert len(p.pairs) == 1


# --- field verdicts ---------------------------------------------------------------------------


def test_all_right_gives_no_findings():
    card = run([krow(1)], [pdoc()])
    assert card.findings == ()
    for f in ("company", "vendor_id", "vendor_name", "invoice_number", "invoice_date",
              "currency", "amount", "sign"):
        assert stat(card, f).right == 1


def test_vendor_name_ignores_case_spaces_and_trailing_punctuation():
    card = run([krow(1, vendor_name="NORTHWIND  Inc.")], [pdoc(vendor="northwind inc")])
    assert stat(card, "vendor_name").right == 1


def test_vendor_id_compares_the_supplier_key_without_leading_zeros():
    card = run([krow(1, vendor_id="0000100")], [pdoc(supplier_id="100")])
    assert stat(card, "vendor_id").right == 1


def test_wrong_value_is_wrong_and_blank_program_value_is_missing():
    card = run([krow(1)], [pdoc(currency="CAD", invoice_date=None)])
    assert verdicts(card, "currency").verdict == "wrong"
    assert verdicts(card, "invoice_date").verdict == "missing"


def test_blank_key_is_not_scored():
    card = run([krow(1, currency=None, invoice_date=None, vendor_name="")], [pdoc()])
    assert stat(card, "currency").not_scored == 1 and stat(card, "currency").scored == 0
    assert stat(card, "invoice_date").not_scored == 1
    assert stat(card, "vendor_name").not_scored == 1


def test_flag_with_a_listed_code_turns_wrong_into_flagged():
    flags = (flag("flag", "check", code="date_old"),)
    card = run([krow(1)], [pdoc(invoice_date=date(2020, 1, 1), flags=flags)])
    assert verdicts(card, "invoice_date").verdict == "flagged"
    # the same flag does not excuse another field
    card = run([krow(1)], [pdoc(currency="CAD", flags=flags)])
    assert verdicts(card, "currency").verdict == "wrong"


def test_a_note_severity_flag_does_not_count():
    flags = (flag("note", "fyi", code="date_old"),)
    card = run([krow(1)], [pdoc(invoice_date=date(2020, 1, 1), flags=flags)])
    assert verdicts(card, "invoice_date").verdict == "wrong"


def test_a_stop_flag_counts_and_a_code_on_no_list_never_does():
    card = run([krow(1)], [pdoc(currency="CAD", flags=(flag("stop", "x", "currency_unknown"),))])
    assert verdicts(card, "currency").verdict == "flagged"
    card = run([krow(1)], [pdoc(currency="CAD", flags=(flag("stop", "x", "duplicate_tracker"),))])
    assert verdicts(card, "currency").verdict == "wrong"


def test_whole_invoice_flag_counts_for_every_field():
    flags = (flag("stop", "no pdf", code="pdf_unavailable"),)
    card = run([krow(1)], [pdoc(currency="CAD", company="1280", flags=flags)])
    assert verdicts(card, "currency").verdict == "flagged"
    assert verdicts(card, "company").verdict == "flagged"


def test_hold_flags_only_missing_values():
    card = run([krow(1)], [pdoc(status="hold", currency="CAD", amount=None)])
    assert verdicts(card, "currency").verdict == "wrong"  # present but wrong: still wrong
    assert verdicts(card, "amount").verdict == "flagged"  # missing: a person was told


def test_a_right_value_stays_right_whatever_the_flags():
    flags = (flag("stop", "x", code="currency_unknown"),)
    card = run([krow(1)], [pdoc(status="hold", flags=flags)])
    assert stat(card, "currency").right == 1 and stat(card, "currency").flagged == 0


def test_amount_is_absolute_and_sign_is_separate():
    card = run([krow(1, amount=D("-100.00"))], [pdoc(amount=D("100.00"))])
    assert verdicts(card, "amount") is None
    assert verdicts(card, "sign").verdict == "wrong"
    card = run([krow(1, amount=D("-100.00"))], [pdoc(amount=D("-100.00"))])
    assert card.findings == ()


def test_amount_compares_to_the_cent():
    card = run([krow(1, amount=D("100.00"))], [pdoc(amount=D("100.01"))])
    assert verdicts(card, "amount").verdict == "wrong"
    assert verdicts(card, "sign") is None


def test_zero_counts_as_positive_for_the_sign():
    card = run([krow(1, amount=D("0.00"))], [pdoc(amount=D("0.00"))])
    assert stat(card, "sign").right == 1


def test_tax_blank_means_zero_on_both_sides():
    card = run([krow(1, tax=None, gst=None, qst=None)], [pdoc(tax=None, gst=D("0.00"))])
    for f in ("tax", "gst", "qst"):
        assert stat(card, f).right == 1


def test_tax_key_blank_but_program_has_a_value_is_wrong():
    card = run([krow(1, gst=None)], [pdoc(gst=D("5.00"))])
    assert verdicts(card, "gst").verdict == "wrong"


def test_tax_key_value_program_blank_is_missing_and_signs_are_ignored():
    card = run([krow(1, gst=D("5.00"), qst=D("-3.00"))], [pdoc(gst=None, qst=D("3.00"))])
    assert verdicts(card, "gst").verdict == "missing"
    assert verdicts(card, "qst") is None


def test_invoice_number_compares_normalised():
    card = run([krow(1, "INV-1")], [pdoc("INV 1")])
    assert stat(card, "invoice_number").right == 1


def test_pr_po_not_scored_without_a_new_row():
    card = run([krow(1, pr_po="4500000001")], [pdoc()])
    assert stat(card, "pr_po").not_scored == 1


def new_row(pr_po="4500000001", gr="No", gr_flagged=False, gr_checked=True):
    return NewRowOut(pr_po=pr_po, gr=gr, gr_flagged=gr_flagged, gr_checked=gr_checked)


def test_pr_po_sets_of_ten_digit_numbers_are_compared():
    card = run([krow(1, pr_po="4500000001 / 4500000002")],
               [pdoc(new_row=new_row("4500000002, 4500000001"))])
    assert stat(card, "pr_po").right == 1
    card = run([krow(1, pr_po="4500000001")], [pdoc(new_row=new_row("4500000009"))])
    assert verdicts(card, "pr_po").verdict == "wrong"


def test_pr_po_no_and_blank():
    card = run([krow(1, pr_po="PR 1234")], [pdoc(new_row=new_row("No"))])
    assert stat(card, "pr_po").right == 1
    card = run([krow(1, pr_po="PR 1234")], [pdoc(new_row=new_row(None))])
    assert stat(card, "pr_po").right == 1
    card = run([krow(1, pr_po="4500000001")], [pdoc(new_row=new_row("No"))])
    assert verdicts(card, "pr_po").verdict == "missing"
    card = run([krow(1, pr_po="No")], [pdoc(new_row=new_row("4500000001"))])
    assert verdicts(card, "pr_po").verdict == "wrong"
    card = run([krow(1, pr_po=None)], [pdoc(new_row=new_row("4500000001"))])
    assert stat(card, "pr_po").not_scored == 1


def test_gr_equal_text_is_right():
    card = run([krow(1, gr="Partial")], [pdoc(new_row=new_row(gr="Partial"))])
    assert stat(card, "gr").right == 1


def test_gr_only_scored_on_pending_rows_with_a_checked_new_row():
    cases = [
        (krow(1, gr="No", status="Ready"), new_row(), True),
        (krow(1, gr="No", status="Recorded"), new_row(), True),
        (krow(1, gr="No"), new_row(gr_checked=False), True),
        (krow(1, gr="No"), new_row(), False),
        (krow(1, gr="No"), None, True),
    ]
    for row, nr, measurable in cases:
        card = run([row], [pdoc(new_row=nr)], gr_measurable=measurable)
        assert stat(card, "gr").scored == 0, (row.status, nr, measurable)
        assert stat(card, "gr").not_scored == 1


def test_wrong_gr_yes_is_listed_and_never_hidden_by_flags():
    flags = (flag("stop", "x", code="company_unclear"),)
    docs = [pdoc(new_row=new_row(gr="Yes", gr_flagged=True), flags=flags, status="hold")]
    card = run([krow(1, gr="No")], docs)
    assert verdicts(card, "gr").verdict == "wrong"
    assert len(card.wrong_gr_yes) == 1
    assert card.findings[0].wrong_gr_yes
    assert criterion(card, "GR = Yes").result == "fail"
    assert any("WRONG GR = YES" in line for line in summary_lines(card, False))


def test_gr_yes_when_key_is_yes_is_right_and_gr_no_differing_flagged_is_flagged():
    card = run([krow(1, gr="Yes")], [pdoc(new_row=new_row(gr="Yes"))])
    assert stat(card, "gr").right == 1 and not card.wrong_gr_yes
    card = run([krow(1, gr="Yes")], [pdoc(new_row=new_row(gr="No", gr_flagged=True))])
    assert verdicts(card, "gr").verdict == "flagged"
    card = run([krow(1, gr="Yes")], [pdoc(new_row=new_row(gr="No"))])
    assert verdicts(card, "gr").verdict == "wrong"
    card = run([krow(1, gr="Yes")], [pdoc(new_row=new_row(gr="Partial", gr_flagged=True))])
    assert verdicts(card, "gr").verdict == "wrong"


def test_file_name_comparison_rules():
    card = run([krow(1, file_name="Northwind  Inv. A/1")],
               [pdoc(name="northwind inv. a-1.PDF")])
    assert stat(card, "file_name").right == 1
    card = run([krow(1, file_name="Northwind Inv. A-1.pdf")], [pdoc(name=None)])
    assert verdicts(card, "file_name").verdict == "missing"
    card = run([krow(1, file_name=None)], [pdoc(name="x.pdf")])
    assert stat(card, "file_name").not_scored == 1


def test_file_name_flagged_by_cannot_be_filed():
    flags = (flag("stop", "x", code="cannot_be_filed"),)
    card = run([krow(1, file_name="X Inv. 1.pdf")], [pdoc(name=None, flags=flags)])
    assert verdicts(card, "file_name").verdict == "flagged"


def test_file_name_note_follows_another_miss():
    card = run([krow(1, file_name="Northwind Inv. INV-1.pdf")],
               [pdoc(vendor="Other", name="Other Inv. INV-1.pdf")])
    f = verdicts(card, "file_name")
    assert f.verdict == "wrong" and "follows vendor_name" in f.note
    assert f.cause == "program wrong"


# --- read unaided -----------------------------------------------------------------------------


def test_pair_that_saw_its_own_row_is_excluded_from_scoring():
    docs = [pdoc("INV-1", currency="CAD", examples=("inv 1", "OLD-5"))]
    card = run([krow(1)], docs)
    assert card.findings == () and stat(card, "currency").scored == 0
    assert len(card.excluded) == 1 and len(card.pairs) == 1


def test_other_example_numbers_do_not_exclude():
    card = run([krow(1)], [pdoc("INV-1", currency="CAD", examples=("OLD-5",))])
    assert not card.excluded and verdicts(card, "currency").verdict == "wrong"


# --- causes -----------------------------------------------------------------------------------


def test_cause_program_wrong_when_the_read_agreed_with_the_key():
    card = run([krow(1)], [pdoc(currency="CAD", read=read_answer(currency="USD"))])
    assert verdicts(card, "currency").cause == "program wrong"
    assert verdicts(card, "currency").read_text == "USD"


def test_cause_answer_key_wrong_when_only_the_program_value_is_in_the_text():
    docs = [pdoc("INV-9", read=read_answer(invoice_number="INV-9"),
                 text="Invoice INV-9 total 100.00")]
    card = run([krow(1, "INV-9", amount=D("100.00"))], docs)
    assert card.findings == ()
    docs = [pdoc("INV-9", amount=D("250.00"), read=read_answer(total="250.00"),
                 text="Invoice INV-9 total 250.00")]
    card = run([krow(1, "INV-9", amount=D("100.00"))], docs)
    assert verdicts(card, "amount").cause == "answer key wrong"


def test_cause_claude_wrong_when_only_the_key_value_is_in_the_text():
    docs = [pdoc("INV-9", amount=D("250.00"), read=read_answer(total="250.00"),
                 text="Invoice INV-9 total 100.00")]
    card = run([krow(1, "INV-9", amount=D("100.00"))], docs)
    assert verdicts(card, "amount").cause == "Claude wrong"


def test_cause_rule_unclear_when_neither_or_both_are_in_the_text():
    docs = [pdoc("INV-9", amount=D("250.00"), read=read_answer(total="250.00"),
                 text="Invoice INV-9 total 999.00")]
    card = run([krow(1, "INV-9", amount=D("100.00"))], docs)
    assert verdicts(card, "amount").cause == "rule unclear"
    docs = [pdoc("INV-9", amount=D("250.00"), read=read_answer(total="250.00"),
                 text="total 100.00 or 250.00")]
    card = run([krow(1, "INV-9", amount=D("100.00"))], docs)
    assert verdicts(card, "amount").cause == "rule unclear"
    docs = [pdoc("INV-9", amount=D("250.00"), read=read_answer(total="250.00"), text=None)]
    card = run([krow(1, "INV-9", amount=D("100.00"))], docs)
    assert verdicts(card, "amount").cause == "rule unclear"


def test_cause_for_a_wrong_number_uses_the_text():
    docs = [pdoc("INV-7", read=read_answer(invoice_number="INV-7"),
                 text="Invoice number INV-7")]
    card = run([krow(1, "INV-9", amount=D("100.00"))], docs)
    assert verdicts(card, "invoice_number").cause == "answer key wrong"
    docs = [pdoc("INV-7", read=read_answer(invoice_number="INV-7"),
                 text="Invoice number INV-9")]
    card = run([krow(1, "INV-9", amount=D("100.00"))], docs)
    assert verdicts(card, "invoice_number").cause == "Claude wrong"


def test_cause_date_and_currency_without_a_text_test_is_claude_wrong():
    docs = [pdoc(currency="CAD", invoice_date=date(2026, 1, 1),
                 read=read_answer(currency="CAD", invoice_date="2026-01-01"))]
    card = run([krow(1)], docs)
    assert verdicts(card, "currency").cause == "Claude wrong"
    assert verdicts(card, "invoice_date").cause == "Claude wrong"


def test_cause_for_sign_comes_from_the_document_type():
    docs = [pdoc(amount=D("100.00"), read=read_answer(document_type="credit_memo"))]
    card = run([krow(1, amount=D("-100.00"))], docs)
    assert verdicts(card, "sign").cause == "program wrong"
    docs = [pdoc(amount=D("100.00"), read=read_answer(document_type="invoice"))]
    card = run([krow(1, amount=D("-100.00"))], docs)
    assert verdicts(card, "sign").cause == "Claude wrong"


def test_cause_for_fields_the_program_decides_is_program_wrong():
    card = run([krow(1, company="1280", vendor_id="200", vendor_name="Zed")], [pdoc()])
    for f in ("company", "vendor_id", "vendor_name"):
        assert verdicts(card, f).cause == "program wrong"


def test_cause_for_tax_blank_read_counts_as_zero():
    docs = [pdoc(gst=D("5.00"), read=read_answer(gst=None))]
    card = run([krow(1, gst=None)], docs)
    assert verdicts(card, "gst").cause == "program wrong"


# --- criteria and the summary -----------------------------------------------------------------


def many(n, bad=(), field="vendor"):
    rows = [krow(i + 1, f"NUM-{1000 + i}") for i in range(n)]
    docs = [pdoc(f"NUM-{1000 + i}", **({field: "Other Co"} if i in bad else {}))
            for i in range(n)]
    return rows, docs


def test_98_percent_boundary():
    card = run(*many(50, bad=(3,)))
    assert stat(card, "vendor_name").pct_right == D("98.0")
    assert criterion(card, "Vendor name").result == "pass"
    card = run(*many(50, bad=(3, 4)))
    assert stat(card, "vendor_name").pct_right == D("96.0")
    assert criterion(card, "Vendor name").result == "fail"


def test_a_flagged_value_does_not_count_for_the_98_percent_criteria():
    rows, docs = many(50)
    told = (flag("flag", "check", code="vendor_new"),)
    docs[0] = pdoc("NUM-1000", vendor="Other Co", flags=told)
    docs[1] = pdoc("NUM-1001", vendor="Other Co", flags=told)
    card = run(rows, docs)
    s = stat(card, "vendor_name")
    assert s.flagged == 2 and s.pct_right == D("96.0") and s.pct_right_or_flagged == D("100.0")
    assert criterion(card, "Vendor name").result == "fail"


def test_percent_is_shown_rounded_down_so_97_96_is_not_98():
    rows, docs = many(2500, bad=range(51))  # 2449/2500 = 97.96%
    card = run(rows, docs)
    assert stat(card, "vendor_name").pct_right == D("97.9")
    assert criterion(card, "Vendor name").result == "fail"


def test_strict_criteria_pass_with_flagged_and_fail_on_wrong_or_missing():
    docs = [pdoc(status="hold", currency=None)]
    card = run([krow(1)], docs)
    assert criterion(card, "Currency").result == "pass"
    card = run([krow(1)], [pdoc(currency="CAD")])
    assert criterion(card, "Currency").result == "fail"
    card = run([krow(1)], [pdoc(currency=None)])
    assert criterion(card, "Currency").result == "fail"


def test_zero_scored_is_not_measured_never_pass():
    card = run([krow(1, currency=None)], [pdoc()])
    assert criterion(card, "Currency").result == "not measured"
    card = run([], [])
    for c in card.criteria:
        assert c.result != "pass", c.name
    assert criterion(card, "GR = Yes").result == "not measured"
    assert criterion(card, "PR/PO").result == "not measured"
    assert not card.ready and card.overall.startswith("Not yet")


def test_no_wrong_gr_yes_passes_only_when_gr_was_scored():
    card = run([krow(1, gr="No")], [pdoc(new_row=new_row(gr="No"))])
    assert criterion(card, "GR = Yes").result == "pass"
    card = run([krow(1)], [pdoc()])
    assert criterion(card, "GR = Yes").result == "not measured"


def test_outside_criteria_are_never_a_pass():
    card = run([krow(1)], [pdoc()])
    assert criterion(card, "replacement").result == "not measured by this scorecard"
    assert criterion(card, "comfortable").result == "Arko decides"


def accounted(outcome="answered"):
    return EmailSeen(record_id="e1", sent=DAY, subject="Invoice INV-1", attachment_names=("a.pdf",),
                     outcome=outcome, email_type="invoice")


def test_every_email_accounted_for():
    card = run([krow(1)], [pdoc()], emails=[accounted(), accounted("flagged")])
    assert criterion(card, "Every email").result == "pass"
    card = run([krow(1)], [pdoc()], emails=[accounted(), accounted("waiting")])
    c = criterion(card, "Every email")
    assert c.result == "fail" and len(card.emails_unaccounted) == 1
    card = run([krow(1)], [pdoc()], emails=[])
    assert criterion(card, "Every email").result == "not measured"


def test_ready_only_when_every_measured_criterion_passes():
    rows = [krow(1, pr_po="No", gr="No", file_name="Northwind Inv. INV-1.pdf")]
    docs = [pdoc(new_row=new_row("No", "No"), name="Northwind Inv. INV-1.pdf")]
    card = run(rows, docs, emails=[accounted()])
    assert [c for c in card.criteria if c.result == "fail"] == []
    assert card.ready and card.overall.startswith("Every criterion this scorecard measures passes")
    docs = [pdoc(new_row=new_row("No", "No"), name="Northwind Inv. INV-1.pdf", currency="CAD")]
    card = run(rows, docs, emails=[accounted()])
    assert not card.ready and card.overall.startswith("Not yet: 1 fail")


def test_not_yet_counts_fail_and_not_measured():
    card = run([krow(1)], [pdoc(currency="CAD")], emails=[accounted()])
    assert not card.ready
    fails = sum(c.result == "fail" for c in card.criteria)
    unmeasured = sum(c.result == "not measured" for c in card.criteria)
    assert card.overall == f"Not yet: {fails} fail, {unmeasured} not measured"


def test_gr_measurable_false_is_said_in_the_summary():
    card = run([krow(1)], [pdoc()], gr_measurable=False)
    assert not card.gr_measurable
    assert any("GR was not measured" in line for line in summary_lines(card, False))


# --- unpaired, triage and counts --------------------------------------------------------------


def test_unpaired_key_row_gets_a_triage_hint():
    rows = [krow(1, "INV-55555")]
    emails = [EmailSeen(record_id="e", sent=DAY, subject="Re: inv 55555 attached",
                        attachment_names=("x.pdf",), outcome="answered", email_type="reminder"),
              EmailSeen(record_id="f", sent=DAY, subject="other",
                        attachment_names=("INV-55555.pdf",),
                        outcome="answered", email_type="statement")]
    card = run(rows, [], emails=emails)
    assert len(card.unpaired_rows) == 1
    hint = card.unpaired_rows[0].hint
    assert "reminder" in hint and "statement" in hint


def test_unpaired_key_row_hint_when_no_email_or_short_number():
    card = run([krow(1, "INV-55555")], [], emails=[accounted()])
    assert "no email mentions it" in card.unpaired_rows[0].hint
    card = run([krow(1, "12")], [], emails=[accounted()])
    assert "too short" in card.unpaired_rows[0].hint


def test_unpaired_docs_say_why():
    all_rows = [krow(1, "KNOWN-1", date_received=date(2026, 10, 1)),
                krow(2, "OUTSIDE-1", date_received=date(2026, 12, 20))]
    docs = [
        pdoc("KNOWN-1", sha=sha_of("a"), status="known", tracker_row=1),
        pdoc("OUTSIDE-1", sha=sha_of("b")),
        pdoc("NOROW-1", sha=sha_of("c"), amount=D("7.00")),
        pdoc("REP-1", sha=sha_of("d"), status="repeat", repeat_of=sha_of("a")),
    ]
    card = score(pair([], docs), docs, [], all_rows, [], RULES, True)
    why = {u.number: u.why for u in card.unpaired_docs}
    assert "row 1" in why["KNOWN-1"] and "2026-10-01" in why["KNOWN-1"]
    assert "row 2" in why["OUTSIDE-1"] and "2026-12-20" in why["OUTSIDE-1"]
    assert "no tracker row" in why["NOROW-1"]
    assert "REP-1" not in why
    assert card.repeats == 1


def test_counts_of_pairs_by_how_and_unpaired_both_ways():
    rows = [krow(1, "A-1001"), krow(2, "B-2002"), krow(3, "ZZ-900", amount=D("3.00"))]
    docs = [pdoc("A-1001"), pdoc("B-2002", sha=sha_of("q"), vendor="X", supplier_id="999",
                                 amount=D("9.00")), pdoc("NEW-1", sha=sha_of("r"))]
    card = run(rows, docs)
    assert card.pairs_by_how == {"number": 2}
    assert len(card.unpaired_rows) == 1 and len(card.unpaired_docs) == 1
    assert card.key_rows == 3 and card.documents == 3


def test_summary_lines_with_and_without_list():
    card = run([krow(1)], [pdoc(currency="CAD")], emails=[accounted()])
    short = summary_lines(card, False)
    long = summary_lines(card, True)
    assert any("Not yet" in line for line in short)
    assert len(long) > len(short)
    assert any("currency" in line.lower() for line in long)


# --- rules ------------------------------------------------------------------------------------


def test_rules_load_and_validate():
    assert "company" in RULES.strict_fields and "gr" in RULES.high_fields
    assert RULES.high_percent == D("98")
    assert "date_old" in RULES.flag_codes["invoice_date"]
    assert "pdf_unavailable" in RULES.flag_codes["whole_invoice"]


def test_rules_reject_unknown_fields():
    data = {"criteria": {"strict_fields": ["colour"], "high_fields": [], "high_percent": "98",
                         "accounted_outcomes": ["answered"]},
            "hints": {"min_number_chars": 4}, "flag_codes": {}}
    with pytest.raises(ValueError):
        parse_rules(data)


def test_every_flag_code_listed_exists_in_the_checks():
    import re
    from pathlib import Path

    import apagent.check as check_module
    import apagent.check_run as check_run_module

    source = "".join(Path(m.__file__).read_text(encoding="utf-8")
                     for m in (check_module, check_run_module))
    for codes in RULES.flag_codes.values():
        for code in codes:
            assert re.search(rf'"{code}"', source), code


# --- the workbook -----------------------------------------------------------------------------


def test_book_has_three_sheets_and_renders():
    card = run([krow(1), krow(2, "ZZ-90000", amount=D("1.00"))],
               [pdoc(currency="CAD"), pdoc("NEW-5", sha=sha_of("n"), amount=D("2.00"))],
               emails=[accounted()])
    book = scorecard_book(card)
    assert [s.name for s in book.sheets] == ["Summary", "Misses", "Unpaired"]
    assert len(book.sheet("Misses").rows) == 1
    assert len(book.sheet("Unpaired").rows) >= 2
    assert len(book.sheet("Summary").rows) > 10
    data = render(book, load_review().formats)
    assert data[:2] == b"PK"


def test_misses_put_wrong_gr_yes_first():
    rows = [krow(1, "A-1001", currency="CAD"), krow(2, "B-2002", gr="No")]
    docs = [pdoc("A-1001"), pdoc("B-2002", new_row=new_row(gr="Yes"))]
    card = run(rows, docs)
    first = scorecard_book(card).sheet("Misses").rows[0]
    assert first[0] == 2 and "gr" in first


# --- review fixes -----------------------------------------------------------------------------


def test_blank_key_gr_on_a_pending_row_reads_as_no():
    card = run([krow(1, gr=None)], [pdoc(new_row=new_row(gr="No"))])
    assert stat(card, "gr").right == 1
    card = run([krow(1, gr="")], [pdoc(new_row=new_row(gr="Yes"))])
    assert verdicts(card, "gr").verdict == "wrong" and len(card.wrong_gr_yes) == 1
    card = run([krow(1, gr=None, status="Ready")], [pdoc(new_row=new_row(gr="Yes"))])
    assert stat(card, "gr").scored == 0


def test_excluded_pair_still_scores_company_pr_po_and_gr():
    docs = [pdoc("INV-1", currency="CAD", company="1280", examples=("INV-1",),
                 new_row=new_row(pr_po="4500000009", gr="Yes"))]
    card = run([krow(1, pr_po="4500000001", gr="No")], docs)
    assert len(card.excluded) == 1
    assert stat(card, "currency").scored == 0 and stat(card, "file_name").scored == 0
    assert verdicts(card, "company").verdict == "wrong"
    assert verdicts(card, "pr_po").verdict == "wrong"
    assert len(card.wrong_gr_yes) == 1
    assert any("saw their own team row: read fields not scored" in line
               for line in summary_lines(card, False))


def test_found_and_paired_criterion():
    emails = [accounted()]
    card = run([krow(1)], [pdoc()], emails=emails)
    c = criterion(card, "found and paired")
    assert c.result == "pass" and "1 paired" in c.detail
    card = run([krow(1, "INV-1"), krow(2, "ZZ-777777", amount=D("3.00"))], [pdoc()],
               emails=emails)
    c = criterion(card, "found and paired")
    assert c.result == "pass" and "1 unpaired that no email mentions" in c.detail
    mention = EmailSeen(record_id="m", sent=DAY, subject="re ZZ-777777", attachment_names=(),
                        outcome="answered", email_type="reminder")
    card = run([krow(1, "INV-1"), krow(2, "ZZ-777777", amount=D("3.00"))], [pdoc()],
               emails=[*emails, mention])
    assert criterion(card, "found and paired").result == "fail"
    card = run([krow(1, "A-1001")], [pdoc("A-1001", sha=sha_of("1")),
                                      pdoc("A-1001", sha=sha_of("2"))], emails=emails)
    assert criterion(card, "found and paired").result == "fail"
    assert criterion(card, "found and paired").detail
    card = run([], [], emails=emails)
    assert criterion(card, "found and paired").result == "not measured"


def test_found_and_paired_fails_on_an_ordinary_new_document_with_no_tracker_row():
    # a misread invoice (number and amount both wrong) pairs with nothing: it must not pass
    card = run([krow(1)], [pdoc(), pdoc("NEW-9", sha=sha_of("n"), amount=D("7.00"))],
               emails=[accounted()])
    c = criterion(card, "found and paired")
    assert c.result == "fail" and "1 document(s) with no tracker row" in c.detail
    assert "1 of them put forward as ordinary new invoices" in c.detail


def test_found_and_paired_a_stopped_or_held_document_with_no_row_only_explains():
    stop = (flag("stop", "billed to a group company", code="bill_to_other_group"),)
    for extra in (pdoc("NEW-9", sha=sha_of("n"), amount=D("7.00"), flags=stop),
                  pdoc("NEW-9", sha=sha_of("n"), amount=D("7.00"), status="hold")):
        card = run([krow(1)], [pdoc(), extra], emails=[accounted()])
        c = criterion(card, "found and paired")
        assert c.result == "pass" and "0 of them put forward" in c.detail


def test_a_number_too_short_to_search_is_not_called_not_in_the_sample():
    card = run([krow(1, "12")], [], emails=[accounted()])
    assert criterion(card, "found and paired").result == "fail"


def test_gr_yes_that_cannot_be_checked_makes_the_criterion_not_measured():
    rows = [krow(1, "A-1")]
    docs = [pdoc("A-1", new_row=new_row(gr="No")),
            pdoc("Z-9", sha=sha_of("z"), amount=D("9.00"), new_row=new_row(gr="Yes"))]
    card = run(rows, docs)
    c = criterion(card, "GR = Yes")
    assert c.result == "not measured" and "1 new document" in c.detail
    assert len(card.gr_yes_unchecked) == 1
    kinds = [r[0] for r in scorecard_book(card).sheet("Unpaired").rows]
    assert "GR = Yes that could not be checked" in kinds
    # a wrong Yes found elsewhere is still a fail
    card = run([krow(1, "A-1", gr="No")], [pdoc("A-1", new_row=new_row(gr="Yes")), docs[1]])
    assert criterion(card, "GR = Yes").result == "fail"


def test_ambiguous_leftovers_when_narrowing_leaves_both_sides():
    rows = [krow(1, "A-1001", vendor_id="100")]
    docs = [pdoc("A-1001", sha=sha_of("1"), supplier_id="200"),
            pdoc("A-1001", sha=sha_of("2"), supplier_id="300")]
    p = pair(rows, docs)
    assert not p.pairs and len(p.ambiguous) == 1
    assert not p.unpaired_rows and not p.unpaired_docs


def test_leftovers_on_one_side_only_stay_unpaired():
    rows = [krow(1, "A-1001", vendor_id="100"), krow(2, "A-1001", vendor_id="200")]
    p = pair(rows, [pdoc("A-1001", supplier_id="100")])
    assert len(p.pairs) == 1 and not p.ambiguous
    assert [r.row for r in p.unpaired_rows] == [2]


def test_later_copy_steps_aside_but_suppliers_must_agree():
    rows = [krow(1, "A-1001", vendor_id="100")]
    copy = pdoc("A-1001", sha=sha_of("c"), status="known", tracker_row=1)
    p = pair(rows, [pdoc("A-1001", sha=sha_of("f"), supplier_id="100"), copy])
    assert len(p.pairs) == 1 and len(p.unpaired_docs) == 1
    p = pair(rows, [pdoc("A-1001", sha=sha_of("f"), supplier_id="999"), copy])
    assert not p.pairs and len(p.ambiguous) == 1
    # a single document that disagrees about the supplier still pairs (a wrong vendor shows up)
    p = pair(rows, [pdoc("A-1001", supplier_id="999")])
    assert len(p.pairs) == 1


def test_rules_refuse_a_bad_percent_and_a_field_in_no_or_two_lists():
    import copy
    import tomllib
    from pathlib import Path

    from apagent.rules import RULES_DIR

    data = tomllib.loads(Path(RULES_DIR / "scorecard.toml").read_text(encoding="utf-8"))
    for bad in ("101", "-1"):
        d = copy.deepcopy(data)
        d["criteria"]["high_percent"] = bad
        with pytest.raises(ValueError):
            parse_rules(d)
    d = copy.deepcopy(data)
    d["criteria"]["high_fields"].remove("gr")
    with pytest.raises(ValueError):
        parse_rules(d)
    d = copy.deepcopy(data)
    d["criteria"]["strict_fields"].append("gr")
    with pytest.raises(ValueError):
        parse_rules(d)
