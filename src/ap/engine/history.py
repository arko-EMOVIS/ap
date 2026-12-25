"""What changed since the last run, and what became of the items marked Done."""

from __future__ import annotations

import datetime as dt
import re
from collections import Counter

from ap.model import Checked, News

from .audit import KINDS, Audit
from .context import Context
from .decisions import Decision
from .loading import VENDOR_SETUP, WAITING
from .notation import candidate_notation, norm_cell, parse_prpo, split_key
from .references import names
from .shared import Ledger
from .util import CENT, as_date, cell_text, fmt, fmt_date, unique

FEW = 3  # more invoices than this with the same news are told in one line
# flags that only repeat our answer: it also moves with marks, suggestions and tracker edits
OURS = {
    "No PO", "No GR", "Partial GR", "Ready to Record", "Possible PR/PO found", "PO on invoice",
    "Older invoice first", "GR on wrong PO", "Unmatched GR on PO", "GR names another invoice",
    "Entered twice", "Netted with invoice", "PO Used Up", "PO Running Low", "New PO Needed",
    "Credit memo names no invoice", "GR not Yes but recorded", "Needs a credit memo",
    "GR may be from a credit memo",
}  # fmt: skip
GR_DAYS = 60  # how far back a run saves the GR documents it saw
DONE_DAYS = 7  # how long a Done mark is still checked once nothing asks for it any more
_WORDS = {"YES": "Yes", "NO": "No", "PARTIAL": "Partial", "N/A": "N/A", "": "blank"}


def previous_run(state: dict, today: dt.date) -> dict:
    """The run to compare with. The daily run saves its own rows: on the day it ran, the ones from
    before it (``previous``) are what shows the day's news."""
    before = state.get("previous")
    if before and str(state.get("run_date") or "")[:10] == today.isoformat():
        return before
    return state


def compare(ctx: Context, previous: dict, decisions: list[Decision]) -> list[tuple]:
    """(kind, vendor, invoice, row, before, now, decision) for every open invoice that moved, and
    for every new GR. When only our answer to an invoice moved, that is no news: a rule, a mark or
    a suggestion did it."""
    if not previous.get("rows"):
        return []
    old = _numbered(previous["rows"], lambda x: (x["vendor"], x["invoice"], x["row"]))
    new = _numbered(decisions, lambda d: (d.vendor, d.invoice, d.row))
    out = []
    for (vendor, inv, n), d in new.items():
        k, o = (vendor, inv), old.get((vendor, inv, n))
        # one that was ready before AP told apart what has no vendor ID is not new
        was_open = o and (o["status"] in ("Pending", VENDOR_SETUP) or d.no_vendor)
        if not (d.status == "Pending" or d.no_vendor or was_open):
            continue
        if not was_open:
            out.append(("New pending", *k, d.row, "", _says(d.now_prpo, d.now_gr), d))
            continue
        if d.status != "Pending" and not d.no_vendor:
            out.append((f"Now {d.status}", *k, d.row, "Pending", d.status, d))
            continue
        was, now = _says(o["cur_prpo"] or "", o["cur_gr"] or ""), _says(d.now_prpo, d.now_gr)
        if was != now:
            out.append(("Tracker updated", *k, d.row, was, now, d))
        else:
            if facts := sap_facts(ctx, o, d):
                out.append(("SAP changed", *k, d.row, "", " ".join(facts), d))
            if added := [f for f in d.flags if f not in (o.get("flags") or []) and f not in OURS]:
                out.append(("New flag", *k, d.row, "", added, d))
    for (vendor, inv, n), o in old.items():
        if o["status"] in ("Pending", VENDOR_SETUP) and (vendor, inv, n) not in new:
            out.append(("Gone from tracker", vendor, inv, o["row"], "Pending", "", None))
    out += _gr_news(ctx, previous, decisions)
    order = {"New pending": 0, "SAP changed": 1, "New flag": 2, "Tracker updated": 3}
    out.sort(key=lambda x: (order.get(x[0], 4), x[3]))
    return out


def _numbered(rows: list, key) -> dict[tuple[str, str, int], object]:
    """By vendor, invoice and which of the rows with that number it is."""
    out: dict = {}
    count: dict[tuple, int] = {}
    for x in sorted(rows, key=lambda x: key(x)[2] or 0):
        k = key(x)[:2]
        count[k] = count.get(k, 0) + 1
        out[(*k, count[k])] = x
    return out


