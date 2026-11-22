"""The one bridge the page calls: ``pywebview.api`` (AP_Design.md §7).

Every method is short: it validates its input with pydantic, does its job and returns a
JSON-safe dict. A failure returns ``{"error": {"code", "message"}}`` with a plain sentence,
never a traceback. Attributes whose names start with ``_`` are not exposed to the page.
"""

from __future__ import annotations

import base64
import logging
import platform
import sys
from importlib import metadata
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError

from ap import __version__

log = logging.getLogger(__name__)

WindowAction = Literal["minimize", "maximize", "restore", "toggle", "close"]


class _WindowActionIn(BaseModel):
    action: WindowAction


class _DocIn(BaseModel):
    doc_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.-]+$")


def error(code: str, message: str) -> dict[str, Any]:
    """The one error shape the page understands."""
    return {"error": {"code": code, "message": message}}


def _invalid(exc: ValidationError) -> dict[str, Any]:
    first = exc.errors()[0] if exc.errors() else {}
    where = ".".join(str(p) for p in first.get("loc", ())) or "input"
    return error("invalid_input", f"That {where} is not valid.")


def _vendor_version(name: str) -> str:
    from ap.app.window import ui_root

    path = ui_root() / "vendor" / name / "VERSION"
    try:
        return path.read_text(encoding="utf-8").splitlines()[0].strip()
    except (OSError, IndexError):
        return "unknown"


def _package_version(name: str) -> str:
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return "not installed"


class Api:
    """Exposed to the page as ``window.pywebview.api``. ``window`` is set once it exists."""

    def __init__(self, *, frameless: bool = True) -> None:
        self._frameless = frameless
        self._window: Any = None
        self._maximized = False

    # -- set by window.py, not callable from the page ------------------------------------
    def _attach(self, window: Any) -> None:
        self._window = window

    def _set_maximized(self, on: bool) -> None:
        self._maximized = on

    # -- the page's calls ------------------------------------------------------------------
    def app_info(self) -> dict[str, Any]:
        """Name, versions and how the window is drawn (frameless or Windows' title bar)."""
        return {
            "name": "AP",
            "version": __version__,
            "frameless": self._frameless,
            "python": platform.python_version(),
            "pywebview": _package_version("pywebview"),
            "pymupdf": _package_version("PyMuPDF"),
            "orion": _vendor_version("orion"),
            "pdfjs": _vendor_version("pdfjs"),
            "platform": sys.platform,
        }

    def window_action(self, action: Any = None) -> dict[str, Any]:
        """Minimize, maximize, restore, toggle (maximize or restore) or close the window."""
        try:
            data = _WindowActionIn(action=action)
        except ValidationError as exc:
            return _invalid(exc)
        win = self._window
        if win is None:
            return error("no_window", "There is no window to change.")
        act = data.action
        if act == "toggle":
            act = "restore" if self._maximized else "maximize"
        elif act == "maximize" and self._maximized:
            act = "restore"  # Orion's one maximize button toggles, as Windows' does
        try:
            if act == "minimize":
                win.minimize()
            elif act == "maximize":
                win.maximize()
                self._maximized = True
            elif act == "restore":
                win.restore()
                self._maximized = False
            elif act == "close":
                win.destroy()
        except Exception:  # the page gets a sentence, the log the detail
            log.exception("window action %s failed", act)
            return error("window_failed", "The window could not do that.")
        return {"ok": True, "action": act, "maximized": self._maximized}

    def pdf(self, doc_id: Any = None) -> dict[str, Any]:
        """A document's PDF as base64. In P1 only the made-up ``sample`` exists."""
        try:
            data = _DocIn(doc_id=doc_id)
        except ValidationError as exc:
            return _invalid(exc)
        if data.doc_id != "sample":
            return error("not_found", "There is no document with that id.")
        from ap.app.sample import INVOICE_NO, VENDOR, sample_pdf

        return {
            "name": f"{VENDOR} {INVOICE_NO} (made up).pdf",
            "data_base64": base64.b64encode(sample_pdf()).decode("ascii"),
        }

    def open_external(self, doc_id: Any = None) -> dict[str, Any]:
        """Open a document in Windows' PDF app. Not in P1: it needs a real invoice file."""
        try:
            _DocIn(doc_id=doc_id)
        except ValidationError as exc:
            return _invalid(exc)
        return error(
            "not_available",
            "Open in Acrobat works on real invoices from P2. This sample has no file.",
        )
