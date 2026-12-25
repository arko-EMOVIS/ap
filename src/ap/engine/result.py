"""Puts one run together: the engine's entry point and the ``Review`` the app draws."""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Callable
from dataclasses import dataclass, field

from ap.model import (
    Coding,
    EngineInput,
    FileIssue,
    GrDoc,
    Invoice,
    Mark,
    PurchaseOrder,
    PurchaseRequest,
    Queued,
    Recording,
    Review,
    Share,
    SharedInvoice,
    ShareLine,
    TaxCells,
    TaxPart,
)

from .audit import KINDS, Audit, Pdf, audit_pdfs
from .candidates import _cancelled, noted_replacement, replacements
from .changes import Asked, ChangeMaker
from .claims import LEANS, SUGGESTED
from .context import Context
from .decisions import NO_AMOUNT, NOTED_REPLACEMENT, ODD_TAX, Decision, Step, next_step
from .evidence import Evidence, status_words
from .history import check_done, news, previous_run
from .loading import (
    EXPORTS,
    VENDOR_SETUP,
    WAITING,
    Exports,
    Tracker,
    load_exports,
    load_tracker,
)
from .matching import Match, match
from .notation import gr_request_key, parse_prpo, update_key
from .noted import CHECK, stop_noted
from .posting import where_to_post
from .shared import Ledger, shared_ledgers
from .util import (
    CENT,
    as_date,
    cell_text,
    fmt,
    fmt_date,
    is_nameless,
    money,
    month_words,
    odd_amount,
    odd_company,
    odd_status,
    odd_tax,
    read_money,
    tolerance,
    total,
    unique,
    using,
)


@dataclass
class Run:
    """Everything one run worked out, before it is put into words."""

    ctx: Context
    match: Match
    ledgers: list[Ledger]
    audit: Audit
    audited: bool
    previous: dict
    ids: dict[int, str]
    warnings: list[str] = field(default_factory=list)


def invoice_ids(tracker: Tracker) -> dict[int, str]:
    out: dict[int, str] = {}
    seen: dict[str, int] = {}
    for r in tracker.rows:
        base = f"{cell_text(r.get('Invoice #')).strip()}|{cell_text(r.get('Vendor ID')).strip()}"
        seen[base] = seen.get(base, 0) + 1
        out[r["_row"]] = base if seen[base] == 1 else f"{base}|{seen[base]}"
    return out


def analyse(
    inp: EngineInput, exports: Exports, tracker: Tracker, say: Callable[[str], None]
) -> Run:
    ctx = Context(
        exports,
        tracker,
        inp.today,
        state=inp.state,
        setup=inp.setup,
        marks=inp.marks,
        put_back=inp.put_back,
        line_rules=inp.line_rules,
        undone_rules=inp.undone_rules,
    )
    say("Matching invoices")
    m = match(ctx)
    ledgers = shared_ledgers(ctx, m.items)
    owe: dict[str, list[str]] = {}
    short: dict[str, list[str]] = {}
    for led in ledgers:
        for part in led.parts:
            people = owe.setdefault(part.item.number, [])
            if part.to_post > CENT and led.owner not in people:
                people.append(led.owner)
            needs = short.setdefault(part.item.number, [])
            if part.to_post > CENT and led.short and led.owner not in needs:
                needs.append(led.owner)
    for d in m.decisions:
        d.gr_people = owe.get(d.invoice, [])
        d.gr_short = short.get(d.invoice, [])
        d.step = next_step(d)
    say("Checking the PDFs")
    previous = previous_run(inp.state, inp.today)
    audit = audit_pdfs(tracker, inp.pdfs, inp.pdf_folders, previous, inp.today)
    run = Run(
        ctx, m, ledgers, audit, bool(inp.pdfs or inp.pdf_folders), previous, invoice_ids(tracker)
    )
    run.warnings = _warnings(ctx, m)
    return run


