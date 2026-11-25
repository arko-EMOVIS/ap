"""The bridge for Payments (AP_Design.md §5.6):
matching SAP payment numbers to recorded invoices and Confirm Paid.

Owned by that screen's builder; see ``ap.app.bridge_base`` for how a method is written and
``ui/README.md`` (Adding a screen) for the files a screen owns. The work is in
``ap.app.payments_service``; each method here validates its input and calls it.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, ValidationError

from ap.app import payments_service as svc
from ap.app.bridge_base import ApiParts, _api, _invalid, _InvoiceIn, error
from ap.app.record_service import Refused

# Calls recorded for the browser preview by ``scripts/make_mock_data.py``: (method, args), each
# run on the demo world and written to ``ui/app/mock/recorded/payments.js``. The first call of a
# method also answers that method when the page passes other arguments.
RECORD: list[tuple[str, tuple]] = [
    ("payments_list", ()),
]

NO_DB = error("no_database", "There is no database yet.")
NO_CONFIG = error("no_config", "AP has no folders set up yet.")


class _PickIn(_InvoiceIn):
    folder: str = Field(min_length=1, max_length=200)


class _PayIn(BaseModel):
    invoice_ids: list[int] = Field(min_length=1, max_length=200)
    payment_date: str = Field(max_length=10)
    paid_by: str = Field(max_length=80)
    sap_payment: str = Field(max_length=40)
    accept_warning: bool = False


class PaymentsApi(ApiParts):
    """Payments (AP_Design.md §5.6). Every public method is decorated ``@_api()``."""

    def _pay_call(self, fn):
        if self._store is None:
            return NO_DB
        if self._config is None:
            return NO_CONFIG
        try:
            return fn(self._store, self._config)
        except Refused as exc:
            return error(exc.code, str(exc))

    def _payer(self) -> str:
        return self._config.user_name if self._config else "AP"

    @_api()
    def payments_list(self) -> dict[str, Any]:
        """Recorded invoices awaiting payment (oldest first, Pending Match / Matched, whether
        the vendor has a folder) and the ones paid recently."""
        return self._pay_call(lambda s, c: svc.payments_list(s, c, self._today(), self._payer()))

    @_api()
    def payments_folder(self, invoice_id: Any = None) -> dict[str, Any]:
        """The vendor folder question for one invoice: the state and the folders to pick from."""
        try:
            data = _InvoiceIn(invoice_id=invoice_id)
        except ValidationError as exc:
            return _invalid(exc)
        return self._pay_call(lambda s, c: svc.folder_info(s, c, data.invoice_id, self._today()))

    @_api()
    def payments_pick_folder(self, invoice_id: Any = None, folder: Any = None) -> dict[str, Any]:
        """Keep a person's pick of an existing vendor folder (never makes one)."""
        try:
            data = _PickIn(invoice_id=invoice_id, folder=folder)
        except ValidationError as exc:
            return _invalid(exc)

        def run(store, config):
            svc.pick_folder(store, config, data.invoice_id, data.folder, self._payer())
            return svc.folder_info(store, config, data.invoice_id, self._today())
        return self._pay_call(run)

    @_api()
    def payments_pay(self, invoice_ids: Any = None, payment_date: Any = None, paid_by: Any = None,
                     sap_payment: Any = None, accept_warning: Any = False) -> dict[str, Any]:
        """Confirm Paid on one or several invoices with the payment number a person typed."""
        try:
            data = _PayIn(invoice_ids=invoice_ids, payment_date=payment_date, paid_by=paid_by,
                          sap_payment=sap_payment, accept_warning=bool(accept_warning))
        except ValidationError as exc:
            return _invalid(exc)
        return self._pay_call(lambda s, c: svc.pay_many(
            s, c, data.invoice_ids, data.payment_date, data.paid_by, data.sap_payment,
            self._payer(), data.accept_warning, self._today()))

    @_api()
    def payments_undo(self, invoice_id: Any = None) -> dict[str, Any]:
        """Undo the last Confirm Paid of this invoice."""
        try:
            data = _InvoiceIn(invoice_id=invoice_id)
        except ValidationError as exc:
            return _invalid(exc)
        return self._pay_call(lambda s, c: svc.undo_paid(s, c, data.invoice_id, self._payer()))
