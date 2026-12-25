"""Who gets which unused GR: one ledger that every screen reads.

A sure Yes needs an open GR that names this invoice, or one that equals it with no other reading
possible, whatever the order of the invoices. Where two readings exist the answer is a suggestion.
A GR that names another invoice is never used here, whether or not the tracker has it.

Monthly services are the exception: a GR for one month may pay another month's invoice, so the
oldest invoice takes it. A GR that names a waiting invoice stays with it, unless the amount is the
same every month: then an older invoice with no GR is offered it first.
"""

from __future__ import annotations

import datetime as dt
import re
from collections import defaultdict
from dataclasses import dataclass, field, replace
from itertools import combinations, product
from typing import NamedTuple

from .references import credit_names, is_credit_for, names, names_another, numbers, unclear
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
REFERENCE, EQUAL, BATCH, ONLY_ONE, NO_MATCH, UNSURE, OTHER, GIVEN, LEANS = (
    "claim_reference",
    "claim_equal",
    "claim_batch",
    "claim_only_one",
    "claim_no_match",
    "claim_unsure",
    "claim_other",
    "claim_given",
    "claim_leans",
)

READINGS = 200  # the most ways of reading the credit memos on a PO that are all looked at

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
    doubt: str = ""  # why it may not be the GR that is open; a match by its amount is not sure
    undone: str = ""  # a reversal may have cancelled this one: nothing on it is sure
    wanted: bool = False  # a Ready to Record invoice waits for GR too, but another one fits it
    fits: int | None = None  # the row of the invoice that it equals less a nameless credit memo
    spent: bool = False  # it is as much as a recorded invoice, which has probably used it

    @property
    def reference(self) -> str:
        return self.receipt.reference if self.receipt else ""

    @property
    def date(self) -> dt.date:
        return (self.receipt.date if self.receipt else None) or dt.date.min


class Memo(NamedTuple):
    """A recorded credit memo. ``seen``: SAP's list has it, or was made before it (False), or on
    the same day (None: nobody knows)."""

    number: str
    amount: float
    day: dt.date | None
    booked: dt.date
    seen: bool | None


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
    nameless: float = 0.0  # the part of it from credit memos that name no invoice
    lender: str = ""  # the vendor whose nameless credit memos on this PO may be for this one
    turn: int = 0  # its place in the line for them, the oldest first
    memos: tuple[tuple[int, float], ...] = ()  # those credit memos: row and amount
    maybe: tuple[tuple[int, float], ...] = ()  # the same, also when another invoice has a split
    oldest: bool = False  # one that fits no invoice exactly goes to the oldest: a monthly PO
    open_credit: bool = False  # a credit memo on its POs names no invoice: only a Yes can be sure
    date: dt.date | None = None  # None: not known, or its PO is only a guess
    refused: bool = False  # a person marked its GR = Yes as Wrong
    ready: bool = False  # a person already matched it
    no_vendor: bool = False  # and only its vendor is missing
    shared: bool = False  # one share of an invoice that several POs carry
    month: int | None = None
    twin: int | None = None  # the row of the same invoice, entered before this one
    got: list[Used] = field(default_factory=list)
    notes: list[tuple[str, str, str]] = field(default_factory=list)  # kind, sentence, PO
    unsure: bool = False
    unsure_yes: bool = False  # a Yes is only a suggestion; a Partial stays as it is
    unmatched: bool = False
    short_in_batch: bool = False  # the batch is a little short, within its tolerance
    given_to: int | None = None  # the row of the older invoice that has the GR naming this one
    whole: bool = False  # it has GR for its amount before the credit memos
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
        if (kind, text, self.pos[0]) not in self.notes:
            self.notes.append((kind, text, self.pos[0]))

    def doubt(self, text: str) -> None:
        if not self.ready:  # a person already matched it
            self.unsure = True
            self.say(UNSURE, text)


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


def reversals(rows: list) -> tuple[set[int], set[int], set[int]]:
    """(reversals, receipts they cancel, other receipts that may be the cancelled one), by id: the
    same line and amount, posted before it. ``rows`` are newest first."""
    back: set[int] = set()
    gone: set[int] = set()
    maybe: set[int] = set()
    for i, x in enumerate(rows):
        if x.amount >= 0:
            continue
        back.add(id(x))
        same = [
            y
            for y in rows[i + 1 :] + [z for z in rows[:i] if z.date == x.date]
            if y.line == x.line and abs(y.amount + x.amount) < CENT and id(y) not in gone
        ]
        if not same:
            continue
        digits = re.sub(r"\D", "", x.reference)
        said = [y for y in same if y.reference == x.reference] or [
            y for y in same if any(len(n) >= 3 and n in digits for n in _digits(y.reference))
        ]
        gone.add(id((said or same)[0]))
        if not (said and digits) and len({y.reference for y in same}) > 1:
            maybe |= {id(y) for y in same}
    return back, gone, maybe - gone


def _digits(reference: str) -> list[str]:
    return [re.sub(r"\D", "", n) for n in numbers(reference)]


@dataclass
class _Booked:
    """What the recorded invoices have used of a PO's GR lines, each less its credit memos."""

    spent: dict[int, int] = field(default_factory=dict)  # receipt: the place of its invoice
    rest: dict[int, float] = field(default_factory=dict)  # invoices with no GR found, and how much
    borrowed: set[int] = field(default_factory=set)  # receipts that name an invoice that waits
    settled: list[tuple[Memo, int | None]] = field(default_factory=list)  # and their invoice
    left: list[Memo] = field(default_factory=list)  # their GR is still on the PO
    maybe: list[Memo] = field(default_factory=list)  # the same, but there is another reading


