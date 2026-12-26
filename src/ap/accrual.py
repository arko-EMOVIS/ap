"""Accrual (docs/ACCRUAL.md): which invoices to accrue for a month, how much, and with which coding.

Nothing is written here and nothing is posted. What a person chose comes in as an argument. The GR
that counts for an invoice, the parts of a shared one and the coding of a PO are the engine's own
answers, the same as on Today, in Shared Invoices and in Record in SAP. Every amount is rounded to
cents at each step, and currencies are never added together.
"""

from __future__ import annotations

import calendar
import datetime as dt
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace

from ap.accrual_coding import Finder, Found, Need, worst
from ap.accrual_model import (
    Accrual,
    AccrualChoice,
    AccrualCoding,
    AccrualLine,
    AccrualRow,
    AccrualTotal,
    EarlierAccrual,
    LeftOut,
)
from ap.duplicates import find_duplicates, not_dismissed, plain_number
from ap.engine.claims import ONLY_ONE, UNSURE
from ap.engine.context import Item
from ap.engine.evidence import Evidence
from ap.engine.loading import WAITING, load_exports, load_tracker, net_amount
from ap.engine.notation import parse_prpo
from ap.engine.result import Run, analyse, build
from ap.engine.shared import UNMAPPED, Ledger, Part
from ap.engine.util import (
    CENT,
    as_date,
    cell_text,
    company_code,
    currency,
    fmt,
    fmt_date,
    is_po,
    is_pr,
    money,
    odd_amount,
    odd_company,
    odd_status,
    odd_tax,
    same_vendor_name,
    tolerance,
    total,
    unique,
    using,
)
from ap.future_month import future_month
from ap.model import EngineInput, Invoice, Recorded, Review
from ap.new_invoice_model import NewInvoice

MEMO = ", credit memo "  # in the name of a cloud invoice's line, before the credit memo's number
WHOLE, TAXES, REST, GAP = "invoice", "taxes", "rest", "gap"  # the keys of the lines AP names
# Does a GR dated after the month's end count for an invoice that is not recorded? Yes (Arko,
# December 25, 2026; docs/ACCRUAL.md, reading 1). Only ``gr_counts`` reads it.
LATER_GR_COUNTS = True
NOT_ENTERED = "Saved in New Invoices, but not in the tracker yet."


def last_day(month: str) -> dt.date:
    """Of "2026-12"."""
    year, number = (int(x) for x in month.split("-"))
    return dt.date(year, number, calendar.monthrange(year, number)[1])


def gr_counts(day: dt.date | None, last: dt.date, recorded: bool) -> bool:
    """Is a GR of this day taken off? The one rule for a GR dated after the month's end. Of an
    invoice recorded after it (``recorded``), only a GR that was there by then."""
    if recorded:
        return bool(day and day <= last)
    return LATER_GR_COUNTS or not day or day <= last


def accrue(
    inp: EngineInput,
    month: str,
    choices: Mapping[str, AccrualChoice] | None = None,
    *,
    earlier: Iterable[EarlierAccrual] = (),
    recorded: Mapping[str, Recorded] | None = None,
    new: Iterable[NewInvoice] = (),
) -> Accrual:
    """The accrual of ``month`` ("2026-12"). ``choices``: what the person chose, by row id.
    ``earlier``: earlier months' accruals. ``recorded``: what AP has as recorded in SAP before the
    tracker (``ap.recorded.waiting``). ``new``: the items of New Invoices."""
    return Matched(inp).accrual(month, choices, earlier=earlier, recorded=recorded, new=new)


class Matched:
    """The tracker matched with SAP, which takes the longest. Kept, a month is made from it again
    in a moment when only the choices are others."""

    def __init__(self, inp: EngineInput) -> None:
        self.inp = inp
        exports, tracker = load_exports(inp.exports), load_tracker(inp.tracker)
        with using(inp.setup):
            self._run = analyse(inp, exports, tracker, lambda _: None)
            self._review = build(inp, self._run)
        self._months: dict[str, tuple[list[EarlierAccrual], _Month]] = {}

    def accrual(
        self,
        month: str,
        choices: Mapping[str, AccrualChoice] | None = None,
        *,
        earlier: Iterable[EarlierAccrual] = (),
        recorded: Mapping[str, Recorded] | None = None,
        new: Iterable[NewInvoice] = (),
    ) -> Accrual:
        """As ``accrue``."""
        before = list(earlier)
        with using(self.inp.setup):
            if month not in self._months or self._months[month][0] != before:
                self._months[month] = before, _Month(self._run, self._review, month, before)
            return self._months[month][1].all(choices or {}, recorded or {}, new)


def not_entered(new: Iterable[NewInvoice]) -> list[NewInvoice]:
    """Those of New Invoices that are saved, and that the tracker does not have yet."""
    return [i for i in new if i.state == "enter" and not any(
        m.kind == "In Tracker" for m in i.marks)]  # fmt: skip


@dataclass
class _Piece:
    """A line before its coding is known."""

    key: str
    label: str
    billed: float
    gr: float = 0.0
    refs: list[str] = field(default_factory=list)
    setting: str = ""
    none: str = ""  # why it can have no coding of its own
    taxes: bool = False
    much: str = ""  # the GR is more than billed, by more than the tolerance

    @property
    def amount(self) -> float:
        return round(self.billed - self.gr, 2)


@dataclass
class _Got:
    """A GR, or a part of one, that the engine gave to an invoice."""

    share: str  # the PO whose part of the invoice it covers
    po: str  # the PO it was posted on
    amount: float
    day: dt.date | None
    how: str  # why the engine gave it: "reference" when it names the invoice


