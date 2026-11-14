"""Command line entry point: ``python -m apagent``."""

from __future__ import annotations

import argparse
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="apagent", description="AP Agent (Local Phase, Stage A)")
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG, help="path to local.toml")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("check", help="show which sandbox folders are present (read-only)")
    args = parser.parse_args(argv)
    if args.command == "check":
        return _check(args.config)
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
