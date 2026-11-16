"""``apagent review``: build the review workbook (trial) or write it (``--write``)."""

from __future__ import annotations

import argparse
from datetime import date, datetime

from apagent.config import load_config
from apagent.io.files import FileBusyError
from apagent.io.review_book import (
    ReviewFileExistsError,
    ReviewFolderMissingError,
    write_review,
)
from apagent.review_rules import load_review
from apagent.review_run import ReviewInputError, run_review


def add_parser(subparsers) -> argparse.ArgumentParser:
    parser = subparsers.add_parser(
        "review",
        help="build the review workbook (New Rows, Updates, Variances, For You, Chase List, "
        "Run Log). A trial run prints the number of rows per sheet; --write creates a new "
        "workbook file in the Automation folder (never overwrites; the tracker is only read; "
        "it runs triage and read first, which write question files)",
    )
    parser.add_argument("--write", action="store_true",
                        help="WRITES a new workbook file named with today's date and time")
    parser.add_argument("--today", type=date.fromisoformat, default=None,
                        help="the day the exports must be from, YYYY-MM-DD (default: today)")
    return parser


def run(args: argparse.Namespace) -> int:
    today = args.today or date.today()
    try:
        book = run_review(args.config, today)
    except ReviewInputError as exc:
        print(f"REFUSED: {exc}")
        return 1
    except FileBusyError as exc:
        print(f"A file is busy or not synced yet ({exc}); try again.")
        return 1
    print("Review workbook:")
    for sheet in book.sheets:
        print(f"  {sheet.name}: {len(sheet.rows)} rows")
    if not args.write:
        print("TRIAL RUN: no workbook was written. Add --write to create it. (Question files "
              "may have been written into _agent, as `apagent file` does.)")
        return 0
    cfg = load_config(args.config)
    try:
        path = write_review(book, load_review().formats, cfg.review_workbook_path,
                            datetime.now())
    except ReviewFileExistsError as exc:
        print(f"REFUSED: this file already exists, nothing was written: {exc}")
        return 1
    except ReviewFolderMissingError as exc:
        print(f"REFUSED: the folder is not there, nothing was written: {exc}")
        return 1
    print(f"Written: {path}")
    return 0
