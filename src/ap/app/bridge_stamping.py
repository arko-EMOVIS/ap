"""The SAP Numbers screen. One part of ``Api`` (``bridge.py``)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Any

from pydantic import BaseModel, Field, StringConstraints

from ap.app.bridge_base import _api
from ap.fillsign import Place

if TYPE_CHECKING:
    from ap.workspace import Workspace

Lines = Annotated[str, StringConstraints(max_length=40_000)]


RowId = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{24}$")]
Point = Annotated[float, Field(ge=0, le=20_000, allow_inf_nan=False)]


class _PlaceIn(BaseModel):
    x: Point
    y: Point
    white: bool = False


class _LookIn(BaseModel):
    lines: Lines
    places: dict[RowId, _PlaceIn] = Field(default={}, max_length=400)

    def chosen(self) -> dict[str, Place]:
        return {k: Place(p.x, p.y, p.white) for k, p in self.places.items()}


class _StampIn(_LookIn):
    rows: list[RowId] = Field(min_length=1, max_length=400)


class StampingApi:
    def _need(self) -> Workspace:  # Api has it
        raise NotImplementedError

    @_api
    def stamp_look(self, lines: Any = None, places: Any = None) -> dict[str, Any]:
        """What AP would do with the pasted SAP lines. Changes nothing. ``places``: the spots a
        person chose for new stamps, by the row's ``key``."""
        data = _LookIn(lines=lines, places=places or {})
        return self._need().stamp_look(data.lines, data.chosen()).model_dump(mode="json")

    @_api
    def stamp(self, lines: Any = None, rows: Any = None, places: Any = None) -> dict[str, Any]:
        """Stamp and move the ticked PDFs."""
        data = _StampIn(lines=lines, rows=rows, places=places or {})
        ws = self._need()
        done = ws.stamp(data.lines, data.rows, data.chosen())
        if done.ids:
            ws.refresh()
        return {
            "act": done.act.model_dump(mode="json") if done.act else None,
            "rows": done.ids,
            "moved": len(done.moved),
            "failed": done.failed,
        }
