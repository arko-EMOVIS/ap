"""Settings for the vendor folder directory (rules/folders.toml)."""

from __future__ import annotations

import tomllib
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from apagent.config import REPO_ROOT


class FolderRules(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    legal_endings: tuple[str, ...]
    min_contained_words: int = Field(ge=1)


def load_folder_rules(path: Path | None = None) -> FolderRules:
    with (path or REPO_ROOT / "rules" / "folders.toml").open("rb") as fh:
        return FolderRules.model_validate(tomllib.load(fh))
