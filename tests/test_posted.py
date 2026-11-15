"""The "already posted" check. Made-up vendors, numbers and amounts."""

from datetime import date
from decimal import Decimal as D

import pytest

from apagent.posted import find_posted, numbers_in_text
from apagent.vendor_items import VendorItem

_n = [5500000000]


def item(reference="INV-1001", amount="-500.00", text="Acme Inv. INV-1001", **over):
    _n[0] += 1
    base = {
        "company": "1391", "supplier_id": "100200", "document_number": str(_n[0]),
        "document_type": "RE", "reference": reference, "text": text,
        "document_date": date(2026, 10, 1), "posting_date": date(2026, 10, 5),
        "clearing_date": None, "amount": D(amount), "currency": "USD",
    }
    return VendorItem.model_validate(base | over)


def find(items, number="INV-1001", amount="500.00", company="1391", supplier="100200",
         currency="USD"):
    return find_posted(company, supplier, number, None if amount is None else D(amount),
                       currency, items)


# --- the strong case ---------------------------------------------------------


def test_same_number_same_amount_is_posted():
    got = find([item()])
    assert [f.strength for f in got] == ["posted"]
    f = got[0]
    assert f.document_type == "RE"
    assert f.posting_date == date(2026, 10, 5)
    assert f.clearing_date is None
    assert (f.amount, f.currency, f.reference) == (D("-500.00"), "USD", "INV-1001")
    assert f.reason


def test_number_written_differently_still_same():
    assert find([item(reference="inv 1001")])[0].strength == "posted"
    assert find([item(reference="INV-1001 ")])[0].strength == "posted"


def test_leading_zeros_in_the_number():
    got = find([item(reference="0001001", text="")], number="1001")
    assert [f.strength for f in got] == ["posted"]


def test_clearing_date_is_passed_on():
    f = find([item(clearing_date=date(2026, 11, 10))])[0]
    assert f.clearing_date == date(2026, 11, 10)


def test_to_the_cent():
    assert find([item()], amount="500.00")[0].strength == "posted"
    assert find([item()], amount="500.01")[0].strength == "probable"  # a cent off


# --- weak cases ----------------------------------------------------------------


def test_same_number_other_amount_is_probable():
    got = find([item()], amount="600.00")
    assert [f.strength for f in got] == ["probable"]
    assert "amount" in got[0].reason


def test_probable_number_same_amount_is_probable():
    got = find([item(reference="142844-555726", text="")], number="INV-2025-142844-555726")
    assert [f.strength for f in got] == ["probable"]


def test_probable_number_other_amount_is_nothing():
    assert find([item(reference="142844-555726", text="")], number="INV-2025-142844-555726",
                amount="1.00") == ()


def test_no_match_says_nothing():
    assert find([item(reference="OTHER-77", text="Acme Inv. OTHER-77")]) == ()
    assert find([]) == ()


def test_short_tail_is_not_probable():
    assert find([item(reference="12345", text="")], number="AB-12345") == ()


# --- sign: invoices are below zero in SAP, credit memos above ---------------------


def test_invoice_in_sap_is_negative_and_the_tracker_positive():
    assert find([item(amount="-500.00")], amount="500.00")[0].strength == "posted"
    # an item with the amount's own sign is not the same posting
    got = find([item(amount="500.00")], amount="500.00")
    assert [f.strength for f in got] == ["probable"]


def test_credit_memo_sign():
    credit = item(reference="CM-9", text="Acme Inv. CM-9", amount="120.00")
    assert find([credit], number="CM-9", amount="-120.00")[0].strength == "posted"
    assert find([credit], number="CM-9", amount="120.00")[0].strength == "probable"


# --- who is looked at --------------------------------------------------------------


def test_other_company_or_supplier_gives_nothing():
    assert find([item()], company="1320") == ()
    assert find([item()], supplier="999999") == ()
    assert find([item(company="1320")]) == ()


def test_supplier_leading_zeros_do_not_matter():
    assert find([item(supplier_id="0000100200")])[0].strength == "posted"
    assert find([item()], supplier="0100200")[0].strength == "posted"


@pytest.mark.parametrize("supplier", ["", "  ", None])
def test_blank_supplier_gives_nothing(supplier):
    assert find([item(supplier_id="")], supplier=supplier) == ()
    assert find([item()], supplier=supplier) == ()


@pytest.mark.parametrize("number", ["", "  ", "--", None])
def test_blank_invoice_number_gives_nothing(number):
    assert find([item(reference="", text="")], number=number) == ()
    assert find([item()], number=number) == ()


def test_currency():
    assert find([item(currency="CAD")], currency="USD")[0].strength == "probable"
    assert find([item(currency="CAD")], currency="CAD")[0].strength == "posted"
    assert find([item(currency=None)], currency="USD")[0].strength == "posted"
    assert find([item()], currency=None)[0].strength == "posted"


