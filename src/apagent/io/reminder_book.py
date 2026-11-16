"""Read the paste layout of the AP Reminder Emails workbook (plan §6.7). Read only.

The workbook (an .xlsm with a macro) is never changed: it is opened read-only with openpyxl and
never saved, and its table definition is read straight from the file's XML. Only the header
names of the table are taken; nothing else in it (the Directory sheet holds employee email
addresses) is read.
"""

from __future__ import annotations

import posixpath
import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree

import openpyxl
from openpyxl.utils import column_index_from_string

from apagent.config import Config
from apagent.remind_rules import WorkbookRules

_NS = {
    "m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
}
_REF = re.compile(r"\$?([A-Z]+)\$?([0-9]+):\$?([A-Z]+)\$?([0-9]+)")


class ReminderBookError(Exception):
    """The workbook's paste layout could not be read; the message is for a person."""


def reminder_book_path(config: Config, rules: WorkbookRules) -> Path:
    """The workbook's path under the sandbox root. Raises ``OutsideSandboxError`` for a path
    that leaves the sandbox (an absolute path, or one that climbs out with ``..``)."""
    return config.guard(config.sandbox_root / rules.path)


def _target(base: str, target: str) -> str:
    if target.startswith("/"):
        return target.lstrip("/")
    return posixpath.normpath(posixpath.join(posixpath.dirname(base), target))


def _table_ref(path: Path, sheet: str, table: str) -> tuple[str, list[str]]:
    """(the table's cell range, its column names) from the file's XML."""
    with zipfile.ZipFile(path) as z:
        book = ElementTree.fromstring(z.read("xl/workbook.xml"))
        rid = None
        for s in book.iterfind("m:sheets/m:sheet", _NS):
            if s.get("name") == sheet:
                rid = s.get(f"{{{_NS['r']}}}id")
        if rid is None:
            raise ReminderBookError(f"no sheet named {sheet!r}")
        rels = ElementTree.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        sheet_part = next((_target("xl/workbook.xml", r.get("Target", ""))
                           for r in rels.iterfind("rel:Relationship", _NS)
                           if r.get("Id") == rid), None)
        if sheet_part is None:
            raise ReminderBookError(f"sheet {sheet!r} has no part in the file")
        rels_name = posixpath.join(posixpath.dirname(sheet_part), "_rels",
                                   posixpath.basename(sheet_part) + ".rels")
        if rels_name not in z.namelist():
            raise ReminderBookError(f"no table {table!r} on sheet {sheet!r}")
        for r in ElementTree.fromstring(z.read(rels_name)).iterfind("rel:Relationship", _NS):
            if not r.get("Type", "").endswith("/table"):
                continue
            root = ElementTree.fromstring(z.read(_target(sheet_part, r.get("Target", ""))))
            if table not in (root.get("name"), root.get("displayName")):
                continue
            names = [c.get("name", "") for c in root.iterfind("m:tableColumns/m:tableColumn", _NS)]
            return root.get("ref", ""), names
    raise ReminderBookError(f"no table {table!r} on sheet {sheet!r}")


def read_paste_headers(path: Path, rules: WorkbookRules) -> tuple[str, ...]:
    """The paste columns' header names: the table's columns after the first (Skip), up to and
    including ``rules.paste_until``, as the header cells hold them (the table's own column name
    where a header cell is empty).

    Raises ``ReminderBookError`` (a message for a person) when the file is empty, not a
    workbook, or has no such sheet, table or column. Only reads; the file is never changed."""
    try:
        if path.stat().st_size == 0:
            raise ReminderBookError("the file is empty (not synced yet?)")
        ref, names = _table_ref(path, rules.sheet, rules.table)
        match = _REF.fullmatch(ref)
        if match is None:
            raise ReminderBookError(f"the table's range {ref!r} cannot be read")
        first, row = column_index_from_string(match.group(1)), int(match.group(2))
        last = column_index_from_string(match.group(3))
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        try:
            cells = next(wb[rules.sheet].iter_rows(
                min_row=row, max_row=row, min_col=first, max_col=last, values_only=True), ())
        finally:
            wb.close()
    except ReminderBookError:
        raise
    except Exception as exc:  # any failure to open or read becomes a message
        raise ReminderBookError(f"{type(exc).__name__}: {str(exc)[:100]}") from exc
    heads = []
    for i, name in enumerate(names):
        cell = cells[i] if i < len(cells) else None
        text = " ".join(str(cell).split()) if cell is not None and str(cell).strip() else name
        heads.append(text)
    if " ".join(heads[0].split()).casefold() != "skip":
        raise ReminderBookError("the table's first column is not 'Skip'")
    want = " ".join(rules.paste_until.split()).casefold()
    for i, h in enumerate(heads):
        if i > 0 and " ".join(h.split()).casefold() == want:
            return tuple(heads[1:i + 1])
    raise ReminderBookError(f"the table has no column {rules.paste_until!r}")
