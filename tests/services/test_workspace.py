from __future__ import annotations

import json
import os
import threading
from datetime import timedelta
from pathlib import Path

import pytest

from ap.errors import APError
from ap.model import Review, Share, SharedInvoice, Snapshot
from ap.workspace import LATER, STEPS

from .conftest import (
    KEY,
    NOT_RECORDED,
    TODAY,
    fake_engine,
    pdf,
    save_export,
    save_tracker,
    save_workbook,
    tree,
)


def events_of(make_ws, **kw):
    seen = []
    ws = make_ws(emit=lambda name, payload: seen.append((name, payload)), **kw)
    return ws, seen


def test_a_refresh_writes_only_its_own_files(make_ws, root, home, tmp_path):
    save_workbook(root / "AP Matching.xlsx", state={"run_date": "2026-12-21"}, keys=["a|b|GR|YES"])
    before = tree(home)
    ws, seen = events_of(make_ws)
    assert ws.refresh() and ws.wait(20)
    ws.set_mark(KEY, "done", "")
    after = tree(home)
    data = os.path.relpath(root / "AP Matching Data", home)
    new = {k for k in after if k not in before}
    assert new == {data, os.path.join(data, "ap-marks.json"), os.path.join(data, "ap-history.json"),
                   os.path.join(data, "ap-activity.json"), os.path.join(data, "ap-progress.json")}
    assert {k: after[k] for k in before} == before
    assert {p.name for p in tmp_path.iterdir()} == {"home", "local"}


def test_the_snapshot(make_ws, root):
    save_workbook(root / "AP Matching.xlsx", state={"run_date": "2026-12-22"}, keys=["a|b|GR|YES"])
    ws, seen = events_of(make_ws)
    ws.refresh()
    ws.wait(20)
    names = [n for n, _ in seen]
    assert names[-1] == "snapshot" and names[:-1] == ["progress"] * (len(STEPS) + 1)
    assert [p["step"] for n, p in seen if n == "progress"] == [1, 2, 3, 4, 5, 5, 6]
    snap = Snapshot.model_validate(seen[-1][1]["snapshot"])
    json.dumps(seen[-1][1], allow_nan=False)
    assert snap.run.today == TODAY and snap.run.exports_fresh and snap.run.held_suggestions == 1
    assert snap.run.claude_run_at and snap.run.exports_date == TODAY
    by_id = {i.id: i for i in snap.invoices}
    assert by_id["77120|900001"].file_id in ws._paths  # listed
    assert by_id["5501|900003"].file_id in ws._paths  # paid lately: its vendor folder was listed
    assert by_id["88|900004"].file_id.startswith(LATER)
    assert [s.count for s in snap.metrics.stages] == [0, 0, 0, 1, 0, 1]
    assert [h.open for h in snap.metrics.history] == [2]
    history = json.loads((root / "AP Matching Data" / "ap-history.json").read_text())
    assert history["days"][0]["held"] == ["1|2|PR/PO|4599000009"]


def test_the_engine_gets_copies_and_claudes_results(make_ws, root, tmp_path):
    got = []

    def engine(inp, progress):
        got.append(inp)
        return fake_engine(inp, progress)

    ws = make_ws(engine=engine)
    save_workbook(root / "AP Matching.xlsx", state={"run_date": "2026-12-21"},
                  marks=[(KEY, "Wrong", "no")])  # fmt: skip
    ws.refresh_now()
    inp = got[0]
    assert Path(inp.tracker).is_relative_to(tmp_path / "local")
    assert Path(inp.exports).is_relative_to(tmp_path / "local")
    assert inp.claude_suggestions == [KEY] and inp.marks[KEY].status == "wrong"
    assert inp.state["run_date"] == "2026-12-21" and len(inp.pdf_folders) == 9
    ws.marks.clear(KEY)
    ws.refresh_now()
    assert got[1].marks == {}


def test_the_last_result_is_there_at_the_next_start(make_ws):
    ws = make_ws()
    assert ws.snapshot() is None
    ws.refresh_now()
    ws.set_mark(KEY, "done", "typed later")
    again = make_ws()
    snap = again.snapshot()
    assert snap.marks[KEY].note == "typed later" and len(snap.invoices) == 4
    assert snap.marks[KEY].label == "Halden Fiber 77120: GR No to Yes"
    assert again.pdf(snap.invoices[0].file_id)[0].startswith("Halden")
    assert not again.tick() and not again.tick()  # nothing changed since: no refresh


def test_a_damaged_cache_is_ignored(make_ws):
    ws = make_ws()
    ws.refresh_now()
    for junk in ("", "{", "[]", '{"version": 1}', '{"version": 0, "root": "x"}'):
        ws._cache_file.write_text(junk)
        assert make_ws().snapshot() is None