def _warnings(ctx: Context, m: Match) -> list[str]:
    out = []
    if ctx.ex.md_latest and (ctx.today - ctx.ex.md_latest).days > 3:
        out.append(f"The newest GR in {EXPORTS['md']} is from {fmt_date(ctx.ex.md_latest)}.")
    if ctx.recorded_since:
        n = len(ctx.recorded_since)
        out.append(
            f"{n} {'invoice was' if n == 1 else 'invoices were'} recorded after the SAP "
            f"exports were made, so their GR counts as used: "
            f"{', '.join(ctx.recorded_since)}."
        )
    if gone := ctx.tracker.no_column:
        what = "that heading was" if len(gone) == 1 else "one of those headings was"
        out.append(
            f"The tracker has no column named {', '.join(gone)}, so AP works without it. If {what} "
            "renamed, change it back."
        )
    out += ctx.tracker.twice
    named_rows = [r for r in ctx.tracker.rows if not is_nameless(r)]
    used = [r for r in named_rows if r["_status"] in WAITING or ctx.is_late(r)]
    if named := _named([r for r in used if r["_ours"] and odd_amount(r)]):
        out.append(
            f"The tracker has no amount AP can read for {named}. It shows as 0.00 and is "
            "not matched. Correct the amount in the tracker."
        )
    if named := _named([r for r in used if r["_ours"] and odd_tax(r)]):
        out.append(
            f"AP cannot read the GST or QST of {named}, so it is not matched. Correct it in the "
            "tracker."
        )
    waiting = {po for d in m.decisions for po in d.pos}
    for po, r in ctx.gap_rows:
        if po not in waiting:
            continue
        out.append(
            f"{_named([r])} is recorded on PO {po} and may be a credit memo, but AP cannot read "
            "its amount. Nothing on that PO is certain until it is corrected in the tracker."
        )
    if named := _named([r for r in used if not r["_ours"]]):
        out.append(
            f"AP cannot read the Company of {named}, so it is not matched. Correct it in the "
            "tracker."
        )
    if named := _named([r for r in named_rows if r["_ours"] and odd_status(r)]):
        out.append(
            f"AP does not know the Status of {named}, so it is not matched. Correct it in the "
            "tracker."
        )
    return out


def _named(rows: list[dict]) -> str:
    """The first five by number and row, and how many more; empty without any."""
    named = ", ".join(
        f"{cell_text(r.get('Invoice #')).strip() or cell_text(r.get('Vendor Name')).strip()} "
        f"(row {r['_row']})"
        for r in rows[:5]
    )
    return named + (f" and {len(rows) - 5} more" if len(rows) > 5 else "")


def review(inp: EngineInput, progress: Callable[[str], None] | None = None) -> Review:
    say = progress or (lambda _: None)
    say("Reading the SAP exports")
    exports = load_exports(inp.exports)
    say("Reading the tracker")
    tracker = load_tracker(inp.tracker)
    with using(inp.setup):
        return build(inp, analyse(inp, exports, tracker, say), say)


def build(inp: EngineInput, run: Run, say: Callable[[str], None] = lambda _: None) -> Review:
    say("Putting it together")
    ctx, m = run.ctx, run.match
    ev = Evidence(m, run.ids)
    offered = inp.claude_suggestions
    if offered is not None:
        offered = list(ctx.rows_now.read(dict.fromkeys(offered)))
    maker = ChangeMaker(ctx, ev, ctx.tracker.letters, run.ids, offered)
    for d in m.decisions:
        stop_noted(ctx, d, m.gr_sugs)
    asked = maker.all(m.decisions, m.gr_sugs)
    for d in m.decisions:
        _hide_held(d, asked)
        _respect_wrong(ctx, d)
        _not_yet_ready(d)
    by_row = {d.row: d for d in m.decisions}
    for d in m.decisions:  # last, over every other step: see ``_stage``
        if d.noted and _stage_of(d, by_row) == "ready" and d.step.kind != "update":
            d.step = CHECK
    _say_held(m.decisions, asked)
    invoices = _invoices(run, asked)
    pos = _purchase_orders(run, ev, asked, invoices)
    shared = _shared(run, ev, pos)
    return Review(
        changes=asked.changes,
        checked=check_done(
            ctx,
            run.audit,
            run.audited,
            run.ledgers,
            {(c.key, c.row) for c in asked.changes},
            run.ids,
        ),
        pos=pos,
        prs=_purchase_requests(run, asked),
        files=_files(run),
        shared=shared,
        split_prs={num: q["pos"] for num, q in ctx.pr.items() if len(q["pos"]) > 1},
        invoices=invoices,
        news=news(ctx, run.previous, m.decisions, run.ids),
        held=unique(asked.held),
        warnings=run.warnings,
    )