def _invoiced(free: list[list], recorded: list[tuple], memos: list[Memo], back: list[Memo],
              last: int, waiting: list[tuple]) -> _Booked:  # fmt: skip
    """The receipts that recorded invoices have used: the one that names it, or else one that
    equals it, or one day's together. The oldest first, as SAP does. A credit memo makes an
    invoice's GR that much smaller when it was posted less the credit, never posted, or reversed
    (``back``). Another one's GR waits for its reversal.

    ``waiting`` is given on a monthly PO: when the amount is the same every month, an older invoice
    (one of the first ``last``) may have been recorded with the GR that names a newer one."""
    out = _Booked()
    spent, rest = out.spent, out.rest
    short: dict[int, float] = {}
    for n, (number, net, *_) in enumerate(recorded):
        named = [f for f in free if names(f[0].reference, number)]
        spent |= {id(f[0]): n for f in named}
        if named:
            short[n] = round(net - sum(f[1] for f in named), 2)
        elif net > CENT:
            rest[n] = net

    def able(n: int, until: dt.date | None) -> list[list]:
        mine = [
            f
            for f in free
            if id(f[0]) not in spent
            and not names_another(f[0].reference, recorded[n][0])
            and (until is None or not f[0].date or f[0].date <= until)
        ]
        first, day = dt.date.min, recorded[n][2]

        def key(f):  # with credit memos it matters whose is whose: the nearest to its own date
            far = abs((f[0].date - day).days) if memos and day and f[0].date else 0
            return far, f[0].date or first, f[0].doc

        return sorted(mine, key=key)

    def find(n: int, net: float, allowed, until: dt.date | None = None) -> list | None:
        mine = able(n, until)
        days: dict = defaultdict(list)
        for f in mine:
            days[f[0].date].append(f)
        groups = [[f] for f in mine] + list(days.values())
        return next((g for g in groups if abs(sum(f[1] for f in g) - net) <= allowed(net)), None)

    def there(n: int, net: float, until: dt.date) -> bool:
        """Up to three GR lines add up to it, as they are or as they were posted."""
        few = able(n, until)[:LINES]
        some = [x for k in (1, 2, 3) for x in combinations(few, k)]
        return any(
            _near(sum(f[1] for f in x), net) or _near(sum(f[0].amount for f in x), net)
            for x in some
        )

    def equal(some: list[int], early: bool = False) -> None:
        for allowed in (lambda net: CENT, tolerance):  # the ones to the cent first
            for n in some:
                until = recorded[n][3] if early else None
                if n in rest and (group := find(n, rest[n], allowed, until)):
                    spent.update({id(f[0]): n for f in group})
                    del rest[n]

    theirs = {
        m: [n for n, x in enumerate(recorded) if is_credit_for(m.number, x[0])] for m in memos
    }
    named = {n for some in theirs.values() for n in some}
    equal([n for n in rest if n not in named], early=True)  # posted when it was recorded
    units = [[m for m in memos if theirs[m] == [n]] for n in sorted(named)]
    units = [u for u in units if len(u) > 1] + [[m] for m in memos]

    def surest(u: list[Memo]) -> tuple:  # a memo that names its invoice, then a reversed one
        waits = not all(m in back for m in u)
        return not theirs[u[0]], -len(u), waits, -sum(m.amount for m in u), u[0].number

    units.sort(key=surest)
    done: list[Memo] = []
    known, loose = ([u for u in units if bool(theirs[u[0]]) == x] for x in (True, False))
    turns = [(u, bare) for u in known for bare in (False, True)]
    turns += [(u, bare) for bare in (False, True) for u in loose]  # a GR says more than none
    for unit, bare in turns:
        if any(m in done for m in unit):
            continue
        less, until = round(sum(m.amount for m in unit), 2), max(m.booked for m in unit)
        may = theirs[unit[0]]
        if not may and not credit_names(unit[0].number):
            # not for an invoice of a later date
            may = [n for n, x in enumerate(recorded) if not x[2] or x[2] <= until]
        for allowed, n in product((lambda net: CENT, tolerance), may):
            if n in short and abs(short[n] - less) <= CENT and not bare:
                group, whole = [], False
                del short[n]
            elif n in rest and rest[n] - less >= -CENT and bare == (rest[n] - less <= CENT):
                net = round(rest[n] - less, 2)
                group = [] if bare else find(n, net, allowed, until)
                early = min(until, recorded[n][3] or until)
                if group is None or (
                    not group and there(n, rest[n], early) and not all(m in back for m in unit)
                ):
                    continue
                spent.update({id(f[0]): n for f in group})
                # the GR of the whole invoice is there too, or the part that the memo would leave
                whole = there(n, rest[n], early if group else until) or there(n, less, early)
                del rest[n]
            else:
                continue
            done += unit
            out.settled += [(m, n) for m in unit]
            out.maybe += [m for m in unit if whole and m not in back]
            break
    equal(sorted(named))
    equal(sorted(rest))
    out.settled += [(m, None) for m in memos if m not in done and m in back]
    out.left = [m for m in memos if m not in done and m not in back]
    paid = [net for _, net, *_ in recorded[:last] if net > CENT]
    if waiting and rest and paid and _alike(paid):
        old = [(recorded[n][2], recorded[n][0], n) for n in rest if n < last and recorded[n][2]]
        for day, _, n in sorted(old):
            net = rest[n]
            mine = [
                f
                for f in free
                if id(f[0]) not in spent
                and abs(f[1] - net) <= tolerance(net)
                and any(d and d > day and names(f[0].reference, x) for x, d in waiting)
            ]
            if mine:
                used = id(min(mine, key=lambda f: (f[0].date or dt.date.min, f[0].doc))[0])
                spent[used] = n
                out.borrowed.add(used)
    return out


def _sums(amounts: list[float], most: int) -> dict[int, list[tuple]]:
    """What up to ``most`` of the amounts add up to, in cents, with the ones that do."""
    out: dict[int, list[tuple]] = defaultdict(list)
    cents = [round(a * 100) for a in amounts]
    for n in range(1, most + 1):
        for some in combinations(cents, n):
            out[sum(some)].append(some)
    return out


def _replaceable(drawn: list[Piece], left: list[float]) -> list[Piece]:
    """The pieces that may not be the open ones: some of the drawn lines and some of the others
    add up to the same. A line of the same amount is no other reading. Up to three lines on
    each side are tried. ``left``: the amounts of the lines that were not drawn."""
    whole = [p for p in drawn if p.amount > p.full - CENT]
    cut = next((p for p in drawn if p.amount <= p.full - CENT), None)
    out = []
    ways = [(0, _sums(left[:LINES], 3))]
    if cut:  # without the part of a line that was drawn, that line may be open as a whole
        ways.append((round(cut.amount * 100), _sums([cut.full, *left][:LINES], 3)))
        if ways[1][0] in ways[1][1]:
            out.append(cut)
    for p in whole:
        mine = round(p.amount * 100)
        others = [round(x.amount * 100) for x in whole if x is not p][:LINES]
        more = [0, *others, *(sum(x) for x in combinations(others, 2))]
        if any(
            mine not in some
            for less, sums in ways
            for x in more
            for some in sums.get(less + mine + x, ())
        ):
            out.append(p)
    return out


def _own_reversals(rows: list, memos: list[Memo], recorded: list[tuple], waiting: list[tuple]):
    """The reversals that were posted for a recorded credit memo, when it is clear which receipt
    they make smaller: one that is as much as an invoice that the memo may be for, the nearest to
    that one's date. Returns the reversals (id), how much comes off each receipt (id), and those
    memos."""
    back: set[int] = set()
    cut: dict[int, float] = {}
    done: list[Memo] = []
    first = dt.date.min
    theirs = {m: [x for x in recorded if is_credit_for(m.number, x[0])] for m in memos}
    named = [m for m in memos if theirs[m]]
    loose = [m for m in memos if not theirs[m] and not credit_names(m.number)]
    for some, x in product((named, loose), rows[::-1]):  # the ones whose invoice is known first
        if id(x) in back:
            continue
        same = [m for m in some if m not in done and abs(x.amount + m.amount) <= CENT]
        said = [m for m in same if names(x.reference, m.number)]
        late = [m for m in same if m.day and x.date and x.date >= m.day]
        found = None
        for m in said or sorted(late, key=lambda m: (m.booked, m.number)):
            for number, net, day, *_ in theirs[m] or recorded:
                for y in rows:
                    if (
                        abs(y.amount - net) <= CENT
                        and net >= m.amount - CENT
                        and id(y) not in cut
                        and y.line == x.line
                        and (y.date or first) <= (x.date or dt.date.max)
                        and not names_another(y.reference, number)
                        and not any(names(y.reference, n) for n, _ in waiting)
                    ):
                        far = abs(((y.date or first) - (day or first)).days)
                        key = (not names(y.reference, number), far, y.date or first, y.doc)
                        if found is None or key < found[0]:
                            found = (key, y)
            if found:
                back.add(id(x))
                cut[id(found[1])] = m.amount
                done.append(m)
                break
    return back, cut, done


