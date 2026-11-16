"""``apagent stamp``: print the SAP numbers on the PDFs (plan §4.1 #10-12).

Without ``--write`` it is a trial run: it reads the tracker and the PDFs, builds and
checks every stamp in memory and prints what would be stamped and what needs a person.
It changes nothing. ``--write`` stamps; ``--list`` adds one line per PDF.

The tracker is only read (never saved). Every PDF it stamps is kept untouched first in
the program's state folder (``stamp_backups``), and the change goes through the ledger.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from apagent.config import DEFAULT_CONFIG
from apagent.report import Collected


def add_parser(subparsers: argparse._SubParsersAction) -> argparse.ArgumentParser:
    stamp = subparsers.add_parser(
        "stamp",
        help="TRIAL RUN: show which PDFs get the SAP document / payment number stamp and "
        "what needs a person; changes nothing. With --write it stamps the PDFs (the only "
        "thing the program overwrites; the original is kept first)",
    )
    stamp.add_argument("--write", action="store_true",
                       help="really stamp the PDFs (default: a trial run that changes nothing)")
    stamp.add_argument("--list", action="store_true", help="also list one line per PDF")
    return stamp


def report_lines(plan, report, *, show_list: bool) -> list[str]:
    """The text the command prints, in plain words."""
    lines: list[str] = []
    if report.stopped:
        lines.append(f"THE RUN STOPPED EARLY: {report.stopped}")
    invoice = sum(1 for j in plan.jobs if j.kind == "invoice")
    payment = len(plan.jobs) - invoice
    lines.append(f"Rows with an SAP Doc #: {len(plan.jobs) + len(plan.items) + plan.already}")
    lines.append(f"  {plan.already:>4}  already carry the stamp the tracker calls for")
    lines.append(f"  {invoice:>4}  need the invoice stamp (SAP 5500...)")
    lines.append(f"  {payment:>4}  need the payment number added (1500...)")
    lines.append(f"  {len(plan.items):>4}  not stamped: a person has to look (listed below)")
    lines.append(f"  {plan.not_applicable:>4}  rows without an SAP Doc # (never stamped)")
    if report.tmp_files:
        lines.append(
            f"{report.tmp_files} scratch files sit in the program's stamp_tmp folder (the "
            "program never deletes a file): a person can clear that folder."
        )
    if report.results:
        done = [r for r in report.results if r.outcome in ("stamped", "recovered")]
        ok = [r for r in report.results if r.outcome == "would_stamp"]
        bad = [r for r in report.results if r.outcome == "not_stamped"]
        if report.write:
            lines.append(f"Stamped: {len(done)}; stopped on the way: {len(bad)}")
        else:
            lines.append(f"Checked in memory: {len(ok)} would be stamped, {len(bad)} would fail")
    if show_list:
        lines.append("")
        for r in report.results:
            lines.append(f"  {r.job.kind:<8} {r.outcome:<12} {r.job.path}  ({r.detail})")
    items = list(plan.items) + list(report.items)
    if items:
        lines.append("")
        lines.append("For a person:")
        for it in items:
            where = f" [{it.path}]" if it.path else ""
            lines.append(f"  - {it.subject}: {it.text}{where}")
    return lines


def collect(config_path: Path, write: bool, show_list: bool = False) -> Collected:
    """The stamp step without printing: (report, items, lines, code).

    ``report`` is ``(plan, StampReport)``, or None when the step could not start. ``items`` are
    the PDFs a person has to look at. ``write=False`` is the trial run (nothing is changed)."""
    from apagent.config import load_config
    from apagent.filing import list_existing
    from apagent.io.files import FileBusyError, LocalFileStore, OutsideRootError
    from apagent.io.stamp_files import NotAPdfError, read_pdf_file
    from apagent.io.tracker import read_tracker
    from apagent.ledger import Ledger, LedgerCorruptError, LedgerUnavailableError
    from apagent.rules import load_companies, load_naming
    from apagent.stamp import plan_stamps, seen_file, stamp_files, wanted_paths
    from apagent.stamp_rules import load_stamp_rules

    lines: list[str] = []
    cfg = load_config(config_path)
    companies, naming, rules = load_companies(), load_naming(), load_stamp_rules()
    agent_store = LocalFileStore(cfg.agent_state_dir)
    ap_store = LocalFileStore(cfg.sandbox_root, make_folders=False)
    try:
        rows = read_tracker(cfg.tracker_path, companies).rows
        existing = list_existing(ap_store, companies)
        ledger = Ledger(agent_store) if write else None
    except (OutsideRootError, FileBusyError) as exc:
        lines.append(f"The tracker or a folder could not be read just now ({type(exc).__name__}: "
                     f"{exc}); nothing was stamped. Try again.")
        return Collected(None, (), lines, 1)
    except (LedgerUnavailableError, LedgerCorruptError) as exc:
        lines.append(f"The ledger could not be used ({exc}); nothing was stamped. A person needs "
                     "to look at the ledger in the _agent folder.")
        return Collected(None, (), lines, 1)

    for folder in existing.missing:
        lines.append(f"This folder is not there (or is not a folder): {folder}")
    if existing.missing and write:
        lines.append("REAL RUN REFUSED: a PDF could be missed. Fix the above, or leave out "
                     "--write.")
        return Collected(None, (), lines, 1)

    seen = {}
    for path in wanted_paths(rows, existing.files, companies, naming):
        try:
            seen[path] = seen_file(
                path,
                read_pdf_file(cfg.sandbox_root, path, retries=rules.replace.retries,
                              wait=rules.replace.wait_seconds),
            )
        except (FileBusyError, NotAPdfError, OutsideRootError, OSError):
            continue  # the planner reports a PDF it was not shown (e.g. a cloud-only file)
    plan = plan_stamps(rows, existing.files, seen, companies, naming, rules)
    report = stamp_files(plan, cfg.sandbox_root, agent_store, ledger or Ledger(agent_store),
                         rules, write=write) if write else stamp_files(
        plan, cfg.sandbox_root, agent_store, _NoLedger(), rules, write=False
    )
    lines.append("REAL RUN: the PDFs below are stamped." if write else
                 "TRIAL RUN: nothing is changed. Add --write to stamp.")
    lines.extend(report_lines(plan, report, show_list=show_list))
    items = (*plan.items, *report.items)
    return Collected((plan, report), items, lines, 1 if report.stopped else 0)


def run(args: argparse.Namespace) -> int:
    from apagent.config import load_config
    from apagent.io.run_lock import RunLockedError, run_lock

    config_path = Path(getattr(args, "config", None) or DEFAULT_CONFIG)
    write = bool(getattr(args, "write", False))
    try:
        if write:  # one writer at a time; a trial run changes nothing and needs no lock
            with run_lock(load_config(config_path).agent_state_dir):
                collected = collect(config_path, write, bool(getattr(args, "list", False)))
        else:
            collected = collect(config_path, write, bool(getattr(args, "list", False)))
    except RunLockedError as exc:
        print(f"REFUSED: {exc}")
        return 1
    for line in collected.lines:
        print(line)
    return collected.code


class _NoLedger:
    """A trial run never touches the ledger; this stands in so it need not exist."""

    def __getattr__(self, name: str):  # pragma: no cover - a trial must not call it
        raise AssertionError(f"a trial run must not use the ledger ({name})")
