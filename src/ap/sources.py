"""Private copies of the tracker and the SAP exports (docs/PLAN.md §1: copies are read, never the
file Excel has open).

A copy is made again only when the source's time or size changed, and keeps the source's time, so
the engine can keep what it parsed. The exports' folder keeps its name: the date is in it.
"""

from __future__ import annotations

import io
import os
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

import openpyxl

from ap.claude_run import is_workbook
from ap.errors import APError
from ap.folders import _dirs
from ap.io.safe import WriteArea, read_steady
from ap.listing import PaidRow, cutoff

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


@dataclass
class ExportSet:
    """The four files AP uses, and what to tell the person about them."""

    folder: Path
    files: dict[str, Path]
    day: date | None
    fresh: bool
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
            fresh = day == today or any(
                datetime.fromtimestamp(f.stat().st_mtime).date() == today for f in files.values()
            )
            if not fresh:
                when = f"from {say_day(day)}" if day else "not from today"
                warnings.append(f"The SAP exports are {when}. Download today's four to be current.")
            if later:
                warnings.append(
                    f"The exports folder “{later[0]}” is dated after today, so AP left it out."
                )
            return ExportSet(path, files, day, fresh, warnings)
        if files and not warnings:
            missing = ", ".join(n for p, n in EXPORTS.items() if p not in files)
            warnings.append(
                f"The newest SAP exports folder ({path.name}) has {len(files)} of 4 files. "
                f"Missing: {missing}."
            )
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
        self._paid: tuple[tuple[int, int], list[dict]] | None = None

    def copy(self, source: Path, target: Path, what: str) -> tuple[Path, os.stat_result]:
        try:
            now = source.stat()
        except OSError:
            now = None
        if now is not None and self._seen.get(target) == (now.st_mtime_ns, now.st_size):
            if target.is_file() and target.stat().st_size == now.st_size:
                return target, now
        data, st = read_steady(
            source,
            what,
            # an .xls is another format: only its size can be checked
            check=is_workbook if source.suffix.lower() == ".xlsx" else None,
            sleep=self.sleep,
        )
        self.area.write_bytes(target, data)
        os.utime(target, ns=(st.st_mtime_ns, st.st_mtime_ns))
        self._seen[target] = (st.st_mtime_ns, st.st_size)
        return target, st

    def tracker(self, source: Path) -> tuple[Path, os.stat_result]:
        return self.copy(source, self.folder / "tracker" / source.name, "The tracker")

    def exports(self, found: ExportSet) -> Path:
        """The folder with the copies of the four files."""
        home = self.folder / "exports"
        target = home / (found.folder.name if found.day else "undated")
        keep = {target / path.name for path in found.files.values()}
        for name, path in found.files.items():
            self.copy(path, target / path.name, f"The “{EXPORTS[name]}” export")
        # Older copies go: they are AP's own, the originals stay where they are.
        for folder in _dirs(home):
            if folder != target:
                self.area.remove_tree(folder)
        for path in target.iterdir():
            if path not in keep:
                self.area.remove_file(path)
        return target

    def paid_rows(self, tracker: Path, today: date, last_run: date | None, state: dict):
        """Recorded and paid rows changed since the last run (or pending in it): their PDFs should
        be in the vendor's folder by now."""
        st = tracker.stat()
        sig = (st.st_mtime_ns, st.st_size)
        if self._paid is None or self._paid[0] != sig:
            self._paid = (sig, _read_rows(tracker))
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
                visa = "visa" in r["Paid By"].lower()
                out.append(PaidRow(company=r["Company"], vendor=r["Vendor Name"], visa=visa))
        return list(dict.fromkeys(out))


def _read_rows(tracker: Path) -> list[dict]:
    """The few tracker columns the PDF listing needs."""
    dates = ("Payment Date", "Date Recorded", "Last Update")
    texts = ("Company", "Vendor Name", "Invoice #", "Paid By")
    wb = openpyxl.load_workbook(io.BytesIO(tracker.read_bytes()), read_only=True, data_only=True)
    try:
        if SHEET not in wb.sheetnames:
            return []
        cols: dict[str, int] | None = None
        out = []
        for row in wb[SHEET].iter_rows(values_only=True):
            if cols is None:
                names = [str(v).strip() if v is not None else "" for v in row]
                if "Invoice #" in names and "PR/PO" in names:
                    cols = {n: names.index(n) for n in (*dates, *texts) if n in names}
                continue
            r: dict = {}
            for n in dates:
                v = row[cols[n]] if n in cols and cols[n] < len(row) else None
                r[n] = v.date() if isinstance(v, datetime) else v if isinstance(v, date) else None
            for n in texts:
                v = row[cols[n]] if n in cols and cols[n] < len(row) else None
                if isinstance(v, float) and v.is_integer():
                    v = int(v)
                r[n] = str(v).strip() if v is not None else ""
            r["Company"] = r["Company"][:4]  # "1391 - US"
            if r["Vendor Name"]:
                out.append(r)
        return out
    finally:
        wb.close()