# -- what a person has not seen, or has rejected, must not show through ----------------------------
def _hide_held(d: Decision, asked: Asked) -> None:
    refs = asked.held_refs.get(d.row)
    if not refs:
        return
    held_step = None
    if d.gr_unsure and d.gr_changed:  # only the GR was a suggestion: the tracker's answer stays
        check = Step("Check which invoice the GR is for", "check", d.requestor)
        held_step = next_step(d) if d.gr == "Yes" and d.status == "Pending" else check
        d.gr, d.gr_unsure, d.gr_changed = d.now_gr.strip() or "No", False, False
        d.flags = [f for f in d.flags if f != "Ready to Record"]
    d.notes = [
        n
        for n in d.notes
        if not (
            n.kind in ("possible", "possible_gr", "lead", "pr_swap")
            and (n.po in refs or n.ref in refs)
        )
    ]
    hidden = {"Possible PR/PO found", "PO on invoice"}
    if d.guess and hidden & set(d.flags):
        d.flags = ["No PO" if f in hidden else f for f in d.flags]
        d.prpo, d.gr, d.guess = "No", "No", False
        d.chase = [cell_text(d.item.row.get("Requestor"))]
        held_step = None  # without its PO there is no GR to check
    if "PR number may be wrong" in d.flags:
        d.flags.remove("PR number may be wrong")
    if "PO number looks wrong" not in d.flags:
        d.step = next_step(d)
        if held_step and d.step.what.startswith("Post the"):  # there is one, not told yet
            d.step = held_step


def _say_held(decisions: list[Decision], asked: Asked) -> None:
    """An invoice whose GR went to an older one says so also while that suggestion waits."""
    held = set(asked.held)
    by_row = {d.row: d for d in decisions}
    for d in decisions:
        old = by_row.get(d.item.given_to)
        if not old or update_key(old.invoice, old.vendor_id, "GR", "Yes") not in held:
            continue
        for n in d.notes:
            if n.kind == "claim_given":
                now = n.text.replace(
                    f"{SUGGESTED} {old.invoice}",
                    f"it will be suggested for {old.invoice} at Claude's next run",
                )
                for c in asked.changes:
                    if c.row == d.row:
                        c.why = c.why.replace(n.text, now)
                n.text = now


def _not_yet_ready(d: Decision) -> None:
    """An answer that rests on a suggestion makes nothing ready until a person accepts it."""
    if d.gr_unsure and d.gr_changed and "Ready to Record" in d.flags:
        d.flags.remove("Ready to Record")
    if d.guess and d.step.kind == "ok" and d.prpo_changed:
        number = d.prpo if d.prpo.startswith("PR") else f"PO {d.prpo}"
        d.step = Step(f"Confirm {number}", "check", d.requestor)


def _respect_wrong(ctx: Context, d: Decision) -> None:
    """An answer marked Wrong is not used as the next step either."""
    if d.prpo_changed and update_key(d.invoice, d.vendor_id, "PR/PO", d.prpo) in ctx.wrong:
        d.prpo_changed = False
    if d.gr_changed and update_key(d.invoice, d.vendor_id, "GR", d.gr) in ctx.wrong:
        d.gr_changed = False
        if d.gr == "Yes" and (d.step.kind == "ok" or d.gr_unsure):
            d.gr = d.now_gr.strip() or "No"
            d.flags = [f for f in d.flags if f != "Ready to Record"]
            if not d.no_vendor:
                d.step = Step("Check the GR, you marked Yes as wrong", "update")


# -- invoices --------------------
_APPROVAL = {
    "PO Pending Approval",
    "PR Pending Approval",
    "PR on Hold",
    "PR approved, no PO yet",
    "Replacement PR pending",
    "Replacement PO pending approval",
}
_NO_PO = {
    "No PO",
    "New PO Needed",
    "Part has no PO yet",
    "Possible PR/PO found",
    "PO on invoice",
    "PR cancelled",
    "PR not in exports",
    "Replacement PR needed",
    NOTED_REPLACEMENT,
}


def _stage(d: Decision, by_row: dict[int, Decision]) -> str:
    stage = _stage_of(d, by_row)
    return "no_po" if d.noted and stage == "ready" else stage


def _stage_of(d: Decision, by_row: dict[int, Decision], deep: int = 0) -> str:
    if d.no_vendor:
        return "vendor_setup"
    mate = None if d.item.guessed else d.item.netted_with
    if mate and mate["_row"] in by_row and deep < 2:  # a credit memo waits with its invoice
        return _stage_of(by_row[mate["_row"]], by_row, deep + 1)
    if d.step.kind == "ok":
        return "ready"
    if NO_AMOUNT in d.flags or ODD_TAX in d.flags:
        return "waiting_gr"
    if d.status == "Ready to Record" and not d.gr_changed and not d.prpo_changed:
        return "ready"  # the tracker is the record, and SAP does not say otherwise
    f = set(d.flags)
    if "New PO Needed" not in f and f & _APPROVAL:
        return "approval"
    return "no_po" if f & _NO_PO or not (d.pos or f - {"PO number looks wrong"}) else "waiting_gr"


