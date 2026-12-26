"""Private copies of the tracker and the SAP exports (docs/PLAN.md §1: copies are read, never the
file Excel has open).

A copy is made again only when the source's time or size changed, and keeps the source's time, so
the engine can keep what it parsed. The exports' folder keeps its name: the date is in it.

Another version of a file gets a folder of its own, so a refresh that fails or refuses its files
never touches the copies of the last good one: Accrual and New Invoices read those again later.
"""

from __future__ import annotations

import hashlib
import io
import logging
import os
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

import openpyxl

from ap.claude_run import is_workbook
from ap.errors import APError
from ap.folders import _dirs, trackers
from ap.headings import headings
from ap.io.safe import WriteArea, read_steady
from ap.listing import PaidRow, cutoff

log = logging.getLogger(__name__)

EXPORTS = {
    "purchase order list": "Purchase Order list",
    "material documents": "Material Documents",
    "requisition to procurement": "Requisition to Procurement",
    "minor purchasing": "Minor Purchasing",
}
FOLDER_DATE = re.compile(r"(\d{1,2})[ ._-](\d{1,2})[ ._-](\d{4})")
SHEET = "AP Invoices"


def folder_date(name: str) -> date | None:
    m = FOLDER_DATE.search(name)
    try:
        return date(int(m.group(3)), int(m.group(1)), int(m.group(2))) if m else None
    except ValueError:
        return None


def say_day(day: date) -> str:
    return f"{day:%A}, {day:%B} {day.day}"


def _saved_on(path: Path) -> date:
    return datetime.fromtimestamp(path.stat().st_mtime).date()


def _say_age(files: dict[str, Path], day: date | None, today: date) -> tuple[date, list[str]]:
    """The day the exports are really from, and what to say when that is not today. Each file's
    own time counts: a folder made today can hold yesterday's file."""
    saved = {name: _saved_on(files[p]) for p, name in EXPORTS.items()}
    old = {name: d for name, d in saved.items() if d < today}
    if not old:
        return today, []
    first = min(old.values())
    if len(old) == len(saved):
        first = min(first, day) if day else first
        return first, [
            f"The SAP exports are from {say_day(first)}. Download today's four to be current."
        ]
    names = ", ".join(f"{name} ({d:%B} {d.day})" for name, d in old.items())
    return first, [f"Not all SAP exports are from today. Older: {names}. Download again."]


@dataclass
class ExportSet:
    """The four files AP uses, and what to tell the person about them."""

    folder: Path
    files: dict[str, Path]
    day: date  # the oldest file's
    fresh: bool  # all four are from today
    warnings: list[str] = field(default_factory=list)


def _find_files(folder: Path) -> dict[str, Path]:
    """The newest file of each of the four kinds in a folder (a second download is "… (1)")."""
    found: dict[str, tuple[float, Path]] = {}
    try:
        with os.scandir(folder) as it:
            entries = list(it)
    except OSError:
        return {}
    for e in entries:
        name = e.name.lower().replace("_", " ")
        if name.startswith("~$") or not name.endswith((".xlsx", ".xls")):
            continue
        for pattern in EXPORTS:
            if pattern in name:
                try:
                    saved = e.stat().st_mtime
                except OSError:
                    continue
                if pattern not in found or saved > found[pattern][0]:
                    found[pattern] = (saved, Path(e.path))
    return {p: path for p, (_, path) in found.items()}


def find_exports(folder: Path, today: date) -> ExportSet:
    """The newest dated folder that has all four files, and in words what is not as it should be."""
    if not folder.is_dir():
        raise APError("no_exports", "The “SAP Exports” folder was not found beside the tracker.")
    dated = [(d, p) for p in _dirs(folder) if (d := folder_date(p.name))]
    dated.sort(key=lambda x: (x[0], x[1].name), reverse=True)
    warnings: list[str] = []
    later = [p.name for d, p in dated if d > today]
    dated = [(d, p) for d, p in dated if d <= today]
    for day, path in [*dated, (None, folder)]:
        files = _find_files(path)
        if len(files) == len(EXPORTS):
            real_day, notes = _say_age(files, day, today)
            warnings += notes
            if later:
                warnings.append(
                    f"The exports folder “{later[0]}” is dated after today, so AP left it out."
                )
            return ExportSet(path, files, real_day, not notes, warnings)
        if files and not warnings:
            missing = ", ".join(n for p, n in EXPORTS.items() if p not in files)
            warnings.append(
                f"The newest SAP exports folder ({path.name}) has {len(files)} of 4 files. "
                f"Missing: {missing}."
            )
    undated = [p.name for p in _dirs(folder) if not folder_date(p.name) and _find_files(p)]
    if undated and not warnings:
        warnings.append(
            f"The exports folder “{undated[0]}” has no date AP knows. Name it like "
            f"{today.month} {today.day} {today.year}."
        )
    if later and not warnings:
        warnings.append(f"The exports folder “{later[0]}” is dated after today. Check its name.")
    raise APError(
        "no_exports",
        warnings[0] if warnings else "There are no SAP exports yet. Download the four files first.",
    )


