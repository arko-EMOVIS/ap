"""Record every file action before and after, for crash recovery (plan §4.1 #17).

The ledger is one text file, one JSON line per event, only ever added to:

    intent   "about to do this"         written and on disk before the action
    done     "it is in place, checked"  written after the result is confirmed
    failed   "tried, it went wrong"     the next run looks again
    blocked  "cannot tell, not touched" a person needs to look
    torn     marks a half-written line left by a run that died mid-write

``Ledger.run`` is the only way actions should be carried out. Besides the
action (``do``) the caller gives a ``check`` that looks at the real thing
(the file on disk) and answers one of:

    ABSENT   nothing of this action is there: safe to do it
    PRESENT  the finished result is there, exactly as it should be
    UNCLEAR  something else is there (half done, damaged, unexpected)

Rules:

* the ledger says ``done``  -> skipped; neither ``check`` nor ``do`` is called
* ``check`` says PRESENT    -> marked done without doing it again (a stopped
  run had already done it, or the ledger was lost)
* ``check`` says UNCLEAR    -> ``do`` is NOT called; logged as blocked and
  ``ActionBlockedError`` is raised so it goes to a person
* ``check`` says ABSENT     -> intent, ``do``, ``check`` again; only PRESENT
  is logged as done

So ``do`` is only ever called when ``check`` has just said nothing is there,
and an action that ran but did not come out right is never repeated on top
of itself.

One run at a time: the ledger takes no lock (production adds one, §7.1).
Because of the rules above a second run sees PRESENT and skips, but two runs
at the very same moment are not protected against.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

from apagent.io.files import FileBusyError, FileStore

Phase = Literal["intent", "done", "failed", "blocked"]
State = Literal["absent", "present", "unclear"]
ABSENT: State = "absent"
PRESENT: State = "present"
UNCLEAR: State = "unclear"
_BOM = b"\xef\xbb\xbf"


class LedgerCorruptError(Exception):
    """The ledger has a damaged line that is not the tail of a crashed run."""


class LedgerUnavailableError(Exception):
    """The ledger could not be read or written; nothing more is done this run."""


class LedgerConflictError(Exception):
    """An action id was reused for a different action."""


class ActionNotVerifiedError(Exception):
    """The action ran without error but its result is not in place as expected."""


class ActionBlockedError(Exception):
    """What is on disk is neither "not done" nor "done": left alone for a person."""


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
    # done: carried out now. skipped: the ledger already said done.
    # recovered: found already in place; confirmed and marked done.
    status: Literal["done", "skipped", "recovered"]
    result: dict[str, Any] | None = field(default=None)


def _canon(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def _now() -> datetime:
    return datetime.now().replace(microsecond=0)


def _state(value: Any) -> State:
    if value not in (ABSENT, PRESENT, UNCLEAR):
        raise TypeError(f"check must return ABSENT, PRESENT or UNCLEAR, got {value!r}")
    return value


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
        self._broken = False
        self._load()

    # --- reading ---------------------------------------------------------

    def _load(self) -> None:
        if not self._store.exists(self._path):
            return
        try:
            data = self._store.read_bytes(self._path)
        except FileBusyError as exc:
            raise LedgerUnavailableError(f"{self._path} is locked; try again later") from exc
        if not data:
            # A ledger is never empty once it exists: this is a cloud
            # placeholder or a failed sync, not "nothing has been done".
            raise LedgerUnavailableError(f"{self._path} exists but reads as empty")
        if data.startswith(_BOM):
            data = data[len(_BOM) :]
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
            if event["seq"] <= self._seq:
                raise LedgerCorruptError(f"{self._path}: line {number} is out of order")
            self._seq = event["seq"]
            self._apply(event)
        if bad or not ends_clean:
            # The last run died while writing. Close the line; if it was only
            # half written, mark it so later runs know it was seen.
            self._append("\n")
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
        if phase not in ("intent", "done", "failed", "blocked"):
            return None
        if not isinstance(event.get("action"), str):
            return None
        if phase in ("intent", "blocked") and not (
            isinstance(event.get("kind"), str) and isinstance(event.get("params"), dict)
        ):
            return None
        return event

    def _apply(self, event: dict[str, Any]) -> None:
        phase = event["phase"]
        if phase == "torn":
            return
        action_id = event["action"]
        action = self._actions.get(action_id)
        if action is not None and action.phase == "done":
            return  # done is final; nothing later can undo it
        if phase in ("intent", "blocked"):
            self._actions[action_id] = Action(
                action_id, event["kind"], event["params"], phase, error=event.get("error")
            )
            return
        if action is None:
            raise LedgerCorruptError(f"{self._path}: '{phase}' for {action_id} without an intent")
        action.phase = phase
        action.result = event.get("result")
        action.error = event.get("error")

    # --- writing ---------------------------------------------------------

    def _append(self, text: str) -> None:
        if self._broken:
            raise LedgerUnavailableError(f"{self._path}: an earlier write failed; stop this run")
        try:
            self._store.append_text(self._path, text)
        except BaseException:
            # The line may be half written. Nothing more may be logged, so
            # nothing more may be done; the next run heals the line.
            self._broken = True
            raise

    def _write(self, event: dict[str, Any]) -> None:
        full = {"seq": self._seq + 1, "at": self._clock().isoformat(), **event}
        self._append(json.dumps(full, ensure_ascii=False) + "\n")
        self._seq += 1
        self._apply(full)

    # --- use -------------------------------------------------------------

    def status(self, action_id: str) -> Phase | None:
        action = self._actions.get(action_id)
        return action.phase if action else None

    def action(self, action_id: str) -> Action | None:
        """A copy of what the ledger holds for this id (nothing changes), or None."""
        return copy.deepcopy(self._actions.get(action_id))

    def actions(self, kind: str) -> list[Action]:
        """Copies of every action of this kind, in the order the ledger first saw them."""
        return [copy.deepcopy(a) for a in self._actions.values() if a.kind == kind]

    def unfinished(self) -> list[Action]:
        """Actions a stopped, failed or blocked run left open, oldest first."""
        return [a for a in self._actions.values() if a.phase != "done"]

    def run(
        self,
        action_id: str,
        kind: str,
        params: dict[str, Any],
        do: Callable[[], dict[str, Any] | None],
        check: Callable[[], State],
    ) -> Outcome:
        if self._broken:
            raise LedgerUnavailableError(f"{self._path}: an earlier write failed; stop this run")
        params = json.loads(_canon(params))  # own copy; fails now if not plain JSON data
        known = self._actions.get(action_id)
        if known and (known.kind, _canon(known.params)) != (kind, _canon(params)):
            raise LedgerConflictError(
                f"{action_id} is already in the ledger as {known.kind} {_canon(known.params)}"
            )
        if known and known.phase == "done":
            return Outcome("skipped", known.result)

        head = {"action": action_id, "kind": kind, "params": params}
        state = _state(check())
        if state == PRESENT:
            if known is None:
                self._write({**head, "phase": "intent"})
            result = {"recovered": True}
            self._write({"action": action_id, "phase": "done", "result": result})
            return Outcome("recovered", result)
        if state == UNCLEAR:
            error = "what is on disk is neither untouched nor finished; left alone"
            if known is None or known.phase != "blocked":
                self._write({**head, "phase": "blocked", "error": error})
            raise ActionBlockedError(f"{action_id}: {error}")

        self._write({**head, "phase": "intent"})
        try:
            result = do()
        except Exception as exc:
            self._write({"action": action_id, "phase": "failed", "error": repr(exc)})
            raise
        after = _state(check())
        if after != PRESENT:
            error = f"the action ran but the result is {after}, not confirmed"
            self._write({"action": action_id, "phase": "failed", "error": error})
            raise ActionNotVerifiedError(f"{action_id}: {error}")
        self._write({"action": action_id, "phase": "done", "result": result})
        return Outcome("done", result)
