"""``apagent folders``: which vendor folder each vendor's paid invoices go to.

Read-only, except ``--approve``, which adds lines to ``vendor_folders.jsonl`` in the
program's own state folder. Nothing in the AP folders is touched.
"""

from __future__ import annotations

import argparse
from datetime import date

from apagent.config import load_config
from apagent.report import Collected
from apagent.vendor_folders import (
    FolderDirectory,
    FolderMatch,
    approve,
    build_directory,
    folder_items,
    list_vendor_folders,
    load_approvals,
    match_key,
    resolve_folder,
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
    p.add_argument("--folder", metavar="NAME", default=None,
                   help="with --approve and ONE key: approve this existing folder under "
                   "the company's Vendors' Files instead of the proposed one (for a vendor "
                   "with no proposal, or to choose between folders)")
    return p


def _resolve(directory: FolderDirectory, key: str) -> FolderMatch | None:
    company, _, rest = key.partition(":")
    if not rest:
        return None
    return directory.lookup(company.strip(), rest, rest)


def run(args: argparse.Namespace) -> int:
    from apagent.io.files import FileBusyError, OutsideRootError
    from apagent.io.tracker import TrackerError

    try:
        return _run(args)
    except (OutsideRootError, FileBusyError, OSError, TrackerError) as exc:
        print(f"Something could not be read or written just now ({type(exc).__name__}: "
              f"{exc}). Try again; nothing else was changed.")
        return 1


def _run(args: argparse.Namespace) -> int:
    from apagent.filing import list_existing
    from apagent.io.files import LocalFileStore
    from apagent.io.tracker import read_tracker
    from apagent.rules import load_companies

    cfg = load_config(args.config)
    companies = load_companies()
    agent_store = LocalFileStore(cfg.agent_state_dir)
    ap_store = LocalFileStore(cfg.sandbox_root, make_folders=False)
    if not args.approve:
        collected = collect(args.config, args.list)
        for line in collected.lines:
            print(line)
        return collected.code
    tracker = read_tracker(cfg.tracker_path, companies)
    existing = list_existing(ap_store, companies)
    folders = list_vendor_folders(ap_store, companies)
    approvals, problems = load_approvals(agent_store)
    for problem in problems:
        print(f"Note: {problem}.")

    directory = build_directory(tracker.rows, existing.files, folders, approvals)

    code = 0
    if args.approve:
        if args.folder is not None and len(args.approve) != 1:
            print("--folder goes with exactly one KEY.")
            return 1
        for key in args.approve:
            m = _resolve(directory, key)
            if m is None:
                print(f"{key}: no such vendor in the tracker (use <company>:<supplier id>).")
                code = 1
                continue
            chosen = None
            if args.folder is not None:
                chosen = resolve_folder(args.folder, folders.get(m.company, ()))
                if chosen is None:
                    print(f"{key}: '{args.folder}' is not a folder directly under company "
                          f"{m.company}'s Vendors' Files (or the name fits two folders). "
                          "Nothing was approved.")
                    code = 1
                    continue
            elif m.how != "confirm" or m.folder is None:
                why = "no folder is proposed; use --folder NAME" if m.how in (
                    "confirm", "none") else f"nothing to approve ({m.how})"
                print(f"{key}: {m.vendor_name}: {why}.")
                code = 1
                continue
            elif m.approved:
                print(f"{key}: {m.vendor_name} is already approved for '{m.folder}'.")
                continue
            if m.how not in ("confirm", "none"):
                print(f"{key}: {m.vendor_name} has nothing to approve ({m.how}).")
                code = 1
            elif approve(agent_store, m, date.today(), approvals, folder=chosen):
                print(f"{key}: approved '{chosen or m.folder}' for {m.vendor_name}.")
            else:
                print(f"{key}: {m.vendor_name} was already approved for '{chosen or m.folder}'.")
        return code


def collect(config_path, show_list: bool = False) -> Collected:
    """The vendor-folder summary without printing: (report, items, lines, code).

    The report is the ``FolderDirectory``; the items are the vendors whose folder is not settled
    and who still have an open row. Read-only."""
    from apagent.filing import list_existing
    from apagent.io.files import FileBusyError, LocalFileStore, OutsideRootError
    from apagent.io.tracker import TrackerError, read_tracker
    from apagent.rules import load_companies

    lines: list[str] = []
    try:
        cfg = load_config(config_path)
        companies = load_companies()
        agent_store = LocalFileStore(cfg.agent_state_dir)
        ap_store = LocalFileStore(cfg.sandbox_root, make_folders=False)
        tracker = read_tracker(cfg.tracker_path, companies)
        existing = list_existing(ap_store, companies)
        folders = list_vendor_folders(ap_store, companies)
        approvals, problems = load_approvals(agent_store)
    except (OutsideRootError, FileBusyError, OSError, TrackerError) as exc:
        lines.append(f"Something could not be read or written just now ({type(exc).__name__}: "
                     f"{exc}). Try again; nothing else was changed.")
        return Collected(None, (), lines, 1)
    for problem in problems:
        lines.append(f"Note: {problem}.")
    directory = build_directory(tracker.rows, existing.files, folders, approvals)

    lines.append(f"Tracker: {tracker.modified:%Y-%m-%d %H:%M}, {len(tracker.rows)} rows")
    for c in companies.company:
        mine = [m for m in directory.matches if m.company == c.code]
        counts = {
            h: sum(1 for m in mine if m.how == h) for h in ("exact", "history", "confirm", "none")
        }
        approved = sum(1 for m in mine if m.how == "confirm" and m.approved)
        lines.append(f"{c.code}: {len(mine)} vendors: exact {counts['exact']}, history "
                     f"{counts['history']}, confirm {counts['confirm']} (approved {approved}), "
                     f"none {counts['none']}")
    if show_list:
        for m in directory.matches:
            if m.how == "none" or (m.how == "confirm" and not m.approved):
                proposed = f"proposed '{m.folder}'" if m.folder else "no folder proposed"
                lines.append(f"  {match_key(m)}  {m.how}  {m.vendor_name}: {proposed}. "
                             f"{m.detail}")
    return Collected(directory, folder_items(directory, tracker.rows), lines, 0)
