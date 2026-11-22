"""``ap db``: the database (AP_Plan.md §9.1, §9.2).

- ``ap db status`` (read-only): where the database is, its schema, invoices by status and
  the imports it holds.
- ``ap db backup``: today's backup, a new dated file in the backups folder (never
  overwritten; if today's is already there, nothing is written).
"""

from __future__ import annotations

import argparse
from datetime import date
from pathlib import Path

from ap.config import load_config


def add_parser(subparsers) -> argparse.ArgumentParser:
    p = subparsers.add_parser(
        "db",
        help="the database: 'status' (read-only) or 'backup' (writes today's dated backup "
        "file if it is not there yet; never overwrites)",
    )
    p.add_argument("action", choices=["status", "backup"])
    p.add_argument("--database", type=Path, default=None,
                   help="use this database file instead of the configured one")
    p.add_argument("--today", type=date.fromisoformat, default=None,
                   help="the backup's date, YYYY-MM-DD (default: today)")
    return p


def run(args: argparse.Namespace) -> int:
    from ap.config import SyncedDatabaseError
    from ap.io.store import StoreError
    from ap.io.store_sqlite import SQLiteStore

    cfg = load_config(args.config)
    try:
        path = cfg.check_database_path(args.database) if args.database else cfg.database_path
    except SyncedDatabaseError as exc:
        print(f"REFUSED: {exc}")
        return 1
    if args.action == "status" and not Path(path).exists():
        print(f"No database yet at {path}.")
        return 0
    try:
        store = SQLiteStore.open(Path(path))
    except StoreError as exc:
        print(f"REFUSED: {exc}")
        return 1
    try:
        if args.action == "backup":
            made_at, made = store.daily_backup(cfg.backups_dir, args.today or date.today())
            print(("Backup made: " if made else "Today's backup is already there: ")
                  + str(made_at))
            return 0
        print(f"Database: {path}")
        print(f"Schema: {store.schema_version()}")
        counts = store.count_by_status()
        print(f"Invoices: {sum(counts.values())}")
        for status, n in counts.items():
            print(f"  {status.value}: {n}")
        for imp in store.imports():
            print(f"Import {imp.id}: {imp.at:%Y-%m-%d %H:%M} by {imp.by}, {imp.rows_read} rows "
                  f"read, {imp.invoices_added} invoices added, from {imp.source}")
        return 0
    finally:
        store.close()
