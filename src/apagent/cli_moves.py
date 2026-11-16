"""``apagent moves``: plan the moves and write the batch files a person runs.

Without ``--write`` it is a trial: it prints what would move and writes nothing.
``--write`` writes one new batch file per company that has moves (never over an
existing file). The program itself moves nothing (CLAUDE.md hard rule 2).
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NamedTuple

from apagent.filing import ExistingFile, list_existing
from apagent.io.files import FileBusyError, FileStore, LocalFileStore, OutsideRootError
from apagent.io.tracker import TrackerRow
from apagent.ledger import Ledger, LedgerCorruptError, LedgerUnavailableError
from apagent.moves import (
    BatchReport,
    MovePlan,
    log_items,
    log_unreported,
    plan_moves,
    read_log_full,
    ticks_from_ns,
    with_signatures,
    write_batches,
)
from apagent.moves_rules import MoveRules
from apagent.naming import UnsafeNameError, safe_name
from apagent.report import Collected
from apagent.review_items import ForYouItem
from apagent.rules import CompanyRules, NamingRules
from apagent.stamp import StampInfo

DEFAULT_CONFIG = Path("config/local.toml")


def add_parser(subparsers: Any) -> argparse.ArgumentParser:
    parser = subparsers.add_parser(
        "moves",
        help="plan the moves of stamped PDFs and write the batch files a person runs "
        "(trial run unless --write; the program moves nothing itself)",
    )
    parser.add_argument(
        "--write",
        action="store_true",
        help="write one new batch file per company that has moves (never over an old one)",
    )
    parser.add_argument("--list", action="store_true", help="also list one line per move")
    return parser


def _candidate_stems(rows: Sequence[TrackerRow], naming: NamingRules, rules: MoveRules) -> set[str]:
    wanted = {rules.recorded_status.casefold(), rules.paid_status.casefold()}
    out: set[str] = set()
    for row in rows:
        if (row.status or "").strip().casefold() in wanted and (row.sap_doc or "").strip():
            if row.file_name and row.file_name.strip():
                try:
                    out.add(safe_name(row.file_name, naming).casefold())
                except UnsafeNameError:
                    continue
    return out


def file_signature(ap_store: FileStore, path: str) -> tuple[int, int] | None:
    """A read-only look at a file: (size, modified time in .NET ticks), or None when the
    store has no folder on disk or the file cannot be looked at."""
    root = getattr(ap_store, "root", None)
    if root is None:
        return None
    full = os.path.normpath(os.path.join(str(root), *path.split("/")))
    if sys.platform == "win32" and not full.startswith("\\\\"):
        full = "\\\\?\\" + full  # long paths
    try:
        st = os.stat(full)
    except OSError:
        return None
    return st.st_size, ticks_from_ns(st.st_mtime_ns)


def read_stamps(
    files: Sequence[ExistingFile],
    rows: Sequence[TrackerRow],
    ap_store: FileStore,
    naming: NamingRules,
    rules: MoveRules,
    reader: Callable[[bytes], StampInfo],
    signatures: dict[str, tuple[int, int]] | None = None,
) -> dict[str, StampInfo]:
    """Read the stamp of every PDF in Not Recorded or Awaiting Payment that a Recorded or
    Paid row names. A PDF that cannot be read gets ``readable=False``: it is never a crash."""
    wanted = _candidate_stems(rows, naming, rules)
    out: dict[str, StampInfo] = {}
    for f in files:
        if f.folder == "vendor_files" or f.name[:-4].casefold() not in wanted:
            continue
        if signatures is not None:  # looked at before the bytes are read
            seen = file_signature(ap_store, f.path)
            if seen is not None:
                signatures[f.path] = seen
        try:
            data = ap_store.read_bytes(f.path)
            out[f.path] = reader(data) if data else StampInfo(readable=False)
        except Exception:  # locked, still in the cloud, damaged: "cannot read", not a crash
            out[f.path] = StampInfo(readable=False)
    return out


def _print_plan(plan: MovePlan, items: Sequence[ForYouItem], show_list: bool, out: Any) -> None:
    out(f"Moves planned: {len(plan.moves)}")
    for code in sorted({m.company for m in plan.moves}):
        mine = plan.moves_for(code)
        rec = sum(1 for m in mine if m.reason == "recorded")
        out(
            f"  {code}: {len(mine)} (to Awaiting Payment: {rec}; "
            f"to the vendor's folder: {len(mine) - rec})"
        )
    if show_list:
        for m in plan.moves:
            out(f"  {m.company}  {m.reason:8s}  {m.name}  ->  {m.target.rpartition('/')[0]}")
    if plan.waiting_for_stamp:
        out(f"Waiting for the stamp first: {plan.waiting_for_stamp}")
    if plan.already_done:
        out(f"Already where they belong: {plan.already_done}")
    if plan.left_alone:
        out(
            f"Left alone (paid by someone else, or the paid details are not complete): "
            f"{plan.left_alone}"
        )
    if plan.without_sap_doc:
        out(
            f"Recorded or Paid rows with no SAP Doc # (the old rows; no move): "
            f"{plan.without_sap_doc}"
        )
    if items:
        out("")
        out(f"For a person ({len(items)}):")
        for i in items:
            out(f"  [{i.kind}] {i.text}")


def _print_report(report: BatchReport, out: Any) -> None:
    if report.stopped:
        out(f"THE RUN STOPPED EARLY: {report.stopped}")
    for r in report.results:
        out(f"  {r.company}  {r.moves} move(s): {r.outcome.replace('_', ' ')}: {r.detail}")


class Executed(NamedTuple):
    """The result of ``execute_plan``: the exit code, the plan (None if it never got that far),
    the batch-file report (None in a trial run or when it stopped before writing) and the
    items for a person (the plan's, plus what the last batch files left in their logs)."""

    code: int
    plan: MovePlan | None
    batches: BatchReport | None
    items: tuple[ForYouItem, ...]


def execute(*args: Any, **kwargs: Any) -> int:
    """Plan the moves and (with ``write``) write the batch files; prints through ``out``.
    Returns the exit code."""
    return execute_plan(*args, **kwargs).code


def execute_plan(
    rows: Sequence[TrackerRow],
    ap_store: FileStore,
    agent_store: FileStore,
    companies: CompanyRules,
    naming: NamingRules,
    rules: MoveRules,
    *,
    read_stamp: Callable[[bytes], StampInfo],
    build_directory: Callable[..., Any],
    list_vendor_folders: Callable[..., Any],
    load_approvals: Callable[..., Any],
    now: datetime,
    write: bool,
    show_list: bool,
    out: Callable[[str], None] = print,
) -> Executed:
    try:
        existing = list_existing(ap_store, companies)
    except (OutsideRootError, FileBusyError) as exc:
        out(
            f"A folder could not be listed just now ({type(exc).__name__}: {exc}); nothing "
            "was written. Try again."
        )
        return Executed(1, None, None, ())
    for folder in existing.missing:
        out(f"This folder is not there (or is not a folder): {folder}")
    if existing.missing and write:
        out(
            "REAL RUN REFUSED: one of the twelve AP folders is missing, so the places of the "
            "PDFs are not certain. Nothing was written."
        )
        return Executed(1, None, None, ())

    signatures: dict[str, tuple[int, int]] = {}
    try:
        stamps = read_stamps(existing.files, rows, ap_store, naming, rules, read_stamp, signatures)
        approvals, approval_problems = load_approvals(agent_store)
        for problem in approval_problems:
            out(f"Note: {problem}")
        directory = build_directory(
            rows, existing.files, list_vendor_folders(ap_store, companies), approvals
        )
    except (OutsideRootError, FileBusyError, OSError) as exc:  # PermissionError is an OSError
        out(
            f"A folder or file could not be read just now ({type(exc).__name__}: {exc}); "
            "nothing was written. Try again."
        )
        return Executed(1, None, None, ())
    plan = plan_moves(rows, existing.files, directory, stamps, companies, naming, rules)
    plan = with_signatures(plan, signatures.get)

    items = list(plan.items)
    not_reported = 0
    for company in companies.company:  # what the last batch files left in their logs
        base = f"{company.folder}/{companies.folders.ap}"
        log_path = f"{base}/{rules.log_name}"
        try:
            if ap_store.exists(log_path):
                text = ap_store.read_bytes(log_path).decode("utf-8", errors="replace")
                read = read_log_full(text, base)
                items.extend(log_items(read.entries, existing.files, read.unreadable, plan.moves))
                not_reported += log_unreported(read.entries, existing.files, plan.moves)
        except (FileBusyError, OSError):
            out(f"The moves log of {company.code} could not be read just now.")

    out(
        "REAL RUN: batch files are written (nothing is moved by the program)."
        if write
        else "TRIAL RUN: nothing is written. Add --write to write the batch files."
    )
    out(f"PDFs in the companies' AP folders: {len(existing.files)}")
    _print_plan(plan, items, show_list, out)
    if not_reported:
        out(
            f"Not shown: {not_reported} skipped or failed move(s) in the logs that this run "
            "does not plan any more."
        )

    try:
        ledger = Ledger(agent_store) if write else None
    except (LedgerUnavailableError, LedgerCorruptError) as exc:
        out(f"The ledger could not be used ({exc}); nothing was written.")
        return Executed(1, plan, None, tuple(items))
    if write and ledger is not None:
        report = write_batches(plan, ap_store, ledger, companies, now, True, rules)
        out("")
        _print_report(report, out)
        if report.results:
            out(
                "A person double-clicks each batch file after reviewing; it moves the PDFs "
                "and writes a log next to itself."
            )
        return Executed(1 if report.stopped else 0, plan, report, tuple(items))
    return Executed(0, plan, None, tuple(items))


def collect(config_path: Path, write: bool, show_list: bool = False) -> Collected:
    """The moves step without printing: (report, items, lines, code).

    ``report`` is ``(plan, batch report)``: the batch report is None in a trial run or when
    nothing could be planned. ``write=False`` is the trial run (nothing is written)."""
    from apagent.config import load_config
    from apagent.io.tracker import read_tracker
    from apagent.moves_rules import load_moves_rules
    from apagent.rules import load_companies, load_naming
    from apagent.stamp import read_stamp
    from apagent.vendor_folders import (  # type: ignore[attr-defined]
        build_directory,
        list_vendor_folders,
        load_approvals,
    )

    lines: list[str] = []
    cfg = load_config(config_path)
    companies = load_companies()
    try:
        tracker = read_tracker(cfg.tracker_path, companies)
    except (FileBusyError, OSError) as exc:
        lines.append(f"The tracker could not be read just now ({type(exc).__name__}); try again.")
        return Collected(None, (), lines, 1)
    done = execute_plan(
        tracker.rows,
        # This store never makes a folder: only the batch file itself is ever created.
        LocalFileStore(cfg.sandbox_root, make_folders=False),
        LocalFileStore(cfg.agent_state_dir),
        companies,
        load_naming(),
        load_moves_rules(),
        read_stamp=read_stamp,
        build_directory=build_directory,
        list_vendor_folders=list_vendor_folders,
        load_approvals=load_approvals,
        now=datetime.now(UTC).replace(tzinfo=None, second=0, microsecond=0),  # UTC
        write=write,
        show_list=show_list,
        out=lines.append,
    )
    return Collected((done.plan, done.batches), done.items, lines, done.code)


def run(args: argparse.Namespace) -> int:
    from apagent.config import load_config
    from apagent.io.run_lock import RunLockedError, run_lock

    config_path = Path(getattr(args, "config", DEFAULT_CONFIG))
    write = bool(getattr(args, "write", False))
    show_list = bool(getattr(args, "list", False))
    try:
        if write:  # one writer at a time; a trial run writes nothing and needs no lock
            with run_lock(load_config(config_path).agent_state_dir):
                collected = collect(config_path, write, show_list)
        else:
            collected = collect(config_path, write, show_list)
    except RunLockedError as exc:
        print(f"REFUSED: {exc}")
        return 1
    for line in collected.lines:
        print(line)
    return collected.code
