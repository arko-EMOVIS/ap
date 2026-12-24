"""The app's engine gives the intended answer for each case in the made-up world."""

from __future__ import annotations

import json

import pytest

from ap.model import EngineInput, Mark, Setup

from .conftest import TODAY

engine = pytest.importorskip("ap.engine")
if not hasattr(engine, "review"):
    pytest.skip("the engine is not in this checkout yet", allow_module_level=True)


def _norm(value) -> str:
    return str(value or "").replace(" ", "").replace(",", "/").upper()


@pytest.fixture(scope="module")
def review(world_home):
    data = world_home / "AP Matching Data"
    results = json.loads((data / "ap-results.json").read_text(encoding="utf-8"))
    marks = json.loads((data / "ap-marks.json").read_text(encoding="utf-8"))["marks"]
    return engine.review(EngineInput(
        tracker=str(world_home / f"{TODAY.year} Accounts Payable.xlsx"),
        exports=str(world_home / "SAP Exports"),
        today=TODAY,
        state=results["state"],
        claude_suggestions=results["suggestions"],
        setup=Setup.model_validate_json((data / "ap-setup.json").read_text(encoding="utf-8")),
        marks={k: Mark.model_validate(v) for k, v in marks.items()},
    ))


def test_changes_match_the_cases(review, world):
    by_row = {i.row: i.id for i in review.invoices}
    for case in world.cases:
        row = case["row"]
        if row is None or case["expect_gr"] is None:
            continue
        mine = [c for c in review.changes if c.invoice_id == by_row[row.row]]
        for field, now, want in (("PR/PO", row.prpo, case["expect_prpo"]),
                                 ("GR", row.gr, case["expect_gr"])):
            got = [c.to for c in mine if c.field == field]
            if _norm(now) == _norm(want):
                continue
            held = [k for k in review.held if k.startswith(f"{row.number}|") and f"|{field}|" in k]
            if case["id"] == "held_suggestion":
                assert held and not got, case["id"]
            else:
                assert _norm(want) in map(_norm, got), (case["id"], field, got, held)


def test_done_marks_are_checked(review, world):
    checked = {c.key: c.ok for c in review.checked if c.kind == "change"}
    assert sorted(checked.values()) == [False, True]


def test_shared_invoices(review):
    shared = {s.invoice_id.split("|")[0]: s for s in review.shared}
    assert len(shared["5990001234"].shares) == 5
    assert len(shared["BC-2211"].shares) == 3


def test_what_is_typed_in_sap_comes_from_the_tracker(review):
    ready = {i.number: i for i in review.invoices if i.record and i.record.ready}
    assert all(i.record is None for i in review.invoices if i.stage in ("to_pay", "paid", "na"))
    trip, french = ready["CT-60411"], ready["FT-2208"]
    # one that is not ready has it too, for when a person records it anyway
    waits = [i for i in review.invoices if i.stage == "waiting_gr"]
    assert waits and all(i.record and not i.record.ready for i in waits)
    assert trip.record.model_dump() == {
        "ready": True,
        "pos": [], "gl": ["625100"], "cost": ["13910100"], "taxes": [],
        "missing": [], "filed": False,
        "tax_parts": [], "coding": [], "unlisted": [],
    }  # fmt: skip
    assert [(t.kind, t.gl, t.amount) for t in french.record.tax_parts] == [
        ("GST", "44990001", 50.00), ("QST", "44990002", 99.75),
    ]  # fmt: skip
    assert all(i.record.coding or i.record.unlisted for i in ready.values() if i.record.pos)
    assert french.record.gl == ["622600", "622700"]
    assert french.record.taxes == [("GST", 50.00), ("QST", 99.75)]
    assert french.record.cost == ["13200300", "1320-160004"]
    assert any(i.record.pos and i.record.gl for i in ready.values())  # a PO and a GL