@dataclass
class Opened:
    """The unused GR of a PO: what is open, and the other ways to read it."""

    pieces: list[Piece]
    late: list[tuple[str, float]]  # recorded since the exports: what each one takes off it
    others: dict[str, list[Piece]] = field(default_factory=dict)  # LEFT and TAKEN
    left: list[Memo] = field(default_factory=list)  # whose GR may still wait for its reversal
    seen: float = 0.0  # what SAP's list has of the credit memos of the day of the exports


LEFT, TAKEN = "left", "taken"  # by a recorded credit memo, and by a recorded invoice


def open_pieces(
    po: str,
    lines: dict[str, float],
    receipts: list,
    recorded: list[tuple[str, float, dt.date | None, dt.date | None]],
    waiting: list[tuple[str, dt.date | None]],
    monthly: bool,
    memos: list[Memo] = (),
    late: list[tuple[str, float]] = (),
) -> Opened:
    """The GR lines that make up what each PO line has received and not invoiced (``lines``).

    First the ones that name an invoice that waits (``waiting``: number and date), then the newest,
    because SAP invoices use up the oldest first, and last the ones that name or equal an invoice
    already recorded (``recorded``: number, net amount, its date and when it was recorded). A
    reversal cancels the receipt of its amount, or else the ones before it.

    ``memos``: the recorded credit memos. An invoice has used what it is less its own. What one of
    them left on the PO is no waiting invoice's: the reading without it is in ``others``. ``late``
    are the invoices recorded since the exports, which SAP's list does not have."""
    rows = newest_first(receipts)
    every = [*recorded, *((number, amount, None, None) for number, amount in late)]
    own, cuts, undone = _own_reversals(rows, memos, every, waiting)
    others = [x for x in rows if id(x) not in own]
    back, gone, maybe = reversals([x for x in others if id(x) not in cuts])
    free: list[list] = []
    cancel: dict[str, float] = defaultdict(float)
    paired: dict = {}
    for x in rows:
        if id(x) in gone:
            paired[x.line, round(x.amount, 2)] = paired.get((x.line, round(x.amount, 2)), 0) + 1
    for x in others:
        if id(x) in back:
            k = (x.line, round(-x.amount, 2))
            if paired.get(k):
                paired[k] -= 1
            else:
                cancel[x.line] += -x.amount
        elif id(x) not in gone and x.amount > 0:
            has = round(x.amount - cuts.get(id(x), 0.0), 2)
            cut = min(cancel[x.line], has)
            cancel[x.line] -= cut
            if has - cut > CENT:
                free.append([x, round(has - cut, 2)])
    still = unreversed(others, [m for m in memos if m not in undone])
    booked = _invoiced(
        free,
        every,
        memos,
        [m for m in memos if m not in still],
        len(recorded),
        waiting if monthly else [],
    )

    takes, full = [amount for _, amount in late], [amount for _, amount in late]
    unseen = []  # SAP's list may not know yet that these made a recorded invoice smaller
    for m, n in booked.settled:
        if m.seen:
            continue
        if n is None or n < len(recorded):
            unseen.append(m)
            continue
        takes[n - len(recorded)] = round(takes[n - len(recorded)] - m.amount, 2)
        if m not in booked.maybe:
            full[n - len(recorded)] = takes[n - len(recorded)]
    has = round(sum(f[1] for f in free if id(f[0]) not in booked.spent), 2)
    want = round(sum(lines.values()) - sum(takes), 2)
    loose = bool(booked.rest) or any(abs(net) <= CENT for _, net, *_ in recorded)
    over = None if loose or booked.borrowed else round(has - want, 2)
    left, gives, sure, inside = _account(booked, unseen, over)
    short = min(sum(x for x in lines.values() if x < 0), 0)
    more = max(round(sum(m.amount for m in gives) + short, 2), 0.0)
    less = max(round(sum(m.amount for m in gives if m in sure) + short, 2), 0.0)
    waits = [n for n, _ in waiting]
    newer = [number for number, _ in late]
    late = [x for x in zip(newer, takes, strict=True) if x[1] > CENT]

    def draw(spent, extra: float) -> list[Piece]:
        return _draw(po, lines, free, spent, extra, waits, maybe)

    used = {x for x, n in booked.spent.items() if n < len(recorded)}
    out = Opened(draw(used, more), late, left=left)
    out.seen = round(sum(m.amount for m in memos if inside and m.seen is None), 2)
    trial = [replace(p) for p in out.pieces]
    for number, take in late:
        use_up(trial, number, take, waits)
    mine = {id(p.receipt): p for p in trial}
    lent = any(
        mine[id(p.receipt)].left < p.left - CENT
        and any(names(p.reference, n) for n in waits)
        and not any(names(p.reference, number) for number, _ in late)
        for p in out.pieces
    )
    if booked.borrowed or lent:
        out.others[TAKEN] = draw(used - booked.borrowed, more)
    if left or less < more or full != takes:
        out.others[LEFT] = draw(used, less)
        for m in left:
            _without(out.others[LEFT], m, waits, loose)
    for kind, pieces in out.others.items():
        for number, take in zip(newer, full, strict=True) if kind == LEFT else late:
            use_up(pieces, number, take, waits, keep=True)
    return out


def _account(booked: _Booked, gives: list[Memo], over: float | None) -> tuple:
    """Which recorded credit memos left GR on the PO, which of ``gives`` SAP's list still lacks, and
    the ones of those that are certain, and whether SAP's list has the credit memos of the day of
    the exports for sure. ``over``: how much more GR there is than SAP has open, when
    each recorded invoice's GR is known. The one reading that makes it exact is the right one:
    the credit memos of the day of the exports are all in SAP's list, or none is."""
    ways = []
    for inside in (True, False):
        mine = [m for m in gives if m.seen is False or not inside]
        left = [m for m in booked.left if m.seen or (inside and m.seen is None)]
        also = [m for m in booked.maybe if m.seen or (inside and m.seen is None)]
        rest = -1.0 if over is None else round(over - sum(m.amount for m in mine), 2)
        ways += [(rest + sum(m.amount for m in x), x + also, mine, inside) for x in (left, [])]
    if over is not None:
        for off, left, mine, inside in (ways[0], ways[2], ways[1], ways[3]):
            if abs(off) <= CENT:
                return left, mine, [m for m in mine if m not in booked.maybe], inside
    left = [m for m in [*booked.left, *booked.maybe] if m.seen is not False]
    return left, gives, [], False


