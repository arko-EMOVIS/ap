"""Python to page: ``AP.emit(name, payload)`` run in the window (AP_Design.md §7)."""

from __future__ import annotations

import json
from typing import Any


def emit_script(name: str, payload: Any = None) -> str:
    """The JavaScript that raises event ``name`` on the page. Both parts are JSON-encoded,
    so no text from Python can break out of the call."""
    return f"window.AP && AP.emit({json.dumps(name)}, {json.dumps(payload)});"


def emit(window: Any, name: str, payload: Any = None) -> None:
    """Raise an event on the page; a window that is closing is ignored."""
    try:
        window.evaluate_js(emit_script(name, payload))
    except Exception:  # the window may be gone; events are best effort
        pass


def window_state(*, maximized: bool, focused: bool = True, fullscreen: bool = False) -> dict:
    """The shape Orion's shell bridge reads (``onWindowState``)."""
    return {"focused": focused, "fullscreen": fullscreen, "maximized": maximized}


def wire_window_events(window: Any, api: Any) -> None:
    """Send ``window-state`` to the page when the window is maximized, restored or minimized,
    and keep the bridge's idea of "maximized" in step (Windows' own snap and double-click
    change it too)."""

    def on_maximized() -> None:
        api._set_maximized(True)
        emit(window, "window-state", window_state(maximized=True))

    def on_restored() -> None:
        api._set_maximized(False)
        emit(window, "window-state", window_state(maximized=False))

    def on_minimized() -> None:
        emit(window, "window-state", window_state(maximized=api._maximized, focused=False))

    window.events.maximized += on_maximized
    window.events.restored += on_restored
    window.events.minimized += on_minimized
