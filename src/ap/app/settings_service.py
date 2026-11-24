"""Settings, Folders and People (AP_Design.md §5.10): plain functions over a ``Config`` and a
``Store``. Folders are only ever made or shown inside the sandbox root; people are append-only
records (``area="settings", kind="person"``), and removing one marks them inactive.
"""

from __future__ import annotations

import logging
import os
import re
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from ap.app.demo import layout
from ap.config import Config, OutsideSandboxError
from ap.io.store import Store
from ap.rules import CompanyRules

log = logging.getLogger(__name__)

AREA = "settings"
PERSON = "person"
FOLDERS_MADE = "folders_made"
LOCATIONS_NOTE = "Folder locations are set in local.toml for now."


class SettingsProblem(Exception):
    """A refused request; the message is the sentence shown. ``code`` is the bridge error code."""

    def __init__(self, message: str, code: str = "invalid_input") -> None:
        super().__init__(message)
        self.code = code


# -- folders -------------------------------------------------------------------------------------

def folder_plan(config: Config, companies: CompanyRules) -> list[dict[str, Any]]:
    """Every folder the app expects, per company, with its absolute path (inside the sandbox):
    ``[{"company", "label", "folders": [{"key", "name", "path": Path}]}]``."""
    out = []
    for c in companies.company:
        ap_dir = config.guard(config.sandbox_root / c.folder / companies.folders.ap)
        names = [("inbox", layout.AP_INBOX), ("to_record", layout.TO_RECORD),
                 ("awaiting", layout.AWAITING_PAYMENT),
                 ("vendor_files", companies.folders.vendor_files)]
        out.append({
            "company": c.code, "label": c.tracker_label, "folder": c.folder,
            "folders": [{"key": k, "name": n, "path": config.guard(ap_dir / n)} for k, n in names],
        })
    return out


def _is_link(path: Path) -> bool:
    """A symlink, or on Windows a junction (OneDrive shortcuts and the like)."""
    isjunction = getattr(os.path, "isjunction", None)
    try:
        return path.is_symlink() or bool(isjunction and isjunction(path))
    except OSError:
        return True  # cannot tell: treat as a link, so nothing is made through it


def _safe_to_make(root: Path, path: Path) -> bool:
    """True only if every existing part of ``path`` below the root is a real folder (no link
    anywhere) and the nearest existing parent, links followed, is inside the sandbox root."""
    try:
        parts = path.relative_to(root).parts
    except ValueError:
        return False
    current, nearest = root, root
    for part in parts:
        current = current / part
        if _is_link(current):
            return False
        if not current.exists():
            break
        nearest = current
    try:
        real, real_root = nearest.resolve(strict=True), root.resolve(strict=True)
    except OSError:
        return False
    return Path(os.path.normcase(real)).is_relative_to(os.path.normcase(real_root))


def _present(path: Path) -> bool:
    try:
        return path.is_dir()
    except OSError:  # a locked or cloud-only placeholder: treat as not confirmed present
        return False


def folders_state(
    config: Config, companies: CompanyRules, *, paths: bool = True
) -> dict[str, Any]:
    """The sandbox root and each company's folders with Present / Missing. ``paths=False``
    leaves out the machine's paths (names and sandbox-relative paths only)."""
    root = config.sandbox_root
    result: dict[str, Any] = {
        "root": str(root) if paths else root.name,
        "root_name": root.name,
        "root_status": "Present" if _present(root) else "Missing",
        "note": LOCATIONS_NOTE,
        "companies": [],
        "missing": 0,
    }
    for c in folder_plan(config, companies):
        rows = []
        for f in c["folders"]:
            present = _present(f["path"])
            if not present:
                result["missing"] += 1
            rows.append({
                "key": f["key"], "name": f["name"],
                "relative": f["path"].relative_to(root).as_posix(),
                "path": str(f["path"]) if paths else None,
                "status": "Present" if present else "Missing",
            })
        result["companies"].append({"company": c["company"], "label": c["label"],
                                    "folders": rows})
    return result


