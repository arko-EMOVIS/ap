"""Who gets which unused GR: one ledger that every screen reads.

On monthly services a GR for one month may pay another month's invoice, so the oldest invoice
takes it. Any other GR belongs to one delivery: it counts only for the invoice it names or equals.
When SAP does not clearly say whose a GR is, the answer is "none yet" or a suggestion, never a
sure Yes. A GR that names another invoice is never used here, whether or not the tracker has it.
"""

from __future__ import annotations

import datetime as dt
import re
from collections import defaultdict
from dataclasses import dataclass, field

from .references import names, names_another, numbers
from .util import CENT, cell_text, fmt_date, money, tolerance, unique, usage_month

_MONTHLY = re.compile(
    r"\b(month|monthly|rent|lease|hosting|licen[cs]e|subscription|maintenance|support|"
    r"aws|cloud|retainer|recurring|annual|consult)",
    re.I,
)
_PERIOD = re.compile(r"\d{1,2}/\d{1,2}/\d{2,4}\s*(to|-|–)\s*\d{1,2}/\d{1,2}/\d{2,4}|\bWE\s+\d")
# a number that only says which month it is for: LEASE-01-2027
_MONTH_NUMBER = re.compile(r"[A-Z]+(0[1-9]|1[0-2])20\d\d")

# a claim's kind says how sure the match is
REFERENCE, EQUAL, BATCH, ONLY_ONE, NO_MATCH, UNSURE, OTHER = (
    "claim_reference",
    "claim_equal",
    "claim_batch",
    "claim_only_one",
    "claim_no_match",
    "claim_unsure",
    "claim_other",
)

# What is left of a GR after a shared invoice carries over to the next one only when it is at
# least a tenth of that one; a smaller rest is a round amount posted a little over the bill.
CARRY = 0.10


@dataclass
class Piece:
    """What is still unused of one GR line. ``receipt`` is None for an amount that the PO list
    has and Material Documents does not."""

    po: str
    receipt: object | None
    amount: float
    full: float
    left: float = 0.0
    kept: bool = False  # what is over an invoice whose month it names is not another one's

    @property
    def reference(self) -> str:
        return self.receipt.reference if self.receipt else ""

    @property
    def date(self) -> dt.date:
        return (self.receipt.date if self.receipt else None) or dt.date.min


@dataclass
class Used:
    """A GR, or a part of one, that counts for an invoice."""

    piece: Piece
    amount: float
    how: str  # "reference", "month", "amount", "batch", "only one" or "oldest first"


@dataclass
class Taker:
    """An invoice waiting for GR on a PO, or on several when its split is not known."""

    row: int
    number: str
    pos: list[str]
    need: float  # what the GR has to cover: the net amount less its credit memos
    credit: float = 0.0
    ready: bool = False
    shared: bool = False  # one share of an invoice that several POs carry
    month: int | None = None
    twin: int | None = None  # the row of the same invoice, entered before this one
    got: list[Used] = field(default_factory=list)
    notes: list[tuple[str, str, str]] = field(default_factory=list)  # kind, sentence, PO
    unsure: bool = False
    unmatched: bool = False
    short_in_batch: bool = False  # the batch is a little short, within its tolerance
    over: float = 0.0  # GR that names this invoice, over its amount

    @property
    def has(self) -> float:
        return round(sum(u.amount for u in self.got), 2)

    @property
    def short(self) -> float:
        return round(self.need - self.has, 2)

    @property
    def waits(self) -> bool:
        return not self.short_in_batch and self.short > max(tolerance(self.need), CENT)

    def take(self, piece: Piece, how: str, limit: float | None = None) -> None:
        amount = round(min(piece.left, self.short if limit is None else limit), 2)
        if amount > CENT:
            piece.left = round(piece.left - amount, 2)
            self.got.append(Used(piece, amount, how))

    def say(self, kind: str, text: str) -> None:
        self.notes.append((kind, text, self.pos[0]))


