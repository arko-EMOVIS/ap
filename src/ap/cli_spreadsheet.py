"""``ap make-spreadsheet``: *Make AP Spreadsheet* from the database (AP_Plan.md §9.2).

Always writes a new dated workbook (never overwrites); writes nothing when there is no
database.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from ap.config import load_config


def add_parser(subparsers) -> argparse.ArgumentParser:
    p = subparsers.add_parser(
        "make-spreadsheet",
        help="WRITES a new dated AP Spreadsheet workbook from the database (never "
        "overwrites)",
    )
    p.add_argument("--database", type=Path, default=None,
                   help="use this database file instead of the configured one")
    p.add_argument("--folder", type=Path, default=None,
                   help="write into this folder (default: AP App\\Checkpoints)")
    return p


def run(args: argparse.Namespace) -> int:
    from ap.config import OutsideSandboxError, SyncedDatabaseError
    from ap.io.ap_spreadsheet_file import write_ap_spreadsheet
    from ap.io.store import StoreError
    from ap.io.store_sqlite import SQLiteStore
    from ap.rules import load_companies, load_naming

    cfg = load_config(args.config)
    try:
        path = cfg.check_database_path(args.database) if args.database else cfg.database_path
    except SyncedDatabaseError as exc:
        print(f"REFUSED: {exc}")
        return 1
    if not Path(path).exists():
        print(f"No database yet at {path}. Nothing written.")
        return 0
    try:
        folder = cfg.guard(args.folder or cfg.automation_dir / "AP App" / "Checkpoints")
        store = SQLiteStore.open(Path(path))
    except (OutsideSandboxError, StoreError) as exc:
        print(f"REFUSED: {exc}")
        return 1
    try:
        invoices = store.list_invoices()
    finally:
        store.close()
    result = write_ap_spreadsheet(invoices, folder, load_companies(), load_naming(),
                                  guard=cfg.guard)
    print(f"AP Spreadsheet made: {result.path}")
    print(f"Rows written: {result.rows_written}")
    if result.void_not_marked:
        print("Void invoices whose Paid By is not N/A (the Status formula will not show "
              f"them as N/A): ids {', '.join(map(str, result.void_not_marked))}")
    return 0
