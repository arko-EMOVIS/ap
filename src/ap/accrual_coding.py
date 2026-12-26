"""Accrual: the GL and the WBS or cost center of an invoice, with the reason (docs/ACCRUAL.md,
"Where the coding comes from").

Every source is asked, in the order of that table. The first that answers is selected and the
others stay as choices. A source that knows several codings and not which one stops the search:
then nothing is selected, and a person chooses.
"""

from __future__ import annotations

import datetime as dt
import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field

from ap.accrual_model import AccrualCoding, CodingOption, EarlierAccrual, Match, Source
from ap.duplicates import plain_number
from ap.engine.candidates import _belongs_elsewhere, _cancelled, noted_replacement, replacements
from ap.engine.notation import parse_prpo
from ap.engine.result import Run, _codings, _several
from ap.engine.util import (
    CENT,
    as_date,
    cell_text,
    currency,
    is_po,
    money,
    same_vendor_name,
    unique,
)
from ap.model import Review

ORDER: list[Match] = ["Matched", "Likely", "Check", "No Match"]
YEAR = dt.timedelta(days=365)
LAST = 3  # how many of the vendor's earlier invoices have to agree


def worst(*matches: Match) -> Match:
    return max(matches, key=ORDER.index)


_PREFIX = re.compile(r"^(?:CC|Cost\s+Center|WBS(?:\s+Element)?)[\s:]+", re.I)


def _bare(text: str) -> str:
    """Without the word that says what it is: "WBS 1279-900100" and "CC E999999001"."""
    return _PREFIX.sub("", text.strip()).strip()


def _is_wbs(text: str) -> bool:
    """A WBS starts with its company."""
    return bool(re.match(r"\d{4}-", text))


def cost_of(text: str) -> tuple[str, str]:
    """(WBS, cost center)."""
    text = _bare(text)
    return (text, "") if _is_wbs(text) else ("", text)


def coding_of(gl: str = "", wbs: str = "", cost_center: str = "") -> AccrualCoding:
    """A WBS that is written as the cost center counts as the WBS, unless there is another one."""
    gl, wbs, cost_center = gl.strip(), _bare(wbs), _bare(cost_center)
    if _is_wbs(cost_center) and wbs in ("", cost_center):
        wbs, cost_center = cost_center, ""
    return AccrualCoding(
        gl=gl.lstrip("0") if gl.isdigit() else gl, wbs=wbs, cost_center=cost_center
    )


def typed_coding(text: str) -> AccrualCoding | None:
    """A coding as Settings, Matching has it: "69990000 / 1279-900100-1" or "… / CC E999999001"."""
    parts = [p.strip() for p in text.split(" / ") if p.strip()]
    if not parts:
        return None
    gl = parts[0] if re.fullmatch(r"\d+", parts[0]) else ""
    rest = [cost_of(p) for p in parts[1 if gl else 0 :]]
    return coding_of(
        gl, next((w for w, _ in rest if w), ""), next((c for _, c in rest if c), "")
    )


def complete(c: AccrualCoding) -> bool:
    return bool(c.gl and (c.wbs or c.cost_center))


def same(a: AccrualCoding, b: AccrualCoding) -> bool:
    """The tracker has one cell for the WBS or the cost center; SAP's PO can have both."""
    if a.gl != b.gl:
        return False
    if a.wbs and b.wbs:
        return a.wbs == b.wbs
    return a.cost_center == b.cost_center and bool(a.cost_center or a.wbs == b.wbs)


def cost_name(c: AccrualCoding) -> str:
    return "WBS" if c.wbs else "cost center"


def _words(text: str) -> set[str]:
    return set(re.findall(r"[^\W_]+", text.casefold()))


def _list(items: list[str]) -> str:
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}"


@dataclass
class Need:
    """One line of an invoice that needs a coding."""

    row: dict  # the tracker's
    invoice_id: str
    refs: list[str]  # its POs and PRs
    net: float  # before GST and QST, to find the PO's line with this amount
    part: bool = False  # a part of a shared invoice: only its own PO and the settings say
    setting: str = ""  # the coding in Settings, Matching