def test_a_failure_keeps_the_last_result(make_ws, root):
    ws, seen = events_of(make_ws)
    ws.refresh_now()
    whole = (root / "2026 Accounts Payable.xlsx").read_bytes()
    (root / "2026 Accounts Payable.xlsx").write_bytes(whole[:200])
    ws.refresh()
    ws.wait(20)
    name, data = seen[-1]
    assert name == "refresh_failed"
    assert data["message"].startswith("The tracker is not complete yet. It may still be saving")
    assert len(ws.snapshot().invoices) == 4 and not ws.refreshing
    (root / "2026 Accounts Payable.xlsx").write_bytes(whole)

    def broken(inp, progress):
        raise RuntimeError("secret detail")

    ws.engine = broken
    ws.refresh()
    ws.wait(20)
    assert seen[-1][0] == "refresh_failed" and "secret" not in seen[-1][1]["message"]
    assert len(ws.snapshot().invoices) == 4


def test_an_empty_purchase_order_list_changes_nothing(make_ws, root):
    ws, seen = events_of(make_ws)
    ws.refresh_now()
    before = ws.snapshot_json()
    path = root / "SAP Exports" / "12 22 2026" / "Purchase Order list.xlsx"
    save_export(path, rows=0)

    def never(inp, progress):
        raise AssertionError("the engine saw it")

    ws.engine = never
    ws.refresh()
    ws.wait(20)
    message = seen[-1][1]["message"]
    assert seen[-1][0] == "refresh_failed"
    assert "“Purchase Order list” has headings but no rows" in message
    assert ws.snapshot_json() == before
    # downloaded again
    save_export(path)
    ws.engine = fake_engine
    ws.refresh_now()
    # at the very first start there is nothing to keep, and the reason is said
    save_export(path, rows=0)
    with pytest.raises(APError, match="no rows"):
        make_ws(cache=root.parents[4] / "fresh").refresh_now()


def test_the_snapshot_says_how_claudes_results_are(make_ws, root):
    ws = make_ws()
    ws.refresh_now()
    assert ws.snapshot().run.claude_results == "none"
    (root / "AP Matching Data" / "ap-results.json").write_bytes(b"{")
    ws.refresh_now()
    assert ws.snapshot().run.claude_results == "unreadable"


def test_one_refresh_at_a_time_and_marks_meanwhile(make_ws):
    go, inside = threading.Event(), threading.Event()

    def slow(inp, progress):
        inside.set()
        assert go.wait(20)
        return fake_engine(inp, progress)

    ws, seen = events_of(make_ws, engine=slow)
    assert ws.refresh() and inside.wait(20)
    assert not ws.refresh() and ws.refreshing
    ws.set_mark(KEY, "wrong", "typed while it ran")
    go.set()
    ws.wait(20)
    assert seen[-1][1]["snapshot"]["marks"][KEY]["note"] == "typed while it ran"
    assert ws.refresh() and ws.wait(20)


def test_a_history_that_cannot_be_read_is_kept(make_ws, root):
    ws = make_ws()
    ws.refresh_now()
    path = root / "AP Matching Data" / "ap-history.json"
    path.write_bytes(b"{half")
    ws.today = lambda: TODAY + timedelta(days=1)
    ws.refresh_now()
    assert len(json.loads(path.read_text())["days"]) == 2  # from AP's own copy
    assert len(list(path.parent.glob("ap-history unreadable*"))) == 1
    assert any("history file could not be read" in w for w in ws.snapshot().run.warnings)


def test_numbers_that_are_not_numbers(make_ws):
    def engine(inp, progress):
        review = fake_engine(inp, progress)
        bad = review.invoices[0].model_copy(update={"net": float("nan"), "amount": float("inf")})
        return Review(invoices=[bad, *review.invoices[1:]])

    ws = make_ws(engine=engine)
    ws.refresh_now()
    json.dumps(ws.snapshot_json(), allow_nan=False)
    assert any(w.startswith("2 amounts") for w in ws.snapshot().run.warnings)


# -- noticing changes ----------------------------------------------------------------------------


def test_a_saved_tracker_refreshes_by_itself(make_ws, root):
    clock = [1000.0]
    ws, seen = events_of(make_ws, clock=lambda: clock[0])
    ws.refresh()
    ws.wait(20)
    assert not ws.tick()
    tracker = root / "2026 Accounts Payable.xlsx"
    save_tracker(tracker, rows=[])
    clock[0] += 61
    assert not ws.tick()  # it changed just now: it may still be changing
    assert ws.tick() and ws.wait(20)
    assert ws.snapshot().invoices == []
    save_tracker(tracker)
    os.utime(tracker, (1_900_000_000, 1_900_000_000))
    clock[0] += 5
    assert not ws.tick() and not ws.tick()  # not twice in a minute
    clock[0] += 60
    assert ws.tick() and ws.wait(20) and len(ws.snapshot().invoices) == 4
    # Excel swaps the file when it saves: no file for a moment is no change
    data = tracker.read_bytes()
    tracker.unlink()
    clock[0] += 100
    assert not ws.tick() and not ws.tick()
    tracker.write_bytes(data)


