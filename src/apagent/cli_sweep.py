"""``apagent sweep``: does every PDF sit in the folder its row's status calls for?

Read-only: it reads the tracker and lists the folders; it writes nothing.
"""

from __future__ import annotations

import argparse
from collections import Counter

from apagent.config import load_config
from apagent.report import Collected


def add_parser(subparsers) -> argparse.ArgumentParser:
    p = subparsers.add_parser(
        "sweep",
        help="check that every PDF is in the folder its tracker row's status calls for "
        "(read-only)",
    )
    p.add_argument("--list", action="store_true", help="also list one line per finding")
    return p


def collect(config_path, show_list: bool = False) -> Collected:
    """The sweep without printing: (report, items, lines, code)."""
    from apagent.filing import list_existing
    from apagent.io.files import FileBusyError, LocalFileStore, OutsideRootError
    from apagent.io.tracker import TrackerError, read_tracker
    from apagent.rules import load_companies, load_naming
    from apagent.sweep import sweep
    from apagent.sweep_rules import load_sweep_rules

    lines: list[str] = []
    cfg = load_config(config_path)
    companies = load_companies()
    ap_store = LocalFileStore(cfg.sandbox_root, make_folders=False)
    try:
        tracker = read_tracker(cfg.tracker_path, companies)
        existing = list_existing(ap_store, companies)
    except (OutsideRootError, FileBusyError, OSError, TrackerError) as exc:
        lines.append(f"Something could not be read just now ({type(exc).__name__}: {exc}). "
                     "Try again.")
        return Collected(None, (), lines, 1)
    for folder in existing.missing:
        lines.append(f"Note: this folder is not there: {folder}")

    report = sweep(tracker.rows, existing.files, companies, load_naming(), load_sweep_rules())
    lines.append(f"Tracker: {tracker.modified:%Y-%m-%d %H:%M}, {len(tracker.rows)} rows; "
                 f"{report.files_checked} PDFs in the folders")
    lines.append(f"In the right place: {report.in_place}; waiting for their move: "
                 f"{report.waiting}")
    lines.append(f"Findings for a person: {len(report.items)}")
    for kind, n in sorted(Counter(i.kind for i in report.items).items()):
        lines.append(f"  {kind}: {n}")
    lines.append("Only counted: "
                 f"N/A rows {report.rows_left_alone}, "
                 f"Recorded or Paid rows with no PDF {report.closed_rows_without_file}, "
                 f"Vendors' Files PDFs with no row {report.vendor_files_without_row}, "
                 f"Legacy paid rows (month folder not checked) "
                 f"{report.paid_month_not_checked_legacy}, "
                 f"paid rows with no invoice date {report.paid_month_not_checked_no_date}, "
                 f"Recorded card purchases already in their vendor folder "
                 f"{report.recorded_in_vendor_files}, "
                 f"rows with an unknown status {report.rows_unknown_status}, "
                 f"rows with no company or File Name {report.rows_unusable}")
    if show_list:
        for i in report.items:
            lines.append(f"  [{i.kind}] {i.company or '-'} {i.subject}: {i.text}")
    return Collected(report, tuple(report.items), lines, 0)


def run(args: argparse.Namespace) -> int:
    collected = collect(args.config, args.list)
    for line in collected.lines:
        print(line)
    return collected.code
