"""Open the AP window with pywebview.

- Orion's title bar is the window's title bar, on an ordinary Windows window (``nativeframe``), so
  dragging, snapping and double-click are Windows' own.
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
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ap.app import crashlog

log = logging.getLogger(__name__)

TITLE = "AP"
MIN_SIZE = (1100, 700)  # the smallest the page is designed for
START_SIZE = (1500, 940)
WEBVIEW2_KEYS = (
    r"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}",
    r"SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}",
)
NO_WEBVIEW2 = (
    "AP needs Microsoft Edge WebView2 to draw its window, and it is not on this computer.\n\n"
    'Install "WebView2 Runtime" from Microsoft (or ask IT to), then open AP again.'
)
WENT_BACK = "The new version of AP could not start, so the previous one is back. Open AP again."
FAILED = "AP could not start."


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
    """Where WebView2 keeps the page's own settings (the light or dark choice, pane widths)."""
    return crashlog.local_dir() / "webview"


def fit_size(screen: tuple[int, int] | None) -> dict[str, Any]:
    """The window's size for a screen with this much room (without the taskbar, in the pixels
    Windows scales). On a small screen AP starts maximized and may shrink below its usual
    minimum, so that nothing is cut off."""
    if not screen or screen[0] <= 0 or screen[1] <= 0:
        return {"width": START_SIZE[0], "height": START_SIZE[1], "min_size": MIN_SIZE,
                "maximized": False}
    width, height = (min(a, b) for a, b in zip(START_SIZE, screen, strict=True))
    smallest = tuple(min(a, b) for a, b in zip(MIN_SIZE, screen, strict=True))
    small = screen[0] <= START_SIZE[0] or screen[1] <= START_SIZE[1]
    return {"width": width, "height": height, "min_size": smallest, "maximized": small}


def main_screen(webview: Any) -> Any:
    """The main screen is the one whose corner is 0, 0; Windows lists them in any order."""
    try:
        screens = list(webview.screens)
        return next((s for s in screens if (s.x, s.y) == (0, 0)), screens[0])
    except Exception:
        log.warning("Could not read the screens", exc_info=True)
        return None


def _process_scale() -> float:
    """How many of the pixels Windows tells AP go in one of ``create_window``'s. While AP has not
    said that it scales itself, Windows scales for it and this is 1 on every screen."""
    if sys.platform != "win32":
        return 1.0
    import ctypes  # pragma: no cover - needs Windows

    return ctypes.windll.user32.GetDpiForSystem() / 96  # pragma: no cover


def screen_room(
    screen: Any, scale: Callable[[], float] = _process_scale
) -> tuple[int, int] | None:
    """The screen's working area, in the units ``create_window`` takes. (pywebview's own
    ``screen.scale`` is no help: it is 1.5 on a 150% screen whose area is in these units already.)
    """
    if screen is None:
        return None
    try:
        area = getattr(screen, "frame", None)
        if area is not None and hasattr(area, "Width"):  # WinForms working area
            return int(area.Width / scale()), int(area.Height / scale())
        return int(screen.width), int(screen.height)
    except Exception:
        log.warning("Could not read the screen size", exc_info=True)
        return None


def window_options(*, screen: tuple[int, int] | None = None) -> dict[str, Any]:
    """The arguments for ``webview.create_window`` (without ``js_api``). Pure: tested."""
    return {
        "title": TITLE,
        "url": str(ui_root() / "index.html"),
        **fit_size(screen),
        "frameless": False,  # a real frame; nativeframe gives its title bar to the page
        "text_select": True,  # Orion keeps chrome unselectable itself; content must select
        "zoomable": False,  # Ctrl+= and Ctrl+- belong to the PDF viewer
        "confirm_close": False,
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


def start_options(*, debug: bool = False, platform: str | None = None) -> dict[str, Any]:
    """The arguments for ``webview.start``. Pure: tested."""
    options: dict[str, Any] = {
        "http_server": True,  # pywebview's server: 127.0.0.1, random port, static files only
        "debug": debug,
        "private_mode": False,  # keep the page's localStorage (theme, widths) between runs
        "storage_path": str(storage_dir()),
    }
    if (platform or sys.platform) == "win32":
        options["gui"] = "edgechromium"  # never the old Internet Explorer engine
    return options


def webview2_version(read: Callable[[str, str], str] | None = None) -> str | None:
    """The installed WebView2 Runtime, or None. ``read(hive, key)`` reads the ``pv`` value."""
    if read is None:  # pragma: no cover - needs Windows
        import winreg

        def read(hive: str, key: str) -> str:
            with winreg.OpenKey(getattr(winreg, hive), key) as handle:
                return winreg.QueryValueEx(handle, "pv")[0]

    for hive in ("HKEY_LOCAL_MACHINE", "HKEY_CURRENT_USER"):
        for key in WEBVIEW2_KEYS:
            try:
                version = read(hive, key)
            except OSError:
                continue
            if version and version != "0.0.0.0":
                return version
    return None


def tell(text: str) -> None:
    """A plain message box: for the problems that happen before there is a window."""
    if sys.platform == "win32":  # pragma: no cover - needs Windows
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, text, TITLE, 0x30)  # warning icon
    else:
        print(text, file=sys.stderr)


