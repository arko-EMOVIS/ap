"""``python -m ap.app`` opens the AP window (``--framed`` keeps Windows' own title bar)."""

from __future__ import annotations

import argparse

from ap.app.window import open_window


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m ap.app", description="Open the AP window")
    parser.add_argument("--framed", action="store_true",
                        help="use Windows' own title bar instead of AP's (the fallback)")
    parser.add_argument("--debug", action="store_true", help="allow the web inspector")
    args = parser.parse_args(argv)
    return open_window(framed=args.framed, debug=args.debug)


if __name__ == "__main__":
    raise SystemExit(main())
