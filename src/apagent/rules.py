"""Business rules kept as data in ``rules/`` so Arko can change them."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from apagent.config import REPO_ROOT

RULES_DIR = REPO_ROOT / "rules"


class Folders(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    ap: str
    not_recorded: str
    awaiting_payment: str
    vendor_files: str


class Company(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    code: str
    folder: str
    tracker_label: str
    # Month folder under Vendor\YYYY for paid invoices.
    paid_month_folder: Literal["MM", "MM YYYY"]


class CompanyRules(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    folders: Folders
    company: tuple[Company, ...]

    def by_code(self, code: str) -> Company:
        for c in self.company:
            if c.code == code:
                return c
        raise KeyError(code)


def load_companies(path: Path | None = None) -> CompanyRules:
    with (path or RULES_DIR / "companies.toml").open("rb") as fh:
        return CompanyRules.model_validate(tomllib.load(fh))
