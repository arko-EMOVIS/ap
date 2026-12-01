"""The bridge for SAP Data, the flags, Match and the Overview counts (AP_Design.md §5.1,
§5.9, §6.3): loading the SAP exports, working out flags and status, the Match page and the
Overview counts.

Owned by that screen's builder; see ``ap.app.bridge_base`` for how a method is written and
``ui/README.md`` (Adding a screen) for the files a screen owns. The work is done in
``ap.app.sapdata_service`` (and the pure ``ap.flags`` engine); each method here only checks its
input and turns problems into sentences.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from ap.app import sapdata_service as service
from ap.app.bridge_base import ApiParts, _api, _invalid, _InvoiceIn, error
from ap.app.edit_service import EditProblem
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
    ("sapdata_match", (12,)),  # its PO is a typo; the vendor's right PO covers it
    # the Match panel (Decisions 48): short, covers when picked, no PO yet, read-only
    ("sapdata_match_candidates", (22,)),
    ("sapdata_match_candidates", (12,)),
    ("sapdata_match_candidates", (1,)),
    ("sapdata_match_candidates", (33,)),
    ("sapdata_match_check", (12, {"lines": [{"po": "4593100012", "item": "10"}], "receipts": [],
                                  "amounts": []})),
    ("sapdata_match_check", (12, {"lines": [{"po": "4593100012", "item": "10"}],
                                  "receipts": [{"po": "4593100012", "ref": "5001000121"}],
                                  "amounts": []})),
    ("sapdata_match_check", (1, {"lines": [{"po": "4590100001", "item": "10"}], "receipts": [],
                                 "amounts": []})),
    ("sapdata_match_check", (1, {"lines": [{"po": "4590100001", "item": "10"}],
                                 "receipts": [{"po": "4590100001", "ref": "5001000011"}],
                                 "amounts": []})),
    ("sapdata_match_check", (22, {"lines": [{"po": "4510795987", "item": "10"}],
                                  "receipts": [], "amounts": []})),
    ("sapdata_match_check", (22, {"lines": [{"po": "4510795987", "item": "10"}],
                                  "receipts": [{"po": "4510795987", "ref": "5007959871"}],
                                  "amounts": []})),
    ("sapdata_match_check", (22, {"lines": [], "receipts": [], "amounts": []})),
]

NO_DATABASE = "There is no database yet."


class _PickedLine(BaseModel):
    po: str = Field(min_length=1, max_length=20)
    amount: str | None = Field(default=None, max_length=24)


class _UseLinesIn(_InvoiceIn):
    lines: list[_PickedLine] = Field(min_length=1, max_length=20)


_Money = Field(default=None, max_digits=14, decimal_places=2)


class _DraftIn(BaseModel):
    """The Inbox form before Add Invoice (only for looking)."""

    model_config = ConfigDict(extra="ignore")
    company: str | None = Field(default=None, max_length=8)
    amount: Decimal | None = _Money
    currency: str | None = Field(default=None, max_length=3)
    vendor_id: str | None = Field(default=None, max_length=20)
    vendor_name: str | None = Field(default=None, max_length=200)
    gst: Decimal | None = _Money
    qst: Decimal | None = _Money
    invoice_date: date | None = None
    po_numbers: list[str] = Field(default_factory=list, max_length=20)


class _MatchTarget(BaseModel):
    invoice_id: int | None = Field(default=None, ge=1, strict=True)
    draft: _DraftIn | None = None

    @model_validator(mode="after")
    def _one(self) -> _MatchTarget:
        if (self.invoice_id is None) == (self.draft is None):
            raise ValueError("give an invoice id or a draft")
        return self

    def as_draft(self) -> service.Draft | None:
        d = self.draft
        if d is None:
            return None
        return service.Draft(company=d.company, amount=d.amount, currency=d.currency,
                             vendor_id=d.vendor_id, vendor_name=d.vendor_name, gst=d.gst,
                             qst=d.qst, invoice_date=d.invoice_date,
                             po_numbers=tuple(p[:20] for p in d.po_numbers))


class _PickLine(BaseModel):
    po: str = Field(min_length=1, max_length=20)
    item: str = Field(default="", max_length=10)


class _PickReceipt(BaseModel):
    po: str = Field(min_length=1, max_length=20)
    ref: str = Field(min_length=1, max_length=40)


class _PicksIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lines: list[_PickLine] = Field(default_factory=list, max_length=50)
    receipts: list[_PickReceipt] = Field(default_factory=list, max_length=200)
    amounts: list[_PickedLine] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def _once_each(self) -> _PicksIn:
        pos = [a.po.strip() for a in self.amounts]
        if len(set(pos)) != len(pos):
            raise ValueError("an amount is given twice for one PO")
        return self

    def as_picks(self) -> service.Picks:
        return service.Picks(
            lines=tuple((ln.po, ln.item) for ln in self.lines),
            receipts=tuple((r.po, r.ref) for r in self.receipts),
            amounts={a.po.strip(): a.amount for a in self.amounts})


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

    # ---------- the Match panel (Decisions 48) ----------------------------------------------

    def _match_call(self, fn: Any, *, write: bool = False) -> dict[str, Any]:
        if self._store is None or (write and self._config is None):
            return error("no_database", NO_DATABASE)
        folder = self._exports_folder()
        if folder is None:
            return error("no_folder", "AP has no SAP Exports folder set. Check Settings.")
        try:
            return fn(folder)
        except (service.SapDataProblem, EditProblem) as exc:
            return error(exc.code, str(exc))
        except NotFoundError:
            return error("not_found", "There is no invoice with that id.")
        except StoreError as exc:
            return error("store_failed", str(exc))

    @_api()
    def sapdata_match_candidates(self, invoice_id: Any = None, draft: Any = None
                                 ) -> dict[str, Any]:
        """The Match panel of an invoice (``invoice_id``), or of the Inbox form before it is
        added (``draft``: company, amount, currency, vendor_id, po_numbers…): the POs on it and
        the vendor's other POs (lines, receipts), what is ticked now and the live check."""
        try:
            target = _MatchTarget(invoice_id=invoice_id, draft=draft)
        except ValidationError as exc:
            return _invalid(exc)
        return self._match_call(lambda folder: service.match_candidates(
            folder, self._store, self._today(), invoice_id=target.invoice_id,
            draft=target.as_draft()))

    @_api()
    def sapdata_match_check(self, invoice_id: Any = None, picks: Any = None, draft: Any = None
                            ) -> dict[str, Any]:
        """The live check for what is ticked (``picks``: lines [{po, item}], receipts
        [{po, ref}], amounts [{po, amount}]): whether the picked GR covers the invoice, in
        words, from the engine. Saves nothing."""
        try:
            target = _MatchTarget(invoice_id=invoice_id, draft=draft)
            chosen = _PicksIn.model_validate(picks if picks is not None else {})
        except ValidationError as exc:
            return _invalid(exc)
        return self._match_call(lambda folder: service.match_check(
            folder, self._store, self._today(), invoice_id=target.invoice_id,
            draft=target.as_draft(), picks=chosen.as_picks()))

    @_api()
    def sapdata_match_pick(self, invoice_id: Any = None, picks: Any = None) -> dict[str, Any]:
        """*Use This Match*: the picked POs become the invoice's lines; Ready to Record when the
        calculation says the GR covers it, else Pending with the reason. Answers the panel again
        plus ``result: {status, ready, words, others, recomputed}``."""
        try:
            data = _InvoiceIn(invoice_id=invoice_id)
            chosen = _PicksIn.model_validate(picks)
        except ValidationError as exc:
            return _invalid(exc)
        return self._match_call(lambda folder: service.match_pick(
            folder, self._store, self._today(), self._config.user_name, data.invoice_id,
            chosen.as_picks()), write=True)

    @_api()
    def sapdata_match_undo(self, invoice_id: Any = None) -> dict[str, Any]:
        """Undo the last Match pick: the lines, PR/PO, flags and status before it."""
        try:
            data = _InvoiceIn(invoice_id=invoice_id)
        except ValidationError as exc:
            return _invalid(exc)
        return self._match_call(lambda folder: service.match_undo(
            folder, self._store, self._today(), self._config.user_name, data.invoice_id),
            write=True)

    @_api()
    def sapdata_use_vendor(self, invoice_id: Any = None) -> dict[str, Any]:
        """*Use This Vendor*: the invoice has no vendor ID; a person accepts the PO's vendor and
        the Vendor ID is set to it (History names the person). Answers the panel again plus
        ``vendor``."""
        try:
            data = _InvoiceIn(invoice_id=invoice_id)
        except ValidationError as exc:
            return _invalid(exc)
        return self._match_call(lambda folder: service.use_vendor(
            folder, self._store, self._today(), self._config.user_name, data.invoice_id),
            write=True)

    @_api()
    def sapdata_undo_vendor(self, invoice_id: Any = None) -> dict[str, Any]:
        """Undo *Use This Vendor*: the Vendor ID goes back to blank."""
        try:
            data = _InvoiceIn(invoice_id=invoice_id)
        except ValidationError as exc:
            return _invalid(exc)
        return self._match_call(lambda folder: service.undo_vendor(
            folder, self._store, self._today(), self._config.user_name, data.invoice_id),
            write=True)
