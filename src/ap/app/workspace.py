"""The demo folder (Arko, November 24, 2026; Decisions 50): a folder Arko picks where AP makes
``Inbox``, ``Pending Invoices``, ``Recorded Invoices`` and ``Paid Invoices`` and then works on it
end to end, with real files, while his own data is left alone.

- ``check_pick`` refuses a folder that is the drive root or the home folder itself, a system
  folder (Windows, Program Files, ProgramData, AppData), live AP data (anything whose path has
  an ``Accounts Payable`` part, anything in the folder that holds the configured sandbox, or a
  folder that holds the sandbox), unless it is inside the configured sandbox root.
- ``set_up`` makes only the missing ones of the four folders (never touching anything that is
  there, refusing links on the way) and the database; ``open_folder`` opens one set up before.
- The database is OUTSIDE the picked folder, which may be in OneDrive:
  ``%LOCALAPPDATA%\\AP\\Demo Folders\\<short hash of the real path>\\AP.sqlite``. The folders
  used are remembered in ``%LOCALAPPDATA%\\AP\\demo-folders.jsonl``, one line appended per
  set-up or open (never rewritten: the newest line per folder wins). Neither is ever deleted.
- In the picked folder nothing else is written except ``AP App`` (the ledger, kept originals),
  made when first needed.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import tomllib
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ap.app import settings_service
from ap.app.layout import APP_FOLDER, FLAT_FOLDERS
from ap.config import Config, Paths, StoreSettings, SyncedDatabaseError, User, app_data_dir
from ap.io.store_sqlite import SQLiteStore
from ap.rules import RULES_DIR, load_companies

log = logging.getLogger(__name__)

DATABASES = "Demo Folders"
DATABASE = "AP.sqlite"
REMEMBERED = "demo-folders.jsonl"
RULES = "demo_folders.toml"  # the names that mark live AP data (rules/, Arko may change them)
NOT_A_TRACKER = "No Tracker.xlsx"  # named in the config only; never made or read


class WorkspaceProblem(Exception):
    """A refused folder or a step that could not be done; the message is the sentence shown."""

    def __init__(self, message: str, code: str = "refused") -> None:
        super().__init__(message)
        self.code = code


@dataclass
class Workspace:
    """An open demo folder: its root, the ``Config`` (flat layout) and its own store."""

    root: Path
    config: Config
    store: SQLiteStore

    @property
    def name(self) -> str:
        return self.root.name


# -- which folders are refused ---------------------------------------------------------------

def _norm(path: Path) -> Path:
    return Path(os.path.normcase(os.path.abspath(path)))


def _inside(path: Path, root: Path) -> bool:
    return _norm(path).is_relative_to(_norm(root))


SYSTEM_VARS = ("SystemRoot", "WINDIR", "ProgramFiles", "ProgramFiles(x86)", "ProgramW6432",
               "ProgramData", "APPDATA", "LOCALAPPDATA")


def _home() -> Path:
    """The user's folder, from the environment as Windows sets it (USERPROFILE, else
    HOMEDRIVE + HOMEPATH), else HOME, else Python's own answer."""
    env = os.environ
    if env.get("USERPROFILE"):
        return Path(env["USERPROFILE"])
    if env.get("HOMEDRIVE") and env.get("HOMEPATH"):
        return Path(env["HOMEDRIVE"] + env["HOMEPATH"])
    if env.get("HOME"):
        return Path(env["HOME"])
    return Path.home()


def _system_roots() -> list[Path]:
    """Windows' own folders and every AppData folder (the app's own data is there too), all
    read from the environment: the folders named by ``SYSTEM_VARS``, ``<user folder>/AppData``
    and AP's own data folder. No name is refused just for containing "AppData"."""
    roots = [Path(v) for k in SYSTEM_VARS if (v := os.environ.get(k))]
    roots.append(_home() / "AppData")
    roots.append(app_data_dir())
    return roots


def _real(path: Path) -> Path:
    try:
        return path.resolve(strict=True)
    except OSError:
        raise WorkspaceProblem("That folder is not there (or cannot be opened just now). "
                               "Pick a folder that exists.", "not_found") from None