def _without(pieces: list[Piece], memo: Memo, waits: list[str], loose: bool) -> None:
    """Takes off what a recorded credit memo left: GR posted before it was recorded, that names no
    waiting invoice. A later one too when a recorded invoice may have used the older ones."""
    need = memo.amount
    for p in sorted(pieces, key=lambda p: (not p.spent, p.date)):
        if any(names(p.reference, n) for n in waits):
            continue
        if p.receipt and p.date > memo.booked and not p.spent and not loose:
            continue
        take = round(min(p.left, need), 2)
        p.left, need = round(p.left - take, 2), round(need - take, 2)
        p.amount = p.left
    pieces[:] = [p for p in pieces if p.left > CENT]


def _draw(po: str, lines, free, spent, extra: float, waits, maybe) -> list[Piece]:
    """The open GR lines, and ``extra`` of the ones that no recorded invoice has used."""

    def tier(x) -> int:
        if id(x) in spent:
            return 2
        return 0 if x.reference and any(names(x.reference, n) for n in waits) else 1

    free = sorted(([x, left] for x, left in free), key=lambda f: tier(f[0]))
    out: list[Piece] = []

    def draw(need: float, line: str | None, most: int = 2) -> float:
        mine = [f for f in free if line is None or f[0].line == line]
        for f in mine:
            if need <= CENT:
                break
            if f[1] > CENT and tier(f[0]) <= most:
                take = round(min(f[1], need), 2)
                piece = Piece(po, f[0], take, f[1], take, spent=tier(f[0]) == 2)
                if id(f[0]) in maybe:
                    piece.undone = (
                        f"A GR of {{0}} on PO {po} was reversed, and SAP does not say which one. "
                        "Check that this one still stands."
                    )
                out.append(piece)
                f[1], need = round(f[1] - take, 2), round(need - take, 2)
        drawn = [p for p in out if p.receipt and any(p.receipt is f[0] for f in mine)]
        taken = {id(p.receipt) for p in drawn}
        for level in {tier(p.receipt) for p in drawn}:
            left = [f[1] for f in mine if id(f[0]) not in taken and tier(f[0]) == level]
            for p in _replaceable([p for p in drawn if tier(p.receipt) == level], left):
                p.doubt = (
                    f"PO {po} has more GRs than are open, and SAP does not say which ones are. "
                    "Check that this one is not invoiced yet."
                )
        return need

    rest = round(sum(draw(need, line) for line, need in lines.items() if need > CENT), 2)
    rest = draw(rest, None)
    if rest > CENT:
        out.append(Piece(po, None, rest, rest, rest))
    if extra > CENT:
        draw(extra, None, 1)
    merged: dict[int, Piece] = {}
    for x in out:
        same = merged.get(id(x.receipt))
        if same and x.receipt:
            same.amount = same.left = round(same.amount + x.amount, 2)
        else:
            merged[id(x.receipt)] = x
    return list(merged.values())


def use_up(
    pieces: list[Piece], number: str, amount: float, waits: list[str] = (), keep: bool = False
) -> None:
    """Takes an invoice that SAP's list does not show yet off the unused GR. A GR that names a
    waiting invoice (``waits``) goes last, or not at all (``keep``)."""

    def theirs(p: Piece) -> bool:
        return not names(p.reference, number) and any(names(p.reference, n) for n in waits)

    order = sorted(
        pieces,
        key=lambda p: (
            not names(p.reference, number),
            theirs(p),
            not p.spent,
            names_another(p.reference, number),
            abs(p.left - amount) > CENT,
            p.date,
        ),
    )
    for p in order:
        if keep and theirs(p):
            continue
        take = round(min(p.left, amount), 2)
        p.left, amount = round(p.left - take, 2), round(amount - take, 2)
        p.amount = p.left
        if amount <= CENT:
            break


def unreversed(receipts: list, memos: list[Memo]) -> list[Memo]:
    """The recorded credit memos whose GR was not reversed, as far as the GR lines show. A reversal
    of the same amount is the memo's own when it names it, when it was posted since the memo's
    date, or when it cancels no receipt of that amount."""
    rows = newest_first(receipts)
    _, gone, _ = reversals(rows)
    cancelled = [(x.line, x.amount) for x in rows if id(x) in gone]
    back = [x for x in rows if x.amount < 0]
    out = []
    for m in memos:
        mine = [
            x
            for x in back
            if abs(x.amount + m.amount) <= CENT
            and (
                names(x.reference, m.number)
                or (m.day and x.date and x.date >= m.day)
                or not any(n == x.line and abs(a - m.amount) <= CENT for n, a in cancelled)
            )
        ]
        if mine:
            back.remove(mine[0])
        else:
            out.append(m)
    rest = sum(-x.amount for x in back if (x.line, -x.amount) not in cancelled)
    return [] if out and abs(rest - sum(m.amount for m in out)) <= CENT else out


# why another invoice on the PO is not in line for its GR
UNKNOWN = "has no amount that AP can read"
MISFIT = "is from another vendor, company or currency"
MISTYPED = "has another company or currency than the PO"  # but the PO's vendor
NO_COMPANY = "has no company that AP can read"
NO_STATUS = "has a status that AP does not know"
SUGGESTED = "it is suggested for"


LINES = 25  # how many lines are tried together, so that long lists stay quick


# -- sharing out --------------------
def share_out(
    takers: list[Taker],
    pieces: list[Piece],
    monthly: bool,
    unknown: str,
    money_text,
    paid: list[float],
    unshown: float,
    others: list[tuple[list[Piece], str]] = (),
) -> dict[int, int]:
    """Gives the GR of POs that belong together to the invoices waiting on them. ``takers`` are in
    their order: Ready to Record first, then the oldest. ``unknown``: what is wrong with
    another invoice that is on these POs and not in line. ``paid``: the net amounts of the
    invoices already recorded on them.

    ``unshown``: how much more is recorded on them than SAP's list shows as invoiced.

    First without the credit memos: an invoice that has whole GR lines for its full amount keeps
    them, so that a credit memo weakens no clear answer. The rest is shared out with them. A
    credit memo that names no invoice may be for any of them, so a Yes that needs it is a
    suggestion. It goes with the invoice whose GR matches exactly with it. Those are returned: the
    row of the memo, and of the invoice. Without such a match it goes with the oldest on a monthly
    PO, and with none on another PO. While it is not known whose it is, only a Yes that is clear
    without it is sure.

    ``others``: the other ways to read the GR of these POs, each with the reason. An answer that
    does not hold in all of them is a suggestion."""
    # a third invoice changes nothing for the others, so this looks at all of them
    same = not unknown and _alike([_full(t) for t in takers] + paid)
    args = (monthly, unknown, money_text, paid, unshown, same)
    start = _copies(takers, pieces)
    to = _all_fit(takers, pieces, _who_fits(takers, pieces), args)
    if to:
        _give_credits(takers, to)
    _with_credits(takers, pieces, args)
    _in_every_reading(takers, start, args)
    _in_other_readings(takers, start[0], others, args)
    return to


