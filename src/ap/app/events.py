"""Python to page: ``AP.emit(name, payload)`` run in the window.

The events are ``progress``, ``snapshot``, ``refresh_failed``, ``reminder_progress``,
``taxes`` (PDFs read in the background), ``new_invoices`` (emails read in the background) and
``window``.
"""

from __future__ import annotations

import json
import logging
from typing import Any

log = logging.getLogger(__name__)


def emit_script(name: str, payload: Any = None) -> str:
    """The JavaScript that raises event ``name`` on the page. Both parts are JSON-encoded,
    so no text from Python can break out of the call."""
    return f"window.AP && AP.emit({json.dumps(name)}, {json.dumps(payload)});"


def emit(window: Any, name: str, payload: Any = None) -> None:
    """Raise an event on the page; a window that is closing is ignored."""
    script = emit_script(name, payload)  # outside the try: a payload that is not JSON is a bug
    try:
        window.evaluate_js(script)
    except Exception:  # the window may be gone; events are best effort
        log.debug("Event %s did not reach the page", name, exc_info=True)


def window_state(*, maximized: bool, focused: bool = True, fullscreen: bool = False) -> dict:
    return {"maximized": maximized, "focused": focused, "fullscreen": fullscreen}


def wire_window_events(window: Any, api: Any) -> None:
    """Tell the page when the window is maximized, restored or minimized, and keep the bridge's
    idea of "maximized" in step (Windows' own snap and double-click change it too)."""
    state = {"maximized": False}

    def changed(maximized: bool | None, focused: bool = True) -> None:
        if maximized is not None:
            state["maximized"] = maximized
            remember = getattr(api, "_set_maximized", None)
            if remember:
                remember(maximized)
        emit(window, "window", window_state(maximized=state["maximized"], focused=focused))

    def on_maximized() -> None:
        changed(True)

    def on_restored() -> None:
        changed(False)

    def on_minimized() -> None:
        changed(None, focused=False)

    window.events.maximized += on_maximized
    window.events.restored += on_restored
    window.events.minimized += on_minimized
