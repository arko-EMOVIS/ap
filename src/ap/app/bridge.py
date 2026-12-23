"""The one bridge the page calls: ``pywebview.api`` (docs/PLAN.md §1 to §3).

Each public method checks its input, does one thing and returns a JSON-safe dict. A failure is
``{"error": {"code", "message"}}`` with a plain sentence. Names that start with ``_`` are not
offered to the page (pywebview leaves them out).

There are two workspaces: the person's own AP folder and the made-up demo world. Only the one on
screen sends events, so a refresh that finishes after the switch cannot mix the two.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import os
import re
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, StrictBool, StringConstraints

from ap import __version__, excel, export, folders
from ap.app import events
from ap.app.bridge_activity import ActivityApi
from ap.app.bridge_base import BRIDGE_MARK, _api, error  # noqa: F401 - BRIDGE_MARK: the tests
from ap.app.bridge_export import ExportApi
from ap.app.bridge_metrics import MetricsApi
from ap.app.bridge_reminders import RemindersApi
from ap.errors import APError
from ap.io.safe import WriteArea, is_inside, read_steady
from ap.model import Person
from ap.reminders import make_message, named_files, new_tag
from ap.workspace import Engine, Workspace, run_engine

log = logging.getLogger(__name__)

POLL = 5.0  # seconds between looks at the files' times

FileId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_.-]{1,64}$")]
Text = Annotated[str, StringConstraints(min_length=1, max_length=600)]


class _WindowIn(BaseModel):
    action: Literal["minimize", "maximize", "restore", "toggle", "close"]


class _ZoomIn(BaseModel):
    zoom: Literal[90, 100, 110, 125, 150]


class _FileIn(BaseModel):
    file: FileId


class _MarkIn(BaseModel):
    key: Text
    status: Literal["done", "wrong", "emailed"]


class _CellIn(BaseModel):
    invoice: Text
    column: Text


class _ExportIn(BaseModel):
    view: Literal["today", "orders", "files", "shared", "invoices", "metrics"]
    ids: list[Text] | None = Field(default=None, max_length=20000)


class _DemoIn(BaseModel):
    on: StrictBool


class _PersonIn(BaseModel):
    person: Person
    old_name: str = Field(default="", max_length=600)


class _NameIn(BaseModel):
    name: Text
    cc_manager: StrictBool | None = None
    sent: StrictBool = True
    copied: StrictBool = False


class _TicksIn(BaseModel):
    ids: list[Text] = Field(max_length=20000)
    on: StrictBool


class _SettingsIn(BaseModel):
    settings: dict[str, Any]


def _build_info() -> dict[str, str]:
    """Which build this is (written by the build workflow into ``ap/_build.py``)."""
    try:
        from ap import _build  # type: ignore[attr-defined]
    except ImportError:
        return {"build": "development", "built": "", "commit": ""}
    return {n.lower(): str(getattr(_build, n, "") or "") for n in ("BUILD", "BUILT", "COMMIT")}


def _orion_version() -> str:
    try:
        from ap.app.window import ui_root

        text = (ui_root() / "vendor" / "orion" / "VERSION").read_text(encoding="utf-8")
        return text.splitlines()[0].removeprefix("Orion").strip()  # "Orion 2.2.1"
    except Exception:  # only shown in Settings
        return ""


def _open_in_windows(path: Path) -> None:
    """Open a file in its own app, as a double-click does."""
    if sys.platform != "win32":
        raise APError("not_available", "Opening files works on Windows.")
    os.startfile(path)  # type: ignore[attr-defined]


def _show_in_windows(path: Path) -> None:
    """Open the file's folder with the file selected. Explorer reads its own command line, so the
    path goes in quotes, which a Windows file name cannot contain."""
    if sys.platform != "win32":
        raise APError("not_available", "Showing a file in its folder works on Windows.")
    subprocess.Popen(f'explorer /select,"{path}"')


def _pick_folder(window: Any, start: Path | None) -> Path | None:
    """Windows' own folder dialog."""
    import webview

    kind = getattr(getattr(webview, "FileDialog", None), "FOLDER", None)
    if kind is None:
        kind = webview.FOLDER_DIALOG
    picked = window.create_file_dialog(kind, directory=str(start) if start else "")
    if not picked:
        return None
    return Path(picked if isinstance(picked, str) else picked[0])