def check_pick(raw: Any, real: Config | None) -> Path:
    """The picked folder as its real path, or ``WorkspaceProblem`` with a plain sentence.

    ``real`` is the person's own config: a folder inside its sandbox root is allowed, and
    anything else in the library that holds the sandbox's company folder, or holding the sandbox,
    is refused. With no real config (``None``) there is no sandbox exception and no library is
    known, but the name rules still apply: a path part or a child folder that is live AP data by
    its name (``rules/demo_folders.toml`` and the company folders) is refused."""
    text = str(raw or "").strip()
    if not text or len(text) > 400 or "\x00" in text:
        raise WorkspaceProblem("Pick a folder.", "invalid_input")
    given = Path(text)
    if not given.is_absolute():
        raise WorkspaceProblem("Pick a folder with its full path.", "invalid_input")
    if given.is_symlink() or (hasattr(given, "is_junction") and given.is_junction()):
        raise WorkspaceProblem("That folder is a link or shortcut, so AP will not use it. "
                               "Pick the real folder.")
    path = _real(given)
    if not path.is_dir():
        raise WorkspaceProblem("That is a file, not a folder. Pick a folder.", "invalid_input")
    if path.parent == path:
        raise WorkspaceProblem("That is a whole drive. Make a folder on it for the demo and "
                               "pick that.")
    if _norm(path) == _norm(_home()):
        raise WorkspaceProblem("That is your whole user folder. Make a folder for the demo "
                               "(for example in Documents) and pick that.")
    if any(_inside(path, r) for r in _system_roots()):
        raise WorkspaceProblem("That is a Windows system or app folder (Windows, Program Files "
                               "or AppData). Pick a folder of your own, for example in "
                               "Documents.")
    sandbox = Path(real.paths.sandbox_root) if real is not None else None
    if sandbox is not None and _inside(path, sandbox):
        return path  # the sandbox is AP's own test area
    names = LiveNames.load()
    live = any(names.is_live(part) for part in (*path.parts, *given.parts))
    if sandbox is not None:
        library = _library_root(sandbox, names)
        if _inside(path, library) or _inside(sandbox, path):
            live = True  # in the library that holds the live company folders, or holds it
    if not live:
        live = any(names.is_live(child) for child in _children(path))
    if live:
        raise WorkspaceProblem("That folder is in or holds live AP data (a company or Accounts "
                               "Payable folder, or the Finance library). Pick a folder outside "
                               "it, for example in Documents.")
    return path


@dataclass(frozen=True)
class LiveNames:
    """The names that mark live AP data: ``rules/demo_folders.toml`` and the company folders
    and codes of ``rules/companies.toml``. All compared casefolded."""

    contains: tuple[str, ...]
    equals: tuple[str, ...]
    company_word: str
    companies: tuple[str, ...]
    codes: tuple[str, ...]

    @classmethod
    def load(cls) -> LiveNames:
        with (RULES_DIR / RULES).open("rb") as fh:
            raw = tomllib.load(fh)
        rules = load_companies()
        return cls(
            contains=tuple(str(x).casefold() for x in raw.get("contains", ())),
            equals=tuple(str(x).casefold() for x in raw.get("equals", ())),
            company_word=str(raw.get("company_word", "")).casefold(),
            companies=tuple(c.folder.casefold() for c in rules.company),
            codes=tuple(c.code.casefold() for c in rules.company))

    def is_company(self, part: str) -> bool:
        name = part.casefold().strip()
        if name in self.companies:
            return True
        return bool(self.company_word) and self.company_word in name and any(
            name.startswith(code) for code in self.codes)

    def is_live(self, part: str) -> bool:
        name = part.casefold().strip()
        return (any(w in name for w in self.contains) or name in self.equals
                or self.is_company(part))


def _library_root(sandbox: Path, names: LiveNames) -> Path:
    """The folder that holds the live company folders: the parent of the highest folder above
    the sandbox named as a company folder. Without one, the sandbox's own parent."""
    found = None
    for folder in Path(os.path.abspath(sandbox)).parents:
        if names.is_company(folder.name):
            found = folder
    return found.parent if found is not None else Path(os.path.abspath(sandbox)).parent


def _children(path: Path) -> list[str]:
    try:
        return [e.name for e in os.scandir(path) if e.is_dir(follow_symlinks=False)
                or e.is_symlink()]
    except OSError:
        return []


# -- where its database is, and which ones were used -----------------------------------------

def database_for(root: Path) -> Path:
    """``%LOCALAPPDATA%\\AP\\Demo Folders\\<hash>\\AP.sqlite`` for this real path."""
    key = hashlib.sha256(str(_norm(root)).encode("utf-8")).hexdigest()[:16]
    return app_data_dir() / DATABASES / key / DATABASE


