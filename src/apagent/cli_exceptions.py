"""``apagent exceptions``: ask Claude for a PO suggestion on the rows the rules cannot settle.

Writes only question files into the agent folder (like ``triage`` and ``read``)
and reads the answer files. Nothing goes into the tracker or any PO column.
"""

from __future__ import annotations

import argparse
from datetime import date


def _day(text: str) -> date:
    return date.fromisoformat(text)


def add_parser(subparsers) -> argparse.ArgumentParser:
    p = subparsers.add_parser(
        "exceptions",
        help="write question files for the open rows whose PO is unclear, and read the "
        "answers (a suggestion for Agent Suggestion; writes only question files)",
    )
    p.add_argument("--today", type=_day, default=None,
                   help="the day the SAP exports must be from (YYYY-MM-DD; default today)")
    p.add_argument("--list", action="store_true", help="also list one line per row")
    return p


def run(args: argparse.Namespace) -> int:
    from apagent.exceptions_run import ask_exceptions
    from apagent.io.files import FileBusyError, OutsideRootError
    from apagent.io.tracker import TrackerError

    today = args.today or date.today()
    try:
        out = ask_exceptions(args.config, today)
    except (OutsideRootError, FileBusyError, OSError, TrackerError) as exc:
        print(f"Something could not be read just now ({type(exc).__name__}: {exc}). Try again.")
        return 1
    if out.stale:
        print(f"The exports are not all from {today:%Y-%m-%d}: no questions were written.")
        return 0
    print(f"Rows with a question: {len(out.cases) - out.no_shortlist}")
    print(f"  questions written now: {out.asked}")
    print(f"  answered: {len(out.suggestions)}")
    print(f"  waiting for an answer: {out.waiting}")
    print(f"  rejected answers: {len(out.rejected)}")
    for text in out.rejected:
        print(f"    {text}")
    print(f"Rows with nothing to suggest from (no open PO of this vendor): {out.no_shortlist}")
    if args.list:
        for case in out.cases:
            r = case.row
            if case.question is None:
                note = "nothing to suggest from"
            else:
                note = out.suggestions.get(case.key, "no usable answer yet")
            print(f"  row {r.row} {r.vendor_name} {r.invoice_number}: {note}")
    return 0