def _pick_workbook(window: Any, start: Path | None) -> Path | None:
    """Windows' own dialog to choose an Excel workbook."""
    import webview

    kind = getattr(getattr(webview, "FileDialog", None), "OPEN", None)
    if kind is None:
        kind = webview.OPEN_DIALOG
    picked = window.create_file_dialog(
        kind,
        directory=str(start) if start else "",
        file_types=("Excel Workbooks (*.xlsm;*.xlsx)",),
    )
    if not picked:
        return None
    return Path(picked if isinstance(picked, str) else picked[0])


class Api(ActivityApi, ExportApi, MetricsApi, RemindersApi):
    """Exposed to the page as ``window.pywebview.api``. ``window.py`` makes it, attaches the
    window, and starts the watch for changed files. Everything after ``demo`` is for tests."""

    def __init__(
        self,
        *,
        frameless: bool = True,
        demo: bool = False,
        home: Path | None = None,
        local: Path | None = None,
        engine: Engine = run_engine,
        build_world: Callable[[Path, date], Path] | None = None,
        door: Callable[[], excel.ExcelDoor] = excel.default_door,
        open_file: Callable[[Path], None] = _open_in_windows,
        show_file: Callable[[Path], None] = _show_in_windows,
        pick_folder: Callable[[Any, Path | None], Path | None] = _pick_folder,
        pick_workbook: Callable[[Any, Path | None], Path | None] = _pick_workbook,
        today: Callable[[], date] = date.today,
        now: Callable[[], datetime] = lambda: datetime.now().astimezone(),
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._frameless = frameless
        self._demo = demo
        self._home = home or Path.home()
        self._local = local or folders.app_dir()
        self._engine = engine
        self._build_world = build_world
        self._door, self._open_file, self._show_file = door, open_file, show_file
        self._pick_folder, self._pick_workbook = pick_folder, pick_workbook
        self._today, self._now, self._sleep = today, now, sleep
        self._area = WriteArea(self._local, sleep=sleep)
        self._settings = folders.Settings.load(self._area, self._local / "settings.json")
        self._lock = threading.RLock()  # the two workspaces
        self._real: Workspace | None = None
        self._world: Workspace | None = None
        self._searched = False
        self._excel_lock = threading.Lock()
        self._outlook_lock = threading.Lock()
        self._dialog = threading.Lock()
        self._window: Any = None
        self._maximized = False
        self._stop = threading.Event()
        self._watcher: threading.Thread | None = None

    # -- set by window.py, not callable from the page ------------------------------------------
    def _attach(self, window: Any) -> None:
        self._window = window
        self._watch()

    def _set_frameless(self, frameless: bool) -> None:
        """Whether the page draws the title bar (nativeframe says so before the page loads)."""
        self._frameless = frameless

    def _set_maximized(self, on: bool) -> None:
        self._maximized = on

    def _watch(self) -> None:
        """Look at the files' times every few seconds and refresh when one changed."""

        def loop() -> None:
            while not self._stop.wait(POLL):
                try:
                    ws = self._current()
                    if ws is not None:
                        ws.tick()
                except Exception:
                    log.exception("looking for changed files failed")

        if self._watcher is None:
            self._watcher = threading.Thread(target=loop, name="watch", daemon=True)
            self._watcher.start()

    def _close(self) -> None:
        """Stop the watch (the window closed)."""
        self._stop.set()

    # -- the workspaces --------------------------------------------------------------------------
    def _make(self, root: Path, cache: Path, *, demo: bool) -> Workspace:
        holder: list[Workspace] = []

        def emit(name: str, payload: Any) -> None:
            shown = self._world if self._demo else self._real
            if self._window is not None and holder and shown is holder[0]:
                events.emit(self._window, name, payload)

        ws = Workspace(
            root, cache, demo=demo, engine=self._engine, emit=emit,
            today=self._today, now=self._now, sleep=self._sleep,
        )  # fmt: skip
        holder.append(ws)
        return ws

    def _open_real(self, root: Path) -> Workspace:
        tag = hashlib.sha256(os.path.normcase(str(root)).encode()).hexdigest()[:12]
        self._real = self._make(root, self._local / "cache" / tag, demo=False)
        return self._real

    def _find_real(self) -> Workspace | None:
        """The person's AP folder: the one they use, also while it is not there (OneDrive may be
        off; another folder must not take its place). AP looks for one only at the very start."""
        with self._lock:
            if self._real is not None:
                return self._real
            root = self._settings.folder
            if root is None:
                if self._searched or self._settings.broken:
                    return None
                self._searched = True
                root = folders.search(self._home, self._today())
                if root is None:
                    return None
                self._remember(root)
            return self._open_real(root)

    def _remember(self, root: Path) -> None:
        try:
            self._settings.remember(root)
        except (OSError, APError):
            log.warning("the folder could not be remembered", exc_info=True)

    def _demo_world(self) -> Workspace:
        """The made-up world of today, built once a day and per version, in AP's own folder."""
        with self._lock:
            if self._world is not None:
                return self._world
            home = self._local / "Demo"
            day = self._today()
            place = home / f"{day.isoformat()} {__version__}"
            root = None
            if (place / "root.txt").is_file():
                try:
                    root = place / (place / "root.txt").read_text(encoding="utf-8").strip()
                except OSError:
                    log.warning("the demo world could not be read", exc_info=True)
            whole = root is not None and is_inside(root, place) and folders.find_tracker(root, day)
            if not whole:
                root = self._build_demo(home, place, day)
            self._world = self._make(root, place / "cache", demo=True)
            return self._world

    def _build_demo(self, home: Path, place: Path, day: date) -> Path:
        build = self._build_world
        if build is None:
            from ap.demo import build_world as build  # heavy, and only for the demo
        try:
            for old in folders._dirs(home):
                self._area.remove_tree(old)
            self._area.make_folder(place / "World")
            root = Path(build(place / "World", day))
            if not is_inside(root, place):
                raise ValueError(f"the demo world was built outside its folder: {root}")
            name = root.relative_to(place).as_posix()
            self._area.write_bytes(place / "root.txt", name.encode("utf-8"))
        except Exception as exc:
            log.exception("the demo world could not be built")
            raise APError("demo_failed", "The demo data could not be made. Try again.") from exc
        return root

    def _current(self) -> Workspace | None:
        return self._demo_world() if self._demo else self._find_real()

    def _need(self) -> Workspace:
        ws = self._current()
        if ws is None:
            raise APError("no_folder", "Choose the AP folder first.")
        return ws

    # -- about the app and its window -------------------------------------------------------------
    @_api
    def app_info(self) -> dict[str, Any]:
        return {
            "version": __version__,
            **_build_info(),
            "frameless": self._frameless,
            "demo": self._demo,
            "orion": _orion_version(),
            "windows": sys.platform == "win32",
            "zoom": self._zoom(),
            "native_zoom": self._native_zoom(self._zoom()),
        }

    def _zoom(self) -> int:
        zoom = self._settings.values.get("zoom")
        return zoom if zoom in (90, 100, 110, 125, 150) else 100

    def _native_zoom(self, zoom: int) -> bool:
        """Windows' own zoom of the page. False: the page has to do it itself."""
        form = getattr(self._window, "native", None)
        if form is None:
            return False
        try:  # pragma: no cover - needs Windows
            from System import Action  # type: ignore[import-not-found]

            view = form.browser.webview

            def change() -> None:
                view.ZoomFactor = zoom / 100

            form.Invoke(Action(change))
            return True
        except Exception:
            log.warning("Windows could not change the text size", exc_info=True)
            return False

    @_api
    def set_zoom(self, zoom: Any = None) -> dict[str, Any]:
        """The text size, kept for the next start."""
        want = _ZoomIn(zoom=zoom).zoom
        self._settings.save(zoom=want)
        return {"zoom": want, "native": self._native_zoom(want)}

    @_api
    def window_action(self, action: Any = None) -> dict[str, Any]:
        act = _WindowIn(action=action).action
        win = self._window
        if win is None:
            return error("no_window", "There is no window to change.")
        if act == "toggle" or (act == "maximize" and self._maximized):
            act = "restore" if self._maximized else "maximize"  # one button does both
        if act == "minimize":
            win.minimize()
        elif act == "maximize":
            win.maximize()
            self._maximized = True
        elif act == "restore":
            win.restore()
            self._maximized = False
        else:
            self._close()
            win.destroy()
        return {"ok": True, "maximized": self._maximized}

    # -- the folder ------------------------------------------------------------------------------
    def _status(self, ws: Workspace | None) -> dict[str, Any]:
        if ws is None:
            lost = "AP cannot read which folder you chose. Choose the AP folder again."
            none = "AP did not find the AP folder on this PC. Choose it to start."
            return {
                "ready": False,
                "folder": None,
                "problems": [lost if self._settings.broken else none],
                "tracker": None,
                "exports": None,
                "results": None,
            }
        f = ws.folders
        problems = []
        tracker = f.tracker(self._today())
        if not f.root.is_dir():
            problems.append(folders.gone(f.root))
        elif tracker is None:
            problems.append("The AP tracker is not in this folder.")
        elif not f.exports.is_dir():
            problems.append("There is no “SAP Exports” folder beside the tracker.")
        ready = not problems
        if ready:
            missing = [c for c in folders.COMPANIES if c not in f.companies()]
            if missing:
                problems.append(
                    f"These company folders are not on this PC: {', '.join(missing)}. AP cannot "
                    "check their PDFs."
                )
        results = f.results if f.results.is_file() else f.workbook
        return {
            "ready": ready,
            "folder": str(f.root),
            "problems": problems,
            "tracker": str(tracker) if tracker else None,
            "exports": str(f.exports) if f.exports.is_dir() else None,
            "results": str(results) if results else None,
        }

    @_api
    def setup_status(self) -> dict[str, Any]:
        with self._lock:
            if not self._demo and self._real is None:
                self._searched = False  # asked again: OneDrive may have finished meanwhile
            return self._status(self._current())

    @_api
    def choose_folder(self) -> dict[str, Any]:
        if self._demo:
            return error("demo", "Leave the demo first, then choose your folder.")
        if self._window is None:
            return error("no_window", "There is no window to choose a folder in.")
        if not self._dialog.acquire(blocking=False):
            return {"cancelled": True}  # the dialog is open already
        try:
            ws = self._find_real()
            start = ws.folders.root if ws else self._home
            picked = self._pick_folder(self._window, start if start.is_dir() else None)
        finally:
            self._dialog.release()
        if picked is None:
            return {"cancelled": True}
        try:
            root = folders.pick(picked, self._today())
        except APError as exc:
            # nothing is remembered: the folder used until now stays
            return {**self._status(ws), "problems": [exc.message]}
        with self._lock:
            if self._real is None or self._real.folders.root != root:
                self._remember(root)
                self._open_real(root)
            return self._status(self._real)

    # -- the data --------------------------------------------------------------------------------
    @_api
    def snapshot(self) -> dict[str, Any]:
        ws = self._current()
        if ws is None:
            return {"snapshot": None, "refreshing": False}
        return {"snapshot": ws.snapshot_json(), "refreshing": ws.refreshing}

    @_api
    def refresh(self) -> dict[str, Any]:
        return {"started": self._need().refresh()}

    @_api
    def set_mark(self, key: Any = None, status: Any = None, note: Any = "") -> dict[str, Any]:
        data = _MarkIn(key=key, status=status)
        mark, act = self._need().mark(data.key, data.status, note)
        return {"mark": mark.model_dump(mode="json"), "act": act.id}

    @_api
    def clear_mark(self, key: Any = None) -> dict[str, Any]:
        self._need().clear_mark(key)
        return {"cleared": True}

    # -- whose a line of a shared invoice is -------------------------------------------------------
    @_api
    def line_rules(self) -> dict[str, Any]:
        return {"rules": [x.model_dump(mode="json") for x in self._need().lines.load()]}

    @_api
    def assign_line(self, rule: Any = None) -> dict[str, Any]:
        return {"rule": self._need().give_line(rule).model_dump(mode="json")}

    @_api
    def remove_line_rule(self, rule: Any = None) -> dict[str, Any]:
        return {"removed": self._need().lines.remove(rule)}

    # -- Excel -------------------------------------------------------------------------------------
    @_api
    def go_to_cell(self, invoice_id: Any = None, field: Any = None) -> dict[str, Any]:
        data = _CellIn(invoice=invoice_id, column=field)
        ws = self._need()
        invoice, twins = ws.invoice_and_twins(data.invoice)
        tracker = ws.folders.tracker(self._today())
        if tracker is None:
            return error("tracker_not_open", "The AP tracker was not found in its folder.")
        if not self._excel_lock.acquire(timeout=5):
            return error("excel_busy", excel.BUSY)
        try:
            target = excel.Target(tracker, demo=ws.demo)
            return excel.go_to_cell(
                self._door(), target, invoice, data.column, twins, sleep=self._sleep
            )
        finally:
            self._excel_lock.release()

    @_api
    def open_tracker(self) -> dict[str, Any]:
        tracker = self._need().folders.tracker(self._today())
        if tracker is None:
            return error("file_missing", "The AP tracker was not found in its folder.")
        return self._opened(tracker, self._open_file)

    @staticmethod
    def _opened(path: Path, how: Callable[[Path], None]) -> dict[str, Any]:
        try:
            how(path)
        except OSError:
            log.warning("could not open a file", exc_info=True)
            return error("open_failed", "Windows could not open it.")
        return {"ok": True}

    # -- PDFs --------------------------------------------------------------------------------------
    @_api
    def pdf(self, file_id: Any = None) -> dict[str, Any]:
        name, data = self._need().pdf(_FileIn(file=file_id).file)
        return {"name": name, "data": base64.b64encode(data).decode("ascii")}

    @_api
    def open_file(self, file_id: Any = None) -> dict[str, Any]:
        return self._opened(self._need().pdf_path(_FileIn(file=file_id).file), self._open_file)

    @_api
    def show_in_folder(self, file_id: Any = None) -> dict[str, Any]:
        return self._opened(self._need().pdf_path(_FileIn(file=file_id).file), self._show_file)

    # -- Export to Excel ---------------------------------------------------------------------------
    @_api
    def export_excel(self, view: Any = None, ids: Any = None) -> dict[str, Any]:
        data = _ExportIn(view=view, ids=ids)
        ws = self._need()
        snap = ws.snapshot()
        if snap is None:
            return error("no_data", "There is nothing to export yet. Refresh first.")
        name, content = export.make_export(snap, data.view, data.ids, self._now())
        try:
            path = ws.area.write_new(ws.folders.data / "Exports" / name, content)
        except OSError:
            log.warning("the export could not be written", exc_info=True)
            return error("export_failed", "The Excel file could not be saved. Try again.")
        return {"name": path.name, "path": str(path)}

    @_api
    def open_export(self, name: Any = None) -> dict[str, Any]:
        if not isinstance(name, str) or not re.fullmatch(r"AP [A-Za-z0-9 ()-]{1,100}\.xlsx", name):
            return error("invalid_input", "AP does not know that file.")
        folder = self._need().folders.data / "Exports"
        path = folder / name
        if not path.is_file() or not is_inside(path, folder):
            return error("file_missing", "That Excel file is not in the Exports folder any more.")
        return self._opened(path, self._open_file)

    # -- reminders ---------------------------------------------------------------------------------
    @staticmethod
    def _reminders(ws: Workspace) -> dict[str, Any]:
        return {"reminders": ws.reminders().model_dump(mode="json")}

    @_api
    def reminders(self) -> dict[str, Any]:
        return self._reminders(self._need())

    @_api
    def save_person(self, person: Any = None, old_name: Any = "") -> dict[str, Any]:
        data = _PersonIn(person=person, old_name=old_name)
        ws = self._need()
        ws.reminder_store.save_person(data.person, data.old_name)
        return self._reminders(ws)

    @_api
    def remove_person(self, name: Any = None) -> dict[str, Any]:
        data = _NameIn(name=name)
        ws = self._need()
        ws.reminder_store.remove_person(data.name)
        return self._reminders(ws)

    @_api
    def set_ticks(self, ids: Any = None, on: Any = None) -> dict[str, Any]:
        data = _TicksIn(ids=ids, on=on)
        ws = self._need()
        ws.set_ticks(data.ids, data.on)
        return self._reminders(ws)

    @_api
    def set_reminder_settings(self, settings: Any = None) -> dict[str, Any]:
        data = _SettingsIn(settings=settings)
        ws = self._need()
        ws.reminder_store.set_settings(data.settings)
        return self._reminders(ws)

    @_api
    def reminder_message(self, name: Any = None, cc_manager: Any = None) -> dict[str, Any]:
        data = _NameIn(name=name, cc_manager=cc_manager)
        ready = make_message(self._need(), data.name, data.cc_manager)
        return {"message": ready.message.model_dump(mode="json")}

    # pywebview runs every call on its own thread, so Outlook never holds up the window
    @_api
    def open_reminder(self, name: Any = None, cc_manager: Any = None) -> dict[str, Any]:
        """Show the finished message in Outlook. A person presses Send there; AP never does."""
        data = _NameIn(name=name, cc_manager=cc_manager)
        ws = self._need()
        if ws.demo:
            return error("demo", "The demo's people are made up, so AP does not open Outlook here.")
        if not self._outlook_lock.acquire(blocking=False):  # a second click opens no second email
            return error("outlook_busy", "AP is still busy with Outlook. Try again.")
        tag = new_tag()
        place = ws.cache / "attachments" / tag
        try:
            ready = make_message(ws, data.name, data.cc_manager)
            message, person = ready.message, ready.person
            if not message.row_ids:
                return error("nothing_ticked", "No invoice is ticked.")
            if person.problem:
                return error("no_address", f"{person.person.name}: {person.problem}")
            from ap import outlook

            files = named_files(ws, ready, place)
            opened = self._now()
            outlook.open_message(message, files, tag)
        finally:
            ws.area.remove_tree(place)  # Outlook has its own copy by now
            self._outlook_lock.release()
        rows = [r for r in person.rows if r.id in message.row_ids]
        warnings = list(message.warnings)
        try:
            ws.reminder_store.log_opened(
                person.person.name, message.to, message.cc, [r.id for r in rows],
                list(dict.fromkeys(r.invoice_id for r in rows)), opened,
                subject=message.subject, entry_id=tag,
            )  # fmt: skip
        except APError as exc:
            warnings.append(
                f"The message is open, but AP will not notice when it is sent. {exc.message}"
            )
        return {"ok": True, "warnings": warnings, **self._reminders(ws)}

    @_api
    def check_sent(self, background: Any = False) -> dict[str, Any]:
        """Look in Sent Items for the messages AP opened. ``background``: nobody asked, so a
        closed or busy Outlook is not an error."""
        quiet = _DemoIn(on=background).on
        ws = self._need()
        store = ws.reminder_store
        waiting = [] if ws.demo else store.waiting()
        answer: dict[str, Any] = {"found": 0, "probably": 0, "complete": True, "problems": []}
        if waiting:
            from ap import outlook

            sender = store.load().settings.sender
            if not self._outlook_lock.acquire(timeout=0 if quiet else 5):
                if quiet:
                    return {**answer, "complete": False, **self._reminders(ws)}
                return error("outlook_busy", "AP is still busy with Outlook. Try again.")
            try:
                found = outlook.find_sent(
                    {e.id: e.opened for e in waiting},
                    mailboxes=[sender] if sender else [],
                    hints={e.id: (e.to, e.subject) for e in waiting if not e.not_it},
                )
            except APError as exc:
                if not quiet or exc.code not in ("outlook_closed", "outlook_busy"):
                    raise
                return {**answer, "complete": False, **self._reminders(ws)}
            finally:
                self._outlook_lock.release()
            for tag, at in found.items():
                if tag in found.by_address:
                    store.log_probably(tag, at)
                else:
                    store.log_sent(tag, at)
            answer = {
                "found": len(found) - len(found.by_address),
                "probably": len(found.by_address),
                "complete": found.complete,
                "problems": found.problems,
            }
        return {**answer, **self._reminders(ws)}

    @_api
    def mark_sent(
        self, name: Any = None, sent: Any = True, copied: Any = False, cc_manager: Any = None
    ) -> dict[str, Any]:
        """``copied``: it was not opened by AP, but copied and pasted into an email by hand."""
        data = _NameIn(name=name, sent=sent, copied=copied, cc_manager=cc_manager)
        ws = self._need()
        if data.sent and data.copied:
            ready = make_message(ws, data.name, data.cc_manager)
            rows = [r for r in ready.person.rows if r.id in ready.message.row_ids]
            if not rows:
                return error("nothing_ticked", "No invoice is ticked.")
            ws.reminder_store.log_copied(ready.message, ready.person.person.name, rows)
        else:
            ws.reminder_store.mark_sent(data.name, data.sent)
        return self._reminders(ws)

    @_api
    def import_reminders(self) -> dict[str, Any]:
        """Bring in the directory and the history of the old reminder workbook, from a copy."""
        ws = self._need()
        if self._window is None:
            return error("no_window", "There is no window to choose a file in.")
        if not self._dialog.acquire(blocking=False):
            return {"cancelled": True}  # the dialog is open already
        try:
            start = ws.folders.root
            picked = self._pick_workbook(self._window, start if start.is_dir() else None)
        finally:
            self._dialog.release()
        if picked is None:
            return {"cancelled": True}
        if picked.suffix.lower() not in (".xlsm", ".xlsx"):
            return error("invalid_input", "Choose an Excel workbook (.xlsm or .xlsx).")
        from ap.reminder_import import read_workbook

        data, _ = read_steady(picked, "The reminder workbook", sleep=self._sleep)
        copy = ws.cache / f"reminder workbook{picked.suffix.lower()}"
        ws.area.write_bytes(copy, data)
        try:
            got = read_workbook(copy)
        finally:
            ws.area.remove_file(copy)
        counts = ws.reminder_store.merge_import(got.people, got.sent, got.settings)
        counts["warnings"] = [*got.warnings, *counts["warnings"]]
        return {**counts, **self._reminders(ws)}

    # -- the demo ----------------------------------------------------------------------------------
    @_api
    def set_demo(self, on: Any = None) -> dict[str, Any]:
        """Switch to the made-up world, or back. The person's own files are not touched by it."""
        want = _DemoIn(on=on).on
        if want:
            self._demo_world()  # so a failure is said here, and nothing has changed
        self._demo = want
        return {"demo": self._demo}
