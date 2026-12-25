"""The tracker cells to change: the sure ones, and the suggestions to check first."""

from __future__ import annotations

from dataclasses import dataclass, field, replace

from ap.model import Change

from .candidates import PRINTED, Candidate
from .context import Context
from .decisions import Decision, Step, next_step
from .evidence import Evidence
from .notation import add_to_cell, norm_cell, parse_prpo, update_key
from .shared import NO_RECEPTOR
from .util import fmt, fmt_date, unique


@dataclass
class Asked:
    """The changes, and what is not shown."""

    changes: list[Change] = field(default_factory=list)
    held: list[str] = field(default_factory=list)  # suggestions Claude's run did not offer
    held_refs: dict[int, set[str]] = field(default_factory=dict)  # row -> their numbers
    suggested: dict[int, set[str]] = field(default_factory=dict)  # row -> numbers shown


# what the change itself puts right
_SETTLED = {
    "PO number looks wrong",
    "PR number may be wrong",
    "PO on invoice",
    "Possible PR/PO found",
}


def _refs(cell: str) -> list[str]:
    c = parse_prpo(cell)
    return c.pos + c.prs


def _doubts(d: Decision) -> str:
    """Every reason why the GR is only a suggestion."""
    kinds = ("unsure_currency", "unsure_vendor", "claim_unsure", "room_unsure")
    return " ".join(unique(n.text for k in kinds for n in d.notes if n.kind == k))


