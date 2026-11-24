"""The bridge for Record in SAP (AP_Design.md §5.5):
the copy boxes for entering an invoice in SAP and Confirm Recorded.

Owned by that screen's builder; see ``ap.app.bridge_base`` for how a method is written and
``ui/README.md`` (Adding a screen) for the files a screen owns. The work is in
``ap.app.record_service``; each method here validates its input and calls it.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, ValidationError

from ap.app import record_service as svc
from ap.app.bridge_base import ApiParts, _api, _invalid, _InvoiceIn, error

# Calls recorded for the browser preview by ``scripts/make_mock_data.py``: (method, args), each
# run on the demo world and written to ``ui/app/mock/recorded/record.js``. The first call of a
# method also answers that method when the page passes other arguments.
RECORD: list[tuple[str, tuple]] = [
    ("record_list", ()),
    ("record_entry", (23,)),
    ("record_entry", (21,)),
    ("record_batch_pair", ("5500000758 RE 08/03/2026 Made Up Cloud Inv. 82737\n"
                           "5500000759 RE 08/03/2026 Nobody Inc Inv. 1",)),
]

NO_DB = error("no_database", "There is no database yet.")
NO_CONFIG = error("no_config", "AP has no folders set up yet.")


class _EditIn(_InvoiceIn):
    field: str = Field(min_length=1, max_length=40)
    value: str | None = Field(default=None, max_length=200)


class _PoIn(_InvoiceIn):
    line_no: int = Field(ge=1, le=200, strict=True)
    po: str = Field(max_length=40)
    amount: str = Field(max_length=40)


class _GlIn(_InvoiceIn):
    lines: list[dict[str, Any]] = Field(max_length=50)


class _ConfirmIn(_InvoiceIn):
    sap_doc: str = Field(max_length=40)
    recorder: str = Field(max_length=80)
    date_recorded: str = Field(max_length=10)
    accept_warning: bool = False


class _BatchIn(BaseModel):
    text: str = Field(max_length=200_000)


class _BatchConfirmIn(_BatchIn):
    recorder: str = Field(max_length=80)
    date_recorded: str = Field(max_length=10)


class RecordApi(ApiParts):
    """Record in SAP (AP_Design.md §5.5). Every public method is decorated ``@_api()``."""

    def _record_call(self, fn, *, files: bool = False):
        """Run ``fn(store)``; a refusal is the sentence shown, never an exception."""
        if self._store is None:
            return NO_DB
        if files and self._config is None:
            return NO_CONFIG
        try:
            return fn(self._store)
        except svc.Refused as exc:
            return error(exc.code, str(exc))

    def _user(self) -> str:
        return self._config.user_name if self._config else "AP"

    @_api()
    def record_list(self) -> dict[str, Any]:
        """The Ready to Record invoices, oldest first."""
        return self._record_call(lambda s: svc.ready_list(s, self._today(), self._user()))

    @_api()
    def record_entry(self, invoice_id: Any = None) -> dict[str, Any]:
        """Everything the Record Invoice page shows for one invoice: copy boxes, PO or GL
        lines, whether it can be recorded, the next Ready invoice."""
        try:
            data = _InvoiceIn(invoice_id=invoice_id)
        except ValidationError as exc:
            return _invalid(exc)
        return self._record_call(lambda s: svc.entry(
            s, self._config, data.invoice_id, self._today(), self._user()))

    @_api()
    def record_edit(self, invoice_id: Any = None, field: Any = None,
                    value: Any = None) -> dict[str, Any]:
        """Change one box's value (history; Undo is this call again with the old value)."""
        try:
            data = _EditIn(invoice_id=invoice_id, field=field, value=value)
        except ValidationError as exc:
            return _invalid(exc)

        def run(store):
            svc.edit_field(store, data.invoice_id, data.field, data.value, self._user())
            return svc.entry(store, self._config, data.invoice_id, self._today(), self._user())
        return self._record_call(run)

    @_api()
    def record_edit_po(self, invoice_id: Any = None, line_no: Any = None, po: Any = None,
                       amount: Any = None) -> dict[str, Any]:
        """Change a PO line's PO number and amount."""
        try:
            data = _PoIn(invoice_id=invoice_id, line_no=line_no, po=po, amount=amount)
        except ValidationError as exc:
            return _invalid(exc)

        def run(store):
            svc.edit_po_line(store, data.invoice_id, data.line_no, data.po, data.amount,
                             self._user())
            return svc.entry(store, self._config, data.invoice_id, self._today(), self._user())
        return self._record_call(run)

    @_api()
    def record_save_gl(self, invoice_id: Any = None, lines: Any = None) -> dict[str, Any]:
        """Keep the GL lines of a non-PO invoice."""
        try:
            data = _GlIn(invoice_id=invoice_id, lines=lines)
        except ValidationError as exc:
            return _invalid(exc)

        def run(store):
            svc.save_gl_lines(store, data.invoice_id, data.lines, self._user())
            return svc.entry(store, self._config, data.invoice_id, self._today(), self._user())
        return self._record_call(run)

    @_api()
    def record_confirm(self, invoice_id: Any = None, sap_doc: Any = None, recorder: Any = None,
                       date_recorded: Any = None, accept_warning: Any = False) -> dict[str, Any]:
        """Confirm Recorded with the SAP number a person typed: keep the original, stamp, move to
        Awaiting Payment, save the record. Returns what was done, or the sentence why not."""
        try:
            data = _ConfirmIn(invoice_id=invoice_id, sap_doc=sap_doc, recorder=recorder,
                              date_recorded=date_recorded, accept_warning=bool(accept_warning))
        except ValidationError as exc:
            return _invalid(exc)
        return self._record_call(lambda s: svc.confirm_recorded(
            s, self._config, data.invoice_id, data.sap_doc, data.recorder, data.date_recorded,
            self._user(), data.accept_warning), files=True)

    @_api()
    def record_undo(self, invoice_id: Any = None) -> dict[str, Any]:
        """Undo the last Confirm Recorded of this invoice."""
        try:
            data = _InvoiceIn(invoice_id=invoice_id)
        except ValidationError as exc:
            return _invalid(exc)
        return self._record_call(lambda s: svc.undo_recorded(
            s, self._config, data.invoice_id, self._user()), files=True)

    @_api()
    def record_batch_pair(self, text: Any = None) -> dict[str, Any]:
        """Pair SAP's pasted list with Ready invoices (nothing is changed)."""
        try:
            data = _BatchIn(text=text if text is not None else "")
        except ValidationError as exc:
            return _invalid(exc)
        return self._record_call(lambda s: svc.pair_batch(s, data.text))

    @_api()
    def record_batch_confirm(self, text: Any = None, recorder: Any = None,
                             date_recorded: Any = None) -> dict[str, Any]:
        """Confirm All: record every pair the list gives, one by one."""
        try:
            data = _BatchConfirmIn(text=text if text is not None else "", recorder=recorder,
                                   date_recorded=date_recorded)
        except ValidationError as exc:
            return _invalid(exc)
        return self._record_call(lambda s: svc.confirm_batch(
            s, self._config, data.text, data.recorder, data.date_recorded, self._user()),
            files=True)