def _in_other_readings(takers: list[Taker], start: list[Taker], others, args) -> None:
    """What a recorded credit memo left on the PO is no invoice's, and a GR that names an invoice is
    not another one's. An answer that needs that is a suggestion, also a Partial."""
    for pieces, why in others:
        trial, copies = _copies(start, pieces)
        share_out(trial, copies, *args[:-1])
        for t, u in zip(takers, trial, strict=True):
            if not t.got or t.unsure:
                continue
            other = u.waits or u.unsure_yes if not t.waits else abs(u.has - t.has) > CENT
            if t.ready and (other or _leans(u) and not _leans(t)):
                # a person said Yes: that stays, but it has to be checked
                t.unsure = t.waits
                t.say(UNSURE if t.waits else LEANS, why)
            elif u.unsure or other:
                t.doubt(why)


def _leans(t: Taker) -> bool:
    """It has enough only because a credit memo that names no invoice may be for it."""
    return not t.waits and t.nameless > CENT and t.has < t.need + t.nameless - tolerance(t.need)


def _copies(takers: list[Taker], pieces: list[Piece]) -> tuple[list[Taker], list[Piece]]:
    return [replace(t, got=[], notes=[]) for t in takers], [replace(p) for p in pieces]


def _in_every_reading(takers: list[Taker], start, args) -> None:
    """A nameless credit memo may be for any of its invoices, or for none here. A sure Yes has to be
    a Yes in all of these readings, each worked out as if the memos named those invoices. One GR
    that equals the invoice is enough on its own (Arko, Dec 2026), but not when the memo was given
    to another invoice because of that GR."""
    at = []
    for n, t in enumerate(takers):
        if not t.got or t.waits or t.ready or t.unsure or t.unsure_yes:
            continue
        if any(u.piece.fits not in (None, t.row) for u in t.got):
            _which_invoice(t)
        elif t.nameless > CENT or not _whole(t) or len({id(u.piece) for u in t.got}) > 1:
            at.append(n)
    memos: dict[int, tuple[float, list[int]]] = {}
    for n, t in enumerate(takers):
        for memo, amount in t.maybe:
            memos.setdefault(memo, (amount, []))[1].append(n)
    ways = 1
    for _, whose in memos.values():
        ways *= len(whose) + 1
    if not memos or not at:
        return
    if ways > READINGS:  # too many to look at: only a GR that names the invoice is sure
        for n in at:
            if any(u.how != "reference" for u in takers[n].got):
                _which_invoice(takers[n])
        return
    for pick in product(*((None, *whose) for _, whose in memos.values())):
        trial, copies = _copies(*start)
        for t in trial:
            _lower(t, -t.nameless)
            t.lender, t.memos, t.open_credit = "", (), False
        for (amount, _), n in zip(memos.values(), pick, strict=True):
            if n is not None:
                less = round(min(amount, trial[n].need), 2)
                trial[n].need = round(trial[n].need - less, 2)
                trial[n].credit = round(trial[n].credit + less, 2)
        _with_credits(trial, copies, args)
        for n in at:
            if trial[n].waits:
                _which_invoice(takers[n])
        at = [n for n in at if not trial[n].waits]


def _give_credits(takers: list[Taker], to: dict[int, int]) -> None:
    """Sets what the nameless credit memos lower: the ones in ``to`` (memo row: invoice row) the
    invoice there, the others the oldest first on a monthly PO, and none on another PO."""
    order = {memo: n for n, memo in enumerate(to)}
    for t in takers:
        if t.lender:
            _lower(t, -t.nameless)
    for t in [t for t in takers if t.lender and t.turn == 0]:
        line = sorted(_lenders(takers, t), key=lambda x: x.turn)
        for memo, amount in sorted(t.memos, key=lambda m: order.get(m[0], len(order))):
            if memo not in to and not t.oldest:
                continue
            for x in sorted(line, key=lambda x: x.row != to.get(memo)):
                less = round(min(amount, x.need), 2)
                if less > CENT:
                    _lower(x, less)
                    amount = round(amount - less, 2)


def _who_fits(takers: list[Taker], pieces: list[Piece]) -> dict[int, int]:
    """The nameless credit memos (row) that make an invoice's own GR match within the
    tolerance, with that invoice (row): one memo, or up to three that are the exact difference
    together. The oldest invoice first. Never a part of a bigger GR, nor a GR that is as much as
    another whole invoice."""
    to: dict[int, int] = {}
    used: set[int] = set()
    for t in sorted((t for t in takers if t.lender), key=lambda t: t.turn):
        full = _full(t)
        mine = [p for p in pieces if p.po in t.pos and p.left > CENT]
        own = [p for p in mine if names(p.reference, t.number)]
        others = [x for x in takers if x is not t and set(x.pos) & set(t.pos)]
        free = [p for p in mine if not names_another(p.reference, t.number) and id(p) not in used]
        ways = [own] if own else [g for g, _ in reversed(_groups(free))]
        sums = [(round(sum(p.left for p in g), 2), g) for g in ways]
        if whole := next((g for has, g in sums if _near(has, full)), None):
            used |= {id(p) for p in whole}  # its own GR is no other one's
            continue
        if not own:
            sums = [(has, g) for has, g in sums if not any(_near(has, _full(x)) for x in others)]
        memos = [m for m in t.memos if m[0] not in to]
        found = next(
            (
                (some, g)
                for n in (1, 2, 3)
                for some in combinations(memos, n)
                for has, g in sums
                if (net := round(full - sum(a for _, a in some), 2)) > CENT and _near(has, net)
            ),
            None,
        )
        if found:
            to |= {memo: t.row for memo, _ in found[0]}
            used |= {id(p) for p in found[1]}
            for p in found[1]:
                p.fits = t.row
    return to


def _all_fit(takers: list[Taker], pieces: list[Piece], to: dict[int, int], args) -> dict[int, int]:
    """``to``, and the credit memos that fit no single invoice when all the invoices less all of
    them are exactly all of the GR. Which invoice they come off then changes no answer. Not for a
    monthly PO, where they go to the oldest anyway."""
    rest = {
        memo: t.row
        for t in takers
        if t.lender and t.turn == 0 and not t.oldest
        for memo, _ in t.memos
        if memo not in to
    }
    if not rest:
        return to
    trial, copies = _copies(takers, pieces)
    _give_credits(trial, to | rest)
    if not _near(round(sum(p.left for p in copies), 2), round(sum(t.need for t in trial), 2)):
        return to
    _with_credits(trial, copies, args)
    return to if any(t.waits for t in trial) else to | rest


def _near(has: float, want: float) -> bool:
    return abs(round(has - want, 2)) <= max(tolerance(want), CENT)