def _title_flag(f: str) -> str:
    return " ".join(
        w[0].upper() + w[1:] if w not in ("on", "a", "with", "in", "the") else w for w in f.split()
    )


_NOTHING = {"", "N/A", "NA", "NO", "NONE", "-", "TBD"}


def _several(v) -> list[str]:
    """The values of a GL or WBS/Cost Center cell, written with slashes between them. The first GL
    goes with the first cost center, and so on: one that comes twice stays twice, and one that is
    N/A stays as "". A comma only counts with a space after it: it can be inside a number."""
    text = re.sub(r"(?<![^\s/,;])N/A(?![^\s/,;])", "NA", cell_text(v).strip(), flags=re.I)
    parts = [" ".join(p.split()) for p in re.split(r"[/;\n]|,\s", text.strip("/;, \n"))]
    parts = ["" if p.upper() in _NOTHING else p for p in parts]
    return parts if any(parts) else []


def _codings(number: str, po: dict) -> list[Coding]:
    """The coding of each line of a PO; lines with the same one are together."""
    out: dict[tuple, Coding] = {}
    for x in po["lines"]:
        what = x["gl"], x["wbs"], x["cost_center"]
        if any(what):
            one = out.setdefault(
                what, Coding(po=number, lines=[], gl=what[0], wbs=what[1], cost_center=what[2])
            )
            if x["line"] not in one.lines:
                one.lines.append(x["line"])
    return list(out.values())


def _recording(
    r: dict, pdf: Pdf | None, pos: dict[str, dict] | None = None, tax_gl: dict | None = None
) -> Recording | None:
    currency = cell_text(r.get("Currency")).strip()
    if r["_status"] not in WAITING:
        return None
    pos, tax_gl = pos or {}, tax_gl or {}
    numbers = unique(r["_cell"].pos)
    gl, cost = _several(r.get("GL")), _several(r.get("WBS/Cost Center"))
    coding = [c for n in numbers if n in pos for c in _codings(n, pos[n])]
    unlisted = [n for n in numbers if n not in pos]
    taxed = str(r.get("_cc")) == "1320" and currency.upper() == "CAD"
    return Recording(
        ready=r["_status"] == "Ready to Record",
        pos=numbers,
        gl=gl,
        cost=cost,
        taxes=[(t, money(r.get(t))) for t in ("Tax", "GST", "QST") if money(r.get(t))],
        missing=["currency"] * (not currency) + ["amount"] * odd_amount(r)
        + ["tax"] * odd_tax(r)
        + ["company"] * (not r["_ours"]),
        filed=pdf is not None and pdf.stage != "not_recorded",
        tax_parts=[
            TaxPart(kind=t, gl=tax_gl.get(t, ""), amount=money(r.get(t)))
            for t in ("GST", "QST") if taxed and money(r.get(t))
        ],
        coding=coding,
        unlisted=unlisted,
    )  # fmt: skip


def _tax_cells(r: dict, letters: dict[str, str]) -> TaxCells | None:
    currency = cell_text(r.get("Currency")).strip().upper()
    if r["_cc"] != 1320 or currency != "CAD" or not {"GST", "QST"} <= set(letters):
        return None
    return TaxCells(
        gst=read_money(r.get("GST")),
        qst=read_money(r.get("QST")),
        other=read_money(r.get("Tax")) or 0,
        gst_column=letters["GST"],
        qst_column=letters["QST"],
    )


def _unread(r: dict, d: Decision | None) -> str:
    """What has to be corrected in the tracker before anybody is asked for a GR or a PO."""
    if not r["_ours"]:
        return odd_company(r)
    if odd_status(r):
        return odd_status(r)
    if odd_amount(r):
        return "The tracker has no amount that AP can read."
    if odd_tax(r):
        return "AP cannot read the GST or QST in the tracker."
    note = d.note("wrong_currency") if d else None
    return note.text if note else ""


