"""The bridge for Settings (AP_Design.md §5.10):
what the Settings screen reads and changes (Folders and People so far).

Owned by that screen's builder; see ``ap.app.bridge_base`` for how a method is written and
``ui/README.md`` (Adding a screen) for the files a screen owns.
"""

from __future__ import annotations

import getpass
import logging
from pathlib import Path
from typing import Any

from ap.app import settings_service as svc
from ap.app import workspace
from ap.app.bridge_base import ApiParts, _api, error
from ap.app.demo import folder_sample
from ap.rules import load_companies

log = logging.getLogger(__name__)
NOT_IN_WINDOW = "Picking a folder works in the AP window."

# Calls recorded for the browser preview by ``scripts/make_mock_data.py``: (method, args), each
# run on the demo world and written to ``ui/app/mock/recorded/settings.js``. The first call of a
# method also answers that method when the page passes other arguments. The folders are
# recorded without the machine's paths (``paths=False``).
RECORD: list[tuple[str, tuple]] = [("settings_folders", (False,)), ("people_list", ())]


def _overlaps(a: Path, b: Path) -> bool:
    """One folder is, holds or is inside the other (real paths)."""
    x, y = a.resolve(), b.resolve()
    return x == y or x.is_relative_to(y) or y.is_relative_to(x)


