"""The rules for moves (rules/moves.toml) as a pydantic model."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

from pydantic import BaseModel, ConfigDict, field_validator

from apagent.rules import RULES_DIR

_ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_BAD_FILE_CHARS = set('<>:"/\\|?*')


class MoveRules(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    recorded_status: str
    paid_status: str
    paid_by_ignored: tuple[str, ...]
    log_name: str
    batch_prefix: str
    no_pause_variable: str
    max_age_days: int

    @field_validator("max_age_days")
    @classmethod
    def _age(cls, value: int) -> int:
        if not 1 <= value <= 30:
            raise ValueError("must be between 1 and 30 days")
        return value

    @field_validator("no_pause_variable")
    @classmethod
    def _env(cls, value: str) -> str:
        if not _ENV_NAME.fullmatch(value):
            raise ValueError("must be a plain environment variable name")
        return value

    @field_validator("log_name", "batch_prefix")
    @classmethod
    def _plain(cls, value: str) -> str:
        # These end up inside a batch file and a file name: plain ASCII, no path characters.
        if not value or not value.isascii() or _BAD_FILE_CHARS & set(value) or "'" in value:
            raise ValueError("must be plain ASCII without path characters or quotes")
        return value


def load_moves_rules(path: Path | None = None) -> MoveRules:
    with (path or RULES_DIR / "moves.toml").open("rb") as fh:
        return MoveRules.model_validate(tomllib.load(fh))
