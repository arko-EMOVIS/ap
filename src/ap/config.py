"""Machine settings (config/local.toml) and the sandbox guard.

Every path the program writes to must pass through ``Config.guard`` so that
nothing outside the sandbox root can be touched (CLAUDE.md hard rule 1).
"""

from __future__ import annotations

import getpass
import os
import tomllib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = REPO_ROOT / "config" / "local.toml"


class OutsideSandboxError(Exception):
    """A path points outside the sandbox root."""


class SyncedDatabaseError(Exception):
    """The database path is inside a synced folder (OneDrive, SharePoint, the sandbox)."""


def _synced_roots() -> list[Path]:
    """OneDrive's folders as Windows names them (OneDrive, OneDriveCommercial, …)."""
    return [Path(v) for k, v in os.environ.items() if k.casefold().startswith("onedrive") and v]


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
    # How the invoice folders are laid out (ap.app.layout): "company" is the real per-company
    # tree (AP Inbox, 1 To Record, 2 Awaiting Payment, Vendors' Files); "flat" is a demo folder
    # (Inbox, Pending Invoices, Recorded Invoices, Paid Invoices directly under the root).
    layout: Literal["company", "flat"] = "company"


class Run(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    # "live" is not allowed until Stage B is approved (plan §6.6).
    mode: Literal["sandbox"] = "sandbox"


def app_data_dir() -> Path:
    """AP's own folder for this Windows user (%LOCALAPPDATA%\\AP): outside OneDrive, the repo
    and the AP data folders. The page's settings and the database live here."""
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".local" / "share")
    return Path(base) / "AP"


class StoreSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    # The database file. Empty means %LOCALAPPDATA%\AP\AP.sqlite. Never inside OneDrive or
    # the sandbox: a database that OneDrive syncs while it is written can be damaged (§9.1).
    database: Path | None = None
    # Daily backups (new dated files, never overwritten), relative to the automation folder.
    backups: Path = Path("AP App") / "Backups"


class User(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    # The name written in the history for this laptop's changes. Empty means the Windows
    # user name.
    name: str = ""


class Config(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    paths: Paths
    run: Run = Run()
    store: StoreSettings = StoreSettings()
    user: User = User()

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

    @property
    def database_path(self) -> Path:
        """The database file; refused when it sits in a synced folder."""
        return self.check_database_path(self.store.database or app_data_dir() / "AP.sqlite")

    def check_database_path(self, path: Path) -> Path:
        """``path`` as an absolute path, or ``SyncedDatabaseError`` when it is in the sandbox,
        a OneDrive folder, or anywhere in the Windows profile outside %LOCALAPPDATA% (where
        SharePoint libraries sync, e.g. ``%USERPROFILE%\\<Org>\\<Site> - Documents``)."""
        path = Path(os.path.abspath(path))

        def under(root: str | Path) -> bool:
            return Path(os.path.normcase(path)).is_relative_to(
                os.path.normcase(os.path.abspath(root)))

        inside = any(under(r) for r in [Path(self.paths.sandbox_root), *_synced_roots()])
        profile, local = os.environ.get("USERPROFILE"), os.environ.get("LOCALAPPDATA")
        if profile and under(profile) and not (local and under(local)):
            inside = True
        if inside or any(part.casefold().startswith("onedrive") for part in path.parts):
            raise SyncedDatabaseError(
                "the database must not be in a synced folder (OneDrive, SharePoint, the "
                f"sandbox, or the Windows profile outside AppData\\Local): {path}"
            )
        return path

    @property
    def backups_dir(self) -> Path:
        return self._under_automation(self.store.backups)

    @property
    def user_name(self) -> str:
        return self.user.name.strip() or getpass.getuser()


def load_config(path: Path = DEFAULT_CONFIG) -> Config:
    with Path(path).open("rb") as fh:
        return Config.model_validate(tomllib.load(fh))
