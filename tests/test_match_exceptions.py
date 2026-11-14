"""Exception shortlist and its question files (plan §4.1 #8). Made-up data only."""

import json
from datetime import date
from decimal import Decimal as D

import pytest

from apagent.answers import CTX_CANDIDATE_POS, CTX_NET_AMOUNT
from apagent.exports import PoLine, summarize_pos
from apagent.io.files import LocalFileStore
from apagent.ledger import Ledger
from apagent.match_exceptions import PastUse, exception_question, shortlist
from apagent.match_rules import Invoice, MatchResult
from apagent.questions import QuestionDesk
from apagent.rules import ShortlistRules

RULES = ShortlistRules(max_candidates=8)
PO1, PO2, PO3, PO4 = "4500000001", "4500000002", "4500000003", "4500000004"


def po(number, to_invoice="5000.00", delivered="0.00", **over):
    base = {
        "company": "1391", "po": number, "item": "10", "supplier_id": "100200",
        "delivered": delivered, "invoiced": "0.00", "to_invoice": to_invoice,
    }
    return PoLine.model_validate(base | over)


def inv(**over):
    base = {
        "key": "r1", "company": "1391", "vendor_id": "100200", "invoice_number": "INV-1",
        "invoice_date": date(2026, 11, 1), "date_received": date(2026, 11, 3),
        "currency": "USD", "amount": "1000.00", "pr_po": "No",
    }
    return Invoice.model_validate(base | over)


def result(problems=("no_po",), gr="No", net="1000.00"):
    return MatchResult(
        key="r1", gr=gr, variance=None, net_amount=D(net), needs_review=True,
        new_po_needed=False, problems=problems, reasons=("No PO yet.",), pos=(),
    )


def pick(lines, history=(), **kw):
    found = shortlist(inv(**kw.pop("invoice", {})), D("1000.00"), summarize_pos(lines), history,
                      RULES, **kw)
    return [c.po for c in found]


# --- Who is on the shortlist ----------------------------------------------------------


def test_only_open_pos_of_the_same_company_and_supplier():
    lines = [
        po(PO1),
        po(PO2, company="1279"),
        po(PO3, supplier_id="999999"),
        po(PO4, to_invoice="0.00"),  # nothing left to invoice: closed
    ]
    assert pick(lines) == [PO1]


def test_supplier_ids_compare_without_leading_zeros_and_unknown_funds_stay_in():
    assert pick([po(PO1, supplier_id="0000100200", to_invoice=None)]) == [PO1]


def test_blank_vendor_id_gives_no_shortlist():
    assert pick([po(PO1)], invoice={"vendor_id": None}) == []


def test_at_most_max_candidates():
    lines = [po(f"45000000{n:02d}") for n in range(1, 13)]
    few = ShortlistRules(max_candidates=3)
    found = shortlist(inv(), D("1000.00"), summarize_pos(lines), (), few)
    assert len(found) == 3


# --- Ranking ---------------------------------------------------------------------------


def test_a_po_that_can_cover_the_invoice_comes_before_one_that_cannot():
    assert pick([po(PO1, to_invoice="300.00"), po(PO2, to_invoice="1000.00")]) == [PO2, PO1]


def test_then_the_vendors_most_used_po():
    history = [PastUse(po=PO2, times=6, last_used=date(2026, 10, 1)),
               PastUse(po=PO3, times=2, last_used=date(2026, 10, 20))]
    assert pick([po(PO1), po(PO2), po(PO3)], history) == [PO2, PO3, PO1]


def test_then_the_delivery_date_nearest_the_invoice_date():
    lines = [po(PO1, delivery_date=date(2026, 3, 1)), po(PO2, delivery_date=date(2026, 10, 28)),
             po(PO3)]  # no delivery date goes last
    assert pick(lines) == [PO2, PO1, PO3]


def test_then_words_shared_between_short_text_and_description():
    lines = [po(PO1, short_text="Shipping"), po(PO2, short_text="Toll lane maintenance Nov")]
    assert pick(lines, description="Maintenance of toll lane equipment, November") == [PO2, PO1]


def test_then_the_larger_amount_left_and_last_the_po_number():
    assert pick([po(PO1, to_invoice="2000.00"), po(PO2, to_invoice="9000.00")]) == [PO2, PO1]
    assert pick([po(PO2), po(PO1)]) == [PO1, PO2]


def test_pos_named_in_the_cell_come_first_if_they_qualify():
    lines = [po(PO1, to_invoice="9000.00"), po(PO2, to_invoice="300.00"), po(PO3, company="1279")]
    assert pick(lines, named=(PO2, PO3)) == [PO2, PO1]


def test_candidate_carries_the_facts_for_the_reviewer():
    lines = [
        po(PO1, item="10", delivered="400.00", to_invoice="600.00", short_text="Lane support",
           delivery_date=date(2026, 10, 1), receptor="R. Vega", cost_center="CC10",
           gl_account="610000", wbs="W-1"),
        po(PO1, item="20", delivered="100.00", to_invoice="900.00", short_text="Tax",
           delivery_date=date(2026, 12, 1), receptor="R. Vega", cost_center="CC10"),
    ]
    history = [PastUse(po=PO1, times=3, last_used=date(2026, 9, 30))]
    (c,) = shortlist(inv(), D("1000.00"), summarize_pos(lines), history, RULES, named=(PO1,))
    assert (c.po, c.to_invoice, c.open_gr) == (PO1, D("1500.00"), D("500.00"))
    assert c.covers_invoice is True
    assert c.short_texts == ("Lane support", "Tax")
    assert (c.first_delivery, c.last_delivery) == (date(2026, 10, 1), date(2026, 12, 1))
    assert c.receptors == ("R. Vega",) and c.cost_centers == ("CC10",)
    assert c.gl_accounts == ("610000",) and c.wbs == ("W-1",)
    assert (c.times_used_before, c.last_used, c.named_on_row) == (3, date(2026, 9, 30), True)


