"""``apagent sweep``: does every PDF sit in the folder its row's status calls for?

Read-only: it reads the tracker and lists the folders; it writes nothing.
"""

from __future__ import annotations

import argparse
from collections import Counter

from apagent.config import load_config


def add_parser(subparsers) -> argparse.ArgumentParser:
    p = subparsers.add_parser(
        "sweep",
        help="check that every PDF is in the folder its tracker row's status calls for "
        "(read-only)",
    )
    p.add_argument("--list", action="store_true", help="also list one line per finding")
    return p


def run(args: argparse.Namespace) -> int:
    from apagent.filing import list_existing
    from apagent.io.files import FileBusyError, LocalFileStore, OutsideRootError
    from apagent.io.tracker import TrackerError, read_tracker
    from apagent.rules import load_companies, load_naming
    from apagent.sweep import sweep
    from apagent.sweep_rules import load_sweep_rules

    cfg = load_config(args.config)
    companies = load_companies()
    ap_store = LocalFileStore(cfg.sandbox_root, make_folders=False)
    try:
        tracker = read_tracker(cfg.tracker_path, companies)
        existing = list_existing(ap_store, companies)
    except (OutsideRootError, FileBusyError, PermissionError, TrackerError) as exc:
        print(f"Something could not be read just now ({type(exc).__name__}: {exc}). Try again.")
        return 1
    for folder in existing.missing:
        print(f"Note: this folder is not there: {folder}")

    report = sweep(tracker.rows, existing.files, companies, load_naming(), load_sweep_rules())
    print(f"Tracker: {tracker.modified:%Y-%m-%d %H:%M}, {len(tracker.rows)} rows; "
          f"{report.files_checked} PDFs in the folders")
    print(f"In the right place: {report.in_place}; waiting for their move: {report.waiting}")
    print(f"Findings for a person: {len(report.items)}")
    for kind, n in sorted(Counter(i.kind for i in report.items).items()):
        print(f"  {kind}: {n}")
    print("Only counted: "
          f"N/A rows {report.rows_left_alone}, "
          f"Recorded or Paid rows with no PDF {report.closed_rows_without_file}, "
          f"Vendors' Files PDFs with no row {report.vendor_files_without_row}, "
          f"Legacy paid rows (month folder not checked) {report.paid_month_not_checked_legacy}, "
          f"paid rows with no invoice date {report.paid_month_not_checked_no_date}, "
          f"rows with an unknown status {report.rows_unknown_status}, "
          f"rows with no company or File Name {report.rows_unusable}")
    if args.list:
        for i in report.items:
            print(f"  [{i.kind}] {i.company or '-'} {i.subject}: {i.text}")
    return 0
