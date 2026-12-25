"""Is an SAP export whole enough to work from?

A file can open and still hold nothing: SAP saves the headings alone when the selection was wrong.
The engine would then say every PO is gone. So each file is counted before it is used: a missing
column, no row, or no row of our companies stops the refresh. So does a Purchase Order list or a
Material Documents file with under half the rows of the last good one; the other two can really
be small, so there AP only says it. Requisition to Procurement and Minor Purchasing have the same
columns: when they have the same rows too, one of them was saved under the other's name.
"""

from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path
from typing import Any

import openpyxl

from ap.errors import APError
from ap.headings import headings
from ap.io.safe import WriteArea

log = logging.getLogger(__name__)

MUST_BE_WHOLE = ("Purchase Order list", "Material Documents")
ALIKE = ("Requisition to Procurement", "Minor Purchasing")
COMPANY = {"Material Documents": "Plant"}  # the others have a Company Code


def _whole(value: Any) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError, OverflowError):
        return 0


def count_rows(path: Path, name: str) -> tuple[int, list[str], str]:
    """How many rows are our companies', what is wrong with the file in words (if anything), and
    for the two that are ``ALIKE`` a short text that is the same only when their rows are."""
    from ap.engine import loading  # lazily: it brings pandas

    kind = next(k for k, label in loading.EXPORTS.items() if label == name)
    ours = loading.PLANT_TO_COMPANY if name in COMPANY else loading.OUR_COMPANIES
    book = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        sheet = book.worksheets[0]
        sheet.reset_dimensions()  # some programs write a wrong size into the file
        rows = sheet.iter_rows(values_only=True)
        heads = headings(next(rows, ()), loading._NEEDED[kind])
        gone = [c for c in loading._NEEDED[kind] if c not in heads]
        if gone:
            named = ", ".join(f"“{c}”" for c in gone[:3]) + (" and more" if len(gone) > 3 else "")
            return 0, [f"has no column {named}"], ""
        col = heads.index(COMPANY.get(name, "Company Code"))
        needed = [heads.index(c) for c in loading._NEEDED[kind]] if name in ALIKE else []
        lines: set[str] = set()
        every = found = 0
        for row in rows:
            if any(v is not None and v != "" for v in row):
                every += 1
                found += col < len(row) and _whole(row[col]) in ours
                if needed:
                    lines.add(repr([row[j] if j < len(row) else None for j in needed]))
    finally:
        book.close()
    if not every:
        return 0, ["has headings but no rows"], ""
    if not found:
        return 0, ["has no rows for our companies"], ""
    content = hashlib.sha256("\n".join(sorted(lines)).encode("utf-8", "replace")).hexdigest()
    return found, [], content if needed else ""


class Counts:
    """The rows of the last good files, in the cache."""

    def __init__(self, area: WriteArea, path: Path) -> None:
        self.area, self.path = area, path
        self._next: dict[str, dict[str, Any]] = {}

    def _last(self) -> dict[str, Any]:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return raw if isinstance(raw, dict) else {}

    def check(self, folder: Path, files: dict[str, Path], strict: bool) -> list[str]:
        """What to say about files that are used all the same. Raises an ``APError`` that names
        every file that cannot be used. ``strict``: there is an earlier result to keep, so a
        small Purchase Order list or Material Documents file is not used either."""
        last = self._last()
        self._next = {}
        bad: list[str] = []
        notes: list[str] = []
        for name, path in files.items():
            if path.suffix.lower() != ".xlsx":
                continue  # an old .xls: the engine reads it, or says that it cannot
            st = path.stat()
            sig = [folder.name, path.name, st.st_mtime_ns, st.st_size]
            before = last.get(name)
            before = before if isinstance(before, dict) else {}
            known = name not in ALIKE or before.get("content")  # not in a file by an older AP
            if before.get("sig") == sig and known:  # the same file, compared as it was then
                self._next[name] = before
                rows, than = _whole(before.get("rows")), _whole(before.get("than"))
            else:
                rows, wrong, content = count_rows(path, name)
                if wrong:
                    bad.append(f"“{name}” {wrong[0]}")
                    continue
                than = _whole(before.get("than" if before.get("sig") == sig else "rows"))
                self._next[name] = {"sig": sig, "rows": rows, "than": than}
                if content:
                    self._next[name]["content"] = content
            if rows * 2 < than:
                small = f"“{name}” has {rows:,} rows for our companies, the one before had {than:,}"
                if name in MUST_BE_WHOLE and strict and before.get("sig") != sig:
                    bad.append(small)
                else:
                    notes.append(f"{small}. Check that the download is complete.")
        one, two = (self._next.get(name, {}).get("content") for name in ALIKE)
        if one and one == two:
            bad.append(
                f"“{ALIKE[0]}” and “{ALIKE[1]}” have the same rows, so one of them is the wrong "
                "file"
            )
        if bad:
            raise APError(
                "bad_export",
                f"The SAP exports in “{folder.name}” were not used: {'; '.join(bad)}. "
                "Download again, then refresh.",
            )
        return notes

    def keep(self) -> None:
        """The refresh with these files worked: compare the next ones with them."""
        if not self._next or self._next == self._last():
            return
        try:
            self.area.write_json(self.path, {**self._last(), **self._next})
        except (OSError, APError):
            log.warning("the export counts could not be kept", exc_info=True)
