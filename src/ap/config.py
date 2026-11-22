"""Machine settings (config/local.toml) and the sandbox guard.

Every path the program writes to must pass through ``Config.guard`` so that
nothing outside the sandbox root can be touched (CLAUDE.md hard rule 1).
"""

from __future__ import annotations

import os
import tomllib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = REPO_ROOT / "config" / "local.toml"


class OutsideSandboxError(Exception):
    """A path points outside the sandbox root."""


class Paths(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    sandbox_root: Path
    # Relative to sandbox_root.
    automation: Path
    tracker: Path
    # Relative to the automation folder.
    inbox: Path = Path("00 Inbox")
    sap_exports: Path = Path("SAP Exports")
    agent_state: Path = Path("_agent")
    review_workbook: Path = Path("AP Review.xlsx")


class Run(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    # "live" is not allowed until Stage B is approved (plan §6.6).
    mode: Literal["sandbox"] = "sandbox"


class Config(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    paths: Paths
    run: Run = Run()

    def guard(self, path: Path) -> Path:
        """Return ``path`` as an absolute path, or raise if it leaves the sandbox."""
        full = Path(os.path.abspath(path))
        root = Path(os.path.abspath(self.paths.sandbox_root))
        if not Path(os.path.normcase(full)).is_relative_to(os.path.normcase(root)):
            raise OutsideSandboxError(f"outside the sandbox: {full}")
        return full

    def _under_root(self, rel: Path) -> Path:
        return self.guard(self.paths.sandbox_root / rel)

    def _under_automation(self, rel: Path) -> Path:
        return self.guard(self.automation_dir / rel)

    @property
    def sandbox_root(self) -> Path:
        return self.guard(self.paths.sandbox_root)

    @property
    def automation_dir(self) -> Path:
        return self._under_root(self.paths.automation)

    @property
    def tracker_path(self) -> Path:
        return self._under_root(self.paths.tracker)

    @property
    def inbox_dir(self) -> Path:
        return self._under_automation(self.paths.inbox)

    @property
    def sap_exports_dir(self) -> Path:
        return self._under_automation(self.paths.sap_exports)

    @property
    def agent_state_dir(self) -> Path:
        return self._under_automation(self.paths.agent_state)

    @property
    def review_workbook_path(self) -> Path:
        return self._under_automation(self.paths.review_workbook)


def load_config(path: Path = DEFAULT_CONFIG) -> Config:
    with Path(path).open("rb") as fh:
        return Config.model_validate(tomllib.load(fh))
