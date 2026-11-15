"""Find the four SAP export files in a folder and load them (read-only)."""

from __future__ import annotations

from pathlib import Path

from apagent.exports import KIND_LABELS, ExportSet, build_export_set
from apagent.io.files import FileBusyError
from apagent.io.tables import Table, TableError, read_table
from apagent.rules import CompanyRules, ExportRules
from apagent.vendor_items import VendorItems, build_vendor_items


def find_export_files(folder: Path, rules: ExportRules) -> dict[str, Path]:
    """The newest ``.xlsx`` directly in ``folder`` for each kind of export."""
    if not folder.is_dir():
        return {}
    found: dict[str, tuple[float, Path]] = {}
    for path in folder.iterdir():
        if path.suffix.lower() != ".xlsx" or path.name.startswith("~$") or not path.is_file():
            continue
        try:
            stamp = path.stat().st_mtime
        except OSError:
            continue
        for kind, spec in rules.kinds.items():
            if (
                spec.words.lower() in path.name.lower()
                and stamp >= found.get(kind, (-1.0, path))[0]
            ):
                found[kind] = (stamp, path)
    return {kind: found[kind][1] for kind in rules.kinds if kind in found}


def find_vendor_items_files(folder: Path, rules: ExportRules) -> list[Path]:
    """The newest Vendor Items ``.xlsx`` for each company in ``folder``.

    The export comes as one file per company ("1391 Vendor Items ...xlsx"), so
    files are grouped by what stands in front of the words in the name and the
    newest of each group is taken. Empty when the kind is not declared.
    """
    spec = rules.vendor_items
    if spec is None or not folder.is_dir():
        return []
    words = spec.words.lower()
    found: dict[str, tuple[float, Path]] = {}
    for path in folder.iterdir():
        name = path.name.lower()
        if path.suffix.lower() != ".xlsx" or name.startswith("~$") or words not in name:
            continue
        try:
            if not path.is_file():
                continue
            stamp = path.stat().st_mtime
        except OSError:
            continue
        group = name.partition(words)[0].strip()
        if stamp >= found.get(group, (-1.0, path))[0]:
            found[group] = (stamp, path)
    return [p for _, p in sorted(found.values(), key=lambda v: v[1].name)]


def load_vendor_items(folder: Path, rules: ExportRules, companies: CompanyRules) -> VendorItems:
    """Read what is there, read-only. No file, or a busy one, is a note and never
    an error: the "already posted" check then simply says nothing."""
    spec = rules.vendor_items
    if spec is None:
        return VendorItems()
    tables: dict[str, Table] = {}
    problems: list[str] = []
    for path in find_vendor_items_files(folder, rules):
        try:
            tables[path.name] = read_table(path, spec.sheet)
        except (FileBusyError, TableError) as exc:
            problems.append(f"Vendor Items file could not be read: {exc}")
    result = build_vendor_items(tables, spec, companies)
    return result.model_copy(update={"problems": result.problems + tuple(problems)})


def load_exports(folder: Path, rules: ExportRules, companies: CompanyRules) -> ExportSet:
    """Read what is there. A busy or unreadable file becomes a problem, not an error."""
    tables: dict[str, Table] = {}
    problems: list[str] = []
    for kind, path in find_export_files(folder, rules).items():
        try:
            tables[kind] = read_table(path, rules.kinds[kind].sheet)
        except (FileBusyError, TableError) as exc:
            problems.append(f"{KIND_LABELS[kind]} file could not be read: {exc}")
    result = build_export_set(tables, rules, companies)
    return result.model_copy(update={"problems": result.problems + tuple(problems)})
