"""``ap-activity.json``: what was done in AP, for the History page and for Undo.

Every action a person takes is one ``Act`` with a sentence. One that can be taken back also holds
what that needs (``undo``: ``{"do": <name>, …}``); ``Undoers`` knows how to do each. The record is
never worth failing the action itself for: when the file is locked, the action stands and the act
is kept in memory for this session.
"""

from __future__ import annotations

import logging
import secrets
import threading
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from ap.errors import APError
from ap.io.jsondoc import JsonDoc
from ap.io.safe import WriteArea
from ap.model import Act

log = logging.getLogger(__name__)

NAME = "ap-activity.json"
KEEP = timedelta(days=400)
TEXT_MAX = 400

# Takes the saved ``undo`` back. It must be safe to run again after it half worked, and raise an
# ``APError`` with a plain sentence when it cannot be done.
Undoer = Callable[[dict[str, Any]], None]


class Activity:
    def __init__(
        self, area: WriteArea, folder: Path, backups: Path, *, now: Callable[[], datetime]
    ) -> None:
        self.now = now
        self.undoers: dict[str, Undoer] = {}
        self._unsaved: list[Act] = []
        self._undoing = threading.Lock()
        self.doc = JsonDoc(
            area, folder / NAME, backups,
            section="acts", kind=list, what="The history of what you did", now=now,
        )  # fmt: skip

    def add(self, kind: str, text: str, undo: dict[str, Any] | None = None) -> Act:
        """Write down what was just done. ``undo`` holds plain JSON values only."""
        text = " ".join(str(text).split())[:TEXT_MAX]
        act = Act(id=secrets.token_hex(8), at=self.now(), kind=kind, text=text, undo=undo)
        self._save([*self._unsaved, act])
        return act

    def _save(self, acts: list[Act]) -> None:
        def change(raw: dict[str, Any]) -> bool:
            have = {x.get("id") for x in raw["acts"] if isinstance(x, dict)}
            raw["acts"] += [a.model_dump(mode="json") for a in acts if a.id not in have]
            oldest = self.now() - KEEP
            raw["acts"] = [x for x in raw["acts"] if not _older(x, oldest)]
            return True

        try:
            self.doc.update(change)
            self._unsaved = []
        except (APError, OSError):
            log.warning("what was done was not saved in the history yet", exc_info=True)
            self._unsaved = acts

    def load(self) -> list[Act]:
        """Newest first."""
        found: dict[str, Act] = {}
        for x in [*self.doc.read()["acts"], *self._unsaved]:
            act = x if isinstance(x, Act) else _act(x)
            if act is not None:
                found[act.id] = act
        return sorted(found.values(), key=lambda a: a.at.timestamp(), reverse=True)

    def undo(self, act_id: str) -> Act:
        """Take one act back. It is marked as undone only after that worked."""
        with self._undoing:
            act = next((a for a in self.load() if a.id == act_id), None)
            if act is None:
                raise APError("invalid_input", "AP does not have that in its history.")
            if act.undone is not None:
                return act
            undoer = self.undoers.get(str((act.undo or {}).get("do")))
            if undoer is None:
                raise APError("not_possible", "That cannot be undone.")
            undoer(act.undo or {})
            done = act.model_copy(update={"undone": self.now()})
            self._mark(done)
            return done

    def _mark(self, done: Act) -> None:
        def change(raw: dict[str, Any]) -> bool:
            for x in raw["acts"]:
                if isinstance(x, dict) and x.get("id") == done.id:
                    x["undone"] = done.model_dump(mode="json")["undone"]
                    return True
            return False

        if any(a.id == done.id for a in self._unsaved):
            self._unsaved = [done if a.id == done.id else a for a in self._unsaved]
            return
        try:
            self.doc.update(change)
        except (APError, OSError):
            log.warning("the undo was not saved in the history", exc_info=True)

    @property
    def warnings(self) -> list[str]:
        return list(self.doc.kept)


def _act(raw: Any) -> Act | None:
    try:
        act = Act.model_validate(raw)
    except ValidationError:
        return None
    return act if act.at.tzinfo else act.model_copy(update={"at": act.at.astimezone()})


def _older(raw: Any, than: datetime) -> bool:
    act = _act(raw)
    return act is not None and act.at < than
