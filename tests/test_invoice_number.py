"""The normalised invoice number and how two numbers compare. Made-up numbers."""

import pytest

from apagent.invoice_number import compare, normalise


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("INV-2025-142844-555726", "INV2025142844555726"),
        ("inv 2025/142844.555726", "INV2025142844555726"),
        ("  ab-12  ", "AB12"),
        ("000123", "123"),
        ("0012-34", "1234"),
        ("INV-0012", "INV0012"),  # zeros only at the very start of the whole string
        ("-00-7", "7"),  # punctuation first, then zeros
        ("0", "0"),  # an all-zero number is kept as a single zero
        ("000", "0"),
        ("", ""),
        ("   ", ""),
        ("--/..", ""),
    ],
)
def test_normalise(text, expected):
    assert normalise(text) == expected


def test_compare_same_after_normalising():
    assert compare("INV-1234", "inv 1234") == "same"
    assert compare("00123", "123") == "same"
    assert compare("FAC/2024/00138", "FAC-2024-00138") == "same"


def test_compare_tail_is_probable():
    assert compare("INV-2025-142844-555726", "142844-555726") == "probable"
    assert compare("142844-555726", "INV-2025-142844-555726") == "probable"


def test_tail_needs_six_characters():
    assert compare("AB-123456", "123456") == "probable"  # six: enough
    assert compare("AB-12345", "12345") == "different"  # five: too short
    assert compare("XYZ12345", "12345") == "different"


def test_only_the_tail_counts_not_the_head_or_middle():
    assert compare("123456-AB", "123456") == "different"
    assert compare("AA123456BB", "123456") == "different"


def test_different():
    assert compare("INV-1001", "INV-1002") == "different"


def test_empty_never_matches():
    assert compare("", "") == "different"
    assert compare("", "123456") == "different"
    assert compare("--", "--") == "different"
    assert compare("123456", "") == "different"
