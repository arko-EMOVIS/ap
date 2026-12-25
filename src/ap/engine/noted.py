"""A PO or PR with a note is not suggested (Arko, December 2026).

The matching runs as if there were no notes, and only then is what a noted number stands behind
taken away. So a note never makes another answer: nothing moves up, no other invoice gets its GR,
and what was unsure stays so."""

from __future__ import annotations

from .candidates import Candidate
from .context import Context, Note
from .decisions import NOTED_REPLACEMENT, Decision, Step, next_step
from .notation import parse_prpo
from .util import cell_text, unique

_OFFERS = ("possible", "possible_gr", "lead", "pr_swap")
_FOUND = {"Possible PR/PO found", "PO on invoice", "New PO Needed"}


def stop_noted(ctx: Context, d: Decision, gr_sugs: dict[int, list[Candidate]]) -> None:
    if not ctx.noted:
        return
    r = d.item.row
    # a PR with a note speaks for the PO it became, when the PR is what is printed on the invoice or
    # what replaces a PO on a closed WBS
    instead = {c.ref for c in d.candidates if any(w.startswith("it replaces PO") for w in c.why)}
    by_pr = {
        po: pr for pr in ctx.noted if pr in ctx.pr and ctx.stops(pr, r)
        for po in ctx.pr[pr]["pos"]
        if (pr in d.item.pdf_refs or po in instead) and po not in r["_cell"].pos
    }  # fmt: skip

    def note_on(ref: str) -> str:
        return ref if ctx.stops(ref, r) else by_pr.get(ref, "")

    stopped = [note_on(c.ref) for c in d.candidates if c.confidence != "Low"]
    grs = gr_sugs.get(d.row, [])
    stopped += [note_on(c.ref) for c in grs]
    d.candidates = [c for c in d.candidates if not note_on(c.ref)]
    cell = parse_prpo(d.prpo)
    taken = {x for x in (*cell.pos, *cell.prs, *d.pos) if note_on(x)}
    for n in d.notes:  # the PR that brought the replacement may be the one with the note
        if n.kind == "closed" and n.ref and ctx.stops(n.ref, r):
            taken.add(n.ref)
    stopped += [note_on(x) for x in taken]
    if taken or (grs and note_on(grs[0].ref)):  # then the GR of the next best is no answer either
        grs = [c for c in grs if c.ref in d.pos]
    if d.row in gr_sugs:
        gr_sugs[d.row] = [c for c in grs if not note_on(c.ref)]
    if taken:
        _take_away(ctx, d, taken)
    d.notes = [n for n in d.notes if not (n.kind in _OFFERS and (note_on(n.po) or note_on(n.ref)))]
    for n in d.notes:
        if n.kind == "typo":
            n.text = _typo(ctx, d, n)
    for ref in unique(x for x in stopped if x):
        if not any(ctx.why_noted(ref) in n.text for n in d.notes):
            d.notes.append(Note("noted", ctx.why_noted(ref), po=ref))


def _take_away(ctx: Context, d: Decision, taken: set[str]) -> None:
    """The answer stands on a number with a note: the tracker's cells stay as they are."""
    d.prpo, d.prpo_changed = d.now_prpo, False
    closed = [
        n for n in d.notes
        if n.kind == "closed" and n.ref and taken & {n.ref, *ctx.pr[n.ref]["pos"]}
    ]  # fmt: skip
    if closed and not taken & set(d.pos):  # that the old PO's GR does not count is a fact
        for n in closed:
            n.text = f"PO {n.po} is on a closed WBS and must be replaced."
        d.flags = [f for f in d.flags if not f.startswith("Replacement ")] + [NOTED_REPLACEMENT]
        d.step = next_step(d)
        return
    d.pos = [x for x in d.pos if x not in taken]
    d.gr, d.gr_changed = d.now_gr.strip() or "No", False
    d.guess = d.gr_unsure = d.room_unsure = False
    if d.item.row["_cell"].kind in ("none", "other"):
        d.flags = unique("No PO" if f in _FOUND else f for f in d.flags)
        d.notes = [n for n in d.notes if n.kind != "possible" and n.kind != "possible_gr"]
        d.chase = [cell_text(d.item.row.get("Requestor"))]
        d.step = next_step(d)
        return
    d.notes = [n for n in d.notes if n.kind in ("typo", "pdf") or n.po not in taken]
    d.flags = [f for f in d.flags if f not in ("Ready to Record", "PR number may be wrong")]
    d.step = next_step(d)
    if d.step.kind == "ok" or not (d.pos or d.item.prs or "PO number looks wrong" in d.flags):
        d.step = Step("Check the PR/PO in the tracker", "check", "You")


def _typo(ctx: Context, d: Decision, n: Note) -> str:
    """What a mistyped number may be, without the numbers that have a note."""
    for bad, fixes in d.item.typos.items():
        if n.text.startswith(f"{bad} ") and any(ctx.stops(x, d.item.row) for x in fixes):
            left = [x for x in fixes if not ctx.stops(x, d.item.row)]
            like = f" It looks like {' or '.join(left)}." if left else ""
            why = " ".join(ctx.why_noted(x) for x in fixes if x not in left)
            return f"{bad} is not a PO number.{like} {why}"
    return n.text