# --- The question file -------------------------------------------------------------------


def candidates(lines):
    return shortlist(inv(), D("1000.00"), summarize_pos(lines), (), RULES)


def test_question_holds_the_facts_and_the_checks_for_the_answer():
    cands = candidates([po(PO1), po(PO2)])
    q = exception_question(inv(), result(), cands, "Suggest a PO.", description="Lane support")
    assert q.task == "exception" and q.rules == "Suggest a PO."
    assert q.data[CTX_CANDIDATE_POS] == [PO1, PO2]
    assert q.data[CTX_NET_AMOUNT] == "1000.00"
    assert q.data["problems"] == ["no_po"]
    assert q.data["invoice"]["invoice_number"] == "INV-1"
    assert q.data["invoice"]["amount"] == "1000.00"
    assert q.data["invoice"]["description"] == "Lane support"
    assert [c["po"] for c in q.data["candidates"]] == [PO1, PO2]
    assert q.data["candidates"][0]["to_invoice"] == "5000.00"
    json.dumps(q.data)  # everything is JSON-ready: no Decimal, no date objects


def test_same_facts_same_question_changed_facts_new_question():
    first = exception_question(inv(), result(), candidates([po(PO1)]), "r")
    again = exception_question(inv(), result(), candidates([po(PO1)]), "r")
    changed = exception_question(inv(), result(), candidates([po(PO1, delivered="50.00")]), "r")
    assert first.id == again.id != changed.id


@pytest.mark.parametrize(
    "problems",
    [("no_po",), ("po_not_in_exports",), ("other_company",), ("other_supplier",),
     ("currency_mismatch",), ("split_unknown",), ("split_does_not_add_up",),
     ("credit_memo",), ("new_po_needed",), ("older_invoice_first", "new_po_needed")],
)
def test_problems_that_get_a_question(problems):
    assert exception_question(inv(), result(problems, "Unclear"), candidates([po(PO1)]), "r")


@pytest.mark.parametrize(
    "problems",
    [(), ("stale_exports",), ("pr_not_converted",), ("unrecognised_pr_po",),
     ("older_invoice_first",)],
)
def test_problems_that_do_not(problems):
    res = result(problems, "Unclear")
    assert exception_question(inv(), res, candidates([po(PO1)]), "r") is None


def test_no_candidates_no_question():
    assert exception_question(inv(), result(), (), "r") is None


def test_answer_is_checked_against_the_shortlist_and_the_net_amount(tmp_path):
    store = LocalFileStore(tmp_path)
    desk = QuestionDesk(store, Ledger(store))
    q = exception_question(inv(), result(), candidates([po(PO1), po(PO2)]), "r")
    desk.ask(q)

    def answer(allocations, suggestion, attempt=1):
        suffix = "" if attempt == 1 else f".{attempt}"
        path = tmp_path / "answers" / f"{q.id}.answer{suffix}.json"
        path.parent.mkdir(exist_ok=True)
        body = {"suggestion": suggestion, "allocations": allocations,
                "reasons": ["Used for this vendor before."], "confidence": "medium"}
        path.write_text(json.dumps({"question_id": q.id, "answer": body}), encoding="utf-8")
        return desk.collect(q)

    off_list = answer([{"po": PO3, "amount": "1000.00"}], "po")
    assert off_list.status == "rejected" and "shortlist" in " ".join(off_list.problems)
    wrong_sum = answer([{"po": PO1, "amount": "600.00"}, {"po": PO2, "amount": "300.00"}],
                       "split", attempt=2)
    assert wrong_sum.status == "rejected"
    good = answer([{"po": PO1, "amount": "600.00"}, {"po": PO2, "amount": "400.00"}],
                  "split", attempt=3)
    assert good.status == "ok" and good.answer.allocations[0].po == PO1


# --- Edge cases ----------------------------------------------------------------------------


def test_invoice_without_a_date_ranks_delivery_distance_last():
    lines = [po(PO1, delivery_date=date(2026, 10, 28)), po(PO2, to_invoice="9000.00")]
    assert pick(lines, invoice={"invoice_date": None}) == [PO2, PO1]


def test_history_for_a_po_not_in_the_exports_is_ignored():
    history = [PastUse(po="4599999999", times=9)]
    assert pick([po(PO1)], history) == [PO1]


def test_duplicate_short_texts_are_listed_once():
    lines = [po(PO1, item="10", short_text="Lane"), po(PO1, item="20", short_text="Lane"),
             po(PO1, item="30", short_text="")]
    (c,) = shortlist(inv(), D("1000.00"), summarize_pos(lines), (), RULES)
    assert c.short_texts == ("Lane",)


def test_unknown_funds_do_not_cover_the_invoice():
    (c,) = shortlist(inv(), D("1000.00"), summarize_pos([po(PO1, to_invoice=None)]), (), RULES)
    assert c.to_invoice is None and c.covers_invoice is False
