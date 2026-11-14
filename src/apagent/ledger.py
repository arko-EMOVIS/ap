"""Record every file action before and after, for crash recovery (plan §4.1 #17).

The ledger is one text file, one JSON line per event, only ever added to:

    intent   "about to do this"      written and on disk before the action
    done     "did it, and checked"   written after the action is verified
    failed   "tried, it went wrong"  the next run tries again
    torn     marks a half-written line left by a run that died mid-write

``Ledger.run`` is the only way actions should be carried out:

* already ``done``              -> skipped, the action is not called again
* ``intent``/``failed`` on file -> the run stopped halfway. ``verify`` says
  whether the effect is in place. If so it is marked done without redoing
  it; if not, the action runs again.
* new                           -> intent, action, verify, done

So ``do`` must be safe to run again when ``verify`` says its effect is not
in place, and ``verify`` must look at the real result (the file on disk),
not at anything remembered from the run.

One run at a time: the ledger does no locking (production adds a lock, §7.1).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

from apagent.io.files import FileStore

Phase = Literal["intent", "done", "failed"]


class LedgerCorruptError(Exception):
    """The ledger has a damaged line that is not the tail of a crashed run."""


class LedgerConflictError(Exception):
    """An action id was reused for a different action."""


class ActionNotVerifiedError(Exception):
    """The action ran without error but its effect is not in place."""


@dataclass
class Action:
    action_id: str
    kind: str
    params: dict[str, Any]
    phase: Phase
    result: dict[str, Any] | None = None
    error: str | None = None


@dataclass(frozen=True)
class Outcome:
    # done: carried out now. skipped: was already done. recovered: a stopped
    # run had already carried it out; it was confirmed and marked done.
    status: Literal["done", "skipped", "recovered"]
    result: dict[str, Any] | None = field(default=None)


def _canon(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def _now() -> datetime:
    return datetime.now().replace(microsecond=0)


class Ledger:
    def __init__(
        self,
        store: FileStore,
        path: str = "ledger.jsonl",
        *,
        clock: Callable[[], datetime] = _now,
    ) -> None:
        self._store = store
        self._path = path
        self._clock = clock
        self._actions: dict[str, Action] = {}
        self._seq = 0
        self._load()

    # --- reading ---------------------------------------------------------

    def _load(self) -> None:
        if not self._store.exists(self._path):
            return
        data = self._store.read_bytes(self._path)
        ends_clean = data.endswith(b"\n")
        rows = data.split(b"\n")
        if ends_clean:
            rows.pop()
        bad: list[int] = []  # damaged lines not yet covered by a "torn" marker
        for number, raw in enumerate(rows, start=1):
            if not raw.strip():
                continue
            event = self._parse(raw)
            if event is None:
                bad.append(number)
                continue
            if bad and event["phase"] != "torn":
                raise LedgerCorruptError(
                    f"{self._path}: line {bad[0]} is damaged and is not the end of a "
                    "stopped run. Nothing was changed; a person needs to look."
                )
            bad = []
            self._seq = max(self._seq, event["seq"])
            self._apply(event)
        if bad or not ends_clean:
            # The last run died while writing. Close the line; if it was only
            # half written, mark it so later runs know it was seen.
            self._store.append_text(self._path, "\n")
            if bad:
                self._write({"phase": "torn", "lines": bad})

    @staticmethod
    def _parse(raw: bytes) -> dict[str, Any] | None:
        try:
            event = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None
        if not isinstance(event, dict) or not isinstance(event.get("seq"), int):
            return None
        phase = event.get("phase")
        if phase == "torn":
            return event
        if phase not in ("intent", "done", "failed") or not isinstance(event.get("action"), str):
            return None
        if phase == "intent" and not (
            isinstance(event.get("kind"), str) and isinstance(event.get("params"), dict)
        ):
            return None
        return event

    def _apply(self, event: dict[str, Any]) -> None:
        phase = event["phase"]
        if phase == "torn":
            return
        action_id = event["action"]
        if phase == "intent":
            self._actions[action_id] = Action(action_id, event["kind"], event["params"], "intent")
            return
        action = self._actions.get(action_id)
        if action is None:
            raise LedgerCorruptError(f"{self._path}: '{phase}' for {action_id} without an intent")
        action.phase = phase
        action.result = event.get("result")
        action.error = event.get("error")

    # --- writing ---------------------------------------------------------

    def _write(self, event: dict[str, Any]) -> None:
        self._seq += 1
        full = {"seq": self._seq, "at": self._clock().isoformat(), **event}
        self._store.append_text(self._path, _canon_line(full))
        self._apply(full)

    # --- use -------------------------------------------------------------

    def status(self, action_id: str) -> Phase | None:
        action = self._actions.get(action_id)
        return action.phase if action else None

    def unfinished(self) -> list[Action]:
        """Actions a stopped or failed run left open, oldest first."""
        return [a for a in self._actions.values() if a.phase != "done"]

    def run(
        self,
        action_id: str,
        kind: str,
        params: dict[str, Any],
        do: Callable[[], dict[str, Any] | None],
        verify: Callable[[], bool],
    ) -> Outcome:
        known = self._actions.get(action_id)
        if known and (known.kind, _canon(known.params)) != (kind, _canon(params)):
            raise LedgerConflictError(
                f"{action_id} is already in the ledger as {known.kind} {_canon(known.params)}"
            )
        if known and known.phase == "done":
            return Outcome("skipped", known.result)
        if known and verify():
            result = {"recovered": True}
            self._write({"action": action_id, "phase": "done", "result": result})
            return Outcome("recovered", result)

        self._write({"action": action_id, "phase": "intent", "kind": kind, "params": params})
        try:
            result = do()
        except Exception as exc:
            self._write({"action": action_id, "phase": "failed", "error": repr(exc)})
            raise
        if not verify():
            error = "the action ran but its result could not be confirmed"
            self._write({"action": action_id, "phase": "failed", "error": error})
            raise ActionNotVerifiedError(f"{action_id}: {error}")
        self._write({"action": action_id, "phase": "done", "result": result})
        return Outcome("done", result)


def _canon_line(event: dict[str, Any]) -> str:
    return json.dumps(event, ensure_ascii=False) + "\n"
