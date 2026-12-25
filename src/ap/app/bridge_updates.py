"""Updates of AP itself. One part of ``Api`` (``bridge.py``)."""

from __future__ import annotations

from typing import Annotated, Any

from pydantic import BaseModel, StringConstraints

from ap.app.bridge_base import _api, at_work, error
from ap.updates import Updater

BUSY = {"stamp", "move_pdfs", "undo_act", "undo_batch", "open_reminders"}


class _KeyIn(BaseModel):
    key: Annotated[str, StringConstraints(min_length=1, max_length=300)]


class UpdatesApi:
    _updates: Updater
    _window: Any

    def _close(self) -> None:  # Api has it
        raise NotImplementedError

    @_api
    def update_status(self) -> dict[str, Any]:
        return self._updates.status()

    @_api
    def check_updates(self) -> dict[str, Any]:
        return self._updates.check_now()

    @_api
    def save_update_key(self, key: Any = None) -> dict[str, Any]:
        return self._updates.save_key(_KeyIn(key=key).key)

    @_api
    def remove_update_key(self) -> dict[str, Any]:
        return self._updates.remove_key()

    @_api
    def restart_to_update(self) -> dict[str, Any]:
        """Close AP; it opens again as the new version (``window._open``)."""
        if at_work() & BUSY:
            return error("busy", "AP is still working. Restart when it has finished.")
        self._updates.ask_restart()
        self._close()
        self._window.destroy()
        return {"ok": True}
