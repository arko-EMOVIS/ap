"""What the Invoices screen and the invoice page need from the record (AP_Design.md §5.3, §5.4).

Plain functions over a ``Store`` and a ``Config``: they return JSON-safe dicts (money as exact
text, dates as ISO text) and read PDFs but never change a file (P2 is read-only for files).
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from ap.config import DEFAULT_CONFIG, Config, OutsideSandboxError, app_data_dir, load_config
from ap.io.store import Store
from ap.io.store_sqlite import SQLiteStore
from ap.record import (
    FLAG_LABELS,
    TRACKER_COLUMNS,
    Document,
    HistoryEntry,
    Invoice,
)

log = logging.getLogger(__name__)

NOTES_MAX = 4000

# the columns hidden by default in the register (§5.3)
_ROW_EXTRA = (
    "gl", "cost_center", "service_period", "passthrough", "project", "recorder",
    "date_recorded", "paid_by", "payment_date", "sap_payment", "follow_up_attempts",
)


def _text(value: Any) -> Any:
    """A value as the page gets it: exact text for money, ISO for dates, None stays None."""
    if value is None:
        return None
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, datetime | date):
        return value.isoformat()
    return value


def doc_id(document: Document) -> str:
    return f"doc-{document.id}"


def parse_doc_id(value: str) -> int | None:
    if value.startswith("doc-") and value[4:].isdigit():
        return int(value[4:])
    return None


def company_labels() -> dict[str, str]:
    try:
        from ap.rules import load_companies

        return {c.code: c.tracker_label for c in load_companies().company}
    except Exception:  # the register still works with bare codes
        log.exception("could not read the company rules")
        return {}


def _flags(invoice: Invoice) -> list[dict[str, Any]]:
    return [
        {"code": f.code.value, "label": FLAG_LABELS[f.code], "note": f.note, "manual": f.manual}
        for f in invoice.flags
    ]


def invoice_row(invoice: Invoice, today: date, labels: dict[str, str]) -> dict[str, Any]:
    age = (today - invoice.date_received).days if invoice.date_received else None
    row: dict[str, Any] = {
        "id": invoice.id,
        "invoice_number": invoice.invoice_number,
        "vendor_name": invoice.vendor_name,
        "vendor_id": invoice.vendor_id,
        "company": invoice.company,
        "company_label": labels.get(invoice.company or "", invoice.company),
        "invoice_date": _text(invoice.invoice_date),
        "date_received": _text(invoice.date_received),
        "age_days": age,
        "amount": _text(invoice.amount),
        "currency": invoice.currency,
        "pr_po": invoice.pr_po,
        "description": invoice.description,
        "status": invoice.status.value,
        "flags": _flags(invoice),
        "requestor": invoice.requestor,
        "sap_doc": invoice.sap_doc,
        "has_pdf": bool(invoice.documents),
    }
    for name in _ROW_EXTRA:
        row[name] = _text(getattr(invoice, name))
    return row


def database_state(store: Store | None, notice: str | None = None) -> dict[str, Any]:
    if store is None:
        state: dict[str, Any] = {
            "present": False, "invoices": 0, "file": None, "last_import": None,
            "message": "There is no database yet. Run the tracker import (see docs/STATUS.md).",
        }
    else:
        counts = store.count_by_status()
        imports = store.imports()
        path = getattr(store, "path", None)
        state = {
            "present": True,
            "invoices": sum(counts.values()),
            "file": Path(path).name if path else None,
            "last_import": imports[-1].at.date().isoformat() if imports else None,
            "message": None,
        }
    if notice:
        state["notice"] = notice
    return state


def invoices(store: Store | None, today: date, notice: str | None = None) -> dict[str, Any]:
    state = database_state(store, notice)
    if store is None:
        return {"invoices": [], "counts": {}, "database": state}
    labels = company_labels()
    rows = [invoice_row(i, today, labels) for i in store.iter_invoices()]
    counts = {s.value: n for s, n in store.count_by_status().items()}
    return {"invoices": rows, "counts": counts, "database": state}


def history_row(entry: HistoryEntry) -> dict[str, Any]:
    field = entry.field
    return {
        "id": entry.id,
        "at": entry.at.isoformat(),
        "by": entry.by,
        "action": entry.action.value,
        "field": field,
        "field_label": (TRACKER_COLUMNS.get(field, field.replace("_", " ").title())
                        if field else None),
        "old": entry.old,
        "new": entry.new,
        "note": entry.note,
    }


def invoice_detail(
    store: Store, invoice_id: int, today: date, labels: dict[str, str] | None = None
) -> dict[str, Any]:
    inv = store.get_invoice(invoice_id)
    labels = company_labels() if labels is None else labels
    data = invoice_row(inv, today, labels)
    for name in TRACKER_COLUMNS:
        data.setdefault(name, _text(getattr(inv, name)))
    data["unread_cells"] = dict(inv.unread_cells)
    data["lines"] = [
        {
            "id": ln.id, "line_no": ln.line_no, "po": ln.po, "pr": ln.pr, "minor_pr": ln.minor_pr,
            "no_po_needed": ln.no_po_needed, "amount": _text(ln.amount), "requestor": ln.requestor,
            "gl": ln.gl, "cost_center": ln.cost_center, "note": ln.note,
        }
        for ln in inv.lines
    ]
    data["documents"] = [
        {
            "doc_id": doc_id(d), "name": d.path.rsplit("/", 1)[-1],
            "folder": d.path.rsplit("/", 1)[0] if "/" in d.path else "",
            "role": d.role, "size": d.size, "added_at": d.added_at.isoformat(),
            "added_by": d.added_by,
        }
        for d in inv.documents
    ]
    data["source_row"] = inv.source_row
    data["created_at"] = inv.created_at.isoformat()
    data["updated_at"] = inv.updated_at.isoformat()
    return {"invoice": data, "history": [history_row(h) for h in store.history(invoice_id)]}


class DocumentProblem(Exception):
    """A document that cannot be read now; the message is the sentence shown."""


def find_document(store: Store, doc_number: int) -> Document | None:
    for inv in store.iter_invoices():
        for d in inv.documents:
            if d.id == doc_number:
                return d
    return None


def document_path(config: Config, store: Store, doc_number: int) -> Path:
    doc = find_document(store, doc_number)
    if doc is None:
        raise DocumentProblem("There is no document with that id.")
    outside = DocumentProblem("That file is outside the AP folders, so AP will not open it.")
    parts = doc.path.replace("\\", "/").split("/")
    if parts[0] == "" or ":" in parts[0] or ".." in parts:  # absolute, drive or parent path
        raise outside
    try:
        return config.guard(config.sandbox_root.joinpath(*parts))
    except OutsideSandboxError:
        raise outside from None


def read_pdf(path: Path) -> bytes:
    """The file's bytes, read only. A missing, locked or cloud-only file is a sentence."""
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        raise DocumentProblem(f"The PDF is not there any more: {path.name}.") from None
    except PermissionError:
        raise DocumentProblem(
            f"{path.name} is locked or still downloading from OneDrive. Try again in a moment."
        ) from None
    except OSError:
        raise DocumentProblem(f"{path.name} could not be read. Try again in a moment.") from None
    if not data:
        raise DocumentProblem(
            f"{path.name} is empty, which usually means OneDrive has not downloaded it yet. "
            "Try again in a moment."
        )
    return data