def _says(prpo: str, gr: str) -> str:
    prpo, gr = prpo.strip(), gr.strip()
    order = "no PR or PO" if prpo.lower() in ("", "no") else prpo
    return f"{order}, {'no GR' if gr.lower() in ('', 'no') else f'GR {gr}'}"


def sap_facts(ctx: Context, before: dict, d: Decision) -> list[str]:
    """What changed for the PR and POs in the invoice's cell, from the exports and what the last
    run saved. Nothing when the saved answer cannot tell."""
    was, cell = parse_prpo(before.get("sap_prpo") or ""), d.item.row["_cell"]
    out = []
    for pr in cell.prs:
        q = ctx.pr.get(pr)
        if q and q["pos"] and pr in was.prs and not set(q["pos"]) & set(was.pos):
            out.append(f"PR {pr} became PO {', '.join(q['pos'])} in SAP.")
    for po in cell.pos:
        if po not in was.pos or po not in ctx.po:
            continue
        waits = candidate_notation("PO", po, ctx.po[po]["status"]) != po
        if po in was.pa and ctx.po[po]["usable"]:
            out.append(f"PO {po} was approved in SAP.")
        elif po not in was.pa and waits:
            out.append(f"PO {po} is waiting for approval in SAP again.")
    return out


def new_receipts(ctx: Context, previous: dict, pos: list[str]) -> list:
    """The GRs and reversals on these POs that the last run did not have. It saves the documents
    it saw (``gr_docs``, by PO); an older run did not, and then only a later day is surely new."""
    since = as_date(str(previous.get("run_date") or "")[:10] or None)
    if not since:
        return []
    first, saved = since - dt.timedelta(days=GR_DAYS), previous.get("gr_docs") or {}
    out = []
    for po in pos:
        for x in ctx.ex.receipts.get(po, []):
            if x.entered and abs(x.amount) > CENT:
                new = x.entered >= first and x.doc not in saved[po] if po in saved else False
                if new or (po not in saved and x.entered > since):
                    out.append(x)
    return out


def _gr_news(ctx: Context, previous: dict, decisions: list[Decision]) -> list[tuple]:
    """Each new GR once, with the invoice it names, or the only one waiting on its PO."""
    waiting: dict[str, list[Decision]] = {}
    for d in decisions:
        if d.status in WAITING:
            mine = d.item.row["_cell"].pos + list(d.item.split.shares if d.item.split else [])
            for po in unique(mine):
                waiting.setdefault(po, []).append(d)
    out = []
    for x in new_receipts(ctx, previous, list(waiting)):
        on = waiting[x.po]
        named = [d for d in on if names(x.reference, d.invoice)]
        d = (named or (on if len(on) == 1 else []) or [None])[0]
        text = (
            f"{ctx.spelled(x.user) or 'Someone'} {'posted' if x.amount > 0 else 'reversed'} a GR "
            f"of {fmt(abs(x.amount), x.currency)} on PO {x.po} on {fmt_date(x.date)}."
        )
        who = (d.vendor, d.invoice, d.row) if d else (on[0].vendor, "", 0)
        out.append(("SAP changed", *who, "", text, d))
    return out


def news(ctx: Context, previous: dict, decisions, ids) -> list[News]:
    out = []
    rows = {
        (cell_text(r.get("Vendor Name")), cell_text(r.get("Invoice #"))): r
        for r in ctx.tracker.rows
    }
    moved = compare(ctx, previous, decisions)
    many = Counter(f for what, *_, added, _ in moved if what == "New flag" for f in added)
    for flag, n in many.items():
        if n > FEW:
            out.append(News(kind="flag", text=f"{n} invoices are now flagged {flag}."))
    for what, vendor, inv, row, before, now, _ in moved:
        name = f"{vendor} {inv}".strip()
        if what == "New pending":
            kind, text = "new_invoice", f"{name} is new: {now}."
        elif what == "SAP changed":
            kind, text = "sap", f"{name}: {now}" if name else now
        elif what == "New flag":
            now = [f for f in now if many[f] <= FEW]
            if not now:
                continue
            kind, text = "flag", f"{name}: {', '.join(now)}."
        elif what == "Tracker updated":
            kind, text = "tracker", f"{name}: the tracker went from {before} to {now}."
        elif what.startswith("Now "):
            kind, text = "ready", f"{name} is now {what[4:]}."
        else:
            r = rows.get((vendor, inv))
            row = r["_row"] if r else 0
            kind = "gone"
            done = r and r["_status"] == "Recorded"
            text = f"{name} was recorded." if done else f"{name} is no longer open in the tracker."
        out.append(News(kind=kind, invoice_id=ids.get(row, ""), text=text))
    return out


