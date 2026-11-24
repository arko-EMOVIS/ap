"""The store: the one way the code reaches the record (AP_Plan.md §9.1).

``Store`` is the interface; ``ap.io.store_sqlite.SQLiteStore`` is the implementation used now,
and a SQL Server one can follow (§9.4) without changing the callers.

Rules every implementation keeps:

- **Nothing is deleted.** There is no delete method, and the database refuses DELETE on every
  table. A voided invoice gets status Void; replaced lines, cleared flags and replaced
  documents are kept, marked with when and by whom.
- **Every change to an invoice writes history** (who, when, field, old, new) in the same
  transaction as the change.
- **Status is set by code** (``set_status``), never through ``update_invoice``.
- Money is stored exactly (as text, read back as ``Decimal``); dates as ISO dates.
- ``by`` is always a person's name (or ``"AP"`` for the program itself) and never blank.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from contextlib import AbstractContextManager
from datetime import date
from pathlib import Path
from typing import Any, Protocol

from ap.record import (
    AppRecord,
    DocumentFields,
    FlagFields,
    HistoryEntry,
    ImportRecord,
    Invoice,
    LineFields,
    NewImport,
    NewInvoice,
    Status,
)

PROGRAM = "AP"  # ``by`` for changes the program makes itself


class StoreError(Exception):
    """A change the store refuses (the message is a plain sentence)."""


class NotFoundError(StoreError):
    """No invoice (or import) with that id."""


class SchemaTooNewError(StoreError):
    """The database was made by a newer AP than this one."""


class BackupExistsError(StoreError):
    """A backup file of that name is already there; it is never overwritten."""


class Store(Protocol):
    """What every store offers. All methods raise ``StoreError`` for a refused change."""

    def schema_version(self) -> int: ...

    def transaction(self) -> AbstractContextManager[None]:
        """Group several changes: all are kept, or none (an error rolls everything back)."""
        ...

    # -- invoices --------------------------------------------------------------------------
    def add_invoice(self, new: NewInvoice, *, by: str, note: str | None = None) -> Invoice: ...

    def get_invoice(self, invoice_id: int) -> Invoice:
        """Raises ``NotFoundError``."""
        ...

    def list_invoices(self, *, statuses: Sequence[Status] | None = None) -> list[Invoice]:
        """Every invoice (Void included unless ``statuses`` leaves it out), by id."""
        ...

    def iter_invoices(self) -> Iterator[Invoice]: ...

    def count_by_status(self) -> dict[Status, int]: ...

    def update_invoice(
        self, invoice_id: int, changes: Mapping[str, Any], *, by: str, note: str | None = None
    ) -> Invoice:
        """Change spreadsheet fields (``EDITABLE_FIELDS``); one history entry per field that
        really changes. Values are validated as ``InvoiceFields`` would. ``status`` and any
        unknown field are refused."""
        ...

    def set_status(
        self, invoice_id: int, status: Status, *, by: str, note: str | None = None
    ) -> Invoice:
        """For code only (the import, the flags engine, Void, recording, paying)."""
        ...

    def set_lines(
        self, invoice_id: int, lines: Sequence[LineFields], *, by: str, note: str | None = None
    ) -> Invoice:
        """Replace the current lines; the old ones are kept as superseded."""
        ...

    def set_flags(
        self, invoice_id: int, flags: Sequence[FlagFields], *, by: str, note: str | None = None
    ) -> Invoice:
        """Make ``flags`` the current flags: new ones are raised, missing ones cleared (kept,
        with when and by whom). A flag is the same flag when code, note and manual match."""
        ...

    def add_document(
        self, invoice_id: int, document: DocumentFields, *, by: str, note: str | None = None
    ) -> Invoice: ...

    def replace_document(
        self, invoice_id: int, document: DocumentFields, *, by: str, note: str | None = None
    ) -> Invoice:
        """Make ``document`` the invoice's one current document: the earlier ones are kept,
        marked superseded (when and by whom), as replaced lines are. For a PDF that moved or
        was stamped (recording, paying, undoing either): the invoice then points at the file
        as it is now. History: old path, new path."""
        ...

    def history(self, invoice_id: int) -> list[HistoryEntry]:
        """Oldest first."""
        ...

    # -- imports ---------------------------------------------------------------------------
    def add_import(self, new: NewImport, *, by: str) -> ImportRecord: ...

    def finish_import(self, import_id: int, invoices_added: int) -> ImportRecord:
        """Record how many invoices an import added (once; it cannot be changed after)."""
        ...

    def imports(self) -> list[ImportRecord]: ...

    # -- each screen's own records (append-only) ------------------------------------------
    def add_record(
        self,
        area: str,
        kind: str,
        key: str,
        data: Mapping[str, Any],
        *,
        by: str,
        invoice_id: int | None = None,
        note: str | None = None,
    ) -> AppRecord:
        """Add an entry to a screen's log (``AppRecord``). ``data`` must be JSON-safe once
        ``Decimal`` and dates are written as text. ``invoice_id``, when given, must exist."""
        ...

    def records(
        self,
        area: str,
        kind: str,
        *,
        key: str | None = None,
        invoice_id: int | None = None,
        latest_only: bool = True,
    ) -> list[AppRecord]:
        """Entries oldest first. With ``latest_only`` only the newest per key is returned."""
        ...

    # -- backups ---------------------------------------------------------------------------
    def backup_to(self, path: Path) -> Path:
        """Copy the whole database to a new file. Raises ``BackupExistsError`` if it exists."""
        ...

    def daily_backup(self, folder: Path, today: date) -> tuple[Path, bool]:
        """Today's dated backup in ``folder``: made if missing. Returns (path, made now)."""
        ...

    def close(self) -> None: ...
