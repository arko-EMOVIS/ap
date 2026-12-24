"""Orion's title bar on a real Windows window.

AP's window used to have no Windows frame at all (``FormBorderStyle.None``), and a script moved it:
Windows then offers none of what it does for other apps (drag to the top to maximize, snap to a
side, Win+arrows, drag a maximized window away). Now it is an ordinary window whose title bar is
given to the page, the way browsers do it:

- Windows asks how much of the window is frame (WM_NCCALCSIZE). AP keeps the frame at the sides
  and the bottom and takes none at the top, so the page reaches the top edge.
- WebView2 is told to honour ``app-region: drag`` in the page's CSS, which Orion's title bar has.
  Windows itself then handles dragging, double-click and right-click there.

If any step fails, or the page does not come up, the window has Windows' own title bar (again) and
the page hides its buttons: there is always something to move and close the window by.
Windows only. ``prepare`` runs before the window is made; the rest runs on the window's own thread.
"""

from __future__ import annotations

import ctypes
import logging
import sys
import threading
from collections.abc import Callable
from typing import Any

log = logging.getLogger(__name__)

WM_NCCALCSIZE = 0x0083
WM_NCDESTROY = 0x0082
WM_NCLBUTTONDOWN = 0x00A1
HTTOP = 12
SM_CYSIZEFRAME = 33
SM_CXPADDEDBORDER = 92
SWP_FRAMECHANGED = 0x0020 | 0x0001 | 0x0002 | 0x0004 | 0x0010  # and no size, move, order, focus
ABM_GETSTATE = 4
ABS_AUTOHIDE = 1
SUBCLASS_ID = 0x4150  # "AP"
PATIENCE = 30.0  # seconds for the page to come up; it says itself after 20 that it could not


def client_rect(
    before: tuple[int, int, int, int],
    usual: tuple[int, int, int, int],
    *,
    maximized: bool,
    frame: int,
    autohide: bool = False,
) -> tuple[int, int, int, int]:
    """The page's part of the window (left, top, right, bottom). ``before`` is the whole window and
    ``usual`` what Windows would give it. Pure.

    A maximized window hangs over the screen by its frame on every side, so its top is inset by
    that much. With a taskbar that hides itself, two pixels stay free or it could not come back."""
    left, _top, right, bottom = usual
    if not maximized:
        return left, before[1], right, bottom
    return left, before[1] + frame, right, bottom - (2 if autohide else 0)


class _Rect(ctypes.Structure):
    _fields_ = [(n, ctypes.c_long) for n in ("left", "top", "right", "bottom")]

    def sides(self) -> tuple[int, int, int, int]:
        return self.left, self.top, self.right, self.bottom


_kept: list[Any] = []  # the callback must live as long as the window


def _take_title_bar(hwnd: int) -> Callable[[], None]:  # pragma: no cover - needs Windows
    """Give the title bar to the page. Returns how to take it back (on the window's thread)."""
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    comctl32 = ctypes.WinDLL("comctl32", use_last_error=True)
    shell32 = ctypes.WinDLL("shell32")
    size_t, lresult = ctypes.c_size_t, ctypes.c_ssize_t
    proc_type = ctypes.WINFUNCTYPE(
        lresult, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM, size_t, size_t)
    default = comctl32.DefSubclassProc
    default.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    default.restype = lresult
    comctl32.SetWindowSubclass.argtypes = [wintypes.HWND, proc_type, size_t, size_t]
    comctl32.RemoveWindowSubclass.argtypes = [wintypes.HWND, proc_type, size_t]
    user32.IsZoomed.argtypes = [wintypes.HWND]
    user32.GetDpiForWindow.argtypes = [wintypes.HWND]
    user32.SetWindowPos.argtypes = [
        wintypes.HWND, wintypes.HWND, *([ctypes.c_int] * 4), wintypes.UINT]

    def autohide() -> bool:
        data = (ctypes.c_byte * 64)()  # APPBARDATA; only its size is read here
        ctypes.cast(data, ctypes.POINTER(wintypes.DWORD))[0] = (
            48 if ctypes.sizeof(ctypes.c_void_p) == 8 else 36)
        return bool(shell32.SHAppBarMessage(ABM_GETSTATE, ctypes.byref(data)) & ABS_AUTOHIDE)

    def on_message(h: int, msg: int, wparam: int, lparam: int, _id: int, _ref: int) -> int:
        if msg == WM_NCCALCSIZE and wparam:
            rect = _Rect.from_address(lparam)
            before = rect.sides()
            result = default(h, msg, wparam, lparam)
            try:
                zoomed = bool(user32.IsZoomed(h))
                dpi = user32.GetDpiForWindow(h)
                frame = (user32.GetSystemMetricsForDpi(SM_CYSIZEFRAME, dpi)
                         + user32.GetSystemMetricsForDpi(SM_CXPADDEDBORDER, dpi))
                rect.left, rect.top, rect.right, rect.bottom = client_rect(
                    before, rect.sides(), maximized=zoomed, frame=frame,
                    autohide=zoomed and autohide())
            except Exception:
                log.warning("Could not size the window's frame", exc_info=True)
            return result
        if msg == WM_NCDESTROY:
            comctl32.RemoveWindowSubclass(h, proc, SUBCLASS_ID)
        return default(h, msg, wparam, lparam)

    proc = proc_type(on_message)
    if not comctl32.SetWindowSubclass(hwnd, proc, SUBCLASS_ID, 0):
        raise OSError("Windows did not let AP draw its own title bar")
    _kept.append(proc)
    user32.SetWindowPos(hwnd, None, 0, 0, 0, 0, SWP_FRAMECHANGED)

    def give_back() -> None:
        comctl32.RemoveWindowSubclass(hwnd, proc, SUBCLASS_ID)
        user32.SetWindowPos(hwnd, None, 0, 0, 0, 0, SWP_FRAMECHANGED)

    return give_back


