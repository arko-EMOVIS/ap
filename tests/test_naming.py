"""File names must equal the tracker's File Name formula (STATUS: Tracker profile)."""

from datetime import date
from decimal import Decimal as D

import pytest

from apagent.naming import (
    MISSING_INFORMATION,
    MissingInformationError,
    UnsafeNameError,
    excel_amount_text,
    excel_date_text,
    pdf_file_name,
    safe_name,
    tracker_file_name,
)
from apagent.rules import load_naming

RULES = load_naming()


def name(vendor="Northwind Supplies", inv="INV-1001", d=date(2026, 8, 3), cur="USD", amt="1234.5"):
    return tracker_file_name(vendor, inv, d, cur, D(amt), RULES)


def test_standard_name():
    assert name() == "Northwind Supplies Inv. INV-1001 8-3-2026 $1,234.50"


def test_date_has_no_leading_zeros():
    assert excel_date_text(date(2026, 1, 5)) == "1-5-2026"
    assert excel_date_text(date(2026, 11, 14)) == "11-14-2026"


@pytest.mark.parametrize(
    ("currency", "prefix"),
    [("USD", "$"), ("CAD", "CAD$"), ("EUR", "€"), ("GBP", "£"), ("cad", "CAD$"),
     ("", "$"), (None, "$"), ("MXN", "$")],
)
def test_currency_prefix(currency, prefix):
    assert name(cur=currency).endswith(f" {prefix}1,234.50")


@pytest.mark.parametrize(
    ("amount", "text"),
    [
        ("13428", "13,428.00"),
        ("0", "0.00"),
        ("0.5", "0.50"),
        ("999.995", "1,000.00"),  # Excel rounds half away from zero
        ("2.675", "2.68"),
        ("1234567.891", "1,234,567.89"),
        ("-125", "(125.00)"),  # credit memo
        ("-1234.565", "(1,234.57)"),
    ],
)
def test_amount_text_matches_excel_format(amount, text):
    assert excel_amount_text(D(amount)) == text


def test_credit_memo_name():
    assert name(cur="CAD", amt="-125") == "Northwind Supplies Inv. INV-1001 8-3-2026 CAD$(125.00)"


def test_vendor_and_invoice_number_are_used_as_typed():
    got = name(vendor="A & B  Co, Inc.", inv=" 77 ")
    assert got == "A & B  Co, Inc. Inv.  77  8-3-2026 $1,234.50"
    assert name(inv=5674) == "Northwind Supplies Inv. 5674 8-3-2026 $1,234.50"


@pytest.mark.parametrize("field", ["vendor", "inv", "d", "amt"])
def test_blank_field_gives_missing_information(field):
    kwargs = {"vendor": "V", "inv": "1", "d": date(2026, 1, 1), "amt": D("1")}
    for blank in (None, "") if field in ("vendor", "inv") else (None,):
        args = kwargs | {field: blank}
        got = tracker_file_name(args["vendor"], args["inv"], args["d"], "USD", args["amt"], RULES)
        assert got == MISSING_INFORMATION
        with pytest.raises(MissingInformationError):
            pdf_file_name(args["vendor"], args["inv"], args["d"], "USD", args["amt"], RULES)


def test_forbidden_characters_become_hyphens():
    assert safe_name('a\\b/c:d*e?f"g<h>i|j', RULES) == "a-b-c-d-e-f-g-h-i-j"
    got = pdf_file_name("Tenable/Cleverbridge", "A/77:1", date(2026, 9, 30), "EUR", D("99"), RULES)
    assert got == "Tenable-Cleverbridge Inv. A-77-1 9-30-2026 €99.00.pdf"


def test_batch_file_characters_are_left_alone():
    # Legal in Windows names; the Moves batch file has to cope with them (M4).
    assert safe_name("AT&T (ACC), 100% 'x' ^!", RULES) == "AT&T (ACC), 100% 'x' ^!"


@pytest.mark.parametrize("bad", ["two\nlines", "tab\there", "nul\x00"])
def test_control_characters_are_refused_not_guessed(bad):
    with pytest.raises(UnsafeNameError):
        safe_name(bad, RULES)


def test_float_amount_is_refused():
    with pytest.raises(TypeError):
        tracker_file_name("V", "1", date(2026, 1, 1), "USD", 12.5, RULES)