def test_a_failure_is_not_repeated_every_minute(make_ws, root):
    clock = [1000.0]
    ws, seen = events_of(make_ws, clock=lambda: clock[0])
    (root / "2026 Accounts Payable.xlsx").write_bytes(b"PK half")
    assert not ws.tick()
    assert ws.tick() and ws.wait(20)
    clock[0] += 100
    assert not ws.tick() and not ws.tick()
    clock[0] += 300
    assert ws.tick() and ws.wait(20)


# -- PDFs ------------------------------------------------------------------------------------------


def test_a_pdf_only_by_an_id_ap_gave(make_ws, root, home):
    ws = make_ws()
    ws.refresh_now()
    snap = ws.snapshot()
    ids = {i.number: i.file_id for i in snap.invoices}
    assert ws.pdf(ids["77120"])[1].startswith(b"%PDF")
    assert "CAD$50.00" in ws.pdf_path(ids["88"]).name
    for bad in ("nope", "../x.pdf", str(root / "x.pdf"), LATER + "0" * 24):
        with pytest.raises(APError) as e:
            ws.pdf_path(bad)
        assert e.value.code == "not_found"
    # even a tampered cache opens nothing outside the AP folders, and no other kind of file
    outside = pdf(home / "private.pdf")
    ws._paths.update(a=str(outside), b=str(root / "2026 Accounts Payable.xlsx"))
    ws._paths["c"] = str(root / NOT_RECORDED / ".." / ".." / ".." / ".." / ".." / "private.pdf")
    for bad in "abc":
        with pytest.raises(APError) as e:
            ws.pdf_path(bad)
        assert e.value.code == "not_allowed"


def test_a_pdf_that_moved_or_is_not_there_yet(make_ws, root):
    ws = make_ws()
    ws.refresh_now()
    file_id = ws.snapshot().invoices[0].file_id
    path = ws.pdf_path(file_id)
    path.write_bytes(b"")
    with pytest.raises(APError, match="is empty"):
        ws.pdf(file_id)
    path.unlink()
    with pytest.raises(APError) as e:
        ws.pdf(file_id)
    assert e.value.code == "pdf_missing"


def test_a_wrong_mark_from_before_the_app_is_listed_and_can_be_put_back(make_ws, root):
    seen = []

    def engine(inp, progress):
        seen.append(inp.state)
        return fake_engine(inp, progress)

    old, other = "77120|900001|PR/PO|PR2000000001", "OS-9|900002|GR|NO"
    state = {
        "run_date": "2026-12-22",
        "wrong_keys": [old, other],
        "feedback": [["77120", "2000000001", False], ["OS-9", "4599000002", True]],
    }
    save_workbook(root / "AP Matching.xlsx", state=state)
    ws = make_ws(engine=engine)
    ws.refresh_now()
    assert ws.snapshot().marks[old].status == "wrong"
    assert make_ws(engine=engine).snapshot().marks[old].status == "wrong"  # at the next start too
    ws.clear_mark(old)
    assert old not in ws.snapshot().marks and other in ws.snapshot().marks
    ws.refresh_now()
    assert seen[-1]["wrong_keys"] == [other]
    assert seen[-1]["feedback"] == [["OS-9", "4599000002", True]]
    ws.marks.set(old, "wrong")
    assert ws.snapshot().marks[old].status == "wrong"


OLD = "77120|900001|PR/PO|PR2000000001"


def old_wrong(root, **state):
    save_workbook(
        root / "AP Matching.xlsx",
        state={"run_date": "2026-12-22", "wrong_keys": [OLD], "feedback": [], **state},
    )


def test_put_back_holds_when_claudes_run_lands_after_it(make_ws, root):
    old_wrong(root, run_at="2026-12-22T07:00:00-05:00")
    ws = make_ws()
    ws.refresh_now()
    ws.clear_mark(OLD)
    # a run that read the marks before that, and one whose clock is ahead
    for at in ("2026-12-23T07:00:00-05:00", "2030-01-01T07:00:00-05:00"):
        old_wrong(root, run_at=at)
        ws.refresh_now()
        assert OLD not in ws.snapshot().marks


