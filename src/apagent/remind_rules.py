"""The chase list's rules as data (rules/remind.toml)."""

from __future__ import annotations

import tomllib
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from apagent.rules import RULES_DIR


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class WorkbookRules(_M):
    path: str
    sheet: str
    table: str
    paste_until: str
    fallback_headers: tuple[str, ...]


class Timing(_M):
    status: str
    days_between: int
    over_days: int


class OwnerIs(_M):
    requestor: str
    receiver: str
    check: str


class Missing(_M):
    missing_po: str
    pr_not_po: str
    new_po: str
    missing_gr: str
    gr_partial: str
    credit_memo: str


class Currency(_M):
    symbols: dict[str, str]


class Texts(_M):
    missing_po: str
    pr_not_po: str
    new_po: str
    gr_missing: str
    gr_missing_unchecked: str
    gr_partial: str
    gr_partial_unknown: str
    gr_partial_unchecked: str
    owner_check: str
    pr_unchecked: str
    new_po_gr: str
    credit_memo: str
    one_po: str
    several_pos: str
    one_pr: str
    several_prs: str


class Reasons(_M):
    no_requestor: str
    no_po_list: str
    po_not_listed: str
    no_receiver: str
    several_receivers: str


class ForYouTexts(_M):
    unread_po: str
    missing_headers: str
    unread_gr: str
    unread_follow_up: str
    no_follow_up_column: str


class RemindRules(_M):
    workbook: WorkbookRules
    rules: Timing
    owner_is: OwnerIs
    missing: Missing
    currency: Currency
    texts: Texts
    reasons: Reasons
    for_you: ForYouTexts


def load_remind(path: Path | None = None) -> RemindRules:
    with (path or RULES_DIR / "remind.toml").open("rb") as fh:
        return RemindRules.model_validate(tomllib.load(fh))
