"""The person's marks: Done, Wrong and Emailed (``ap-marks.json``, docs/PLAN.md §1).

``{"version": 1, "marks": {key: Mark}, "cleared": {key: when}}``. ``cleared`` remembers an Undo,
so a mark taken back does not return from the workbook or from OneDrive's conflict copy;
``cleared_typed`` holds the workbook's mark (status, note) that the Undo took back.

When two PCs write at once OneDrive keeps the second file as ``ap-marks-<PC name>.json``. Those
are read too, and for each item the newest mark or Undo wins; the copies themselves are left alone.

The *AP Matching* workbook has marks as well, typed without a time. All that is known is a window:
after the run that made the workbook, before it was last saved. A mark in AP from after or before
the window settles which is newer. Inside it nothing does: AP's mark counts, and AP says so.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from ap.errors import APError
from ap.io.jsondoc import JsonDoc
from ap.io.safe import WriteArea, open_shared
from ap.model import Mark

log = logging.getLogger(__name__)

NAME = "ap-marks.json"
# invoice|vendor id|field|value. The daily run splits it at the first three "|", so the first two
# parts cannot hold one. An invoice number typed with a line break in its cell is fine.
FIELDS = r"(PR/PO|GR|FILE|GRREQ|DUP|GST|QST|TAX)"
ODD = r"\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff"  # control characters, halves of characters
KEY = re.compile(rf"[^|{ODD}]*\|[^|{ODD}]*\|{FIELDS}\|[^{ODD}]*")
EXTRA_BAR = re.compile(rf"[^{ODD}]*\|{FIELDS}\|[^{ODD}]*")
KEY_MAX = 600
NOTE_MAX = 2000
LONG_AGO = datetime(1970, 1, 1, tzinfo=UTC)


def _when(value: Any) -> datetime:
    """A saved time as an aware one; anything odd counts as very old."""
    try:
        at = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
        return at if at.tzinfo else at.astimezone()
    except (ValueError, OverflowError, OSError):
        return LONG_AGO


def check_key(key: Any) -> str:
    if not isinstance(key, str) or len(key) > KEY_MAX:
        raise APError("invalid_input", "AP does not know that item.")
    if not KEY.fullmatch(key):
        if EXTRA_BAR.fullmatch(key):
            raise APError(
                "cannot_mark",
                "This invoice number has a “|” in it, so its mark was not saved: the daily run "
                "could not read it. Correct the number in the tracker, then refresh.",
            )
        raise APError("invalid_input", "AP does not know that item.")
    return key


def clean_note(note: Any) -> str:
    if note is None:
        return ""
    if not isinstance(note, str):
        raise APError("invalid_input", "That note is not valid.")
    note = "".join(c for c in note if c in "\n\t" or c.isprintable()).strip()
    if len(note) > NOTE_MAX:
        raise APError("invalid_input", f"The note is too long (more than {NOTE_MAX} letters).")
    return note


@dataclass(frozen=True)
class Typed:
    """A mark from the workbook. ``mark.at`` is the latest moment it can have been typed (the
    workbook's last save), ``since`` the earliest."""

    mark: Mark
    since: datetime = LONG_AGO
    carried: bool = False  # an Emailed that the daily run copied from an earlier workbook


SAID = {"done": "Done", "wrong": "Dismissed", "emailed": "Emailed"}


def item_name(key: str, *marks: Mark) -> str:
    """The item in words, for a warning."""
    label = next((m.label for m in marks if m.label), "")
    if label:
        return label
    number, _, field, _ = key.split("|", 3)
    return f"Invoice {number}, {field}"


def _with_note(mark: Mark, other: Mark, where: str) -> Mark:
    """The mark that counts, with the note typed on the other one kept."""
    if not other.note or other.note in mark.note:
        return mark
    if not mark.note:
        return mark.model_copy(update={"note": other.note})
    return mark.model_copy(update={"note": f"{mark.note} ({where}: {other.note})"})


class MarkStore:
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
            area, folder / NAME, backups, section="marks", kind=dict, what="The marks file", now=now
        )
        self._odd = 0
        self._undecided: list[str] = []
        self._copies: list[str] = []  # conflict copies that could not be read

    # -- reading -----------------------------------------------------------------------------
    def _merge_conflicts(self, raw: dict[str, Any]) -> bool:
        """Bring in what OneDrive's conflict copies have that is newer. True if anything did."""
        changed = False
        marks = raw["marks"]
        self._copies = []
        for path in sorted(self.folder.glob("ap-marks-*.json")):
            try:
                with open_shared(path) as fh:
                    other = json.loads(fh.read().decode("utf-8-sig"))
                theirs = other["marks"]
                gone = other.get("cleared") or {}
                if not isinstance(theirs, dict) or not isinstance(gone, dict):
                    raise ValueError("not a marks file")
                if JsonDoc._newer(other):
                    raise ValueError("from a newer AP")
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                log.warning("could not read the conflict copy %s", path.name)
                self._copies.append(path.name)
                continue
            for key, mark in theirs.items():
                if isinstance(mark, dict) and _when(mark.get("at")) > self._latest(raw, key):
                    marks[key] = mark
                    self._forget_undo(raw, key)
                    changed = True
            for key, at in gone.items():
                if _when(at) > self._latest(raw, key):
                    marks.pop(key, None)
                    self._cleared(raw)[key] = at
                    for section in ("cleared_typed", "left_typed"):
                        typed = other.get(section)
                        if isinstance(typed, dict) and key in typed:
                            self._cleared(raw, section)[key] = typed[key]
                    changed = True
        return changed

    @staticmethod
    def _cleared(raw: dict[str, Any], section: str = "cleared") -> dict[str, Any]:
        if not isinstance(raw.get(section), dict):
            raw[section] = {}
        return raw[section]

    def _forget_undo(self, raw: dict[str, Any], key: str) -> None:
        self._cleared(raw).pop(key, None)
        self._cleared(raw, "cleared_typed").pop(key, None)
        self._cleared(raw, "left_typed").pop(key, None)

    def _latest(self, raw: dict[str, Any], key: str) -> datetime:
        """When the item was last marked or cleared, as far as the file knows."""
        times = [LONG_AGO]
        mark = raw["marks"].get(key)
        if isinstance(mark, dict):
            times.append(_when(mark.get("at")))
        cleared = raw.get("cleared")
        if isinstance(cleared, dict) and key in cleared:
            times.append(_when(cleared[key]))
        return max(times)

    def load(self, workbook: dict[str, Typed] | None = None) -> dict[str, Mark]:
        """Every mark now, AP's own and the workbook's: the newer one where the times tell, and
        the notes of both."""
        raw = self.doc.read()
        self._merge_conflicts(raw)
        self._odd, self._undecided = 0, []
        out: dict[str, Mark] = {}
        for key, value in raw["marks"].items():
            try:
                known = {k: v for k, v in value.items() if k in Mark.model_fields}
                out[key] = Mark.model_validate({"at": LONG_AGO, **known})
            except (ValidationError, AttributeError):
                self._odd += 1  # stays in the file as it is
        for key, typed in (workbook or {}).items():
            ours = out.get(key)
            if ours is not None:
                out[key] = self._settle(key, ours, typed)
            elif not self._taken_back(raw, key, typed):
                out[key] = typed.mark
        return out

    @staticmethod
    def _taken_back(raw: dict[str, Any], key: str, typed: Typed) -> bool:
        """An Undo in AP covers the workbook's mark only if that mark was there at the time."""
        cleared, left = raw.get("cleared"), raw.get("left_typed")
        if not isinstance(cleared, dict) or key not in cleared:
            return False
        if isinstance(left, dict) and key in left:  # one act was undone, not the workbook's mark
            seen = raw.get("cleared_typed")
            seen = seen.get(key) if isinstance(seen, dict) else None
            return seen == [typed.mark.status, typed.mark.note]
        undone = _when(cleared[key])
        if undone >= _when(typed.mark.at):
            return True
        if undone < typed.since:
            return False
        seen = raw.get("cleared_typed")
        seen = seen.get(key) if isinstance(seen, dict) else None
        return seen == [typed.mark.status, typed.mark.note]

    def _settle(self, key: str, ours: Mark, typed: Typed) -> Mark:
        theirs, at = typed.mark, _when(ours.at)
        if at < typed.since:
            return _with_note(theirs, ours, "in AP")
        # an Emailed carried along, and Done or Wrong in AP since: the usual order of things
        if at < _when(theirs.at) and ours.status != theirs.status and not typed.carried:
            self._undecided.append(
                f"{item_name(key, ours, theirs)}: AP says {SAID[ours.status]}, the AP Matching "
                f"workbook says {SAID[theirs.status]}. AP's mark counts. Mark it again in AP to "
                "settle it."
            )
        return _with_note(ours, theirs, "in the workbook")

    def put_back(self) -> dict[str, datetime]:
        """What a person took back without Undo, and when. An Undo only takes back its own act."""
        raw = self.doc.read()
        self._merge_conflicts(raw)
        undone = self._cleared(raw, "left_typed")
        return {k: _when(at) for k, at in self._cleared(raw).items() if k not in undone}

    def still_wrong(self, keys: dict[str, str]) -> dict[str, str]:
        """The Wrong marks only Claude's run remembers (from before the app, or typed in the
        workbook), with the moment it learned each. What a person did to the item in AP after that
        counts instead: put back, or marked Done. When that moment is not known, AP's counts."""
        raw = self.doc.read()
        now = _when(self.now())
        out = {}
        for key, at in keys.items():
            mark = raw["marks"].get(key)
            wrong = isinstance(mark, dict) and mark.get("status") == "wrong"
            left = raw.get("left_typed")
            left = left.get(key) if isinstance(left, dict) else None
            wrong = wrong or (isinstance(left, list) and left[:1] == ["wrong"])
            said = LONG_AGO if wrong else self._latest(raw, key)
            learned = _when(at) if at else LONG_AGO
            if said == LONG_AGO or said < learned <= now:
                out[key] = at
        return out

    @property
    def warnings(self) -> list[str]:
        out = list(self.doc.kept)
        if self.doc.problem:
            out.append(self.doc.problem)
        if self._odd:
            out.append(
                f"{self._odd} {'mark' if self._odd == 1 else 'marks'} in {NAME} could not be "
                "understood. AP left them as they are."
            )
        for name in self._copies:
            out.append(f"OneDrive kept a second marks file, “{name}”, that AP could not read.")
        return [*out, *self._undecided]

    # -- writing -----------------------------------------------------------------------------
    def _stamp(self, raw: dict[str, Any], key: str) -> datetime:
        """Now, or just after the last word on this item: another PC's clock may run ahead, and
        the newest mark has to win."""
        return max(self.now(), self._latest(raw, key) + timedelta(milliseconds=1))

    @staticmethod
    def _still(raw: dict[str, Any], key: str, only: tuple[str, str] | None) -> None:
        """``only``: the status and note AP's mark must still have, looked at inside the save."""
        mark = raw["marks"].get(key)
        have = (mark.get("status"), mark.get("note")) if isinstance(mark, dict) else None
        if only is not None and have != only:
            raise APError("changed", "It was marked again since, so AP left it as it is.")

    def set(
        self,
        key: str,
        status: str,
        note: str = "",
        label: str = "",
        amount: float | None = None,
        *,
        vendor: str = "",
        since: datetime | None = None,
        only: tuple[str, str] | None = None,
    ) -> Mark:
        key = check_key(key)
        note = clean_note(note)
        label = clean_note(label[:300])
        if status not in ("done", "wrong", "emailed"):
            raise APError("invalid_input", "That is not a mark AP knows.")
        made: list[Mark] = []

        def change(raw: dict[str, Any]) -> bool:
            self._merge_conflicts(raw)
            self._still(raw, key, only)
            at = self._stamp(raw, key)
            mark = Mark(
                status=status, note=note, at=at, label=label, amount=amount, vendor=vendor,
                since=since,
            )  # fmt: skip
            before = raw["marks"].get(key)
            extra = before if isinstance(before, dict) else {}
            raw["marks"][key] = {**extra, **mark.model_dump(mode="json")}
            self._forget_undo(raw, key)
            made[:] = [mark]
            return True

        self.doc.update(change)
        return made[0]

    def absorb(self) -> None:
        """Save into the marks file what OneDrive's conflict copies have that is newer. Done at
        every refresh. What cannot be saved now is still shown, and tried again next time."""
        if not any(self.folder.glob("ap-marks-*.json")):
            return
        try:
            self.doc.update(self._merge_conflicts)
        except APError as exc:
            log.warning("the conflict copies were not merged yet: %s", exc.message)

    def clear(
        self,
        key: str,
        typed: Mark | None = None,
        *,
        only: tuple[str, str] | None = None,
        leave: Mark | None = None,
    ) -> None:
        """Take the mark back, also the workbook's ``typed`` one if there is one. With ``only``
        just AP's own is meant: a workbook mark that is not ``typed`` stays, also one AP has not
        read yet. ``leave`` is the one AP knows of."""
        key = check_key(key)

        def change(raw: dict[str, Any]) -> bool:
            self._merge_conflicts(raw)
            self._still(raw, key, only)
            at = self._stamp(raw, key)
            raw["marks"].pop(key, None)
            self._forget_undo(raw, key)
            self._cleared(raw)[key] = at.isoformat()
            if typed is not None:
                self._cleared(raw, "cleared_typed")[key] = [typed.status, typed.note]
            if only is not None:
                kept = [leave.status, leave.note] if leave else True
                self._cleared(raw, "left_typed")[key] = kept
            return True

        self.doc.update(change)
