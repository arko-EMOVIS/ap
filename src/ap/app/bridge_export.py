"""Export to Excel: the name, the folder, and saving it. One part of ``Api`` (``bridge.py``)."""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, Literal

from pydantic import BaseModel, Field, StringConstraints

from ap import export
from ap.accrual_desk import default_month, month_name
from ap.app.bridge_accrual import Month
from ap.app.bridge_base import _api, error
from ap.errors import APError
from ap.folders import EXPORTS_FOLDER
from ap.io.safe import is_inside

if TYPE_CHECKING:
    from ap.workspace import Workspace

log = logging.getLogger("ap.app.bridge")

Id = Annotated[str, StringConstraints(min_length=1, max_length=600)]


class _ExportIn(BaseModel):
    view: Literal["today", "orders", "files", "shared", "invoices", "metrics", "accrual", "all"]
    ids: list[Id] | None = Field(default=None, max_length=20000)
    name: str | None = Field(default=None, max_length=400)
    folder: str | None = Field(default=None, max_length=1000)
    month: Month | None = None  # of the accrual


def _same(path: str | Path) -> str:
    return os.path.normcase(os.path.normpath(path))


class ExportApi:
    _chosen: set[str] | None = None  # folders picked in the Windows dialog, this session
    _demo_export: dict[str, str] | None = None

    def _need(self) -> Workspace:  # Api has it
        raise NotImplementedError

    # -- what is remembered; the demo remembers only while AP runs ---------------------------------
    def _kept(self, ws: Workspace) -> dict[str, Any]:
        if not ws.demo:
            return self._settings.values
        if self._demo_export is None:
            self._demo_export = {}
        return self._demo_export

    def _keep(self, ws: Workspace, folder: Path, file: Path) -> None:
        usual = _same(folder) == _same(self._usual(ws))
        values = {"export_folder": "" if usual else str(folder), "export_file": str(file)}
        if ws.demo:
            self._kept(ws).update(values)
            return
        try:
            self._settings.save(**values)
        except (OSError, APError):
            log.warning("the export folder could not be remembered", exc_info=True)

    @staticmethod
    def _usual(ws: Workspace) -> Path:
        return ws.folders.data / "Exports"

    def _remembered(self, ws: Workspace) -> str:
        value = self._kept(ws).get("export_folder")
        return value if isinstance(value, str) else ""

    def _folder(self, ws: Workspace, asked: str | None) -> Path:
        """The folder to save in. The page may only name one that AP or the person's own dialog
        gave it."""
        usual, kept = self._usual(ws), self._remembered(ws)
        if asked is None:
            return Path(kept) if kept and os.path.isdir(kept) else usual
        allowed = {str(usual), kept, *(self._chosen or ())} - {""}
        if _same(asked) not in {_same(x) for x in allowed}:
            raise APError("not_allowed", "Choose that folder with Change first.")
        return Path(asked)

    def _refuse_exports(self, ws: Workspace, folder: Path) -> None:
        roots = [w.folders.exports for w in (ws, self._real, self._world) if w is not None]
        parts = [p.casefold() for p in folder.parts]
        if any(is_inside(folder, r) for r in roots) or EXPORTS_FOLDER.casefold() in parts:
            raise APError("not_allowed", "AP never saves in the SAP Exports folder.")

    def _target(self, ws: Workspace, folder: Path, name: str) -> tuple[Path, float | None]:
        """Where the file would go, and when AP saved the one that is there."""
        self._refuse_exports(ws, folder)
        if _same(folder) != _same(self._usual(ws)) and not folder.is_dir():
            raise APError("no_folder", "That folder is not there. Choose another one.")
        path = folder / name
        self._refuse_exports(ws, path)  # a link with that name
        return path, export.saved_before(path)

    def _wanted(self, view: Any, ids: Any, name: Any, folder: Any, month: Any):
        data = _ExportIn(view=view, ids=ids, name=name, folder=folder, month=month)
        ws = self._need()
        snap = ws.snapshot()
        if snap is None:
            raise APError("no_data", "There is nothing to export yet. Refresh first.")
        accrual, month = None, data.month or default_month(ws.today())
        if data.view in ("accrual", "all"):
            try:
                accrual = ws.accrual(month)
            except APError as exc:
                if data.view == "accrual":
                    raise
                log.warning("All Screens without the accrual: %s", exc.message)
        made = export.make_export(snap, data.view, data.ids, accrual)
        usual_name = f"{export.FILE_NAMES[data.view]}.xlsx"
        if data.view == "accrual":
            usual_name = f"Accrual {month_name(month)}.xlsx"
        return data, ws, made, usual_name if data.name is None else data.name

    # -- the page's methods ------------------------------------------------------------------------
    @_api
    def export_info(
        self, view: Any = None, ids: Any = None, name: Any = None, folder: Any = None,
        month: Any = None,
    ) -> dict[str, Any]:  # fmt: skip
        """What saving would do: the name and folder, and what it would replace."""
        data, ws, made, raw = self._wanted(view, ids, name, folder, month)
        where = self._folder(ws, data.folder)
        answer = {
            "name": raw,
            "folder": str(where),
            "default_folder": str(self._usual(ws)),
            "exists": False,
            "saved_at": None,
            "last": False,  # it is the one exported last, so AP can show it in its folder
            "count": made.count,
            "noun": made.noun,
            "note": made.note,
            "problem": "",
        }
        try:
            answer["name"] = export.clean_name(raw)
            path, at = self._target(ws, where, answer["name"])
        except APError as exc:
            answer["problem"] = exc.message
        else:
            if at is not None:
                when = datetime.fromtimestamp(at).astimezone()
                last = _same(self._kept(ws).get("export_file") or "") == _same(path)
                answer.update(exists=True, saved_at=when.isoformat(timespec="seconds"), last=last)
        return answer

    @_api
    def export_excel(
        self, view: Any = None, ids: Any = None, name: Any = None, folder: Any = None,
        month: Any = None,
    ) -> dict[str, Any]:  # fmt: skip
        data, ws, made, raw = self._wanted(view, ids, name, folder, month)
        if not made.count:
            return error("nothing", "There is nothing to export there.")
        where = self._folder(ws, data.folder)
        path, _ = self._target(ws, where, export.clean_name(raw))
        content = export.build(made.sheets)
        if _same(where) == _same(self._usual(ws)):
            try:
                ws.area.make_folder(where)
            except OSError:
                log.warning("the Exports folder could not be made", exc_info=True)
                return error("export_failed", "The Excel file could not be saved. Try again.")
        export.save(path, content, sleep=self._sleep)
        self._keep(ws, where, path)
        ws.activity.add("export", f"Exported {made.count} {made.noun} to {path.name}")
        return {
            "name": path.name,
            "folder": str(where),
            "count": made.count,
            "noun": made.noun,
        }

    @_api
    def choose_export_folder(self, folder: Any = None) -> dict[str, Any]:
        """Windows' folder dialog, starting at the folder the window shows."""
        ws = self._need()
        if self._window is None:
            return error("no_window", "There is no window to choose a folder in.")
        start = self._folder(ws, folder if isinstance(folder, str) and folder else None)
        if not self._dialog.acquire(blocking=False):
            return {"cancelled": True}  # the dialog is open already
        try:
            picked = self._pick_folder(self._window, start if start.is_dir() else None)
        finally:
            self._dialog.release()
        if picked is None:
            return {"cancelled": True}
        self._refuse_exports(ws, picked)
        if self._chosen is None:
            self._chosen = set()
        self._chosen.add(str(picked))
        return {"folder": str(picked)}

    def _last(self, how: Callable[[Path], None]) -> dict[str, Any]:
        value = self._kept(self._need()).get("export_file")
        if not isinstance(value, str) or not value.lower().endswith(".xlsx"):
            return error("file_missing", "AP has not exported a file yet.")
        path = Path(value)
        if not path.is_file():
            return error("file_missing", "That Excel file is not there any more.")
        return self._opened(path, how)

    @_api
    def open_export(self) -> dict[str, Any]:
        return self._last(self._open_file)

    @_api
    def show_export(self) -> dict[str, Any]:
        return self._last(self._show_file)
