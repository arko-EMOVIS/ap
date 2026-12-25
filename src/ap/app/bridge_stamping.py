"""The Invoice Filing screen. One part of ``Api`` (``bridge.py``)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Any

from pydantic import BaseModel, Field, StringConstraints

from ap.app.bridge_base import _api
from ap.fillsign import Place
from ap.stamping import Ask

if TYPE_CHECKING:
    from ap.workspace import Workspace

Lines = Annotated[str, StringConstraints(max_length=40_000)]


RowId = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{24}$")]
Point = Annotated[float, Field(ge=0, le=20_000, allow_inf_nan=False)]


class _PlaceIn(BaseModel):
    x: Point
    y: Point
    white: bool = False


Number = Annotated[str, StringConstraints(pattern=r"^\d{10}$")]
FolderName = Annotated[str, StringConstraints(min_length=1, max_length=255)]
InvoiceId = Annotated[str, StringConstraints(min_length=1, max_length=600)]


class _LookIn(BaseModel):
    lines: Lines
    places: dict[RowId, _PlaceIn] = Field(default={}, max_length=400)
    company: Annotated[str, StringConstraints(pattern=r"^(\d{4})?$")] = ""
    picks: dict[Number, Annotated[list[InvoiceId], Field(max_length=400)]] = Field(
        default={}, max_length=400
    )
    pdfs: dict[InvoiceId, RowId] = Field(default={}, max_length=400)
    into: dict[RowId, FolderName] = Field(default={}, max_length=400)

    def ask(self) -> Ask:
        places = {k: Place(p.x, p.y, p.white) for k, p in self.places.items()}
        return Ask(self.lines, places, self.company, dict(self.picks), self.pdfs, self.into)


class _StampIn(_LookIn):
    rows: list[RowId] = Field(min_length=1, max_length=400)


class _CompanyIn(BaseModel):
    company: Annotated[str, StringConstraints(pattern=r"^\d{4}$")]


class _MoveLookIn(BaseModel):
    into: dict[InvoiceId, FolderName] = Field(default={}, max_length=400)


class _MoveIn(_MoveLookIn):
    ids: list[RowId] = Field(min_length=1, max_length=400)


class _RenameIn(BaseModel):
    key: InvoiceId
    id: RowId


class StampingApi:
    def _need(self) -> Workspace:  # Api has it
        raise NotImplementedError

    @_api
    def stamp_look(self, ask: Any = None) -> dict[str, Any]:
        """What AP would do with the pasted SAP lines. Changes nothing. ``places``: the spots a
        person chose for new stamps, by the row's ``key``. With a ``company`` the lines are its
        payments, and ``picks`` says which invoices the person ticked for each. ``pdfs`` and
        ``into``: the PDFs and vendor folders they selected themselves."""
        data = _LookIn.model_validate(ask)
        return self._need().stamp_look(data.ask()).model_dump(mode="json")

    @_api
    def stamp_pdfs(self) -> dict[str, Any]:
        """The PDFs in Pending and Recorded, to select one by hand."""
        return {"pdfs": [p.model_dump(mode="json") for p in self._need().stamp_pdfs()]}

    @_api
    def stamp_folders(self, company: Any = None) -> dict[str, Any]:
        """The names of the vendor folders in a company's Paid folder."""
        data = _CompanyIn(company=company)
        return {"folders": self._need().stamp_folders(data.company)}

    @_api
    def look_moves(self, into: Any = None) -> dict[str, Any]:
        """Where each misplaced PDF would go. Changes nothing. ``into``: by issue, the vendor
        folder a person selected."""
        data = _MoveLookIn(into=into or {})
        return {"moves": [m.model_dump(mode="json") for m in self._need().look_moves(data.into)]}

    @_api
    def move_pdfs(self, ids: Any = None, into: Any = None) -> dict[str, Any]:
        """Move misplaced PDFs, by the ids ``look_moves`` gave. The page refreshes after it."""
        data = _MoveIn(ids=ids, into=into or {})
        done = self._need().move(data.ids, data.into)
        return {
            "acts": [a.id for a in done.acts],
            "batch": done.acts[0].batch if done.acts else "",
            "failed": done.failed,
        }

    @_api
    def look_renames(self) -> dict[str, Any]:
        """The old and the new name of each misnamed PDF. Changes nothing."""
        return {"renames": [r.model_dump(mode="json") for r in self._need().look_renames()]}

    @_api
    def rename_pdf(self, key: Any = None, id: Any = None) -> dict[str, Any]:
        """Give one PDF the tracker's File Name: the issue's key, and the id ``look_renames``
        gave. The page refreshes after it."""
        data = _RenameIn(key=key, id=id)
        done = self._need().rename(data.key, data.id)
        return {"acts": [a.id for a in done.acts], "batch": "", "failed": done.failed}

    @_api
    def stamp(self, ask: Any = None) -> dict[str, Any]:
        """Stamp and move the PDFs of ``rows``."""
        data = _StampIn.model_validate(ask)
        ws = self._need()
        done = ws.stamp(data.ask(), data.rows)
        if done.ids:
            ws.refresh()
        return {
            "acts": [a.id for a in done.acts],
            "batch": done.acts[0].batch if done.acts else "",
            "rows": done.ids,
            "moved": len(done.moved),
            "failed": done.failed,
        }