def is_monthly(texts: str, rows: list[dict], recorded: list[dict]) -> bool:
    """The PO's text or an invoice's description says so, the description has a service period, or
    the PO has three or more recorded invoices within 15% of each other."""
    if _MONTHLY.search(texts):
        return True
    said = [cell_text(r.get("Description")) for r in rows]
    if any(_PERIOD.search(t) or _MONTHLY.search(t) for t in said):
        return True
    amounts = sorted(money(r.get("Amount")) for r in recorded)
    return len(amounts) >= 3 and amounts[0] > 0 and amounts[-1] <= amounts[0] * 1.15


# -- which GR lines are still unused --------------------
def newest_first(rows: list) -> list:
    return sorted(rows, key=lambda x: (x.date or dt.date.min, x.doc), reverse=True)


def reversals(rows: list) -> tuple[set[int], set[int]]:
    """(reversals, receipts they cancel), by id: the same line and amount, posted before it.
    ``rows`` are newest first."""
    back: set[int] = set()
    gone: set[int] = set()
    for i, x in enumerate(rows):
        if x.amount >= 0:
            continue
        back.add(id(x))
        same = [
            y
            for y in rows[i + 1 :] + [z for z in rows[:i] if z.date == x.date]
            if y.line == x.line and abs(y.amount + x.amount) < CENT and id(y) not in gone
        ]
        if same:
            gone.add(id(next((y for y in same if y.reference == x.reference), same[0])))
    return back, gone


def open_pieces(po: str, lines: dict[str, float], receipts: list, recorded: list[str]):
    """The GR lines that make up what each PO line has received and not invoiced (``lines``): the
    newest ones, because SAP invoices use up the oldest first; and last of all the ones that name
    an invoice already recorded. A reversal cancels the receipt of its amount, or else the ones
    before it."""
    rows = newest_first(receipts)
    back, gone = reversals(rows)
    free: list[list] = []
    cancel: dict[str, float] = defaultdict(float)
    paired = {}
    for x in rows:
        if id(x) in gone:
            paired[x.line, round(x.amount, 2)] = paired.get((x.line, round(x.amount, 2)), 0) + 1
    for x in rows:
        if id(x) in back:
            k = (x.line, round(-x.amount, 2))
            if paired.get(k):
                paired[k] -= 1
            else:
                cancel[x.line] += -x.amount
        elif id(x) not in gone and x.amount > 0:
            cut = min(cancel[x.line], x.amount)
            cancel[x.line] -= cut
            if x.amount - cut > CENT:
                free.append([x, round(x.amount - cut, 2)])
    free.sort(key=lambda f: any(names(f[0].reference, n) for n in recorded))
    out: list[Piece] = []

    def draw(need: float, line: str | None) -> float:
        for f in free:
            if need <= CENT:
                break
            if (line is None or f[0].line == line) and f[1] > CENT:
                take = round(min(f[1], need), 2)
                out.append(Piece(po, f[0], take, f[1], take))
                f[1], need = round(f[1] - take, 2), round(need - take, 2)
        return need

    rest = round(sum(draw(need, line) for line, need in lines.items()), 2)
    rest = draw(rest, None)
    if rest > CENT:
        out.append(Piece(po, None, rest, rest, rest))
    merged: dict[int, Piece] = {}
    for x in out:
        same = merged.get(id(x.receipt))
        if same and x.receipt:
            same.amount = same.left = round(same.amount + x.amount, 2)
        else:
            merged[id(x.receipt)] = x
    return list(merged.values())


def use_up(pieces: list[Piece], number: str, amount: float) -> None:
    """Takes an invoice that SAP's list does not show yet off the unused GR."""
    order = sorted(
        pieces,
        key=lambda p: (
            not names(p.reference, number),
            names_another(p.reference, number),
            abs(p.left - amount) > CENT,
            p.date,
        ),
    )
    for p in order:
        take = round(min(p.left, amount), 2)
        p.left, amount = round(p.left - take, 2), round(amount - take, 2)
        p.amount = p.left
        if amount <= CENT:
            break


