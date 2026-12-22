"""The person's marks: Done, Wrong and Emailed (``ap-marks.json``, docs/PLAN.md §1).

``{"version": 1, "marks": {key: Mark}, "cleared": {key: when}}``. ``cleared`` remembers an Undo,
so a mark taken back does not return from the workbook or from OneDrive's conflict copy.

When two PCs write at once OneDrive keeps the second file as ``ap-marks-<PC name>.json``. Those
are read too, and for each item the newest mark or Undo wins; the copies themselves are left alone.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from ap.errors import APError
from ap.io.jsondoc import JsonDoc
from ap.io.safe import WriteArea
from ap.model import Mark

log = logging.getLogger(__name__)

NAME = "ap-marks.json"
# invoice|vendor id|field|value; no control characters and no half characters
KEY = re.compile(
    r"[^|\x00-\x1f\ud800-\udfff]*\|[^|\x00-\x1f\ud800-\udfff]*\|(PR/PO|GR|FILE|GRREQ)\|"
    r"[^\x00-\x1f\ud800-\udfff]*"
)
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
    if not isinstance(key, str) or len(key) > KEY_MAX or not KEY.fullmatch(key):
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

    # -- reading -----------------------------------------------------------------------------
    def _merge_conflicts(self, raw: dict[str, Any]) -> bool:
        """Bring in what OneDrive's conflict copies have that is newer. True if anything did."""
        changed = False
        marks = raw["marks"]
        for path in sorted(self.folder.glob("ap-marks-*.json")):
            try:
                other = json.loads(path.read_bytes().decode("utf-8-sig"))
                theirs = other["marks"]
                gone = other.get("cleared") or {}
                if not isinstance(theirs, dict) or not isinstance(gone, dict):
                    raise ValueError("not a marks file")
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                log.warning("could not read the conflict copy %s", path.name)
                continue
            for key, mark in theirs.items():
                if isinstance(mark, dict) and _when(mark.get("at")) > self._latest(raw, key):
                    marks[key] = mark
                    self._cleared(raw).pop(key, None)
                    changed = True
            for key, at in gone.items():
                if _when(at) > self._latest(raw, key):
                    marks.pop(key, None)
                    self._cleared(raw)[key] = at
                    changed = True
        return changed

    @staticmethod
    def _cleared(raw: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(raw.get("cleared"), dict):
            raw["cleared"] = {}
        return raw["cleared"]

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

    def load(
        self, workbook: dict[str, Mark] | None = None, workbook_day: date | None = None
    ) -> dict[str, Mark]:
        """Every mark now. ``workbook`` holds the marks typed in the AP Matching workbook written
        on ``workbook_day``: they count unless AP has its own mark for the item, or an Undo made
        since that workbook was written."""
        raw = self.doc.read()
        self._merge_conflicts(raw)
        cleared = raw.get("cleared") if isinstance(raw.get("cleared"), dict) else {}
        out: dict[str, Mark] = {}
        for key, mark in (workbook or {}).items():
            if key in cleared and (
                workbook_day is None or _when(cleared[key]).astimezone().date() >= workbook_day
            ):
                continue
            out[key] = mark
        self._odd = 0
        for key, value in raw["marks"].items():
            try:
                known = {k: v for k, v in value.items() if k in Mark.model_fields}
                out[key] = Mark.model_validate({"at": LONG_AGO, **known})
            except (ValidationError, AttributeError):
                self._odd += 1  # stays in the file as it is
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
        return out

    # -- writing -----------------------------------------------------------------------------
    def _stamp(self, raw: dict[str, Any], key: str) -> datetime:
        """Now, or just after the last word on this item: another PC's clock may run ahead, and
        the newest mark has to win."""
        return max(self.now(), self._latest(raw, key) + timedelta(milliseconds=1))

    def set(self, key: str, status: str, note: str = "", label: str = "") -> Mark:
        key = check_key(key)
        note = clean_note(note)
        label = clean_note(label[:300])
        if status not in ("done", "wrong", "emailed"):
            raise APError("invalid_input", "That is not a mark AP knows.")
        made: list[Mark] = []

        def change(raw: dict[str, Any]) -> bool:
            self._merge_conflicts(raw)
            mark = Mark(status=status, note=note, at=self._stamp(raw, key), label=label)
            before = raw["marks"].get(key)
            extra = before if isinstance(before, dict) else {}
            raw["marks"][key] = {**extra, **mark.model_dump(mode="json")}
            self._cleared(raw).pop(key, None)
            made[:] = [mark]
            return True

        self.doc.update(change)
        return made[0]

    def clear(self, key: str) -> None:
        """Undo: take the mark back."""
        key = check_key(key)

        def change(raw: dict[str, Any]) -> bool:
            self._merge_conflicts(raw)
            at = self._stamp(raw, key)
            raw["marks"].pop(key, None)
            self._cleared(raw)[key] = at.isoformat()
            return True

        self.doc.update(change)