def _lenders(takers: list[Taker], t: Taker) -> list[Taker]:
    """The invoices that the same nameless credit memos may be for."""
    return [x for x in takers if t.lender and x.lender == t.lender and x.pos == t.pos]


def _lower(t: Taker, amount: float) -> None:
    t.need = round(t.need - amount, 2)
    t.credit, t.nameless = round(t.credit + amount, 2), round(t.nameless + amount, 2)


def _with_credits(takers: list[Taker], pieces: list[Piece], args) -> None:
    nameless = any(t.open_credit for t in takers)
    named = [n for n, t in enumerate(takers) if t.credit - t.nameless > CENT]
    alone, copies = _trial(takers, pieces, False, args) if nameless else ([], [])
    first, seen = alone, copies
    if named:  # what a named credit memo lowers must be clear at its full amount too
        every, others = _trial(takers, pieces, True, args)
        if all(_sure(every[n]) and _whole(every[n]) for n in named):
            first, seen = every, others
    keep, clear = [], []
    if first:
        done = first is alone and all(_sure(a) for a in alone)
        clear = [
            n
            for n, a in enumerate(first)
            if done or (_sure(a) and (_whole(a) or all(u.how == "reference" for u in a.got)))
        ]
        keep = clear + [
            n
            for n, a in enumerate(first)
            if n not in clear
            and first is alone
            and takers[n].need <= CENT
            and a.got
            and not a.waits
        ]
        _keep(takers, pieces, first, seen, keep)
    rest = [n for n in range(len(takers)) if n not in keep]
    _share([takers[n] for n in rest], pieces, *args)
    for n, t in enumerate(takers) if alone else ():
        t.open_credit, a = True, alone[n]
        if n in rest and t.waits and not t.given_to and a.given_to:
            t.given_to = a.given_to
            t.notes += [x for x in a.notes if x[0] == GIVEN]
        # sure is only what is clear whoever the credit memos are for, and no choice of ours
        if not t.got or t.waits or t.ready:
            continue
        if n not in clear or any(u.piece.wanted for u in t.got):
            if _sure(t) or a.waits:
                _which_invoice(t)


def _which_invoice(t: Taker) -> None:
    t.unsure_yes = True
    t.say(
        UNSURE,
        "The credit memo does not say which invoice it is for. Check that the GR is for this one.",
    )


def _full(t: Taker) -> float:
    """The amount before the credit memos that name no invoice."""
    return round(t.need + t.nameless, 2)


def _trial(takers, pieces, every: bool, args) -> tuple[list[Taker], list[Piece]]:
    """The GR shared out on copies, without the credit memos: ``every`` one, or the nameless."""
    trial = []
    for t in takers:
        less = t.credit if every else t.nameless
        need, credit = round(t.need + less, 2), round(t.credit - less, 2)
        trial.append(replace(t, need=need, credit=credit, nameless=0.0, got=[], notes=[]))
    copies = [replace(p) for p in pieces]
    _share(trial, copies, *args)
    return trial, copies


def _whole(t: Taker) -> bool:
    """It has whole GR lines, not a part of one that others may share."""
    used: dict[int, float] = defaultdict(float)
    for u in t.got:
        used[id(u.piece)] += u.amount
    return bool(t.got) and all(
        u.piece.amount - used[id(u.piece)] <= tolerance(t.need) for u in t.got
    )


def _keep(takers, pieces, trial, copies, keep: list[int]) -> None:
    """These invoices keep what they got on the copies."""
    real = {id(c): p for c, p in zip(copies, pieces, strict=True)}
    used: dict[int, float] = defaultdict(float)
    for n, a in enumerate(trial):
        for u in a.got:
            used[id(u.piece)] += u.amount if n not in keep else 0.0
    for n in keep:
        t, a = takers[n], trial[n]
        t.got = [replace(u, piece=real[id(u.piece)]) for u in a.got]
        t.notes, t.unsure, t.unsure_yes, t.over = a.notes, a.unsure, a.unsure_yes, a.over
        t.short_in_batch, t.unmatched = a.short_in_batch, a.unmatched
        # what the GR has to cover without the nameless ones, or without any when that is nothing
        before = _full(t) if _full(t) > CENT else round(t.need + t.credit, 2)
        t.whole = before - t.has <= tolerance(before)
        for u in a.got:  # what others got on the copies is shared out again
            p = real[id(u.piece)]
            p.left, p.kept = round(u.piece.left + used[id(u.piece)], 2), u.piece.kept
            p.wanted = u.piece.wanted


def _sure(t: Taker) -> bool:
    return not (t.waits or t.unsure or t.unsure_yes)


def _share(
    takers: list[Taker],
    pieces: list[Piece],
    monthly: bool,
    unknown: str,
    money_text,
    paid: list[float],
    unshown: float,
    same: bool,
) -> None:
    by_month = monthly and not any(t.shared for t in takers)
    _named(takers, pieces, by_month)
    if by_month:
        waiting = [t for t in takers if t.waits and not t.twin]
        had = round(sum(p.left for p in pieces), 2)
        _oldest_first(takers, pieces)
        if len(waiting) == 1 and not unknown:
            _only_one_monthly(waiting[0], pieces, had, money_text)
        _older_before_named(takers, paid, same, money_text)
        _more_recorded(takers, pieces, paid, unshown, money_text)
    else:
        _month_named(takers, pieces)
        if monthly:
            _shared_oldest_first(takers, pieces)
        else:
            _one_delivery_each([t for t in takers if not t.twin], pieces, unknown, money_text)
            _one_delivery_each([t for t in takers if t.twin], pieces, unknown, money_text)
    if unknown:
        _may_be_for_the_unknown(takers, by_month, paid, unknown)
    for t in takers:
        named = [p for p in pieces if p.left > CENT and names(p.reference, t.number)]
        if named and not t.twin:
            t.over = round(t.over + sum(p.left for p in named if p.po in t.pos), 2)
        _say_what_is_knownotherwise(t, pieces, money_text)
        _say_what_is_not_sure(t, money_text)


def _may_be_for_the_unknown(takers, by_month: bool, paid: list[float], unknown: str) -> None:
    """Another invoice on the PO is in no line, because AP cannot read it or it does not fit. A GR
    that names no invoice may be that one's, unless that one is another vendor's and the GR equals
    this one. On a monthly PO with the same amount every month, a GR that names a newer invoice
    may be the older one's too (as in ``_older_before_named``)."""
    clear = ("reference", "month", "amount") if unknown == MISFIT else ("reference", "month")
    for t in takers:
        same = by_month and unknown != MISFIT and paid and _alike([_full(t), *paid])
        if t.got and (same or any(u.how not in clear for u in t.got)):
            t.doubt(f"Another invoice on the PO {unknown}. Check that the GR is not for it.")