# -- Done marks --------------------
def _shown(value: str) -> str:
    for label, (_, title) in KINDS.items():
        if value == re.sub(r"\s+", "", label).upper():
            return title
    return _WORDS.get(value, re.sub(r"^PR(\d)", r"PR \1", value))


def check_done(
    ctx: Context, audit: Audit, audited: bool, ledgers: list[Ledger], open_cells: set, ids
) -> list[Checked]:
    """``open_cells``: (key, row) of every change still asked for."""
    rows: dict[tuple[str, str], list[dict]] = {}
    for r in ctx.tracker.rows:
        k = (cell_text(r.get("Invoice #")).strip(), cell_text(r.get("Vendor ID")).strip())
        rows.setdefault(k, []).append(r)
    issues = {i.key: i for i in audit.issues}
    parts = {
        f"{cell_text(x.item.row.get('Invoice #')).strip()}|{led.vendor_id}|GRREQ|{led.key}": (
            led,
            x,
        )
        for led in ledgers
        for x in led.parts
    }
    asked = (
        {k for k, _ in open_cells}
        | set(issues)
        | {k for k, (_, x) in parts.items() if x.to_post > CENT}
    )
    out = []
    for key, mark in ctx.marks.items():
        split = split_key(key)
        if mark.status != "done" or not split:
            continue
        # marks are kept for good, so an old one that nothing asks for any more is history
        if key not in asked and (ctx.today - mark.at.date()).days > DONE_DAYS:
            continue
        inv, vid, field_, value = split
        mine = rows.get((inv.strip(), vid.strip()), [])
        row = mine[-1] if mine else None
        label = mark.label or f"{inv}, {_shown(value)}"
        if field_ == "FILE":
            if not audited:
                continue
            still = issues.get(key)
            kind, ok = "file", still is None
            detail = (
                "The PDF now matches the tracker."
                if ok
                else "Still the same: " + still.found.replace("\n", ", ") + "."
            )
        elif field_ == "GRREQ":
            kind = "gr_request"
            led, x = parts.get(key, (None, None))
            if x and not mark.is_about(x.billed, x.moved):
                continue
            ok = x is None or x.to_post <= CENT
            if x is None:
                detail = "The invoice no longer waits on this GR."
            elif ok:
                detail = "The GR is posted, nothing is left to post."
            else:
                detail = (
                    f"{led.owner} still has {fmt(x.to_post, led.currency)} to post on PO "
                    f"{led.pos[0]}."
                )
        elif field_ in ("PR/PO", "GR"):
            kind = "change"
            if not mine:
                ok, detail = False, "The invoice is no longer in the tracker."
            else:
                want = value.split("(")[0]  # a suggested GR's key also names its PO
                fits = [r for r in mine if _reads(r, field_) == want]
                left = [r for r in mine if r not in fits and (key, r["_row"]) in open_cells]
                ok = bool(fits) and not left
                row = (left or fits or mine)[-1]
                now = cell_text(row.get(field_)).strip() or "blank"
                detail = (
                    f"The tracker says {_shown(want)}."
                    if ok
                    else f"The tracker says {now}, not {_shown(want)}."
                )
        else:
            continue
        out.append(
            Checked(
                key=key,
                invoice_id=ids.get(row["_row"], "") if row else "",
                kind=kind,
                label=label,
                ok=ok,
                detail=detail,
            )
        )
    out.sort(key=lambda c: c.ok)
    return out


def _reads(r: dict, field_: str) -> str:
    text = cell_text(r.get(field_))
    return norm_cell(text or "No") if field_ == "GR" else norm_cell(text)