@dataclass
class Answer:
    """What one source says. ``ask``: it knows several and not which one. ``said``: why it was
    passed over, and then whatever comes next is never certain."""

    options: list[CodingOption] = field(default_factory=list)
    pick: CodingOption | None = None
    ask: str = ""
    said: list[str] = field(default_factory=list)


@dataclass
class Found:
    coding: AccrualCoding | None
    match: Match
    source: Source | None
    reason: str
    options: list[CodingOption]
    notes: list[str]


@dataclass
class _Unit:
    """The coding of one PO or PR."""

    ref: str
    source: Source
    lines: list[dict]
    closed: list[dict] = field(default_factory=list)  # its lines on a closed WBS
    cap: Match = "Matched"
    why: str = ""  # instead of the usual reason

    @property
    def name(self) -> str:
        return f"{'PO' if is_po(self.ref) else 'PR'} {self.ref}"

    def codings(self, lines: list[dict] | None = None) -> list[AccrualCoding]:
        """Of the lines that have a whole coding; of all of them when none has."""
        found = _codings(self.ref, {"lines": self.lines if lines is None else lines})
        some = unique_codings(coding_of(c.gl, c.wbs, c.cost_center) for c in found)
        return [c for c in some if complete(c)] or some

    def no_help(self, recorded: bool) -> list[tuple[dict, str]]:
        """The lines that could be the invoice's and cannot say its coding, and why. A PO line
        that is invoiced already is another invoice's, unless this one is ``recorded``."""
        out = [(x, "is on a closed WBS") for x in self.closed]
        codings = self.codings()
        if not codings or any(complete(c) for c in codings):
            out += [(x, "has no coding") for x in self.lines if not _has_coding(x)]
        return [(x, why) for x, why in out if recorded or not _invoiced(x)]


def _has_coding(line: dict) -> bool:
    return complete(coding_of(line["gl"], line["wbs"], line["cost_center"]))


def _invoiced(line: dict) -> bool:
    """A PO's line with nothing left to invoice. A PR's line does not say."""
    return line.get("I", 0) > CENT and line["left"] <= CENT


def _no_help(units: list[_Unit], recorded: bool) -> str:
    """A sentence for the lines that could be the invoice's and cannot say its coding."""
    why: dict[tuple[str, str], list[str]] = defaultdict(list)
    for u in units:
        for x, text in u.no_help(recorded):
            why[u.name, text].append(str(x["line"]))
    return " ".join(
        f"{'Line' if len(n) == 1 else 'Lines'} {_list(n)} of {name} "
        f"{text if len(n) == 1 else text.replace('is ', 'are ').replace('has ', 'have ')}."
        for (name, text), n in why.items()
    )


def unique_codings(items: Iterable[AccrualCoding]) -> list[AccrualCoding]:
    return list({(c.gl, c.wbs, c.cost_center): c for c in items}.values())


