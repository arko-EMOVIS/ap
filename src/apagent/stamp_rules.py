"""The stamp's rules as data (rules/stamp.toml): where it goes, what the numbers look like."""

from __future__ import annotations

import re
import tomllib
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, model_validator

from apagent.rules import RULES_DIR


class Layout(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    left: float = Field(ge=0)
    first_baseline: float = Field(gt=0)
    font_size: float = Field(gt=0)
    line_height: float = Field(gt=0)
    ascent: float = Field(gt=0)
    descent: float = Field(gt=0)
    color: tuple[float, float, float]
    search_down_fraction: float = Field(ge=0, le=1)
    read_zone_fraction: float = Field(gt=0, le=1)
    step: float = Field(gt=0)
    pad: float = Field(ge=0)
    ink_threshold: int = Field(ge=1, le=255)


class FontRules(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    files: tuple[str, ...]
    fallback: str


class NumberRules(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    invoice: str
    payment: str

    @model_validator(mode="after")
    def _check(self) -> NumberRules:
        for pattern in (self.invoice, self.payment):
            try:
                re.compile(pattern)
            except re.error as exc:
                raise ValueError(f"not a valid pattern: {pattern!r} ({exc})") from exc
        return self


class TextRules(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    number_line: str
    blank_line: str

    @model_validator(mode="after")
    def _check(self) -> TextRules:
        if "{number}" not in self.number_line:
            raise ValueError("number_line must contain {number}")
        if not self.blank_line.strip():
            raise ValueError("blank_line is empty")
        return self


class VerifyRules(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    dpi: int = Field(ge=36, le=300)


class ReplaceRules(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    retries: int = Field(ge=1, le=20)
    wait_seconds: float = Field(ge=0)


class StampRules(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    layout: Layout
    font: FontRules
    numbers: NumberRules
    text: TextRules
    verify: VerifyRules
    replace: ReplaceRules


def load_stamp_rules(path: Path | None = None) -> StampRules:
    with (path or RULES_DIR / "stamp.toml").open("rb") as fh:
        return StampRules.model_validate(tomllib.load(fh))


@lru_cache(maxsize=1)
def default_stamp_rules() -> StampRules:
    return load_stamp_rules()