def _invoices(run: Run, asked: Asked) -> list[Invoice]:
    by_row = {d.row: d for d in run.match.decisions}
    shared = {p.item.row["_row"] for led in run.ledgers for p in led.parts}
    out = []
    for r in run.ctx.tracker.rows:
        d = by_row.get(r["_row"])
        cell = r["_cell"]
        paid = as_date(r.get("Payment Date"))
        numbers, flags, findings, step, who = unique(cell.pos + cell.prs), [], [], "", ""
        if r["_status"] == "N/A":
            stage = "na"
        elif d:
            stage = _stage(d, by_row)
            step, who = d.step.what, d.step.who
            own = d.note("needs_memo", "room_unsure", LEANS)  # what a person has to check first
            if stage == "ready" and d.step.kind != "ok" and not own:
                step, who = "Ready to record in SAP", ""
            if stage == "ready" or not who:
                who = "You"
            numbers = unique(numbers + d.pos)
            flags = [_title_flag(f) for f in d.flags if f != "Ready to Record"]
            # the stage and the next step say already that it has no vendor ID
            told = ("unsure_vendor",) if d.no_vendor else ()
            findings = [n.text for n in d.notes if n.kind not in told]
        elif r["_status"] == "Recorded":
            stage = "paid" if paid else "to_pay"
            if not paid:
                step, who = "Pay it in SAP", "You"
        elif r["_ours"]:  # a status that is none of the tracker's, so it was not matched
            stage, step, who = "waiting_gr", "Correct the status in the tracker", "You"
            flags, findings = ["Status Not Recognized"], [odd_status(r)]
        else:  # not one of our companies, so it was not matched
            stage = "vendor_setup" if r["_status"] == VENDOR_SETUP else "waiting_gr"
            step, who = "Correct the company in the tracker", "You"
            flags, findings = ["Company Not Readable"], [odd_company(r)]
        since = as_date(r.get("Date Received")) or as_date(r.get("Invoice Date"))
        open_ = stage not in ("paid", "na")
        pdf = run.audit.by_row.get(r["_row"])
        out.append(
            Invoice(
                id=run.ids[r["_row"]],
                row=r["_row"],
                company=str(r["_cc"] or ""),
                vendor_id=cell_text(r.get("Vendor ID")),
                vendor=cell_text(r.get("Vendor Name")).strip(),
                number=cell_text(r.get("Invoice #")).strip(),
                invoice_date=as_date(r.get("Invoice Date")),
                received=as_date(r.get("Date Received")),
                currency=(cell_text(r.get("Currency")).strip() or "USD").upper(),
                amount=money(r.get("Amount")),
                net=money(r.get("Amount")) if odd_tax(r) else r["_net"],
                requestor=cell_text(r.get("Requestor")).strip(),
                description=cell_text(r.get("Description")).strip(),
                prpo=cell_text(r.get("PR/PO")),
                gr=cell_text(r.get("GR")),
                stage=stage,
                next_step=step,
                waiting_on=who,
                days=max((run.ctx.today - since).days, 0) if since and open_ else None,
                date_recorded=as_date(r.get("Date Recorded")),
                payment_date=paid,
                paid_by=cell_text(r.get("Paid By")).strip(),
                notes=cell_text(r.get("Notes")).strip(),
                file_name=cell_text(r.get("File Name")).strip(),
                file_id=pdf.id if pdf else "",
                flags=flags,
                findings=findings,
                po_numbers=numbers,
                shared=r["_row"] in shared,
                doubt=run.ctx.doubt_on(r["_row"]),
                unread=_unread(r, d) if open_ and stage != "to_pay" else "",
                record=_recording(r, pdf, run.ctx.ex.po, run.ctx.setup.tax_gl),
                tax=_tax_cells(r, run.ctx.tracker.letters),
            )
        )
    return out


# -- purchase orders --------------------
_LANES = ["short", "low", "approval", "closed_wbs", "ok"]


