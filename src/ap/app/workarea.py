"""Keep a frameless window from covering the Windows taskbar when it is maximized.

A borderless WinForms form that is maximized fills the whole monitor, taskbar included. Windows asks
the form for its maximized size and position (WM_GETMINMAXINFO), and WinForms answers from
``Form.MaximizedBounds``. The position is relative to the monitor's top-left corner, so on a second
monitor it is still the small offset of the working area inside that monitor, never its desktop
coordinates. This module keeps ``MaximizedBounds`` equal to the working area (the monitor minus
the taskbar) of the monitor the window is on. It also makes Windows' own Win+Up and snap respect
the taskbar.

Everything here is best effort: any failure is logged and the window opens and maximizes as it did
before. The WinForms parts are imported only when used, so the tests need no Windows.
"""

from __future__ import annotations

import logging
import sys
from collections.abc import Callable
from typing import Any

log = logging.getLogger(__name__)

Rect = tuple[int, int, int, int]  # x, y, width, height


def maximized_bounds(work_area: Rect, screen_bounds: Rect) -> Rect:
    """``MaximizedBounds`` for a form: the working area's position relative to its monitor's
    top-left corner, and its size. Pure."""
    wx, wy, ww, wh = work_area
    sx, sy, _sw, _sh = screen_bounds
    return (wx - sx, wy - sy, ww, wh)


def _screen_of(form: Any) -> tuple[Rect, Rect]:  # pragma: no cover - needs Windows
    """(working area, bounds) of the monitor the form is on, from WinForms."""
    from System.Windows.Forms import Screen  # type: ignore[import-not-found]

    screen = Screen.FromControl(form)
    wa, b = screen.WorkingArea, screen.Bounds
    return (wa.X, wa.Y, wa.Width, wa.Height), (b.X, b.Y, b.Width, b.Height)


def _rectangle(r: Rect) -> Any:  # pragma: no cover - needs Windows
    from System.Drawing import Rectangle  # type: ignore[import-not-found]

    return Rectangle(*r)


def _invoke(form: Any, fn: Callable[[], None]) -> None:  # pragma: no cover - needs Windows
    """Run ``fn`` on the form's own (UI) thread, as pywebview's winforms backend does."""
    if not form.InvokeRequired:
        fn()
        return
    from System import Func, Type  # type: ignore[import-not-found]

    form.Invoke(Func[Type](fn))


class WorkAreaFix:
    """Holds the three Windows-only steps behind small functions so a fake form can stand in."""

    def __init__(
        self,
        *,
        screen_of: Callable[[Any], tuple[Rect, Rect]] = _screen_of,
        rectangle: Callable[[Rect], Any] = _rectangle,
        invoke: Callable[[Any, Callable[[], None]], None] = _invoke,
    ) -> None:
        self._screen_of = screen_of
        self._rectangle = rectangle
        self._invoke = invoke

    def apply(self, form: Any) -> None:
        """Set ``form.MaximizedBounds`` now. Call it on the UI thread. Never raises."""
        try:
            work, bounds = self._screen_of(form)
            form.MaximizedBounds = self._rectangle(maximized_bounds(work, bounds))
        except Exception:
            log.warning("Could not fit the maximized window to the taskbar", exc_info=True)

    def apply_from_any_thread(self, form: Any) -> None:
        """Same, from any thread (the page's calls and pywebview's events are off the UI thread)."""
        try:
            self._invoke(form, lambda: self.apply(form))
        except Exception:
            log.warning("Could not fit the maximized window to the taskbar", exc_info=True)

    def attach(self, form: Any) -> None:
        """Apply once and again whenever the form moves, resizes or changes monitor."""

        def on_change(*_args: Any) -> None:
            self.apply(form)

        try:
            form.Move += on_change
            form.Resize += on_change
            form.LocationChanged += on_change
        except Exception:
            log.warning("Could not watch the window for moves", exc_info=True)
        self.apply(form)


def wire(
    window: Any, api: Any, *, fix: WorkAreaFix | None = None, platform: str | None = None
) -> None:
    """Frameless window on Windows only: fit maximize to the working area once the window is
    shown, and right before the bridge maximizes. Anything else is left alone."""
    if (platform or sys.platform) != "win32" or not getattr(api, "_frameless", False):
        return
    fix = fix or WorkAreaFix()

    def on_shown() -> None:
        form = getattr(window, "native", None)
        if form is None:
            log.warning("The window has no native form yet; maximize may cover the taskbar")
            return
        try:
            fix._invoke(form, lambda: fix.attach(form))
        except Exception:
            log.warning("Could not fit the maximized window to the taskbar", exc_info=True)

    def before_maximize() -> None:
        form = getattr(window, "native", None)
        if form is not None:
            fix.apply_from_any_thread(form)

    try:
        window.events.shown += on_shown
    except Exception:
        log.warning("Could not wait for the window to be shown", exc_info=True)
    api._before_maximize = before_maximize
