"""The bridge for Settings (AP_Design.md §5.10):
what the Settings screen reads and changes (Folders and People so far).

Owned by that screen's builder; see ``ap.app.bridge_base`` for how a method is written and
``ui/README.md`` (Adding a screen) for the files a screen owns.
"""

from __future__ import annotations

from typing import Any

from ap.app import settings_service as svc
from ap.app.bridge_base import ApiParts, _api, error
from ap.rules import load_companies

# Calls recorded for the browser preview by ``scripts/make_mock_data.py``: (method, args), each
# run on the demo world and written to ``ui/app/mock/recorded/settings.js``. The first call of a
# method also answers that method when the page passes other arguments. The folders are
# recorded without the machine's paths (``paths=False``).
RECORD: list[tuple[str, tuple]] = [("settings_folders", (False,)), ("people_list", ())]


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
