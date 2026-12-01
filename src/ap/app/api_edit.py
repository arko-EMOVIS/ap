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
from ap.app import status_service as status_svc
from ap.app.bridge_base import ApiParts, _api, _invalid, _InvoiceIn, error
from ap.io.store import NotFoundError, StoreError
from ap.record import Status
from ap.rules import load_companies

# Calls recorded for the browser preview by ``scripts/make_mock_data.py``: (method, args), each
# run on the demo world and written to ``ui/app/mock/recorded/edit.js``. The first call of a
# method also answers that method when the page passes other arguments. Writing calls are not
# recorded: in the browser they answer "works in the AP window".
RECORD: list[tuple[str, tuple]] = [("edit_info", ())]

_NOT_FOUND = "There is no invoice with that id."

# The fields the GR answer (Ready to Record) rests on: a change on the invoice page sends a Ready
# invoice back to Pending (``sapdata_service.after_edit``), as a change on Record in SAP does.
GR_DEPENDS_ON = ("amount", "tax", "gst", "qst", "currency", "company", "vendor_id", "pr_po")
_GR_LABELS = {"amount": "Amount", "tax": "Tax", "gst": "GST", "qst": "QST",
              "currency": "Currency", "company": "Company", "vendor_id": "Vendor ID",
              "pr_po": "PR/PO", "lines": "PO lines"}


def gr_note(fields: list[str]) -> str:
    """History's note when such a change sends an invoice back to Pending."""
    names = ", ".join(_GR_LABELS[f] for f in fields)
    return f"{names} changed; load today's exports or Match again to work out GR."


def _po_lines(inv) -> list[tuple[str, object]]:
    """The (PO, amount) pairs the GR answer rests on, as Record in SAP compares them."""
    return [(ln.po, ln.amount) for ln in inv.lines if ln.po]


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

        def act(store, iid, by):
            from ap.app import sapdata_service

            # One transaction: the fields, the Vendor Not Set Up flag and the status move
            # together, or not at all.
            with store.transaction():
                before = store.get_invoice(iid)
                inv = svc.update_fields(store, iid, changes, by=by, company_codes=codes)
                if (inv.vendor_id or "") != (before.vendor_id or ""):
                    sapdata_service.vendor_changed(store, iid)  # Vendor Not Set Up at once
                changed = [f for f in GR_DEPENDS_ON
                           if getattr(inv, f) != getattr(before, f)]
                if changed and before.status == Status.READY:
                    # What the GR answer rests on changed: a Ready to Record invoice goes back
                    # to Pending until the next load or Match works it out again. (A Pending
                    # one is left as it is: the next load works its flags out.)
                    sapdata_service.after_edit(store, iid, by, note=gr_note(changed))
            return inv

        return self._edit(invoice_id, act)

    @_api()
    def edit_lines(self, invoice_id: Any = None, lines: Any = None) -> dict[str, Any]:
        """Replace the invoice's lines (several POs or requestors). A split must add up exactly
        to the invoice amount, or every line amount is blank. Old lines are kept as superseded."""
        def act(store, iid, by):
            from ap.app import sapdata_service

            with store.transaction():
                before = store.get_invoice(iid)
                inv = svc.update_lines(store, iid, lines, by=by)
                if before.status == Status.READY and _po_lines(inv) != _po_lines(before):
                    # The PO lines the GR answer rests on changed: back to Pending.
                    sapdata_service.after_edit(store, iid, by, note=gr_note(["lines"]))
            return inv

        return self._edit(invoice_id, act)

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

    # -- statuses set by hand (Decisions 48) -------------------------------------------------

    def _by_hand(self, invoice_id: Any, action) -> dict[str, Any]:
        """Run ``action(store, config, id, by)`` and answer with the invoice in full plus what
        was done (``status``, ``moved_to``)."""
        try:
            data = _InvoiceIn(invoice_id=invoice_id)
        except ValidationError as exc:
            return _invalid(exc)
        if self._store is None or self._config is None:
            return error("no_database", "There is no database yet.")
        try:
            done = action(self._store, self._config, data.invoice_id, self._config.user_name)
            detail = services.invoice_detail(self._store, data.invoice_id, self._today())
        except status_svc.Refused as exc:
            return error(exc.code, str(exc))
        except NotFoundError:
            return error("not_found", _NOT_FOUND)
        except StoreError as exc:
            return error("store_failed", str(exc))
        return {**detail, "done": done}

    @_api()
    def set_status_by_hand(
        self, invoice_id: Any = None, status: Any = None, note: Any = None, move_pdf: Any = True
    ) -> dict[str, Any]:
        """Put the invoice in ``status`` (Pending, Ready to Record, Recorded, Paid, Void) as a
        person's choice: the history says "Set by hand" (and the note). With ``move_pdf`` the
        PDF moves to that status's folder, safely and undoably. Answers the invoice in full
        plus ``done: {status, moved_to}``."""
        today = self._today()
        return self._by_hand(invoice_id, lambda store, config, iid, by:
                             status_svc.set_status_by_hand(store, config, iid, status, note,
                                                           move_pdf, by, today))

    @_api()
    def undo_status_by_hand(self, invoice_id: Any = None) -> dict[str, Any]:
        """Put back the status (and the PDF) the last status set by hand changed."""
        return self._by_hand(invoice_id, lambda store, config, iid, by:
                             status_svc.undo_status_by_hand(store, config, iid, by))
