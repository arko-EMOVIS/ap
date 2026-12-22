"""``AP Matching Data``: what Claude's last run left (``ap-results.json``), the setup, the marks
and a month of history."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from ap.demo.model import Row, World, status_of

GONE = {"row": 9, "status": "Pending", "vendor": "Redwing Glass", "invoice": "RG-300",
        "amount": 410.0, "cur_prpo": "No", "cur_gr": "No", "sap_prpo": "No", "sap_gr": "No",
        "flags": ["No PO"]}


def _filler_flags(w: World, r: Row) -> list[str]:
    cell = str(r.prpo)
    if cell == "No":
        return ["No PO"]
    if cell.endswith("-PA"):
        return ["PO Pending Approval"]
    if cell.startswith("PR "):
        hold = w.prs[cell[3:]].status == "Hold"
        return ["PR on Hold" if hold else "PR Pending Approval"]
    if r.gr == "Yes":
        return ["Ready to Record"]
    return ["Partial GR"] if r.gr == "Partial" else ["No GR"]


def previous_rows(w: World) -> list[dict]:
    """Yesterday's run, with a few differences so there is something new to report."""
    cases = {id(c["row"]): c for c in w.cases if c["row"] is not None}
    out, skipped = [], False
    for r in w.rows:
        status = status_of(r)
        if status not in ("Pending", "Ready to Record"):
            continue
        case = cases.get(id(r))
        if not case and not skipped and str(r.prpo) == "No":
            skipped = True  # new since yesterday
            continue
        prev = {
            "row": r.row, "status": status, "vendor": r.vendor, "invoice": str(r.number),
            "amount": r.amount, "cur_prpo": str(r.prpo), "cur_gr": r.gr,
            "sap_prpo": case["expect_prpo"] if case else str(r.prpo),
            "sap_gr": case["expect_gr"] if case else r.gr,
            "flags": case["flags"] if case else _filler_flags(w, r),
        }
        cid = case["id"] if case else ""
        if cid == "gr_by_reference":
            prev.update(sap_gr="No", flags=["No GR"])  # the GR came in since
        elif cid == "running_low":
            prev.update(flags=["Ready to Record"])
        elif cid == "done_reached":
            prev.update(status="Pending", cur_gr="No")  # became ready
        out.append(prev)
    return out + [GONE]


def _history(w: World) -> list[dict]:
    days = []
    for ago in range(30, 0, -1):
        wobble = w.rng.randrange(-3, 4)
        stages = {
            "no_po": max(9 + wobble, 4), "approval": 11 + w.rng.randrange(-2, 3),
            "waiting_gr": 26 + ago // 5 + wobble, "ready": 6 + w.rng.randrange(0, 8),
            "to_pay": 17 + w.rng.randrange(0, 7),
        }
        days.append({"day": w.day(ago).isoformat(), "open": sum(stages.values()),
                     "by_stage": stages, "held": w.rng.randrange(0, 3)})
    return days


def _dump(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")


def write_data(w: World, folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    run_at = dt.datetime.combine(w.today, dt.time(7, 5))
    state = {
        "run_date": w.day(1).isoformat(),
        **w.state,
        "wrong_keys": [],
        "feedback": [],
        "rows": previous_rows(w),
    }
    _dump(folder / "ap-results.json", {
        "version": 1, "run_at": run_at.isoformat(), "state": state,
        "suggestions": sorted(w.suggestions), "review": {}})
    _dump(folder / "ap-setup.json", {"version": 1, **w.setup})
    marks = {}
    for key, m in w.marks.items():
        at = dt.datetime.combine(w.day(m["days_ago"]), dt.time(16, 30))
        marks[key] = {"status": m["status"], "note": m["note"], "at": at.isoformat(),
                      "label": m["label"]}
    _dump(folder / "ap-marks.json", {"version": 1, "marks": marks})
    _dump(folder / "ap-history.json", {"version": 1, "days": _history(w)})
