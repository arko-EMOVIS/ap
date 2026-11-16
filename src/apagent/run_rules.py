"""The rules of ``apagent run`` as data (rules/run.toml)."""

from __future__ import annotations

import tomllib
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from apagent.config import REPO_ROOT


class RunRules(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    stale_hours: float = Field(gt=0)
    ready_status: str
    runs_file: str
    reports_folder: str


def load_run_rules(path: Path | None = None) -> RunRules:
    with (path or REPO_ROOT / "rules" / "run.toml").open("rb") as fh:
        return RunRules.model_validate(tomllib.load(fh))
