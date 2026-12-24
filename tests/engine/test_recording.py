"""What a person types in SAP, read from the tracker's GL and WBS/Cost Center cells."""

import pytest

from ap.engine.result import _recording, _several


@pytest.mark.parametrize(
    ("cell", "values"),
    [
        (622600, ["622600"]),
        ("622600/622700", ["622600", "622700"]),
        (" 622600 / 622700 / ", ["622600", "622700"]),
        ("622600, 622700", ["622600", "622700"]),
        ("622600\n622700", ["622600", "622700"]),
        ("622600/622600", ["622600", "622600"]),
        ("N/A/622700", ["", "622700"]),  # keeps its place: the second cost center goes with it
        ("622600/n/a/622700", ["622600", "", "622700"]),
        ("622600//622700", ["622600", "", "622700"]),
        ("622,600", ["622,600"]),  # not two GLs
        ("1320-160004-2", ["1320-160004-2"]),
        ("N/A", []),
        ("N/A/N/A", []),
        ("No", []),
        ("", []),
        (None, []),
    ],
)
def test_several_in_one_cell(cell, values):
    assert _several(cell) == values


def row(**cells):
    class Cell:
        pos = ["4599000001"]

    return {"_status": "Ready to Record", "_ours": True, "_cell": Cell, "Currency": "CAD",
            "Amount": 5.0, **cells}  # fmt: skip


def test_what_is_blank_is_said_not_filled_in():
    assert _recording(row(), None).missing == []
    assert _recording(row(Currency=None), None).missing == ["currency"]
    assert _recording(row(Currency=" ", Amount="2,150.00"), None).missing == ["currency", "amount"]


def test_a_pdf_that_is_past_pending():
    class Pdf:
        stage = "awaiting"

    assert _recording(row(), Pdf).filed and not _recording(row(), None).filed
    Pdf.stage = "not_recorded"
    assert not _recording(row(), Pdf).filed
