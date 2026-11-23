"""The one bridge the page calls: ``pywebview.api`` (AP_Design.md §7).

Every method is short: it validates its input with pydantic, does its job and returns a
JSON-safe dict. A failure returns ``{"error": {"code", "message"}}`` with a plain sentence,
never a traceback. Attributes whose names start with ``_`` are not exposed to the page.
"""

from __future__ import annotations

import base64
import functools
import importlib
import logging
import platform
import sys
import threading
from collections.abc import Callable
from datetime import date
from importlib import metadata
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError

from ap import __version__
from ap.app import services
from ap.config import Config
from ap.io.store import NotFoundError, Store, StoreError

log = logging.getLogger(__name__)

WindowAction = Literal["minimize", "maximize", "restore", "toggle", "close"]


class _WindowActionIn(BaseModel):
    action: WindowAction


class _DocIn(BaseModel):
    doc_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.-]+$")


class _InvoiceIn(BaseModel):
    invoice_id: int = Field(ge=1, strict=True)


class _NotesIn(_InvoiceIn):
    notes: str | None = Field(default=None, max_length=services.NOTES_MAX)


def error(code: str, message: str) -> dict[str, Any]:
    """The one error shape the page understands."""
    return {"error": {"code": code, "message": message}}


def _invalid(exc: ValidationError) -> dict[str, Any]:
    first = exc.errors()[0] if exc.errors() else {}
    where = ".".join(str(p) for p in first.get("loc", ())) or "input"
    return error("invalid_input", f"That {where} is not valid.")


DEMO_REFUSAL = "Demo mode shows made-up data only; AP has no database open."
FAILED = "AP could not do that. Try again; if it keeps happening, tell Arko."


def _api(*, locked: bool = True):
    """A public bridge method: serialised on the Api's lock (pywebview calls from many threads
    and the store shares one connection) and never raises; anything unexpected is logged and
    becomes a plain sentence. The specific errors a method returns come first."""

    def wrap(fn):
        @functools.wraps(fn)
        def call(self, *args, **kwargs):
            try:
                if locked:
                    with self._lock:
                        return fn(self, *args, **kwargs)
                return fn(self, *args, **kwargs)
            except Exception:
                log.exception("bridge call %s failed", fn.__name__)
                return error("failed", FAILED)

        return call

    return wrap


def build_label() -> str:
    """Which build this is, e.g. ``beta 26 · d7cae22 · 2026-11-23`` (written by the workflow into
    the git-ignored ``ap/_build.py``), or ``development`` when running from the source."""
    try:
        from ap import _build  # type: ignore[attr-defined]
    except ImportError:
        return "development"
    parts = [getattr(_build, n, "") for n in ("BUILD", "COMMIT", "BUILT")]
    return " · ".join(p for p in parts if p) or "development"


def _vendor_version(name: str) -> str:
    from ap.app.window import ui_root

    path = ui_root() / "vendor" / name / "VERSION"
    try:
        return path.read_text(encoding="utf-8").splitlines()[0].strip()
    except (OSError, IndexError):
        return "unknown"


def _module_version(modules: tuple[str, ...]) -> str | None:
    """The version a module reports about itself (a bundle can lack the dist-info that
    ``importlib.metadata`` reads). Never raises."""
    for mod in modules:
        try:
            m = importlib.import_module(mod)
        except Exception:  # not installed, or a broken import: try the next name
            continue
        for attr in ("__version__", "VersionBind"):
            value = getattr(m, attr, None)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return None


def _package_version(name: str, modules: tuple[str, ...] = ()) -> str:
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return _module_version(modules) or "not installed"


