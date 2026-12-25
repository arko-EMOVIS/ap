"""The real engine and the made-up world, through the bridge."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

import ap.engine
from ap.app.bridge import Api
from ap.demo import build_world
from ap.model import Snapshot

from .conftest import tree

pytestmark = pytest.mark.skipif(not hasattr(ap.engine, "review"), reason="no engine yet")


def test_the_made_up_world(tmp_path):
    today = date(2026, 12, 22)
    root = build_world(tmp_path / "home" / "Made Up", today)
    before = tree(root)
    api = Api(home=tmp_path / "home", local=tmp_path / "local", today=lambda: today)
    assert api.setup_status()["problems"] == []
    assert api.refresh() == {"started": True} and api._current().wait(90)
    raw = api.snapshot()["snapshot"]
    json.dumps(raw, allow_nan=False)
    snap = Snapshot.model_validate(raw)
    assert snap.run.exports_fresh and snap.run.claude_run_at and snap.run.warnings == []
    assert snap.changes and snap.checked and snap.pos and snap.prs and snap.files and snap.shared

    # "for you" is one number, wherever it is shown
    you = [i for i in snap.invoices if i.stage not in ("paid", "na") and i.waiting_on == "You"]
    assert next(n.count for n in snap.metrics.people if n.name == "You") == len(you) > 0
    page = (Path(__file__).parents[2] / "ui" / "app" / "metrics.js").read_text(encoding="utf-8")
    assert "p.name === 'You'" in page and "mine = you ? you.count : 0" in page

    # each open invoice's PDF opens, and a paid one is found when asked for
    shown = [i for i in snap.invoices if i.stage != "paid" and i.file_id]
    assert len(shown) > 40
    for i in shown[:5]:
        assert "data" in api.pdf(i.file_id)
    paid = [i for i in snap.invoices if i.stage == "paid"]
    filed = [p for p in root.parent.parent.rglob("*.pdf") if "Vendors' Files" in str(p)]
    assert len(filed) > 40  # the older ones have none in the made-up world
    assert sum("data" in api.pdf(i.file_id) for i in paid) == len(filed)

    # Done is saved, checked on the next refresh, and Undo takes it back
    change = next(c for c in snap.changes if c.key not in snap.marks)
    api.set_mark(change.key, "done", "")
    api.refresh()
    api._current().wait(90)
    now = api.snapshot()["snapshot"]
    assert any(c["key"] == change.key and not c["ok"] for c in now["checked"])
    api.clear_mark(change.key)
    for view in ("today", "orders", "files", "shared", "invoices", "metrics", "accrual", "all"):
        assert "name" in api.export_excel(view, None)

    after = tree(root)
    changed = {k for k in before if after.get(k) != before[k]}
    assert {k.replace("\\", "/") for k in changed} == {
        "AP Matching Data/ap-marks.json",
        "AP Matching Data/ap-history.json",
        "AP Matching Data/ap-progress.json",
    }
    assert all("AP Matching Data" in k for k in set(after) - set(before))
