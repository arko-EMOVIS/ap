"""Editing an invoice on its page (AP_Design.md §5.4): checking what a person typed, and Void.

Plain functions over a ``Store``. Nothing is written until everything typed has been checked,
so a bad value changes nothing. Every change goes through the store (history per field).
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from ap.io.store import Store
from ap.record import (
    TRACKER_COLUMNS,
    HistoryAction,
    Invoice,
    LineFields,
    Status,
)

VOID_REASON_MAX = 500
MAX_LINES = 50

# Shown, but changed elsewhere: where each is set (a short hint for the page).
READ_ONLY_HINTS: dict[str, str] = {
    "sap_doc": "Set on Record in SAP.",
    "recorder": "Set on Record in SAP.",
    "date_recorded": "Set on Record in SAP.",
    "sap_payment": "Set on Payments.",
    "paid_by": "Set on Payments.",
    "payment_date": "Set on Payments.",
    # Claude's reading, not confirmed: GR comes only from the calculation (hard rule 4).
    "gr": "Worked out by AP from the SAP exports.",
    "gr_variance": "Worked out by AP from the SAP exports.",
    "last_update": "Kept by AP.",
}
EDITABLE_ON_PAGE: tuple[str, ...] = tuple(f for f in TRACKER_COLUMNS if f not in READ_ONLY_HINTS)

_MONEY = ("tax", "gst", "qst", "amount")
_DATES = ("date_received", "invoice_date", "follow_up_date", "passthrough_month")
_TEXT_MAX = {
    "vendor_id": 20, "vendor_name": 200, "invoice_number": 100, "description": 500,
    "requestor": 100, "pr_po": 100, "reviewed_by": 100, "gl": 40, "cost_center": 60,
    "service_period": 60, "passthrough": 60, "project": 100, "notes": 4000,
}
_LABEL = dict(TRACKER_COLUMNS) | {
    "cost_center": "Cost Center / WBS", "invoice_number": "Invoice No."}
_NUMBER = re.compile(r"-?[0-9]+(\.[0-9]+)?")
_GROUPED = re.compile(r"[0-9]{1,3}(,[0-9]{3})+(\.[0-9]+)?")
_CURRENCY = re.compile(r"[A-Z]{3}")


class EditProblem(Exception):
    """Something typed that is refused; the message is a plain sentence for the page."""

    def __init__(self, message: str, code: str = "invalid_input") -> None:
        super().__init__(message)
        self.code = code


def label(field: str) -> str:
    return _LABEL.get(field, field.replace("_", " ").title())


def parse_money(text: Any, name: str = "amount") -> Decimal | None:
    """``"1,234.50"``, ``"$12"``, ``"(12.00)"`` or ``"-12"`` as an exact Decimal in whole cents;
    blank is None. Never a float."""
    if text is None:
        return None
    if isinstance(text, bool) or isinstance(text, float):
        raise EditProblem(f"The {name} must be typed as an amount like 1234.50.")
    if isinstance(text, Decimal):
        value = text
    else:
        raw = str(text).strip().replace("$", "").replace(" ", "")
        if not raw:
            return None
        negative = raw.startswith("(") and raw.endswith(")")
        if negative:
            raw = raw[1:-1]
            if raw.startswith("-"):
                raise EditProblem(f"The {name} cannot have both brackets and a minus sign.")
        sign = ""
        if raw.startswith("-"):
            sign, raw = "-", raw[1:]
        if "," in raw and not _GROUPED.fullmatch(raw):
            raise EditProblem(
                f"The {name} has commas in the wrong places. Write it like 1,234.50 or 1234.50.")
        raw = raw.replace(",", "")
        if not _NUMBER.fullmatch(sign + raw):
            raise EditProblem(f"The {name} must be an amount like 1234.50.")
        value = Decimal(sign + raw)
        if negative:
            value = -value
    try:
        if value != value.quantize(Decimal("0.01")):
            raise EditProblem(f"The {name} can have at most two decimal places.")
    except InvalidOperation:
        raise EditProblem(f"The {name} is too large to be an amount.") from None
    value = value.quantize(Decimal("0.01"))
    return value if value else Decimal("0.00")  # never -0.00


def parse_date(text: Any, name: str = "date") -> date | None:
    if text is None:
        return None
    raw = str(text).strip()
    if not raw:
        return None
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
        raise EditProblem(f"The {name} must be a date written like 2026-11-23.")
    try:
        return date.fromisoformat(raw)
    except ValueError:
        raise EditProblem(f"The {name} is not a real date.") from None


def _text(value: Any, field: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise EditProblem(f"The {label(field)} must be text.")
    out = value.strip()
    if not out:
        return None
    limit = _TEXT_MAX.get(field, 100)
    if len(out) > limit:
        raise EditProblem(f"The {label(field)} is longer than {limit} characters.")
    return out


def parse_changes(raw: Mapping[str, Any], company_codes: Sequence[str]) -> dict[str, Any]:
    """The typed values as the store wants them, or ``EditProblem`` for the first bad one.
    ``status`` and fields set elsewhere are refused by name."""
    if not isinstance(raw, Mapping) or not raw:
        raise EditProblem("There is nothing to change.")
    out: dict[str, Any] = {}
    for field, value in raw.items():
        if field == "status":
            raise EditProblem("Status is worked out by AP; it cannot be typed.", "refused")
        if field in READ_ONLY_HINTS:
            raise EditProblem(f"{label(field)} cannot be changed here. {READ_ONLY_HINTS[field]}",
                              "refused")
        if field not in EDITABLE_ON_PAGE:
            raise EditProblem("That field cannot be changed.", "refused")
        name = label(field)
        if field in _MONEY:
            out[field] = parse_money(value, name)
        elif field in _DATES:
            out[field] = parse_date(value, name)
        elif field == "company":
            code = _text(value, field)
            if code is not None and code not in company_codes:
                raise EditProblem(f"The company must be one of {', '.join(company_codes)}.")
            out[field] = code
        elif field == "currency":
            cur = _text(value, field)
            cur = cur.upper() if cur else None
            if cur is not None and not _CURRENCY.fullmatch(cur):
                raise EditProblem("The currency must be a three-letter code like USD or CAD.")
            out[field] = cur
        elif field == "follow_up_attempts":
            if value is None or (isinstance(value, str) and not value.strip()):
                out[field] = None
            else:
                raw_n = str(value).strip()
                if isinstance(value, bool) or not raw_n.isdigit() or len(raw_n) > 4:
                    raise EditProblem("The number of follow-up attempts must be a whole number.")
                out[field] = int(raw_n)
        else:
            out[field] = _text(value, field)
    return out


def update_fields(
    store: Store, invoice_id: int, raw: Mapping[str, Any], *, by: str, company_codes: Sequence[str],
    note: str | None = None,
) -> Invoice:
    """Check everything, then write it in one store call (one history entry per field that
    really changes). Bad input raises ``EditProblem`` before the store is touched."""
    changes = parse_changes(raw, company_codes)
    inv = store.get_invoice(invoice_id)  # NotFoundError before anything else
    if "amount" in changes and changes["amount"] != inv.amount:
        lines = [LineFields.model_validate(ln.model_dump(exclude={"id", "line_no"}))
                 for ln in inv.lines]
        if any(ln.amount is not None for ln in lines):
            try:
                check_split(lines, changes["amount"])
            except EditProblem as exc:
                raise EditProblem(
                    f"{exc} Fix the lines first (Edit Lines), then change the amount.") from None
    # Typing a field replaces whatever could not be read from that cell at import, so the
    # spreadsheet export does not write the old unreadable text back.
    headers = {TRACKER_COLUMNS[f] for f in changes if f in TRACKER_COLUMNS}
    if inv.unread_cells and headers & set(inv.unread_cells):
        changes["unread_cells"] = {k: v for k, v in inv.unread_cells.items() if k not in headers}
    return store.update_invoice(invoice_id, changes, by=by, note=note)


# -- lines -------------------------------------------------------------------------------------

_LINE_TEXT = {"po": 40, "pr": 40, "requestor": 100, "gl": 40, "cost_center": 60, "note": 500}


def parse_lines(raw: Any, invoice_amount: Decimal | None) -> list[LineFields]:
    """Lines as typed -> ``LineFields``. A split must add up exactly to the invoice amount
    (Decimal, credit memos and any currency alike), or every line amount must be blank (not
    split yet). Raises ``EditProblem``."""
    if not isinstance(raw, Sequence) or isinstance(raw, str | bytes):
        raise EditProblem("The lines must be a list.")
    if len(raw) > MAX_LINES:
        raise EditProblem(f"An invoice can have at most {MAX_LINES} lines.")
    lines: list[LineFields] = []
    for n, item in enumerate(raw, 1):
        if not isinstance(item, Mapping):
            raise EditProblem(f"Line {n} is not valid.")
        data: dict[str, Any] = {}
        for key, limit in _LINE_TEXT.items():
            value = item.get(key)
            if value is not None and not isinstance(value, str):
                raise EditProblem(f"Line {n}: {key} must be text.")
            value = (value or "").strip() or None
            if value is not None and len(value) > limit:
                raise EditProblem(f"Line {n}: {key} is longer than {limit} characters.")
            data[key] = value
        for flag in ("minor_pr", "no_po_needed"):
            value = item.get(flag, False)
            if not isinstance(value, bool):
                raise EditProblem(f"Line {n}: {flag} must be yes or no.")
            data[flag] = value
        data["amount"] = parse_money(item.get("amount"), f"amount of line {n}")
        if not (data["po"] or data["pr"] or data["requestor"] or data["no_po_needed"]
                or data["amount"] is not None):
            raise EditProblem(f"Line {n} is empty. Fill it in or remove it.")
        lines.append(LineFields(**data))
    check_split(lines, invoice_amount)
    return lines


def check_split(lines: Sequence[LineFields], invoice_amount: Decimal | None) -> None:
    """Refuse amounts that do not add up. All blank is fine; all filled must sum exactly."""
    amounts = [ln.amount for ln in lines]
    filled = [a for a in amounts if a is not None]
    if not filled:
        return
    if len(filled) != len(amounts):
        raise EditProblem("Either fill in the amount of every line or leave them all blank.")
    if invoice_amount is None:
        raise EditProblem("Set the invoice amount first, so the lines can be checked against it.")
    total = sum(filled, Decimal("0"))
    if total != invoice_amount:
        diff = invoice_amount - total
        raise EditProblem(
            f"The lines add up to {total:,.2f}, but the invoice is {invoice_amount:,.2f}. "
            f"{'Short' if diff > 0 else 'Over'} by {abs(diff):,.2f}.")


def update_lines(store: Store, invoice_id: int, raw: Any, *, by: str) -> Invoice:
    inv = store.get_invoice(invoice_id)
    lines = parse_lines(raw, inv.amount)
    return store.set_lines(invoice_id, lines, by=by)


# -- void ----------------------------------------------------------------------------------------

def void_invoice(
    store: Store, invoice_id: int, reason: Any, *, by: str, confirm_in_sap: bool = False
) -> Invoice:
    """Status Void with the reason as the history note. Recorded and Paid invoices are in SAP:
    they need ``confirm_in_sap`` (the extra sentence the person agreed to). Claude's reading."""
    if not isinstance(reason, str) or not reason.strip():
        raise EditProblem("Say why this invoice is being voided.")
    text = reason.strip()
    if len(text) > VOID_REASON_MAX:
        raise EditProblem(f"The reason is longer than {VOID_REASON_MAX} characters.")
    inv = store.get_invoice(invoice_id)
    if inv.status == Status.VOID:
        raise EditProblem("This invoice is already void.", "refused")
    if inv.status in (Status.RECORDED, Status.PAID) and confirm_in_sap is not True:
        raise EditProblem(
            f"This invoice is {inv.status.value} in SAP. Voiding it here does not change SAP. "
            "Confirm that you know this.", "needs_confirmation")
    return store.set_status(invoice_id, Status.VOID, by=by, note=text)


def status_before_void(store: Store, invoice_id: int) -> Status | None:
    """The status the invoice had just before its latest Void, from the history."""
    for h in reversed(store.history(invoice_id)):
        if h.action == HistoryAction.STATUS and h.new == Status.VOID.value and h.old:
            return Status(h.old)
    return None


UNDO_NOTE = ("Status put back after Void; flags and GR are worked out again at the next "
             "SAP Data load")


def restore_status(previous: Status) -> Status:
    """What Undo puts back: Ready to Record only comes from the calculation (hard rule 4), so
    a voided Ready invoice comes back Pending; Pending, Recorded and Paid as they were."""
    return Status.PENDING if previous == Status.READY else previous


def undo_void(store: Store, invoice_id: int, *, by: str) -> Invoice:
    inv = store.get_invoice(invoice_id)
    if inv.status != Status.VOID:
        raise EditProblem("This invoice is not void.", "refused")
    previous = status_before_void(store, invoice_id)
    if previous is None or previous == Status.VOID:
        raise EditProblem("AP cannot tell what status this invoice had before it was voided.",
                          "refused")
    return store.set_status(invoice_id, restore_status(previous), by=by, note=UNDO_NOTE)
