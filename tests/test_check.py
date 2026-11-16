"""The checks on Claude's read answers, one at a time (everything is made up)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal as D

import pytest

from apagent.answers import Confidence, ReadAnswer
from apagent.check import (
    Flag,
    Prior,
    _flag,
    _note,
    _stop,
    account_digits,
    answer_pages,
    check_aws,
    check_bank_wording,
    check_company,
    check_confidence,
    check_currency,
    check_dates,
    check_document_duplicates,
    check_pdf_text,
    check_po_company,
    check_posted,
    check_remit_to,
    check_sender,
    check_status,
    check_totals,
    check_tracker_duplicates,
    check_vendor,
    close_form,
    fold,
    lowest_read_confidence,
)
from apagent.exports import PoSummary
from apagent.io.tracker import TrackerRow
from apagent.rules import load_checks
from apagent.vendor_items import VendorItem
from apagent.vendors import vendor_master
from test_aws_map import A1, A2, MAP, make_map

RULES = load_checks()


def codes(flags) -> list[str]:
    return [f.code for f in flags]


def sev(flags, code: str) -> str:
    return next(f.severity for f in flags if f.code == code)


# --- building answers --------------------------------------------------------------------------


def rd(value=None, page=1, conf="high"):
    return {"value": value, "confidence": conf, "page": page if value is not None else None}


def answer(**over) -> ReadAnswer:
    data = {
        "document_type": "invoice",
        "vendor_name": rd("Acme Parts Ltd"),
        "invoice_number": rd("INV-1001"),
        "invoice_date": rd("2026-03-01"),
        "currency": rd("USD"),
        "total": rd("100.00"),
        "tax": rd(),
        "gst": rd(),
        "qst": rd(),
        "billed_entity": rd("Emovis US Inc"),
        "account_number": rd(),
        "service_period": rd(),
        "remit_to": rd("Acme Parts, PO Box 1, Anytown"),
        "suggested_description": "Parts",
    }
    data.update(over)
    return ReadAnswer.model_validate(data)


def row(n: int, **over) -> TrackerRow:
    data = {
        "row": n, "company": "1391", "vendor_id": "100", "vendor_name": "Acme Parts Ltd",
        "invoice_number": "INV-0001", "invoice_date": date(2026, 1, 10), "currency": "USD",
        "amount": D("100.00"), "status": "Paid",
    }
    data.update(over)
    return TrackerRow(**data)


# --- 1. vendor ---------------------------------------------------------------------------------


def vendor(read_id, name, master):
    return check_vendor(read_id, name, master, RULES.vendor)


def test_vendor_from_text_name_both_and_neither():
    master = vendor_master([row(1), row(2, vendor_id="200", vendor_name="Other Corp")])
    assert vendor(None, "ACME parts ltd", master) == ("100", ())  # exact after normalise
    assert vendor("100", "Acme Parts Ltd", master) == ("100", ())
    assert vendor("0100", "Acme Parts", master)[0] == "100"  # leading zeros do not matter
    supplier, flags = vendor(None, "Brand New Co", master)
    assert supplier is None and codes(flags) == ["vendor_new"]
    assert sev(flags, "vendor_new") == "flag"
    assert vendor(None, None, master)[0] is None


def test_vendor_conflict_and_ambiguous_name():
    master = vendor_master([row(1), row(2, vendor_id="200", vendor_name="Other Corp")])
    supplier, flags = vendor("200", "Acme Parts Ltd", master)  # name says 100, text says 200
    assert supplier is None and codes(flags) == ["vendor_conflict"]
    assert sev(flags, "vendor_conflict") == "stop"
    shared = vendor_master([row(1), row(2, vendor_id="200")])  # one name, two IDs
    assert vendor(None, "Acme Parts Ltd", shared)[0] is None
    assert vendor("200", "Acme Parts Ltd", shared) == ("200", ())  # text hit, name is close


def test_vendor_close_name_candidate():
    master = vendor_master([row(1, vendor_name="CNP Agro")])
    supplier, flags = vendor(None, "CNPAgro, Corp.", master)
    assert supplier == "100" and codes(flags) == ["vendor_close_name"]
    assert sev(flags, "vendor_close_name") == "note"
    # the exact hit wins and says nothing extra
    assert vendor(None, "cnp agro", master) == ("100", ())
    # the text candidate agrees with the close hit
    assert vendor("100", "CNPAgro Inc", master)[1][0].code == "vendor_close_name"
    # accents and legal words go; legal words alone are not a name
    acc = vendor_master([row(1, vendor_name="Société Québec Limitée")])
    assert vendor(None, "SOCIETE QUEBEC LTD", acc)[0] == "100"
    # fewer than 4 characters left: no close hit
    tiny = vendor_master([row(1, vendor_name="ABC Inc")])
    assert vendor(None, "A B C Corp", tiny)[0] is None
    # several IDs share the close form: no hit
    two = vendor_master([row(1, vendor_name="CNP Agro"),
                         row(2, vendor_id="200", vendor_name="C N P Agro Ltd")])
    assert vendor(None, "CNPAGRO", two)[0] is None
    # close hit and the text candidate point to different vendors: conflict
    other = vendor_master([row(1, vendor_name="CNP Agro"),
                           row(2, vendor_id="200", vendor_name="Zeta Works")])
    supplier, flags = vendor("200", "CNPAgro Corp", other)
    assert supplier is None and codes(flags) == ["vendor_conflict"]


def test_close_form_drops_legal_words_only_from_the_end():
    words = RULES.vendor.legal_words
    assert close_form("CNPAgro, Corp.", words) == "cnpagro"
    assert close_form("Acme Parts Co Ltd", words) == "acmeparts"  # repeatedly, at the end
    assert close_form("Co Parts Ltd", words) == "coparts"  # the leading "Co" stays
    assert close_form("Inc Works", words) == "incworks"
    assert close_form("Société Québec Limitée", words) == "societequebec"
    assert close_form("Ltd Inc", words) == ""


def test_close_name_does_not_match_when_a_legal_word_is_inside():
    master = vendor_master([row(1, vendor_name="Parts Works")])
    assert vendor(None, "Parts Co Works", master)[0] is None  # not "partsworks"


def test_vendor_text_candidate_alone_needs_a_close_printed_name():
    master = vendor_master([row(1, vendor_name="Acme Parts Ltd"),
                            row(2, vendor_id="200", vendor_name="Zeta Works")])
    # close forms equal (two IDs share the close form, so the name alone decides nothing)
    twins = vendor_master([row(2, vendor_id="200", vendor_name="Zeta Works"),
                           row(3, vendor_id="300", vendor_name="Zeta Works Ltd")])
    assert vendor("200", "Zeta Works Inc.", twins) == ("200", ())
    # one contains the other, the shorter at least 5 characters
    supplier, flags = vendor("100", "Acme Parts Ltd - " + "Q" * 70, master)
    assert supplier == "100" and codes(flags) == ["vendor_name_partly"]
    assert sev(flags, "vendor_name_partly") == "flag"
    assert "Acme Parts Ltd" in flags[0].text and "Q" * 43 in flags[0].text
    assert "Q" * 44 not in flags[0].text  # the printed name is cut to 60 characters
    assert vendor("100", "Acme", master)[0] is None  # "acme" is only 4 characters
    # a different vendor printed: refused, naming both, as a stop
    supplier, flags = vendor("200", "Someone Else Inc", master)
    assert supplier is None and codes(flags) == ["vendor_name_differs"]
    assert sev(flags, "vendor_name_differs") == "stop"
    assert "Zeta Works" in flags[0].text and "Someone Else Inc" in flags[0].text
    # printed name missing: keep the text candidate, flag it
    supplier, flags = vendor("200", None, master)
    assert supplier == "200" and codes(flags) == ["vendor_from_text_only"]
    assert sev(flags, "vendor_from_text_only") == "flag"
    # a text ID with no as-of rows cannot be compared: kept, flagged
    supplier, flags = vendor("999", "Whoever Ltd", master)
    assert supplier == "999" and codes(flags) == ["vendor_from_text_only"]


# --- 2. company --------------------------------------------------------------------------------


def company(bill_to, history=()):
    return check_company(bill_to, set(history), RULES.bill_to, RULES.vendor.legal_words)


@pytest.mark.parametrize(
    ("bill_to", "expected"),
    [
        ("Emovis US Inc.", "1391"),
        ("EMOVIS US", "1391"),
        ("Emovis Technologies US, LLC", "1279"),
        ("Émovis Technologies Québec Inc", "1320"),
        ("Technologie Emovis Quebec", "1320"),
        ("Emovis Operations NA Inc", "1280"),
        ("emovis operations north america", "1280"),
        ("Emovis Operations Puerto Rico LLC", "1280"),
    ],
)
def test_company_names_without_history(bill_to, expected):
    got, flags = company(bill_to)
    assert got == expected
    assert codes(flags) == ["company_from_bill_to_only"]
    assert sev(flags, "company_from_bill_to_only") == "flag"


def test_company_prefix_needs_a_word_boundary_and_longest_wins():
    got, flags = company("Emovis USA Corp")  # "emovis us" is not a prefix of "emovis usa"
    assert got is None and "bill_to_not_recognised" in codes(flags)
    got, _ = company("Emovis Technologies US Inc")  # not 1391 although it starts with "emovis"
    assert got == "1279"


def test_company_other_group_stops_even_with_history():
    got, flags = company("Emovis SAS", ["1391"])
    assert got is None and codes(flags) == ["bill_to_other_group"]
    assert sev(flags, "bill_to_other_group") == "stop"
    assert company("Abertis Mobility Services Inc")[0] is None


def test_company_only_legal_words_may_follow_the_name():
    for name in ("Emovis US Holdings", "Emovis US Services Inc", "Emovis Operations NA Ltd Branch",
                 "Emovis Operations", "Emovis Operations Canada"):
        got, flags = company(name)
        assert got is None, name
        assert codes(flags) == ["bill_to_not_recognised", "company_unclear"], name
        assert sev(flags, "bill_to_not_recognised") == "flag"
    # with history the company comes from it, and the unrecognised name is still flagged
    got, flags = company("Emovis US Holdings", ["1391"])
    assert got == "1391" and codes(flags)[0] == "bill_to_not_recognised"
    # legal words may follow, several, in any case
    assert company("EMOVIS US Inc. LLC")[0] == "1391"


def test_company_other_group_is_checked_first_and_follows_the_same_rule():
    for name in ("Emovis Operations Ireland", "emovis operations ireland ltd", "Emovis SAS Inc"):
        got, flags = company(name, ["1280"])
        assert got is None and codes(flags) == ["bill_to_other_group"], name
    # not followed by legal words only: not the other group, not recognised
    got, flags = company("Emovis SAS Branch Office")
    assert got is None and codes(flags) == ["bill_to_not_recognised", "company_unclear"]
    # "emovis operations" + something that is not in the company list is not 1280
    assert company("Emovis Operations Ireland Inc")[0] is None


def test_company_history_one_company():
    assert company("Emovis US", ["1391"]) == ("1391", ())
    got, flags = company("Emovis Operations NA", ["1391"])
    assert got == "1391" and codes(flags) == ["company_bill_to_differs"]
    assert sev(flags, "company_bill_to_differs") == "flag"
    got, flags = company("Emovis", ["1391"])  # ambiguous name
    assert got == "1391" and codes(flags) == ["company_from_vendor_history"]
    assert sev(flags, "company_from_vendor_history") == "note"
    got, flags = company(None, ["1320"])
    assert got == "1320" and codes(flags) == ["company_from_vendor_history"]
    got, flags = company("Some Stranger Inc", ["1391"])
    assert got == "1391"
    assert codes(flags) == ["bill_to_not_recognised", "company_from_vendor_history"]


def test_company_history_several_companies():
    got, flags = company("Emovis Operations NA", ["1280", "1391"])
    assert got == "1280" and codes(flags) == ["company_vendor_in_several"]
    assert sev(flags, "company_vendor_in_several") == "flag"
    assert "1280" in flags[0].text and "1391" in flags[0].text
    got, flags = company("Emovis US", ["1280", "1320"])  # named company not in the history
    assert got is None and codes(flags) == ["company_unclear"]
    assert sev(flags, "company_unclear") == "stop"
    got, flags = company("Emovis", ["1280", "1391"])
    assert got is None and codes(flags) == ["company_unclear"]


def test_company_no_history_and_no_name():
    got, flags = company("Emovis")
    assert got is None and codes(flags) == ["company_unclear"]
    got, flags = company(None)
    assert got is None and codes(flags) == ["company_unclear"]
    got, flags = company("Mystery Ltd")
    assert got is None and codes(flags) == ["bill_to_not_recognised", "company_unclear"]
    assert sev(flags, "bill_to_not_recognised") == "flag"


# --- 2b. the PO's company decides ---------------------------------------------------------------


def po_sum(po: str, company: str = "1391", supplier_id: str = "100") -> PoSummary:
    return PoSummary(
        company=company, po=po, supplier_id=supplier_id, currency="USD",
        delivered=D("0"), invoiced=D("0"), to_invoice=None, lines=(),
    )


def pos_of(*summaries: PoSummary) -> dict[str, PoSummary]:
    return {s.po: s for s in summaries}


OURS = {"1279", "1280", "1320", "1391"}


def by_po(printed, pos, base=("1391", ()), supplier="100", ours=OURS):
    company_, flags_ = base
    return check_po_company(company_, flags_, printed, supplier, pos, ours)


def test_po_company_no_pos_changes_nothing():
    base = company("Emovis US", ["1391"])
    flags = (_flag("company_bill_to_differs", "x"),)
    assert check_po_company("1391", flags, ["4500012345"], "100", None) == ("1391", flags)
    assert check_po_company("1391", flags, ["4500012345"], "100", {}) == ("1391", flags)
    assert base == ("1391", ())


def test_po_company_same_company_replaces_company_notes():
    flags = (
        _flag("bill_to_not_recognised", "x"),
        _note("company_from_vendor_history", "y"),
    )
    got, out = by_po(["PO 4500012345"], pos_of(po_sum("4500012345", "1391")), ("1391", flags))
    assert got == "1391"
    assert codes(out) == ["bill_to_not_recognised", "company_from_po"]
    assert sev(out, "company_from_po") == "note"
    assert "1391" in out[1].text and "4500012345" in out[1].text


def test_po_company_overrides_bill_to_and_history():
    flags = (_flag("company_bill_to_differs", "x"),)
    got, out = by_po(["4500012345"], pos_of(po_sum("4500012345", "1280")), ("1391", flags))
    assert got == "1280"
    assert codes(out) == ["company_from_po", "company_po_overrides"]
    assert sev(out, "company_po_overrides") == "note"
    assert "1391" in out[1].text and "1280" in out[1].text


def test_po_company_settles_an_unclear_company():
    flags = (_stop("company_unclear", "x"),)
    got, out = by_po(["4500012345"], pos_of(po_sum("4500012345", "1320")), (None, flags))
    assert got == "1320" and codes(out) == ["company_from_po"]  # no override note: no earlier


def test_po_company_not_in_pos_keeps_everything():
    flags = (_stop("company_unclear", "x"),)
    got, out = by_po(["4500099999"], pos_of(po_sum("4500012345", "1320")), (None, flags))
    assert got is None and out == flags


def test_po_company_never_overrides_other_group():
    flags = (_stop("bill_to_other_group", "x"),)
    got, out = by_po(["4500012345"], pos_of(po_sum("4500012345", "1320")), (None, flags))
    assert got is None and out == flags


def test_po_company_other_suppliers_po_is_ignored_and_flagged():
    flags = (_note("company_from_vendor_history", "y"),)
    pos = pos_of(po_sum("4500012345", "1320", supplier_id="999"))
    got, out = by_po(["4500012345"], pos, ("1391", flags))
    assert got == "1391"
    assert codes(out) == ["company_from_vendor_history", "po_other_supplier"]
    assert sev(out, "po_other_supplier") == "flag" and "4500012345" in out[1].text
    # leading zeros do not matter
    pos = pos_of(po_sum("4500012345", "1320", supplier_id="0000100"))
    got, out = by_po(["4500012345"], pos, ("1391", flags))
    assert got == "1320" and codes(out) == ["company_from_po", "company_po_overrides"]


def test_po_company_unknown_supplier_still_counts():
    pos = pos_of(po_sum("4500012345", "1320", supplier_id="999"))
    got, out = by_po(["4500012345"], pos, ("1391", ()), supplier=None)
    assert got == "1320" and "po_other_supplier" not in codes(out)
    assert "company_from_po_vendor_unknown" in codes(out)
    assert sev(out, "company_from_po_vendor_unknown") == "flag"
    assert "vendor is not known" in out[-1].text
    # a known vendor gets no such flag
    _, known = by_po(["4500012345"], pos_of(po_sum("4500012345", "1320", "100")), ("1391", ()))
    assert "company_from_po_vendor_unknown" not in codes(known)


def test_po_company_two_companies_is_a_stop():
    pos = pos_of(po_sum("4500012345", "1320"), po_sum("4500067890", "1391"))
    flags = (_note("company_from_vendor_history", "y"), _flag("bill_to_not_recognised", "z"))
    got, out = by_po(["4500012345", "4500067890"], pos, ("1391", flags))
    assert got is None
    assert codes(out) == ["bill_to_not_recognised", "po_companies_differ"]
    assert sev(out, "po_companies_differ") == "stop"
    assert "1320" in out[1].text and "1391" in out[1].text


def test_po_company_two_pos_in_one_company_name_both():
    pos = pos_of(po_sum("4500012345", "1320"), po_sum("4500067890", "1320"))
    got, out = by_po(["4500012345", "PO 4500067890", "4500012345"], pos)
    assert got == "1320"
    assert out[0].text.count("4500012345") == 1 and "4500067890" in out[0].text


@pytest.mark.parametrize(
    "printed, found",
    [
        ("PO 4500012345", True),
        ("4500012345-10", True),
        ("4500012345/10", True),
        ("PO#4500012345.", True),
        ("45000123456", False),  # 11 digits
        ("14500012345", False),  # part of a longer run
        ("4600012345", False),  # does not start with 45
        ("450001234", False),  # 9 digits
    ],
)
def test_po_company_text_forms(printed, found):
    pos = pos_of(po_sum("4500012345", "1320"), po_sum("4600012345", "1320"),
                 po_sum("45000123456", "1320"), po_sum("14500012345", "1320"))
    got, _ = by_po([printed], pos)
    assert got == ("1320" if found else "1391")


def test_po_company_a_company_that_is_not_ours_is_ignored():
    flags = (_note("company_from_vendor_history", "y"),)
    pos = pos_of(po_sum("4500012345", "9999"))
    got, out = by_po(["4500012345"], pos, ("1391", flags))
    assert got == "1391" and out == flags


def test_fold_removes_accents():
    assert fold("Québec, Inc.") == "quebec inc"


# --- 3. sign and totals ------------------------------------------------------------------------


def totals(doc="invoice", total="100.00", tax=None, gst=None, qst=None, charges=()):
    def d(x):
        return None if x is None else D(x)

    return check_totals(doc, d(total), d(tax), d(gst), d(qst), [D(c) for c in charges],
                        RULES.totals)


def test_plain_invoice():
    t = totals()
    assert t.amount == D("100.00") and t.flags == ()


def test_total_missing_is_a_stop():
    t = totals(total=None, tax="5.00")
    assert t.amount is None and t.tax is None and codes(t.flags) == ["total_missing"]
    assert sev(t.flags, "total_missing") == "stop"


def test_credit_memo_printed_positive_and_negative():
    pos = totals("credit_memo", total="100.00", tax="5.00", gst="3.00", qst="6.00")
    assert pos.amount == D("-100.00")
    assert (pos.tax, pos.gst, pos.qst) == (D("-5.00"), D("-3.00"), D("-6.00"))
    assert codes(pos.flags) == ["credit_sign_applied"]
    assert sev(pos.flags, "credit_sign_applied") == "note"
    neg = totals("credit_memo", total="-100.00", gst="-3.00")
    assert neg.amount == D("-100.00") and neg.gst == D("-3.00")
    assert "credit_sign_applied" not in codes(neg.flags)
    # a credit memo with a negative total and positive taxes: taxes follow the amount
    mixed = totals("credit_memo", total="-100.00", gst="3.00")
    assert mixed.gst == D("-3.00")


def test_negative_and_zero_invoice():
    assert sev(totals(total="-5.00").flags, "negative_invoice") == "stop"
    t = totals(total="0.00")
    assert t.amount == D("0.00") and codes(t.flags) == ["zero_total"]
    assert sev(t.flags, "zero_total") == "flag"
    z = totals("credit_memo", total="0.00")  # no negative zero
    assert str(z.amount) == "0.00" and "zero_total" in codes(z.flags)


def test_minus_zero_becomes_zero():
    for doc in ("invoice", "credit_memo"):
        t = totals(doc, total="-0.00", tax="-0.00", gst="-0.00", qst="-0.00")
        for value in (t.amount, t.tax, t.gst, t.qst):
            assert str(value) == "0.00" and not value.is_signed(), doc
    t = totals("credit_memo", total="10.00", tax="-0.00")
    assert str(t.tax) == "0.00" and t.amount == D("-10.00")


def test_taxes_exceed_total():
    t = totals(total="100.00", gst="60.00", qst="50.00")
    assert "taxes_exceed_total" in codes(t.flags) and sev(t.flags, "taxes_exceed_total") == "stop"
    assert "taxes_exceed_total" not in codes(totals(total="100.00", gst="5.00", qst="9.98").flags)
    # equal is allowed, one cent over is not
    assert "taxes_exceed_total" not in codes(totals(total="100.00", tax="100.00").flags)
    assert "taxes_exceed_total" in codes(totals(total="100.00", tax="100.01").flags)


def test_tax_twice():
    t = totals(total="200.00", tax="5.00", gst="5.00")
    assert "tax_twice" in codes(t.flags) and sev(t.flags, "tax_twice") == "flag"
    assert "tax_twice" in codes(totals(total="200.00", gst="5.00", qst="5.00").flags)
    assert "tax_twice" not in codes(totals(total="200.00", tax="0.00", gst="0.00").flags)
    assert "tax_twice" not in codes(totals(total="200.00", tax="5.00", gst="6.00").flags)


def test_gst_qst_ratio():
    assert "gst_qst_ratio" not in codes(totals(total="200.00", gst="5.00", qst="10.00").flags)
    exact_low = totals(total="200.00", gst="5.00", qst="9.75")  # ratio 1.95
    exact_high = totals(total="200.00", gst="5.00", qst="10.25")  # ratio 2.05
    assert "gst_qst_ratio" not in codes(exact_low.flags + exact_high.flags)
    bad = totals(total="200.00", gst="5.00", qst="9.74")
    assert sev(bad.flags, "gst_qst_ratio") == "flag"
    assert "gst_qst_ratio" in codes(totals(total="200.00", gst="5.00", qst="10.26").flags)
    assert "gst_qst_ratio" not in codes(totals(total="200.00", gst="5.00", qst="0.00").flags)


def test_gst_too_high():
    ok = totals(total="105.05", gst="5.05")  # net 100.00, limit 5.05
    assert "gst_too_high" not in codes(ok.flags)
    high = totals(total="105.10", gst="5.10")  # net 100.00
    assert sev(high.flags, "gst_too_high") == "flag"
    assert "gst_too_high" not in codes(totals(total="100.00").flags)
    # the net takes tax and QST off as well
    t = totals(total="100.00", gst="5.00", qst="10.00", tax="85.00")
    assert "gst_too_high" in codes(t.flags)
    # the same on a credit memo printed positive
    assert "gst_too_high" in codes(totals("credit_memo", total="105.10", gst="5.10").flags)


def test_account_charges_sum_exactly():
    assert totals(total="100.00", charges=["60.00", "40.00"]).flags == ()
    off = totals(total="100.00", charges=["60.00", "40.01"])
    assert sev(off.flags, "account_charges_sum") == "stop"
    assert "account_charges_sum" not in codes(totals(total="100.00").flags)


def test_totals_refuse_floats():
    with pytest.raises(TypeError):
        check_totals("invoice", 100.0, None, None, None, [], RULES.totals)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        check_totals("invoice", D("100.00"), None, 5.0, None, [], RULES.totals)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        check_totals("invoice", D("100.00"), None, None, None, [60.0], RULES.totals)  # type: ignore[list-item]


def test_decimal_exactness_no_float_rounding():
    # 0.1 + 0.2 style: three charges that add to the total exactly in Decimal
    assert totals(total="0.30", charges=["0.10", "0.20"]).flags == ()
    assert isinstance(totals(total="0.30").amount, D)


# --- 4. dates ----------------------------------------------------------------------------------


def test_dates():
    e = date(2026, 3, 10)
    assert check_dates(date(2026, 3, 1), e, RULES.dates) == ()
    assert codes(check_dates(None, e, RULES.dates)) == ["date_missing"]
    assert sev(check_dates(None, e, RULES.dates), "date_missing") == "stop"
    assert check_dates(date(2026, 3, 17), e, RULES.dates) == ()  # 7 days after: allowed
    late = check_dates(date(2026, 3, 18), e, RULES.dates)
    assert codes(late) == ["date_after_email"] and sev(late, "date_after_email") == "flag"
    assert check_dates(date(2025, 3, 10), e, RULES.dates) == ()  # exactly 365 days before
    old = check_dates(date(2025, 3, 9), e, RULES.dates)
    assert codes(old) == ["date_old"] and sev(old, "date_old") == "flag"
    unknown = check_dates(date(2026, 3, 1), None, RULES.dates)
    assert codes(unknown) == ["email_date_unknown"] and sev(unknown, "email_date_unknown") == "note"


# --- 5. the PDF's text -------------------------------------------------------------------------


def pdf(number="INV-1001", npage=1, total="100.00", tpage=1, cited=None, pages=()):
    return check_pdf_text(number, npage, None if total is None else D(total), tpage,
                          cited or {}, None if pages is None else list(pages))


def test_pdf_unavailable():
    f = pdf(pages=None)
    assert codes(f) == ["pdf_unavailable"] and sev(f, "pdf_unavailable") == "flag"


def test_number_and_total_found():
    assert pdf(pages=["Invoice no. INV 1001\nTotal 100.00"]) == ()
    # letters and digits only, any case
    assert pdf(pages=["invoice inv/1001 total $100.00"]) == ()


def test_number_leading_zero_is_not_dropped():
    assert pdf(number="0042", total=None, pages=["Invoice 0042"]) == ()
    f = pdf(number="0042", total=None, pages=["Invoice 42"])
    assert codes(f) == ["number_not_in_text"] and sev(f, "number_not_in_text") == "stop"


def test_number_on_other_page_and_missing():
    f = pdf(npage=1, total=None, pages=["cover letter", "Invoice INV-1001"])
    assert codes(f) == ["number_on_other_page"] and sev(f, "number_on_other_page") == "note"
    f = pdf(total=None, pages=["something else entirely"])
    assert codes(f) == ["number_not_in_text"]


def test_scanned_page():
    f = pdf(pages=["", "  \n "])
    assert codes(f) == ["number_not_verifiable", "total_not_verifiable"]
    assert sev(f, "number_not_verifiable") == "flag" and sev(f, "total_not_verifiable") == "note"
    # found on another page: the other-page note wins over "not verifiable"
    f = pdf(total=None, pages=["", "Invoice INV-1001"])
    assert codes(f) == ["number_on_other_page"]
    # the cited page has text without the number: a stop, not "not verifiable"
    f = pdf(total=None, pages=["words only"])
    assert codes(f) == ["number_not_in_text"]


def test_total_digits_and_other_page():
    assert pdf(total="13428.00", number=None, pages=["Amount due 13,428.00 USD"]) == ()
    assert pdf(total="13428.00", number=None, pages=["x", "Amount due 13 428.00"], tpage=1) == ()
    f = pdf(total="13428.00", number=None, pages=["Amount due 13,428.10"])
    assert codes(f) == ["total_not_in_text"] and sev(f, "total_not_in_text") == "flag"
    # a credit memo's total is compared by its absolute value
    assert pdf(total="-250.50", number=None, pages=["Credit 250.50"]) == ()
    assert pdf(total="7.5", number=None, pages=["Total 7.50"]) == ()


def test_number_must_be_whole_runs_in_a_row():
    ok = pdf(number="INV-2025-142", total=None, pages=["Invoice INV 2025 142 date"])
    assert ok == ()
    # the same letters and digits, but not as the same runs: only "in pieces"
    f = pdf(number="INV-2025-142", total=None, pages=["Invoice INV2025142"])
    assert codes(f) == ["number_loosely_in_text"] and sev(f, "number_loosely_in_text") == "flag"
    f = pdf(number="20260115", total=None, pages=["Date 2026 01 15"])
    assert codes(f) == ["number_loosely_in_text"]
    # the runs are there but not in a row
    f = pdf(number="INV-2025-142", total=None, pages=["INV 2025 and also 142"])
    assert codes(f) == ["number_not_in_text"]
    # a run that is part of a longer run is not the number (it is at most "in pieces")
    f = pdf(number="1001-77", total=None, pages=["ref 21001 77"])
    assert codes(f) == ["number_loosely_in_text"]
    f = pdf(number="1001-77", total=None, pages=["ref 21001 78"])
    assert codes(f) == ["number_not_in_text"]


def test_number_found_on_another_page_needs_whole_runs_too():
    f = pdf(number="INV-2025-142", total=None, pages=["cover", "Invoice INV 2025 142"])
    assert codes(f) == ["number_on_other_page"]
    f = pdf(number="INV-2025-142", total=None, pages=["cover", "Invoice INV2025142"])
    assert codes(f) == ["number_not_in_text"]  # only in pieces, and not on the cited page


def test_number_too_short_is_flagged_without_a_text_test():
    f = pdf(number="A1", total=None, pages=["nothing like it"])
    assert codes(f) == ["number_too_short"] and sev(f, "number_too_short") == "flag"
    f = pdf(number="A1", total=None, pages=["A1"])
    assert codes(f) == ["number_too_short"]
    assert pdf(number="A12", total=None, pages=["Invoice A12"]) == ()  # 3 characters is enough


def test_total_must_be_a_whole_amount_token():
    # 1,000.00 and 5,100.00 are not 100.00
    for text in ("Total 1,000.00", "Total 5,100.00", "Total 100.001", "Total 1100.00",
                 "Total 100.0", "Total 2100.00 and 100"):
        f = pdf(number=None, pages=[text])
        assert codes(f) == ["total_not_in_text"], text
    for text in ("Total 100.00", "Total: 100,00 EUR", "Sum 1 100.00 and 100.00", "USD100.00",
                 "(100.00)"):
        assert pdf(number=None, pages=[text]) == (), text
    # thousands separators of every kind, comma, dot, space, apostrophe, no-break space
    for text in ("13,428.00", "13.428,00", "13 428.00", "13'428.00", "13 428,00",
                 "13 428.00"):
        assert pdf(number=None, total="13428.00", pages=[f"Amount {text} due"]) == (), text
    assert pdf(number=None, total="13428.00", pages=["Amount 13,428.01"])[0].code == (
        "total_not_in_text")


def test_zero_total_has_no_text_test():
    assert pdf(number=None, total="0.00", pages=["nothing at all"]) == ()


def test_page_out_of_range_once_naming_fields():
    f = pdf(npage=3, tpage=4, cited={"invoice_number": 3, "total": 4, "remit_to": 1},
            pages=["Invoice INV-1001 100.00"])
    out = [x for x in f if x.code == "page_out_of_range"]
    assert len(out) == 1 and out[0].severity == "stop"
    assert "invoice_number" in out[0].text and "total" in out[0].text
    assert "remit_to" not in out[0].text


def test_answer_pages_lists_cited_pages():
    a = answer(total=rd("100.00", page=2), po_numbers=[rd("4500000001", page=3)],
               account_charges=[{"account": "111111111111", "amount": "100.00", "page": 5}])
    pages = answer_pages(a)
    assert pages["total"] == 2 and pages["po_numbers[1]"] == 3
    assert pages["account_charges[1]"] == 5 and pages["vendor_name"] == 1
    assert "gst" not in pages


# --- 6. currency -------------------------------------------------------------------------------


def test_currency():
    assert check_currency("USD", set()) == ("USD", "printed", ())
    assert check_currency("USD", {"USD"}) == ("USD", "printed", ())
    assert check_currency("USD", {"USD", "CAD"}) == ("USD", "printed", ())
    cur, src, flags = check_currency("USD", {"CAD"})
    assert (cur, src) == ("USD", "printed") and codes(flags) == ["currency_differs_from_history"]
    assert sev(flags, "currency_differs_from_history") == "flag"
    cur, src, flags = check_currency(None, {"CAD"})
    assert (cur, src) == ("CAD", "vendor history") and codes(flags) == ["currency_from_history"]
    assert sev(flags, "currency_from_history") == "note"
    cur, src, flags = check_currency(None, {"CAD", "USD"})
    assert (cur, src) == (None, None) and codes(flags) == ["currency_unknown"]
    assert codes(check_currency(None, set())[2]) == ["currency_unknown"]


# --- 7. duplicates -----------------------------------------------------------------------------


def trk(number="INV-1001", amount="100.00", day=date(2026, 3, 1), rows=(), near=7):
    return check_tracker_duplicates("100", number, None if amount is None else D(amount), day,
                                    list(rows), near)


def test_tracker_same_number():
    flags, found = trk(rows=[row(7, invoice_number="inv 1001", status="Paid")])
    assert found == 7 and codes(flags) == ["duplicate_tracker"]
    assert sev(flags, "duplicate_tracker") == "stop"
    assert "row 7" in flags[0].text and "Paid" in flags[0].text


def test_tracker_names_at_most_three_rows():
    rows = [row(n, invoice_number="INV-1001") for n in range(10, 16)]
    flags, found = trk(rows=rows)
    assert found == 10
    assert "row 10" in flags[0].text and "row 12" in flags[0].text
    assert "row 13" not in flags[0].text and "3 more" in flags[0].text


def test_tracker_other_supplier_and_unknown_supplier():
    flags, found = trk(rows=[row(7, vendor_id="999", invoice_number="INV-1001",
                                 amount="55.00")])
    assert flags == () and found is None  # another supplier, another amount: nothing
    assert check_tracker_duplicates(None, "INV-1001", D("100.00"), None,
                                    [row(7, invoice_number="INV-1001", amount=D("55.00"))],
                                    7) == ((), None)


def test_tracker_same_number_and_amount_under_another_vendor():
    other = row(7, vendor_id="999", invoice_number="inv 1001", amount=D("-100.00"))
    flags, found = trk(rows=[other])
    assert found is None and codes(flags) == ["tracker_same_number_other_vendor"]
    assert sev(flags, "tracker_same_number_other_vendor") == "flag" and "row 7" in flags[0].text
    # a row without any supplier ID counts as another vendor
    flags, _ = trk(rows=[other.model_copy(update={"vendor_id": None})])
    assert codes(flags) == ["tracker_same_number_other_vendor"]
    # supplier unknown: every row is "another vendor"
    flags, found = check_tracker_duplicates(None, "INV-1001", D("100.00"), None, [other], 7)
    assert found is None and codes(flags) == ["tracker_same_number_other_vendor"]
    # another amount: nothing; and the status-making duplicate_tracker is not triggered
    assert trk(rows=[other.model_copy(update={"amount": D("100.01")})])[0] == ()
    assert trk(rows=[other, row(8, invoice_number="INV-1001")])[1] == 8


def test_tracker_probable_number():
    flags, found = trk(number="2026-INV-1001", rows=[row(8, invoice_number="INV-1001")])
    # "INV1001" vs "2026INV1001": the shorter one is the tail of the longer
    assert found is None and codes(flags) == ["duplicate_tracker_probable"]
    assert sev(flags, "duplicate_tracker_probable") == "flag"


def test_tracker_same_amount_dates():
    other = row(9, invoice_number="INV-5555", amount="-100.00")  # absolute amounts compare
    flags, found = trk(rows=[other.model_copy(update={"invoice_date": date(2026, 3, 1)})])
    assert found is None and codes(flags) == ["same_amount_same_date"]
    assert sev(flags, "same_amount_same_date") == "flag"
    flags, _ = trk(rows=[other.model_copy(update={"invoice_date": date(2026, 3, 8)})])
    assert codes(flags) == ["same_amount_near_date"]
    assert sev(flags, "same_amount_near_date") == "note"
    flags, _ = trk(rows=[other.model_copy(update={"invoice_date": date(2026, 3, 9)})])
    assert flags == ()  # 8 days apart
    flags, _ = trk(rows=[other.model_copy(update={"amount": D("100.01"),
                                                  "invoice_date": date(2026, 3, 1)})])
    assert flags == ()


def prior(sha, number="INV-1001", total="100.00", day=date(2026, 3, 1), key="100", **over):
    data = {
        "sha256": sha, "vendor_key": key, "supplier_id": key, "invoice_number": number,
        "abs_total": D(total), "invoice_date": day, "remit_to": None,
        "sender_domains": frozenset(), "repeat_of": None,
    }
    data.update(over)
    return Prior(**data)


def docs(number="INV-1001", amount="100.00", day=date(2026, 3, 1), priors=(), key="100"):
    return check_document_duplicates(key, number, None if amount is None else D(amount), day,
                                     list(priors), 7)


def test_document_repeat():
    flags, root = docs(priors=[prior("a" * 64)])
    assert root == "a" * 64 and codes(flags) == ["duplicate_document"]
    assert sev(flags, "duplicate_document") == "note"
    # a credit memo and an invoice with the same number: absolute totals are compared
    flags, root = docs(amount="-100.00", priors=[prior("a" * 64)])
    assert root == "a" * 64


def test_repeat_chain_points_to_the_first_document():
    a = prior("a" * 64)
    b = prior("b" * 64, repeat_of="a" * 64)
    flags, root = docs(priors=[a, b])
    assert root == "a" * 64
    # when only a repeat is left in the list, it still points at its own first document
    flags, root = docs(priors=[b])
    assert root == "a" * 64 and codes(flags) == ["duplicate_document"]


def test_document_same_number_other_amount():
    flags, root = docs(amount="120.00", priors=[prior("a" * 64)])
    assert root is None and codes(flags) == ["same_number_other_amount"]
    assert sev(flags, "same_number_other_amount") == "stop"
    assert "corrected" in flags[0].text
    flags, root = docs(amount=None, priors=[prior("a" * 64)])
    assert codes(flags) == ["same_number_other_amount"]


def test_document_probable_and_near_amount():
    flags, root = docs(number="2026-INV-1001", priors=[prior("a" * 64)])
    assert root is None and codes(flags) == ["duplicate_document_probable"]
    assert sev(flags, "duplicate_document_probable") == "flag"
    flags, _ = docs(number="INV-7777", priors=[prior("a" * 64)])
    assert codes(flags) == ["same_amount_same_date"]
    flags, _ = docs(number="INV-7777", day=date(2026, 3, 5), priors=[prior("a" * 64)])
    assert codes(flags) == ["same_amount_near_date"]
    flags, _ = docs(number="INV-7777", day=date(2026, 4, 5), priors=[prior("a" * 64)])
    assert flags == ()


def test_document_other_vendor_other_number_is_ignored():
    assert docs(priors=[prior("a" * 64, key="999", number="INV-5")], day=date(2026, 5, 1)) == (
        (), None)
    assert check_document_duplicates(None, "INV-1001", D("1.00"), None, [prior("a" * 64)], 7) == (
        (), None)


def test_document_same_number_and_total_under_another_vendor():
    p = prior("a" * 64, key="999", printed_vendor="V" * 80)
    flags, root = docs(priors=[p])
    assert root is None and codes(flags) == ["same_number_other_vendor"]
    assert sev(flags, "same_number_other_vendor") == "flag"
    assert "V" * 60 in flags[0].text and "V" * 61 not in flags[0].text
    assert ("a" * 12) in flags[0].text
    assert docs(amount="100.01", priors=[p])[0] == ()  # another total: nothing


def test_document_same_number_other_document_type_is_never_a_repeat():
    p = prior("a" * 64, document_type="credit_memo")
    flags, root = check_document_duplicates(
        "100", "INV-1001", D("100.00"), date(2026, 3, 1), [p], 7, "invoice")
    assert root is None and codes(flags) == ["same_number_other_type"]
    assert sev(flags, "same_number_other_type") == "stop"
    # the same type is still a repeat
    flags, root = check_document_duplicates(
        "100", "INV-1001", D("-100.00"), date(2026, 3, 1), [p], 7, "credit_memo")
    assert root == "a" * 64 and codes(flags) == ["duplicate_document"]


def item(**over) -> VendorItem:
    data = {
        "company": "1391", "supplier_id": "100", "document_number": "5500000001",
        "document_type": "RE", "reference": "INV-1001", "posting_date": date(2026, 3, 2),
        "amount": D("-100.00"), "currency": "USD",
    }
    data.update(over)
    return VendorItem(**data)


def test_posted_strong_and_probable_and_none():
    f = check_posted("1391", "100", "INV-1001", D("100.00"), "USD", [item()])
    assert codes(f) == ["posted_in_sap"] and sev(f, "posted_in_sap") == "stop"
    assert "5500000001" in f[0].text and "2026-03-02" in f[0].text
    f = check_posted("1391", "100", "INV-1001", D("99.00"), "USD", [item()])
    assert codes(f) == ["posted_in_sap_probable"] and sev(f, "posted_in_sap_probable") == "flag"
    assert check_posted("1391", "100", "INV-9999", D("1.00"), "USD", [item()]) == ()
    assert check_posted("1391", "100", None, D("100.00"), "USD", [item()]) == ()
    assert check_posted(None, "100", "INV-1001", D("100.00"), "USD", [item()]) == ()
    # a credit memo is below zero in the tracker and above zero in SAP
    f = check_posted("1391", "100", "INV-1001", D("-100.00"), "USD", [item(amount=D("100.00"))])
    assert codes(f) == ["posted_in_sap"]


# --- 8. remit-to and bank wording --------------------------------------------------------------


def test_remit_to():
    assert codes(check_remit_to(None, "100", [])) == ["remit_to_missing"]
    assert sev(check_remit_to(None, "100", []), "remit_to_missing") == "note"
    assert codes(check_remit_to("Box 1", None, [prior("a" * 64, remit_to="Box 1")])) == [
        "remit_to_first"]
    assert codes(check_remit_to("Box 1", "100", [])) == ["remit_to_first"]
    p = [prior("a" * 64, remit_to="Acme Parts, PO Box 1, Québec")]
    assert check_remit_to("ACME PARTS PO BOX 1 QUEBEC", "100", p) == ()
    assert check_remit_to("PO Box 1", "100", p) == ()  # one contains the other
    f = check_remit_to("Other Street 9", "100", p)
    assert codes(f) == ["remit_to_changed"] and sev(f, "remit_to_changed") == "flag"
    assert "INV-1001" in f[0].text and "Other Street" not in f[0].text
    assert "Box 1" not in f[0].text


def test_remit_to_compares_with_the_nearest_earlier_document():
    p = [prior("a" * 64, remit_to="Old Address 1"), prior("b" * 64, number="INV-2",
                                                          remit_to="New Address 2")]
    assert check_remit_to("New Address 2", "100", p) == ()
    assert codes(check_remit_to("Old Address 1", "100", p)) == ["remit_to_changed"]
    # an earlier document without a remit-to is skipped
    p = [prior("a" * 64, remit_to="Old Address 1"), prior("b" * 64, remit_to=None)]
    assert check_remit_to("Old Address 1", "100", p) == ()


def test_bank_wording():
    f = check_bank_wording(["Please note our UPDATED banking details."], RULES.bank)
    assert codes(f) == ["bank_change_wording"] and sev(f, "bank_change_wording") == "flag"
    assert "phone" in f[0].text
    assert codes(check_bank_wording([None, "Remit: New Bank, acct 1"], RULES.bank))
    assert codes(check_bank_wording(["x", None, "our bank details have changed!"], RULES.bank))
    assert check_bank_wording(["normal invoice text", None], RULES.bank) == ()
    assert "acct" not in f[0].text


# --- 9. sender domain --------------------------------------------------------------------------


def test_sender():
    f = check_sender("x.com", True, "100", [])
    assert codes(f) == ["sender_internal"] and sev(f, "sender_internal") == "note"
    assert codes(check_sender("acme.com", False, "100", [])) == ["sender_domain_first"]
    assert codes(check_sender("acme.com", False, None, [prior("a" * 64,
            sender_domains=frozenset({"acme.com"}))])) == ["sender_domain_first"]
    p = [prior("a" * 64, sender_domains=frozenset({"acme.com", "billing.acme.com"}))]
    assert check_sender("ACME.com", False, "100", p) == ()
    f = check_sender("evil.example", False, "100", p)
    assert codes(f) == ["sender_domain_new"] and sev(f, "sender_domain_new") == "flag"
    assert codes(check_sender(None, None, "100", [])) == ["sender_unknown"]


# --- 10. AWS -----------------------------------------------------------------------------------


def aws(names=None, charges=(), account=None, total="100.00", amap=MAP, doc="invoice"):
    if names is None:  # charges alone make it an AWS invoice; give a vendor that is one
        names = ("Amazon Web Services",) if charges else ("Acme",)
    return check_aws(list(names), [(a, D(m)) for a, m in charges], account,
                     None if total is None else D(total), RULES.aws, amap, doc)


def test_not_aws():
    r = aws()
    assert not r.is_aws and r.flags == () and r.pr_po is None


def test_aws_by_name_single_account():
    r = aws(names=("Amazon Web Services, Inc.",), account=A1)
    assert r.is_aws and r.flags == () and r.pr_po == "4500000001" and r.aws is not None
    r = aws(names=("x", "AMAZON WEB SERVICES EMEA"), account="1111-1111-1111")
    assert r.pr_po == "4500000001"


def test_aws_with_charges_joins_pos_in_order():
    r = aws(charges=[(A1, "60.00"), (A2, "40.00")])
    assert r.is_aws and r.pr_po == "4500000001 / 4500000002" and r.flags == ()


def test_aws_unavailable_no_account_unclear():
    r = aws(names=("Amazon Web Services",), account=A1, amap=None)
    assert codes(r.flags) == ["aws_map_unavailable"] and r.flags[0].severity == "stop"
    r = aws(names=("Amazon Web Services",))
    assert codes(r.flags) == ["aws_no_account"] and r.flags[0].severity == "stop"
    r = aws(charges=[(A1, "60.00"), (A2, "40.01")])  # one cent over
    assert codes(r.flags) == ["aws_unclear"] and r.pr_po is None and r.aws is not None
    assert r.aws.state == "unclear" and "add up" in r.flags[0].text
    r = aws(names=("Amazon Web Services",), account="999999999999")
    assert codes(r.flags) == ["aws_unclear"] and r.flags[0].severity == "stop"


def test_aws_account_written_with_its_name():
    r = aws(names=("Amazon Web Services",), account=f"ctio_dev ({A1})")
    assert r.flags == () and r.pr_po == "4500000001"
    r = aws(charges=[(f"dev ({A1})", "60.00"), (f"prod account: {A2}.", "40.00")])
    assert r.flags == () and r.pr_po == "4500000001 / 4500000002"
    # a longer digit run is not 12 digits: unchanged, so refused
    r = aws(names=("Amazon Web Services",), account=f"x ({A1}3)")
    assert codes(r.flags) == ["aws_unclear"]
    # two 12-digit runs: unchanged, refused
    r = aws(names=("Amazon Web Services",), account=f"{A1} and {A2}")
    assert codes(r.flags) == ["aws_unclear"]
    # no digits at all: unchanged, refused
    r = aws(names=("Amazon Web Services",), account="ctio_dev")
    assert codes(r.flags) == ["aws_unclear"]


def test_account_digits():
    assert account_digits("ctio_dev (738232691632)") == "738232691632"
    assert account_digits("738232691632") == "738232691632"
    assert account_digits("1234567890123") == "1234567890123"  # 13 digits
    assert account_digits("123456789012 / 210987654321") == "123456789012 / 210987654321"
    assert account_digits("1111-1111-1111") == "1111-1111-1111"  # lookup handles dashes


def test_aws_two_texts_for_one_account_are_a_duplicate_not_a_sum():
    r = aws(charges=[(f"dev ({A1})", "60.00"), (f"{A1}", "40.00")])
    assert codes(r.flags) == ["aws_unclear"] and r.pr_po is None
    assert "twice" in r.flags[0].text


def test_aws_credit_memo_printed_positive_splits_with_the_amounts_sign():
    r = aws(charges=[(A1, "60.00"), (A2, "40.00")], doc="credit_memo")
    assert r.flags == ()
    assert [p.amount for p in r.aws.per_po] == [D("-60.00"), D("-40.00")]
    assert sum(p.amount for p in r.aws.per_po) == D("-100.00")
    assert [ln.amount for ln in r.aws.per_account] == [D("-60.00"), D("-40.00")]
    r = aws(names=("Amazon Web Services",), account=A1, doc="credit_memo")
    assert [p.amount for p in r.aws.per_po] == [D("-100.00")]


def test_aws_credit_memo_printed_negative_and_invoice_are_as_printed():
    r = aws(charges=[(A1, "-60.00"), (A2, "-40.00")], total="-100.00", doc="credit_memo")
    assert r.flags == ()
    assert [p.amount for p in r.aws.per_po] == [D("-60.00"), D("-40.00")]
    r = aws(charges=[(A1, "60.00"), (A2, "40.00")])
    assert [p.amount for p in r.aws.per_po] == [D("60.00"), D("40.00")]
    # a positive charge that does not add up still fails after the sign is applied
    r = aws(charges=[(A1, "60.00"), (A2, "40.01")], doc="credit_memo")
    assert codes(r.flags) == ["aws_unclear"]


def test_aws_flag_texts_never_quote_an_account_text_that_is_not_12_digits():
    secret = "IBAN GB29 NWBK 6016 1331 9268 19"
    r = aws(names=("Amazon Web Services",), account=secret)
    assert codes(r.flags) == ["aws_unclear"]
    assert secret not in r.flags[0].text and "NWBK" not in r.flags[0].text
    assert "an account whose number is not 12 digits" in r.flags[0].text
    # in a charge list, a zero charge note is cleaned too
    amap = make_map((A1, "4500000001", None))
    r = aws(charges=[(A1, "100.00"), (secret, "0.00")], amap=amap)
    assert "NWBK" not in " ".join(f.text for f in r.flags)
    r = aws(charges=[(A1, "60.00"), (secret, "40.00")], amap=amap)
    assert codes(r.flags) == ["aws_unclear"] and "NWBK" not in r.flags[0].text
    # a valid 12-digit account is still named
    r = aws(charges=[(A1, "60.00"), (A2, "40.00")], amap=amap)
    assert "account " + A2 in r.flags[0].text


def test_account_charges_from_a_vendor_that_is_not_aws_are_flagged():
    r = aws(names=("Acme",), charges=[(A1, "60.00"), (A2, "40.00")])
    assert r.is_aws and r.pr_po == "4500000001 / 4500000002"
    assert codes(r.flags) == ["account_charges_not_aws"]
    assert sev(r.flags, "account_charges_not_aws") == "flag"
    r = aws(names=("x", "Amazon Web Services EMEA"), charges=[(A1, "100.00")])
    assert r.flags == ()
    r = aws(names=("Acme",), charges=[(A1, "100.00")], amap=None)
    assert codes(r.flags) == ["account_charges_not_aws", "aws_map_unavailable"]


def test_aws_notes_become_flags():
    amap = make_map((A1, "4500000001", None))
    r = aws(charges=[(A1, "100.00"), (A2, "0.00")], amap=amap)
    assert r.pr_po == "4500000001"
    assert codes(r.flags) == ["aws_note"] and r.flags[0].severity == "note"


# --- 11. status, 12. confidence ----------------------------------------------------------------


def test_status_precedence():
    assert check_status(5, "a" * 64, ["amount"]) == ("known", ())
    assert check_status(None, "a" * 64, ["amount"]) == ("repeat", ())
    status, flags = check_status(None, None, ["company", "amount"])
    assert status == "hold" and codes(flags) == ["cannot_be_filed"]
    assert flags[0].severity == "stop" and "company, amount" in flags[0].text
    assert check_status(None, None, []) == ("new", ())


def test_confidence_rule():
    note = Flag(code="n", severity="note", text="t")
    flag = Flag(code="f", severity="flag", text="t")
    stop = Flag(code="s", severity="stop", text="t")
    H, M, L = Confidence.HIGH, Confidence.MEDIUM, Confidence.LOW
    assert check_confidence(H, []) is H
    assert check_confidence(H, [note]) is H
    assert check_confidence(H, [flag]) is M
    assert check_confidence(L, [flag]) is L
    assert check_confidence(M, [note, flag]) is M
    assert check_confidence(H, [flag, stop]) is L
    assert check_confidence(H, [stop]) is L


def test_lowest_read_confidence_uses_four_fields():
    a = answer(vendor_name=rd("Acme", conf="medium"), total=rd("1.00", conf="low"))
    assert lowest_read_confidence(a) is Confidence.LOW
    a = answer(vendor_name=rd("Acme", conf="medium"), currency=rd("USD", conf="low"))
    assert lowest_read_confidence(a) is Confidence.MEDIUM  # currency is not one of the four
    assert lowest_read_confidence(answer()) is Confidence.HIGH