def _named(takers: list[Taker], pieces: list[Piece], by_month: bool) -> None:
    """A GR whose reference names the invoice."""
    several: list[tuple[Taker, Piece]] = []
    for t in sorted(takers, key=lambda t: t.twin is not None):
        for p in pieces:
            if by_month and _month_only(p):
                continue  # January's rent may pay December's: the oldest takes it
            if p.po in t.pos and names(p.reference, t.number):
                had = t.has
                t.take(p, "reference", limit=round(max(t.short, 0) + t.credit, 2))
                if t.has > had and len(numbers(p.reference)) > 1:
                    several.append((t, p))
    for t, p in several:  # one GR for several invoices is sure when it covers them all
        others = [x for x in takers if x.row != t.row and names(p.reference, x.number)]
        strangers = len(numbers(p.reference)) > len({x.row for x in others}) + 1
        if any(x.waits for x in others) or (
            strangers and p.left <= CENT and p.amount >= p.full - CENT
        ):
            t.doubt(
                f"The GR names several invoices ({p.reference}) and does not cover them all. "
                "Check which one it is for."
            )


def _say_what_is_not_sure(t: Taker, money_text) -> None:
    if not t.got:
        return
    if t.twin:
        t.doubt(
            f"Row {t.twin} has the same vendor and invoice number. Check that it is not the same "
            "invoice entered twice."
        )
    for u in t.got:
        if u.piece.undone:
            t.doubt(u.piece.undone.format(money_text(u.piece.full)))
        if u.piece.receipt is None:
            t.doubt(
                f"PO {u.piece.po} has {money_text(u.piece.full)} received, but Material Documents "
                "has no GR line for it. Check it in SAP."
            )
        if u.how in ("amount", "batch", "only one") and unclear(u.piece.reference, t.number):
            t.doubt(
                f"The GR's reference is {u.piece.reference}, which does not clearly say that it is "
                "for this invoice."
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
        if used:
            t.doubt(
                f"The GR names {', '.join(unique(used))}. On a monthly service the oldest invoice "
                "takes it, so check that it may pay this one.",
            )


def _alike(amounts: list[float]) -> bool:
    return max(amounts) - min(amounts) <= tolerance(min(amounts))


def _older_before_named(takers: list[Taker], paid: list[float], same: bool, money_text) -> None:
    """The amount is the same every month, so a GR that names a newer invoice is offered to an
    older one that has none. The newest invoice gives first, so the ones between keep theirs.
    When a person said that the oldest one's is Wrong, each GR stays with the invoice it names.

    An older invoice that is Ready to Record comes first and without doubt: a person accepted
    it. Other invoices on the PO do not change that, whatever their amount."""
    if not paid:
        return
    able = [t for t in takers if t.date and not t.twin and len(t.pos) == 1]
    older = [t for t in able if t.waits and t.has <= CENT]
    for t in sorted(older, key=lambda t: (not t.ready, t.date)):
        if not t.ready and (t.refused or not same):
            return
        give = [
            n
            for n in able
            if n.pos == t.pos
            and n.date > t.date
            and n.got
            and not n.ready
            and not n.unsure
            and all(u.how == "reference" for u in n.got)
            and t.need - n.has <= tolerance(t.need)
            and _alike([_full(t), _full(n), *paid])
        ]
        if not give:
            continue
        n = max(give, key=lambda n: n.date)
        amount, refs = money_text(n.has), unique(u.piece.reference for u in n.got)
        for u in n.got:
            u.piece.left = round(u.piece.left + u.amount, 2)
        for u in n.got:
            t.take(u.piece, "oldest first", limit=round(_full(t) - t.has, 2))
            if u.piece.left <= tolerance(t.need):
                u.piece.left = 0.0
        n.got, n.given_to = [], t.row
        t.doubt(
            f"The GR names {', '.join(refs)}. This PO has the same amount every month, so the "
            f"oldest invoice without a GR is suggested. Check that it may pay this one and not "
            f"{n.number}."
        )
        what = "it counts for" if t.ready else SUGGESTED
        said = " and Ready to Record" if t.ready and not t.no_vendor else ""
        n.say(
            GIVEN,
            f"The GR of {amount} on PO {n.pos[0]} names this invoice, but {what} {t.number}, "
            f"which is older{said}: the amount is the same "
            "every month. This invoice waits for the next GR.",
        )


def _more_recorded(takers, pieces, paid: list[float], unshown: float, money_text) -> None:
    """The same amount every month, and SAP does not show all the recorded invoices yet. One of
    them may have used the GR that another invoice has now."""
    if sum(p.left for p in pieces) + CENT >= unshown or not paid:
        return
    for t in takers:
        if t.got and unshown > tolerance(_full(t)) and _alike([_full(t), *paid]):
            t.doubt(
                f"The tracker has {money_text(unshown)} more recorded on PO {t.pos[0]} than SAP "
                "shows as invoiced, so this GR may be used already. Check that it is for this one."
            )


def _only_one_monthly(t: Taker, pieces: list[Piece], had: float, money_text) -> None:
    """The only invoice waiting on a monthly PO, and a bigger GR: sure when the GR is a whole
    number of months."""
    rest = [u for u in t.got if u.how != "reference"]
    if t.waits or t.ready or not rest or _whole(t):
        return
    month = round(t.need + t.credit, 2)
    gr = round(sum({id(u.piece): u.piece.amount for u in rest}.values()), 2)
    for amount in (gr, had):
        months = round(amount / month)
        if months >= 2 and abs(amount - months * month) <= tolerance(months * month):
            return
    t.unsure_yes = True
    t.say(
        ONLY_ONE,
        f"PO {rest[0].piece.po} has {money_text(had)} of unused GR, which is more than this "
        "invoice and not a whole number of months. This is the only invoice waiting on the PO: "
        "check that the GR is for it.",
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


def _fits_another(takers: list[Taker], t: Taker, p: Piece) -> bool:
    """The GR line is as much as another invoice that waits, whole or less one credit memo."""
    return any(
        x is not t
        and not x.ready
        and x.waits
        and x.has <= CENT
        and p in _free(x, [p])
        and any(_near(p.left, _full(x) - a) for a in (0, *(a for _, a in x.memos)))
        for x in takers
    )


def _one_delivery_each(takers, pieces, unknown, money_text) -> None:
    for t in [t for t in takers if t.ready and t.waits]:  # a person already matched these
        mine = _free(t, pieces)
        exact = next((g for g, _ in reversed(_groups(mine)) if _equals(t, g) is not None), None)
        if not exact and any(x.memos for x in takers):
            fits = [p for p in mine if _fits_another(takers, t, p)]
            for p in fits:
                p.wanted = True
            mine = [p for p in mine if p not in fits]
        for p in exact or sorted(mine, key=lambda p: p.date):
            t.take(p, "amount" if exact else "oldest first")

    waiting = [t for t in takers if t.waits]
    unsettled = False  # a suggestion was made, so what is left may be somebody else's too
    while _equal_amounts([t for t in waiting if t.waits], pieces, unsettled, money_text):
        unsettled = any(t.unsure for t in waiting)
    left = [t for t in waiting if t.waits]
    if len(left) > 1 and len({tuple(sorted(t.pos)) for t in left}) == 1:
        _batch(left, pieces, unknown, unsettled, money_text)
        left = [t for t in left if t.waits]
    for t in left:
        mine = _free(t, pieces)
        pool = round(sum(p.left for p in mine), 2)
        if pool <= CENT:
            continue
        where = f"PO {', '.join(unique(p.po for p in mine))}"
        on = {p.po for p in mine}
        others = [x for x in waiting if x is not t and (x.waits or x.unsure) and set(x.pos) & on]
        if not others and not unknown:
            named = t.has > CENT
            if pool - t.short > tolerance(t.need) and not t.ready:
                t.unsure_yes = True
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
            if any(x.unsure for x in others):
                which = f"that may be for one of the {len(others) + 1} invoices waiting on it."
            elif others:
                which = f"that matches none of the {len(others) + 1} invoices waiting on it."
            else:
                which = f"and another invoice on it {unknown}."
            t.say(
                NO_MATCH,
                f"{where} has {money_text(pool)} of unused GR {which} Check which one it is for.",
            )


@dataclass
class _Match:
    """An invoice and GR that equal each other."""

    taker: Taker
    group: list[Piece]
    kind: str
    ids: frozenset[int] = frozenset()

    def __post_init__(self) -> None:
        self.ids = frozenset(id(p) for p in self.group)


def _matches(left: list[Taker], pieces: list[Piece]) -> dict[int, list[_Match]]:
    out: dict[int, list[_Match]] = {}
    for n, t in enumerate(left):
        found = [_Match(t, g, k) for g, k in _groups(_free(t, pieces)) if _equals(t, g) is not None]
        if found:
            out[n] = found
    return out


def _several(t: Taker, pieces: list[Piece]) -> list[_Match]:
    """Two or three GR lines of different days that equal the invoice together. That is no match,
    but it makes the others' matches unsure."""
    mine = _free(t, pieces)[:LINES]
    return [
        _Match(t, list(g), "several")
        for n in (2, 3)
        for g in combinations(mine, n)
        if _equals(t, list(g)) is not None
    ]


def _other_reading(
    me: int, own: list[_Match], matches: dict[int, list[_Match]]
) -> list[_Match] | None:
    """A way to give the GR to the other invoices that leaves none for this one. It is searched
    for whatever the order of the invoices, so a sure answer does not depend on it."""
    mine = [m.ids for m in own]
    apart: list[frozenset] = []  # this many matches of others are needed, at least
    for g in sorted(mine, key=len):
        if not any(g & x for x in apart):
            apart.append(g)
    rivals = {
        n: found
        for n, ms in matches.items()
        if n != me and (found := [m for m in ms if any(m.ids & g for g in mine)])
    }
    if all(len(m.ids) == 1 for ms in rivals.values() for m in ms) and len(rivals) < len(apart):
        return None
    steps = 0

    def look(taken: frozenset, used: frozenset, path: list[_Match]) -> list[_Match] | None:
        nonlocal steps
        steps += 1
        still = next((g for g in mine if not g & taken), None)
        if still is None or steps > 3000:  # too many ways to tell is not sure either
            return path
        tried = set()
        for n, found in rivals.items():
            if n in used:
                continue
            for m in found:
                kind = (m.ids, frozenset(x.ids for x in found))  # equal invoices are alike here
                if kind in tried or not m.ids & still or m.ids & taken:
                    continue
                tried.add(kind)
                if way := look(taken | m.ids, used | {n}, [*path, m]):
                    return way
        return None

    return look(frozenset(), frozenset(), [])


def _equal_amounts(left: list[Taker], pieces: list[Piece], unsettled: bool, money_text) -> bool:
    """All the unused GR, one day's or one line equals an invoice. True when one was found."""
    matches = _matches(left, pieces)
    maybe = matches | {
        n: found for n, t in enumerate(left) if n not in matches and (found := _several(t, pieces))
    }
    ways = {n: _other_reading(n, matches[n], maybe) for n in matches}
    for n, found in matches.items():
        t = found[0].taker
        m = next((m for m in found if all(p.left > CENT for p in m.group)), None)
        amount = _equals(t, m.group) if m else None
        if amount is None:  # an older invoice took it
            continue
        where = f"PO {', '.join(unique(p.po for p in m.group))}"
        day = fmt_date(max(p.date for p in m.group))
        had = t.has
        for p in m.group:
            t.take(p, "amount", limit=round(amount + had - t.has, 2))
        for p in m.group:  # a few cents over, within the tolerance
            if p.left <= tolerance(t.need):
                p.left = 0.0
        this = "this invoice's share" if t.shared else "this invoice"
        doubt = _may_be_others(m.group) if m.kind == "all" else _doubt(m.group)
        if ways[n]:
            also = ", ".join(unique(x.taker.number for x in ways[n])[:3])
            t.doubt(
                f"The unused GR on {where} equals {this}, but it or a part of it may also be for "
                f"{also}, and it does not name one. The oldest invoice is suggested: check which "
                "one it is for."
            )
        elif unsettled:
            t.doubt(
                f"The unused GR on {where} equals {this} only if the other suggestions on the PO "
                "are right."
            )
        elif doubt:
            t.doubt(f"The GR posted {day} equals {this}. {doubt}")
        elif t.credit > CENT and t.has < t.need + t.credit - tolerance(t.need):
            t.say(EQUAL, f"The unused GR on {where} equals {this} less its credit memo.")
        elif m.kind == "all":
            t.say(EQUAL, f"The unused GR on {where} equals {this}.")
        else:
            t.say(EQUAL, f"The GR posted {day} on {where} equals {this}.")
    return bool(matches)


def _doubt(group: list[Piece]) -> str:
    return next((p.doubt for p in group if p.doubt), "")


def _may_be_others(group: list[Piece]) -> str:
    """All the unused GR is the same whichever lines are open, unless one is only partly drawn:
    then lines that name another invoice may be the open ones."""
    return _doubt(group) if any(p.amount < p.full - CENT for p in group) else ""


def _can(t: Taker, group: list[Piece]) -> bool:
    return all(p.po in t.pos and not names_another(p.reference, t.number) for p in group)


def _batch(left: list[Taker], pieces: list[Piece], unknown: str, unsettled, money_text) -> None:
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
        if unknown:
            t.doubt(f"Another invoice on the PO {unknown}. Check that the GR is not for it.")
        elif doubt := _may_be_others(mine):
            t.doubt(doubt)
        elif unsettled:
            t.doubt("That is only so if the other suggestions on the PO are right.")
        elif want - pool >= min(x.need for x in left):
            t.doubt(
                f"It is {money_text(want - pool)} short, as much as one of the invoices. Check "
                "which ones it covers."
            )
    for p in mine:
        if p.left <= tolerance(want):
            p.left = 0.0


def _say_what_is_knownotherwise(t: Taker, pieces: list[Piece], money_text) -> None:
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
