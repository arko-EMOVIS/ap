"""Entry script for the PyInstaller builds (the same as ``python -m ap``)."""

from ap.__main__ import main

if __name__ == "__main__":
    raise SystemExit(main())
