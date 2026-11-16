"""The checks run over several read documents (everything is made up)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal as D

import pytest
from pydantic import ValidationError

from apagent.answers import Confidence
from apagent.check import CheckedInvoice
from apagent.check_run import run_checks
from apagent.exports import PoSummary
from apagent.keep import EmailRecord
from apagent.read import ReadItem, ReadReport
from apagent.rules import load_checks, load_companies
from apagent.triage import Carrier
from apagent.vendor_items import VendorItems
from test_aws_map import A1, MAP
from test_check import answer, codes, item, rd, row

RULES = load_checks()
COMPANIES = load_companies()

SHA = {n: f"{n}" * 64 for n in "abcdef"}
TEXT = "Acme Parts Ltd. Invoice INV-2001. Total due 100.00 USD"


def sent(day: int) -> str:
    return f"2026-03-{day:02d}T09:00:00+00:00"


def record(rid: str, day: int | None, sha: str, domain="acme.com", internal=False) -> EmailRecord:
    return EmailRecord(
        record_id=rid,
        email={"sent": None if day is None else sent(day), "sender_domain": domain,
               "internal": internal},
        documents=(sha,),
    )


def read_item(sha: str, rid: str, day: int | None, ans=None, outcome="answered") -> ReadItem:
    return ReadItem(
        sha256=sha,
        outcome=outcome,
        carriers=(Carrier(rid, "a1", None if day is None else sent(day)),),
        answer=ans if outcome == "answered" else None,
    )


def inv(number="INV-2001", total="100.00", **over):
    return answer(invoice_number=rd(number), total=rd(total), **over)


def run(items, records, rows=(), pages=None, vendor_items=None, aws_map=None, as_of=True):
    texts = {i.sha256: (TEXT,) for i in items} if pages is None else pages
    return run_checks(
        ReadReport(items=tuple(items)),
        {r.record_id: r for r in records},
        texts, list(rows), RULES, COMPANIES, aws_map, vendor_items, as_of,
    )


HISTORY = [
    row(1, date_received=date(2026, 1, 15), invoice_number="INV-0100"),
    row(2, date_received=date(2026, 2, 15), invoice_number="INV-0200",
        invoice_date=date(2026, 2, 10)),
]


def test_a_clean_new_invoice_through_the_run():
    rep = run([read_item(SHA["a"], "r1", 10, inv())], [record("r1", 10, SHA["a"])], HISTORY)
    (c,) = rep.items
    assert c.status == "new" and c.company == "1391" and c.supplier_id == "100"
    assert c.vendor_name == "Acme Parts Ltd" and c.invoice_number == "INV-2001"
    assert c.amount == D("100.00") and c.currency == "USD" and c.currency_source == "printed"
    assert c.invoice_date == date(2026, 3, 1) and c.description == "Parts"
    assert c.tracker_row is None and c.repeat_of is None and c.pr_po is None
    assert [f.code for f in c.flags if f.severity != "note"] == []
    assert c.confidence is Confidence.HIGH
    assert "sender_domain_first" in codes(c.flags) and "remit_to_first" in codes(c.flags)


def test_as_of_excludes_the_same_day_and_includes_the_day_before():
    same_day = row(9, date_received=date(2026, 3, 10), invoice_number="INV-2001",
                   invoice_date=date(2026, 3, 1))
    day_before = same_day.model_copy(update={"date_received": date(2026, 3, 9)})
    items = [read_item(SHA["a"], "r1", 10, inv())]
    recs = [record("r1", 10, SHA["a"])]

    (c,) = run(items, recs, HISTORY + [same_day]).items
    assert c.status == "new" and "duplicate_tracker" not in codes(c.flags)

    (c,) = run(items, recs, HISTORY + [day_before]).items
    assert c.status == "known" and c.tracker_row == 9
    assert "duplicate_tracker" in codes(c.flags) and c.confidence is Confidence.LOW

    (c,) = run(items, recs, HISTORY + [same_day], as_of=False).items  # everything counts
    assert c.status == "known" and c.tracker_row == 9

    undated = same_day.model_copy(update={"date_received": None})
    (c,) = run(items, recs, HISTORY + [undated]).items  # rows without a date do not count
    assert c.status == "new"


def test_unknown_sent_date_uses_no_history_and_says_so():
    items = [read_item(SHA["a"], "r1", None, inv())]
    (c,) = run(items, [record("r1", None, SHA["a"])], HISTORY).items
    assert c.supplier_id is None and "vendor_new" in codes(c.flags)
    assert "history_not_used" in codes(c.flags) and "email_date_unknown" in codes(c.flags)
    assert c.company == "1391" and "company_from_bill_to_only" in codes(c.flags)
    (c,) = run(items, [record("r1", None, SHA["a"])], HISTORY, as_of=False).items
    assert c.supplier_id == "100" and "history_not_used" not in codes(c.flags)


def test_repeat_chain_of_three_points_to_the_first_and_order_is_by_sent_time():
    a, b, c = SHA["a"], SHA["b"], SHA["c"]
    # given in reverse order on purpose
    items = [read_item(c, "r3", 13, inv()), read_item(b, "r2", 12, inv()),
             read_item(a, "r1", 10, inv())]
    recs = [record("r1", 10, a), record("r2", 12, b), record("r3", 13, c)]
    rep = run(items, recs, HISTORY)
    assert [i.sha256 for i in rep.items] == [a, b, c]
    first, second, third = rep.items
    assert first.status == "new" and first.repeat_of is None
    assert second.status == "repeat" and second.repeat_of == a
    assert third.status == "repeat" and third.repeat_of == a
    assert "duplicate_document" in codes(third.flags)
    assert third.confidence is Confidence.HIGH  # a note does not lower confidence


def test_same_number_other_total_is_a_stop():
    a, b = SHA["a"], SHA["b"]
    items = [read_item(a, "r1", 10, inv()), read_item(b, "r2", 12, inv(total="120.00"))]
    pages = {a: (TEXT,), b: ("Acme Parts Ltd. Invoice INV-2001. Total due 120.00",)}
    rep = run(items, [record("r1", 10, a), record("r2", 12, b)], HISTORY, pages=pages)
    second = rep.items[1]
    assert second.status == "new" and "same_number_other_amount" in codes(second.flags)
    assert second.confidence is Confidence.LOW


def test_unanswered_documents_are_not_checked():
    a, b = SHA["a"], SHA["b"]
    items = [read_item(a, "r1", 10, inv()), read_item(b, "r2", 11, None, outcome="waiting")]
    rep = run(items, [record("r1", 10, a), record("r2", 11, b)], HISTORY)
    assert [i.sha256 for i in rep.items] == [a]


def test_hold_when_company_cannot_be_told():
    a = SHA["a"]
    ans = inv(vendor_name=rd("Brand New Co"), billed_entity=rd("Emovis"))
    (c,) = run([read_item(a, "r1", 10, ans)], [record("r1", 10, a)], HISTORY,
               pages={a: ("Brand New Co Invoice INV-2001 100.00",)}).items
    assert c.status == "hold" and c.company is None
    assert {"vendor_new", "company_unclear", "cannot_be_filed"} <= set(codes(c.flags))
    assert c.confidence is Confidence.LOW and c.vendor_name == "Brand New Co"


def run_po(ans, pos, pages=None):
    a = SHA["a"]
    return run_checks(
        ReadReport(items=(read_item(a, "r1", 10, ans),)),
        {"r1": record("r1", 10, a)},
        {a: (TEXT,)} if pages is None else pages,
        HISTORY, RULES, COMPANIES, None, None, True, pos=pos,
    ).items[0]


def po_sum(po, company, supplier_id="100"):
    return PoSummary(company=company, po=po, supplier_id=supplier_id, currency="USD",
                     delivered=D("0"), invoiced=D("0"), to_invoice=None, lines=())


def test_po_none_or_empty_changes_nothing():
    ans = inv(po_numbers=(rd("PO 4500012345"),))
    plain = run_po(ans, None)
    assert run_po(ans, {}) == plain
    assert plain.company == "1391" and "company_from_po" not in codes(plain.flags)


def test_po_in_same_company_replaces_the_company_note():
    ans = inv(po_numbers=(rd("PO 4500012345"),), billed_entity=rd("Emovis"))
    assert "company_from_vendor_history" in codes(run_po(ans, None).flags)
    c = run_po(ans, {"4500012345": po_sum("4500012345", "1391")})
    assert c.company == "1391"
    assert "company_from_po" in codes(c.flags)
    assert not [f for f in c.flags if f.code.startswith("company_") and f.code != "company_from_po"]


def test_po_in_another_company_decides():
    ans = inv(po_numbers=(rd("4500012345-10"),))  # billed to Emovis US, vendor history 1391
    c = run_po(ans, {"4500012345": po_sum("4500012345", "1280")})
    assert c.company == "1280" and c.status == "new"
    assert "company_from_po" in codes(c.flags) and "company_po_overrides" in codes(c.flags)


def test_po_settles_a_company_that_was_on_hold():
    ans = inv(vendor_name=rd("Brand New Co"), billed_entity=rd("Emovis"),
              po_numbers=(rd("4500012345"),))
    pages = {SHA["a"]: ("Brand New Co Invoice INV-2001 100.00",)}
    assert run_po(ans, None, pages).status == "hold"
    c = run_po(ans, {"4500012345": po_sum("4500012345", "1320")}, pages)
    assert c.company == "1320" and c.status == "new"
    assert "company_unclear" not in codes(c.flags)


def test_po_not_in_the_list_keeps_flags():
    ans = inv(po_numbers=(rd("4500099999"),), billed_entity=rd("Emovis Operations NA"))
    c = run_po(ans, {"4500012345": po_sum("4500012345", "1280")})
    assert c.company == "1391" and "company_bill_to_differs" in codes(c.flags)
    assert "company_from_po" not in codes(c.flags)


def test_po_does_not_override_another_group_company():
    ans = inv(po_numbers=(rd("4500012345"),), billed_entity=rd("Emovis SAS"))
    c = run_po(ans, {"4500012345": po_sum("4500012345", "1391")})
    assert c.company is None and c.status == "hold" and "bill_to_other_group" in codes(c.flags)


def test_po_of_another_supplier_is_ignored_with_a_flag():
    ans = inv(po_numbers=(rd("4500012345"),))
    c = run_po(ans, {"4500012345": po_sum("4500012345", "1280", supplier_id="999")})
    assert c.company == "1391" and "po_other_supplier" in codes(c.flags)


def test_pos_in_two_companies_hold():
    ans = inv(po_numbers=(rd("4500012345"), rd("4500067890")))
    c = run_po(ans, {"4500012345": po_sum("4500012345", "1280"),
                     "4500067890": po_sum("4500067890", "1320")})
    assert c.company is None and c.status == "hold" and "po_companies_differ" in codes(c.flags)


def test_posted_in_sap_uses_history_as_of_the_email():
    a = SHA["a"]
    items = [read_item(a, "r1", 10, inv())]
    recs = [record("r1", 10, a)]
    on_day = item(reference="INV-2001", posting_date=date(2026, 3, 10))
    day_before = item(reference="INV-2001", posting_date=date(2026, 3, 9),
                      document_number="5500000009")
    (c,) = run(items, recs, HISTORY, vendor_items=VendorItems(items=(on_day,))).items
    assert "posted_in_sap" not in codes(c.flags)
    (c,) = run(items, recs, HISTORY, vendor_items=VendorItems(items=(on_day, day_before))).items
    assert "posted_in_sap" in codes(c.flags) and c.confidence is Confidence.LOW
    (c,) = run(items, recs, HISTORY, vendor_items=VendorItems(items=(on_day,)),
               as_of=False).items
    assert "posted_in_sap" in codes(c.flags)
    (c,) = run(items, recs, HISTORY, vendor_items=None).items
    assert "posted_in_sap" not in codes(c.flags)


def test_credit_memo_aws_and_unreadable_pdf():
    a, b = SHA["a"], SHA["b"]
    credit = answer(document_type="credit_memo", invoice_number=rd("CR-9"), total=rd("40.00"))
    aws = answer(
        vendor_name=rd("Amazon Web Services"), invoice_number=rd("AWS-1"),
        total=rd("100.00"), account_number=rd(A1),
    )
    items = [read_item(a, "r1", 10, credit), read_item(b, "r2", 11, aws)]
    recs = [record("r1", 10, a), record("r2", 11, b)]
    rep = run(items, recs, HISTORY, pages={a: ("Acme Parts Ltd Credit CR-9 40.00",), b: None},
              aws_map=MAP)
    c, w = rep.items
    assert c.amount == D("-40.00") and "credit_sign_applied" in codes(c.flags)
    assert w.pr_po == "4500000001" and w.aws is not None and "pdf_unavailable" in codes(w.flags)
    assert w.confidence is Confidence.MEDIUM  # a flag, no stop, base high
    rep = run(items, recs, HISTORY, pages={a: (TEXT,), b: None}, aws_map=None)
    assert "aws_map_unavailable" in codes(rep.items[1].flags)


def test_flags_never_quote_remit_to_text():
    a, b = SHA["a"], SHA["b"]
    items = [read_item(a, "r1", 10, inv(remit_to=rd("Secret Bank Street 77"))),
             read_item(b, "r2", 12, inv(number="INV-2002", total="100.00",
                                        remit_to=rd("Other Account Road 5"))),]
    pages = {a: (TEXT,), b: ("Acme Parts Ltd. Invoice INV-2002. 100.00 new bank details",)}
    rep = run(items, [record("r1", 10, a), record("r2", 12, b)], HISTORY, pages=pages)
    second = rep.items[1]
    assert {"remit_to_changed", "bank_change_wording"} <= set(codes(second.flags))
    text = " ".join(f.text for i in rep.items for f in i.flags)
    assert "Secret" not in text and "Other Account" not in text


def test_rules_naming_a_company_that_is_not_ours_are_refused():
    bad = RULES.model_copy(update={"bill_to": RULES.bill_to.model_copy(
        update={"company": {"9999": ("x",)}})})
    with pytest.raises(ValueError, match="9999"):
        run_checks(ReadReport(items=()), {}, {}, [], bad, COMPANIES, None, None)


def test_checked_invoice_refuses_float_amounts():
    a = SHA["a"]
    (c,) = run([read_item(a, "r1", 10, inv())], [record("r1", 10, a)], HISTORY).items
    data = c.model_dump()
    data["amount"] = 100.0
    with pytest.raises(ValidationError):
        CheckedInvoice.model_validate(data)
    data["amount"] = "100.00"
    assert CheckedInvoice.model_validate(data).amount == D("100.00")


def test_aws_credit_memo_through_the_run_has_negative_per_po_amounts():
    a = SHA["a"]
    ans = answer(
        document_type="credit_memo", vendor_name=rd("Amazon Web Services"),
        invoice_number=rd("AWS-9"), total=rd("100.00"), account_number=rd(A1),
    )
    (c,) = run([read_item(a, "r1", 10, ans)], [record("r1", 10, a)], HISTORY,
               pages={a: ("Amazon Web Services AWS-9 100.00",)}, aws_map=MAP).items
    assert c.amount == D("-100.00") and c.pr_po == "4500000001"
    assert [p.amount for p in c.aws.per_po] == [D("-100.00")]


def test_invoice_and_credit_memo_with_one_number_are_not_a_repeat_and_other_vendor_flagged():
    a, b, c = SHA["a"], SHA["b"], SHA["c"]
    credit = answer(document_type="credit_memo", invoice_number=rd("INV-2001"),
                    total=rd("100.00"))
    third = inv(vendor_name=rd("Quite Another Supplier"))
    pages = {a: (TEXT,), b: ("Acme Parts Ltd Credit INV-2001 100.00",),
             c: ("Quite Another Supplier INV-2001 100.00",)}
    rep = run(
        [read_item(a, "r1", 10, inv()), read_item(b, "r2", 11, credit),
         read_item(c, "r3", 12, third)],
        [record("r1", 10, a), record("r2", 11, b), record("r3", 12, c)], HISTORY, pages=pages)
    first, second, third_c = rep.items
    assert second.status == "new" and "same_number_other_type" in codes(second.flags)
    assert second.confidence is Confidence.LOW
    assert "same_number_other_vendor" in codes(third_c.flags)
    assert third_c.status != "repeat"
    other = next(f for f in third_c.flags if f.code == "same_number_other_vendor")
    assert "Acme Parts Ltd" in other.text and a[:12] in other.text


def test_a_wrong_vendor_from_the_text_is_stopped():
    a = SHA["a"]
    ans = inv(vendor_name=rd("Someone Else Inc"))
    (c,) = run([read_item(a, "r1", 10, ans)], [record("r1", 10, a)], HISTORY,
               pages={a: (TEXT.replace("100.00", "100.00"),)}).items
    # the PDF's text names Acme (read-item supplier) but the invoice is Someone Else's
    item_ = read_item(a, "r1", 10, ans).model_copy(update={"supplier_id": "100"})
    (c,) = run([item_], [record("r1", 10, a)], HISTORY, pages={a: (TEXT,)}).items
    assert c.supplier_id is None and "vendor_name_differs" in codes(c.flags)
    assert c.confidence is Confidence.LOW


def test_stops_are_grouped_by_code_and_tracker_duplicates_by_row(capsys):
    from apagent.__main__ import _print_stops

    docs = [SHA["a"], SHA["b"], SHA["c"]]
    items = [read_item(d, f"r{n}", 10 + n, inv()) for n, d in enumerate(docs)]
    recs = [record(f"r{n}", 10 + n, d) for n, d in enumerate(docs)]
    known = row(110, date_received=date(2026, 3, 1), invoice_number="INV-2001",
                invoice_date=date(2026, 3, 1), status="Ready")
    rep = run(items, recs, HISTORY + [known])
    _print_stops(rep.items)
    out = capsys.readouterr().out
    assert "Stops: 3" in out
    assert "duplicate_tracker (3)" in out
    assert "  row 110 (Ready): Acme Parts Ltd INV-2001, 3 documents" in out
    assert out.count("row 110") == 1


# --- the command -----------------------------------------------------------------


def test_checks_command_end_to_end(tmp_path, capsys, monkeypatch):
    import json

    from apagent.__main__ import main
    from test_read import _answer_triage, _kept_inbox, _read_questions, field, read_answer

    cfg, state = _kept_inbox(tmp_path, monkeypatch)
    assert main(["--config", str(cfg), "checks"]) == 0  # writes the triage question
    capsys.readouterr()
    _answer_triage(state)
    assert main(["--config", str(cfg), "checks"]) == 0  # writes the read question
    out = capsys.readouterr().out
    assert "Documents checked: 0" in out
    (question,) = _read_questions(state)
    body = read_answer(
        billed_entity=field("Emovis US Inc"),
        remit_to=field("Secret Street 1"),
    )
    (state / "answers" / f"{question['id']}.answer.json").write_text(
        json.dumps({"question_id": question["id"], "answer": body}), encoding="utf-8"
    )
    before = sorted(p.name for p in state.rglob("*") if p.is_file())
    assert main(["--config", str(cfg), "checks", "--list"]) == 0
    out = capsys.readouterr().out
    assert "Documents checked: 1" in out
    assert "by status: new 1" in out
    assert "company_from_bill_to_only" in out and "vendor_new" in out
    assert "aws_map" not in out  # not an AWS invoice
    assert "Acme Widgets Ltd" in out and "INV-77" in out and "120.00 USD" in out
    assert "Secret Street" not in out
    assert before == sorted(p.name for p in state.rglob("*") if p.is_file())  # wrote nothing
