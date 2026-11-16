"""Layout of the review workbook as data (rules/review.toml)."""

from __future__ import annotations

import tomllib
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from apagent.rules import RULES_DIR


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class NewRowsLayout(_M):
    stop_before: str
    formula_headers: tuple[str, ...]
    filled_headers: tuple[str, ...]
    id_headers: tuple[str, ...]
    no_yes_flags: tuple[str, ...]
    fallback_headers: tuple[str, ...]
    date_headers: tuple[str, ...]
    money_headers: tuple[str, ...]
    gray_headers: tuple[str, ...]
    wide_headers: tuple[str, ...]
    gr_values: tuple[str, ...]
    service_periods: tuple[str, ...]
    separator_header: str
    not_pasted: tuple[str, ...]


class Formats(_M):
    date: str
    money: str
    percent: str


class SheetNames(_M):
    new_rows: str
    updates: str
    variances: str
    for_you: str
    chase_list: str
    run_log: str


class Headers(_M):
    updates: tuple[str, ...]
    variances: tuple[str, ...]
    for_you: tuple[str, ...]
    chase_list: tuple[str, ...]
    chase_after: tuple[str, ...]
    run_log: tuple[str, ...]


class Texts(_M):
    chase_note: str
    chase_empty: str
    chase_over_mark: str
    sources: dict[str, str]


class ReviewRules(_M):
    new_rows: NewRowsLayout
    formats: Formats
    sheets: SheetNames
    headers: Headers
    texts: Texts


def load_review(path: Path | None = None) -> ReviewRules:
    with (path or RULES_DIR / "review.toml").open("rb") as fh:
        return ReviewRules.model_validate(tomllib.load(fh))
