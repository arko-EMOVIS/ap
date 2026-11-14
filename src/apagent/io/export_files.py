"""Find the four SAP export files in a folder and load them (read-only)."""

from __future__ import annotations

from pathlib import Path

from apagent.exports import KIND_LABELS, ExportSet, build_export_set
from apagent.io.files import FileBusyError
from apagent.io.tables import Table, TableError, read_table
from apagent.rules import CompanyRules, ExportRules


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
