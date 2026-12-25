"""The Matching settings (``ap-settings.json``). One part of ``Api`` (``bridge.py``)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Any, Literal

from pydantic import BaseModel, StringConstraints

from ap.app.bridge_base import _api, error
from ap.match_settings import Refused

if TYPE_CHECKING:
    from ap.workspace import Workspace


class _SettingIn(BaseModel):
    kind: Literal[
        "number", "tax_gl", "cloud_vendor", "owner", "closed", "current", "folder", "note"
    ]
    key: Annotated[str, StringConstraints(max_length=300)] = ""


class _ChoiceIn(BaseModel):
    what: Literal["restore", "use"]


class SettingsApi:
    def _need(self) -> Workspace:  # Api has it
        raise NotImplementedError

    @_api
    def match_settings(self) -> dict[str, Any]:
        """The settings now, and what is wrong with their file, if anything."""
        store = self._need().settings
        settings = store.load()
        return {
            "settings": settings.model_dump(mode="json", exclude={"version"}),
            "warnings": store.warnings,
            "choices": store.choices,
        }

    @_api
    def choose_settings(self, what: Any = None) -> dict[str, Any]:
        """``restore`` this computer's copy, or ``use`` the file as it is."""
        act = self._need().choose_settings(_ChoiceIn(what=what).what)
        return {**self.match_settings(), "act": act.id if act else ""}

    @_api
    def change_setting(self, kind: Any = None, key: Any = "", value: Any = None) -> dict[str, Any]:
        """One item, saved at once. ``key`` "" adds one; no value removes it. What is refused
        comes back as a sentence, with the name of the field."""
        data = _SettingIn(kind=kind, key=key)
        try:
            act = self._need().change_setting(data.kind, data.key, value)
        except Refused as exc:
            out = error(exc.code, exc.message)
            out["error"]["field"] = exc.field
            return out
        return {**self.match_settings(), "act": act.id if act else ""}
