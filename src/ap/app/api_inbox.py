"""The bridge for Inbox (AP_Design.md §5.2):
the PDFs waiting in each company's AP Inbox folder, the intake form and Add Invoice.

The logic is in ``ap.app.inbox_service``; each method here validates, calls it and turns an
``InboxError`` into the page's error shape. See ``ap.app.bridge_base`` and ``ui/README.md``.
"""

from __future__ import annotations

import base64
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from ap.app import inbox_service as svc
from ap.app import services
from ap.app.bridge_base import ApiParts, _api, _invalid, error

# Calls recorded for the browser preview by ``scripts/make_mock_data.py``: (method, args), each
# run on the demo world and written to ``ui/app/mock/recorded/inbox.js``. The first call of a
# method also answers that method when the page passes other arguments.
RECORD: list[tuple[str, tuple]] = [
    ("inbox_files", ()),
    ("inbox_pdf", (svc.file_id("1391", "Invoice_88123.pdf"),)),
    ("inbox_suggest", (svc.file_id("1391", "Invoice_88123.pdf"),)),
    # the first answer also serves any other form in the browser preview: an empty form
    ("inbox_check", ({"company": "1391", "currency": "USD"},)),
    ("inbox_check", ({"company": "1391", "vendor_name": "Made Up Cloud", "vendor_id": "100101",
                      "invoice_number": "88123", "invoice_date": "2026-12-24", "currency": "USD",
                      "amount": "2140.00", "po_numbers": ["4510023311"]},)),
    ("inbox_lookup_vendors", ("",)),
    ("inbox_lookup_people", ("",)),
]


class _FileIn(BaseModel):
    file_id: str = Field(min_length=3, max_length=400, pattern=r"^[A-Za-z0-9_.-]+$")


class _TokenIn(BaseModel):
    token: str = Field(min_length=16, max_length=16, pattern=r"^[0-9a-f]{16}$")


class _QueryIn(BaseModel):
    query: str = Field(default="", max_length=100)


class _ReasonIn(_FileIn):
    reason: str = Field(min_length=1, max_length=200)


