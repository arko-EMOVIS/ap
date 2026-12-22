"""``python -m ap`` opens AP. ``--demo`` shows made-up data, ``--framed`` keeps Windows' own title
bar, ``--debug`` allows the web inspector."""

from __future__ import annotations

import argparse
from pathlib import Path


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="ap", description="Open AP.")
    p.add_argument("--demo", action="store_true", help="made-up data only")
    p.add_argument("--framed", action="store_true",
                   help="use Windows' own title bar instead of AP's (the fallback)")
    p.add_argument("--debug", action="store_true", help="allow the web inspector")
    # for the Windows build's smoke run: check the build works, open no window
    p.add_argument("--self-test", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--self-test-report", type=Path, help=argparse.SUPPRESS)
    return p


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    if args.self_test:
        from ap.app.selftest import run

        return run(report=args.self_test_report)
    from ap.app.window import open_window

    return open_window(framed=args.framed, debug=args.debug, demo=args.demo)


if __name__ == "__main__":
    raise SystemExit(main())