# -- sharing out --------------------
def share_out(
    takers: list[Taker], pieces: list[Piece], monthly: bool, unknown: bool, money_text
) -> None:
    """Gives the GR of POs that belong together to the invoices waiting on them. ``takers`` are in
    their order: Ready to Record first, then the oldest. ``unknown``: another invoice waits here
    and its amount cannot be read."""
    by_month = monthly and not any(t.shared for t in takers)
    for t in takers:  # a GR whose reference names the invoice
        for p in pieces:
            if by_month and _month_only(p):
                continue  # January's rent may pay December's: the oldest takes it
            if p.po in t.pos and names(p.reference, t.number):
                t.take(p, "reference", limit=round(max(t.short, 0) + t.credit, 2))
    if by_month:
        _oldest_first(takers, pieces)
    else:
        _month_named(takers, pieces)
        if monthly:
            _shared_oldest_first(takers, pieces)
        else:
            _one_delivery_each([t for t in takers if not t.twin], pieces, unknown, money_text)
            _one_delivery_each([t for t in takers if t.twin], pieces, unknown, money_text)
    for t in takers:
        named = [p for p in pieces if p.left > CENT and names(p.reference, t.number)]
        if named and not t.twin:
            t.over = round(t.over + sum(p.left for p in named if p.po in t.pos), 2)
        _say_what_is_named_otherwise(t, pieces, money_text)
        if t.twin and t.got:
            t.unsure = True
            t.say(
                UNSURE,
                f"Row {t.twin} has the same vendor, invoice number and amount. Check that it is "
                "not the same invoice entered twice.",
            )


def _free(t: Taker, pieces: list[Piece]) -> list[Piece]:
    """Unused GR on the invoice's POs whose reference does not name another invoice."""
    return [
        p
        for p in pieces
        if p.left > CENT
        and not p.kept
        and p.po in t.pos
        and not names_another(p.reference, t.number)
    ]


def _month_only(p: Piece) -> bool:
    found = numbers(p.reference)
    return bool(found) and all(_MONTH_NUMBER.fullmatch(x) for x in found)


def _oldest_first(takers: list[Taker], pieces: list[Piece]) -> None:
    waiting = [t.number for t in takers]
    for t in takers:
        if not t.waits:
            continue

        def last(p: Piece, t=t):
            other = names_another(p.reference, t.number) and not _month_only(p)
            return (
                other,
                other and any(names(p.reference, n) for n in waiting),
                abs(p.left - t.short) > CENT,
                p.date,
            )

        used = []
        for p in sorted((p for p in pieces if p.left > CENT and p.po in t.pos), key=last):
            if t.short <= CENT:
                break
            if last(p)[0] and not t.waits:
                break
            t.take(p, "oldest first")
            if last(p)[0]:
                used.append(p.reference)
        if used and not t.ready:
            t.unsure = True
            t.say(
                UNSURE,
                f"The GR names {', '.join(unique(used))}. On a monthly service the oldest invoice "
                "takes it, so check that it may pay this one.",
            )


def _month_named(takers: list[Taker], pieces: list[Piece]) -> None:
    for p in pieces:
        if p.left <= CENT or not p.reference or numbers(p.reference):
            continue
        month = usage_month(p.reference)
        hits = [t for t in takers if month and t.month == month and p.po in t.pos]
        if len(hits) == 1:
            hits[0].take(p, "month")
            if p.left > CENT:
                p.kept = True
                hits[0].over = round(hits[0].over + p.left, 2)


def _shared_oldest_first(takers: list[Taker], pieces: list[Piece]) -> None:
    for t in takers:  # it equals the share
        same = [p for p in _free(t, pieces) if abs(p.left - t.need) <= CENT]
        if same and t.has < CENT:
            t.take(same[0], "amount")
    for p in sorted(pieces, key=lambda p: p.date):
        able = [t for t in takers if t.waits and p in _free(t, pieces)]
        for i, t in enumerate(able):
            t.take(p, "oldest first")
            later = able[i + 1] if i + 1 < len(able) else None
            if p.left <= CENT:
                break
            if not later or p.left < CARRY * later.short:
                t.over = round(t.over + p.left, 2)
                break


