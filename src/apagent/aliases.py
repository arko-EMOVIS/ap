"""Remembered vendor short names (STATUS.md, Decisions 29).

When the vendor name printed on an invoice has no spelling in the tracker
("Amazon Web Services, Inc." against the team's "AWS"), the program can learn
that the printed name is the team's vendor, but only from strong evidence: the
tracker already holds this very invoice (same number, same date, same amount,
exactly one row) under a vendor ID. The pair is kept in an append-only file
(``vendor_aliases.jsonl``); a person can strike a pair or delete its line.

Everything here is pure: the caller reads and appends the file's text.
Real vendor names live only in that file, never in git.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, ValidationError

from apagent.invoice_number import normalise as normalise_number
from apagent.io.tracker import TrackerRow
from apagent.read import normalise
from apagent.vendors import _supplier_key

ALIAS_FILE = "vendor_aliases.jsonl"
MIN_KEY_CHARS = 4  # a printed name shorter than this proves nothing
MAX_TEXT = 200  # a name or number kept in the file is cut to this many characters


class AliasPair(BaseModel):
    """One learned pair: this printed name is that supplier."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    printed: str
    key: str  # the normalised printed name
    supplier_id: str
    team_name: str  # the team's spelling (the evidence row's Vendor Name)
    row: int  # evidence: tracker row
    invoice_number: str  # evidence: the invoice's number
    as_of: date | None  # the evidence row's Date Received
    learned: date


class AliasConflict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    printed: str
    supplier_ids: tuple[str, ...]


@dataclass(frozen=True)
class Evidence:
    """What a read invoice offers: its printed vendor name and identifying fields."""

    printed: str
    invoice_number: str
    invoice_date: date
    amount: Decimal


@dataclass(frozen=True)
class AliasMemory:
    """What the memory file holds."""

    pairs: tuple[AliasPair, ...] = ()
    struck: frozenset[str] = frozenset()
    problems: tuple[str, ...] = ()


def alias_key(printed: str | None) -> str:
    """The key of a printed name: the same normalisation the vendor check uses."""
    return normalise(printed) if printed else ""


def _tidy(text: str) -> str:
    """One line, single spaces, cut: free text from an invoice stays one JSON value."""
    return " ".join(text.split())[:MAX_TEXT]


# --- the file ----------------------------------------------------------------------------------


def parse_memory(text: str) -> AliasMemory:
    """Read the memory file's text. A line that cannot be read is reported and skipped."""
    pairs: list[AliasPair] = []
    struck: set[str] = set()
    problems: list[str] = []
    for number, line in enumerate(text.split("\n"), start=1):
        line = line.strip()
        if not line:
            continue
        try:
            data = json.loads(line)
            if not isinstance(data, dict):
                raise ValueError("not an object")
            if "strike" in data:
                if set(data) != {"strike"} or not isinstance(data["strike"], str):
                    raise ValueError("bad strike")
                key = alias_key(data["strike"])
                if not key:
                    raise ValueError("empty strike")
                struck.add(key)
            else:
                pair = AliasPair.model_validate(data)
                if not pair.key or not pair.supplier_id.strip():
                    raise ValueError("empty key or supplier")
                pairs.append(pair)
        except (ValueError, ValidationError):
            problems.append(f"Line {number} of {ALIAS_FILE} cannot be read and is skipped.")
    return AliasMemory(tuple(pairs), frozenset(struck), tuple(problems))


def pair_line(pair: AliasPair) -> str:
    """The pair as one line of the file (always exactly one line, newline included)."""
    data = pair.model_dump(mode="json")
    return json.dumps(data, ensure_ascii=True, separators=(",", ":")) + "\n"


def append_text(existing: str, pairs: Sequence[AliasPair]) -> str:
    """The text to add to the file for ``pairs``; a lone newline first if the file's last
    line lacks one (someone edited it by hand)."""
    if not pairs:
        return ""
    lead = "\n" if existing and not existing.endswith("\n") else ""
    return lead + "".join(pair_line(p) for p in pairs)


# --- learning ----------------------------------------------------------------------------------