@dataclass
class _Work:
    """One invoice on its way to a row."""

    r: dict
    pieces: list[_Piece] = field(default_factory=list)
    got: list[_Got] = field(default_factory=list)  # the GR that counts
    foreign: bool = False  # there is GR in another currency
    late: list[str] = field(default_factory=list)  # its credit memos dated after the month's end
    memos: list[str] = field(default_factory=list)  # the ones that its parts have
    gr_after: float = 0.0
    off: float = 0.0
    credits: float = 0.0
    shared: bool = False
    unsure: bool = False  # the GR may be another invoice's
    notes: list[str] = field(default_factory=list)


class _Month:
    def __init__(
        self, run: Run, review: Review, month: str, earlier: Iterable[EarlierAccrual]
    ) -> None:
        self.run, self.ctx, self.month, self.last = run, run.ctx, month, last_day(month)
        self.finder = Finder(run, review, earlier, self.last)
        self.evidence = Evidence(run.match, run.ids)
        self.invoices = {i.row: i for i in review.invoices}
        self.decisions = {d.row: d for d in run.match.decisions}
        self.taken: dict[int, list] = defaultdict(list)
        for t in self.ctx.takers:
            self.taken[t.row].append(t)
        self.parts: dict[int, list[tuple[Ledger, Part]]] = defaultdict(list)
        for led in run.ledgers:
            for part in led.parts:
                self.parts[part.item.row["_row"]].append((led, part))
        self.gr_offered = {c.row for c in review.changes if c.field == "GR"
                           and c.to.lower().startswith(("yes", "partial"))}  # fmt: skip
        self.got = {row: self._given(takers) for row, takers in self.taken.items()}
        self.has_memo: dict[str, str] = {}  # credit memo: which invoice's parts have it, in words
        self.twice: dict[int, int] = {}  # the row of a copy, and the row that counts
        self.alike: dict[int, list[str]] = defaultdict(list)  # what is nearly a copy, in words
        self.twins = {row: i.twin for row, i in run.match.items.items() if i.twin}
        self._find_copies(review.invoices)
        self.freed: dict[str, float] = defaultdict(float)  # GR that only a copy had, by PO
        self.voice: dict[int, int] = {}  # the row whose GR counts for a row, when it is a copy's
        self._no_sole_twin()
        for first in unique(self.twice.values()):
            self._one_invoice(first, [row for row, x in self.twice.items() if x == first])

    # -- entered twice --------------------------------------------------------------------------
    def _find_copies(self, invoices: list[Invoice]) -> None:
        """Rows with the same vendor and number (``ap.duplicates``) are one invoice only when the
        company, amount, currency and PR/PO are the same too. The recorded one counts, else the
        first that AP can read and that is for this month; the others stay, with a note."""
        self.ctx_row = {r["_row"]: r for r in self.ctx.tracker.rows}
        twins = self.twins
        by_id, seen = {i.id: i for i in invoices}, set()
        for d in not_dismissed(find_duplicates(invoices), self.ctx.marks):
            rows = [by_id[x] for x in d.invoice_ids if by_id[x].stage != "na"]
            for side in ([i for i in rows if i.amount >= 0], [i for i in rows if i.amount < 0]):
                seen |= {i.row for i in side}
                side.sort(key=lambda i: (
                    bool(self._no_first(i)), i.date_recorded is None, not self._asks(i.row),
                    i.row in twins, i.row,
                ))  # fmt: skip
                kept: list[Invoice] = []
                for i in side:
                    same = (k for k in kept if not self._no_first(k) and not self._other(k, i))
                    if (first := next(same, None)) and not i.date_recorded:
                        self.twice[i.row] = first.row
                    else:
                        kept.append(i)
                for i in kept:
                    for k in (k for k in kept if k is not i):
                        self._say_alike(i.row, k.row, self._no_first(k) or self._other(k, i))
        for row, first in twins.items():
            if row not in seen:  # a number that people make up, such as a lease's, is used again
                self._say_alike(row, first, "")
                self._say_alike(first, row, "")

    def _say_alike(self, row: int, other: int, what: str) -> None:
        self.alike[row].append(
            f"Row {other} has the same vendor and invoice number{what and f', {what}'}. Check that "
            "it is not the same invoice."
        )

    def _no_first(self, i: Invoice) -> str:
        """Why no other row may be left out because of this one."""
        if not i.date_recorded and _unreadable(self.ctx_row[i.row]):
            return "and AP cannot read all of it"
        return "for a later month" if future_month(i, self.last) else ""

    def _asks(self, row: int) -> set[str]:
        """The POs in the cell, and those of its PRs."""
        cell = self.ctx_row[row]["_cell"]
        return {po for x in cell.prs for po in (self.ctx.pr.get(x) or {}).get("pos") or [x]} | {
            *cell.pos
        }

    def _other(self, a: Invoice, b: Invoice) -> str:
        """What differs, in words. An empty PR/PO cell is no other one."""
        x, y = self.ctx_row[a.row], self.ctx_row[b.row]
        mine, theirs = self._asks(a.row), self._asks(b.row)
        what = [
            name
            for name, differs in (
                ("company", x["_cc"] != y["_cc"]),
                ("amount", not self._near(a, b)),
                ("currency", currency(x.get("Currency")) != currency(y.get("Currency"))),
                ("PR or PO", mine and theirs and mine != theirs),
            )
            if differs
        ]
        return f"with another {' and another '.join(what)}" if what else ""

    @staticmethod
    def _near(a: Invoice, b: Invoice) -> bool:
        """The same amount, but for the tolerance that the rest of AP uses."""
        least = min(abs(a.amount), abs(b.amount))
        return round(abs(a.amount - b.amount), 2) <= max(tolerance(least), CENT / 2)

    def _no_sole_twin(self) -> None:
        """The engine shares out GR to a second row with the same number after all others, so there
        it is the only one that waits. With another invoice waiting on the PO, that says nothing."""
        for t in self.ctx.takers:
            me = self.twice.get(t.row, t.row)
            if t.twin and any(
                x.waits and set(x.pos) & set(t.pos) and self.twice.get(x.row, x.row) != me
                for x in self.ctx.takers
            ):
                mine = self.got.get(t.row, [])
                self._free([g for g in mine if g.how == "only one"])
                self.got[t.row] = [g for g in mine if g.how != "only one"]

    def _free(self, got: list[_Got]) -> None:
        for g in got:
            self.freed[g.po] = round(self.freed[g.po] + g.amount, 2)

    def _one_invoice(self, first: int, copies: list[int]) -> None:
        """The engine gives each row its own GR. What counts is what its first row would have
        without the others, and all that names the invoice."""
        rows = copies if self.ctx_row[first].get("Date Recorded") else [first, *copies]
        mine: list[_Got] = []
        if first in rows:
            voice = next((x for x in rows if x not in self.twins and x in self.taken), first)
            self.voice[first] = voice
            mine = self.got.pop(voice, [])
            self.taken[first] = self.taken.get(voice, [])
        for x in rows:
            theirs = self.got.pop(x, [])
            if first in rows:
                mine += [g for g in theirs if g.how == "reference"]
            self._free([g for g in theirs if g.how != "reference"])
            parts = self.parts.pop(x, []) if x != first else []
            if first in rows and first not in self.parts and parts:
                self.parts[first] = parts
        for x in copies:
            self.taken.pop(x, None)
        if first in rows:
            self.got[first] = mine

    @staticmethod
    def _given(takers: list) -> list[_Got]:
        out = []
        for t in takers:
            for u in t.got:
                day = u.piece.receipt.date if u.piece.receipt else None
                out.append(_Got(t.pos[0], u.piece.po, u.amount, day, u.how))
            if abs(t.over) > CENT:
                same = out[-1] if t.got else _Got(t.pos[0], t.pos[0], 0, None, "reference")
                out.append(replace(same, amount=t.over))
        return out

    # -- the month ------------------------------------------------------------------------------
    def all(
        self,
        choices: Mapping[str, AccrualChoice],
        recorded: Mapping[str, Recorded],
        new: Iterable[NewInvoice],
    ) -> Accrual:
        rows = []
        items = self.run.match.items
        # a cloud credit memo comes last: what its invoice became says whether it stays
        last = {row for row, i in items.items() if i.in_cloud}
        for r in sorted(self.ctx.tracker.rows, key=lambda r: r["_row"] in last):
            key = self.run.ids[r["_row"]]
            choice = choices.get(key)
            out = self._left_out(r, recorded.get(key))
            if out == "elsewhere":  # nothing to accrue: shown only when a person adds it
                if not (choice and choice.on):
                    continue
                out = None
            row = self._row(key, r, out, choice)
            if booked := as_date(r.get("Date Recorded")) if out is None else None:
                row.notes.append(f"It was recorded on {fmt_date(booked)}: its cost is in SAP.")
            rows.append(row)
        for item in not_entered(new):
            key, r = f"new|{item.id}", _as_row(item)
            day = as_date(r["Invoice Date"])
            if not day or day <= self.last:
                rows.append(self._row(key, r, ("new", NOT_ENTERED), choices.get(key)))
        rows.sort(key=lambda x: (x.company, x.vendor.casefold(), x.invoice_date or dt.date.min,
                                 x.number, x.row))  # fmt: skip
        gone = [k for k, c in choices.items() if c.on and k not in {x.id for x in rows}]
        return Accrual(
            month=self.month, last_day=self.last, rows=rows, totals=totals(rows),
            warnings=self._warnings(gone),
        )  # fmt: skip

    def _warnings(self, gone: list[str]) -> list[str]:
        out = []
        days = [d for d in self.ctx.ex.file_dates.values() if d]
        if not days:
            out.append("AP cannot tell from which day the SAP exports are.")
        elif (day := min(days)) < min(self.last, self.ctx.today):
            out.append(
                f"The SAP exports are from {fmt_date(day)}. GRs posted since then are missing."
            )
        if gone:
            named = ", ".join(k.split("|")[0] for k in gone[:5])
            more = f" and {len(gone) - 5} more" if len(gone) > 5 else ""
            out.append(f"Chosen for this month, but no longer in the tracker: {named}{more}.")
        return out

    # -- which invoices ---------------------------------------------------------------------------
    def _left_out(self, r: dict, said: Recorded | None) -> tuple[LeftOut, str] | str | None:
        """None: it belongs. "elsewhere": it is not of this month's accrual at all."""
        i = self.invoices[r["_row"]]
        if r["_status"] == "N/A":
            return "elsewhere"
        later = future_month(i, self.last)
        booked = as_date(r.get("Date Recorded"))
        if booked:
            if booked <= self.last or later:
                return "elsewhere"
            return "recorded_after", f"Recorded on {fmt_date(booked)}, after the month's end."
        if later:
            return "later_month", f"It is for {later}."
        if paid := as_date(r.get("Payment Date")):
            text = f"The tracker says it was paid on {fmt_date(paid)}, with no Date Recorded."
            return "paid", f"{text} Check it in SAP."
        if said:
            day = fmt_date(said.at.date())
            return "recorded_in_ap", f"AP has it as recorded in SAP since {day}."
        if why := _unreadable(r):
            return "unreadable", why
        if first := self.twice.get(r["_row"]):
            text = f"Row {first} has the same vendor and invoice number"
            other = self.invoices[first]
            if abs(other.amount - i.amount) >= CENT:
                near = fmt(other.amount, currency(other.currency))
                text += f", and almost the same amount: {near}"
            return "twice", f"{text}."
        item = self.run.match.items.get(r["_row"])
        if item and item.in_cloud and item.number in self.has_memo:
            return "taken_off", self.has_memo[item.number]
        return None

    # -- one invoice ------------------------------------------------------------------------------
    def _row(
        self, key: str, r: dict, out: tuple[LeftOut, str] | None, choice: AccrualChoice | None
    ) -> AccrualRow:
        w = self._pieces(r)
        choice, moved = self._still(r, choice, w)
        lines = [self._line(w, p, key, choice) for p in w.pieces if not p.taxes]
        lines += [self._taxes(w, p, lines, choice) for p in w.pieces if p.taxes]
        full = self._full(w)
        target = total(x.amount for x in lines)
        if choice and not moved:
            lines, target = self._by_hand(lines, choice, target, w)
        cur = currency(r.get("Currency"))
        known = not odd_amount(r) or bool(choice and choice.amount is not None and not moved)
        kept = out is None  # AP itself leaves it out for nothing but its GR
        if out is None and full:
            out = full
        on = out is None if not choice or choice.on is None else choice.on
        if on and not known:
            on = False
            w.notes.append("Type the amount to accrue first.")
        if on and not cur:
            on = False
            w.notes.append("Enter the currency in the tracker first.")
        if moved or abs(w.off) > CENT:
            for x in lines:
                x.match = worst(x.match, "Check")
        if on or full or kept:  # with a GR for all of it, SAP has it less its credit memos
            number = cell_text(r.get("Invoice #")).strip()
            text = f"It is taken off invoice {number} already."
            if not on and not full:
                text = f"It belongs to invoice {number}, which has it in its parts and is not "
                text += "ticked."
            self.has_memo |= dict.fromkeys(w.memos, text)
        w.notes += self.alike.get(r["_row"], []) if out is None or on else []
        counted = [x for x in lines if abs(x.amount) > CENT] or lines
        left, reason = out or (None, "")
        return AccrualRow(
            id=key,
            row=r["_row"],
            company=str(r["_cc"] or ""),
            vendor_id=cell_text(r.get("Vendor ID")).strip(),
            vendor=cell_text(r.get("Vendor Name")).strip(),
            number=cell_text(r.get("Invoice #")).strip(),
            invoice_date=as_date(r.get("Invoice Date")),
            currency=cur,
            description=cell_text(r.get("Description")).strip(),
            prpo=cell_text(r.get("PR/PO")).strip(),
            amount=None if odd_amount(r) else money(r.get("Amount")),
            taxes=0 if odd_tax(r) else total([money(r.get("GST")), money(r.get("QST"))]),
            gr=total(p.gr for p in w.pieces),
            gr_after=w.gr_after,
            to_accrue=target,
            on=on,
            chosen=bool(choice and choice.on is not None),
            left_out=left,
            reason=reason,
            match=worst(*(x.match for x in counted)),
            lines=lines,
            shared=w.shared,
            credits=w.credits,
            off=w.off,
            notes=unique(w.notes),
        )

    def _full(self, w: _Work) -> tuple[LeftOut, str] | None:
        """The GR covers it, but for the tolerance that the rest of AP uses."""
        before = [p for p in w.pieces if not p.taxes]
        taxes = w.r["_tax"]
        if not any(abs(p.gr) > CENT for p in before):
            nothing = abs(total(p.amount for p in w.pieces)) <= CENT
            return ("nothing", "There is nothing to accrue.") if nothing else None
        if any(p.much for p in before):
            return None
        sign = -1 if total(p.billed for p in before) < 0 else 1
        rest = [(sign * p.amount, p.billed) for p in before]
        if len(before) == 1:  # one line has its taxes in it
            rest = [(sign * (before[0].amount - taxes), before[0].billed - taxes)]
        if any(round(a, 2) > max(tolerance(b), CENT) for a, b in rest):
            return None
        if sign < 0:
            return "full_gr", "SAP has the GR reversal for all of it."
        what = "SAP may have a GR for all of it" if w.unsure else "SAP has a GR for all of it"
        return "full_gr", f"{what} before GST and QST." if taxes else f"{what}."

    # -- how much ---------------------------------------------------------------------------------
    def _pieces(self, r: dict) -> _Work:
        w = _Work(r)
        amount, cur = money(r.get("Amount")), currency(r.get("Currency"))
        r = w.r = {**r, "_tax": 0.0 if odd_tax(r) else round(amount - r["_net"], 2)}
        item = self.run.match.items.get(r["_row"])
        if item and not r.get("Date Recorded"):
            self._that_counts(w)
            w.late, w.memos = self._memos(item)
            if self.parts.get(r["_row"]):
                self._shared(w, item)
            elif item.split:
                self._split(w, item)
            if w.pieces:
                self._ties(w, item, amount)
                self._too_much(w, cur)
            else:
                gr = self._gr(w, item)
                if gr > r["_net"] >= 0:
                    over = fmt(gr - r["_net"], cur)
                    w.notes.append(f"The GR in SAP is {over} more than the invoice.")
                    gr = r["_net"]
                w.pieces = [_Piece(WHOLE, "", amount, gr, _refs(r))]
            self._doubts(w, item)
        else:
            gr = self._gr_before_the_end(w) if r.get("Date Recorded") else 0.0
            w.pieces = [_Piece(WHOLE, "", amount, gr, _refs(r))]
        return w

    def _foreign(self, w: _Work, po: str) -> bool:
        """The PO is in another currency than the invoice: its GR says nothing in this one."""
        cur, its = currency(w.r.get("Currency")), (self.ctx.po.get(po) or {}).get("currency")
        return bool(cur and its and its != cur)

    def _say_foreign(self, w: _Work, po: str, amount: float) -> None:
        if amount > CENT:
            w.foreign = True
            w.notes.append(
                f"PO {po} has {fmt(amount, self.ctx.po[po]['currency'])} of GR, and the invoice is "
                f"in {currency(w.r.get('Currency'))}. Nothing is taken off."
            )

    def _that_counts(self, w: _Work) -> None:
        got = self.got.get(w.r["_row"], [])
        for po in unique([*w.r["_cell"].pos, *(g.po for g in got)]):
            if self._foreign(w, po):
                mine = total(g.amount for g in got if g.po == po)
                self._say_foreign(w, po, max(self.ctx.po[po]["open_gr"], mine))
        got = [g for g in got if not self._foreign(w, g.po)]
        w.gr_after = total(g.amount for g in got if g.day and g.day > self.last)
        w.got = [g for g in got if gr_counts(g.day, self.last, recorded=False)]

    def _memos(self, item: Item) -> tuple[list[str], list[str]]:
        """The credit memos in the parts of a cloud invoice: dated after the month's end, or not."""
        late, there = [], []
        for number in unique(x["item"].partition(MEMO)[2] for x in (item.multi or {}).get(
                "lines", []) if MEMO in x["item"]):  # fmt: skip
            i = next((i for i in self.invoices.values() if i.number.strip() == number), None)
            day = as_date(self.ctx.cloud_docs[number].get("date"))
            after = future_month(i, self.last) if i else day and day > self.last
            (late if after else there).append(number)
        return late, there

    @staticmethod
    def _is_late(w: _Work, line: dict) -> bool:
        return line["item"].partition(MEMO)[2] in w.late

    def _too_much(self, w: _Work, cur: str) -> None:
        for p in w.pieces:
            over = round(-p.amount, 2)
            if p.billed >= 0 and p.gr > CENT and over > max(tolerance(p.billed), CENT):
                whose = f"of {p.label} is {fmt(over, cur)} more than their part"
                if p.label.startswith("PO "):
                    whose = f"on {p.label} is {fmt(over, cur)} more than its part"
                p.much = f"The GR {whose}."
                w.notes.append(p.much)

    def _gr(self, w: _Work, item: Item) -> float:
        """What counts for it in SAP; below 0 for a credit memo whose GR is reversed."""
        out = total(g.amount for g in w.got)
        back = total(a["room"] for po, a in item.alloc.items()
                     if a.get("credit") and not self._foreign(w, po))  # fmt: skip
        return round(out - back, 2)

    def _gr_before_the_end(self, w: _Work) -> float:
        """Of an invoice recorded after the month's end: the GR dated up to it is a cost already."""
        r, pos = w.r, w.r["_cell"].pos
        if r["_cell"].kind == "na" or r["_net"] <= 0:
            return 0.0
        key = self.run.ids.get(r["_row"])
        docs = []
        for po in pos:
            its = self.evidence.grs(po).docs
            if self._foreign(w, po):
                self._say_foreign(w, po, total(x.amount for x in its))
            else:
                docs += [x for x in its if x.counts_for == key]
        if not docs and not w.foreign:
            w.notes.append(
                f"AP cannot tell whether a GR for it was posted by {fmt_date(self.last)}."
            )
        found = total(x.amount for x in docs if gr_counts(x.date, self.last, recorded=True))
        return max(min(found, r["_net"]), 0.0)

    def _shared(self, w: _Work, item: Item) -> None:
        """Each part as Shared Invoices has it: billed, less its GR, also when that is more."""
        w.shared = True
        has: dict[str, float] = defaultdict(float)
        for led, part in self.parts[w.r["_row"]]:
            each = {po: a for po, a in part.each.items() if abs(a) > CENT}
            each = each or {(part.lines[0].get("from_po") or led.pos[0]): part.billed}
            main = next(iter(each))
            all_gr = round(part.existing + part.over, 2)
            on: dict[str, float] = defaultdict(float)
            for u in part.grs:
                po = u.piece.po if u.piece.po in each else main
                on[po] = round(on[po] + u.amount, 2)
            on[main] = round(on[main] + all_gr - total(on.values()), 2)
            out = [u for u in part.grs if not self._used(w, u)]
            for u in out:
                po = u.piece.po if u.piece.po in each else main
                on[po] = round(on[po] - u.amount, 2)
            if out and len(out) == len(part.grs):  # what is over is of the same GR
                on.clear()
            for x in (x for x in part.lines if self._is_late(w, x)):
                po = x["from_po"] if x["from_po"] in each else main
                each[po] = round(each[po] - x["amount"], 2)
            group = next((g for g in self.ctx.setup.cloud_groups if g.key == led.key), None)
            for po, billed in each.items():
                key = f"{led.key}|{po}" if len(each) > 1 else led.key
                has[po] = round(has[po] + on[po], 2)
                w.pieces.append(
                    _Piece(key, led.owner, billed, on[po], [po], group.coding if group else "")
                )
        unknown: dict[str, float] = defaultdict(float)
        for x in self.parts[w.r["_row"]][0][1].unassigned:
            if self._is_late(w, x):
                continue
            name = x["item"].partition(MEMO)[0]
            unknown[name] = round(unknown[name] + x["amount"], 2)
        for name, a in unknown.items():
            text = f"No PO is known for the cloud account {name}."
            w.pieces.append(_Piece(f"{UNMAPPED}|{name}", name, a, none=text))
        self._no_po(w, item)
        self._gr_ties(w, has)

    def _used(self, w: _Work, u) -> bool:
        day = u.piece.receipt.date if u.piece.receipt else None
        return not self._foreign(w, u.piece.po) and gr_counts(day, self.last, recorded=False)

    def _split(self, w: _Work, item: Item) -> None:
        """An amount per PO, but not several people's parts."""
        got = self._by_share(w)
        for po, a in item.split.shares.items():
            if abs(a) > CENT:
                w.pieces.append(_Piece(po, f"PO {po}", a, got[po], [po]))
        self._no_po(w, item)

    def _no_po(self, w: _Work, item: Item) -> None:
        """The lines that are on no PO: on a PR, or on nothing."""
        split = item.split
        on_pr = total(p.billed for p in w.pieces if p.refs and not is_po(p.refs[0]))
        named = total(p.billed for p in w.pieces if p.none)
        late = total(
            x["amount"] for x in (item.multi or {}).get("lines", [])
            if self._is_late(w, x) and not is_po(self._ref_of(item, x))
        )  # fmt: skip
        rest = round(split.no_po - late - on_pr - named, 2)
        if abs(rest) <= CENT:
            return
        lines: dict[str, float] = defaultdict(float)
        if split.source == "pdf" and not item.multi:
            for ref, a, _ in self.ctx.splits.get(item.number, []):
                pos = (self.ctx.pr.get(ref) or {}).get("pos", [])
                if not is_po(ref) and not (len(pos) == 1 and pos[0] in split.shares):
                    lines[ref] = round(lines[ref] + (a or 0), 2)
        if abs(total(lines.values()) - rest) > CENT:
            lines = {"": rest}
        for ref, a in lines.items():
            label = f"PR {ref}" if is_pr(ref) else ref or "Not on a PO"
            none = "" if is_pr(ref) else "This part of the invoice is not on a PR or PO."
            refs = [ref] if is_pr(ref) else []
            w.pieces.append(_Piece(ref or REST, label, a, refs=refs, none=none))

    @staticmethod
    def _ref_of(item: Item, line: dict) -> str:
        """The PO or PR of a cloud invoice's line; empty when none is known."""
        return next(iter((item.multi["groups"].get(line["group"]) or {}).get("pos", [])), "")

    def _ties(self, w: _Work, item: Item, amount: float) -> None:
        """The parts are the invoice with its taxes, less the credit memos in them."""
        cur = currency(w.r.get("Currency"))
        late = total(-x["amount"] for x in (item.multi or {}).get("lines", [])
                     if self._is_late(w, x))  # fmt: skip
        credits = w.credits = round(item.split.credits - late, 2)
        if w.late:
            many = "Credit memo {} is" if len(w.late) == 1 else "Credit memos {} are"
            w.notes.append(f"{many.format(', '.join(w.late))} dated after {fmt_date(self.last)} "
                           "and not taken off here.")  # fmt: skip
        if credits > CENT:
            w.notes.append(f"Credit memos of {fmt(credits, cur)} are taken off its parts.")
        sum_, target = total(p.billed for p in w.pieces), round(amount - credits, 2)
        taxes = w.r["_tax"]
        if abs(target - sum_) <= CENT:
            return
        gap = round(target - taxes - sum_, 2)
        if abs(taxes) > CENT and abs(target - sum_) < abs(gap):  # the parts have their taxes
            taxes, gap = 0.0, round(target - sum_, 2)
        if abs(taxes) > CENT:
            w.pieces.append(_Piece(TAXES, "GST and QST", taxes, taxes=True))
        if abs(gap) > CENT:
            w.off = round(w.off + gap, 2)
            more = "less" if gap > 0 else "more"
            text = f"The parts are {fmt(abs(gap), cur)} {more} than the invoice."
            w.notes.append(text)
            w.pieces.append(_Piece(GAP, "Not in the Parts", gap, none=text))

    @staticmethod
    def _by_share(w: _Work) -> dict[str, float]:
        out: dict[str, float] = defaultdict(float)
        for g in w.got:
            out[g.share] = round(out[g.share] + g.amount, 2)
        return out

    def _gr_ties(self, w: _Work, has: dict[str, float]) -> None:
        """All the GR on the invoice is in its parts, PO by PO."""
        cur = currency(w.r.get("Currency"))
        sap = self._by_share(w)
        if w.r["_row"] in self.twice.values():  # what the copy had is on no part yet
            for po, gr in sap.items():
                mine = [p for p in w.pieces if p.refs == [po]]
                gap = round(gr - has.get(po, 0.0), 2)
                if len(mine) == 1 and gap > CENT:
                    mine[0].gr, has[po] = round(mine[0].gr + gap, 2), gr
        for po in unique([*sap, *has]):
            if abs(gap := round(sap[po] - has.get(po, 0.0), 2)) > CENT:
                w.off = round(w.off + gap, 2)
                w.notes.append(
                    f"PO {po} has {fmt(sap[po], cur)} of GR for this invoice, and its parts have "
                    f"{fmt(has.get(po, 0.0), cur)}."
                )

    def _doubts(self, w: _Work, item: Item) -> None:
        r, cur = w.r, currency(w.r.get("Currency"))
        if r["_row"] in self.twice:  # its GR is on the row that counts, and is said there
            return
        voice = self.voice.get(r["_row"], r["_row"])
        d, gr = self.decisions.get(voice), total(p.gr for p in w.pieces)
        takers = self.taken.get(r["_row"], [])
        w.unsure = any(t.unsure or t.unsure_yes for t in takers)
        if abs(gr) > CENT:
            w.notes += [n.text for n in (d.notes if d else []) if n.kind in (UNSURE, ONLY_ONE)]
            if doubt := self.ctx.doubt_on(voice):
                w.notes.append(doubt)
        elif cell_text(r.get("GR")).strip().upper() == "YES" and (item.pos or item.prs):
            if r["_net"] > 0 and not w.foreign and w.gr_after <= CENT:
                w.notes.append("The tracker says GR Yes, but AP found no GR in SAP for it.")
        if r["_row"] in self.gr_offered and abs(gr) <= CENT and not w.foreign and not w.gr_after:
            w.notes.append("Today suggests a GR in SAP for it. Check that first: it is not taken "
                           "off here.")  # fmt: skip
        if w.gr_after > CENT:
            rest = "." if gr_counts(dt.date.max, self.last, False) else " and not taken off."
            w.notes.append(
                f"{fmt(w.gr_after, cur)} of its GR is dated after {fmt_date(self.last)}{rest}"
            )
        w.notes += [self._unused(w, po) for po in item.pos if self._unused(w, po)]

    def _unused(self, w: _Work, po: str) -> str:
        """GR on the PO that AP cannot give to one of the invoices that wait for it."""
        if po not in self.ctx.po or self._foreign(w, po):
            return ""
        on = [t for t in self.ctx.takers if po in t.pos]
        count = {self.voice.get(t.row, t.row): t.row for t in on if t.row not in self.twice}
        # a second row with the same number waits too when what the engine gave it does not count
        waiting = {count[t.row] for t in on if t.row in count
                   and (t.waits or t.twin and not self.got.get(count[t.row]))}  # fmt: skip
        if w.r["_row"] not in waiting or len(waiting) < 2:
            return ""
        # what is over an invoice that the GR names counts for that one already
        left = total(p.left for p in self.ctx.pieces.get(po, []) if not p.spent)
        left = round(left - total(t.over for t in on) + self.freed[po], 2)
        if left <= CENT:
            return ""
        amount = fmt(left, self.ctx.po[po]["currency"])
        return (
            f"PO {po} has {amount} of GR that AP cannot give to one invoice. It is not "
            "taken off. Check whether it is for this one."
        )

    # -- the coding -------------------------------------------------------------------------------
    def _line(
        self, w: _Work, p: _Piece, key: str, choice: AccrualChoice | None
    ) -> AccrualLine:
        chosen = (choice.parts.get(p.key) or choice.coding) if choice else None
        part = p.key != WHOLE
        need = Need(w.r, key, p.refs, p.billed if part else w.r["_net"], part, p.setting)
        found = self.finder.find(need, chosen)
        if p.none and found.coding is None:
            found.reason = p.none
        w.notes += [n for n in found.notes if n != found.reason]
        if p.much:
            found.match, found.reason = worst(found.match, "Check"), f"{found.reason} {p.much}"
        return _as_line(p, found)

    def _taxes(
        self, w: _Work, p: _Piece, lines: list[AccrualLine], choice: AccrualChoice | None
    ) -> AccrualLine:
        """The taxes of a split invoice are on its one coding. With several, nobody said how."""
        chosen = (choice.parts.get(p.key) or choice.coding) if choice else None
        codings = {x.coding.model_dump_json() if x.coding else "" for x in lines}
        if chosen:
            found = self.finder.find(Need(w.r, "", [], p.billed, part=True), chosen)
        elif len(codings) == 1 and "" not in codings:
            x = lines[0]
            match = worst(*(y.match for y in lines))
            found = Found(x.coding, match, x.source, "All its lines have this coding.", [], [])
        else:
            text = "Its lines have different codings, and AP does not know how the taxes divide."
            found = Found(None, "Check", None, text, [], [])
        found.options = [o for x in lines for o in x.options[:1]]
        return _as_line(p, found)

    # -- what the person chose ------------------------------------------------------------------
    @staticmethod
    def _still(
        r: dict, choice: AccrualChoice | None, w: _Work
    ) -> tuple[AccrualChoice | None, bool]:
        """(the choice, what a typed amount was about changed since). A choice about another invoice
        does not count."""
        if not choice:
            return None, False
        number, vendor = cell_text(r.get("Invoice #")).strip(), cell_text(r.get("Vendor Name"))
        other = choice.number is not None and choice.number.strip() != number
        if other and plain_number(choice.number) and plain_number(number):
            other = plain_number(choice.number) != plain_number(number)
        if choice.vendor is not None and not same_vendor_name(choice.vendor, vendor):
            other = other or choice.vendor.strip().casefold() != vendor.strip().casefold()
        if other:
            w.notes.append("The invoice or its vendor changed in the tracker, so what you chose "
                           "for it is not used.")  # fmt: skip
            return None, False
        was, now = choice.amount_was, None if odd_amount(r) else money(r.get("Amount"))
        cur, changed = currency(r.get("Currency")), False
        if was is not None and (now is None or abs(was - now) >= CENT):
            changed = True
            w.notes.append(
                f"Its amount in the tracker was {fmt(was, choice.currency_was or cur)} when you "
                "chose. An amount you typed is not used."
            )
        if choice.amount is None and not choice.lines:
            return choice, changed  # nothing typed: a tick or a coding does not depend on the rest
        gr = total(p.gr for p in w.pieces)
        unused = "The amount you typed is not used."
        for what, before, today in (
            ("GR in SAP was {}", choice.gr_was, gr),
            ("credit memos were {}", choice.credits_was, w.credits),
        ):
            if before is not None and abs(before - today) >= CENT:
                changed = True
                text = what.format(fmt(before, cur))
                w.notes.append(f"Its {text} when you chose, now {fmt(today, cur)}. {unused}")
        before = choice.currency_was
        if before is not None and before.strip().upper() != cur:
            changed = True
            said = f"{before or 'empty'} when you chose, now {cur or 'empty'}"
            w.notes.append(f"Its currency was {said}. {unused}")
        return choice, changed

    def _by_hand(
        self, lines: list[AccrualLine], choice: AccrualChoice, target: float, w: _Work
    ) -> tuple[list[AccrualLine], float]:
        """The amounts a person typed. What they leave open is a line of its own, so the lines are
        always the total."""
        if choice.amount is not None:
            target = choice.amount
        if choice.lines:
            lines = [self._typed(w, n, x.amount, x.coding, lines)
                     for n, x in enumerate(choice.lines, 1)]  # fmt: skip
        elif len(lines) == 1:
            lines[0].amount = target
        rest = round(target - total(x.amount for x in lines), 2)
        if abs(rest) > CENT:
            cur = currency(w.r.get("Currency"))
            text = f"The lines are {fmt(abs(rest), cur)} {'less' if rest > 0 else 'more'} than "
            text += "the amount to accrue."
            p = _Piece(GAP, "Not on a Line Yet", rest)
            if any(x.key == GAP for x in lines):
                p.key = f"{GAP}|you"
            lines.append(_as_line(p, Found(None, "Check", None, text, [], [])))
        return _net(lines, choice.net), target

    def _typed(
        self, w: _Work, n: int, amount: float, coding: AccrualCoding, found: list[AccrualLine]
    ) -> AccrualLine:
        """A line a person made. Its coding is looked at like any other that they choose."""
        refs = unique(x for p in w.pieces for x in p.refs)
        one = self.finder.find(Need(w.r, "", refs, amount, part=True), coding)
        if one.match == "Likely":  # they split it by hand: another line of the PO is no surprise
            theirs = [o.coding for x in found for o in x.options]
            if one.coding in theirs:
                one.match, one.reason = "Matched", "You chose this coding."
        return _as_line(_Piece(f"you|{n}", "", amount), one)