class Copies:
    """The private copies in the cache of one AP folder."""

    def __init__(self, area: WriteArea, folder: Path, sleep: Callable[[float], None]) -> None:
        self.area = area
        self.folder = folder
        self.sleep = sleep
        self._seen: dict[Path, tuple[int, int]] = {}
        self._used: set[Path] = set()  # the folders of the last refresh that worked
        self._paid: tuple[tuple[int, int], list[dict]] | None = None
        self._older: tuple[tuple[str, int, int], int] | None = None

    def copy(self, source: Path, target: Path, what: str) -> tuple[Path, os.stat_result]:
        try:
            now = source.stat()
        except OSError:
            now = None
        if now is not None and self._have(target, now):
            return target, now
        data, st = self._read(source, what)
        self._write(target, data, st)
        return target, st

    def _have(self, target: Path, now: os.stat_result) -> bool:
        return (
            self._seen.get(target) == (now.st_mtime_ns, now.st_size)
            and target.is_file()
            and target.stat().st_size == now.st_size
        )

    def _read(self, source: Path, what: str) -> tuple[bytes, os.stat_result]:
        return read_steady(
            source,
            what,
            # an .xls is another format: only its size can be checked
            check=is_workbook if source.suffix.lower() == ".xlsx" else None,
            sleep=self.sleep,
        )

    def _write(self, target: Path, data: bytes, st: os.stat_result) -> None:
        self.area.write_bytes(target, data)
        os.utime(target, ns=(st.st_mtime_ns, st.st_mtime_ns))
        self._seen[target] = (st.st_mtime_ns, st.st_size)

    def _version(
        self, home: Path, inside: str, files: dict[Path, str]
    ) -> tuple[Path, dict[Path, os.stat_result]]:
        """These files in a folder named for this version of them. They are read before the folder
        is chosen, so a file saved meanwhile never lands among the copies of another version."""
        try:
            now = {p: p.stat() for p in files}
        except OSError:
            now = {}
        folder = home / _named(now) / inside
        if not now or not all(self._have(folder / p.name, st) for p, st in now.items()):
            read = {p: self._read(p, what) for p, what in files.items()}
            now = {p: st for p, (_, st) in read.items()}
            folder = home / _named(now) / inside
            for p, (data, st) in read.items():
                self._write(folder / p.name, data, st)
        self._tidy(home, home / _named(now))
        return folder, now

    def tracker(self, source: Path) -> tuple[Path, os.stat_result]:
        folder, now = self._version(self.folder / "tracker", "", {source: "The tracker"})
        return folder / source.name, now[source]

    def used(self, tracker: Path, exports: Path) -> None:
        """The refresh with these copies worked: they stay until another one has worked."""
        self._used = {tracker.parent, exports.parent}

    def _tidy(self, home: Path, target: Path) -> None:
        """Older copies go: they are AP's own, the originals stay where they are."""
        for path in list(home.iterdir()):
            if path == target or path in self._used:
                continue
            if path.is_dir():
                self.area.remove_tree(path)
            else:
                self.area.remove_file(path)  # by an older AP

    def rows_now(self, source: Path) -> list[dict]:
        """The tracker's rows as they are this moment. Not from the copy: a refresh may be writing
        it."""
        data, _ = read_steady(
            source, "The tracker", check=is_workbook, waits=(0.2, 0.5, 1.0), sleep=self.sleep
        )
        return _read_rows(data)

    def exports(self, found: ExportSet) -> Path:
        """The folder with the copies of the four files."""
        inside = found.folder.name if folder_date(found.folder.name) else "undated"
        files = {path: f"The “{EXPORTS[name]}” export" for name, path in found.files.items()}
        return self._version(self.folder / "exports", inside, files)[0]

    def older_tracker(self, folder: Path, current: Path, today: date) -> list[str]:
        """What to say when an older tracker beside the current one still has open invoices: AP
        shows only the current one."""
        older = [p for p in trackers(folder, today) if p != current]
        if not older:
            return []
        source = older[0]
        try:
            copy, st = self.copy(source, self.folder / "older" / source.name, "The older tracker")
            sig = (source.name, st.st_mtime_ns, st.st_size)
            if self._older is None or self._older[0] != sig:
                rows = [
                    r
                    for r in _read_rows(copy.read_bytes())
                    if not r["Payment Date"] and r["Paid By"].upper() != "N/A"
                ]
                self._older = (sig, len(rows))
        except Exception:
            log.warning("the older tracker could not be read", exc_info=True)
            return [f"AP reads “{current.name}”. The older “{source.name}” could not be checked."]
        n = self._older[1]
        if not n:
            return []
        are = "invoice is" if n == 1 else "invoices are"
        return [
            f"AP reads “{current.name}”. {n} {are} still open in “{source.name}”, and AP does not "
            "show them."
        ]

    def paid_rows(self, tracker: Path, today: date, last_run: date | None, state: dict):
        """Recorded and paid rows changed since the last run (or pending in it): their PDFs should
        be in the vendor's folder by now."""
        st = tracker.stat()
        sig = (st.st_mtime_ns, st.st_size)
        if self._paid is None or self._paid[0] != sig:
            self._paid = (sig, _read_rows(tracker.read_bytes()))
        since = cutoff(today, last_run)
        pending = {
            (str(r.get("invoice")), str(r.get("vendor")))
            for r in state.get("rows") or []
            if isinstance(r, dict)
        }
        out = []
        for r in self._paid[1]:
            if not (r["Payment Date"] and r["Date Recorded"]):
                continue
            recent = any(
                r[c] and r[c] >= since for c in ("Payment Date", "Date Recorded", "Last Update")
            )
            if recent or (r["Invoice #"], r["Vendor Name"]) in pending:
                out.append(PaidRow(company=r["Company"], vendor=r["Vendor Name"]))
        return list(dict.fromkeys(out))


