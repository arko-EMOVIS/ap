"""Where the AP files are, and which folder this person uses.

Everything hangs off one folder: ``…/Finance NA - General/1391 - <name>/Accounts Payable``, the
one with the tracker. The other companies' folders are its neighbours. Only names are read here.
"""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from ap.errors import APError
from ap.io.safe import WriteArea, is_inside

log = logging.getLogger(__name__)

COMPANIES = ("1279", "1280", "1320", "1391")
MAIN = "1391"
GENERAL = "finance na - general"
AP_NAME = "Accounts Payable"
TRACKER = re.compile(r"^(20\d\d) Accounts Payable\.xlsx$", re.I)
COMPANY = re.compile(r"^(\d{4}) - ")
DATA_FOLDER = "AP Matching Data"
EXPORTS_FOLDER = "SAP Exports"
RESULTS = "ap-results.json"
SETUP = "ap-setup.json"  # what AP makes the settings from, the first time
SETTINGS = "ap-settings.json"
WORKBOOK = "AP Matching.xlsx"
SEARCH_DEPTH = 3  # home / company / library / …
SKIP = {"appdata", "node_modules", "library", "downloads", "pictures", "music", "videos"}


def app_dir() -> Path:
    """AP's own folder on this PC: settings, cache, logs. Never synced."""
    base = os.environ.get("LOCALAPPDATA")
    return (Path(base) if base else Path.home() / ".local" / "share") / "AP"


def _dirs(folder: Path) -> list[Path]:
    """The folders directly inside, sorted. A folder that cannot be listed counts as empty: this
    is only for looking around."""
    try:
        with os.scandir(folder) as it:
            return sorted(Path(e.path) for e in it if _is_dir(e))
    except OSError:
        return []


def _is_dir(entry: os.DirEntry[str]) -> bool:
    try:
        return entry.is_dir()
    except OSError:
        return False


def gone(folder: Path) -> str:
    return (
        f"The AP folder “{folder}” is not there. Check that OneDrive is running, then try again, "
        "or choose the folder."
    )


def find_tracker(folder: Path, today: date) -> Path | None:
    """The newest tracker. It is one long-running file, so its year may be long past; one that
    is dated after this year is not in use yet."""
    usable = trackers(folder, today)
    return usable[0] if usable else None


def trackers(folder: Path, today: date) -> list[Path]:
    """Every tracker in the folder, the newest year first."""
    found = []
    try:
        for name in os.listdir(folder):
            m = TRACKER.match(name)
            if m:
                found.append((int(m.group(1)), name))
    except OSError:
        return []
    return [folder / name for year, name in sorted(found, reverse=True) if year <= today.year]


@dataclass(frozen=True)
class Folders:
    """The places AP reads. Only ``data`` is ever written, through ``WriteArea``."""

    root: Path  # the 1391 "Accounts Payable" folder

    @property
    def data(self) -> Path:
        return self.root / DATA_FOLDER

    @property
    def exports(self) -> Path:
        return self.root / EXPORTS_FOLDER

    def tracker(self, today: date) -> Path | None:
        return find_tracker(self.root, today)

    @property
    def results(self) -> Path:
        return self.data / RESULTS

    @property
    def setup(self) -> Path:
        return self.data / SETUP

    @property
    def settings(self) -> Path:
        return self.data / SETTINGS

    @property
    def workbook(self) -> Path | None:
        """The *AP Matching* workbook: beside the tracker, or in the data folder."""
        found = [p / WORKBOOK for p in (self.root, self.data) if (p / WORKBOOK).is_file()]
        return max(found, key=lambda p: p.stat().st_mtime) if found else None

    def companies(self) -> dict[str, Path]:
        """Each company's ``Accounts Payable`` folder that is on this PC."""
        out: dict[str, Path] = {}
        for folder in _dirs(self.root.parent.parent):
            m = COMPANY.match(folder.name)
            if m and m.group(1) in COMPANIES and m.group(1) not in out:
                ap = folder / AP_NAME
                if ap.is_dir():
                    out[m.group(1)] = ap
        out[MAIN] = self.root
        return dict(sorted(out.items()))

    def owns(self, path: Path) -> bool:
        """The path is inside one of the four companies' AP folders."""
        return any(is_inside(path, root) for root in self.companies().values())


def is_ap_folder(folder: Path) -> bool:
    return folder.name.lower() == AP_NAME.lower() and folder.parent.name.startswith(MAIN + " - ")


def search(home: Path, today: date) -> Path | None:
    """Look under the person's home for the synced folder. Several: the one whose tracker was
    saved last."""
    found: list[Path] = []
    level = [home]
    for _ in range(SEARCH_DEPTH):
        deeper: list[Path] = []
        for folder in level:
            for sub in _dirs(folder):
                name = sub.name.lower()
                if name == GENERAL:
                    for company in _dirs(sub):
                        ap = company / AP_NAME
                        if is_ap_folder(ap) and find_tracker(ap, today):
                            found.append(ap)
                elif not name.startswith((".", "$")) and name not in SKIP:
                    deeper.append(sub)
        if found:
            break
        level = deeper
    if not found:
        return None

    def saved(ap: Path) -> float:
        tracker = find_tracker(ap, today)
        try:
            return tracker.stat().st_mtime if tracker else 0.0
        except OSError:
            return 0.0

    return max(found, key=saved)


def pick(folder: Path, today: date) -> Path:
    """The AP folder the person meant: the one picked, or one step above or below it."""
    for candidate in (folder, folder / AP_NAME, folder.parent):
        if is_ap_folder(candidate) and find_tracker(candidate, today):
            return candidate
    if is_ap_folder(folder):
        raise APError(
            "no_tracker",
            "There is no AP tracker (a file like “2026 Accounts Payable.xlsx”) there.",
        )
    raise APError(
        "wrong_folder",
        "That is not the 1391 “Accounts Payable” folder. Pick the folder that holds the tracker.",
    )


@dataclass
class Settings:
    """``settings.json`` in AP's own folder: which AP folder this person uses."""

    area: WriteArea
    path: Path
    values: dict = field(default_factory=dict)
    broken: bool = False  # a folder was chosen once, but the file cannot be read

    @classmethod
    def load(cls, area: WriteArea, path: Path) -> Settings:
        values: dict = {}
        broken = False
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                values = raw
            broken = not isinstance(raw, dict)
        except FileNotFoundError:
            pass
        except (OSError, ValueError):
            log.warning("the settings could not be read")
            broken = True
        return cls(area, path, values, broken)

    @property
    def folder(self) -> Path | None:
        value = self.values.get("folder")
        return Path(value) if isinstance(value, str) and value else None

    def remember(self, folder: Path) -> None:
        self.values = {**self.values, "version": 1, "folder": str(folder)}
        self.broken = False
        self.area.write_json(self.path, self.values)

    def save(self, **values: object) -> None:
        """Something small to remember. Not while the file cannot be read: it would replace it."""
        self.values = {**self.values, "version": 1, **values}
        if not self.broken:
            self.area.write_json(self.path, self.values)
