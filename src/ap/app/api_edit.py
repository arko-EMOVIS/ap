"""The bridge for the invoice page's editing (AP_Design.md §5.4):
editing an invoice's fields on its page (with history and Undo), its lines, and Void.

Owned by that screen's builder; see ``ap.app.bridge_base`` for how a method is written and
``ui/README.md`` (Adding a screen) for the files a screen owns.
"""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from ap.app import edit_service as svc
from ap.app import services
from ap.app.bridge_base import ApiParts, _api, _invalid, _InvoiceIn, error
from ap.io.store import NotFoundError, StoreError
from ap.rules import load_companies

# Calls recorded for the browser preview by ``scripts/make_mock_data.py``: (method, args), each
# run on the demo world and written to ``ui/app/mock/recorded/edit.js``. The first call of a
# method also answers that method when the page passes other arguments. Writing calls are not
# recorded: in the browser they answer "works in the AP window".
RECORD: list[tuple[str, tuple]] = [("edit_info", ())]

_NOT_FOUND = "There is no invoice with that id."


def _company_codes() -> list[str]:
    return [c.code for c in load_companies().company]


class EditApi(ApiParts):
    """The invoice page's editing and Void (AP_Design.md §5.4). Every public method is
    decorated ``@_api()``."""

    def _edit(self, invoice_id: Any, action) -> dict[str, Any]:
        """Run ``action(store, id, by)``, then answer with the invoice in full (as ``invoice``
        does) so the page redraws from one source. Plain-sentence errors."""
        try:
            data = _InvoiceIn(invoice_id=invoice_id)
        except ValidationError as exc:
            return _invalid(exc)
        if self._store is None or self._config is None:
            return error("no_database", "There is no database yet.")
        try:
            action(self._store, data.invoice_id, self._config.user_name)
            return services.invoice_detail(self._store, data.invoice_id, self._today())
        except svc.EditProblem as exc:
            return error(exc.code, str(exc))
        except NotFoundError:
            return error("not_found", _NOT_FOUND)
        except StoreError as exc:
            return error("store_failed", str(exc))

    @_api()
    def edit_info(self) -> dict[str, Any]:
        """What the page needs to draw its editing: which fields can be typed here, where the
        read-only ones are set, and the company codes."""
        labels = services.company_labels()
        codes = _company_codes()
        return {
            "editable": list(svc.EDITABLE_ON_PAGE),
            "read_only": dict(svc.READ_ONLY_HINTS),
            "companies": [{"code": c, "label": labels.get(c, c)} for c in codes],
        }

    @_api()
    def edit_invoice(self, invoice_id: Any = None, changes: Any = None) -> dict[str, Any]:
        """Change spreadsheet fields: ``changes`` maps field -> typed text (blank clears).
        All checked first; one history entry per field that really changes."""
        codes = _company_codes()
        return self._edit(invoice_id, lambda store, iid, by: svc.update_fields(
            store, iid, changes, by=by, company_codes=codes))

    @_api()
    def edit_lines(self, invoice_id: Any = None, lines: Any = None) -> dict[str, Any]:
        """Replace the invoice's lines (several POs or requestors). A split must add up exactly
        to the invoice amount, or every line amount is blank. Old lines are kept as superseded."""
        return self._edit(invoice_id, lambda store, iid, by: svc.update_lines(
            store, iid, lines, by=by))

    @_api()
    def void_invoice(
        self, invoice_id: Any = None, reason: Any = None, confirm_in_sap: Any = False
    ) -> dict[str, Any]:
        """Void with a reason. Recorded or Paid invoices also need ``confirm_in_sap: true``.
        The answer says which status Undo puts back."""
        if not isinstance(confirm_in_sap, bool):
            return error("invalid_input", "That confirm_in_sap is not valid.")
        res = self._edit(invoice_id, lambda store, iid, by: svc.void_invoice(
            store, iid, reason, by=by, confirm_in_sap=confirm_in_sap))
        if "error" not in res and self._store is not None:
            previous = svc.status_before_void(self._store, invoice_id)
            res["undo_status"] = svc.restore_status(previous).value if previous else None
        return res

    @_api()
    def undo_void(self, invoice_id: Any = None) -> dict[str, Any]:
        """Put back the status the invoice had before it was voided (a change in the history)."""
        return self._edit(invoice_id, lambda store, iid, by: svc.undo_void(store, iid, by=by))
