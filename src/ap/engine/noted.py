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

CHECK = Step("Check the PR/PO in the tracker", "check", "You")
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
    # none of it is ready to record, whatever the tracker says (``result.build``)
    d.noted = bool(taken) or (any(stopped) and not cell.pos and not cell.prs)
    d.notes = [n for n in d.notes if not (n.kind in _OFFERS and (note_on(n.po) or note_on(n.ref)))]
    for n in d.notes:
        if n.kind == "typo":
            n.text = _typo(ctx, d, n)
    for ref in unique(x for x in stopped if x):
        if not any(ctx.why_noted(ref) in n.text for n in d.notes):
            d.notes.append(Note("noted", ctx.why_noted(ref), po=ref))


def _take_away(ctx: Context, d: Decision, taken: set[str]) -> None:
    """The answer stands on a number with a note: that part of the cell stays as the tracker has
    it."""
    d.prpo = _cell(ctx, d, taken)
    d.prpo_changed = d.prpo != d.now_prpo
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
    # that there is no GR for a Yes in the tracker stays true without the number
    if not (d.gr == "No" and d.gr_changed and not d.guess and not d.gr_unsure):
        d.gr, d.gr_changed = d.now_gr.strip() or "No", False
    d.guess, d.gr_unsure, d.room_unsure = d.guess and d.prpo_changed, False, False
    if d.item.row["_cell"].kind in ("none", "other"):
        d.flags = unique("No PO" if f in _FOUND else f for f in d.flags)
        d.notes = [n for n in d.notes if n.kind != "possible" and n.kind != "possible_gr"]
        d.chase = [cell_text(d.item.row.get("Requestor"))]
        d.step = next_step(d)
        return
    d.notes = [n for n in d.notes if n.kind in ("typo", "pdf") or n.po not in taken]
    gone = {"Ready to Record", "PR number may be wrong"}
    if not d.note("closed"):  # it was the noted number that is on a closed WBS
        gone |= {"PO on closed WBS"} | {f for f in d.flags if f.startswith("Replacement ")}
    d.flags = [f for f in d.flags if f not in gone]
    d.step = next_step(d)
    if not (d.pos or d.item.prs or "PO number looks wrong" in d.flags):
        d.step = CHECK


def _cell(ctx: Context, d: Decision, taken: set[str]) -> str:
    """The PR/PO cell as it should read, with the tracker's own number again wherever the new one
    stands on a noted one. The tracker's whole cell when that leaves nothing else to change, or
    when a number has no place in the tracker."""
    was, new = parse_prpo(d.now_prpo), parse_prpo(d.prpo)
    old_of: dict[str, list[str]] = {}  # a replacement: the closed POs it takes the place of
    came_by: dict[str, str] = {}  # and the PR that says so
    for n in d.notes:
        if n.kind == "closed" and n.ref:
            for x in (*ctx.pr[n.ref]["pos"][:1], n.ref):
                old_of.setdefault(x, []).append(n.po)
                came_by[x] = n.ref

    def own(ref: str) -> list[str]:
        """What the tracker has for it."""
        if ref in was.pos:
            return [ref + ("-PA" if ref in was.pa else "")]
        if ref in was.prs:
            return [f"PR {ref}"]
        bad = [x for x, fixes in d.item.typos.items() if fixes[:1] == [ref]]
        return bad or [f"PR {x}" for x in was.prs if x in ctx.pr and ref in ctx.pr[x]["pos"]]

    pos, prs = [], []
    for ref in (*new.pos, *new.prs):
        olds = [] if ref in (*was.pos, *was.prs) else old_of.get(ref, [])
        text = f"PR {ref}" if ref in new.prs else ref + ("-PA" if ref in new.pa else "")
        parts = [text]
        if taken & {ref, *olds, *([came_by[ref]] if olds else [])}:
            parts = [x for o in olds or [ref] for x in own(o)]
            if not parts:
                return d.now_prpo
        for x in parts:
            (prs if x.startswith("PR") else pos).append(x)
    pos += [x for x in new.malformed if x not in pos]
    out = (", " if len(pos) > 2 else "/").join(unique(pos + prs)) + ("/ " if was.needs_more else "")
    now = parse_prpo(out)
    same = all(
        set(getattr(now, k)) == set(getattr(was, k)) for k in ("pos", "prs", "pa", "malformed")
    )
    return d.now_prpo if same else out


def _typo(ctx: Context, d: Decision, n: Note) -> str:
    """What a mistyped number may be, without the numbers that have a note."""
    for bad, fixes in d.item.typos.items():
        if n.text.startswith(f"{bad} ") and any(ctx.stops(x, d.item.row) for x in fixes):
            left = [x for x in fixes if not ctx.stops(x, d.item.row)]
            like = f" It looks like {' or '.join(left)}." if left else ""
            why = " ".join(ctx.why_noted(x) for x in fixes if x not in left)
            return f"{bad} is not a PO number.{like} {why}"
    return n.text
