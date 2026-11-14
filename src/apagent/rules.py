"""Business rules kept as data in ``rules/`` so Arko can change them."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from apagent.config import REPO_ROOT
from apagent.money import ExactDecimal, Money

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
    # True when this company's POs are raised without GST and QST, so the GR
    # is compared with the invoice amount less GST and QST.
    po_excludes_gst_qst: bool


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


class NamingRules(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    # Characters Windows does not allow in a file name, and what replaces them.
    forbidden: tuple[str, ...]
    replacement: str
    # Prefix in front of the amount, by Currency; default for anything else.
    currency_prefix: dict[str, str]
    default_currency_prefix: str

    @model_validator(mode="after")
    def _check(self) -> NamingRules:
        if any(len(ch) != 1 for ch in self.forbidden):
            raise ValueError("each forbidden entry must be a single character")
        used = self.replacement + self.default_currency_prefix + "".join(
            self.currency_prefix.values()
        )
        if not self.replacement or any(ch in self.forbidden for ch in used):
            raise ValueError("replacement and prefixes must not use a forbidden character")
        return self


class GrTolerance(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    # Plan §12.1 #5: a shortfall up to this % of the net amount, and never
    # more than the cap, still counts as GR = Yes.
    percent_of_net: ExactDecimal = Field(ge=0, le=100)
    cap: Money = Field(ge=0)


class MatchingRules(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    gr_tolerance: GrTolerance


def load_naming(path: Path | None = None) -> NamingRules:
    with (path or RULES_DIR / "naming.toml").open("rb") as fh:
        return NamingRules.model_validate(tomllib.load(fh))


def load_matching(path: Path | None = None) -> MatchingRules:
    with (path or RULES_DIR / "matching.toml").open("rb") as fh:
        return MatchingRules.model_validate(tomllib.load(fh))
