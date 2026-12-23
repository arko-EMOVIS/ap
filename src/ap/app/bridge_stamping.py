"""The SAP Numbers screen. One part of ``Api`` (``bridge.py``)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Any

from pydantic import BaseModel, Field, StringConstraints

from ap.app.bridge_base import _api

if TYPE_CHECKING:
    from ap.workspace import Workspace

Lines = Annotated[str, StringConstraints(max_length=40_000)]


class _LookIn(BaseModel):
    lines: Lines


class _StampIn(BaseModel):
    lines: Lines
    rows: list[Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{24}$")]] = Field(
        min_length=1, max_length=400
    )


class StampingApi:
    def _need(self) -> Workspace:  # Api has it
        raise NotImplementedError

    @_api
    def stamp_look(self, lines: Any = None) -> dict[str, Any]:
        """What AP would do with the pasted SAP lines. Changes nothing."""
        data = _LookIn(lines=lines)
        return self._need().stamp_look(data.lines).model_dump(mode="json")

    @_api
    def stamp(self, lines: Any = None, rows: Any = None) -> dict[str, Any]:
        """Stamp and move the ticked PDFs."""
        data = _StampIn(lines=lines, rows=rows)
        ws = self._need()
        done = ws.stamp(data.lines, data.rows)
        if done.ids:
            ws.refresh()
        return {
            "act": done.act.model_dump(mode="json") if done.act else None,
            "rows": done.ids,
            "moved": len(done.moved),
            "failed": done.failed,
        }