def _groups(pieces: list[Piece]) -> list[tuple[list[Piece], str]]:
    """What may be one delivery: all the unused GR, one day's, or one line, largest first."""
    if not pieces:
        return []
    out = [(pieces, "all")] if len(pieces) > 1 else []
    days: dict[dt.date, list[Piece]] = defaultdict(list)
    for p in pieces:
        if p.receipt:
            days[p.date].append(p)
    out += [(g, "day") for g in days.values() if 1 < len(g) < len(pieces)]
    out += [([p], "all" if len(pieces) == 1 else "line") for p in pieces]
    return out


def _equals(t: Taker, group: list[Piece]) -> float | None:
    """How much of the group the invoice takes when they are equal, net or gross of its credit."""
    amount = round(sum(p.left for p in group), 2)
    for want in (t.short, round(t.short + t.credit, 2)):
        if abs(amount - want) <= tolerance(want):
            return min(amount, want) if want > t.short else min(amount, t.short)
    return None


def _one_delivery_each(takers, pieces, unknown, money_text) -> None:
    for t in [t for t in takers if t.ready and t.waits]:  # a person already matched these
        mine = _free(t, pieces)
        exact = next((g for g, _ in reversed(_groups(mine)) if _equals(t, g) is not None), None)
        for p in exact or sorted(mine, key=lambda p: p.date):
            t.take(p, "amount" if exact else "oldest first")

    left = [t for t in takers if t.waits]
    _equal_amounts(left, pieces, money_text)
    left = [t for t in left if t.waits]
    if not left:
        return
    if len(left) > 1 and len({tuple(sorted(t.pos)) for t in left}) == 1:
        _batch(left, pieces, money_text)
        left = [t for t in left if t.waits]
    for t in left:
        mine = _free(t, pieces)
        pool = round(sum(p.left for p in mine), 2)
        if pool <= CENT:
            continue
        where = f"PO {', '.join(unique(p.po for p in mine))}"
        others = [x for x in left if x is not t and set(x.pos) & {p.po for p in mine}]
        if not others and not unknown:
            named = t.has > CENT
            for p in sorted(mine, key=lambda p: p.date):
                t.take(p, "only one")
            what = "is more than this invoice" if pool > t.need else "is not this invoice's amount"
            if named:
                what = "does not name this invoice"
            t.say(
                ONLY_ONE,
                f"{where} has {money_text(pool)} of unused GR, which {what}. This is the only "
                "invoice waiting on the PO: check that the GR is for it.",
            )
        else:
            t.unmatched = True
            if others:
                which = f"that matches none of the {len(others) + 1} invoices waiting on it."
            else:
                which = "and another invoice waiting on it has no amount in the tracker."
            t.say(
                NO_MATCH,
                f"{where} has {money_text(pool)} of unused GR {which} Check which one it is for.",
            )