def _purchase_orders(
    run: Run, ev: Evidence, asked: Asked, invoices: list[Invoice]
) -> list[PurchaseOrder]:
    ctx = run.ctx
    wanted = set(ctx.queue)
    for d in run.match.decisions:
        wanted |= set(d.pos)
    for c in asked.changes:
        wanted |= set(c.po_numbers)
    for led in run.ledgers:
        wanted |= set(led.pos) | set(led.coming_refs) | {g["po"] for g in led.misposted}
    for i in invoices:
        if i.stage not in ("paid", "na"):
            wanted |= set(i.po_numbers)
    for d in run.match.decisions:  # what replaces a PO on a closed WBS
        wanted |= set(parse_prpo(d.prpo).pos)

    # what the invoices on each PO found out about its room
    short, low, over = set(), {}, {}
    no_room = set()
    for d in run.match.decisions:
        if d.status not in WAITING:
            continue
        for n in d.notes:
            if n.kind in ("short_po", "nothing_left"):
                mine = {n.po} if n.po else set(d.pos)
                short |= mine
                no_room |= {(d.row, x) for x in mine}
            elif n.kind in ("running_low", "used_up"):
                low[n.po] = n.kind
            elif n.kind == "over_invoiced":
                over[n.po] = n.text
    ledgers = {po: led for led in run.ledgers for po in led.pos}
    # a group's shortage is one amount, on the PO that is short: the usable one with least room
    group_short = {}
    for led in run.ledgers:
        able = [x for x in led.pos if x in ctx.po and ctx.po[x]["usable"]]
        if led.short and able:
            on = min(able, key=lambda x: max(ctx.room_to_post(ctx.po[x]), 0))
            group_short[on] = led
    groups = {g.po: g for g in ctx.setup.cloud_groups}
    out = []
    for po in sorted(wanted):
        p = ctx.po.get(po)
        if not p:
            continue
        cur = p["currency"]
        queue = ctx.queue.get(po, [])
        left_after = round(ctx.val_left.get(po, p["left"]), 2) if queue else p["left"]
        led, group = ledgers.get(po), groups.get(po)
        note, lane = "", "ok"
        largest = max((n for _, n in queue), default=0)
        # a PO raised for one invoice is meant to be used up; low is for POs with earlier invoices
        used_up = bool(queue) and abs(left_after) <= CENT and p["I"] > CENT
        if ctx.closed(p["wbs"]):
            lane, note = "closed_wbs", _closed_note(ctx, p)
        elif not p["usable"]:
            lane, note = "approval", "No GR can be posted until it is approved."
        elif left_after < -tolerance(largest) or po in short:
            gap = fmt(-min(left_after, 0), cur)
            lane = "short"
            note = (
                f"{gap} short for the invoices waiting on it."
                if left_after < -CENT
                else "Not enough left for an invoice waiting on it."
            )
        elif po in group_short:
            lane = "short"
            note = f"{fmt(led.short, cur)} short for the GRs still to post."
            if led.coming:
                note += f" On the way: {'; '.join(led.coming)}."
        elif po in over:
            lane, note = "short", over[po]
        elif po in low or used_up or (led and led.low):
            lane = "low"
            if used_up or low.get(po) == "used_up":
                note = "Nothing is left after the waiting invoices."
            else:
                note = _room_note(left_after, largest) or "Little is left for the next invoice."
        elif queue:
            note = _room_note(left_after, largest)
        if p["closed_lines"] and lane != "closed_wbs":
            which = ", ".join(map(str, p["closed_lines"]))
            note = f"{note} Partly closed: line {which} is on a closed WBS and does not count."
        out.append(
            PurchaseOrder(
                number=po,
                company=str(p["company"]),
                vendor=p["vendor"],
                vendor_id=str(p["supplier"] or ""),
                status=status_words(p["status"]),
                usable=p["usable"],
                currency=cur,
                text=p["texts"],
                owner=ctx.owner_for(po, group.owner if group else ""),
                coding=group.coding
                if group and group.coding
                else " / ".join(x for x in (p["gl"], ctx.coding(po)) if x),
                delivery_date=p["delivery"],
                value=p["N"],
                received=p["D"],
                invoiced=p["I"],
                open_gr=p["open_gr"],
                left=p["left"],
                left_after=left_after,
                room=ctx.room_to_post(p),
                lane=lane,
                note=note.strip(),
                grs=ev.grs(po).docs,
                queue=[
                    Queued(invoice_id=run.ids[k], amount=n, fits=(k, po) not in no_room)
                    for k, n in queue
                ],
            )
        )
    out.sort(key=lambda x: (_LANES.index(x.lane), x.vendor.lower(), x.number))
    return out


