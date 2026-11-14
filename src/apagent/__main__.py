"""Command line entry point: ``python -m apagent``."""

from __future__ import annotations

import argparse
from datetime import date
from pathlib import Path

from apagent import __version__
from apagent.config import DEFAULT_CONFIG, load_config
from apagent.rules import load_companies


def _check(config_path: Path) -> int:
    """Read-only: show the folders the program expects and whether they exist."""
    cfg = load_config(config_path)
    rules = load_companies()
    rows: list[tuple[str, Path]] = [
        ("Sandbox root", cfg.sandbox_root),
        ("Tracker copy", cfg.tracker_path),
        ("Automation folder", cfg.automation_dir),
        ("00 Inbox", cfg.inbox_dir),
        ("SAP Exports", cfg.sap_exports_dir),
    ]
    for c in rules.company:
        ap = cfg.sandbox_root / c.folder / rules.folders.ap
        rows += [
            (f"{c.code} Not Recorded", ap / rules.folders.not_recorded),
            (f"{c.code} Awaiting Payment", ap / rules.folders.awaiting_payment),
            (f"{c.code} Vendors' Files", ap / rules.folders.vendor_files),
        ]
    missing = 0
    for label, path in rows:
        found = path.exists()
        missing += not found
        print(f"{'found  ' if found else 'MISSING'}  {label}")
    print(f"\nMode: {cfg.run.mode}. {missing} of {len(rows)} missing.")
    return 0


def _match(config_path: Path, today: date, show_all: bool) -> int:
    """Read-only: match the tracker's open rows to the exports; compare with the GR column."""
    from collections import Counter

    from apagent.io.export_files import load_exports
    from apagent.io.tracker import read_tracker
    from apagent.match_run import run_match
    from apagent.rules import RULES_DIR, load_export_rules, load_matching

    cfg = load_config(config_path)
    companies = load_companies()
    exports = load_exports(cfg.sap_exports_dir, load_export_rules(), companies)
    tracker = read_tracker(cfg.tracker_path, companies)
    rules_text = (RULES_DIR / "exception.md").read_text(encoding="utf-8")
    run = run_match(tracker.rows, exports, companies, load_matching(), today, rules_text)

    print(f"Tracker: {cfg.tracker_path.name}, saved {tracker.modified:%Y-%m-%d %H:%M}, "
          f"{len(tracker.rows)} rows")
    for f in exports.files:
        print(f"Export:  {f.file_name}, saved {f.modified:%Y-%m-%d %H:%M}: {f.rows_read} rows, "
              f"{f.rows_kept} of our companies, {f.duplicates_dropped} duplicates dropped, "
              f"{len(f.rejected)} rejected")
    for problem in exports.problems:
        print(f"PROBLEM: {problem}")
    if not run.fresh:
        print(f"The exports are not all from {today:%Y-%m-%d}: NO GR calls were made.")
    if run.not_matched:
        print(f"Open rows without a company or amount (not matched): {list(run.not_matched)}")

    print(f"\n{len(run.compared)} open rows. Team GR -> program GR:")
    table = Counter((c.team_gr or "(blank)", c.result.gr, c.verdict) for c in run.compared)
    for (team, ours, verdict), n in sorted(table.items()):
        print(f"  {n:4d}  {team:8s} -> {ours:8s} {verdict}")
    print(f"  {sum(c.has_question for c in run.compared):4d}  rows would get a question "
          f"for Claude (a PO suggestion)")

    order = ["new yes", "stricter", "differs", "for review", "same"]
    for c in sorted(run.compared, key=lambda c: (order.index(c.verdict), c.row.row)):
        if c.verdict == "same" and not show_all:
            continue
        r, res = c.row, c.result
        print(f"\n[{c.verdict}] row {r.row}: {r.vendor_name}, invoice {r.invoice_number}, "
              f"{r.invoice_date}, {r.currency} {r.amount}, PR/PO {r.pr_po}")
        print(f"    team GR {c.team_gr or '(blank)'} -> program GR {res.gr}"
              + (f", variance {res.variance}" if res.variance is not None else "")
              + (", NEW PO NEEDED" if res.new_po_needed else ""))
        for p in res.pos:
            if p.open_gr is not None:
                print(f"    PO {p.po}: open GR {p.open_gr}, older invoices take "
                      f"{p.taken_by_older}, left to invoice {p.funds_left}")
        for reason in res.reasons:
            print(f"    - {reason}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="apagent", description="AP Agent (Local Phase, Stage A)")
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG, help="path to local.toml")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("check", help="show which sandbox folders are present (read-only)")
    match = sub.add_parser(
        "match",
        help="match the tracker's open rows to the SAP exports and compare with the GR "
        "column (read-only, writes nothing)",
    )
    match.add_argument("--today", type=date.fromisoformat, default=None,
                       help="the day the exports must be from, YYYY-MM-DD (default: today)")
    match.add_argument("--all", action="store_true", help="also list the rows that agree")
    args = parser.parse_args(argv)
    if args.command == "check":
        return _check(args.config)
    if args.command == "match":
        return _match(args.config, args.today or date.today(), args.all)
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