class SettingsApi(ApiParts):
    """Settings (AP_Design.md §5.10). Every public method is decorated ``@_api()``."""

    def _no_config(self) -> dict[str, Any] | None:
        if self._config is None:
            return error("no_config", "There is no AP settings file yet, so there are no folders "
                                      "to show.")
        return None

    @_api()
    def settings_folders(self, paths: Any = True) -> dict[str, Any]:
        """The sandbox root and each company's folders with Present or Missing."""
        if (problem := self._no_config()) is not None:
            return problem
        assert self._config is not None
        return svc.folders_state(self._config, load_companies(), paths=paths is not False)

    @_api()
    def create_missing_folders(self) -> dict[str, Any]:
        """Make only the folders that are missing, inside the sandbox root. Logged."""
        if (problem := self._no_config()) is not None:
            return problem
        assert self._config is not None
        try:
            made = svc.create_missing_folders(
                self._config, load_companies(), self._store, self._config.user_name)
        except svc.SettingsProblem as exc:
            return error(exc.code, str(exc))
        return {"made": made, "folders": svc.folders_state(self._config, load_companies())}

    @_api(locked=False)
    def show_folder(self, company: Any = None, key: Any = None) -> dict[str, Any]:
        """Open one of the app's folders (``key`` is ``root`` for the sandbox root) in Windows'
        File Explorer. Only folders inside the sandbox root; Windows only."""
        if (problem := self._no_config()) is not None:
            return problem
        assert self._config is not None
        try:
            path = svc.folder_to_open(self._config, load_companies(), company, key)
            svc.show_in_explorer(path, self._startfile)
        except svc.SettingsProblem as exc:
            return error(exc.code, str(exc))
        return {"ok": True, "name": path.name}

    @_api()
    def people_list(self) -> dict[str, Any]:
        """The Directory: everyone (inactive last), and the departments in use."""
        if self._store is None:
            return error("no_database", "There is no database yet.")
        people = svc.list_people(self._store)
        departments = sorted({p["department"] for p in people if p["department"]},
                             key=str.casefold)
        return {"people": people, "departments": departments}

    @_api()
    def person_add(self, person: Any = None) -> dict[str, Any]:
        """Add someone to the Directory (name, email, manager, department, active)."""
        if self._store is None or self._config is None:
            return error("no_database", "There is no database yet.")
        try:
            svc.add_person(self._store, person, self._config.user_name)
        except svc.SettingsProblem as exc:
            return error(exc.code, str(exc))
        return self.people_list()

    @_api()
    def person_update(self, name: Any = None, changes: Any = None) -> dict[str, Any]:
        """Change someone's email, manager, department or active. Removing a person is
        ``{"active": false}``; nothing is deleted."""
        if self._store is None or self._config is None:
            return error("no_database", "There is no database yet.")
        try:
            svc.update_person(self._store, name, changes, self._config.user_name)
        except svc.SettingsProblem as exc:
            return error(exc.code, str(exc))
        return self.people_list()

    # -- the demo folder (File, Set Up / Open a Demo Folder…) ------------------------------

    def _person(self) -> str:
        real = self._real_config
        return real.user_name if real is not None else getpass.getuser()

    def _pick_folder(self) -> tuple[str | None, dict[str, Any] | None]:
        """Windows' folder dialog: (path, None), (None, None) when cancelled, or (None, error).
        Runs outside the Api's lock: the dialog waits for the person."""
        win = self._window
        if win is None:
            return None, error("not_available", NOT_IN_WINDOW)
        try:
            import webview

            kind = getattr(getattr(webview, "FileDialog", None), "FOLDER", None)
            chosen = win.create_file_dialog(kind if kind is not None else webview.FOLDER_DIALOG)
        except Exception:
            log.exception("the folder dialog failed")
            return None, error("not_available", "The folder dialog could not be opened.")
        if not chosen:
            return None, None
        return str(chosen[0] if isinstance(chosen, list | tuple) else chosen), None

    def _into_folder(self, path: Any, make: bool, sample: bool = False) -> dict[str, Any]:
        picked = path
        if picked is None:
            picked, problem = self._pick_folder()
            if problem is not None:
                return problem
            if picked is None:
                return {"ok": False, "cancelled": True}
        with self._lock:
            try:
                if make:
                    ws, made = workspace.set_up(picked, self._real_config, self._person())
                else:
                    ws, made = workspace.open_folder(picked, self._real_config,
                                                     self._person()), []
            except workspace.WorkspaceProblem as exc:
                return error(exc.code, str(exc))
            self._enter_folder(ws)
            out: dict[str, Any] = {"ok": True, "mode": "folder",
                                   "folder": workspace.describe(ws), "made": made}
            if sample:
                out["sample"] = self._fill_sample()
            return out

    def _fill_sample(self) -> dict[str, Any]:
        """Fill the open demo folder (the caller holds the lock and has checked the mode): the
        report, or ``{error}`` as a sentence; the folder stays as it is either way."""
        ws = self._workspace
        assert ws is not None
        real = self._real_config
        if real is not None and _overlaps(ws.root, Path(real.paths.sandbox_root)):
            return error("refused", "Sample data is not added to a folder that is, holds or is "
                                    "inside AP's own sandbox folder. Pick a folder of its own.")
        try:
            return folder_sample.fill(ws.root, ws.config, self._today(), ws.store,
                                      self._person()).as_dict()
        except Exception:
            log.exception("filling the demo folder with sample data failed")
            return error("failed", "The sample data could not be added. Some sample files may "
                                   "have been added; nothing that was there was changed or "
                                   "removed.")

    @_api(locked=False)
    def demo_folder_setup(self, path: Any = None, sample: Any = None) -> dict[str, Any]:
        """Set Up a Demo Folder…: ``path`` (or the folder dialog when it is not given) is
        checked, its four folders are made where missing, its database is made outside it, and
        AP switches to it. ``{ok, mode, folder: {name, path, folders}, made}``, or
        ``{ok: false, cancelled: true}`` when the dialog was closed. With ``sample`` true the
        folder is then filled with sample data (``demo_folder_fill_sample``) and the answer
        also has ``sample`` (the report, or an error)."""
        if sample is not None and not isinstance(sample, bool):
            return error("invalid_input", "That sample is not valid.")
        return self._into_folder(path, make=True, sample=sample is True)

    @_api()
    def demo_folder_fill_sample(self) -> dict[str, Any]:
        """Fill With Sample Data, for the open demo folder: five made-up emails in Inbox and
        today's made-up SAP exports (loaded, so Match works). Only new files, written inside
        the demo folder; a name that is there is skipped. Refused unless a demo folder is open.
        ``{ok, written, skipped, emails, exports, loaded, load_note, message}``."""
        if self._mode != "folder" or self._workspace is None:
            return error("not_folder", "Fill With Sample Data works on a demo folder. Set Up "
                                       "a Demo Folder or Open a Demo Folder first.")
        report = self._fill_sample()
        return report if "error" in report else {"ok": True, **report}

    @_api(locked=False)
    def demo_folder_open(self, path: Any = None) -> dict[str, Any]:
        """Open a Demo Folder…: like ``demo_folder_setup`` for a folder set up before; nothing
        is made in it."""
        return self._into_folder(path, make=False)

    @_api()
    def demo_folders_recent(self) -> dict[str, Any]:
        """The demo folders used on this laptop, newest first (path, name, created,
        last_opened, present)."""
        return {"folders": workspace.recent()}
