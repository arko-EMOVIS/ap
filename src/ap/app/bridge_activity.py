"""The History page and Undo. One part of ``Api`` (``bridge.py``)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Any

from pydantic import BaseModel, StringConstraints

from ap.app.bridge_base import _api

if TYPE_CHECKING:
    from ap.workspace import Workspace


class _ActIn(BaseModel):
    act: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{16}$")]


class ActivityApi:
    def _need(self) -> Workspace:  # Api has it
        raise NotImplementedError

    @_api
    def activity(self) -> dict[str, Any]:
        """What was done, newest first."""
        acts = self._need().activity.load()
        return {"acts": [a.model_dump(mode="json") for a in acts]}

    @_api
    def undo_act(self, act: Any = None) -> dict[str, Any]:
        data = _ActIn(act=act)
        return {"act": self._need().activity.undo(data.act).model_dump(mode="json")}

    @_api
    def undo_batch(self, batch: Any = None) -> dict[str, Any]:
        """All that one press did. ``failed`` says what stayed as it is, and why."""
        acts, failed = self._need().activity.undo_batch(_ActIn(act=batch).act)
        return {"acts": [a.model_dump(mode="json") for a in acts], "failed": failed}
