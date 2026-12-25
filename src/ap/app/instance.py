"""One AP at a time: starting it again brings the running window to the front.

Windows only (a named mutex and a named event); elsewhere every start is the first one.
"""

from __future__ import annotations

import logging
import sys
import threading
from collections.abc import Callable
from typing import Any

log = logging.getLogger(__name__)

ERROR_ALREADY_EXISTS = 183
INFINITE = 0xFFFFFFFF
SW_RESTORE = 9
ASFW_ANY = -1


def _windows_dlls() -> tuple[Any, Any]:  # pragma: no cover - needs Windows
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    user = ctypes.WinDLL("user32", use_last_error=True)
    for name in ("CreateMutexW", "CreateEventW"):
        getattr(kernel, name).restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.SetEvent.argtypes = [wintypes.HANDLE]
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    user.SetForegroundWindow.argtypes = [wintypes.HWND]
    user.IsIconic.argtypes = [wintypes.HWND]
    user.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    kernel.last_error = ctypes.get_last_error
    return kernel, user


class SingleInstance:
    def __init__(self, name: str, *, dlls: tuple[Any, Any] | None = None) -> None:
        self._name = f"Local\\{name}"
        if dlls is None and sys.platform == "win32":  # pragma: no cover - needs Windows
            dlls = _windows_dlls()
        self._kernel, self._user = dlls or (None, None)
        self._mutex = None
        self._event = None

    def first(self) -> bool:
        """True when no other AP is running. The handles live as long as this object."""
        if self._kernel is None:
            return True
        self._mutex = self._kernel.CreateMutexW(None, False, self._name)
        already = self._kernel.last_error() == ERROR_ALREADY_EXISTS
        self._event = self._kernel.CreateEventW(None, False, False, f"{self._name}-show")
        return not already

    def release(self) -> None:
        """Let another AP be the first one: this one is ending and opens it."""
        if self._kernel is not None and self._mutex:
            self._kernel.CloseHandle(self._mutex)  # the event is still waited for (``listen``)
        self._mutex = None

    def ask_to_show(self) -> None:
        """From the second start: ask the running AP to come forward."""
        if self._kernel is None or not self._event:
            return
        # this process was just started by the person, so it may pass that right on
        self._user.AllowSetForegroundWindow(ASFW_ANY)
        self._kernel.SetEvent(self._event)

    def listen(self, show: Callable[[], None]) -> None:
        if self._kernel is None or not self._event:
            return

        def wait() -> None:
            while self._kernel.WaitForSingleObject(self._event, INFINITE) == 0:
                try:
                    show()
                except Exception:
                    log.warning("Could not bring the window forward", exc_info=True)

        threading.Thread(target=wait, name="ap-single-instance", daemon=True).start()

    def bring_forward(self, window: Any) -> None:
        """Show ``window`` again, maximized if it was, and put it in front."""
        form = getattr(window, "native", None)
        if self._user is None or form is None:
            return
        hwnd = form.Handle.ToInt64()
        if self._user.IsIconic(hwnd):
            self._user.ShowWindow(hwnd, SW_RESTORE)
        self._user.SetForegroundWindow(hwnd)
