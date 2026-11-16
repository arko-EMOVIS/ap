"""Settings for the sweep (rules/sweep.toml)."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from apagent.config import REPO_ROOT


class SweepRules(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    expected: dict[str, Literal["not_recorded", "awaiting_payment", "vendor_files"]]
    left_alone: tuple[str, ...]
    paid_status: str
    legacy_reviewed_by: str


def load_sweep_rules(path: Path | None = None) -> SweepRules:
    with (path or REPO_ROOT / "rules" / "sweep.toml").open("rb") as fh:
        return SweepRules.model_validate(tomllib.load(fh))