def _room_note(left: float, one: float) -> str:
    """How many more invoices like the largest one waiting still fit."""
    if one <= CENT:
        return ""
    if left <= tolerance(one):
        return "Nothing is left after the waiting invoices."
    n = int((left + tolerance(one)) // one)
    if n == 0:
        return "Room for less than one more invoice."
    return f"Room for about {n} more {'invoice' if n == 1 else 'invoices'}."


def _closed_note(ctx: Context, p: dict) -> str:
    reps = replacements(ctx, p)
    if not reps:
        return "It is on a closed WBS and needs a new PR."
    if kept := noted_replacement(ctx, reps[0]):
        return f"It is on a closed WBS. {ctx.why_noted(kept)}"
    new = f"PO {reps[0]['pos'][0]}" if reps[0]["pos"] else f"PR {reps[0]['pr']}"
    return f"It is on a closed WBS. {new} replaces it."


def _purchase_requests(run: Run, asked: Asked) -> list[PurchaseRequest]:
    ctx = run.ctx
    waiting = [d for d in run.match.decisions if d.status in WAITING]
    named: dict[str, list[str]] = {}
    suggested: dict[str, list[str]] = {}
    for d in waiting:
        mine = parse_prpo(d.now_prpo).prs
        if d.prpo_changed and not d.guess:
            mine += parse_prpo(d.prpo).prs
        for num in unique(mine):
            named.setdefault(num, []).append(run.ids[d.row])
        for num in asked.suggested.get(d.row, ()):
            if num not in mine:
                suggested.setdefault(num, []).append(run.ids[d.row])
    coming = {x for led in run.ledgers for x in led.coming_refs}
    out = []
    for num, q in ctx.pr.items():
        ready = [
            x for x in q["unconverted"] if cell_text(x["Status of document"]).lower() == "approved"
        ]
        convert = bool(ready) and q["source"] == EXPORTS["rtp"]
        if not (convert or num in named or num in suggested or num in coming):
            continue
        amount = total(money(x["Total value"]) for x in ready) if convert else q["total"]
        notes = []
        if ctx.closed(q["wbs"]):
            notes.append("It is on a closed WBS: a replacement PR is needed.")
        if convert and not q["vendor"]:
            notes.append("No vendor yet: assign it first, or set it up if it is new.")
        if convert and q["pos"]:
            notes.append(f"Other lines are already on PO {', '.join(q['pos'])}.")
        elif convert and len(ready) < q["lines"]:
            notes.append(f"{len(ready)} of {q['lines']} lines are approved.")
        if convert and amount > 5000:
            notes.append("Over 5,000: the PO needs approval again.")
        dates = [as_date(x.get("Delivery Date")) for x in (ready if convert else [])]
        out.append(
            PurchaseRequest(
                number=num,
                company=str(q["company"]),
                vendor=q["vendor"],
                status=status_words("/".join(q["statuses"])),
                approved=bool(ready)
                or (bool(q["pos"]) and not q["unconverted"] and not _cancelled(q)),
                to_convert=convert,
                currency=q["currency"] or "USD",
                text=q["text"],
                owner=ctx.spelled(q["created_by"]),
                value=amount,
                delivery_date=min(filter(None, dates), default=None) or q["delivery"],
                po=", ".join(q["pos"]),
                note=" ".join(notes),
                invoice_ids=unique(named.get(num, [])),
                suggested_for=unique(suggested.get(num, [])),
            )
        )
    out.sort(
        key=lambda x: (
            not x.to_convert,
            "closed WBS" in x.note,
            not (x.invoice_ids or x.suggested_for),
            x.company,
            x.number,
        )
    )
    return out


# -- files and shared invoices --------------------
def _files(run: Run) -> list[FileIssue]:
    out = []
    for x in run.audit.issues:
        if x.key in run.ctx.wrong:
            continue
        kind, title = KINDS[x.label]
        out.append(
            FileIssue(
                key=x.key,
                invoice_id=run.ids[x.row["_row"]] if x.row else "",
                kind=kind,
                severity=("high", "medium", "low")[x.level],
                title=title,
                found=x.found,
                correct=x.correct,
                what_to_do=x.do,
                detail=x.detail,
                file_id=x.pdf.id if x.pdf else "",
                correct_name=x.correct_name,
                correct_folder=x.correct_folder,
            )
        )
    return out


def _shared(run: Run, ev: Evidence, pos: list[PurchaseOrder]) -> list[SharedInvoice]:
    ctx = run.ctx
    found: dict[int, SharedInvoice] = {}
    turns = []
    order = sorted(run.ledgers, key=lambda x: x.given)  # as in shared_ledgers
    for led in run.ledgers:
        for part in led.parts:
            r = part.item.row
            key = gr_request_key(part.item.number, led.vendor_id, led.key)
            mark = ctx.marks.get(key)
            if mark is None or mark.status != "wrong":  # Claude's run remembers it, no amount
                mark = Mark(status="wrong", at=dt.datetime.min) if key in ctx.wrong else None
            if mark and mark.is_about(part.billed, part.moved):
                continue
            inv = found.setdefault(
                r["_row"],
                SharedInvoice(
                    invoice_id=run.ids[r["_row"]],
                    period=month_words(part.period, as_date(r.get("Invoice Date"))),
                    currency=led.currency,
                    total=money(r.get("Amount")),
                    shares=[],
                    unassigned=[_line(x) for x in part.unassigned],
                ),
            )
            inv.shares.append(_share(ctx, ev, led, part, key))
            turn = order.index(led) if ctx.given_pos else 0
            when = part.date or dt.date.max
            turns.append(((turn, when, part.item.number), inv.shares[-1]))
    turns.sort(key=lambda x: x[0])
    where_to_post([share for _, share in turns], pos, ctx.given_pos)
    out = list(found.values())
    for inv in out:
        inv.shares.sort(key=lambda s: (s.to_post <= CENT, s.short <= CENT, -s.to_post, s.person))
    dates = {run.ids[r["_row"]]: as_date(r.get("Invoice Date")) for r in ctx.tracker.rows}
    out.sort(
        key=lambda x: (
            not any(s.to_post > CENT for s in x.shares),
            dates.get(x.invoice_id) or dt.date.max,
        )
    )
    return out


def _line(x: dict) -> ShareLine:
    return ShareLine(
        item=x["item"],
        account=x["account"],
        amount=x["amount"],
        page=x["page"] if isinstance(x["page"], int) else None,
        rule=x.get("rule"),
        from_po=x.get("from_po") or "",
    )


def _share(ctx: Context, ev: Evidence, led: Ledger, part, key: str) -> Share:
    cur, notes = led.currency, []
    if part.to_post > CENT:
        if led.short:
            has = f"only has room for {fmt(led.room, cur)}" if led.room > CENT else "is full"
            notes.append(
                f"The PO {has}. Raise it by {fmt(led.short, cur)} or raise a new PR, then post."
            )
            if led.coming:
                notes.append(f"On the way: {'; '.join(led.coming)}.")
        if led.blocked:
            notes.append(
                f"PO {', '.join(led.blocked)} is waiting for approval, so no GR can be "
                "posted on it yet."
            )
        mark, when = ctx.marks.get(key), as_date(ctx.emailed.get(key))
        if mark and mark.status == "emailed":
            when = mark.at.date() if mark.is_about(part.billed, part.moved) else None
        elif part.moved:
            when = None  # that email may have had another amount
        if when:
            notes.append(f"Emailed on {fmt_date(when)}, not posted yet.")
    elif part.short > CENT:
        notes.append(f"{fmt(part.short, cur)} short, within the tolerance.")
    if led.missing:
        notes.append(f"PO {', '.join(led.missing)} is not in today's PO list.")
    if part.over > CENT:
        notes.append(f"The existing GR is {fmt(part.over, cur)} over the bill.")
    notes += part.notes
    for g in led.misposted:
        if g["row"] == part.item.row["_row"]:
            notes.append(
                f"To reverse: {g['amounts']}, posted on PO {g['po']} ({g['where']}) on "
                f"{fmt_date(g['date'])} for this invoice."
            )
    grs = []
    how = {
        "reference": "names this invoice",
        "month": "names this month",
        "amount": "equals the bill",
        "batch": "one GR for several invoices",
        "only one": "the only invoice waiting",
    }
    for u in part.grs:
        if u.amount <= CENT or not u.piece.receipt:
            continue
        x = u.piece.receipt
        grs.append(
            GrDoc(
                doc=x.doc,
                date=x.date,
                reference=x.reference,
                amount=u.amount,
                currency=x.currency,
                posted_by=ev._who(x),
                text=x.text,
                counts_for=ev.ids[part.item.row["_row"]],
                counts_label=f"{part.item.number}, {how.get(u.how, 'oldest invoice first')}",
            )
        )
    usable = [po for po in led.pos if po in ctx.po and ctx.room_to_post(ctx.po[po]) > CENT]
    return Share(
        key=key,
        person=led.owner,
        group=led.key,
        pos=unique(usable + led.pos),  # the one to post on first
        coding=led.coding,
        lines=[_line(x) for x in part.lines],
        billed=part.billed,
        grs=grs,
        existing_gr=part.existing,
        to_post=part.to_post,
        over=part.over,
        room=led.room,
        short=led.short if part.to_post > CENT else 0,
        moved=part.moved,
        doubt=ctx.doubt_on(part.item.row["_row"], led.pos) if part.to_post > CENT else "",
        notes=notes,
    )


__all__ = ["analyse", "build", "review"]
