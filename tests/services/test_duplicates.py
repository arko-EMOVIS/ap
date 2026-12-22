"""The same invoice entered twice in the tracker."""

from __future__ import annotations

from datetime import date

import pytest

from ap.duplicates import find_duplicates, not_dismissed, plain_number
from ap.model import Mark

from .conftest import NOW
from .test_excel import invoice


def rows(*made):
    """(number, amount, more) each, in tracker order."""
    out = []
    for n, (number, amount, *more) in enumerate(made, start=3):
        extra = more[0] if more else {}
        i = invoice(number)
        own = {"id": f"{number}|x|{n}", "row": n, "amount": amount}
        out.append(i.model_copy(update={**own, **extra}))
    return out


PAID = {"payment_date": date(2026, 12, 1), "stage": "paid"}


def test_the_same_number_however_it_is_written():
    found = find_duplicates(rows(("INV-0077", 10), ("88", 5), ("inv 0077", 10), ("0088", 5)))
    assert [d.invoice_ids for d in found] == [
        ["INV-0077|x|3", "inv 0077|x|5"], ["88|x|4", "0088|x|6"],
    ]  # fmt: skip
    d = found[0]
    assert d.open and d.same_amount and not d.paid_twice and d.vendor == "Halden Fiber"
    assert d.detail == (
        "Rows 3 and 5 have the same vendor and invoice number (written INV-0077 and inv 0077) and "
        "the same amount, $10.00; check before paying both."
    )


def test_another_vendor_is_another_invoice():
    a, b = rows(("77", 10), ("77", 10, {"vendor_id": "900009"}))
    assert find_duplicates([a, b]) == []
    # without an ID, the name counts
    blank = {"vendor_id": ""}
    one = rows(("77", 10, blank), ("77", 10, {**blank, "vendor": " halden  FIBER"}))
    assert len(find_duplicates(one)) == 1
    two = rows(("77", 10, blank), ("77", 10, {**blank, "vendor": "Tessera Print"}))
    assert find_duplicates(two) == []
    # one row without its ID is the same vendor by name
    one = rows(("77", 10), ("77", 10, blank))
    assert len(find_duplicates(one)) == 1


@pytest.mark.parametrize(
    "number", ["", "N/A", "n/a", "-", "0", "TBD", "Expense", "RENT-01-2020", "Internet 12/2026",
               "ELEC-3", "Expenses 12-2026", "UTIL-1", "water-9", "INS-2026",
               "LEASE-01-2020", "Lease"],
)  # fmt: skip
def test_no_number_of_its_own(number):
    assert find_duplicates(rows((number, 10), (number, 10))) == []


def test_numbers_that_only_look_generic():
    assert plain_number("PARENT-7") == "parent7" and plain_number("TRENT8") == "trent8"


def test_a_credit_memo_is_no_duplicate():
    assert find_duplicates(rows(("77", 10), ("77", -10))) == []
    (d,) = find_duplicates(rows(("77", 10), ("77", -10), ("77", 10)))
    assert d.invoice_ids == ["77|x|3", "77|x|5"]
    (d,) = find_duplicates(rows(("77", -10), ("77", -10)))
    assert "$(10.00)" in d.detail


def test_different_amounts_and_payments_are_said():
    (d,) = find_duplicates(rows(("77", 10, PAID), ("77", 12)))
    assert not d.same_amount and d.open and not d.paid_twice
    assert "different amounts, $10.00 and $12.00" in d.detail and "one is paid" in d.detail
    (d,) = find_duplicates(rows(("77", 10, PAID), ("77", 10, PAID)))
    assert d.paid_twice and not d.open and "Check SAP for one payment or two" in d.detail
    (d,) = find_duplicates(rows(("77", 10, PAID), ("77", 10, PAID), ("77", 10)))
    assert d.paid_twice and d.open and "2 of them have a payment date" in d.detail


def test_open_ones_first():
    found = find_duplicates(rows(("1", 1, PAID), ("1", 1, PAID), ("2", 1), ("2", 1)))
    assert [d.number for d in found] == ["2", "1"]


def test_not_a_duplicate_until_another_row_comes():
    two, three = rows(("77", 1), ("77", 1)), rows(("77", 1), ("77", 1), ("77", 1))
    (d,) = find_duplicates(two)
    assert d.key == "77|900001|DUP|2"
    assert find_duplicates(two[::-1])[0].key == d.key
    marks = {d.key: Mark(status="wrong", at=NOW)}
    assert not_dismissed([d], marks) == []
    assert not_dismissed([d], {d.key: Mark(status="done", at=NOW)}) == [d]
    assert len(not_dismissed(find_duplicates(three), marks)) == 1
