"""The AWS map reader and the invoice split, on invented accounts and POs."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal as D
from pathlib import Path

import openpyxl
import pytest

from apagent.aws_map import lookup, normalize_account, single_account, split_invoice
from apagent.io.tracker import (
    AwsMapRead,
    AwsMapRow,
    AwsMapUnavailableError,
    TrackerError,
    read_aws_map,
)

A1, A2, A3 = "111111111111", "222222222222", "333333333333"
ZERO_LEAD = "000000000123"


def make_map(*entries: tuple[str, str | None, str | None]) -> AwsMapRead:
    """entries: (account, po, pr)"""
    rows = tuple(
        AwsMapRow(row=i + 3, account=a, item=f"name{i}", po=po, pr=pr)
        for i, (a, po, pr) in enumerate(entries)
    )
    return AwsMapRead(rows=rows, unreadable_rows=(), modified=datetime(2026, 1, 1))


MAP = make_map((A1, "4500000001", None), (A2, "4500000002", None), (A3, "4500000001", None))


def book(path: Path, rows: list[list], *, header=("Item", "Owner", "PO", "Sep-26", "GR", "Sep-26"),
         title_rows=1, sheet="AWS PO Tracker") -> Path:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = sheet
    for i in range(title_rows):
        ws.cell(row=i + 1, column=1, value="Made-up title")
    for c, h in enumerate(header, start=1):
        ws.cell(row=title_rows + 1, column=c, value=h)
    for r, data in enumerate(rows, start=title_rows + 2):
        for c, v in enumerate(data, start=1):
            if v is not None:
                ws.cell(row=r, column=c, value=v)
    wb.save(path)
    return path


# --- reader -----------------------------------------------------------------

def test_reader_shape(tmp_path):
    p = book(tmp_path / "t.xlsx", [
        ["dev_acct (111111111111)", "Pat", 4500000001, 10.5, "Yes", 11.0],
        [None, None, None, None, None, None],
        ["prod (222222222222)", None, "PR 1000000009", 1.0],
        ["empty (333333333333)"],
        ["odd (444444444444)", "Sam", "TBD"],
        ["Total", None, None, 99.0],
    ])
    got = read_aws_map(p)
    assert got.unreadable_rows == ()
    assert [r.account for r in got.rows] == [A1, A2, A3, "444444444444"]
    r1, r2, r3, r4 = got.rows
    assert (r1.item, r1.owner, r1.po, r1.pr) == ("dev_acct", "Pat", "4500000001", None)
    assert (r2.po, r2.pr) == (None, "1000000009")
    assert (r3.po, r3.pr, r3.problems) == (None, None, ())
    assert r4.po is None and r4.problems


def test_reader_header_not_in_row_1_and_extra_columns(tmp_path):
    p = book(tmp_path / "u.xlsx", [["n", 4500000001, "x (111111111111)", "o"]],
             header=("Notes", "PO", "Item", "Owner"), title_rows=3)
    got = read_aws_map(p)
    assert got.rows[0].po == "4500000001" and got.rows[0].owner == "o"


def test_row_without_account_is_reported_total_is_not(tmp_path):
    p = book(tmp_path / "t.xlsx", [["no number here", "Pat", 4500000001], ["Total", None, None]])
    assert read_aws_map(p).unreadable_rows == (3,)


def test_missing_sheet(tmp_path):
    p = book(tmp_path / "t.xlsx", [], sheet="Other")
    with pytest.raises(AwsMapUnavailableError):
        read_aws_map(p)
    assert issubclass(AwsMapUnavailableError, TrackerError)


def test_missing_column(tmp_path):
    p = book(tmp_path / "t.xlsx", [["x (111111111111)"]], header=("Item", "Owner"))
    with pytest.raises(AwsMapUnavailableError):
        read_aws_map(p)


def test_duplicate_po_header(tmp_path):
    p = book(tmp_path / "t.xlsx", [], header=("Item", "PO", "PO"))
    with pytest.raises(AwsMapUnavailableError):
        read_aws_map(p)


# --- account formats --------------------------------------------------------

@pytest.mark.parametrize("raw", [A1, "1111-1111-1111", " 1111 1111 1111 ", "111111111111\n"])
def test_normalize_ok(raw):
    assert normalize_account(raw) == A1


@pytest.mark.parametrize("raw", ["", "12345", "1111111111111", "11111111111a", "123"])
def test_normalize_refuses(raw):
    assert normalize_account(raw) is None


def test_short_number_is_not_padded():
    m = make_map((ZERO_LEAD, "4500000005", None))
    assert lookup("123", m).status == "bad_account"
    assert lookup("0000-0000-0123", m).po == "4500000005"


# --- lookup -----------------------------------------------------------------

def test_lookup_found_with_dashes():
    r = lookup("2222-2222-2222", MAP)
    assert (r.status, r.po, r.account) == ("found", "4500000002", A2)


def test_lookup_not_in_map():
    assert lookup("999999999999", MAP).status == "not_in_map"


def test_lookup_same_po_twice_is_that_po():
    m = make_map((A1, "4500000001", None), (A1, "4500000001", None), (A1, None, None))
    assert lookup(A1, m).po == "4500000001"


def test_lookup_two_pos_is_ambiguous():
    m = make_map((A1, "4500000001", None), (A1, "4500000009", None))
    r = lookup(A1, m)
    assert r.status == "ambiguous" and r.po is None
    assert r.candidates == ("4500000001", "4500000009")


def test_lookup_pr_only_and_blank():
    m = make_map((A1, None, "1000000001"), (A2, None, None))
    assert lookup(A1, m).status == "pr_only"
    assert lookup(A2, m).status == "no_po"


def test_lookup_pr_row_plus_po_row_is_ambiguous():
    m = make_map((A1, None, "1000000001"), (A1, "4500000001", None))
    assert lookup(A1, m).status == "ambiguous"


# --- split ------------------------------------------------------------------

def test_split_ok_shared_po_summed():
    s = split_invoice([(A1, D("100.00")), (A3, D("50.25")), (A2, D("-10.00"))], D("140.25"), MAP)
    assert s.state == "ok" and s.reasons == ()
    by = {p.po: p for p in s.per_po}
    assert by["4500000001"].amount == D("150.25")
    assert by["4500000001"].accounts == (A1, A3)
    assert by["4500000002"].amount == D("-10.00")
    assert [ln.account for ln in s.per_account] == [A1, A3, A2]
    assert A1 in s.agent_notes() and "100.00" in s.agent_notes()


def test_off_by_one_cent_both_ways():
    for total in (D("150.00"), D("150.02")):
        s = split_invoice([(A1, D("100.00")), (A2, D("50.01"))], total, MAP)
        assert s.state == "unclear" and s.per_po == ()
        assert any("add up" in r for r in s.reasons)


def test_unknown_account_nonzero_is_unclear():
    s = split_invoice([(A1, D("10.00")), ("999999999999", D("5.00"))], D("15.00"), MAP)
    assert s.state == "unclear"
    assert any("999999999999" in r and "not in the AWS map" in r for r in s.reasons)
    assert s.per_po == ()


def test_unknown_account_zero_is_ok_with_note():
    s = split_invoice([(A1, D("10.00")), ("999999999999", D("0.00"))], D("10.00"), MAP)
    assert s.state == "ok"
    assert any("999999999999" in n for n in s.notes)
    assert [p.po for p in s.per_po] == ["4500000001"]


def test_ambiguous_zero_is_noted_nonzero_is_unclear():
    m = make_map((A1, "4500000001", None), (A2, "4500000002", None), (A2, "4500000003", None))
    ok = split_invoice([(A1, D("10.00")), (A2, D("0.00"))], D("10.00"), m)
    assert ok.state == "ok" and any(A2 in n for n in ok.notes)
    bad = split_invoice([(A1, D("10.00")), (A2, D("1.00"))], D("11.00"), m)
    assert bad.state == "unclear" and any("more than one possible PO" in r for r in bad.reasons)


def test_malformed_account_is_unclear_even_when_zero():
    s = split_invoice([(A1, D("10.00")), ("12345", D("0.00"))], D("10.00"), MAP)
    assert s.state == "unclear"


def test_same_account_twice():
    s = split_invoice([(A1, D("10.00")), ("1111-1111-1111", D("5.00"))], D("15.00"), MAP)
    assert s.state == "unclear" and any("listed twice" in r for r in s.reasons)


def test_no_charges():
    s = split_invoice([], D("10.00"), MAP)
    assert s.state == "unclear" and s.reasons


def test_negative_total_credit_memo():
    s = split_invoice([(A1, D("-69.87"))], D("-69.87"), MAP)
    assert s.state == "ok" and s.per_po[0].amount == D("-69.87")


def test_charges_cancel_to_zero_total():
    s = split_invoice([(A1, D("5.00")), (A2, D("-5.00"))], D("0.00"), MAP)
    assert s.state == "ok" and len(s.per_po) == 2


def test_pr_only_account_is_unclear():
    m = make_map((A1, None, "1000000001"))
    s = single_account(A1, D("10.00"), m)
    assert s.state == "unclear" and any("PR" in r for r in s.reasons)


def test_single_account_simple():
    s = single_account("2222-2222-2222", D("99.99"), MAP)
    assert s.state == "ok"
    assert [(p.po, p.amount) for p in s.per_po] == [("4500000002", D("99.99"))]


def test_amounts_must_be_whole_cents_decimals():
    with pytest.raises(ValueError):
        split_invoice([(A1, D("10.001"))], D("10.00"), MAP)
    with pytest.raises(TypeError):
        split_invoice([(A1, 10.0)], D("10.00"), MAP)  # type: ignore[list-item]


# --- review fixes -------------------------------------------------------------

@pytest.mark.parametrize("cell", [45, 1000000009, 4.5e9, "4500000", "45000000012", "TBD"])
def test_po_cell_not_in_usual_form_is_a_problem(tmp_path, cell):
    p = book(tmp_path / "t.xlsx", [["x (111111111111)", "o", cell]])
    row = read_aws_map(p).rows[0]
    assert row.po is None and row.problems
    s = single_account(A1, D("10.00"), read_aws_map(p))
    assert s.state == "unclear"


def test_po_float_cell_with_zero_decimal_reads(tmp_path):
    p = book(tmp_path / "t.xlsx", [["x (111111111111)", "o", 4500000002.0]])
    assert read_aws_map(p).rows[0].po == "4500000002"


def test_pr_with_number_still_a_pr(tmp_path):
    p = book(tmp_path / "t.xlsx", [["x (111111111111)", "o", "PR 1000000009"]])
    row = read_aws_map(p).rows[0]
    assert row.pr == "1000000009" and row.po is None and not row.problems


def test_second_row_unreadable_makes_account_ambiguous(tmp_path):
    p = book(tmp_path / "t.xlsx", [
        ["x (111111111111)", "o", 4500000001],
        ["y (111111111111)", "o", "4500000001 / 4500000002"],
    ])
    m = read_aws_map(p)
    assert lookup(A1, m).status == "ambiguous"
    assert single_account(A1, D("10.00"), m).state == "unclear"


def test_second_row_with_pr_makes_account_ambiguous():
    m = make_map((A1, "4500000001", None), (A1, None, "1000000001"))
    assert lookup(A1, m).status == "ambiguous"


def test_second_row_blank_or_same_po_adds_nothing():
    m = make_map((A1, "4500000001", None), (A1, None, None), (A1, "4500000001", None))
    assert lookup(A1, m).po == "4500000001"


def test_item_with_two_account_numbers_is_unreadable(tmp_path):
    p = book(tmp_path / "t.xlsx", [["x (111111111111) (222222222222)", "o", 4500000001]])
    m = read_aws_map(p)
    assert m.rows == () and m.unreadable_rows == (3,)


@pytest.mark.parametrize("raw", ["１１１１１１１１１１１１", "١١١١١١١١١١١١", "11111111111²"])
def test_unicode_digits_are_a_bad_account(raw):
    assert normalize_account(raw) is None
    assert lookup(raw, MAP).status == "bad_account"


def test_zero_charge_on_found_account_is_not_in_per_po():
    s = split_invoice([(A1, D("10.00")), (A2, D("0.00"))], D("10.00"), MAP)
    assert s.state == "ok"
    assert [p.po for p in s.per_po] == ["4500000001"]
    assert [ln.account for ln in s.per_account] == [A1, A2]
