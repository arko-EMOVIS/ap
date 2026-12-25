"""The Matching settings (``ap-settings.json``). One part of ``Api`` (``bridge.py``)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Any, Literal

from pydantic import BaseModel, StringConstraints

from ap.app.bridge_base import _api

if TYPE_CHECKING:
    from ap.workspace import Workspace


class _SettingIn(BaseModel):
    kind: Literal[
        "number", "tax_gl", "cloud_vendor", "owner", "closed", "current", "folder", "note"
    ]
    key: Annotated[str, StringConstraints(max_length=300)] = ""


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
        }

    @_api
    def change_setting(self, kind: Any = None, key: Any = "", value: Any = None) -> dict[str, Any]:
        """One item, saved at once. ``key`` "" adds one; no value removes it. What is refused
        comes back as a sentence for the field."""
        data = _SettingIn(kind=kind, key=key)
        act = self._need().change_setting(data.kind, data.key, value)
        return {**self.match_settings(), "act": act.id if act else ""}