class ChangeMaker:
    def __init__(
        self,
        ctx: Context,
        ev: Evidence,
        letters: dict[str, str],
        ids: dict[int, str],
        offered: list[str] | None,
    ):
        self.ctx, self.ev, self.letters, self.ids = ctx, ev, letters, ids
        self.offered = None if offered is None else set(offered)

    def all(self, decisions: list[Decision], gr_sugs: dict[int, list[Candidate]]) -> Asked:
        out = Asked()
        sure, maybe, seen = [], [], set()
        for d in sorted(decisions, key=lambda d: d.row):
            refused = False  # the suggested PO is not shown, so its GR is not either
            for change, ref in self._one(d, gr_sugs.get(d.row, [])):
                at = (change.key, d.row)
                stands_on_it = d.guess and change.field == "GR" and change.to == d.gr
                if refused and stands_on_it:
                    continue
                key = change.key
                if change.title == "GR on Another PO":  # it comes, and goes, with its GR
                    key = update_key(d.invoice, d.vendor_id, "GR", f"Yes (GR on {ref})")
                    if key in self.ctx.wrong:
                        continue
                hidden = self.offered is not None and key not in self.offered
                if d.guess and change.field == "PR/PO" and change.to == d.prpo:
                    refused = change.key in self.ctx.wrong or hidden
                if change.key in self.ctx.wrong or at in seen:
                    continue
                seen.add(at)
                if change.sure:
                    sure.append(change)
                elif hidden:
                    out.held.append(key)
                    out.held_refs.setdefault(d.row, set()).add(ref)
                else:
                    maybe.append(change)
                    out.suggested.setdefault(d.row, set()).add(ref)
        out.changes = sure + maybe
        return out

    def _one(self, d: Decision, gr_sugs: list[Candidate]):
        if d.prpo_changed:
            yield self._prpo(d), (_refs(d.prpo) or [""])[-1]
        if d.gr_changed:
            yield self._gr(d), (_refs(d.prpo) or [""])[-1]
        if not d.is_pending:
            return
        for c in d.candidates:
            to = add_to_cell(d.prpo or "", c.notation)
            if c.confidence != "Low" and not c.used_up and norm_cell(to) != norm_cell(d.prpo):
                yield self._prpo_suggestion(d, c, to), c.ref
        for c in gr_sugs:
            if c.ref not in d.pos:
                yield self._other_po(d, c), c.ref
            yield self._gr_suggestion(d, c), c.ref

    def _change(self, d: Decision, field_: str, value: str, **more) -> Change:
        now = d.now_prpo if field_ == "PR/PO" else d.now_gr
        return Change(
            key=update_key(d.invoice, d.vendor_id, field_, value),
            invoice_id=self.ids[d.row],
            field=field_,
            column=self.letters.get(field_, ""),
            row=d.row,
            now=now,
            **more,
        )

    def _printed(self, d: Decision, refs: list[str], words: set[str] = frozenset()) -> str:
        """The number, or the words, read on the invoice's PDF."""
        on_pdf = [x[0] for x in self.ctx.splits.get(d.item.number, [])]
        for ref in refs:
            if ref in on_pdf:
                return ref
        read = self.ctx.keywords.get(d.item.number, "").split()
        return " ".join(w for w in read if w.strip(".,;:()").lower() in words)

    # -- PR/PO ----------------------------------------------------------------------------------
    def _prpo(self, d: Decision) -> Change:
        was, now = _refs(d.now_prpo), _refs(d.prpo)
        new = [x for x in now if x not in was] or now
        title, note = self._prpo_title(d, was)
        checks = []
        if d.item.split and len(d.pos) > 1:
            checks = self.ev.gr_checks(d, [])
        else:
            for ref in new[:3]:
                top = next((c for c in d.candidates if c.ref == ref), None)
                words = top.words if top else set()
                checks += self.ev.ref_checks(d, ref, words, suggested=d.guess and bool(top))
        top = next((c for c in d.candidates if c.ref in new), None) if d.guess else None
        why = note.text if note else (d.notes[0].text if d.notes else "SAP says otherwise.")
        # the GR a suggested PO stands on, so its proof is there too
        got = self._unused(top.ref) if top and top.type == "PO" and d.gr == "Yes" else []
        return self._change(
            d,
            "PR/PO",
            d.prpo,
            to=d.prpo,
            title=title,
            why=why,
            next=self.after(d),
            sure=not d.guess and not d.room_unsure,
            confidence=d.confidence,
            checks=checks,
            po_numbers=now or was,
            gr_docs=unique(x.doc for x in got),
            printed=self._printed(d, new, (top.pdf_words or top.words) if top else set()),
        )

    def _prpo_title(self, d: Decision, was: list[str]):
        f = set(d.flags)
        note = d.note("typo")
        if d.noted:  # only a part of the cell changes, and not the one these two are about
            left = parse_prpo(d.prpo).malformed
            fixed = [x for x in parse_prpo(d.now_prpo).malformed if x not in left]
            says = tuple(f"{x} " for x in fixed)
            note = next((n for n in d.notes if n.kind == "typo" and n.text.startswith(says)), None)
            f -= {"PO on closed WBS"} | (set() if note else {"PO number looks wrong"})
        if "PO on invoice" in f:
            return "PO Printed on Invoice", d.note("possible")
        if "Possible PR/PO found" in f:
            return "Possible PR" if d.prpo.startswith("PR") else "Possible PO", d.note("possible")
        if "PR number may be wrong" in f:
            return "PR Number May Be Wrong", d.note("pr_swap")
        if "PO number looks wrong" in f:
            return "Mistyped PO Number", note
        if "PO on closed WBS" in f:
            return "PO Replaced", d.note("closed")
        if became := d.note("pr_became", "pr_partly"):
            if (
                became.kind == "pr_became"
                and any(x in was for x in (became.ref,))
                and became.po not in was
            ):
                return "PR Became a PO", became
        if differs := d.note("split_differs", "cloud_extra_po"):
            return "Other POs on the Invoice", differs
        if given := d.note("line_given"):
            return "Line Given to Another PO", given
        if d.prpo.rstrip().endswith("/"):
            return "PO Not Enough", d.note("nothing_left", "short_po", "possible")
        cell = d.item.row["_cell"]
        if cell.pa and "-PA" not in d.prpo:
            return "PO Approved", d.note("approved")
        if "-PA" in d.prpo and not cell.pa:
            return "PO Not Approved Yet", d.note("not_approved")
        if cell.kind == "other" or d.note("not_a_number"):
            return "Not a PR or PO Number", d.note("not_a_number")
        if cell.needs_more:
            return "PO Has Room", d.note("covered", "running_low", "used_up", "no_gr")
        return "PR/PO Written Another Way", None if became is None else became

    # -- GR ----------------------------------------------------------------------------------------
    def _gr(self, d: Decision) -> Change:
        got = self.ev.counted(d) if d.gr in ("Yes", "Partial") else []
        if d.guess and not d.pos and d.candidates:  # it stands on the suggested PO
            c = d.candidates[0]
            got = [(x, x.amount) for x in self._unused(c.ref)]
            checks = self.ev.ref_checks(d, c.ref, c.words, suggested=True)
        else:
            checks = self.ev.gr_checks(d, got)
        title, why = self._gr_title(d, got)
        return self._change(
            d,
            "GR",
            d.gr,
            to=d.gr,
            title=title,
            why=why,
            next=self.after(d),
            sure=not d.guess and not d.gr_unsure,
            confidence=d.confidence,
            checks=checks,
            po_numbers=unique(d.pos + _refs(d.prpo)),
            gr_docs=unique(x.doc for x, _ in got),
        )

    def _unused(self, po: str):
        """The GR lines on a PO that count for no invoice yet, newest first."""
        docs = {(g.doc, g.amount) for g in self.ev.grs(po).docs if g.counts_label == "Not used yet"}
        return [x for x in self.ctx.ex.receipts.get(po, []) if (x.doc, x.amount) in docs]

    def _posted(self, got) -> str:
        """'Marcus Hale posted a GR of $3,960.00 on PO 4500123456 on 12/20/2026.'"""
        if not got:
            return ""
        if len(got) == 1:
            x, counted = got[0]
            text = (
                f"{self.ev._who(x) or 'Someone'} posted a GR of {fmt(x.amount, x.currency)} on "
                f"PO {x.po} on {fmt_date(x.date)}"
            )
            if x.amount - counted > 0.005:
                return f"{text}. {fmt(counted, x.currency)} of it counts for this invoice."
            return text + "."
        last = max(got, key=lambda g: g[0].date or self.ctx.today)[0]
        amount = fmt(sum(a for _, a in got), last.currency)
        return (
            f"{len(got)} GRs count for this invoice, {amount} together. The last was posted "
            f"on {fmt_date(last.date)}."
        )

    def _gr_title(self, d: Decision, got) -> tuple[str, str]:
        f = set(d.flags)
        posted = self._posted(got)
        said = d.note(
            "unsure_currency", "unsure_vendor", "claim_unsure", "split_sum", "claim_only_one",
            "claim_batch", "claim_no_match", "claim_other", "claim_given",
        )  # fmt: skip
        if d.gr == "Yes":
            title = "GR Completed" if d.now_gr.strip().lower() == "partial" else "GR Posted"
            if d.guess:
                po = (d.pos or [c.ref for c in d.candidates] or [""])[0]
                covers = f"The unused GR on PO {po} covers the invoice, if this is its PO."
                return "GR May Belong Here", covers
            if d.gr_unsure:
                return "GR May Belong Here", f"{posted} {_doubts(d) or said.text}".strip()
            if d.item.row["_net"] < 0:
                note = d.note("credit_ok")
                return "GR Reversed", note.text if note else ""
            note = said or d.note("covered")
            if said:
                return title, f"{posted} {said.text}".strip()
            return title, posted or (note.text if note else "The unused GR covers the invoice.")
        if d.gr == "N/A":
            return "No GR Needed", "The invoice has no PO, so no GR is posted for it."
        if d.gr == "Partial":
            if said and said.kind in ("claim_batch", "claim_only_one") and "New PO Needed" in f:
                said = None
            missing = said or d.note(
                "recent_gr",
                "short_po",
                "partial_gr",
                "split_short",
                "covered_part",
                "credit_part",
                "po_missing",
                "wrong_company",
                "wrong_supplier",
                "wrong_currency",
            )
            text = missing.text if missing else "The GR covers only a part of the invoice."
            if d.gr_unsure:
                text = _doubts(d) or text
            title = "GR May Belong Here" if d.gr_unsure else "GR Covers Part"
            return title, f"{posted} {text}".strip() if len(got) == 1 else text
        if "PO on closed WBS" in f:
            return "GR Does Not Count", d.note("closed").text + " Its GR does not count."
        note = said or d.note(
            "not_approved",
            "nothing_left",
            "older_first",
            "over_invoiced",
            "no_gr",
            "credit_none",
            "gr_na",
            "pr_waiting",
            "pr_convert",
            "pr_missing",
            "pr_cancelled",
            "nothing",
            "used_up_match",
        )
        title = "GR Cannot Be Posted Yet" if "PO Pending Approval" in f else "No GR in SAP"
        return title, note.text if note else "No unused GR counts for this invoice."

    # -- suggestions --------------------
    def _prpo_suggestion(self, d: Decision, c: Candidate, to: str) -> Change:
        title = "PO Printed on Invoice" if c.score >= PRINTED else f"Possible {c.type}"
        if to != c.notation:
            title = f"{c.type} for the Rest"
        if c.type == "PR":
            then = "Then the PR still has to become an approved PO."
        elif not c.usable:
            then = "Then the PO still needs approval."
        elif (c.open_gr or 0) >= d.net - 0.005 and d.net > 0 and d.no_vendor:
            then = "Its unused GR covers the invoice. The vendor still needs to be set up in SAP."
        elif (c.open_gr or 0) >= d.net - 0.005 and d.net > 0:
            then = "Its unused GR covers the invoice, so it is then ready to record."
        else:
            then = f"Then {self.ctx.spelled(c.receptor.split(',')[0]) or 'the owner'} posts the GR."
        return self._change(
            d,
            "PR/PO",
            to,
            to=to,
            title=title,
            why=_sentence(c),
            next=then,
            sure=False,
            confidence=c.confidence,
            checks=self.ev.ref_checks(d, c.ref, c.words, suggested=True),
            po_numbers=unique(_refs(to)),
            printed=self._printed(d, [c.ref], c.pdf_words),
        )

    def _other_po(self, d: Decision, c: Candidate) -> Change:
        """The GR sits on another PO: the PR/PO cell changes with the GR cell."""
        return self._change(
            d,
            "PR/PO",
            c.notation,
            to=c.notation,
            title="GR on Another PO",
            why=_sentence(c),
            next="Then its GR covers the invoice: change the GR to Yes too.",
            sure=False,
            confidence=c.confidence,
            checks=self._suggested_gr_checks(d, c, self._unused(c.ref)),
            po_numbers=[c.ref],
            gr_docs=unique(x.doc for x in self._unused(c.ref)),
        )

    def _gr_suggestion(self, d: Decision, c: Candidate) -> Change:
        got = self._unused(c.ref) if c.source == "other" else self.ctx.ex.receipts.get(c.ref, [])
        if c.source == "own":
            got = [x for x in got if abs(x.amount - c.value) < 0.005][-1:]
        then = "Then it is ready to record."
        if c.ref not in d.pos:
            then = f"With the PR/PO changed to {c.ref}, it is ready to record."
        if d.no_vendor:
            then = "Then the vendor still needs to be set up in SAP."
        return self._change(
            d,
            "GR",
            f"Yes (GR on {c.ref})",
            to="Yes",
            title="GR May Belong Here",
            why=_sentence(c),
            next=then,
            sure=False,
            confidence=c.confidence,
            checks=self._suggested_gr_checks(d, c, got),
            po_numbers=[c.ref],
            gr_docs=unique(x.doc for x in got),
        )

    def _suggested_gr_checks(self, d: Decision, c: Candidate, got):
        from .evidence import _reference

        out = self.ev.ref_checks(d, c.ref, c.words, suggested=c.source == "other")
        if got:
            out.insert(1, _reference(d.item.number, got))
        out.insert(
            2 if got else 1,
            self.ev._gr_amount(self.ev.amount_label(d.item.row), d.net, c.value, d.currency),
        )
        return out

    # -- what comes after --------------------
    @staticmethod
    def after(d: Decision) -> str:
        """The next step once this change is in the tracker."""
        rest = [f for f in d.flags if f not in _SETTLED]
        if len(rest) == len(d.flags) or not d.prpo_changed:
            return next_sentence(d.step)
        if d.prpo.startswith("PR") and not d.pos:
            return "Then the PR still has to become an approved PO."
        return next_sentence(next_step(replace(d, flags=rest)))


def _sentence(c: Candidate) -> str:
    if c.type == "GR":
        text = f"PO {c.ref} has an unused GR: {c.reason}."
        return text.replace(": the unused GR on this PO equals", ", and it equals")
    return f"{c.type} {c.ref}: {c.reason}."


def next_sentence(s: Step) -> str:
    if not s.who or s.kind in ("ok", "update", "vendor"):
        return s.what + "."
    if s.who == NO_RECEPTOR:
        return f"{s.what}. SAP does not say who receives this PO."
    first = s.what[0].lower() + s.what[1:]
    if s.kind == "check":
        return f"{s.what}. {s.who} may know."
    who = " and ".join(s.who.rsplit(", ", 1))
    return f"Ask {who} to {first}."
