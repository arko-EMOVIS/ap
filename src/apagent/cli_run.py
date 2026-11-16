"""``apagent run``: one working pass, from the inbox to the review workbook (plan §6.1)."""

from __future__ import annotations

import argparse
from datetime import date


def add_parser(subparsers) -> argparse.ArgumentParser:
    parser = subparsers.add_parser(
        "run",
        help="do one whole pass: collect emails, triage and read (stops when questions wait "
        "for an answer), check, file, stamp, plan the moves, sweep, build the review "
        "workbook and write a report. A trial run unless --write; even a trial run may write "
        "question files and the run record into _agent",
    )
    parser.add_argument("--write", action="store_true",
                        help="WRITES: copy new PDFs, stamp, write the batch files and the "
                        "review workbook, save the report (all as new files; nothing is "
                        "deleted or moved by the program)")
    parser.add_argument("--today", type=date.fromisoformat, default=None,
                        help="the day the exports must be from, YYYY-MM-DD (default: today)")
    return parser


def run(args: argparse.Namespace) -> int:
    from apagent.config import load_config
    from apagent.io.files import LocalFileStore
    from apagent.io.run_lock import run_lock
    from apagent.run import default_steps, run_all

    cfg = load_config(args.config)
    return run_all(
        args.config,
        args.today or date.today(),
        bool(args.write),
        default_steps(),
        LocalFileStore(cfg.agent_state_dir),
        lock=lambda: run_lock(cfg.agent_state_dir),
    )
