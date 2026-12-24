"""The Reminders screen, the directory and the email text. One part of ``Api`` (``bridge.py``).
AP only shows a finished message in Outlook; a person presses Send."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any

from pydantic import BaseModel, Field, StrictBool, StringConstraints

from ap.app import events
from ap.app.bridge_base import FAILED, _api, error
from ap.errors import APError
from ap.io.safe import read_steady
from ap.model import Person
from ap.reminders import make_message, named_files, new_tag

if TYPE_CHECKING:
    from ap.workspace import Workspace

log = logging.getLogger("ap.app.bridge")

Text = Annotated[str, StringConstraints(min_length=1, max_length=600)]


class _PersonIn(BaseModel):
    person: Person
    old_name: str = Field(default="", max_length=600)


class _NameIn(BaseModel):
    name: Text
    cc_manager: StrictBool | None = None
    sent: StrictBool = True
    copied: StrictBool = False


class _OpenIn(BaseModel):
    names: list[Text] = Field(min_length=1, max_length=500)
    cc: dict[Text, StrictBool] = Field(default_factory=dict, max_length=500)


class _TicksIn(BaseModel):
    ids: list[Text] = Field(max_length=20000)
    on: StrictBool


class _AssignIn(BaseModel):
    id: Text
    name: Annotated[str, StringConstraints(max_length=600)] = ""


class _SettingsIn(BaseModel):
    settings: dict[str, Any]


class _QuietIn(BaseModel):
    on: StrictBool


class RemindersApi:
    # Api has these
    _outlook_lock: threading.Lock
    _dialog: threading.Lock
    _window: Any
    _now: Callable[[], datetime]
    _sleep: Callable[[float], None]
    _pick_workbook: Callable[[Any, Path | None], Path | None]

    def _need(self) -> Workspace:
        raise NotImplementedError

    # -- reminders ---------------------------------------------------------------------------------
    @staticmethod
    def _reminders(ws: Workspace) -> dict[str, Any]:
        return {"reminders": ws.reminders().model_dump(mode="json")}

    @_api
    def reminders(self) -> dict[str, Any]:
        return self._reminders(self._need())

    @_api
    def save_person(self, person: Any = None, old_name: Any = "") -> dict[str, Any]:
        data = _PersonIn(person=person, old_name=old_name)
        ws = self._need()
        ws.reminder_store.save_person(data.person, data.old_name)
        return self._reminders(ws)

    @_api
    def remove_person(self, name: Any = None) -> dict[str, Any]:
        data = _NameIn(name=name)
        ws = self._need()
        ws.reminder_store.remove_person(data.name)
        return self._reminders(ws)

    @_api
    def set_ticks(self, ids: Any = None, on: Any = None) -> dict[str, Any]:
        data = _TicksIn(ids=ids, on=on)
        ws = self._need()
        ws.set_ticks(data.ids, data.on)
        return self._reminders(ws)

    @_api
    def assign_reminder(self, id: Any = None, name: Any = "") -> dict[str, Any]:
        """Whom to ask about one invoice; an empty name goes back to the tracker's requestor."""
        data = _AssignIn(id=id, name=name)
        ws = self._need()
        act = ws.assign_reminder(data.id, data.name)
        return {**self._reminders(ws), "act": act.id if act else ""}

    @_api
    def set_reminder_settings(self, settings: Any = None) -> dict[str, Any]:
        data = _SettingsIn(settings=settings)
        ws = self._need()
        ws.reminder_store.set_settings(data.settings)
        return self._reminders(ws)

    @_api
    def reminder_message(self, name: Any = None, cc_manager: Any = None) -> dict[str, Any]:
        data = _NameIn(name=name, cc_manager=cc_manager)
        ready = make_message(self._need(), data.name, data.cc_manager)
        return {"message": ready.message.model_dump(mode="json")}

    def _open_one(
        self, ws: Workspace, name: str, cc_manager: bool | None
    ) -> tuple[str, int, list[str]]:
        """One finished message in Outlook: the person's name, how many invoices, warnings."""
        tag = new_tag()
        place = ws.cache / "attachments" / tag
        try:
            ready = make_message(ws, name, cc_manager)
            message, person = ready.message, ready.person
            if not message.row_ids:
                raise APError("nothing_ticked", "No invoice is ticked.")
            if person.problem:
                raise APError("no_address", f"{person.person.name}: {person.problem}")
            from ap import outlook

            files = named_files(ws, ready, place)
            opened = self._now()
            outlook.open_message(message, files, tag)
        finally:
            ws.area.remove_tree(place)  # Outlook has its own copy by now
        rows = [r for r in person.rows if r.id in message.row_ids]
        invoices = list(dict.fromkeys(r.invoice_id for r in rows))
        warnings = list(message.warnings)
        try:
            ws.reminder_store.log_opened(
                person.person.name, message.to, message.cc, [r.id for r in rows], invoices,
                opened, subject=message.subject, entry_id=tag,
            )  # fmt: skip
        except APError as exc:
            warnings.append(f"The message is open, but AP did not write that down. {exc.message}")
        return person.person.name, len(invoices), warnings

    @staticmethod
    def _opened_act(ws: Workspace, opened: list[tuple[str, int, list[str]]]) -> None:
        if len(opened) == 1:
            name, count, _ = opened[0]
            many = "invoice" if count == 1 else "invoices"
            ws.activity.add("reminder", f"Opened a reminder to {name}, {count} {many}")
        elif opened:
            ws.activity.add("reminder", f"Opened {len(opened)} reminders")

    def _no_outlook(self, ws: Workspace) -> dict[str, Any] | None:
        if ws.demo:
            return error("demo", "The demo's people are made up, so AP does not open Outlook here.")
        if not self._outlook_lock.acquire(blocking=False):  # a second click opens no second email
            return error("outlook_busy", "AP is still busy with Outlook. Try again.")
        return None

    # pywebview runs every call on its own thread, so Outlook never holds up the window
    @_api
    def open_reminder(self, name: Any = None, cc_manager: Any = None) -> dict[str, Any]:
        """Show the finished message in Outlook. A person presses Send there; AP never does."""
        data = _NameIn(name=name, cc_manager=cc_manager)
        ws = self._need()
        if refused := self._no_outlook(ws):
            return refused
        try:
            one = self._open_one(ws, data.name, data.cc_manager)
        finally:
            self._outlook_lock.release()
        self._opened_act(ws, [one])
        return {"ok": True, "warnings": one[2], **self._reminders(ws)}

    @_api
    def open_reminders(self, names: Any = None, cc: Any = None) -> dict[str, Any]:
        """The same for several people, one message each. One that fails does not stop the
        others. ``cc``: by name, whether this message copies the manager."""
        data = _OpenIn(names=names, cc=cc or {})
        ws = self._need()
        if refused := self._no_outlook(ws):
            return refused
        opened, failed = [], []
        try:
            todo = list(dict.fromkeys(data.names))
            for n, name in enumerate(todo):
                if self._window is not None:
                    progress = {"done": n, "total": len(todo), "name": name}
                    events.emit(self._window, "reminder_progress", progress)
                try:
                    opened.append(self._open_one(ws, name, data.cc.get(name)))
                except APError as exc:
                    failed.append({"name": name, "message": exc.message})
                except Exception:
                    log.exception("the reminder for one person was not opened")
                    failed.append({"name": name, "message": FAILED})
        finally:
            self._outlook_lock.release()
        self._opened_act(ws, opened)
        return {
            "opened": [name for name, _, _ in opened],
            "failed": failed,
            "warnings": {name: warnings for name, _, warnings in opened if warnings},
            **self._reminders(ws),
        }

    @_api
    def check_sent(self, background: Any = False) -> dict[str, Any]:
        """Look in Sent Items for the messages AP opened. ``background``: nobody asked, so a
        closed or busy Outlook is not an error."""
        quiet = _QuietIn(on=background).on
        ws = self._need()
        store = ws.reminder_store
        waiting = [] if ws.demo else store.waiting()
        answer: dict[str, Any] = {"found": 0, "probably": 0, "complete": True, "problems": []}
        if waiting:
            from ap import outlook

            sender = store.load().settings.sender
            if not self._outlook_lock.acquire(timeout=0 if quiet else 5):
                if quiet:
                    return {**answer, "complete": False, **self._reminders(ws)}
                return error("outlook_busy", "AP is still busy with Outlook. Try again.")
            try:
                found = outlook.find_sent(
                    {e.id: e.opened for e in waiting},
                    mailboxes=[sender] if sender else [],
                    hints={e.id: (e.to, e.subject) for e in waiting if not e.not_it},
                )
            except APError as exc:
                if not quiet or exc.code not in ("outlook_closed", "outlook_busy"):
                    raise
                return {**answer, "complete": False, **self._reminders(ws)}
            finally:
                self._outlook_lock.release()
            for tag, at in found.items():
                if tag in found.by_address:
                    store.log_probably(tag, at)
                else:
                    store.log_sent(tag, at)
            answer = {
                "found": len(found) - len(found.by_address),
                "probably": len(found.by_address),
                "complete": found.complete,
                "problems": found.problems,
            }
        return {**answer, **self._reminders(ws)}

    @_api
    def mark_sent(
        self, name: Any = None, sent: Any = True, copied: Any = False, cc_manager: Any = None
    ) -> dict[str, Any]:
        """``copied``: it was not opened by AP, but copied and pasted into an email by hand."""
        data = _NameIn(name=name, sent=sent, copied=copied, cc_manager=cc_manager)
        ws = self._need()
        if data.sent and data.copied:
            ready = make_message(ws, data.name, data.cc_manager)
            rows = [r for r in ready.person.rows if r.id in ready.message.row_ids]
            if not rows:
                return error("nothing_ticked", "No invoice is ticked.")
            ws.reminder_store.log_copied(ready.message, ready.person.person.name, rows)
        else:
            ws.reminder_store.mark_sent(data.name, data.sent)
        return self._reminders(ws)

    @_api
    def import_reminders(self) -> dict[str, Any]:
        """Bring in the directory and the history of the old reminder workbook, from a copy."""
        ws = self._need()
        if self._window is None:
            return error("no_window", "There is no window to choose a file in.")
        if not self._dialog.acquire(blocking=False):
            return {"cancelled": True}  # the dialog is open already
        try:
            start = ws.folders.root
            picked = self._pick_workbook(self._window, start if start.is_dir() else None)
        finally:
            self._dialog.release()
        if picked is None:
            return {"cancelled": True}
        if picked.suffix.lower() not in (".xlsm", ".xlsx"):
            return error("invalid_input", "Choose an Excel workbook (.xlsm or .xlsx).")
        from ap.reminder_import import read_workbook

        data, _ = read_steady(picked, "The reminder workbook", sleep=self._sleep)
        copy = ws.cache / f"reminder workbook{picked.suffix.lower()}"
        ws.area.write_bytes(copy, data)
        try:
            got = read_workbook(copy)
        finally:
            ws.area.remove_file(copy)
        counts = ws.reminder_store.merge_import(got.people, got.sent, got.settings)
        counts["warnings"] = [*got.warnings, *counts["warnings"]]
        return {**counts, **self._reminders(ws)}
