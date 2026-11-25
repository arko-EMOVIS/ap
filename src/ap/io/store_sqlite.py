"""The store on SQLite (AP_Plan.md §9.1). See ``ap.io.store`` for the rules it keeps.

- One database file on the editing laptop, outside OneDrive.
- Money is TEXT holding the exact decimal (``"1234.50"``); dates are ISO TEXT; moments are
  ISO TEXT with their UTC offset.
- Migrations are numbered lists of statements in ``MIGRATIONS``. A database that already holds
  data is copied to a new dated file next to it before it is migrated.
- Triggers refuse DELETE on every table and UPDATE on the history and the screens' records
  (``app_records``), so even a mistake in the code cannot remove or rewrite the record.
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from ap.io.store import BackupExistsError, NotFoundError, SchemaTooNewError, StoreError
from ap.record import (
    EDITABLE_FIELDS,
    FLAG_LABELS,
    TRACKER_COLUMNS,
    AppRecord,
    Document,
    DocumentFields,
    Flag,
    FlagFields,
    HistoryAction,
    HistoryEntry,
    ImportRecord,
    Invoice,
    InvoiceFields,
    InvoiceLine,
    LineFields,
    NewImport,
    NewInvoice,
    Status,
    history_text,
)


def _json_safe(value: Any, where: str = "data") -> Any:
    """A record's data made exact: ``Decimal`` and dates as text, floats refused (money is never
    a float; ``json.dumps`` would write one as it is, inexact), nested lists and dicts walked."""
    if value is None or isinstance(value, bool | int | str):
        return value
    if isinstance(value, float):
        raise StoreError(f"A record cannot hold a float ({where}); use Decimal or text.")
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise StoreError(f"A record cannot hold {value} ({where}).")
        return format(value + 0 if value.is_zero() else value, "f")  # never "-0.00"
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, Mapping):
        out = {}
        for k, v in value.items():
            if not isinstance(k, str):
                raise StoreError(f"A record's keys must be text ({where}).")
            out[k] = _json_safe(v, f"{where}.{k}")
        return out
    if isinstance(value, list | tuple):
        return [_json_safe(v, f"{where}[{i}]") for i, v in enumerate(value)]
    raise StoreError(f"A record cannot hold a value of type {type(value).__name__} ({where}).")


def _app_record(row: sqlite3.Row) -> AppRecord:
    data = dict(row)
    return AppRecord(id=data["id"], area=data["area"], kind=data["kind"], key=data["record_key"],
                     data=json.loads(data["data"]), invoice_id=data["invoice_id"],
                     at=datetime.fromisoformat(data["at"]), by=data["changed_by"],
                     note=data["note"])


_FIELDS: tuple[str, ...] = (*TRACKER_COLUMNS, "unread_cells")
_STATUSES = ", ".join(f"'{s.value}'" for s in Status)
_TABLES = ("schema_version", "imports", "invoices", "invoice_lines", "invoice_flags",
           "documents", "history")


def _no_delete(table: str) -> str:
    return (f"CREATE TRIGGER {table}_no_delete BEFORE DELETE ON {table} "
            f"BEGIN SELECT RAISE(ABORT, 'nothing is deleted from the record'); END")


_V1: list[str] = [
    "CREATE TABLE schema_version (version INTEGER NOT NULL, applied_at TEXT NOT NULL)",
    """CREATE TABLE imports (
        id INTEGER PRIMARY KEY,
        at TEXT NOT NULL,
        changed_by TEXT NOT NULL,
        source TEXT NOT NULL,
        source_modified TEXT,
        source_sha256 TEXT,
        rows_read INTEGER NOT NULL,
        invoices_added INTEGER NOT NULL DEFAULT 0,
        finished_at TEXT,
        note TEXT)""",
    f"""CREATE TABLE invoices (
        id INTEGER PRIMARY KEY,
        status TEXT NOT NULL CHECK (status IN ({_STATUSES})),
        date_received TEXT, company TEXT, vendor_id TEXT, vendor_name TEXT,
        invoice_number TEXT, invoice_date TEXT, currency TEXT,
        tax TEXT, gst TEXT, qst TEXT, amount TEXT,
        description TEXT, requestor TEXT, pr_po TEXT, gr TEXT, gr_variance TEXT,
        follow_up_date TEXT, follow_up_attempts INTEGER, last_update TEXT,
        recorder TEXT, date_recorded TEXT, notes TEXT, gl TEXT, cost_center TEXT,
        service_period TEXT, passthrough TEXT, project TEXT, passthrough_month TEXT,
        payment_date TEXT, paid_by TEXT, reviewed_by TEXT, sap_doc TEXT, sap_payment TEXT,
        unread_cells TEXT NOT NULL DEFAULT '{{}}',
        import_id INTEGER REFERENCES imports (id),
        source_row INTEGER,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL)""",
    """CREATE TABLE invoice_lines (
        id INTEGER PRIMARY KEY,
        invoice_id INTEGER NOT NULL REFERENCES invoices (id),
        line_no INTEGER NOT NULL,
        po TEXT, pr TEXT,
        minor_pr INTEGER NOT NULL DEFAULT 0,
        no_po_needed INTEGER NOT NULL DEFAULT 0,
        amount TEXT, requestor TEXT, gl TEXT, cost_center TEXT, note TEXT,
        added_at TEXT NOT NULL, added_by TEXT NOT NULL,
        superseded_at TEXT, superseded_by TEXT)""",
    """CREATE TABLE invoice_flags (
        id INTEGER PRIMARY KEY,
        invoice_id INTEGER NOT NULL REFERENCES invoices (id),
        code TEXT NOT NULL,
        note TEXT,
        manual INTEGER NOT NULL DEFAULT 0,
        raised_at TEXT NOT NULL, raised_by TEXT NOT NULL,
        cleared_at TEXT, cleared_by TEXT)""",
    """CREATE TABLE documents (
        id INTEGER PRIMARY KEY,
        invoice_id INTEGER NOT NULL REFERENCES invoices (id),
        path TEXT NOT NULL,
        sha256 TEXT, size INTEGER,
        role TEXT NOT NULL DEFAULT 'invoice',
        added_at TEXT NOT NULL, added_by TEXT NOT NULL,
        superseded_at TEXT, superseded_by TEXT)""",
    """CREATE TABLE history (
        id INTEGER PRIMARY KEY,
        invoice_id INTEGER NOT NULL REFERENCES invoices (id),
        at TEXT NOT NULL,
        changed_by TEXT NOT NULL,
        action TEXT NOT NULL,
        field TEXT, old TEXT, new TEXT, note TEXT)""",
    "CREATE INDEX invoice_lines_invoice ON invoice_lines (invoice_id)",
    "CREATE INDEX invoice_flags_invoice ON invoice_flags (invoice_id)",
    "CREATE INDEX documents_invoice ON documents (invoice_id)",
    "CREATE INDEX history_invoice ON history (invoice_id)",
    *(_no_delete(t) for t in _TABLES),
    "CREATE TRIGGER history_no_update BEFORE UPDATE ON history "
    "BEGIN SELECT RAISE(ABORT, 'history is never changed'); END",
    "CREATE TRIGGER schema_version_no_update BEFORE UPDATE ON schema_version "
    "BEGIN SELECT RAISE(ABORT, 'schema versions are never changed'); END",
    "CREATE TRIGGER imports_finished_once BEFORE UPDATE ON imports "
    "WHEN OLD.finished_at IS NOT NULL "
    "BEGIN SELECT RAISE(ABORT, 'a finished import is never changed'); END",
]

# V2: each screen's own append-only log (``AppRecord``): people, reminders sent, export loads,
# settings. A newer entry with the same (area, kind, key) is read in place of the older one.
_V2: list[str] = [
    """CREATE TABLE app_records (
        id INTEGER PRIMARY KEY,
        area TEXT NOT NULL,
        kind TEXT NOT NULL,
        record_key TEXT NOT NULL,
        data TEXT NOT NULL,
        invoice_id INTEGER REFERENCES invoices (id),
        at TEXT NOT NULL,
        changed_by TEXT NOT NULL,
        note TEXT)""",
    "CREATE INDEX app_records_key ON app_records (area, kind, record_key)",
    "CREATE INDEX app_records_invoice ON app_records (invoice_id)",
    _no_delete("app_records"),
    "CREATE TRIGGER app_records_no_update BEFORE UPDATE ON app_records "
    "BEGIN SELECT RAISE(ABORT, 'records are never changed; add a newer one'); END",
]

# Version n is MIGRATIONS[n - 1]. Only ever add to the end; never edit a released one.
MIGRATIONS: tuple[tuple[str, ...], ...] = (tuple(_V1), tuple(_V2))

BACKUP_PREFIX = "AP Backup"


def _rename_no_overwrite(src: Path, dst: Path) -> None:
    """Give ``src`` the name ``dst``; raises FileExistsError if ``dst`` exists."""
    if os.name == "nt":
        os.rename(src, dst)  # Windows refuses an existing target
    else:
        os.link(src, dst)  # refuses an existing target
        os.unlink(src)


def _remove_own_temp(path: Path) -> None:
    """Remove a temporary file this store made itself (never a record or backup file)."""
    for p in (path, path.with_name(path.name + "-journal")):
        try:
            p.unlink(missing_ok=True)
        except OSError:
            pass


def _now() -> datetime:
    return datetime.now().astimezone()


def _by(by: str) -> str:
    if not isinstance(by, str) or not by.strip():
        raise StoreError("Every change needs the name of the person making it.")
    if len(by.strip()) > 100:
        raise StoreError("That name is too long.")
    return by.strip()


def _db(value: Any) -> Any:
    """A Python value as stored."""
    if value is None or isinstance(value, bool | int | str):
        return int(value) if isinstance(value, bool) else value
    if isinstance(value, Decimal):
        return format(value + 0 if value.is_zero() else value, "f")  # never "-0.00"
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, dict):
        return json.dumps(value, sort_keys=True, ensure_ascii=False)
    if hasattr(value, "value"):  # an enum
        return value.value
    raise StoreError(f"Cannot store a value of type {type(value).__name__}.")


def _line_text(line: LineFields) -> str:
    parts = []
    if line.po:
        parts.append(f"PO {line.po}")
    if line.pr:
        parts.append(f"{'Minor PR' if line.minor_pr else 'PR'} {line.pr}")
    if line.no_po_needed:
        parts.append("No PO Needed")
    if line.amount is not None:
        parts.append(format(line.amount, "f"))
    if line.requestor:
        parts.append(f"({line.requestor})")
    return " ".join(parts) or "(blank line)"


def _lines_text(lines: Sequence[LineFields]) -> str | None:
    return "; ".join(_line_text(x) for x in lines) or None


def _line_key(line: LineFields) -> tuple[Any, ...]:
    return tuple(getattr(line, f) for f in LineFields.model_fields)


class SQLiteStore:
    """``ap.io.store.Store`` on one SQLite file. Open with ``SQLiteStore.open``."""

    def __init__(self, conn: sqlite3.Connection, path: Path,
                 clock: Callable[[], datetime]) -> None:
        self._conn = conn
        self._path = path
        self._clock = clock
        self._depth = 0

    # -- opening and migrations ------------------------------------------------------------
    @classmethod
    def open(
        cls,
        path: Path,
        *,
        clock: Callable[[], datetime] | None = None,
        migrations: Sequence[Sequence[str]] = MIGRATIONS,
    ) -> SQLiteStore:
        path = Path(path)
        if path.exists() and path.stat().st_size == 0:
            raise StoreError(f"The database file is empty (not synced, or damaged): {path}")
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA synchronous = FULL")
        store = cls(conn, path, clock or _now)
        try:
            store._migrate(migrations)
        except BaseException:
            conn.close()
            raise
        return store

    @property
    def path(self) -> Path:
        return self._path

    def _stamp(self) -> datetime:
        now = self._clock()
        if now.tzinfo is None:
            raise StoreError("The clock must give the time with its time zone.")
        return now

    def schema_version(self) -> int:
        has = self._conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'schema_version'"
        ).fetchone()
        if not has:
            return 0
        row = self._conn.execute("SELECT MAX(version) FROM schema_version").fetchone()
        return int(row[0] or 0)

    def _migrate(self, migrations: Sequence[Sequence[str]]) -> None:
        current = self.schema_version()
        target = len(migrations)
        if current > target:
            raise SchemaTooNewError(
                f"This database was made by a newer AP (schema {current}; this AP knows "
                f"{target}). Update AP before opening it."
            )
        if current == target:
            return
        if current > 0:
            stamp = self._stamp().strftime("%Y-%m-%d %H%M%S")
            self.backup_to(self._path.with_name(
                f"{self._path.stem} before schema {current + 1} {stamp}{self._path.suffix}"))
        for version in range(current + 1, target + 1):
            with self.transaction():
                for statement in migrations[version - 1]:
                    self._conn.execute(statement)
                self._conn.execute(
                    "INSERT INTO schema_version (version, applied_at) VALUES (?, ?)",
                    (version, self._stamp().isoformat()),
                )

    def _rollback(self) -> None:
        """Roll back if SQLite has not already done so itself (never hides the first error)."""
        if self._conn.in_transaction:
            try:
                self._conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """All or nothing. A nested block is a savepoint: if it fails, its own changes are
        undone even when the caller catches the error and carries on."""
        depth = self._depth
        if depth == 0:
            if self._conn.in_transaction:  # left open by a failure we could not undo
                self._rollback()
            self._conn.execute("BEGIN IMMEDIATE")
        else:
            self._conn.execute(f"SAVEPOINT sp{depth}")
        self._depth = depth + 1
        try:
            yield
        except BaseException:
            self._depth = depth
            if depth == 0:
                self._rollback()
            elif self._conn.in_transaction:
                self._conn.execute(f"ROLLBACK TO sp{depth}")
                self._conn.execute(f"RELEASE sp{depth}")
            raise
        self._depth = depth
        if depth == 0:
            try:
                self._conn.execute("COMMIT")
            except BaseException:
                self._rollback()
                raise
        else:
            self._conn.execute(f"RELEASE sp{depth}")

    def _exec(self, sql: str, params: Sequence[Any] = ()) -> sqlite3.Cursor:
        try:
            return self._conn.execute(sql, tuple(params))
        except sqlite3.IntegrityError as exc:
            raise StoreError(f"The database refused the change: {exc}.") from exc

    # -- reading ---------------------------------------------------------------------------
    def _load(self, where: str = "", params: Sequence[Any] = ()) -> list[Invoice]:
        rows = self._conn.execute(f"SELECT * FROM invoices {where} ORDER BY id", params).fetchall()
        if not rows:
            return []
        ids = [r["id"] for r in rows]
        lines: dict[int, list[InvoiceLine]] = {i: [] for i in ids}
        flags: dict[int, list[Flag]] = {i: [] for i in ids}
        docs: dict[int, list[Document]] = {i: [] for i in ids}
        one = len(ids) == 1
        sub = "invoice_id = ?" if one else f"invoice_id IN (SELECT id FROM invoices {where})"
        sub_params = (ids[0],) if one else tuple(params)
        for r in self._conn.execute(
            f"SELECT * FROM invoice_lines WHERE superseded_at IS NULL AND {sub} "
            "ORDER BY invoice_id, line_no", sub_params,
        ):
            lines[r["invoice_id"]].append(InvoiceLine(
                id=r["id"], line_no=r["line_no"], po=r["po"], pr=r["pr"],
                minor_pr=bool(r["minor_pr"]), no_po_needed=bool(r["no_po_needed"]),
                amount=r["amount"], requestor=r["requestor"], gl=r["gl"],
                cost_center=r["cost_center"], note=r["note"],
            ))
        for r in self._conn.execute(
            f"SELECT * FROM invoice_flags WHERE cleared_at IS NULL AND {sub} ORDER BY id",
            sub_params,
        ):
            flags[r["invoice_id"]].append(Flag(
                id=r["id"], code=r["code"], note=r["note"], manual=bool(r["manual"]),
                raised_at=r["raised_at"], raised_by=r["raised_by"],
            ))
        for r in self._conn.execute(
            f"SELECT * FROM documents WHERE superseded_at IS NULL AND {sub} ORDER BY id",
            sub_params,
        ):
            docs[r["invoice_id"]].append(Document(
                id=r["id"], path=r["path"], sha256=r["sha256"], size=r["size"],
                role=r["role"], added_at=r["added_at"], added_by=r["added_by"],
            ))
        out = []
        for r in rows:
            data = {f: r[f] for f in _FIELDS}
            data["unread_cells"] = json.loads(r["unread_cells"] or "{}")
            out.append(Invoice(
                **data, id=r["id"], status=r["status"], lines=tuple(lines[r["id"]]),
                flags=tuple(flags[r["id"]]), documents=tuple(docs[r["id"]]),
                import_id=r["import_id"], source_row=r["source_row"],
                created_at=r["created_at"], updated_at=r["updated_at"],
            ))
        return out

    def get_invoice(self, invoice_id: int) -> Invoice:
        found = self._load("WHERE id = ?", (int(invoice_id),))
        if not found:
            raise NotFoundError(f"There is no invoice {invoice_id}.")
        return found[0]

    def list_invoices(self, *, statuses: Sequence[Status] | None = None) -> list[Invoice]:
        if statuses is None:
            return self._load()
        wanted = [Status(s).value for s in statuses]
        if not wanted:
            return []
        marks = ", ".join("?" for _ in wanted)
        return self._load(f"WHERE status IN ({marks})", wanted)

    def iter_invoices(self) -> Iterator[Invoice]:
        yield from self._load()

    def count_by_status(self) -> dict[Status, int]:
        counts = {s: 0 for s in Status}
        for r in self._conn.execute("SELECT status, COUNT(*) FROM invoices GROUP BY status"):
            counts[Status(r[0])] = int(r[1])
        return counts

    def history(self, invoice_id: int) -> list[HistoryEntry]:
        self.get_invoice(invoice_id)
        return [
            HistoryEntry(**{("by" if k == "changed_by" else k): v for k, v in dict(r).items()})
            for r in self._conn.execute(
                "SELECT * FROM history WHERE invoice_id = ? ORDER BY id", (int(invoice_id),)
            )
        ]

    # -- changing --------------------------------------------------------------------------
    def _history(self, invoice_id: int, at: datetime, by: str, action: HistoryAction,
                 field: str | None = None, old: Any = None, new: Any = None,
                 note: str | None = None) -> None:
        self._exec(
            "INSERT INTO history (invoice_id, at, changed_by, action, field, old, new, note) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (invoice_id, at.isoformat(), by, action.value, field, history_text(old),
             history_text(new), note),
        )

    def _touch(self, invoice_id: int, at: datetime) -> None:
        self._exec("UPDATE invoices SET updated_at = ? WHERE id = ?", (at.isoformat(), invoice_id))

    def _insert_lines(self, invoice_id: int, lines: Sequence[LineFields], at: datetime,
                      by: str) -> None:
        for no, line in enumerate(lines, start=1):
            line = LineFields.model_validate(line.model_dump())
            self._exec(
                "INSERT INTO invoice_lines (invoice_id, line_no, po, pr, minor_pr, no_po_needed,"
                " amount, requestor, gl, cost_center, note, added_at, added_by)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (invoice_id, no, line.po, line.pr, int(line.minor_pr), int(line.no_po_needed),
                 _db(line.amount), line.requestor, line.gl, line.cost_center, line.note,
                 at.isoformat(), by),
            )

    def _insert_flag(self, invoice_id: int, flag: FlagFields, at: datetime, by: str) -> None:
        self._exec(
            "INSERT INTO invoice_flags (invoice_id, code, note, manual, raised_at, raised_by)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (invoice_id, flag.code.value, flag.note, int(flag.manual), at.isoformat(), by),
        )

    def _insert_document(self, invoice_id: int, doc: DocumentFields, at: datetime,
                         by: str) -> None:
        self._exec(
            "INSERT INTO documents (invoice_id, path, sha256, size, role, added_at, added_by)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (invoice_id, doc.path, doc.sha256, doc.size, doc.role, at.isoformat(), by),
        )

    def add_invoice(self, new: NewInvoice, *, by: str, note: str | None = None) -> Invoice:
        by = _by(by)
        new = NewInvoice.model_validate(new.model_dump())
        at = self._stamp()
        columns = [*_FIELDS, "status", "import_id", "source_row", "created_at", "updated_at"]
        values = [_db(getattr(new, f)) for f in _FIELDS]
        values += [new.status.value, new.import_id, new.source_row, at.isoformat(),
                   at.isoformat()]
        marks = ", ".join("?" for _ in columns)
        with self.transaction():
            cur = self._exec(f"INSERT INTO invoices ({', '.join(columns)}) VALUES ({marks})",
                             values)
            invoice_id = int(cur.lastrowid or 0)
            source = f"tracker row {new.source_row}" if new.source_row else None
            self._history(invoice_id, at, by, HistoryAction.CREATED, "status", None,
                          new.status, note or source)
            self._insert_lines(invoice_id, new.lines, at, by)
            for flag in dict.fromkeys(new.flags):  # the same flag once
                self._insert_flag(invoice_id, flag, at, by)
            for doc in new.documents:
                self._insert_document(invoice_id, doc, at, by)
        return self.get_invoice(invoice_id)

    def update_invoice(self, invoice_id: int, changes: Mapping[str, Any], *, by: str,
                       note: str | None = None) -> Invoice:
        by = _by(by)
        unknown = sorted(set(changes) - EDITABLE_FIELDS)
        if unknown:
            if "status" in unknown:
                raise StoreError("Status is worked out by AP; it cannot be typed.")
            raise StoreError(f"These cannot be changed: {', '.join(unknown)}.")
        current = self.get_invoice(invoice_id)
        merged = {f: getattr(current, f) for f in _FIELDS} | dict(changes)
        try:
            checked = InvoiceFields.model_validate(merged)
        except ValidationError as exc:
            first = exc.errors()[0]
            where = ".".join(str(p) for p in first.get("loc", ())) or "a value"
            raise StoreError(f"That {where} is not valid: {first.get('msg')}.") from None
        changed = [f for f in changes if getattr(checked, f) != getattr(current, f)]
        if not changed:
            return current
        at = self._stamp()
        with self.transaction():
            for f in changed:
                self._exec(f"UPDATE invoices SET {f} = ? WHERE id = ?",
                           (_db(getattr(checked, f)), current.id))
                self._history(current.id, at, by, HistoryAction.EDITED, f,
                              getattr(current, f), getattr(checked, f), note)
            self._touch(current.id, at)
        return self.get_invoice(current.id)

    def set_status(self, invoice_id: int, status: Status, *, by: str,
                   note: str | None = None) -> Invoice:
        by = _by(by)
        status = Status(status)
        current = self.get_invoice(invoice_id)
        if current.status == status:
            return current
        at = self._stamp()
        with self.transaction():
            self._exec("UPDATE invoices SET status = ? WHERE id = ?", (status.value, current.id))
            self._history(current.id, at, by, HistoryAction.STATUS, "status", current.status,
                          status, note)
            self._touch(current.id, at)
        return self.get_invoice(current.id)

    def set_lines(self, invoice_id: int, lines: Sequence[LineFields], *, by: str,
                  note: str | None = None) -> Invoice:
        by = _by(by)
        current = self.get_invoice(invoice_id)
        new = [LineFields.model_validate(x.model_dump()) for x in lines]
        old = [LineFields.model_validate(x.model_dump(exclude={"id", "line_no"}))
               for x in current.lines]
        if [_line_key(x) for x in old] == [_line_key(x) for x in new]:
            return current
        at = self._stamp()
        with self.transaction():
            self._exec(
                "UPDATE invoice_lines SET superseded_at = ?, superseded_by = ? "
                "WHERE invoice_id = ? AND superseded_at IS NULL",
                (at.isoformat(), by, current.id),
            )
            self._insert_lines(current.id, new, at, by)
            self._history(current.id, at, by, HistoryAction.LINES, "lines", _lines_text(old),
                          _lines_text(new), note)
            self._touch(current.id, at)
        return self.get_invoice(current.id)

    def set_flags(self, invoice_id: int, flags: Sequence[FlagFields], *, by: str,
                  note: str | None = None) -> Invoice:
        by = _by(by)
        current = self.get_invoice(invoice_id)
        wanted: list[FlagFields] = []
        for f in flags:
            f = FlagFields.model_validate(f.model_dump())
            if f not in wanted:
                wanted.append(f)
        want = {(f.code, f.note, f.manual): f for f in wanted}
        have: dict[tuple[Any, ...], Flag] = {}
        gone = []
        for f in current.flags:  # a duplicate left by an older version is cleared too
            key = (f.code, f.note, f.manual)
            if key in want and key not in have:
                have[key] = f
            else:
                gone.append(f)
        added = [want[k] for k in want if k not in have]
        if not gone and not added:
            return current
        at = self._stamp()
        with self.transaction():
            for f in gone:
                self._exec("UPDATE invoice_flags SET cleared_at = ?, cleared_by = ? WHERE id = ?",
                           (at.isoformat(), by, f.id))
                self._history(current.id, at, by, HistoryAction.FLAGS, "flag",
                              FLAG_LABELS[f.code], None, f.note or note)
            for f in added:
                self._insert_flag(current.id, f, at, by)
                self._history(current.id, at, by, HistoryAction.FLAGS, "flag", None,
                              FLAG_LABELS[f.code], f.note or note)
            self._touch(current.id, at)
        return self.get_invoice(current.id)

    def add_document(self, invoice_id: int, document: DocumentFields, *, by: str,
                     note: str | None = None) -> Invoice:
        by = _by(by)
        current = self.get_invoice(invoice_id)
        doc = DocumentFields.model_validate(document.model_dump())
        at = self._stamp()
        with self.transaction():
            self._insert_document(current.id, doc, at, by)
            self._history(current.id, at, by, HistoryAction.DOCUMENT, "document", None,
                          doc.path, note)
            self._touch(current.id, at)
        return self.get_invoice(current.id)

    def replace_document(self, invoice_id: int, document: DocumentFields, *, by: str,
                         note: str | None = None) -> Invoice:
        by = _by(by)
        current = self.get_invoice(invoice_id)
        doc = DocumentFields.model_validate(document.model_dump())
        at = self._stamp()
        old = ", ".join(d.path for d in current.documents) or None
        with self.transaction():
            self._exec(
                "UPDATE documents SET superseded_at = ?, superseded_by = ? "
                "WHERE invoice_id = ? AND superseded_at IS NULL",
                (at.isoformat(), by, current.id),
            )
            self._insert_document(current.id, doc, at, by)
            self._history(current.id, at, by, HistoryAction.DOCUMENT, "document", old,
                          doc.path, note)
            self._touch(current.id, at)
        return self.get_invoice(current.id)

    # -- imports ---------------------------------------------------------------------------
    def _import(self, import_id: int) -> ImportRecord:
        r = self._conn.execute("SELECT * FROM imports WHERE id = ?", (int(import_id),)).fetchone()
        if r is None:
            raise NotFoundError(f"There is no import {import_id}.")
        data = {("by" if k == "changed_by" else k): v for k, v in dict(r).items()}
        data.pop("finished_at")
        return ImportRecord(**data)

    def add_import(self, new: NewImport, *, by: str) -> ImportRecord:
        by = _by(by)
        new = NewImport.model_validate(new.model_dump())
        cur = self._exec(
            "INSERT INTO imports (at, changed_by, source, source_modified, source_sha256,"
            " rows_read, note)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (self._stamp().isoformat(), by, new.source, _db(new.source_modified),
             new.source_sha256, new.rows_read, new.note),
        )
        return self._import(int(cur.lastrowid or 0))

    def finish_import(self, import_id: int, invoices_added: int) -> ImportRecord:
        self._import(import_id)
        if invoices_added < 0:
            raise StoreError("An import cannot add fewer than no invoices.")
        self._exec("UPDATE imports SET invoices_added = ?, finished_at = ? WHERE id = ?",
                   (int(invoices_added), self._stamp().isoformat(), int(import_id)))
        return self._import(import_id)

    def imports(self) -> list[ImportRecord]:
        ids = [r[0] for r in self._conn.execute("SELECT id FROM imports ORDER BY id")]
        return [self._import(i) for i in ids]

    # -- each screen's own records -------------------------------------------------------
    def add_record(self, area: str, kind: str, key: str, data: Mapping[str, Any], *, by: str,
                   invoice_id: int | None = None, note: str | None = None) -> AppRecord:
        by = _by(by)
        for name, value in (("area", area), ("kind", kind), ("key", key)):
            if not isinstance(value, str) or not value.strip() or len(value) > 200:
                raise StoreError(f"A record needs a {name} (up to 200 characters).")
        if not isinstance(data, Mapping):
            raise StoreError("A record's data must be a mapping.")
        if note is not None and (not isinstance(note, str) or len(note) > 4000):
            raise StoreError("A record's note must be text (up to 4000 characters).")
        text = json.dumps(_json_safe(data), sort_keys=True, ensure_ascii=False)
        if invoice_id is not None:
            self.get_invoice(invoice_id)  # NotFoundError for an unknown invoice
        cur = self._exec(
            "INSERT INTO app_records (area, kind, record_key, data, invoice_id, at, changed_by,"
            " note) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (area, kind, key, text, invoice_id, self._stamp().isoformat(), by, note),
        )
        row = self._conn.execute("SELECT * FROM app_records WHERE id = ?",
                                 (int(cur.lastrowid or 0),)).fetchone()
        return _app_record(row)

    def records(self, area: str, kind: str, *, key: str | None = None,
                invoice_id: int | None = None, latest_only: bool = True) -> list[AppRecord]:
        # The newest entry per key is chosen over the whole (area, kind) first; the key and
        # invoice filters apply afterwards, so an older entry is never read as the current one.
        where, params = ["area = ?", "kind = ?"], [area, kind]
        if latest_only:
            where.append("id IN (SELECT MAX(id) FROM app_records WHERE area = ? AND kind = ?"
                         " GROUP BY record_key)")
            params += [area, kind]
        if key is not None:
            where.append("record_key = ?")
            params.append(key)
        if invoice_id is not None:
            where.append("invoice_id = ?")
            params.append(int(invoice_id))
        sql = f"SELECT * FROM app_records WHERE {' AND '.join(where)} ORDER BY id"
        return [_app_record(r) for r in self._conn.execute(sql, params)]

    # -- backups ---------------------------------------------------------------------------
    def _check_copy(self, path: Path) -> bool:
        """True when the file at ``path`` is a whole, sound copy of this database."""
        try:
            conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
        except sqlite3.Error:
            return False
        try:
            if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                return False
            if not self.schema_version():
                return True
            theirs = conn.execute("SELECT COUNT(*) FROM history").fetchone()[0]
            return theirs == self._conn.execute("SELECT COUNT(*) FROM history").fetchone()[0]
        except sqlite3.Error:
            return False
        finally:
            conn.close()

    def _is_sound(self, path: Path) -> bool:
        """An existing backup file reads as a whole SQLite database of the record."""
        try:
            conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
            try:
                return conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok" and bool(
                    conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE name = 'history'")
                    .fetchone()[0])
            finally:
                conn.close()
        except sqlite3.Error:
            return False

    def backup_to(self, path: Path) -> Path:
        """Copy the database to ``path``, which must not exist.

        The copy is made in the database's own (local, unsynced) folder, checked, copied next
        to ``path`` as ``<name>.partial``, checked again, and only then given its name by a
        rename that cannot overwrite. So a file under the final name is always a whole,
        checked copy; a failure leaves at most a ``.partial`` or local temp file."""
        if self._depth:
            raise StoreError("A backup cannot be taken in the middle of a change.")
        path = Path(path)
        if path.resolve() == self._path.resolve():
            raise BackupExistsError("A backup cannot be the database itself.")
        if path.exists():
            raise BackupExistsError(f"A file is already there: {path}")
        path.parent.mkdir(parents=True, exist_ok=True)
        stamp = self._stamp().strftime("%Y%m%d-%H%M%S-%f")
        local = self._path.with_name(f"{self._path.name}.backup-{stamp}.tmp")
        partial = path.with_name(f"{path.name}.{stamp}.partial")
        try:
            dest = sqlite3.connect(local)
            try:
                self._conn.backup(dest)
            finally:
                dest.close()
            if not self._check_copy(local):
                raise StoreError("The backup copy did not check out; nothing was saved.")
            with local.open("rb") as src, partial.open("xb") as out:
                shutil.copyfileobj(src, out)
                out.flush()
                os.fsync(out.fileno())
            if not self._check_copy(partial):
                raise StoreError(f"The backup at {partial} did not check out; it is left "
                                 "for a look.")
            _rename_no_overwrite(partial, path)
        except FileExistsError:
            raise BackupExistsError(f"A file is already there: {path}") from None
        finally:
            _remove_own_temp(local)
        return path

    def daily_backup(self, folder: Path, today: date) -> tuple[Path, bool]:
        """Today's backup. An existing one counts only if it reads as sound; otherwise (a
        damaged file is never touched) the next free name ``… (2).sqlite`` is used."""
        base = f"{BACKUP_PREFIX} {today.isoformat()}"
        for n in range(1, 100):
            path = Path(folder) / (f"{base}.sqlite" if n == 1 else f"{base} ({n}).sqlite")
            if not path.exists():
                return self.backup_to(path), True
            if self._is_sound(path):
                return path, False
        raise StoreError(f"Too many damaged backups for {today.isoformat()} in {folder}.")

    def close(self) -> None:
        self._conn.close()