class Api:
    """Exposed to the page as ``window.pywebview.api``. ``window`` is set once it exists."""

    def __init__(
        self,
        *,
        frameless: bool = True,
        config: Config | None = None,
        store: Store | None = None,
        today: Callable[[], date] = date.today,
        startfile: Callable[[str], None] | None = None,
        notice: str | None = None,
        demo: bool = False,
    ) -> None:
        self._frameless = frameless
        self._demo = demo
        # Demo mode never touches the real data: whatever was passed in is kept (so Show My Data
        # can switch back) but ``_config`` and ``_store`` read as None while demo is on.
        self._real_config = config
        self._real_store = store
        self._today = today
        self._startfile = startfile
        self._notice = notice
        self._lock = threading.RLock()  # one store connection, many pywebview threads
        self._window: Any = None
        self._maximized = False
        self._before_maximize: Callable[[], None] | None = None  # workarea.wire: fit to the taskbar

    @property
    def _config(self) -> Config | None:
        return None if self._demo else self._real_config

    @property
    def _store(self) -> Store | None:
        return None if self._demo else self._real_store

    # -- set by window.py, not callable from the page ------------------------------------
    def _attach(self, window: Any) -> None:
        self._window = window

    def _set_maximized(self, on: bool) -> None:
        self._maximized = on

    # -- the page's calls ------------------------------------------------------------------
    @_api()
    def app_info(self) -> dict[str, Any]:
        """Name, versions and how the window is drawn (frameless or Windows' title bar)."""
        return {
            "name": "AP",
            "version": __version__,
            "frameless": self._frameless,
            "python": platform.python_version(),
            "pywebview": _package_version("pywebview", ("webview",)),
            "pymupdf": _package_version("PyMuPDF", ("pymupdf", "fitz")),
            "orion": _vendor_version("orion"),
            "pdfjs": _vendor_version("pdfjs"),
            "platform": sys.platform,
            "demo": self._demo,
            "build": build_label(),
            "database": services.database_state(self._store, self._notice),
        }

    @_api()
    def set_demo(self, on: Any = None) -> dict[str, Any]:
        """Switch to made-up data (Help, Show Demo Data) or back to the real record. Nothing is
        opened, closed or written: the store stays as it is and is only ignored while demo is on."""
        if not isinstance(on, bool):
            return error("invalid_input", "That value is not valid.")
        self._demo = on
        return {"ok": True, "demo": self._demo}

    @_api()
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
                if self._before_maximize is not None:
                    self._before_maximize()  # best effort; never raises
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

    @_api()
    def invoices(self) -> dict[str, Any]:
        """Every invoice as a register row, with the count per status (§5.3)."""
        if self._demo:
            return error("demo", DEMO_REFUSAL)
        try:
            return services.invoices(self._store, self._today(), self._notice)
        except StoreError as exc:
            return error("store_failed", str(exc))

    @_api()
    def invoice(self, invoice_id: Any = None) -> dict[str, Any]:
        """One invoice in full, with its history (oldest first)."""
        if self._demo:
            return error("demo", DEMO_REFUSAL)
        try:
            data = _InvoiceIn(invoice_id=invoice_id)
        except ValidationError as exc:
            return _invalid(exc)
        if self._store is None:
            return error("no_database", "There is no database yet.")
        try:
            return services.invoice_detail(self._store, data.invoice_id, self._today())
        except NotFoundError:
            return error("not_found", "There is no invoice with that id.")
        except StoreError as exc:
            return error("store_failed", str(exc))

    @_api()
    def update_notes(self, invoice_id: Any = None, notes: Any = None) -> dict[str, Any]:
        """Change an invoice's Notes: the one field a person edits in P2. Written to the history."""
        if self._demo:
            return error("demo", DEMO_REFUSAL)
        try:
            data = _NotesIn(invoice_id=invoice_id, notes=notes)
        except ValidationError as exc:
            return _invalid(exc)
        if self._store is None or self._config is None:
            return error("no_database", "There is no database yet.")
        text = (data.notes or "").strip() or None
        try:
            self._store.update_invoice(
                data.invoice_id, {"notes": text}, by=self._config.user_name
            )
            return services.invoice_detail(self._store, data.invoice_id, self._today())
        except NotFoundError:
            return error("not_found", "There is no invoice with that id.")
        except StoreError as exc:
            return error("store_failed", str(exc))

    def _document(self, doc_id: str):
        """(path, None) for a ``doc-<invoice>-<document>``, or (None, error). Holds the lock
        for the store lookup only; the file is read outside it."""
        ids = services.parse_doc_id(doc_id)
        if ids is None:
            return None, error("not_found", "There is no document with that id.")
        if self._store is None or self._config is None:
            return None, error("no_database", "There is no database yet.")
        try:
            with self._lock:
                return services.document_path(self._config, self._store, *ids), None
        except services.DocumentProblem as exc:
            return None, error(exc.code, str(exc))

    @_api(locked=False)
    def pdf(self, doc_id: Any = None) -> dict[str, Any]:
        """A PDF as base64: the made-up ``sample`` or ``doc-<invoice>-<id>`` (read-only)."""
        try:
            data = _DocIn(doc_id=doc_id)
        except ValidationError as exc:
            return _invalid(exc)
        if data.doc_id != "sample":
            path, err = self._document(data.doc_id)
            if err:
                return err
            try:
                raw = services.read_pdf(path)
            except services.DocumentProblem as exc:
                return error(exc.code, str(exc))
            return {"name": path.name, "data_base64": base64.b64encode(raw).decode("ascii")}
        from ap.app.sample import INVOICE_NO, VENDOR, sample_pdf

        return {
            "name": f"{VENDOR} {INVOICE_NO} (made up).pdf",
            "data_base64": base64.b64encode(sample_pdf()).decode("ascii"),
        }

    @_api(locked=False)
    def open_external(self, doc_id: Any = None) -> dict[str, Any]:
        """Open a document in Windows' default PDF app (read-only)."""
        try:
            data = _DocIn(doc_id=doc_id)
        except ValidationError as exc:
            return _invalid(exc)
        if data.doc_id == "sample":
            return error(
                "not_available", "Open in Acrobat works on real invoices. This sample has no file."
            )
        path, err = self._document(data.doc_id)
        if err:
            return err
        try:
            services.open_in_default_app(path, self._startfile)
        except services.DocumentProblem as exc:
            return error(exc.code, str(exc))
        return {"ok": True, "name": path.name}