def test_unknown_amount_is_at_most_probable():
    assert [f.strength for f in find([item()], amount=None)] == ["probable"]
    assert find([item(reference="142844-555726", text="")], number="INV-2025-142844-555726",
                amount=None) == ()


# --- the number in the Text column -----------------------------------------------------


def test_numbers_in_text():
    assert "INV-1001" in numbers_in_text("Acme Ltd Inv. INV-1001")
    assert "1001" in numbers_in_text("Acme Ltd Inv. 1001, March")
    assert numbers_in_text("Atlanta trip") == ()
    assert numbers_in_text("") == ()


def test_number_found_in_text_when_reference_is_blank_is_posted():
    got = find([item(reference="", text="Acme Inv. INV-1001")])
    assert [f.strength for f in got] == ["posted"]


def test_text_hit_next_to_a_full_different_reference_is_only_probable():
    got = find([item(reference="Expensya11/03/26", text="Acme Inv. INV-1001")])
    assert [f.strength for f in got] == ["probable"]
    got = find([item(reference="OTHER-77", text="Acme Inv. INV-1001")])
    assert [f.strength for f in got] == ["probable"]


def test_text_match_is_a_token_not_a_substring():
    # 1001 sits inside a longer number: not the same invoice
    assert find([item(reference="", text="Acme Inv. 21001")], number="1001") == ()
    assert find([item(reference="", text="Acme Inv. 10015")], number="1001") == ()
    assert find([item(reference="", text="Acme 1001-B")], number="1001") == ()


def test_text_with_a_separate_number_among_words():
    got = find([item(reference="", text="Acme Inv. INV-1001 March services")])
    assert [f.strength for f in got] == ["posted"]


# --- SAP cuts the Reference at 16 characters ---------------------------------------------

CUT = "VCG-EMV-2025-100"  # exactly 16 characters, as SAP would keep it
FULL_A, FULL_B = "VCG-EMV-2025-1008", "VCG-EMV-2025-1009"


def test_cut_reference_with_full_number_in_text_is_posted():
    it = item(reference=CUT, text=f"Verity Inv. {FULL_A}", amount="-3750.00")
    got = find([it], number=FULL_A, amount="3750.00")
    assert [f.strength for f in got] == ["posted"]


def test_cut_reference_nothing_in_text_is_only_probable():
    it = item(reference=CUT, text="Verity", amount="-3750.00")
    got = find([it], number=FULL_A, amount="3750.00")
    assert [f.strength for f in got] == ["probable"]
    assert "16" in got[0].reason


def test_two_postings_sharing_one_cut_reference_are_two_candidates():
    a = item(reference=CUT, text="Verity", amount="-3750.00")
    b = item(reference=CUT, text="Verity", amount="-3750.00")
    for number in (FULL_A, FULL_B):
        got = find([a, b], number=number, amount="3750.00")
        assert [f.strength for f in got] == ["probable", "probable"]
        assert {f.document_number for f in got} == {a.document_number, b.document_number}


def test_two_cut_postings_with_their_full_numbers_in_text():
    a = item(reference=CUT, text=f"Verity Inv. {FULL_A}", amount="-3750.00")
    b = item(reference=CUT, text=f"Verity Inv. {FULL_B}", amount="-3750.00")
    got = find([a, b], number=FULL_A, amount="3750.00")
    # a is certain; b's text names another invoice, so it is not flagged at all
    assert [f.document_number for f in got] == [a.document_number]
    assert got[0].strength == "posted"
    got = find([a, b], number=FULL_B, amount="3750.00")
    assert [f.document_number for f in got] == [b.document_number]


def test_cut_reference_other_amount_is_nothing():
    it = item(reference=CUT, text="Verity", amount="-3750.00")
    assert find([it], number=FULL_A, amount="1.00") == ()


def test_cut_reference_equal_to_the_number_but_text_holds_a_longer_one():
    it = item(reference=CUT, text=f"Verity Inv. {FULL_A}", amount="-3750.00")
    got = find([it], number=CUT, amount="3750.00")
    assert [f.strength for f in got] == ["probable"]


def test_sixteen_characters_equal_to_the_number_needs_the_text_to_confirm():
    ref = "ABCD-1234-EFGH-1"  # 16 characters, and the invoice number is just that
    assert len(ref) == 16
    confirmed = find([item(reference=ref, text=f"Acme Inv. {ref}")], number=ref)
    assert [f.strength for f in confirmed] == ["posted"]
    for text in ("Acme", "", "Acme Inv. OTHER-9"):
        got = find([item(reference=ref, text=text)], number=ref)
        assert [f.strength for f in got] == ["probable"], text
    longer = find([item(reference=ref, text=f"Acme Inv. {ref}7")], number=ref)
    assert [f.strength for f in longer] == ["probable"]