def test_put_back_then_done_is_done(make_ws, root):
    seen = []

    def engine(inp, progress):
        seen.append(inp.state)
        return fake_engine(inp, progress)

    old_wrong(root)
    ws = make_ws(engine=engine)
    ws.refresh_now()
    ws.clear_mark(OLD)
    ws.marks.set(OLD, "done")
    ws.refresh_now()
    assert ws.snapshot().marks[OLD].status == "done"
    assert seen[-1]["wrong_keys"] == []


def test_a_wrong_claudes_run_learned_after_the_put_back_counts(make_ws, root):
    old_wrong(root)
    ws = make_ws()
    ws.refresh_now()
    ws.clear_mark(OLD)
    at = ws.marks.now()
    ws.marks.now = lambda: at + timedelta(days=1)
    old_wrong(root, wrong_at={OLD: (at + timedelta(hours=1)).isoformat()})
    ws.refresh_now()
    assert ws.snapshot().marks[OLD].status == "wrong"


def test_a_tracker_that_is_suddenly_empty_keeps_the_last_result(make_ws):
    empty = []

    def engine(inp, progress):
        review = fake_engine(inp, progress)
        many = [review.invoices[0]] * 21
        return review.model_copy(update={"invoices": [] if empty else many})

    ws = make_ws(engine=engine)
    ws.refresh_now()
    empty.append(1)
    with pytest.raises(APError) as e:
        ws.refresh_now()
    assert e.value.code == "empty_tracker"
    assert len(ws.snapshot().invoices) == 21


def test_claudes_results_that_break_the_engine_are_named(make_ws, root):
    ws = make_ws()
    ws.refresh_now()
    old_wrong(root)

    def engine(inp, progress):
        return fake_engine(inp, progress) if not inp.state else inp.state["nothing"]

    ws.engine = engine
    with pytest.raises(APError, match="Run AP Matching again"):
        ws.refresh_now()
    assert len(ws.snapshot().invoices) == 4


def test_a_full_disk_is_said(make_ws):
    assert "disk is full" in make_ws()._reason(OSError(28, "No space left on device"))


def test_results_from_a_newer_version_are_said(make_ws, root):
    raw = {"version": 2, "run_at": "2026-12-22T09:30:00+00:00", "state": {"run_date": "2026-12-22"}}
    path = root / "AP Matching Data" / "ap-results.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(raw), encoding="utf-8")
    assert any("newer version" in w for w in make_ws().refresh_now().run.warnings)


def test_a_line_does_not_go_to_a_pr_that_became_two_pos(make_ws):
    ws = make_ws()
    ws.refresh()
    ws.wait(20)
    split = {"2000000777": ["4599000001", "4599000002"]}
    ws._snapshot = ws._snapshot.model_copy(update={"split_prs": split})
    line = {"vendor_id": "900001", "item": "Web", "person": "Dana Whitlock", "since": "2026-12-01"}
    with pytest.raises(APError, match="became POs 4599000001 and 4599000002. Choose one."):
        ws.give_line(line | {"po": "2000000777"})
    assert ws.lines.load() == []
    assert ws.give_line(line | {"po": "4599000002"}).po == "4599000002"


def test_a_mark_and_a_tick_on_a_part_remember_what_was_billed(make_ws, root):
    ws = make_ws()
    ws.refresh()
    ws.wait(20)
    key = "77120|900001|GRREQ|WEB"
    part = Share(key=key, person="Priya Nair", group="WEB", pos=[], lines=[], billed=350.1, grs=[],
                 existing_gr=0, to_post=350.1, room=0)  # fmt: skip
    one = SharedInvoice(invoice_id="77120|900001", currency="USD", total=900, shares=[part])
    ws._snapshot = ws._snapshot.model_copy(update={"shared": [one]})
    assert ws.set_mark(key, "emailed", "").amount == 350.1
    assert ws.set_mark(KEY, "done", "").amount is None
    ws.set_ticks([key, "77120|900001"], False)
    saved = json.loads((root / "AP Matching Data" / "ap-reminders.json").read_text())
    assert saved["ticks"][key]["amount"] == 350.1
    assert "amount" not in saved["ticks"]["77120|900001"]
    assert ws.reminder_store.load().amounts == {key: 350.1}


def test_a_mark_follows_the_invoice_to_its_vendor_id_and_can_be_put_back(make_ws):
    ws = make_ws()
    old, new = "77120||GR|YES", "77120|900001|GR|YES"
    ws.marks.set(old, "wrong")
    ws.refresh_now()
    assert set(ws.snapshot().marks) == {new}
    act = ws.mark(new, "done", "")[1]
    assert ws.snapshot().marks[new].status == "done"
    ws.activity.undo(act.id)
    assert ws.snapshot().marks[new].status == "wrong"
    ws.clear_mark(new)
    assert not ws.snapshot().marks