def _on_window_thread(form: Any, work: Callable[[], None]) -> None:  # pragma: no cover - Windows
    from System import Action  # type: ignore[import-not-found]

    form.BeginInvoke(Action(work))


def resize_from_top(window: Any) -> None:
    """Windows makes the window taller or shorter while the mouse button is down. The page covers
    the top edge, so Windows cannot see by itself that the mouse is on it."""
    form = getattr(window, "native", None)
    if form is None or sys.platform != "win32":
        return

    def hold() -> None:  # pragma: no cover - needs Windows
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32")
        user32.GetAsyncKeyState.restype = ctypes.c_short
        if user32.GetAsyncKeyState(1) >= 0:  # let go already: a click
            return
        user32.PostMessageW.argtypes = [
            wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        at = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(at))
        user32.ReleaseCapture()
        where = (at.y & 0xFFFF) << 16 | (at.x & 0xFFFF)
        user32.PostMessageW(form.Handle.ToInt64(), WM_NCLBUTTONDOWN, HTTOP, where)

    _on_window_thread(form, hold)  # pragma: no cover - needs Windows


def patch(
    chrome: Any,
    on_ready: Callable[[bool], None],
    take: Callable[[int], Callable[[], None]] = _take_title_bar,
    *,
    alive: Callable[[], bool] = lambda: True,
    patience: float = PATIENCE,
    on_window: Callable[[Any, Callable[[], None]], None] = _on_window_thread,
) -> None:
    """Hook pywebview's WebView2 class: take the title bar when the window is made, and switch the
    page's drag regions on before the first page loads (it only counts from the next page).
    ``on_ready(ok)`` says whether the page has the title bar. When WebView2 fails, or the page is
    not ``alive`` after ``patience`` seconds, Windows' own title bar comes back."""
    first_init, first_ready = chrome.__init__, chrome.on_webview_ready

    def made(self: Any, form: Any, *args: Any, **kwargs: Any) -> None:
        first_init(self, form, *args, **kwargs)
        self._ap_title_bar = False
        try:
            self._ap_give_back = take(form.Handle.ToInt64())
            self._ap_title_bar = True
        except Exception:
            log.warning("The window keeps Windows' own title bar", exc_info=True)
        on_ready(self._ap_title_bar)
        if self._ap_title_bar:
            timer = threading.Timer(patience, look, (self, form))
            timer.daemon = True
            timer.start()

    def give_back(self: Any, why: str) -> None:
        if not self._ap_title_bar:
            return
        self._ap_title_bar = False
        log.warning("Windows' own title bar is back: %s", why)
        on_ready(False)
        try:
            self._ap_give_back()
        except Exception:
            log.warning("Could not give the title bar back", exc_info=True)

    def look(self: Any, form: Any) -> None:
        if alive():
            return
        try:
            on_window(form, lambda: give_back(self, "the page did not come up"))
        except Exception:  # the window closed
            log.debug("No window to give a title bar", exc_info=True)

    def ready(self: Any, sender: Any, args: Any) -> None:
        if not args.IsSuccess:
            give_back(self, "WebView2 did not start")
        elif self._ap_title_bar:
            try:
                sender.CoreWebView2.Settings.IsNonClientRegionSupportEnabled = True
            except Exception:
                give_back(self, "this WebView2 cannot drag the window by the page's title bar")
        first_ready(self, sender, args)

    chrome.__init__, chrome.on_webview_ready = made, ready


def prepare(
    on_ready: Callable[[bool], None],
    *,
    framed: bool,
    platform: str | None = None,
    alive: Callable[[], bool] = lambda: True,
) -> None:
    """Call after ``webview.screens`` (which loads pywebview's Windows parts) and before
    ``webview.start``. ``on_ready(False)`` when the page must not draw window buttons."""
    if (platform or sys.platform) != "win32" or framed:
        on_ready(not framed)
        return
    try:  # pragma: no cover - needs Windows
        from webview.platforms.edgechromium import EdgeChrome

        patch(EdgeChrome, on_ready, alive=alive)
    except Exception:
        log.warning("The window keeps Windows' own title bar", exc_info=True)
        on_ready(False)