def _equal_amounts(left: list[Taker], pieces: list[Piece], money_text) -> None:
    """All the unused GR, one day's or one line equals an invoice."""
    sizes: dict[str, list[Taker]] = {}
    for t in left:
        for group, kind in _groups(_free(t, pieces)):
            if _equals(t, group) is not None:
                key = "|".join(sorted(str(id(p)) for p in group))
                sizes.setdefault(key, []).append(t)
                t.__dict__.setdefault("fits", []).append((group, kind, key))
    done: set[int] = set()
    for t in left:
        for group, kind, _ in sorted(t.__dict__.pop("fits", []), key=lambda f: -len(f[0])):
            if t.row in done or any(p.left <= CENT for p in group):
                continue
            amount = _equals(t, group)
            if amount is None:  # a part of it is taken
                continue
            rivals = [x for x in left if x is not t and x.waits and x.row not in done]
            same = [x for x in rivals if _equals(x, group) is not None and _can(x, group)]
            enough = [
                g
                for g, _ in _groups(_free(t, pieces))
                if len(g) == len(group) and _equals(t, g) is not None
            ]
            part = [
                x
                for x in rivals
                if x not in same
                and any(_equals(x, [p]) is not None and _can(x, [p]) for p in group)
            ]
            when = {p.date for p in group}
            where = f"PO {', '.join(unique(p.po for p in group))}"
            had = t.has
            for p in group:
                t.take(p, "amount", limit=round(amount + had - t.has, 2))
            this = "this invoice's share" if t.shared else "this invoice"
            for p in group:  # a few cents over, within the tolerance
                if p.left <= tolerance(t.need):
                    p.left = 0.0
            done.add(t.row)
            if len(enough) <= len(same) and same or part:
                t.unsure = True
                also = ", ".join(x.number for x in (same or part)[:3])
                t.say(
                    UNSURE,
                    f"The unused GR on {where} equals {this}"
                    + (f", but also {also}" if same else f", but a part of it equals {also}")
                    + ", and it does not name one. The oldest invoice is suggested: check which "
                    "one it is for.",
                )
            elif t.credit > CENT and t.has < t.need + t.credit - tolerance(t.need):
                t.say(EQUAL, f"The unused GR on {where} equals {this} less its credit memo.")
            elif kind == "all":
                t.say(EQUAL, f"The unused GR on {where} equals {this}.")
            else:
                day = fmt_date(max(when))
                t.say(EQUAL, f"The GR posted {day} on {where} equals {this}.")


def _can(t: Taker, group: list[Piece]) -> bool:
    return all(p.po in t.pos and not names_another(p.reference, t.number) for p in group)


def _batch(left: list[Taker], pieces: list[Piece], money_text) -> None:
    """The unused GR equals all the invoices still waiting, before or after their credit memos."""
    mine = [p for p in _free(left[0], pieces) if all(_can(t, [p]) for t in left)]
    pool = round(sum(p.left for p in mine), 2)
    net = round(sum(t.short for t in left), 2)
    gross = round(net + sum(t.credit for t in left), 2)
    want = next((x for x in (net, gross) if x > CENT and abs(pool - x) <= tolerance(x)), None)
    if want is None or pool <= CENT:
        return
    where = f"PO {', '.join(unique(p.po for p in mine))}"
    what = f"One GR of {money_text(pool)}" if len(mine) == 1 else f"{len(mine)} GRs, together "
    what += "" if len(mine) == 1 else f"{money_text(pool)},"
    covers = "covers" if len(mine) == 1 else "cover"
    text = f"{what} on {where} {covers} all {len(left)} invoices waiting."
    if pool > net + tolerance(net):
        text += (
            f" It is {money_text(pool - net)} more than the invoices less their credit memos, so "
            "part of the GR may need cancelling."
        )
    for t in left:
        for p in sorted(mine, key=lambda p: p.date):
            t.take(p, "batch")
        t.short_in_batch = t.short > CENT
        t.say(BATCH, text)
    for p in mine:
        if p.left <= tolerance(want):
            p.left = 0.0


def _say_what_is_named_otherwise(t: Taker, pieces: list[Piece], money_text) -> None:
    if not t.waits:
        return
    others = [
        p
        for p in pieces
        if p.left > CENT and p.po in t.pos and names_another(p.reference, t.number)
    ]
    if not others:
        return
    first = others[0]
    more = f" (and {len(others) - 1} more)" if len(others) > 1 else ""
    t.say(
        OTHER,
        f"PO {first.po} has {money_text(first.left)} of unused GR with the reference "
        f"{first.reference}{more}. That names another invoice, so it does not count for this one.",
    )
    t.unmatched |= any(abs(p.left - t.short) <= tolerance(t.short) for p in others)

