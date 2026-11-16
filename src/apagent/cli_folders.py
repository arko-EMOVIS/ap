"""``apagent folders``: which vendor folder each vendor's paid invoices go to.

Read-only, except ``--approve``, which adds lines to ``vendor_folders.jsonl`` in the
program's own state folder. Nothing in the AP folders is touched.
"""

from __future__ import annotations

import argparse
from datetime import date

from apagent.config import load_config
from apagent.vendor_folders import (
    FolderDirectory,
    FolderMatch,
    approve,
    build_directory,
    list_vendor_folders,
    load_approvals,
    match_key,
)


def add_parser(subparsers) -> argparse.ArgumentParser:
    p = subparsers.add_parser(
        "folders",
        help="show which vendor folder each vendor's paid invoices go to (read-only); "
        "--approve records Arko's approval of a proposed folder",
    )
    p.add_argument("--list", action="store_true",
                   help="also list the vendors that need a decision, one line each")
    p.add_argument("--approve", nargs="+", metavar="KEY", default=[],
                   help="approve the proposed folder of these vendors; KEY is "
                   "<company>:<supplier id> as shown by --list (adds lines to the "
                   "program's own vendor_folders.jsonl, nothing else)")
    return p


def _resolve(directory: FolderDirectory, key: str) -> FolderMatch | None:
    company, _, rest = key.partition(":")
    if not rest:
        return None
    return directory.lookup(company.strip(), rest, rest)


def run(args: argparse.Namespace) -> int:
    from apagent.filing import list_existing
    from apagent.io.files import FileBusyError, LocalFileStore, OutsideRootError
    from apagent.io.tracker import TrackerError, read_tracker
    from apagent.rules import load_companies

    cfg = load_config(args.config)
    companies = load_companies()
    agent_store = LocalFileStore(cfg.agent_state_dir)
    ap_store = LocalFileStore(cfg.sandbox_root, make_folders=False)
    try:
        tracker = read_tracker(cfg.tracker_path, companies)
        existing = list_existing(ap_store, companies)
        folders = list_vendor_folders(ap_store, companies)
        approvals, problems = load_approvals(agent_store)
    except (OutsideRootError, FileBusyError, TrackerError) as exc:
        print(f"Something could not be read just now ({type(exc).__name__}: {exc}). Try again.")
        return 1
    for problem in problems:
        print(f"Note: {problem}.")

    directory = build_directory(tracker.rows, existing.files, folders, approvals)

    code = 0
    if args.approve:
        for key in args.approve:
            m = _resolve(directory, key)
            if m is None:
                print(f"{key}: no such vendor in the tracker (use <company>:<supplier id>).")
                code = 1
            elif m.how != "confirm":
                print(f"{key}: {m.vendor_name} has nothing to approve ({m.how}).")
                code = 1
            elif m.approved:
                print(f"{key}: {m.vendor_name} is already approved for '{m.folder}'.")
            elif approve(agent_store, m, date.today(), approvals):
                print(f"{key}: approved '{m.folder}' for {m.vendor_name}.")
            else:
                print(f"{key}: {m.vendor_name} was already approved for '{m.folder}'.")
        return code

    print(f"Tracker: {tracker.modified:%Y-%m-%d %H:%M}, {len(tracker.rows)} rows")
    for c in companies.company:
        mine = [m for m in directory.matches if m.company == c.code]
        counts = {
            h: sum(1 for m in mine if m.how == h) for h in ("exact", "history", "confirm", "none")
        }
        approved = sum(1 for m in mine if m.how == "confirm" and m.approved)
        print(f"{c.code}: {len(mine)} vendors: exact {counts['exact']}, history "
              f"{counts['history']}, confirm {counts['confirm']} (approved {approved}), "
              f"none {counts['none']}")
    if args.list:
        for m in directory.matches:
            if m.how == "none" or (m.how == "confirm" and not m.approved):
                proposed = f"proposed '{m.folder}'" if m.folder else "no folder"
                print(f"  {match_key(m)}  {m.how}  {m.vendor_name}: {proposed}. {m.detail}")
    return code
