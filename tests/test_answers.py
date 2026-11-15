"""Answer formats for triage, read and exception (plan §5)."""

import json
from datetime import date
from decimal import Decimal as D
from pathlib import Path

import pytest
from pydantic import ValidationError

from apagent.answers import ExceptionAnswer, ReadAnswer, TriageAnswer

FIXTURES = Path(__file__).parent / "fixtures" / "answers"


def load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def bad(model, data, match, context=None):
    with pytest.raises(ValidationError, match=match):
        model.model_validate(data, context=context)


# --- triage -------------------------------------------------------------------


def test_triage_ok():
    a = TriageAnswer.model_validate(
        load("triage_invoice.json"), context={"attachment_names": ["Invoice 1001.pdf", "logo.png"]}
    )
    assert a.email_type == "invoice"
    assert a.invoice_attachments == ("Invoice 1001.pdf",)


@pytest.mark.parametrize(
    "kind",
    ["invoice", "credit_memo", "statement", "remittance", "portal_link", "bank_detail_change",
     "goods_receipt", "reminder", "ap_outgoing", "other"],
)
def test_triage_knows_every_email_type(kind):
    data = load("triage_invoice.json") | {"email_type": kind, "invoice_attachments": []}
    assert TriageAnswer.model_validate(data).email_type == kind


def test_triage_rejects():
    ok = load("triage_invoice.json")
    bad(TriageAnswer, ok | {"email_type": "spam"}, "email_type")
    bad(TriageAnswer, ok | {"confidence": "certain"}, "confidence")
    bad(TriageAnswer, ok | {"reason": "  "}, "reason")
    bad(TriageAnswer, ok | {"move_file_to": "Paid"}, "move_file_to")
    bad(TriageAnswer, ok | {"email_type": "remittance"}, "remittance email")
    bad(TriageAnswer, ok | {"email_type": "ap_outgoing"}, "ap_outgoing email")
    for carrier in ("statement", "reminder", "goods_receipt"):
        assert TriageAnswer.model_validate(ok | {"email_type": carrier}).invoice_attachments
    bad(TriageAnswer, ok, "not an attachment", context={"attachment_names": ["other.pdf"]})
    bad(TriageAnswer, ok | {"invoice_attachments": ["a.pdf", "a.pdf"]}, "twice")


# --- read ---------------------------------------------------------------------


def test_read_ok():
    a = ReadAnswer.model_validate(load("read_invoice.json"))
    assert a.invoice_date.value == date(2026, 8, 3)
    assert a.total.value == D("1149.75")
    assert isinstance(a.total.value, D)
    assert a.currency.value == "CAD"
    assert (a.tax.value, a.tax.page) == (None, None)
    assert a.po_numbers[0].value == "4500000001"
    assert a.total.page == 2


def read_with(field, value):
    return load("read_invoice.json") | {field: value}


@pytest.mark.parametrize(
    ("amount", "match"),
    [
        (1149.75, "exact amount"),  # a float: amounts must be text
        ("1,149.75", "not an amount"),
        ("$1149.75", "not an amount"),
        ("1149.755", "whole cents"),
        ("NaN", "not an amount"),
        ("1e3", "not an amount"),
        (True, "exact amount"),
    ],
)
def test_read_rejects_inexact_amounts(amount, match):
    bad(ReadAnswer, read_with("total", {"value": amount, "confidence": "high", "page": 1}), match)


def test_read_accepts_whole_and_negative_amounts():
    a = ReadAnswer.model_validate(
        read_with("total", {"value": "-125", "confidence": "high", "page": 1})
        | {"document_type": "credit_memo"}
    )
    assert a.total.value == D("-125")


def test_read_account_number_and_charges_per_account():
    plain = ReadAnswer.model_validate(load("read_invoice.json"))
    assert plain.account_number.value is None
    assert plain.account_charges == ()

    charges = [
        {"account": "111122223333", "amount": "900.10", "page": 3},
        {"account": "444455556666", "amount": "-20.00", "page": 7},
    ]
    a = ReadAnswer.model_validate(
        read_with("account_number", {"value": "111122223333", "confidence": "high", "page": 1})
        | {"account_charges": charges}
    )
    assert a.account_number.value == "111122223333"
    assert [c.amount for c in a.account_charges] == [D("900.10"), D("-20.00")]

    bad(ReadAnswer, read_with("account_charges", charges + charges[:1]), "listed twice")
    bad(ReadAnswer, read_with("account_charges", [charges[0] | {"amount": 900.1}]), "exact amount")
    bad(ReadAnswer, read_with("account_charges", [charges[0] | {"page": 0}]), "page")
    bad(ReadAnswer, read_with("account_charges", [charges[0] | {"po": "4500000001"}]), "po")
    bad(ReadAnswer, read_with("account_number", {"value": "", "confidence": "high", "page": 1}),
        "empty text")
    missing = load("read_invoice.json")
    del missing["account_number"]
    bad(ReadAnswer, missing, "account_number")