def learn(
    evidence: Iterable[Evidence], rows: Sequence[TrackerRow], learned_on: date
) -> tuple[AliasPair, ...]:
    """Candidate pairs: an invoice whose number, date and amount fit exactly one tracker
    row, and that row has a Vendor ID and a Vendor Name. Conflicts are judged later."""
    index: dict[tuple[str, date, Decimal], list[TrackerRow]] = {}
    for r in rows:
        if r.invoice_number and r.invoice_date and r.amount is not None:
            index.setdefault(
                (normalise_number(r.invoice_number), r.invoice_date, abs(r.amount)), []
            ).append(r)
    found: list[AliasPair] = []
    for ev in evidence:
        key = alias_key(ev.printed)
        number = normalise_number(ev.invoice_number)
        if len(key) < MIN_KEY_CHARS or not number:
            continue
        hits = index.get((number, ev.invoice_date, abs(ev.amount)), [])
        if len(hits) != 1:
            continue
        row = hits[0]
        if not row.vendor_id or not row.vendor_id.strip() or not row.vendor_name:
            continue
        supplier = _supplier_key(row.vendor_id)
        team = row.vendor_name.strip()
        if not supplier or not team:
            continue
        found.append(
            AliasPair(
                printed=_tidy(ev.printed), key=key, supplier_id=supplier,
                team_name=_tidy(team), row=row.row,
                invoice_number=_tidy(ev.invoice_number),
                as_of=row.date_received, learned=learned_on,
            )
        )
    return tuple(found)


# --- using -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class AliasBook:
    """The pairs that may be used, by key."""

    by_key: dict[str, tuple[AliasPair, ...]]

    def lookup(self, key: str, email_date: date | None, as_of_email: bool) -> AliasPair | None:
        """The pair for ``key`` that applies to a document sent on ``email_date``.

        With ``as_of_email`` a pair applies only to an email dated strictly after the
        pair's ``as_of`` (so the invoice that taught it is not helped by it); a pair
        without an ``as_of``, or an email without a date, never applies then."""
        usable = []
        for pair in self.by_key.get(key, ()):
            if as_of_email and (email_date is None or pair.as_of is None
                                or email_date <= pair.as_of):
                continue
            usable.append(pair)
        if not usable:
            return None
        return min(usable, key=lambda p: (p.as_of or date.min, p.row, p.invoice_number))


@dataclass(frozen=True)
class AliasPlan:
    book: AliasBook
    learned: tuple[AliasPair, ...]  # new this run: not in the memory, not struck, no conflict
    conflicts: tuple[AliasConflict, ...]


def plan_aliases(
    memory: AliasMemory, candidates: Iterable[AliasPair]
) -> AliasPlan:
    """Merge the memory with this run's candidates. A key with two different supplier IDs
    is a conflict and is not used or learned; a struck key is neither used nor learned."""
    known = {(p.key, p.supplier_id, p.row) for p in memory.pairs}
    new: list[AliasPair] = []
    for p in candidates:
        ident = (p.key, p.supplier_id, p.row)
        if p.key in memory.struck or ident in known:
            continue
        known.add(ident)
        new.append(p)
    everything = [p for p in memory.pairs if p.key not in memory.struck] + new

    suppliers: dict[str, set[str]] = {}
    printed: dict[str, str] = {}
    for p in everything:
        suppliers.setdefault(p.key, set()).add(p.supplier_id)
        printed.setdefault(p.key, p.printed)
    conflicted = {k for k, s in suppliers.items() if len(s) > 1}
    by_key: dict[str, list[AliasPair]] = {}
    for p in everything:
        if p.key not in conflicted:
            by_key.setdefault(p.key, []).append(p)
    conflicts = tuple(
        AliasConflict(printed=printed[k], supplier_ids=tuple(sorted(suppliers[k])))
        for k in sorted(conflicted)
    )
    return AliasPlan(
        book=AliasBook({k: tuple(v) for k, v in by_key.items()}),
        learned=tuple(p for p in new if p.key not in conflicted),
        conflicts=conflicts,
    )