def _net(lines: list[AccrualLine], onto: Mapping[str, str]) -> list[AccrualLine]:
    """Puts a line, such as a small negative one, on another. The total stays the same."""
    by_key = {x.key: x for x in lines}
    gone = set()
    for one, other in onto.items():
        a, b = by_key.get(one), by_key.get(other)
        if not a or not b or a is b or one in gone or other in onto:
            continue
        b.billed, b.gr = round(b.billed + a.billed, 2), round(b.gr + a.gr, 2)
        b.amount = round(b.amount + a.amount, 2)
        b.netted.append(one)
        gone.add(one)
    return [x for x in lines if x.key not in gone]


def _as_line(p: _Piece, f: Found) -> AccrualLine:
    return AccrualLine(
        key=p.key, label=p.label, billed=p.billed, gr=p.gr, amount=p.amount, coding=f.coding,
        match=f.match, source=f.source, reason=f.reason, options=f.options,
    )  # fmt: skip


def _refs(r: dict) -> list[str]:
    return unique([*r["_cell"].pos, *r["_cell"].prs])


def _unreadable(r: dict) -> str:
    if not r["_ours"]:
        return odd_company(r)
    if odd_status(r):
        return odd_status(r)
    if odd_amount(r):
        return "The tracker has no amount that AP can read."
    if odd_tax(r):
        return "AP cannot read the GST or QST in the tracker."
    if not currency(r.get("Currency")):
        return "The tracker has no currency for it."
    if not as_date(r.get("Invoice Date")):
        return "The tracker has no invoice date that AP can read."
    if r["_status"] not in WAITING:
        return "The tracker's Status says Recorded, with no Date Recorded."
    return ""


