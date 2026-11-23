"""``rules/sap_entry.toml``: the copy boxes of the Record Invoice page, as data.

Claude's reading of SAP's invoice screen until it is mapped with Arko (AP_Plan.md section 13
#5). Remapping the helper is a change to that file, not to code.
"""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from ap.rules import RULES_DIR

Format = Literal["text", "date", "money"]


class Box(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    key: str
    label: str
    source: str
    format: Format = "text"
    edit: str | None = None


class GlColumn(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    key: str
    label: str
    format: Format = "text"


class TextRule(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    template: str = "{vendor} Inv. {number}"


class PoLines(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    boxes: tuple[str, ...] = ("po", "amount")


class SapEntryRules(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    box: tuple[Box, ...]
    text: TextRule = TextRule()
    po_lines: PoLines = PoLines()
    gl_column: tuple[GlColumn, ...]


def load_sap_entry(path: Path | None = None) -> SapEntryRules:
    with (path or RULES_DIR / "sap_entry.toml").open("rb") as fh:
        return SapEntryRules.model_validate(tomllib.load(fh))
