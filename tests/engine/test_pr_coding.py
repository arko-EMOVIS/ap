"""The GL and the WBS or cost center of a PR's lines, from both requisition exports."""

import pandas as pd

from ap.engine.loading import load_exports

PR, PO = 2000555111, 4500555222


def coding(world) -> list[dict]:
    exports, _ = world.write()
    return load_exports(exports).pr[str(PR)]["coding"]


def test_each_line_has_its_coding_in_order(world):
    world.pr(PR, 300, line=20, gl="69990002", cost_center="E999999002", wbs=None, text="Cables")
    world.pr(PR, 700, line=10, gl=69990001, wbs="1391-300009", po=PO)
    assert coding(world) == [
        {"line": 10, "text": "Fiber parts", "N": 700.0, "po": str(PO), "wbs": "1391-300009",
         "cost_center": "", "gl": "69990001"},
        {"line": 20, "text": "Cables", "N": 300.0, "po": "", "wbs": "",
         "cost_center": "E999999002", "gl": "69990002"},
    ]  # fmt: skip


def test_a_cancelled_line_has_none(world):
    world.pr(PR, 700, line=10, gl="69990001")
    world.pr(PR, 300, line=20, gl="69990002", status="Cancelled")
    assert [x["gl"] for x in coding(world)] == ["69990001"]


def test_exports_without_the_columns_still_work(world):
    world.pr(PR, 700)
    assert [(x["gl"], x["cost_center"]) for x in coding(world)] == [("", "")]


def test_a_column_that_is_there_twice_is_not_read_and_stops_nothing(world):
    world.pr(PR, 700, gl="69990001", cost_center="E999999001")
    folder, _ = world.write()
    path = next(p for p in world.tmp.rglob("Requisition to Procurement.xlsx"))
    df = pd.read_excel(path)
    df["G/L  Account"] = "69990009"
    df.to_excel(path, index=False)
    (x,) = load_exports(folder).pr[str(PR)]["coding"]
    assert (x["gl"], x["cost_center"]) == ("", "E999999001")
