"""How the PR/PO cell is read and written."""

import pytest

from ap.engine.notation import add_to_cell, norm_cell, one_digit_away, parse_prpo, update_key


@pytest.mark.parametrize(
    ("cell", "pos", "prs"),
    [
        ("4500111222", ["4500111222"], []),
        ("4500111222-PA", ["4500111222"], []),
        ("4500111222/4500111333", ["4500111222", "4500111333"], []),
        ("4500111222, 4500111333", ["4500111222", "4500111333"], []),
        ("PR 2000111222", [], ["2000111222"]),
        (4500111222.0, ["4500111222"], []),
        ("No", [], []),
        (None, [], []),
        ("N/A", [], []),
    ],
)
def test_numbers_in_the_cell(cell, pos, prs):
    c = parse_prpo(cell)
    assert (c.pos, c.prs) == (pos, prs)


def test_approval_and_rest_are_seen():
    assert parse_prpo("4500111222-PA").pa
    assert parse_prpo("4500111222/ ").needs_more


def test_a_number_goes_after_the_open_slash():
    assert add_to_cell("4500111222/ ", "4500111333") == "4500111222/4500111333"
    assert add_to_cell("No", "PR 2000111222") == "PR 2000111222"


def test_same_answer_in_another_form():
    assert norm_cell("4500111222, 4500111333") == norm_cell("4500111222/4500111333")
    assert norm_cell(" yes ") == norm_cell("Yes")


def test_key_is_the_workbooks():
    assert update_key("INV-7", "500101", "GR", "Yes") == "INV-7|500101|GR|YES"


def test_one_digit_away():
    assert one_digit_away("450011122", "4500111222")  # one left out
    assert one_digit_away("4500111232", "4500111222")  # one wrong
    assert not one_digit_away("4500111999", "4500111222")
