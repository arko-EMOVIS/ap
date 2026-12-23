"""``AP Matching Data``: what Claude's last run left (``ap-results.json``), the setup, the marks,
a month of history and what AP saw first."""

from __future__ import annotations

import datetime as dt
import json
import random
from pathlib import Path

from ap.demo.model import Row, World, status_of

WATCHED = 100  # days since this AP began to look
NO_PO_FIRST = {"Marcus Hale": 0.7, "Dana Whitlock": 0.5, "Theo Lindqvist": 0.35,
               "Elena Voss": 0.2, "Priya Nair": 0.08}  # how often the invoice comes first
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


def _progress(w: World) -> dict:
    """What AP saw first, day by day. Its own random numbers, so the rest of the world stays."""
    rng = random.Random(20261223)
    start, yesterday = w.day(WATCHED), w.day(1)
    out: dict[str, dict] = {}
    for r in w.rows:
        cell, came = str(r.prpo), r.received
        if cell == "N/A" or r.amount < 0 or (r.recorded and came < start) or came > yesterday:
            continue
        seen = max(came, start)
        late = rng.random() < NO_PO_FIRST.get(r.requestor, 0)
        x = {"seen": seen.isoformat(), "had": "no" if cell == "No" or late else "yes",
             "received": came.isoformat(), "vendor": r.vendor.casefold()}
        if "459" in cell:
            took = rng.randrange(3, 30) if late else 0
            last = r.recorded or yesterday
            x["po"] = min(seen + dt.timedelta(days=took), max(last, seen)).isoformat()
        if r.gr == "Yes":
            before = (r.recorded or yesterday) - dt.timedelta(days=rng.randrange(1, 6))
            x["gr"] = max(before, seen).isoformat()
        if r.recorded:
            x["recorded"] = r.recorded.isoformat()
        out.setdefault(f"{r.number}|{r.vendor_id or ''}", x)
    days = [w.day(n).isoformat() for n in range(WATCHED, 0, -1)]
    return {"version": 1, "start": start.isoformat(), "days": days, "invoices": out}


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
    _dump(folder / "ap-progress.json", _progress(w))