def test_read_rejects():
    ok = load("read_invoice.json")
    bad(ReadAnswer, read_with("total", {"value": "10.00", "confidence": "high"}), "needs the page")
    bad(ReadAnswer, read_with("tax", {"value": None, "confidence": "high", "page": 1}), "without")
    bad(ReadAnswer, read_with("total", {"value": "10.00", "confidence": "high", "page": 0}), "page")
    bad(ReadAnswer, read_with("currency", {"value": "MXN", "confidence": "high", "page": 1}),
        "currency")
    bad(ReadAnswer, read_with("invoice_date", {"value": "8/3/2026", "confidence": "high",
                                               "page": 1}), "invoice_date")
    bad(ReadAnswer, read_with("invoice_number", {"value": " ", "confidence": "high", "page": 1}),
        "empty text")
    bad(ReadAnswer, read_with("document_type", "statement"), "document_type")
    bad(ReadAnswer, read_with("suggested_description", ""), "suggested_description")
    bad(ReadAnswer, read_with("po_numbers", [{"value": None, "confidence": "low"}]), "empty entr")
    bad(ReadAnswer, ok | {"gr": "Yes"}, "gr")  # Claude never sets GR
    bad(ReadAnswer, ok | {"file_name": "x.pdf"}, "file_name")  # nor file names
    missing = dict(ok)
    del missing["remit_to"]
    bad(ReadAnswer, missing, "remit_to")


# --- exception ----------------------------------------------------------------

CTX = {"candidate_pos": ["4500000001", "4500000002", "4500000003"], "net_amount": "1000.00"}


def test_exception_split_ok():
    a = ExceptionAnswer.model_validate(load("exception_split.json"), context=CTX)
    assert [(x.po, x.amount) for x in a.allocations] == [
        ("4500000001", D("600.00")),
        ("4500000002", D("400.00")),
    ]


def test_exception_single_po_and_cannot_tell():
    ok = load("exception_split.json")
    one = ok | {"suggestion": "po", "allocations": [{"po": "4500000003", "amount": "1000.00"}]}
    assert ExceptionAnswer.model_validate(one, context=CTX).suggestion == "po"
    none = ok | {"suggestion": "cannot_tell", "allocations": []}
    assert ExceptionAnswer.model_validate(none, context=CTX).allocations == ()


def test_exception_rejects():
    ok = load("exception_split.json")
    alloc = ok["allocations"]
    bad(ExceptionAnswer, ok | {"suggestion": "po"}, "does not go with 2")
    bad(ExceptionAnswer, ok | {"suggestion": "cannot_tell"}, "does not go with 2")
    bad(ExceptionAnswer, ok | {"allocations": alloc[:1]}, "does not go with 1")
    bad(ExceptionAnswer, ok | {"reasons": []}, "reasons")
    bad(ExceptionAnswer, ok | {"reasons": [" "]}, "reason is empty")
    bad(ExceptionAnswer, ok | {"allocations": [alloc[0], alloc[0]]}, "twice")
    bad(ExceptionAnswer, ok | {"allocations": [alloc[0], {"po": "4500000002", "amount": "0"}]},
        "zero")
    bad(ExceptionAnswer, ok | {"allocations": [alloc[0], {"po": "4500000002", "amount": 400.0}]},
        "exact amount")
    bad(ExceptionAnswer, ok | {"allocations": [alloc[0], {"po": "4599999999", "amount": "400.00"}]},
        "not on the shortlist", context=CTX)
    bad(ExceptionAnswer, ok, "add up to 1000.00", context=CTX | {"net_amount": "1000.01"})
    bad(ExceptionAnswer, ok | {"gr": "Yes"}, "gr")
    bad(ExceptionAnswer, ok | {"pr_po": "4500000001"}, "pr_po")