def _as_row(item: NewInvoice) -> dict:
    """A new invoice as the tracker would have it."""
    r = {
        "Company": item.company.value, "Vendor ID": item.vendor_id.value,
        "Vendor Name": item.vendor.value, "Invoice #": item.number.value,
        "Invoice Date": as_date(item.invoice_date.value), "Amount": item.amount.value,
        "Currency": currency(item.currency.value) or None, "GST": item.gst.value,
        "QST": item.qst.value, "PR/PO": item.prpo.value, "Description": item.description.value,
    }  # fmt: skip
    r |= {"_row": 0, "_cc": company_code(r["Company"]), "_cell": parse_prpo(r["PR/PO"])}
    return r | {"_net": net_amount(r), "_status": "", "_ours": True}


def totals(rows: Iterable[AccrualRow]) -> list[AccrualTotal]:
    """By company and currency, of the ticked invoices."""
    found: dict[tuple[str, str], list[AccrualRow]] = defaultdict(list)
    for x in rows:
        if x.on:
            found[x.company, x.currency].append(x)
    return [
        AccrualTotal(
            company=company, currency=cur, invoices=len(some),
            to_accrue=total(x.to_accrue for x in some),
            uncoded=total(y.amount for x in some for y in x.lines if y.coding is None),
        )
        for (company, cur), some in sorted(found.items())
    ]  # fmt: skip
