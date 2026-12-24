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


def line(n, gl="622600", wbs="", cost_center=""):
    return {"line": n, "gl": gl, "wbs": wbs, "cost_center": cost_center}


def test_the_coding_of_its_po():
    po = {"4599000001": {"lines": [
        line(10, cost_center="E320099001"), line(20, wbs="1320-160004-1"),
        line(30, cost_center="E320099001"), line(40, gl=""),
    ]}}  # fmt: skip
    got = _recording(row(**{"GL": 622600, "WBS/Cost Center": "1320-160004-2/E320099001"}), None, po)
    assert [(c.po, c.lines, c.gl, c.wbs, c.cost_center) for c in got.coding] == [
        ("4599000001", [10, 30], "622600", "", "E320099001"),
        ("4599000001", [20], "622600", "1320-160004-1", ""),
    ]
    assert got.differs == ["WBS 1320-160004-2"]
    assert _recording(row(GL="622700"), None, po).differs == ["GL 622700"]


def test_a_po_that_is_not_listed_says_nothing_is_different():
    got = _recording(row(GL="622700"), None, {})
    assert (got.unlisted, got.coding, got.differs) == (["4599000001"], [], [])


def test_gst_and_qst_only_for_cad_of_1320():
    gls = {"GST": "44990001"}
    tax = {"GST": 5.0, "QST": 9.98, "Tax": 1.0}

    def parts(**cells):
        got = _recording(row(**{"_cc": 1320, **tax, **cells}), None, None, gls)
        return [(t.kind, t.gl, t.amount) for t in got.tax_parts]

    assert parts() == [("GST", "44990001", 5.0), ("QST", "", 9.98)]
    assert parts(QST=None) == [("GST", "44990001", 5.0)]
    assert parts(_cc=1391) == parts(Currency="USD") == parts(GST=None, QST=0) == []
    assert _recording(row(_cc=1320, GL="44990001"), None, {"4599000001": {"lines": [line(10)]}},
                      gls).differs == []  # fmt: skip


def test_the_same_code_written_another_way_is_not_different():
    lines = [line(10, "0000622600", "1320-160004-1"), line(10, "0000622600", "1320-160004-1")]
    po = {"4599000001": {"lines": lines}}
    got = _recording(
        row(GL="622600.0", **{"WBS/Cost Center": "1320-160004-1 (new site)"}), None, po
    )
    assert got.differs == [] and [c.lines for c in got.coding] == [[10]]


def test_a_gl_typed_as_a_number_keeps_the_setup():
    from ap.model import Setup

    assert Setup.model_validate({"tax_gl": {"GST": 44990001}}).tax_gl == {"GST": "44990001"}
