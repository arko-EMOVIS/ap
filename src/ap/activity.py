"""``ap-activity.json``: what was done in AP, for the History page and for Undo.

Every action a person takes is one ``Act`` with a sentence. One that can be taken back also holds
what that needs (``undo``: ``{"do": <name>, …}``); ``Undoers`` knows how to do each. The record is
never worth failing the action itself for: when the file is locked, the action stands and the act
is kept in memory for this session.
"""

from __future__ import annotations

import json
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
from ap.io.safe import WriteArea, open_shared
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
        self.folder = folder
        self.now = now
        self.undoers: dict[str, Undoer] = {}
        self._unsaved: list[Act] = []
        self._undone: dict[str, Act] = {}  # undone, but the file could not take it yet
        self._amended: dict[str, Act] = {}  # the same for a correction
        self._undoing = threading.Lock()
        self._saving = threading.RLock()  # ``_unsaved``
        self.doc = JsonDoc(
            area, folder / NAME, backups,
            section="acts", kind=list, what="The history of what you did", now=now,
        )  # fmt: skip

    def add(
        self, kind: str, text: str, undo: dict[str, Any] | None = None, *, must: bool = False
    ) -> Act:
        """Write down what was just done. ``undo`` holds plain JSON values only. ``must``: raise
        when the file did not take it, for what may not happen without an Undo."""
        return self.add_all(kind, [(text, undo)], must=must)[0]

    def add_all(
        self, kind: str, each: list[tuple[str, dict[str, Any] | None]], *, must: bool = False
    ) -> list[Act]:
        """Several things done with one press: an act each, so each can be taken back by itself.
        They share a ``batch``, to be taken back together too."""
        batch, now = secrets.token_hex(8) if len(each) > 1 else "", self.now()
        acts = [
            Act(id=secrets.token_hex(8), at=now, kind=kind, undo=undo, batch=batch,
                text=" ".join(str(text).split())[:TEXT_MAX])
            for text, undo in each
        ]  # fmt: skip
        with self._saving:
            self._save([*self._unsaved, *acts])
            ids = {a.id for a in acts}
            if must and any(a.id in ids for a in self._unsaved):
                self._unsaved = [a for a in self._unsaved if a.id not in ids]
                raise APError(
                    "not_saved", "AP could not save its history, so there would be no Undo. "
                    f"Nothing was changed. {self.doc.problem or 'Try again in a moment.'}",
                )  # fmt: skip
        return acts

    def amend(self, act: Act, text: str, undo: dict[str, Any] | None) -> Act:
        """Say something else about what was just written down: not all of it worked."""
        new = act.model_copy(update={"text": " ".join(text.split())[:TEXT_MAX], "undo": undo})
        self.amend_all([new])
        return new

    def amend_all(self, acts: list[Act]) -> None:
        """Several at once, each as it is now."""
        new = {a.id: a for a in acts}
        with self._saving:
            self._amended |= new
            self._save([new.get(a.id, a) for a in self._unsaved])

    def _merge_conflicts(self, raw: dict[str, Any]) -> bool:
        """Bring in what OneDrive's conflict copies have: every act, and what was undone."""
        changed = False
        have = {x.get("id"): x for x in raw["acts"] if isinstance(x, dict)}
        for path in sorted(self.folder.glob("ap-activity-*.json")):
            try:
                with open_shared(path) as fh:
                    other = json.loads(fh.read().decode("utf-8-sig"))
                theirs = [x for x in other["acts"] if _act(x) is not None]
            except (OSError, ValueError, KeyError, TypeError, RecursionError):
                log.warning("could not read the conflict copy %s", path.name)
                continue
            for x in theirs:
                ours = have.get(x["id"])
                if ours is None:
                    raw["acts"].append(x)
                    have[x["id"]] = x
                elif x.get("undone") and not ours.get("undone"):
                    ours["undone"] = x["undone"]
                else:
                    continue
                changed = True
        return changed

    def _save(self, acts: list[Act]) -> None:
        def change(raw: dict[str, Any]) -> bool:
            self._merge_conflicts(raw)
            have = {x.get("id") for x in raw["acts"] if isinstance(x, dict)}
            raw["acts"] += [a.model_dump(mode="json") for a in acts if a.id not in have]
            for x in raw["acts"]:
                if isinstance(x, dict) and (new := self._amended.get(x.get("id"))):
                    x["text"], x["undo"] = new.text, new.undo
            self._put_undone(raw)
            oldest = self.now() - KEEP
            raw["acts"] = [x for x in raw["acts"] if not _older(x, oldest)]
            return True

        try:
            self.doc.update(change)
            self._unsaved, self._undone, self._amended = [], {}, {}
        except (APError, OSError):
            log.warning("what was done was not saved in the history yet", exc_info=True)
            self._unsaved = acts

    def load(self) -> list[Act]:
        """Newest first."""
        found: dict[str, Act] = {}
        raw = self.doc.read()
        self._merge_conflicts(raw)
        for x in [*raw["acts"], *self._unsaved]:
            act = x if isinstance(x, Act) else _act(x)
            if act is not None:
                found[act.id] = self._undone.get(act.id) or self._amended.get(act.id, act)
        # two can have the same time: the one written later is the newer
        latest = reversed(list(found.values()))
        return sorted(latest, key=lambda a: a.at.timestamp(), reverse=True)

    def undo(self, act_id: str) -> Act:
        """Take one act back. It is marked as undone only after that worked."""
        with self._undoing:
            acts = self.load()
            act = next((a for a in acts if a.id == act_id), None)
            if act is None:
                raise APError("invalid_input", "AP does not have that in its history.")
            if act.undone is not None:
                return act
            undoer = self.undoers.get(str((act.undo or {}).get("do")))
            if undoer is None:
                raise APError("not_possible", "That cannot be undone.")
            for newer in acts[: acts.index(act)]:
                if newer.undone is None and _same_item(newer, act):
                    raise APError("changed", "It changed again since. Undo the newer one first.")
            undoer(act.undo or {})
            done = act.model_copy(update={"undone": self.now()})
            self._mark(done)
            return done

    def undo_batch(self, batch: str) -> tuple[list[Act], list[str]]:
        """Take back all that was done with one press, newest first. One that cannot be taken back
        does not keep the others: it is named in the second list."""
        acts = [a for a in self.load() if batch and a.batch == batch]
        done, failed = [], []
        for act in acts:
            if act.undone is not None or not act.undo:
                continue
            try:
                done.append(self.undo(act.id))
            except APError as exc:
                failed.append(exc.message)
        return done, failed

    def taken_back(self, key: str) -> None:
        """An item was put back without Undo: none of its acts counts any more."""
        now = self.now()
        with self._undoing:
            for act in self.load():
                if act.undone is None and (act.undo or {}).get("key") == key:
                    self._mark(act.model_copy(update={"undone": now}))

    def _put_undone(self, raw: dict[str, Any]) -> None:
        for x in raw["acts"]:
            if isinstance(x, dict) and x.get("id") in self._undone:
                x["undone"] = self._undone[x["id"]].model_dump(mode="json")["undone"]

    def _mark(self, done: Act) -> None:
        with self._saving:
            self._undone[done.id] = done
            self._save(self._unsaved)

    @property
    def warnings(self) -> list[str]:
        return [*self.doc.kept, *([self.doc.problem] if self.doc.problem else [])]


def _same_item(a: Act, b: Act) -> bool:
    one, two = a.undo or {}, b.undo or {}
    return bool(two.get("key")) and (one.get("do"), one.get("key")) == (two["do"], two["key"])


def _act(raw: Any) -> Act | None:
    try:
        act = Act.model_validate(raw)
    except ValidationError:
        return None
    return act if act.at.tzinfo else act.model_copy(update={"at": act.at.astimezone()})


def _older(raw: Any, than: datetime) -> bool:
    act = _act(raw)
    return act is not None and act.at < than
