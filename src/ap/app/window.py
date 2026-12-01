"""Open the AP window with pywebview (AP_Design.md §3.3, §7).

- Frameless by default: Orion's title bar is the window's title bar. Dragging uses pywebview's
  drag region (``.pywebview-drag-region``), only on the bar's empty space, never its buttons.
- ``framed=True`` is the fallback with Windows' own title bar; the page then hides Orion's
  window buttons (``app_info().frameless`` is false).
- ``ui/`` is served by pywebview's own HTTP server on 127.0.0.1 and a random port. It serves
  only the static files; every piece of data goes through ``js_api``.

pywebview is imported only inside ``open_window`` so the tests need no GUI.
"""

from __future__ import annotations

import logging
import os
import sys
from datetime import date
from pathlib import Path
from typing import Any

from ap.app import services, workarea
from ap.app.bridge import Api

log = logging.getLogger(__name__)

TITLE = "AP"
MIN_SIZE = (1100, 700)
START_SIZE = (1600, 960)
DRAG_SELECTOR = ".pywebview-drag-region"


def ui_root() -> Path:
    """The folder holding ``index.html``: in a PyInstaller bundle, or in the repo."""
    bundle = getattr(sys, "_MEIPASS", None)
    candidates = []
    if bundle:
        candidates.append(Path(bundle) / "ui")
    candidates.append(Path(__file__).resolve().parents[3] / "ui")
    for c in candidates:
        if (c / "index.html").is_file():
            return c
    return candidates[-1]


def storage_dir() -> Path:
    """Where WebView2 keeps the page's own settings (the light or dark choice, pane widths).
    Per user, outside the repo and the data folders."""
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".local" / "share")
    return Path(base) / "AP" / "webview"


def window_options(*, framed: bool = False) -> dict[str, Any]:
    """The arguments for ``webview.create_window`` (without ``js_api``). Pure: tested."""
    width, height = START_SIZE
    return {
        "title": TITLE,
        "url": str(ui_root() / "index.html"),
        "width": width,
        "height": height,
        "min_size": MIN_SIZE,
        "frameless": not framed,
        "easy_drag": False,
        "text_select": True,  # Orion keeps chrome unselectable itself; content must select
        "zoomable": False,  # Ctrl+= and Ctrl+- belong to the PDF viewer
        "confirm_close": False,
        "maximized": False,
    }


# What pywebview's local server must send for these files. It guesses from Python's
# ``mimetypes``, which on Windows also reads the registry; on many PCs ``.mjs`` is missing or
# mapped to something else, and WebView2 then refuses PDF.js (a JavaScript module): "The Viewer
# Didn't Start". These are set after the registry is read, so they always win.
MIME_TYPES = {
    ".mjs": "text/javascript",
    ".js": "text/javascript",
    ".wasm": "application/wasm",
    ".css": "text/css",
    ".woff2": "font/woff2",
    ".json": "application/json",
    ".svg": "image/svg+xml",
}


def fix_mime_types() -> None:
    """Make the local server send PDF.js and the page's other files with their right types."""
    import mimetypes

    mimetypes.init()
    for ext, kind in MIME_TYPES.items():
        mimetypes.add_type(kind, ext)


# How many connections the local server keeps waiting. pywebview's server is Python's own
# (wsgiref), which queues 5; WebView2 asks for the page's ~35 files over several connections at
# once, and on Windows a full queue refuses the rest (ERR_CONNECTION_REFUSED): the page then
# starts without some of its scripts, a screen stays blank or does nothing. Seen with Edge in the
# end-to-end tests (tests/e2e) on the Windows runner, November 30, 2026.
SERVER_QUEUE = 128


def widen_server_queue() -> None:
    """Let the local server keep ``SERVER_QUEUE`` connections waiting (before it starts)."""
    from wsgiref.simple_server import WSGIServer

    if WSGIServer.request_queue_size < SERVER_QUEUE:
        WSGIServer.request_queue_size = SERVER_QUEUE


def start_options(*, debug: bool = False) -> dict[str, Any]:
    """The arguments for ``webview.start``. Pure: tested."""
    return {
        "http_server": True,  # pywebview's server: 127.0.0.1, random port, static files only
        "debug": debug,
        "private_mode": False,  # keep the page's localStorage (theme, widths) between runs
        "storage_path": str(storage_dir()),
    }


def open_window(*, framed: bool = False, debug: bool = False, demo: bool = False) -> int:
    """Open the window and block until it closes."""
    import webview  # lazily: needs a GUI

    from ap.app.events import wire_window_events

    webview.settings["DRAG_REGION_SELECTOR"] = DRAG_SELECTOR
    webview.settings["DRAG_REGION_DIRECT_TARGET_ONLY"] = True  # buttons in the bar never drag
    if demo:
        # Made-up data only: no config is read, no database is opened or created, no backup is made.
        api = Api(frameless=not framed, demo=True)
    else:
        config = services.find_config()  # none: the app runs without data
        store, notice = services.open_store(config)  # never creates a database
        backup_notice = services.daily_backup(config, store, date.today())
        notice = notice or backup_notice
        if notice:
            log.warning(notice)
        api = Api(frameless=not framed, config=config, store=store, notice=notice)
    window = webview.create_window(js_api=api, **window_options(framed=framed))
    api._attach(window)
    wire_window_events(window, api)
    workarea.wire(window, api)
    storage_dir().mkdir(parents=True, exist_ok=True)
    fix_mime_types()
    widen_server_queue()
    webview.start(**start_options(debug=debug))
    return 0