def open_in_default_app(path: Path, startfile: Callable[[str], None] | None) -> None:
    opener = startfile or getattr(os, "startfile", None)
    if opener is None:
        raise DocumentProblem("Open in Acrobat works on Windows only.")
    if not path.is_file():
        raise DocumentProblem(f"The PDF is not there any more: {path.name}.")
    try:
        opener(str(path))
    except OSError:
        raise DocumentProblem(f"Windows could not open {path.name}.") from None


# ---------- start-up (window.py) ----------

def config_candidates() -> list[Path]:
    return [app_data_dir() / "local.toml", DEFAULT_CONFIG]


def find_config() -> Config | None:
    """The machine's settings: %LOCALAPPDATA%\\AP\\local.toml first, then the repo's. None
    means the app runs without data."""
    for path in config_candidates():
        if path.is_file():
            try:
                return load_config(path)
            except Exception:
                log.exception("could not read %s", path)
                return None
    return None


def open_store(config: Config | None) -> tuple[SQLiteStore | None, str | None]:
    """Open the database if its file exists (the window never creates one). Returns the store
    and a sentence when something went wrong."""
    if config is None:
        return None, None
    try:
        path = config.database_path
    except Exception as exc:
        log.exception("database path refused")
        return None, f"The database location is not allowed: {exc}"
    if not path.is_file():
        return None, None
    try:
        return SQLiteStore.open(path), None
    except Exception as exc:
        log.exception("could not open the database")
        return None, f"The database could not be opened: {exc}"


def daily_backup(config: Config | None, store: SQLiteStore | None, today: date) -> str | None:
    """Today's backup; a failure is logged and returned as a sentence, never raised."""
    if config is None or store is None:
        return None
    try:
        store.daily_backup(config.backups_dir, today)
    except Exception as exc:
        log.exception("daily backup failed")
        return f"Today's backup was not made: {exc}"
    return None