def folder_config(root: Path, user: str) -> Config:
    """A ``Config`` on the demo folder: its sandbox root is the folder, the flat layout, AP's
    own files under ``AP App`` and the database outside the folder."""
    app = Path(APP_FOLDER)
    return Config(
        paths=Paths(sandbox_root=root, automation=Path("."), tracker=app / NOT_A_TRACKER,
                    inbox=app / "00 Inbox", sap_exports=app / "SAP Exports",
                    agent_state=app / "_agent", review_workbook=app / "AP Review.xlsx",
                    layout="flat"),
        store=StoreSettings(database=database_for(root), backups=app / "Backups"),
        user=User(name=user),
    )


def _remembered_path() -> Path:
    return app_data_dir() / REMEMBERED


def _remember(root: Path, event: str, now: datetime) -> None:
    """Append one line (never rewrites the file). A failure is logged, not shown."""
    line = json.dumps({"path": str(root), "event": event, "at": now.isoformat(timespec="seconds")})
    try:
        path = _remembered_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        log.exception("could not remember the demo folder %s", root)


def recent(limit: int = 10) -> list[dict[str, Any]]:
    """The demo folders used, newest first: ``{path, name, created, last_opened, present}``."""
    try:
        lines = _remembered_path().read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    found: dict[str, dict[str, Any]] = {}
    for raw in lines:
        try:
            item = json.loads(raw)
            path, at = str(item["path"]), str(item["at"])
        except (ValueError, KeyError, TypeError):
            continue
        key = str(_norm(Path(path)))
        entry = found.setdefault(key, {"path": path, "name": Path(path).name,
                                       "created": None, "last_opened": None})
        if item.get("event") == "created" and entry["created"] is None:
            entry["created"] = at
        entry["last_opened"] = at
    out = sorted(found.values(), key=lambda e: e["last_opened"] or "", reverse=True)[:limit]
    for e in out:
        try:
            e["present"] = Path(e["path"]).is_dir()
        except OSError:
            e["present"] = False
    return out


# -- set up and open -------------------------------------------------------------------------

def _open_store(config: Config) -> SQLiteStore:
    try:
        db = config.database_path  # refused when it would be in a synced folder
    except SyncedDatabaseError:
        raise WorkspaceProblem("AP's own data folder is inside a synced folder, so the demo "
                               "database cannot be kept safely. Tell Arko.") from None
    if _inside(db, config.sandbox_root):  # pragma: no cover - database_for never does this
        raise WorkspaceProblem("The demo database must not be inside the demo folder.")
    return SQLiteStore.open(db)


def _check_four(root: Path) -> None:
    """Each of the four folders that is there must be a real folder, not a link or a file."""
    for name in FLAT_FOLDERS:
        there = root / name
        if there.is_symlink() or there.is_junction() or (there.exists() and not there.is_dir()):
            raise WorkspaceProblem(f"{name} in that folder is a link, shortcut or file, so AP "
                                   "will not use the folder. Pick another one.")


def set_up(raw: Any, real: Config | None, user: str,
           now: datetime | None = None) -> tuple[Workspace, list[str]]:
    """Check the folder, make the missing ones of the four folders and the database (or open
    it if this folder was set up before). Returns the workspace and the folders made."""
    root = check_pick(raw, real)
    _check_four(root)
    config = folder_config(root, user)
    fresh = not config.database_path.exists()
    try:
        made = settings_service.create_missing_folders(config, load_companies(), None, user)
    except settings_service.SettingsProblem as exc:
        raise WorkspaceProblem(str(exc), exc.code) from None
    store = _open_store(config)
    for rel in made:
        store.add_record(settings_service.AREA, settings_service.FOLDERS_MADE, rel,
                         {"path": rel, "company": ""}, by=user, note="Set Up a Demo Folder")
    when = now or datetime.now(UTC)
    _remember(root, "created" if fresh else "opened", when)
    log.info("demo folder set up in %s (made %s)", root, made)
    return Workspace(root=root, config=config, store=store), made


def open_folder(raw: Any, real: Config | None, user: str,
                now: datetime | None = None) -> Workspace:
    """Open a demo folder set up before (its database is there). Nothing is made in it."""
    root = check_pick(raw, real)
    _check_four(root)
    config = folder_config(root, user)
    if not config.database_path.exists():
        raise WorkspaceProblem("That folder is not a demo folder yet. Use Set Up a Demo "
                               "Folder to make one there.", "not_set_up")
    store = _open_store(config)
    _remember(root, "opened", now or datetime.now(UTC))
    return Workspace(root=root, config=config, store=store)


def describe(ws: Workspace) -> dict[str, Any]:
    """What the page shows about the open demo folder."""
    return {"name": ws.name, "path": str(ws.root),
            "folders": [{"name": n, "present": (ws.root / n).is_dir()} for n in FLAT_FOLDERS]}