class InboxApi(ApiParts):
    """Inbox (AP_Design.md §5.2). Every public method is decorated ``@_api()``."""

    def _inbox_ready(self):
        if self._config is None:
            return error("no_config", "AP has no folders set up yet.")
        return None

    @_api()
    def inbox_files(self) -> dict[str, Any]:
        """Every PDF waiting: ``{files: [{id, name, company, size, added, busy}], companies}``.
        The ids are stable; ``Not Invoices`` is not listed."""
        if (e := self._inbox_ready()):
            return e
        files = svc.list_inbox(self._config)
        return {"files": files, "companies": svc.company_codes(),
                "labels": services.company_labels(), "today": self._today().isoformat(),
                "needs_look": svc.needs_a_look(self._config, self._store)}

    @_api(locked=False)
    def inbox_pdf(self, file_id: Any = None) -> dict[str, Any]:
        """A waiting PDF as base64, like ``pdf()``. Only a regular ``.pdf`` in an inbox."""
        try:
            data = _FileIn(file_id=file_id)
        except ValidationError as exc:
            return _invalid(exc)
        if (e := self._inbox_ready()):
            return e
        try:
            path = svc.resolve_file(self._config, data.file_id)
            raw = svc.read_file(path)
        except svc.InboxError as exc:
            return error(exc.code, str(exc))
        return {"name": path.name, "data_base64": base64.b64encode(raw).decode("ascii")}

    @_api()
    def inbox_open(self, file_id: Any = None) -> dict[str, Any]:
        """Open a waiting PDF in the default PDF app."""
        try:
            data = _FileIn(file_id=file_id)
        except ValidationError as exc:
            return _invalid(exc)
        if (e := self._inbox_ready()):
            return e
        try:
            path = svc.resolve_file(self._config, data.file_id)
            services.open_in_default_app(path, getattr(self, "_startfile", None))
        except (svc.InboxError, services.DocumentProblem) as exc:
            return error(getattr(exc, "code", "refused"), str(exc))
        return {"ok": True, "name": path.name}

    @_api()
    def inbox_suggest(self, file_id: Any = None) -> dict[str, Any]:
        """What the PDF's text suggests (vendor, invoice no., date, amount, PO numbers), each
        with where it came from. Suggestions only: the page marks them until accepted."""
        try:
            data = _FileIn(file_id=file_id)
        except ValidationError as exc:
            return _invalid(exc)
        if (e := self._inbox_ready()):
            return e
        try:
            return svc.suggest(self._config, self._store, data.file_id)
        except svc.InboxError as exc:
            return error(exc.code, str(exc))

    @_api()
    def inbox_lookup_vendors(self, query: Any = "") -> dict[str, Any]:
        """Vendors for the combobox: ``{vendors: [{id, name, invoices, source}]}``."""
        try:
            data = _QueryIn(query=query)
        except ValidationError as exc:
            return _invalid(exc)
        return {"vendors": svc.lookup_vendors(self._store, data.query)}

    @_api()
    def inbox_lookup_people(self, query: Any = "") -> dict[str, Any]:
        """Requestors for the combobox: ``{people: [{name}]}``."""
        try:
            data = _QueryIn(query=query)
        except ValidationError as exc:
            return _invalid(exc)
        return {"people": svc.lookup_people(self._store, data.query)}

    @_api()
    def inbox_parse(self, kind: Any = None, text: Any = None) -> dict[str, Any]:
        """Clean text selected in the viewer: kind is ``date``, ``amount``, ``invoice_no`` or
        ``po``. ``{value}`` (ISO date, exact amount text, the number) or an error sentence."""
        if kind not in ("date", "amount", "invoice_no", "po") or not isinstance(text, str):
            return error("invalid_input", "That selection cannot be used.")
        text = text.strip()[:200]
        if kind == "date":
            d = svc.parse_date(text)
            return {"value": d.isoformat()} if d else error(
                "not_a_date", f"“{text}” does not read as a date.")
        if kind == "amount":
            a = svc.parse_money(text)
            return {"value": format(a, "f")} if a is not None else error(
                "not_an_amount", f"“{text}” does not read as an amount.")
        if kind == "po":
            import re

            found = re.findall(r"(?<!\d)(?:45|20)\d{8}(?!\d)", text)
            return {"value": found[0]} if found else error(
                "not_a_po", f"“{text}” has no PO (45…) or PR (20…) number.")
        cleaned = " ".join(text.split())
        return {"value": cleaned} if cleaned else error("invalid_input", "Select the number first.")

    @_api()
    def inbox_check(self, form: Any = None) -> dict[str, Any]:
        """Warnings for the form as filled so far; never blocks. ``{warnings: [{code, severity,
        text}], problems: {field: sentence}, vendor_not_set_up}``."""
        try:
            data = svc.FormIn.model_validate(form or {})
        except ValidationError as exc:
            return _invalid(exc)
        return svc.form_result(self._store, self._today(), data)

    @_api()
    def inbox_add(self, file_id: Any = None, form: Any = None) -> dict[str, Any]:
        """Add Invoice: name the PDF, move it to the company's ``1 To Record``, add the invoice
        as Pending. ``{token, invoice_id, label, file_name, warnings, message}``."""
        try:
            fid = _FileIn(file_id=file_id)
            data = svc.FormIn.model_validate(form or {})
        except ValidationError as exc:
            return _invalid(exc)
        if self._store is None:
            return error("no_database", "There is no database yet.")
        if (e := self._inbox_ready()):
            return e
        try:
            return svc.add_invoice(self._config, self._store, self._today(), fid.file_id, data)
        except svc.InboxError as exc:
            return error(exc.code, str(exc))

    @_api()
    def inbox_undo_add(self, token: Any = None) -> dict[str, Any]:
        """Undo an Add Invoice: the PDF goes back, the invoice becomes Void (nothing deleted)."""
        try:
            data = _TokenIn(token=token)
        except ValidationError as exc:
            return _invalid(exc)
        if self._store is None:
            return error("no_database", "There is no database yet.")
        if (e := self._inbox_ready()):
            return e
        try:
            return svc.undo_add(self._config, self._store, data.token)
        except svc.InboxError as exc:
            return error(exc.code, str(exc))

    @_api()
    def inbox_not_invoice(self, file_id: Any = None, reason: Any = None) -> dict[str, Any]:
        """Not an Invoice: the PDF moves to ``AP Inbox/Not Invoices``. ``{token, message}``."""
        try:
            data = _ReasonIn(file_id=file_id, reason=reason)
        except ValidationError as exc:
            return _invalid(exc)
        if self._store is None:
            return error("no_database", "There is no database yet.")
        if (e := self._inbox_ready()):
            return e
        try:
            return svc.not_invoice(self._config, self._store, data.file_id, data.reason)
        except svc.InboxError as exc:
            return error(exc.code, str(exc))

    @_api()
    def inbox_undo_not_invoice(self, token: Any = None) -> dict[str, Any]:
        try:
            data = _TokenIn(token=token)
        except ValidationError as exc:
            return _invalid(exc)
        if self._store is None:
            return error("no_database", "There is no database yet.")
        if (e := self._inbox_ready()):
            return e
        try:
            return svc.undo_not_invoice(self._config, self._store, data.token)
        except svc.InboxError as exc:
            return error(exc.code, str(exc))
