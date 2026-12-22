"""Whose a line of a shared invoice is, as a person said it (``ap-lines.json``, docs/REMINDERS.md).

``{"version": 1, "rules": [LineRule], "removed": [LineRule]}``. ``removed`` remembers an Undo, so a
rule does not come back from OneDrive's conflict copy (``ap-lines-<PC name>.json``), which is read
too. The engine applies the rules (``ap.engine.lines``); Claude's run reads the same file.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any

from pydantic import BaseModel, Field, StringConstraints, ValidationError, field_validator

from ap.errors import APError
from ap.io.jsondoc import JsonDoc
from ap.io.safe import WriteArea, open_shared
from ap.model import LineRule

log = logging.getLogger(__name__)

NAME = "ap-lines.json"
KEEP_REMOVED = 500


def _text(most: int, least: int = 0) -> Any:
    return Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=least, max_length=most)
    ]


class NewRule(BaseModel):
    """What the page sends. The time is AP's own."""

    model_config = {"extra": "forbid"}

    vendor_id: _text(40, 1)
    item: _text(300, 1)
    account: _text(60) = ""
    person: _text(80, 1)
    po: str = Field(max_length=40)
    invoice: _text(100) = ""
    since: date | None = None
    from_po: Annotated[str, StringConstraints(pattern=r"^((45|20)[0-9]{8})?$")] = ""

    @field_validator("vendor_id", "item", "account", "person", "invoice")
    @classmethod
    def plain(cls, v: str) -> str:
        if not v.isprintable() or "|" in v:
            raise ValueError("odd characters")
        return v

    @field_validator("po")
    @classmethod
    def number(cls, v: str) -> str:
        found = re.fullmatch(r"\s*(?:P[OR])?[\s#:]*((?:45|20)[0-9]{8})\s*", v, re.IGNORECASE)
        if not found:
            raise ValueError("not a PR or PO number")
        return found[1]


SAY = {
    "person": "Enter who the line belongs to.",
    "po": "Enter a PO (10 digits, starting with 45) or a PR (10 digits, starting with 20).",
}


def check(fields: Any) -> NewRule:
    try:
        return NewRule.model_validate(fields)
    except ValidationError as exc:
        where = [e["loc"][0] for e in exc.errors() if e["loc"]]
        said = next((SAY[x] for x in where if x in SAY), "AP does not know that line.")
        raise APError("invalid_input", said) from exc


def _rule(raw: Any) -> LineRule | None:
    """A saved rule, or None when it cannot be understood."""
    try:
        known = {k: v for k, v in raw.items() if k in LineRule.model_fields}
        rule = LineRule.model_validate(known)
        check(rule.model_dump(exclude={"at"}))
        rule.at.timestamp()
        return rule
    except (ValidationError, APError, AttributeError, OverflowError, OSError, ValueError):
        return None


