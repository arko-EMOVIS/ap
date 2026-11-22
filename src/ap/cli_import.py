"""``ap import-tracker``: the tracker becomes the first record (AP_Plan.md §9.1).

Without ``--write`` it reads the tracker and the PDF folders, prints the report and writes
nothing (no database is made). With ``--write`` it fills an empty database in one transaction;
a database that already holds invoices is refused and never touched. The tracker and the PDFs
are only read.
"""

from __future__ import annotations

import argparse
import hashlib
import sqlite3
from pathlib import Path

from ap.config import load_config
from ap.record import FLAG_LABELS, FlagCode, NewImport


def add_parser(subparsers) -> argparse.ArgumentParser:
    p = subparsers.add_parser(
        "import-tracker",
        help="read the tracker into the database. Without --write it only reports "
        "(nothing is written; no database is made). The tracker is never changed",
    )
    p.add_argument("--database", type=Path, default=None,
                   help="use this database file instead of the configured one")
    p.add_argument("--write", action="store_true",
                   help="WRITES: fill the (empty) database with the tracker's rows")
    p.add_argument("--list", action="store_true",
                   help="also list one line per invoice that carries a flag")
    return p


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def database_problem(path: Path) -> str | None:
    """Why an existing file must not be imported into, or None. Opened read-only: an old
    database is not migrated or changed by looking."""
    if not path.exists() or path.stat().st_size == 0:
        return None
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "schema_version" not in tables:
            return "is not an AP database (it has no schema_version table)"
        if "invoices" in tables and conn.execute("SELECT COUNT(*) FROM invoices").fetchone()[0]:
            return "already holds invoices"
        return None
    finally:
        conn.close()


def _report_lines(report, show_list: bool, plan) -> list[str]:
    lines = [f"Rows read: {report.rows_read}; invoices planned: {report.invoices_planned}"]
    lines.append("Our status:")
    for status, n in sorted(report.by_status.items()):
        lines.append(f"  {status}: {n}")
    lines.append("The tracker's own Status (as typed):")
    for status, n in sorted(report.tracker_status.items()):
        lines.append(f"  {status}: {n}")
    lines.append(f"Rows where the tracker's Status differs from its formula: "
                 f"{report.status_differences}")
    lines.append("Flags (invoices carrying each):")
    for code, n in report.by_flag.items():
        lines.append(f"  {FLAG_LABELS[FlagCode(code)]}: {n}")
    if not report.by_flag:
        lines.append("  none")
    if report.missing_columns:
        lines.append("Columns not in the tracker: " + ", ".join(report.missing_columns))
    if report.extra_columns:
        lines.append("Columns in the tracker that the record has no place for: "
                     + ", ".join(report.extra_columns))
    lines.append(f"Cells not read: {len(report.unread)}")
    for cell in report.unread[:50]:
        lines.append(f"  row {cell.row}, {cell.column}: {cell.problem}")
    if len(report.unread) > 50:
        lines.append(f"  ... and {len(report.unread) - 50} more")
    if show_list:
        for inv in plan.invoices:
            if inv.flags:
                names = ", ".join(FLAG_LABELS[f.code] for f in inv.flags)
                lines.append(f"  row {inv.source_row}: {inv.vendor_name or '-'} "
                             f"{inv.invoice_number or '-'} [{inv.status.value}] {names}")
    return lines


def run(args: argparse.Namespace) -> int:
    from ap.config import SyncedDatabaseError
    from ap.io.files import FileBusyError, OutsideRootError
    from ap.io.pdf_index import build_pdf_index
    from ap.io.store import StoreError
    from ap.io.store_sqlite import SQLiteStore
    from ap.io.tracker import TrackerError, read_tracker
    from ap.rules import load_companies, load_matching, load_naming
    from ap.tracker_import import plan_import

    cfg = load_config(args.config)
    db_path: Path | None = None
    if args.write:
        try:
            db_path = (cfg.check_database_path(args.database) if args.database
                       else cfg.database_path)
        except SyncedDatabaseError as exc:
            print(f"REFUSED: {exc}")
            return 1
        try:
            problem = database_problem(db_path)
        except sqlite3.DatabaseError as exc:
            problem = f"cannot be read as a database ({exc})"
        if problem:
            print(f"REFUSED: the database {db_path} {problem}. It is not touched. "
                  "Use --database with a new file name to import into a fresh database.")
            return 1

    companies = load_companies()
    try:
        tracker_path = cfg.tracker_path
        before = (_file_sha256(tracker_path), tracker_path.stat().st_size,
                  tracker_path.stat().st_mtime_ns)
        tracker = read_tracker(tracker_path, companies)
        after = (_file_sha256(tracker_path), tracker_path.stat().st_size,
                 tracker_path.stat().st_mtime_ns)
        pdfs = build_pdf_index(cfg.sandbox_root, companies)
        tracker_sha = before[0]
    except (OutsideRootError, FileBusyError, OSError, TrackerError) as exc:
        print(f"Something could not be read just now ({type(exc).__name__}: {exc}). Try again.")
        return 1

    if before != after:
        print("The tracker changed while it was being read (OneDrive sync or someone saving). "
              "Nothing was imported; try again.")
        return 1
    plan = plan_import(tracker, pdfs, companies, load_naming(), load_matching().pr_po)
    print(f"Tracker: {tracker.modified:%Y-%m-%d %H:%M}, {len(tracker.rows)} rows; "
          f"{len(pdfs)} PDFs in the folders")
    for line in _report_lines(plan.report, args.list, plan):
        print(line)
    if not args.write:
        print("TRIAL RUN: nothing is written. Add --write to fill the database.")
        return 0

    if plan.report.extra_columns:
        print("REFUSED: the tracker has columns the record has no place for ("
              + ", ".join(plan.report.extra_columns) + "), so their cells would be lost. "
              "Nothing was written.")
        return 1
    assert db_path is not None
    try:
        store = SQLiteStore.open(db_path)
    except StoreError as exc:
        print(f"REFUSED: {exc}")
        return 1
    try:
        with store.transaction():
            if sum(store.count_by_status().values()):
                raise StoreError(f"the database {db_path} already holds invoices")
            record = store.add_import(
                NewImport(
                    source=str(tracker_path),
                    source_modified=tracker.modified.astimezone(),
                    source_sha256=tracker_sha,
                    rows_read=len(tracker.rows),
                ),
                by=cfg.user_name,
            )
            for invoice in plan.invoices:
                store.add_invoice(invoice.model_copy(update={"import_id": record.id}),
                                  by=cfg.user_name)
            store.finish_import(record.id, len(plan.invoices))
        ours = {s.value: n for s, n in store.count_by_status().items() if n}
        added = sum(ours.values())
    except StoreError as exc:
        print(f"REFUSED: nothing was written ({exc}).")
        return 1
    finally:
        store.close()

    print(f"Database: {db_path}")
    print(f"Invoices added: {added} of {len(tracker.rows)} rows read")
    equal = (
        plan.report.counts_equal
        and added == plan.report.rows_read
        and ours == {k: v for k, v in plan.report.tracker_status_mapped.items() if v}
    )
    print("COUNTS EQUAL" if equal else "COUNTS DIFFER")
    return 0 if equal else 2