def _named(files: dict[Path, os.stat_result]) -> str:
    """A short name that is the same only for the same files with the same time and size."""
    seen = sorted((str(p), st.st_mtime_ns, st.st_size) for p, st in files.items())
    return hashlib.sha256(repr(seen).encode("utf-8", "replace")).hexdigest()[:12]


def _read_rows(tracker: bytes) -> list[dict]:
    """The few tracker columns that finding and naming a PDF needs."""
    from ap.engine.util import as_date, money  # pandas comes with it, so only when needed

    dates = ("Payment Date", "Date Recorded", "Last Update", "Invoice Date")
    texts = ("Company", "Vendor Name", "Vendor ID", "Invoice #", "Paid By", "File Name")
    at = (*dates, *texts, "Amount")
    wb = openpyxl.load_workbook(io.BytesIO(tracker), read_only=True, data_only=True)
    try:
        if SHEET not in wb.sheetnames:
            return []
        cols: dict[str, int] | None = None
        out = []
        for row in wb[SHEET].iter_rows(values_only=True):
            if cols is None:
                names = headings(row, (*dates, *texts, "PR/PO"))
                if "Invoice #" in names and "PR/PO" in names:
                    cols = {n: names.index(n) for n in at if n in names}
                continue
            r: dict = {}
            for n in dates:
                v = row[cols[n]] if n in cols and cols[n] < len(row) else None
                r[n] = as_date(v)  # one typed as text counts, as it does for the engine
            for n in texts:
                v = row[cols[n]] if n in cols and cols[n] < len(row) else None
                if isinstance(v, float) and v.is_integer():
                    v = int(v)
                r[n] = str(v).strip() if v is not None else ""
            v = cols.get("Amount", len(row))
            r["Amount"] = money(row[v] if v < len(row) else None)
            r["Company"] = r["Company"][:4]  # "1391 - US"
            if r["Vendor Name"]:
                out.append(r)
        return out
    finally:
        wb.close()
