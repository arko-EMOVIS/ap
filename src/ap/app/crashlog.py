"""The log that is there when something goes wrong: ``%LOCALAPPDATA%\\AP\\logs``."""

from __future__ import annotations

import faulthandler
import io
import logging
import os
import sys
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path

LOG_NAME = "ap.log"
log = logging.getLogger("ap")


def local_dir() -> Path:
    """AP's own folder for this person: settings, cache, logs, the window's storage."""
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".local" / "share")
    return Path(base) / "AP"


def log_dir() -> Path:
    return local_dir() / "logs"


def setup(folder: Path | None = None) -> Path | None:
    """Write warnings and crashes to the log. Returns its path, or None when it cannot be written
    (AP still starts)."""
    # the windowed exe has no console: anything that prints would fail without these
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, io.TextIOWrapper(open(os.devnull, "wb"), encoding="utf-8"))
    folder = folder or log_dir()
    try:
        folder.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(folder / LOG_NAME, maxBytes=1_000_000, backupCount=3,
                                      encoding="utf-8")
        crashes = open(folder / "crash.log", "a", encoding="utf-8")  # noqa: SIM115
    except OSError:
        return None
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    for old in [h for h in root.handlers if isinstance(h, RotatingFileHandler)]:
        root.removeHandler(old)
        old.close()
    root.addHandler(handler)
    faulthandler.enable(crashes)  # a crash below Python (WebView2, COM) leaves a trace too
    sys.excepthook = _uncaught
    threading.excepthook = lambda a: _uncaught(a.exc_type, a.exc_value, a.exc_traceback)
    return folder / LOG_NAME


def _uncaught(kind, value, trace) -> None:
    log.critical("Unexpected error", exc_info=(kind, value, trace))