def create_missing_folders(
    config: Config, companies: CompanyRules, store: Store | None, by: str
) -> list[str]:
    """Make the folders that are missing, inside the sandbox root only. Never touches one that
    exists, never makes the root itself. Returns the sandbox-relative paths made; each is
    logged (and kept as a record in the store when there is one)."""
    root = config.sandbox_root
    if not _present(root):
        raise SettingsProblem(
            "The sandbox root is not there, so AP will not make folders. "
            f"{LOCATIONS_NOTE}", "refused")
    made: list[str] = []
    for c in folder_plan(config, companies):
        for f in c["folders"]:
            path: Path = f["path"]
            if path.exists() or path.is_symlink():
                continue
            if not _safe_to_make(root, path):
                raise SettingsProblem(
                    f"{f['name']} for {c['company']} cannot be made: a folder on the way is a "
                    "link or shortcut that may lead outside the AP folders.", "refused")
            try:
                config.guard(path)
                path.mkdir(parents=True, exist_ok=False)
            except FileExistsError:
                continue
            except OutsideSandboxError:
                raise SettingsProblem("That folder is outside the sandbox.", "refused") from None
            except OSError:
                raise SettingsProblem(
                    f"{f['name']} could not be made. OneDrive may be busy; try again in a moment.",
                    "failed") from None
            rel = path.relative_to(root).as_posix()
            made.append(rel)
            log.info("folder made inside the sandbox: %s (by %s)", rel, by)
            if store is not None:
                store.add_record(AREA, FOLDERS_MADE, rel, {"path": rel, "company": c["company"]},
                                 by=by, note="Create Missing Folders")
    return made


def folder_to_open(
    config: Config, companies: CompanyRules, company: Any, key: Any
) -> Path:
    """The real folder for ``(company, key)`` (``key="root"`` for the sandbox root): it must
    exist and, with links followed, still be inside the sandbox root."""
    root = config.sandbox_root
    if key == "root":
        path = root
    else:
        match = next((f["path"] for c in folder_plan(config, companies)
                      if c["company"] == company for f in c["folders"] if f["key"] == key), None)
        if match is None:
            raise SettingsProblem("There is no folder like that.", "not_found")
        path = match
    try:
        real, real_root = path.resolve(strict=True), root.resolve(strict=True)
    except OSError:
        raise SettingsProblem(f"{path.name} is not there. Use Create Missing Folders.",
                              "not_found") from None
    if not Path(os.path.normcase(real)).is_relative_to(os.path.normcase(real_root)):
        raise SettingsProblem("That folder is outside the AP folders, so AP will not open it.",
                              "refused")
    if not real.is_dir():
        raise SettingsProblem(f"{path.name} is not a folder.", "refused")
    return real


def show_in_explorer(path: Path, startfile: Callable[[str], None] | None) -> None:
    opener = startfile or getattr(os, "startfile", None)
    if opener is None:
        raise SettingsProblem("Show in Explorer works on Windows only.", "not_available")
    try:
        opener(str(path))
    except OSError:
        raise SettingsProblem(f"Windows could not open {path.name}.", "not_available") from None


# -- people (the Directory) ----------------------------------------------------------------------

NAME_MAX, EMAIL_MAX, DEPT_MAX = 100, 200, 100
_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


def _clean(value: Any, what: str, limit: int, *, required: bool = False) -> str | None:
    if value is not None and not isinstance(value, str):
        raise SettingsProblem(f"The {what} must be text.")
    text = " ".join((value or "").split())
    if not text:
        if required:
            raise SettingsProblem(f"The {what} cannot be blank.")
        return None
    if len(text) > limit:
        raise SettingsProblem(f"The {what} is longer than {limit} characters.")
    return text


def _person(rec_data: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "name": rec_data.get("name", ""), "email": rec_data.get("email"),
        "manager": rec_data.get("manager"), "department": rec_data.get("department"),
        "active": bool(rec_data.get("active", True)),
    }


