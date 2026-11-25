"""The bridge for SAP Data, the flags, Match and the Overview counts (AP_Design.md §5.1,
§5.9, §6.3): loading the SAP exports, working out flags and status, the Match page and the
Overview counts.

Owned by that screen's builder; see ``ap.app.bridge_base`` for how a method is written and
``ui/README.md`` (Adding a screen) for the files a screen owns. The work is done in
``ap.app.sapdata_service`` (and the pure ``ap.flags`` engine); each method here only checks its
input and turns problems into sentences.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from ap.app import sapdata_service as service
from ap.app.bridge_base import ApiParts, _api, _invalid, _InvoiceIn, error
from ap.io.store import NotFoundError, StoreError

# Calls recorded for the browser preview by ``scripts/make_mock_data.py``: (method, args), each
# run on the demo world and written to ``ui/app/mock/recorded/sapdata.js``. The first call of a
# method also answers that method when the page passes other arguments.
# The load comes first, so the preview shows the screens after today's exports are loaded (the
# demo world itself starts with yesterday's load only: Arko presses the button in the beta).
RECORD: list[tuple[str, tuple]] = [
    ("sapdata_load", ()),
    ("sapdata_state", ()),
    ("sapdata_overview", ()),
    ("sapdata_match", (22,)),  # Partial GR just outside the tolerance (after today's load)
    ("sapdata_match", (2,)),   # two POs on one invoice
    ("sapdata_match", (1,)),   # no PO yet; the vendor has an open PO to pick
    ("sapdata_match", (21,)),  # Ready, GR just inside the tolerance
]

NO_DATABASE = "There is no database yet."


class _PickedLine(BaseModel):
    po: str = Field(min_length=1, max_length=20)
    amount: str | None = Field(default=None, max_length=24)


class _UseLinesIn(_InvoiceIn):
    lines: list[_PickedLine] = Field(min_length=1, max_length=20)


class SapDataApi(ApiParts):
    """SAP Data, the flags, Match and the Overview counts (AP_Design.md §5.1, §5.9, §6.3).
    Every public method is decorated ``@_api()``."""

    def _exports_folder(self) -> Path | None:
        config = self._config
        if config is None:
            return None
        try:
            return config.sap_exports_dir
        except Exception:  # a refused path in the settings: said as "no folder"
            return None

    @_api()
    def sapdata_state(self) -> dict[str, Any]:
        """The files in SAP Exports (kind, name, date, whether loaded), the last load and what
        it changed, and the loads before it."""
        folder = self._exports_folder()
        if folder is None:
            return error("no_folder", "AP has no SAP Exports folder set. Check Settings.")
        try:
            return service.state(folder, self._store, self._today())
        except StoreError as exc:
            return error("store_failed", str(exc))

    @_api()
    def sapdata_load(self) -> dict[str, Any]:
        """*Load Today's Exports*: read them, work out every open invoice's flags and status,
        record the load. Refused (nothing changed) when a file is missing, unreadable or not
        today's."""
        if self._store is None or self._config is None:
            return error("no_database", NO_DATABASE)
        folder = self._exports_folder()
        if folder is None:
            return error("no_folder", "AP has no SAP Exports folder set. Check Settings.")
        try:
            result = service.load(folder, self._store, self._today(), self._config.user_name)
        except service.SapDataProblem as exc:
            return error(exc.code, str(exc))
        except StoreError as exc:
            return error("store_failed", str(exc))
        return {"ok": True, "load": service.public_files(result)}

    @_api()
    def sapdata_overview(self) -> dict[str, Any]:
        """The Overview: counts by status and flag, aging bands, the oldest open invoices, the
        export dates and what needs attention."""
        if self._store is None:
            return error("no_database", NO_DATABASE)
        try:
            return service.overview(self._store, self._today())
        except StoreError as exc:
            return error("store_failed", str(exc))

    @_api()
    def sapdata_match(self, invoice_id: Any = None) -> dict[str, Any]:
        """The Match page of one invoice: its PO lines, receipts, PRs, other invoices on the
        same POs and the GR check for each part, from the last load's files."""
        try:
            data = _InvoiceIn(invoice_id=invoice_id)
        except ValidationError as exc:
            return _invalid(exc)
        if self._store is None:
            return error("no_database", NO_DATABASE)
        folder = self._exports_folder()
        if folder is None:
            return error("no_folder", "AP has no SAP Exports folder set. Check Settings.")
        try:
            return service.match_view(folder, self._store, self._today(), data.invoice_id)
        except NotFoundError:
            return error("not_found", "There is no invoice with that id.")
        except StoreError as exc:
            return error("store_failed", str(exc))

    @_api()
    def sapdata_use_lines(self, invoice_id: Any = None, lines: Any = None) -> dict[str, Any]:
        """*Use These Lines*: the PO lines a person picked on Match become the invoice's lines
        (PO and amount). The GR still follows only from the calculation."""
        try:
            data = _UseLinesIn(invoice_id=invoice_id, lines=lines)
        except ValidationError as exc:
            return _invalid(exc)
        if self._store is None or self._config is None:
            return error("no_database", NO_DATABASE)
        folder = self._exports_folder()
        if folder is None:
            return error("no_folder", "AP has no SAP Exports folder set. Check Settings.")
        try:
            return service.use_lines(
                folder, self._store, self._today(), self._config.user_name, data.invoice_id,
                [(ln.po, ln.amount) for ln in data.lines])
        except service.SapDataProblem as exc:
            return error(exc.code, str(exc))
        except NotFoundError:
            return error("not_found", "There is no invoice with that id.")
        except StoreError as exc:
            return error("store_failed", str(exc))