class LineStore:
    def __init__(
        self,
        area: WriteArea,
        folder: Path,
        backups: Path,
        *,
        now: Callable[[], datetime] = lambda: datetime.now().astimezone(),
    ) -> None:
        self.folder = folder
        self.now = now
        self.doc = JsonDoc(
            area, folder / NAME, backups, section="rules", kind=list,
            what="The file with whose each line is", now=now,
        )  # fmt: skip
        self.undone: list[LineRule] = []  # what was taken back, as of the last load
        self._odd = 0
        self._aimless: list[LineRule] = []  # with neither an invoice nor a date
        self._copies: list[str] = []

    # -- reading -----------------------------------------------------------------------------
    @staticmethod
    def _removed(raw: dict[str, Any]) -> list[LineRule]:
        old = raw.get("removed")
        return [x for x in map(_rule, old if isinstance(old, list) else []) if x]

    def _merge_conflicts(self, raw: dict[str, Any]) -> bool:
        """Every rule of OneDrive's conflict copies, less what was taken back on either PC."""
        self._copies, changed = [], False
        for path in sorted(self.folder.glob("ap-lines-*.json")):
            try:
                with open_shared(path) as fh:
                    other = json.loads(fh.read().decode("utf-8-sig"))
                if not isinstance(other["rules"], list) or JsonDoc._newer(other):
                    raise ValueError("not a file this AP can read")
            except (OSError, ValueError, KeyError, TypeError, RecursionError):
                log.warning("could not read the conflict copy %s", path.name)
                self._copies.append(path.name)
                continue
            for rule in self._removed(other):
                changed |= self._take_out(raw, rule)
            have = [*map(_rule, raw["rules"]), *self._removed(raw)]
            for x in other["rules"]:
                rule = _rule(x)
                if rule and rule not in have:
                    raw["rules"].append(x)
                    changed = True
        return changed

    def _take_out(self, raw: dict[str, Any], rule: LineRule) -> bool:
        """Remove exactly this rule and remember it. False when that was done before."""
        gone = self._removed(raw)
        if rule in gone:
            return False
        raw["rules"] = [x for x in raw["rules"] if _rule(x) != rule]
        keep = raw.get("removed") if isinstance(raw.get("removed"), list) else []
        raw["removed"] = [*keep, rule.model_dump(mode="json")][-KEEP_REMOVED:]
        return True

    def load(self) -> list[LineRule]:
        """The rules now, oldest first."""
        raw = self.doc.read()
        self._merge_conflicts(raw)
        self.undone = self._removed(raw)
        rules = [_rule(x) for x in raw["rules"]]
        self._odd = rules.count(None)  # they stay in the file as they are
        found = sorted((x for x in rules if x), key=lambda x: x.at.timestamp())
        self._aimless = [x for x in found if not x.invoice and not x.since]
        return [x for x in found if x not in self._aimless]

    @property
    def warnings(self) -> list[str]:
        out = list(self.doc.kept)
        if self.doc.problem:
            out.append(self.doc.problem)
        if self._odd:
            what = "line" if self._odd == 1 else "lines"
            out.append(f"{self._odd} {what} in {NAME} could not be understood and does not count.")
        for x in self._aimless:
            out.append(
                f"AP does not use what was saved for {x.item} (to {x.person}): it has neither an "
                "invoice nor a date. Give the line away again."
            )
        for name in self._copies:
            out.append(f"OneDrive kept a second file, “{name}”, that AP could not read.")
        return out

    # -- writing -----------------------------------------------------------------------------
    def add(self, fields: Any) -> LineRule:
        new = check(fields)
        if not new.invoice and not new.since:
            raise APError(
                "invalid_input",
                "The invoice has no date, so AP can only give the line away on this invoice.",
            )
        made: list[LineRule] = []

        def change(raw: dict[str, Any]) -> bool:
            self._merge_conflicts(raw)
            at = self.now()  # or just after the newest: another PC's clock may run ahead
            for old in filter(None, map(_rule, raw["rules"])):
                at = max(at, old.at.astimezone() + timedelta(milliseconds=1))
            made[:] = [LineRule(**new.model_dump(), at=at)]
            raw["rules"].append(made[0].model_dump(mode="json"))
            return True

        self.doc.update(change)
        return made[0]

    def remove(self, rule: Any) -> bool:
        """Undo: take back exactly this rule. An older one for the same line counts again."""
        want = _rule(rule)
        if want is None:
            raise APError("invalid_input", "AP does not know that line.")

        def change(raw: dict[str, Any]) -> bool:
            merged = self._merge_conflicts(raw)
            return self._take_out(raw, want) or merged

        self.doc.update(change)
        return True

    def absorb(self) -> None:
        """Save what OneDrive's conflict copies have, at every refresh; if not now, next time."""
        if not any(self.folder.glob("ap-lines-*.json")):
            return
        try:
            self.doc.update(self._merge_conflicts)
        except APError as exc:
            log.warning("the conflict copies were not merged yet: %s", exc.message)