def finish(
    at_work: Callable[[], set[str]],
    *,
    others: Callable[[], list[Any]] | None = None,
    leave: Callable[[int], None] = os._exit,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """After the window closed: let Python finish what it is saving, then really end.

    pywebview's threads can wait for ever for an answer from a page that is gone, and Python does
    not end while they do: AP would stay running unseen, and the next start would only ask that
    one to come forward. Stamping gets ten minutes (it moves files), anything else one."""
    if others is None:
        def others() -> list[Any]:
            me = threading.current_thread()
            return [t for t in threading.enumerate() if t is not me and not t.daemon]

    start = quiet = clock()
    while others():
        now, names = clock(), at_work()
        if names:
            quiet = now
        slow = {"stamp", "move_pdfs", "rename_pdf", "undo_act", "undo_batch"} & set(names)
        if now - quiet > 3 or now - start > (600 if slow else 60):
            log.warning("AP ended with threads still waiting (%s)", ", ".join(names) or "no work")
            logging.shutdown()
            leave(0)
            return
        sleep(0.1)


def _went_back() -> bool:
    """A new version that cannot start gives its place back to the one before it."""
    from ap.app.bridge import _build_info
    from ap.updates import go_back, portable_exe

    try:
        return go_back(crashlog.local_dir() / "updates", portable_exe(), _build_info()["build"])
    except Exception:
        log.exception("Going back failed")
        return False


def open_window(*, framed: bool = False, debug: bool = False, demo: bool = False) -> int:
    """Open the window and block until it closes."""
    from ap.app.instance import SingleInstance

    log_file = crashlog.setup()
    # one name for both: the demo can switch to the real data, and the other way round
    one = SingleInstance("AP")
    try:
        return _open(one, framed=framed, debug=debug, demo=demo)
    except Exception:
        log.critical("AP could not start", exc_info=True)
        one.release()  # the message says to open AP again
        if _went_back():
            tell(WENT_BACK)
            return 1
        tell(f"{FAILED}\n\nThe details are in {log_file}." if log_file else FAILED)
        return 1


def _open(one: Any, *, framed: bool, debug: bool, demo: bool) -> int:
    if not one.first():
        one.ask_to_show()
        return 0
    if sys.platform == "win32" and not webview2_version():  # pragma: no cover - needs Windows
        log.error("WebView2 Runtime not found")
        tell(NO_WEBVIEW2)
        return 1

    import webview  # lazily: needs a GUI

    from ap.app import nativeframe
    from ap.app.bridge import Api
    from ap.app.bridge_base import at_work
    from ap.app.events import wire_window_events

    api = Api(frameless=not framed, demo=demo)
    screen = main_screen(webview)
    window = webview.create_window(
        js_api=api, screen=screen, **window_options(screen=screen_room(screen)))
    api._attach(window)
    wire_window_events(window, api)
    nativeframe.prepare(api._set_frameless, framed=framed, alive=api._page_is_alive)
    one.listen(lambda: one.bring_forward(window))
    storage_dir().mkdir(parents=True, exist_ok=True)
    fix_mime_types()
    widen_server_queue()
    webview.start(**start_options(debug=debug))
    api._close()

    def end() -> None:  # nothing is being saved any more
        api._updates.finish(one.release, tell)

    def leave(code: int) -> None:
        end()
        os._exit(code)

    finish(at_work, leave=leave)
    end()
    return 0
