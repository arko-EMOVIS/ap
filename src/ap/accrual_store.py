"""What a person chose for the month's accrual (``ap-accrual.json``).

``{"version": 1, "months": {"2026-12": {<any key>: {"at": when, "who": {…}, "choice": {…}}}}}``.
``who`` says which invoice it is about (``ap.accrual_who``); of two entries about one invoice the
newer counts. ``choice`` is an ``AccrualChoice`` without its empty fields; ``{}`` means that AP's
own answer counts again. It stays, so that a conflict copy of OneDrive cannot bring the old one
back. An entry AP does not understand is skipped and stays in the file.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from ap.accrual_model import AccrualChoice, ChosenLine, EarlierAccrual
from ap.accrual_who import Who
from ap.errors import APError
from ap.io.jsondoc import JsonDoc
from ap.io.safe import WriteArea, open_shared
from ap.model import M

log = logging.getLogger(__name__)

NAME = "ap-accrual.json"
MONTH = re.compile(r"20\d\d-(0[1-9]|1[0-2])")
# what the row said when the person chose, and where in the row that is
FACTS = {"amount_was": "amount", "gr_was": "gr",
         "currency_was": "currency", "credits_was": "credits"}  # fmt: skip
NEVER = datetime(1970, 1, 1, tzinfo=UTC)


class Outdated(APError):
    """The file has something else by now than what the change was made from."""


class Kept(M):
    """One entry of the file."""

    at: datetime
    who: Who
    choice: AccrualChoice = AccrualChoice()

    @property
    def empty(self) -> bool:
        return not said(self.choice)


def said(choice: AccrualChoice) -> dict[str, Any]:
    """The choice without its empty fields and without what the row said."""
    out = choice.model_dump(mode="json", exclude=set(FACTS))
    return {k: v for k, v in out.items() if v is not None and v not in ({}, [])}


def _kept(raw: Any) -> Kept | None:
    try:
        one = Kept.model_validate(raw)
        return one.model_copy(update={"at": one.at.astimezone(UTC)})
    except (ValidationError, ValueError, OverflowError):
        return None


def _written(one: Kept) -> dict[str, Any]:
    out = one.model_dump(mode="json")
    facts = {k: v for k, v in out["choice"].items()
             if k in FACTS and v is not None}  # fmt: skip
    return {**out, "choice": {} if one.empty else {**said(one.choice), **facts}}


def _months(raw: dict[str, Any]) -> Iterable[tuple[str, dict[str, Any]]]:
    for month, entries in raw["months"].items():
        if MONTH.fullmatch(str(month)) and isinstance(entries, dict):
            yield month, entries


class AccrualStore:
    def __init__(
        self, area: WriteArea, folder: Path, backups: Path, *, now: Callable[[], datetime]
    ) -> None:
        self.folder, self.now = folder, now
        self.doc = JsonDoc(area, folder / NAME, backups, section="months", kind=dict,
                           what="The file with your accrual choices", now=now)  # fmt: skip

    def _merge_conflicts(self, raw: dict[str, Any]) -> None:
        """What OneDrive's conflict copies have: of each invoice and month the newer."""
        for path in sorted(self.folder.glob("ap-accrual-*.json")):
            try:
                with open_shared(path) as fh:
                    other = json.loads(fh.read().decode("utf-8-sig"))
                theirs = [(m, k, v) for m, some in _months(other) for k, v in some.items()]
            except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
                log.warning("could not read the conflict copy %s", path.name)
                continue
            for month, key, value in theirs:
                mine = raw["months"].setdefault(month, {})
                if not isinstance(mine, dict) or (new := _kept(value)) is None:
                    continue
                old = _kept(mine[key]) if key in mine else None
                if key not in mine or old is not None and new.at > old.at:
                    mine[key] = value

    def load(self) -> dict[str, dict[str, Kept]]:
        """Every month's entries, also the empty ones."""
        raw = self.doc.read()
        self._merge_conflicts(raw)
        out: dict[str, dict[str, Kept]] = {}
        for month, entries in _months(raw):
            found = {k: _kept(v) for k, v in entries.items()}
            if None in found.values():
                log.warning("a choice of %s could not be understood", month)
            out[month] = {k: v for k, v in found.items() if v is not None}
        return out

    def put(
        self, month: str, key: str, new: Kept,
        still: Callable[[dict[str, Kept]], bool] | None = None,
    ) -> None:  # fmt: skip
        """``still``: gets the month's entries as they are in the file now, and says whether the
        change is still right. When not, nothing is saved."""
        if not MONTH.fullmatch(month):
            raise APError("invalid_input", "That month is not valid.")

        def change(raw: dict[str, Any]) -> bool:
            self._merge_conflicts(raw)
            if not isinstance(raw["months"].get(month, {}), dict):
                odd = raw.get("odd", [])
                raw["odd"] = [*(odd if isinstance(odd, list) else [odd]), raw["months"].pop(month)]
            entries = raw["months"].setdefault(month, {})
            known = {k: one for k, v in entries.items() if (one := _kept(v)) is not None}
            if still and not still(known):
                raise Outdated("changed", "It changed again since, so nothing was saved.")
            # the newest of the month, also when one came from a PC whose clock is ahead
            last = max((x.at for x in known.values()), default=NEVER)
            at = max(self.now().astimezone(UTC), last + timedelta(seconds=1))
            entries[key] = _written(new.model_copy(update={"at": at}))
            return True

        self.doc.update(change)

    @property
    def warnings(self) -> list[str]:
        return [*self.doc.kept, *([self.doc.problem] if self.doc.problem else [])]


def same(a: Kept | None, b: Kept | None) -> bool:
    """Both say the same, also about the row they were chosen for. Empty is as if never chosen."""
    if a is None or a.empty or b is None or b.empty:
        return (a is None or a.empty) and (b is None or b.empty)
    return a.choice == b.choice


def earlier(months: dict[str, list[Kept]], before: str) -> list[EarlierAccrual]:
    """The codings a person chose in the months before this one (``months``: what counts).
    Of an invoice whose parts have several, each of them is offered."""
    out = []
    for month, some in sorted(months.items()):
        if month >= before:
            continue
        for one in some:
            c, who = one.choice, one.who
            if c.on is False or not who.number:
                continue
            lines = list(c.lines)
            if not lines and c.coding:
                lines = [ChosenLine(amount=who.amount, coding=c.coding)]
            if lines:
                out.append(EarlierAccrual(
                    month=month, company=who.company, vendor_id=who.vendor_id,
                    vendor=who.vendor, number=who.number, amount=who.amount,
                    currency=who.currency, lines=lines,
                ))  # fmt: skip
    return out
