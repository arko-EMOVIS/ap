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
from ap.io.store import NotFoundError, Store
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


def doc_id(invoice_id: int, document: Document) -> str:
    return f"doc-{invoice_id}-{document.id}"


def parse_doc_id(value: str) -> tuple[int, int] | None:
    """``doc-<invoice>-<document>`` -> (invoice id, document id)."""
    parts = value.split("-")
    if len(parts) == 3 and parts[0] == "doc" and parts[1].isdigit() and parts[2].isdigit():
        return int(parts[1]), int(parts[2])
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
            "doc_id": doc_id(inv.id, d), "name": d.path.rsplit("/", 1)[-1],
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

    def __init__(self, message: str, code: str = "unreadable") -> None:
        super().__init__(message)
        self.code = code


PDF_MAX_BYTES = 50 * 1024 * 1024
_OUTSIDE = "That file is outside the AP folders, so AP will not open it."


def _norm(path: Path) -> Path:
    return Path(os.path.normcase(path))


def document_path(config: Config, store: Store, invoice_id: int, doc_number: int) -> Path:
    """The document's real file: a regular ``.pdf`` that, once links are followed, is still
    inside the sandbox root. Raises ``DocumentProblem``."""
    try:
        inv = store.get_invoice(invoice_id)
    except NotFoundError:
        raise DocumentProblem("There is no document with that id.", "not_found") from None
    doc = next((d for d in inv.documents if d.id == doc_number), None)
    if doc is None:
        raise DocumentProblem("There is no document with that id.", "not_found")
    parts = doc.path.replace("\\", "/").split("/")
    if parts[0] == "" or ":" in parts[0] or ".." in parts:  # absolute, drive or parent path
        raise DocumentProblem(_OUTSIDE, "refused")
    if Path(parts[-1]).suffix.casefold() != ".pdf":
        raise DocumentProblem("AP only opens PDF files.", "refused")
    try:
        full = config.guard(config.sandbox_root.joinpath(*parts))
    except OutsideSandboxError:
        raise DocumentProblem(_OUTSIDE, "refused") from None
    try:
        real = full.resolve(strict=True)
        root = config.sandbox_root.resolve(strict=True)
    except OSError:
        raise DocumentProblem(f"The PDF is not there any more: {full.name}.") from None
    if not _norm(real).is_relative_to(_norm(root)):  # a link leading out
        raise DocumentProblem(_OUTSIDE, "refused")
    if real.suffix.casefold() != ".pdf" or not real.is_file():
        raise DocumentProblem("AP only opens PDF files.", "refused")
    return real


def read_pdf(path: Path) -> bytes:
    """The file's bytes, read only. A missing, locked, cloud-only, huge or non-PDF file is a
    sentence."""
    try:
        with path.open("rb") as fh:
            data = fh.read(PDF_MAX_BYTES + 1)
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
    if len(data) > PDF_MAX_BYTES:
        raise DocumentProblem(f"{path.name} is larger than 50 MB, so AP will not show it here. "
                              "Open it in Acrobat instead.", "refused")
    if b"%PDF" not in data[:1024]:  # a few junk bytes before it are allowed, as Acrobat does
        raise DocumentProblem(f"{path.name} does not look like a PDF.", "refused")
    return data


def open_in_default_app(path: Path, startfile: Callable[[str], None] | None) -> None:
    opener = startfile or getattr(os, "startfile", None)
    if opener is None:
        raise DocumentProblem("Open in Acrobat works on Windows only.", "not_available")
    try:
        opener(str(path))
    except OSError:
        raise DocumentProblem(f"Windows could not open {path.name}.", "not_available") from None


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
