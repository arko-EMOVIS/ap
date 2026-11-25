"""The one bridge the page calls: ``pywebview.api`` (AP_Design.md §7).

Every method is short: it validates its input with pydantic, does its job and returns a
JSON-safe dict. A failure returns ``{"error": {"code", "message"}}`` with a plain sentence,
never a traceback. Attributes whose names start with ``_`` are not exposed to the page.

``Api`` is put together from one mixin per screen (``ap.app.api_<area>``, see
``ap.app.bridge_base``) plus the shell's own methods below. It works in one of three modes:

- ``real``: the person's own config and database;
- ``demo`` (Help, Show Demo Data): ``_config`` and ``_store`` are those of a made-up world
  (``ap.app.demo``), built on first need;
- ``folder`` (File, Set Up / Open a Demo Folder…): those of a demo folder the person picked
  (``ap.app.workspace``: the flat layout and its own database).

Every method then works on that, and the real config and store are kept, untouched.
"""

from __future__ import annotations

import base64
import importlib
import logging
import platform
import sys
import threading
from collections.abc import Callable
from datetime import date
from importlib import metadata
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ValidationError

from ap import __version__
from ap.app import services, workspace
from ap.app.api_edit import EditApi
from ap.app.api_inbox import InboxApi
from ap.app.api_metrics import MetricsApi
from ap.app.api_payments import PaymentsApi
from ap.app.api_record import RecordApi
from ap.app.api_reminders import RemindersApi
from ap.app.api_sapdata import SapDataApi
from ap.app.api_settings import SettingsApi
from ap.app.bridge_base import (  # noqa: F401 - re-exported for the tests and older callers
    BRIDGE_MARK,
    FAILED,
    _api,
    _DocIn,
    _invalid,
    _InvoiceIn,
    _NotesIn,
    error,
)
from ap.config import Config, app_data_dir
from ap.io.store import NotFoundError, Store, StoreError

if TYPE_CHECKING:
    from ap.app.demo import DemoWorld
    from ap.app.workspace import Workspace

log = logging.getLogger(__name__)

WindowAction = Literal["minimize", "maximize", "restore", "toggle", "close"]
DEMO_FAILED = "The demo data could not be made"


class _WindowActionIn(BaseModel):
    action: WindowAction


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


class Api(
    InboxApi, EditApi, SapDataApi, RecordApi, PaymentsApi, RemindersApi, MetricsApi, SettingsApi
):
    """Exposed to the page as ``window.pywebview.api``. ``window`` is set once it exists.

    ``demo_base`` is where demo worlds are made (default ``%LOCALAPPDATA%\\AP\\Demo``);
    ``demo_factory`` replaces the whole build (tests)."""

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
        demo_base: Path | None = None,
        demo_factory: Callable[[], DemoWorld] | None = None,
    ) -> None:
        self._frameless = frameless
        self._demo = demo
        # Demo mode never touches the real data: whatever was passed in is kept (so Show My Data
        # can switch back) but ``_config`` and ``_store`` are the demo world's while demo is on.
        self._real_config = config
        self._real_store = store
        self._today = today
        self._startfile = startfile
        self._notice = notice
        self._demo_base = demo_base
        self._demo_factory = demo_factory
        self._world: DemoWorld | None = None
        self._workspace: Workspace | None = None  # the demo folder, while that mode is on
        self._demo_problem: str | None = None
        self._lock = threading.RLock()  # one store connection, many pywebview threads
        self._window: Any = None
        self._maximized = False
        self._before_maximize: Callable[[], None] | None = None  # workarea.wire: fit to the taskbar

    # -- the data every method uses: the real one, or the demo world's ----------------------
    @property
    def _mode(self) -> str:
        if self._demo:
            return "demo"
        return "folder" if self._workspace is not None else "real"

    @property
    def _config(self) -> Config | None:
        if self._demo:
            world = self._demo_world()
            return world.config if world else None
        if self._workspace is not None:
            return self._workspace.config
        return self._real_config

    @property
    def _store(self) -> Store | None:
        if self._demo:
            world = self._demo_world()
            return world.store if world else None
        if self._workspace is not None:
            return self._workspace.store
        return self._real_store

    @property
    def _current_notice(self) -> str | None:
        return self._demo_problem if self._demo else self._notice

    def _demo_world(self) -> DemoWorld | None:
        """The demo world, made on first need (once for this Api, so once per window). A build
        that fails is logged, not retried, and shown as the database notice."""
        with self._lock:
            if self._world is None and self._demo_problem is None:
                try:
                    self._world = (self._demo_factory or self._build_demo)()
                except Exception as exc:
                    log.exception("the demo world could not be built")
                    self._demo_problem = f"{DEMO_FAILED}: {exc}"
            return self._world

    def _build_demo(self) -> DemoWorld:
        from ap.app import demo  # PyMuPDF and the seeds load only when demo is used

        return demo.build(self._demo_base or app_data_dir() / "Demo", self._today())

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
            "mode": self._mode,
            "folder": workspace.describe(self._workspace) if self._mode == "folder" else None,
            "build": build_label(),
            "database": services.database_state(self._store, self._current_notice),
        }

    @_api()
    def set_demo(self, on: Any = None) -> dict[str, Any]:
        """Switch to made-up data (Help, Show Demo Data) or back to the real record (Show My
        Data, which also leaves a demo folder). The real config and store are not opened,
        closed or written: they are only set aside while another mode is on. Turning demo on
        makes the demo world now (once), so a failure is said here."""
        if not isinstance(on, bool):
            return error("invalid_input", "That value is not valid.")
        if on and self._demo_world() is None:
            return error("demo_failed", self._demo_problem or DEMO_FAILED)
        self._demo = on
        if not on:
            self._leave_folder()
        return {"ok": True, "demo": self._demo}

    def _leave_folder(self) -> None:
        """Back from a demo folder: its database is closed; nothing in it is touched."""
        ws, self._workspace = self._workspace, None
        if ws is not None:
            try:
                ws.store.close()
            except Exception:  # closing a read connection cannot lose anything
                log.exception("closing the demo folder's database failed")

    def _enter_folder(self, ws: Workspace) -> None:
        """Into a demo folder (from any mode); a demo folder open before is left first."""
        if self._workspace is not None and self._workspace.store is not ws.store:
            self._leave_folder()
        self._workspace = ws
        self._demo = False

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
        try:
            return services.invoices(self._store, self._today(), self._current_notice)
        except StoreError as exc:
            return error("store_failed", str(exc))

    @_api()
    def invoice(self, invoice_id: Any = None) -> dict[str, Any]:
        """One invoice in full, with its history (oldest first)."""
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