def test_cut_is_measured_before_trimming_spaces():
    # SAP cut "VCG-EMV-2025-100 8" after 16 characters, on a space: 15 are left
    cut = item(reference="VCG-EMV-2025-10", reference_length=16, text="Verity", amount="-3750.00")
    got = find([cut], number="VCG-EMV-2025-1008", amount="3750.00")
    assert [f.strength for f in got] == ["probable"]
    confirmed = item(reference="VCG-EMV-2025-10", reference_length=16,
                     text="Verity Inv. VCG-EMV-2025-1008", amount="-3750.00")
    assert find([confirmed], number="VCG-EMV-2025-1008", amount="3750.00")[0].strength == "posted"
    # without the length it is a plain 15-character reference: no cut rule, no match
    plain = item(reference="VCG-EMV-2025-10", text="Verity", amount="-3750.00")
    assert find([plain], number="VCG-EMV-2025-1008", amount="3750.00") == ()


# --- a reversed invoice -------------------------------------------------------------------


def test_reversed_invoice_is_only_probable():
    original = item(reference="1001", text="", amount="-100.00")
    reversal = item(reference="1001", text="", amount="100.00")
    got = find([original, reversal], number="1001", amount="100.00")
    assert [f.strength for f in got] == ["probable", "probable"]
    assert all("reversed" in f.reason for f in got)
    assert find([original], number="1001", amount="100.00")[0].strength == "posted"


def test_reversal_must_be_the_exact_opposite_amount_and_the_same_number():
    original = item(reference="1001", text="", amount="-100.00")
    other_amount = item(reference="1001", text="", amount="40.00")
    other_number = item(reference="1002", text="", amount="100.00")
    got = find([original, other_amount, other_number], number="1001", amount="100.00")
    assert got[0].strength == "posted" and "reversed" not in got[0].reason
    other_supplier = item(reference="1001", text="", amount="100.00", supplier_id="999")
    assert find([original, other_supplier], number="1001", amount="100.00")[0].strength == "posted"


# --- text hits that are too generous --------------------------------------------------------


@pytest.mark.parametrize(
    ("number", "amount", "reference", "text"),
    [
        ("1001", "100.00", "1002", "Acme Inv. 1002 (replaces 1001)"),
        ("10-2025", "100.00", "A77", "Acme rent 10/2025 Inv. A77"),
        ("12", "100.00", "", "Service 12 months Inv. A77"),
        ("12", "100.00", "A77", "Service 12 months Inv. A77"),
        ("2025", "100.00", "", "Acme Oct 2025"),
        ("2025", "100.00", "A77", "Acme Oct 2025"),
        ("4500123456", "100.00", "", "Inv. A77 PO 4500123456"),
        ("4500123456", "100.00", "A77", "Inv. A77 PO 4500123456"),
        ("750.00", "750.00", "", "A77 3,750.00"),
        ("750.00", "750.00", "A77", "A77 3,750.00"),
        ("375000", "100.00", "", "Acme Inv. A77 3,750.00"),
    ],
)
def test_loose_text_matches_are_never_posted(number, amount, reference, text):
    got = find([item(reference=reference, text=text, amount=f"-{amount}")], number=number,
               amount=amount)
    assert all(f.strength == "probable" for f in got)


def test_an_amount_is_not_split_at_its_comma():
    assert numbers_in_text("Acme 3,750.00") == ()
    assert numbers_in_text("A77 3,750.00") == ("A77",)
    assert numbers_in_text("Acme Inv. 3,750.00") != ()  # after Inv. it is taken as written
    assert find([item(reference="", text="Acme 3,750.00", amount="-750.00")],
                number="750", amount="750.00") == ()


def test_prefix_is_treated_the_same_in_reference_and_text():
    # no prefix is stripped on one side only: INV-1001 is not 1001, in either place
    assert find([item(reference="1001", text="")], number="INV-1001") == ()
    assert find([item(reference="", text="Acme Inv. 1001")], number="INV-1001") == ()
    assert find([item(reference="INV-1001", text="")], number="1001") == ()
    assert find([item(reference="", text="Acme Inv. INV-1001")], number="1001") == ()


# --- zero amounts ---------------------------------------------------------------------------


def test_zero_amount_on_both_sides_is_at_most_probable():
    got = find([item(amount="0.00")], amount="0.00")
    assert [f.strength for f in got] == ["probable"]
    assert "zero" in got[0].reason


def test_reference_shorter_than_16_is_never_taken_as_cut():
    it = item(reference="VCG-EMV-2025-10", text="Verity", amount="-3750.00")  # 15 characters
    assert find([it], number=FULL_A, amount="3750.00") == ()


def test_cut_reference_unrelated_number_is_nothing():
    it = item(reference=CUT, text="Verity", amount="-3750.00")
    assert find([it], number="XYZ-EMV-2025-1008", amount="3750.00") == ()


# --- order ----------------------------------------------------------------------------------


def test_strongest_first():
    weak = item(reference="INV-1001", amount="-600.00")
    strong = item(reference="INV-1001", amount="-500.00")
    other = item(reference="142844-555726", text="", amount="-500.00")
    got = find([weak, other, strong], number="INV-1001")
    assert [f.strength for f in got] == ["posted", "probable"]
    assert got[0].document_number == strong.document_number