class Finder:
    def __init__(self, run: Run, review: Review, earlier: Iterable[EarlierAccrual], last: dt.date):
        self.run, self.ctx, self.last = run, run.ctx, last
        self.earlier = sorted(earlier, key=lambda e: e.month, reverse=True)
        self.today = {c.invoice_id: c for c in review.changes if c.field == "PR/PO"}
        lines = [x for p in self.ctx.ex.po.values() for x in p["lines"]]
        lines += [x for q in self.ctx.pr.values() for x in q["coding"]]
        self.in_sap = {w for x in lines if (w := coding_of("", x["wbs"], x["cost_center"]).wbs)}
        self.by_vendor: dict[tuple, list[dict]] = defaultdict(list)
        for r in self.ctx.tracker.rows:
            if r["_status"] == "Recorded" and as_date(r.get("Invoice Date")):
                self.by_vendor[r["_cc"], self.ctx.vendor_key(r)].append(r)

    # -- the whole search ----------------------------------------------------------------------
    def find(self, need: Need, chosen: AccrualCoding | None = None) -> Found:
        sap = self._refs(need)
        given, hint = self._tracker(need, sap)
        answers: list[Answer] = []
        if chosen:
            answers.append(self._you(chosen, sap))
        if need.part:  # a part has the coding of its own PO
            whole = [o.model_copy(update={"match": "Check"}) for o in given.options]
            answers += [self._agrees(sap, given), self._setting(need), Answer(whole)]
        else:
            answers += [given, sap, self._earlier(need), self._suggested(need), self._vendor(need)]
        found = self._first(need, answers, hint)
        found.notes = unique([*sap.said, *found.notes])
        return found

    def _first(self, need: Need, answers: list[Answer], hint: AccrualCoding | None) -> Found:
        pick, ask, said, options = None, "", [], []
        for a in answers:
            done = pick is not None or bool(ask)
            options += [o for o in a.options if o is not a.pick]
            if a.pick is not None:
                one, more, why = self._valid(need, a.pick)
                options += more
                if one and said and not done:  # an earlier source was passed over
                    one = one.model_copy(update={"match": worst(one.match, "Likely")})
                if one and not done:
                    pick = one
                elif one:
                    options.append(one)
                if why and not done:
                    said.append(why)
            if not done:
                said += [x for x in a.said if x not in said]
                if pick is None and a.ask:
                    ask = a.ask
        notes = list(said)
        if pick is not None:
            pick = self._against(pick, hint)
            if other := self._other_gl(need, pick):
                notes.append(other)
            shown = self._once([pick, *options])
            return Found(pick.coding, pick.match, pick.source, pick.reason, shown, notes)
        shown = self._once(options)
        if ask or shown:
            reason = ask or (said[-1] if said else "Select one of the codings AP found.")
            return Found(None, "Check", None, reason, shown, notes)
        reason = "AP found no coding for it."
        return Found(None, "No Match", None, reason, [], notes)

    @staticmethod
    def _once(options: list[CodingOption]) -> list[CodingOption]:
        """The first of each coding: what is selected, else what is most certain by its order."""
        out: dict[tuple, CodingOption] = {}
        for o in options:
            c = o.coding
            out.setdefault((c.gl, c.wbs, c.cost_center), o)
        return list(out.values())

    # -- what no source may get wrong ------------------------------------------------------------
    def _valid(
        self, need: Need, o: CodingOption
    ) -> tuple[CodingOption | None, list[CodingOption], str]:
        """(what can be selected, other choices, why it was passed over). A closed WBS and another
        company's are only ever choices, unless a person chose it: then it is marked."""
        wbs, cc, center = o.coding.wbs, need.row["_cc"], o.coding.cost_center
        why = self._wrong_wbs(wbs, cc)
        beside = "" if why or not _is_wbs(center) else self._wrong_wbs(center, cc)
        if why := why or beside:
            marked = o.model_copy(update={"match": worst(o.match, "Check"), "reason": why})
            if o.source == "you":
                return marked, [], ""
            right = f"{cc}{wbs[4:]}"
            known = right in self.in_sap and not self.ctx.closed(right)
            if known and not beside and not self.ctx.closed(wbs):
                coding = o.coding.model_copy(update={"wbs": right})
                text = f"{why} SAP has the same one in {cc}."
                more = {"coding": coding, "match": worst(o.match, "Likely"), "reason": text}
                return o.model_copy(update=more), [marked], ""
            return None, [marked], why
        if not complete(o.coding):
            c = o.coding
            gone = "GL" if not c.gl else "WBS or cost center"
            where = {"you": "What you chose", "tracker": "The tracker"}.get(o.source, "It")
            if o.ref:
                where = f"{'PO' if is_po(o.ref) else 'PR'} {o.ref}"
            text = f"{where} has no {gone}."
            return o.model_copy(update={"match": worst(o.match, "Check"), "reason": text}), [], ""
        if wbs and not wbs[:4].isdigit():
            text = f"WBS {wbs} does not start with a company."
            return o.model_copy(update={"match": worst(o.match, "Likely"), "reason": text}), [], ""
        return o, [], ""

    def _wrong_wbs(self, wbs: str, cc: int | None) -> str:
        if self.ctx.closed(wbs):
            return f"WBS {wbs} is closed."
        if wbs[:4].isdigit() and cc and wbs[:4] != str(cc):
            return f"WBS {wbs} belongs to company {wbs[:4]}, and the invoice is in {cc}."
        return ""

    @staticmethod
    def _against(o: CodingOption, hint: AccrualCoding | None) -> CodingOption:
        """The tracker has only a GL, or only a WBS or cost center, and this has another one."""
        if not hint or o.source == "you":
            return o
        c, cost = o.coding, hint.wbs or hint.cost_center
        if hint.gl and c.gl != hint.gl:
            what = f"GL {hint.gl}"
        elif cost and cost not in (c.wbs, c.cost_center):
            what = f"{cost_name(hint)} {cost}"
        else:
            return o
        text = f"{o.reason} The tracker has {what}."
        return o.model_copy(update={"match": worst(o.match, "Likely"), "reason": text})

    def _other_gl(self, need: Need, o: CodingOption) -> str:
        if o.source == "vendor" or not o.coding.gl:
            return ""
        used = [c.gl for _, c in self._before(need.row) if c.gl]
        if not used or len(set(used)) > 1 or used[0] == o.coding.gl:
            return ""
        n = len(used)
        many = "earlier invoice" if n == 1 else f"{n} earlier invoices"
        return f"The vendor's {many} in this company used GL {used[0]}, not {o.coding.gl}."

    # -- 1: the person, the tracker --------------------------------------------------------------
    @staticmethod
    def _differs(c: AccrualCoding, sap: Answer) -> bool:
        there = [sap.pick] if sap.pick else sap.options
        return bool(there) and not any(same(c, o.coding) for o in there)

    @staticmethod
    def _names(sap: Answer) -> str:
        ref = (sap.pick or sap.options[0]).ref
        return f"{'PO' if is_po(ref) else 'PR'} {ref}"

    def _you(self, chosen: AccrualCoding, sap: Answer) -> Answer:
        c = coding_of(chosen.gl, chosen.wbs, chosen.cost_center)
        o = CodingOption(coding=c, source="you", match="Matched", reason="You chose this coding.")
        if self._differs(c, sap):
            text = f"You chose this coding, and {self._names(sap)} has another one."
            o = o.model_copy(update={"match": "Likely", "reason": text})
        return Answer([o], o)

    def tracker_codings(self, row: dict) -> tuple[list[AccrualCoding], bool]:
        """The codings in the tracker's GL and WBS/Cost Center cells, and False when the two cells
        do not go together."""
        gl, cost = _several(row.get("GL")), _several(row.get("WBS/Cost Center"))
        if not gl and not cost:
            return [], True
        n = max(len(gl), len(cost))
        if len({len(x) for x in (gl, cost) if len(x) > 1}) > 1:
            return [], False
        gl, cost = (x * n if len(x) == 1 else x or [""] * n for x in (gl, cost))
        return unique_codings(
            coding_of(g, *cost_of(c)) for g, c in zip(gl, cost, strict=True) if g or c
        ), True

    def _tracker(self, need: Need, sap: Answer) -> tuple[Answer, AccrualCoding | None]:
        """The second value: a coding that is only half there."""
        found, fits = self.tracker_codings(need.row)
        if not fits:
            text = "The tracker's GL and WBS/Cost Center do not have the same number of values."
            return Answer(said=[text]), None
        if not found:
            return Answer(), None

        def option(c: AccrualCoding, match: Match, reason: str) -> CodingOption:
            return CodingOption(coding=c, source="tracker", match=match, reason=reason)

        if len(found) > 1:
            if sap.pick and any(same(c, sap.pick.coding) for c in found):
                return Answer(), None
            text = "The tracker has several codings, and not how much is on each."
            return Answer([option(c, "Check", text) for c in found], ask=text), None
        (c,) = found
        if not complete(c):
            return Answer(), c
        if self._differs(c, sap):
            o = option(c, "Likely", f"The tracker has this coding, and {self._names(sap)} another.")
            return Answer([o], o), None
        there = [x for x in ([sap.pick] if sap.pick else sap.options) if same(c, x.coding)]
        if there:
            text = f"The tracker and {self._names(sap)} have this coding."
            o = option(there[0].coding, "Matched", text)
        else:
            o = option(c, "Matched", f"The tracker has this GL and {cost_name(c)}.")
        return Answer([o], o), None

    @staticmethod
    def _agrees(sap: Answer, given: Answer) -> Answer:
        """A part's PO decides. That the tracker has only other codings is said."""
        theirs = [o.coding for o in given.options]
        if sap.pick and theirs and not any(same(c, sap.pick.coding) for c in theirs):
            text = f"{sap.pick.reason} The tracker has another one."
            changed = {"match": worst(sap.pick.match, "Likely"), "reason": text}
            pick = sap.pick.model_copy(update=changed)
            return Answer([pick, *sap.options[1:]], pick, sap.ask, sap.said)
        return sap

    # -- 2 and 3: the POs and PRs in the tracker ---------------------------------------------------
    def _refs(self, need: Need, refs: list[str] | None = None) -> Answer:
        units: list[_Unit] = []
        out = Answer()
        for ref in need.refs if refs is None else refs:
            for u in self._units(need, ref, out):
                if u.ref not in [x.ref for x in units]:
                    units.append(u)
        known = [u for u in units if u.codings()]
        out.said += [f"{u.name} has no GL, WBS or cost center in SAP." for u in units
                     if not u.codings()]  # fmt: skip
        if not known:
            return out
        if len(known) == 1:
            self._of_one(need, known[0], out)
        else:
            self._of_several(need, known, out)
        blank = _no_help([u for u in units if not u.codings()], bool(need.row.get("Date Recorded")))
        if out.pick and blank:
            changed = {"match": "Check", "reason": blank}
            out.options[0] = out.pick = out.pick.model_copy(update=changed)
        elif out.pick and out.said:  # one of its numbers is no help, so this one is not certain
            sure = {"match": worst(out.pick.match, "Likely")}
            out.options[0] = out.pick = out.pick.model_copy(update=sure)
        return out

    def _units(self, need: Need, ref: str, out: Answer) -> list[_Unit]:
        if is_po(ref):
            return self._po(need, ref, out)
        q = self.ctx.pr.get(ref)
        if not q:
            out.said.append(f"PR {ref} is not in SAP's lists.")
            return []
        if _cancelled(q):
            out.said.append(f"PR {ref} is cancelled in SAP.")
            return []
        units = [u for po in q["pos"] for u in self._po(need, po, out)]
        lines = [x for x in q["coding"] if not x["po"]]
        if lines and all(self.ctx.closed(x["wbs"]) for x in lines):
            self._closed(_Unit(ref, "pr", lines), out)
            out.said.append(f"PR {ref} is on a closed WBS.")
        elif lines:
            u = self._unit(ref, "pr", lines)
            r, vid = need.row, cell_text(need.row.get("Vendor ID"))
            if q["company"] != r["_cc"]:
                u.cap = "Likely"
                u.why = f"PR {ref} is in company {q['company']}, and the invoice is in {r['_cc']}."
            cur = currency(r.get("Currency"))
            other = q["supplier"] and vid and str(q["supplier"]) != vid
            other = other and q["supplier"] not in self.ctx.alias.get(vid, set())
            if other and not same_vendor_name(r.get("Vendor Name"), q["vendor"]):
                u.cap, u.why = "Check", f"PR {ref} is for another vendor: {q['vendor']}."
            elif cur and q["currency"] and q["currency"] != cur:
                u.cap, u.why = "Check", f"The invoice is in {cur}, PR {ref} is in {q['currency']}."
            units.append(u)
        return units

    def _po(self, need: Need, ref: str, out: Answer) -> list[_Unit]:
        ctx = self.ctx
        p = ctx.po.get(ref)
        if not p:
            out.said.append(f"PO {ref} is not in SAP's lists.")
            return []
        if ctx.closed(p["wbs"]):
            return self._replacement(need, p, out)
        u = self._unit(ref, "po", ctx.ex.po[ref]["lines"])
        problems = {n.kind: n.text for n in ctx.po_checks(ref, need.row)[0]}
        if text := problems.get("wrong_supplier") or problems.get("wrong_currency"):
            u.cap, u.why = "Check", text
        elif text := problems.get("wrong_company"):
            u.cap, u.why = "Likely", text
        return [u]

    def _unit(self, ref: str, source: Source, lines: list[dict]) -> _Unit:
        shut = [x for x in lines if self.ctx.closed(x["wbs"])]
        return _Unit(ref, source, [x for x in lines if x not in shut], shut)

    def _closed(self, u: _Unit, out: Answer) -> None:
        text = f"{u.name} has it, but it is on a closed WBS."
        out.options += [
            CodingOption(coding=c, source=u.source, ref=u.ref, match="Check", reason=text)
            for c in u.codings()
        ]

    def _replacement(self, need: Need, p: dict, out: Answer) -> list[_Unit]:
        ctx, ref = self.ctx, p["po"]
        self._closed(_Unit(ref, "po", p["lines"]), out)
        reps = replacements(ctx, p)
        if not reps:
            out.said.append(f"PO {ref} is on a closed WBS, and AP found no PO that replaces it.")
            return []
        rep = reps[0]
        if kept := noted_replacement(ctx, rep, need.row):
            out.said.append(f"PO {ref} is on a closed WBS. {ctx.why_noted(kept)}")
            return []
        if rep["pos"]:
            u = self._unit(rep["pos"][0], "po", ctx.ex.po[rep["pos"][0]]["lines"])
        else:
            u = self._unit(rep["pr"], "pr", rep["q"]["coding"])
        u.cap = "Likely"
        u.why = f"{u.name} replaces PO {ref}, which is on a closed WBS."
        return [u]

    def _of_one(self, need: Need, u: _Unit, out: Answer) -> None:
        codings = u.codings()

        def option(c: AccrualCoding, match: Match, reason: str) -> CodingOption:
            match, reason = worst(match, u.cap), u.why or reason
            return CodingOption(coding=c, source=u.source, ref=u.ref, match=match, reason=reason)

        recorded = bool(need.row.get("Date Recorded"))
        doubt = _no_help([u], recorded)
        if len(codings) == 1 and not doubt:
            out.pick = option(codings[0], "Matched", f"{u.name} has this coding.")
            out.options.insert(0, out.pick)
            return
        free = [x for x in [*u.lines, *u.closed] if recorded or not _invoiced(x)]
        amounts = [x for x in free if abs(x["N"] - need.net) < CENT and need.net]
        amounts = amounts or [
            x for x in free if need.net and abs(x.get("left", 0) - need.net) < CENT
        ]
        blank = [x for x, _ in u.no_help(recorded)]
        if any(x in blank for x in amounts):  # the line with this amount cannot say it
            out.options += [option(c, "Check", f"Another line of {u.name} has it.")
                            for c in codings]  # fmt: skip
            out.ask = doubt
            return
        said = _words(cell_text(need.row.get("Description")))
        texts = [x for x in u.lines if (w := _words(x["text"])) and w <= said]
        for lines, sure, what in ((amounts, True, "this amount"), (texts, False, "this text")):
            if len(fit := u.codings(lines)) != 1:
                continue
            numbers = [str(x["line"]) for x in lines]
            word = "Line" if len(numbers) == 1 else "Lines"
            has = "has" if len(numbers) == 1 else "have"
            match: Match = "Matched" if sure and u.source == "po" else "Likely"
            text = f"{word} {_list(numbers)} of {u.name} {has} {what}."
            if doubt and not sure:
                match, text = "Check", f"{text} {doubt}"
            out.pick = option(fit[0], match, text)
            break
        else:
            if len(codings) == 1:
                out.pick = option(codings[0], "Check", doubt).model_copy(update={"reason": doubt})
            else:
                out.ask = f"{u.name} has {len(codings)} codings, and no line with only this amount."
        if out.pick:
            out.options.insert(0, out.pick)
        rest = [c for c in codings if not out.pick or c != out.pick.coding]
        out.options += [option(c, "Check", f"Another line of {u.name} has it.") for c in rest]

    def _of_several(self, need: Need, units: list[_Unit], out: Answer) -> None:
        codings = unique_codings(c for u in units for c in u.codings())
        names = _list([u.name for u in units])
        cap = worst(*(u.cap for u in units))
        if len(codings) == 1:
            why = next((u.why for u in units if u.why), "") or f"{names} have this coding."
            if doubt := _no_help(units, bool(need.row.get("Date Recorded"))):
                cap, why = "Check", doubt
            out.pick = CodingOption(
                coding=codings[0], source=units[0].source, ref=units[0].ref, match=cap, reason=why
            )
            out.options.insert(0, out.pick)
            return
        for u in units:
            out.options += [
                CodingOption(coding=c, source=u.source, ref=u.ref, match="Check",
                             reason=u.why or f"{u.name} has this coding.")
                for c in u.codings()
            ]  # fmt: skip
        out.ask = f"{names} have different codings, and AP does not know how much is on each."

    # -- a part of a shared invoice: Settings, Matching --------------------------------------------
    @staticmethod
    def _setting(need: Need) -> Answer:
        c = typed_coding(need.setting)
        if not c:
            return Answer()
        o = CodingOption(coding=c, source="settings", match="Matched",
                         reason="Settings, Matching has this coding for this part.")  # fmt: skip
        return Answer([o], o)

    # -- 4: the same invoice in an earlier month ------------------------------------------------
    def _earlier(self, need: Need) -> Answer:
        r = need.row
        number = plain_number(cell_text(r.get("Invoice #")))
        cur, vid = currency(r.get("Currency")), cell_text(r.get("Vendor ID"))
        for e in self.earlier:
            vendor = (
                e.vendor_id == vid if e.vendor_id and vid
                else same_vendor_name(e.vendor, r.get("Vendor Name"))
            )  # fmt: skip
            alike = number and plain_number(e.number) == number and vendor
            if not alike or e.company != str(r["_cc"]) or e.currency not in ("", cur):
                continue
            if abs(e.amount - money(r.get("Amount"))) >= CENT:
                continue
            codings = unique_codings(
                coding_of(x.coding.gl, x.coding.wbs, x.coding.cost_center) for x in e.lines
            )
            text = f"It was accrued with this coding in {e.month}."
            one = len(codings) == 1
            options = [
                CodingOption(coding=c, source="earlier", match="Matched" if one else "Check",
                             reason=text)
                for c in codings
            ]  # fmt: skip
            if one:
                return Answer(options, options[0])
            return Answer(options, ask=f"It was accrued on several codings in {e.month}.")
        return Answer()

    # -- 5: a PO that is not in the tracker ------------------------------------------------------
    def _suggested(self, need: Need) -> Answer:
        hits = self._exact(need)
        text = "{} has exactly this amount left to invoice, and is not in the tracker."
        exact = self._as_guess(need, hits, text) if hits else Answer()
        change = self.today.get(need.invoice_id)
        cell = parse_prpo(change.to if change else "")
        refs = [x for x in cell.pos + cell.prs if x not in need.refs]
        if not refs or exact.ask and set(refs) <= set(hits):  # others fit it just as well
            return exact
        text = f"Today suggests {{}} for this invoice{'' if change.sure else ', to check'}."
        said = self._as_guess(need, refs, text)
        if not said.options:
            return exact
        said.options += exact.options
        return said

    def _as_guess(self, need: Need, refs: list[str], text: str) -> Answer:
        a = self._refs(need, refs)

        def guess(o: CodingOption) -> CodingOption:
            why = text.format(f"{'PO' if is_po(o.ref) else 'PR'} {o.ref}")
            if o.match == "Check":
                why = o.reason
            more = {"source": "suggested", "match": worst(o.match, "Likely"), "reason": why}
            return o.model_copy(update=more)

        pick = guess(a.pick) if a.pick else None
        options = [pick if o is a.pick and pick else guess(o) for o in a.options]
        return Answer(options, pick, a.ask)  # what is wrong with a guess is not said

    def _exact(self, need: Need) -> list[str]:
        ctx, r = self.ctx, need.row
        number = cell_text(r.get("Invoice #")).strip()
        cur = currency(r.get("Currency"))
        vid = cell_text(r.get("Vendor ID"))
        if need.net <= CENT or not cur:
            return []
        out = []
        for po, p in ctx.po.items():
            if po in need.refs or p["company"] != r["_cc"] or p["currency"] != cur:
                continue
            vendor = str(p["supplier"]) == vid or same_vendor_name(r.get("Vendor Name"),
                                                                   p["vendor"])  # fmt: skip
            if not vendor or abs(p["left"] - need.net) >= CENT or ctx.closed(p["wbs"]):
                continue
            if ctx.stops(po, r) or ctx.feedback.get((number, po)) is False:
                continue
            if _belongs_elsewhere(ctx, number, po, p["left"]):
                continue
            out.append(po)
        return out

    # -- 6: the vendor's earlier invoices --------------------------------------------------------
    def _before(self, row: dict) -> list[tuple[dict, AccrualCoding]]:
        """The vendor's recorded invoices in this company in the 12 months before this one, the
        newest first, with the coding of those that have one."""
        day = as_date(row.get("Invoice Date")) or self.last
        found = []
        for r in self.by_vendor.get((row["_cc"], self.ctx.vendor_key(row)), []):
            when = as_date(r.get("Invoice Date"))
            if r["_row"] == row.get("_row") or not day - YEAR <= when <= day:
                continue
            if c := self._recorded_with(r):
                found.append((when, r["_row"], r, c))
        found.sort(key=lambda x: x[:2], reverse=True)
        return [(r, c) for _, _, r, c in found]

    def _recorded_with(self, r: dict) -> AccrualCoding | None:
        """The tracker's coding, else that of its PO or PR, when there is only one."""
        mine, _ = self.tracker_codings(r)
        if not mine:
            lines = []
            for ref in r["_cell"].pos + r["_cell"].prs:
                p, q = self.ctx.ex.po.get(ref), self.ctx.pr.get(ref)
                if not p and not q:
                    return None
                lines += p["lines"] if p else q["coding"]
            mine = _Unit("", "po", lines).codings()
        return mine[0] if len(mine) == 1 and complete(mine[0]) else None

    def _vendor(self, need: Need) -> Answer:
        found = self._before(need.row)[:LAST]
        codings = unique_codings(c for _, c in found)
        if not codings:
            return Answer()

        def option(c: AccrualCoding, match: Match) -> CodingOption:
            n = sum(x == c for _, x in found)
            newest = next(cell_text(r.get("Invoice #")) for r, x in found if x == c)
            what = f"The vendor's last {n} invoices" if n > 1 and len(codings) == 1 else (
                f"The vendor's earlier invoice {newest}")  # fmt: skip
            return CodingOption(coding=c, source="vendor", match=match,
                                reason=f"{what} had this coding.")  # fmt: skip

        if len(codings) > 1:
            text = "The vendor's last invoices had different codings."
            return Answer([option(c, "Check") for c in codings], ask=text)
        o = option(codings[0], "Likely" if len(found) == LAST else "Check")
        return Answer([o], o)