def list_people(store: Store) -> list[dict[str, Any]]:
    people = [_person(r.data) | {"changed_at": r.at.isoformat(), "changed_by": r.by}
              for r in store.records(AREA, PERSON)]
    return sorted(people, key=lambda p: (not p["active"], p["name"].casefold()))


def _check_manager(
    name: str, manager: str | None, people: dict[str, dict[str, Any]]
) -> str | None:
    """Checks the manager and returns the name as the Directory spells it."""
    if manager is None:
        return None
    if manager.casefold() == name.casefold():
        raise SettingsProblem("A person cannot be their own manager.")
    known = {k.casefold(): v for k, v in people.items()}
    if manager.casefold() not in known:
        raise SettingsProblem(f"{manager} is not in the Directory. Add them first.")
    canonical = known[manager.casefold()]["name"]
    seen, current = {name.casefold()}, known[manager.casefold()]
    while current:  # walk up: a manager chain must never come back to this person
        key = current["name"].casefold()
        if key in seen:
            raise SettingsProblem(f"{manager} reports to {name} already, so that would be a loop.")
        seen.add(key)
        nxt = current.get("manager")
        current = known.get(nxt.casefold()) if nxt else None
    return canonical


def _fields(raw: Mapping[str, Any], name: str, people: dict[str, dict[str, Any]],
            current: Mapping[str, Any] | None = None) -> dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise SettingsProblem("That person is not valid.")
    base = dict(current or {"email": None, "manager": None, "department": None, "active": True})
    for key in raw:
        if key not in ("name", "email", "manager", "department", "active"):
            raise SettingsProblem("That person has a field AP does not know.")
    if "email" in raw:
        email = _clean(raw["email"], "email", EMAIL_MAX)
        if email is not None and not _EMAIL.fullmatch(email):
            raise SettingsProblem("The email must look like name@company.com.")
        base["email"] = email
    if "manager" in raw:
        base["manager"] = _clean(raw["manager"], "manager", NAME_MAX)
    if "department" in raw:
        base["department"] = _clean(raw["department"], "department", DEPT_MAX)
    if "active" in raw:
        if not isinstance(raw["active"], bool):
            raise SettingsProblem("Active must be yes or no.")
        base["active"] = raw["active"]
    base["manager"] = _check_manager(name, base["manager"], people)
    return {"name": name, "email": base["email"], "manager": base["manager"],
            "department": base["department"], "active": base["active"]}


def _by_name(store: Store) -> dict[str, dict[str, Any]]:
    return {r.key: _person(r.data) for r in store.records(AREA, PERSON)}


def add_person(store: Store, raw: Any, by: str) -> dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise SettingsProblem("That person is not valid.")
    name = _clean(raw.get("name"), "name", NAME_MAX, required=True)
    assert name is not None
    people = _by_name(store)
    if name.casefold() in {k.casefold() for k in people}:
        raise SettingsProblem(f"{name} is already in the Directory.")
    data = _fields({k: v for k, v in raw.items() if k != "name"}, name, people)
    store.add_record(AREA, PERSON, name, data, by=by, note="Person added")
    return data


def update_person(store: Store, name: Any, raw: Any, by: str) -> dict[str, Any]:
    """Change email, manager, department or active. The name is the key and is not renamed."""
    people = _by_name(store)
    if not isinstance(name, str) or name not in people:
        raise SettingsProblem("That person is not in the Directory.", "not_found")
    if isinstance(raw, Mapping) and "name" in raw and raw["name"] != name:
        raise SettingsProblem("A name cannot be changed. Add the person again under the new "
                              "name and mark this one inactive.")
    fields = {k: v for k, v in (raw or {}).items() if k != "name"} if isinstance(raw, Mapping) \
        else raw
    data = _fields(fields, name, people, current=people[name])
    if data == people[name]:
        return data
    note = "Marked inactive" if people[name]["active"] and not data["active"] else (
        "Marked active" if not people[name]["active"] and data["active"] else "Person changed")
    store.add_record(AREA, PERSON, name, data, by=by, note=note)
    return data
