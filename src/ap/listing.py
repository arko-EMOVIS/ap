"""Which PDFs are where (the ap-matching skill's step 5), by name only.

No file is ever opened here: opening a cloud-only file would make OneDrive download it. Listed:
each company's *Not Recorded* and *Awaiting Payment* folders with everything under them, and the
vendor folders of invoices paid or changed lately. A folder that could not be listed in full is
left out of ``folders``, so the engine does not call its PDFs missing.
"""

from __future__ import annotations

import hashlib
import os
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

from ap.folders import Folders, _dirs
from ap.model import PdfFile

STAGE_NAMES = ("not recorded in sap", "awaiting payment")
VENDOR_FILES = "vendors' files"
VISA = "visa"
DULL = {"inc", "llc", "the", "and", "services", "service", "group"}
HOUSE_NAME = re.compile(
    r"^(?P<vendor>.+?)\s+(?:Inv(?:\.|oice)?|Cr\.)(?:\s+no\.)?\s+(?P<inv>\S+)\s+"
    r"\d{1,2}-\d{1,2}-\d{2,4}\s+.+$",
    re.I,
)


def words(text: object) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]{3,}", str(text or "").lower()) if w not in DULL}


def stem(name: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"\.pdf$", "", name.strip(), flags=re.I)).strip().lower()


def alnum(text: object) -> str:
    return re.sub(r"[^0-9a-z]", "", str(text or "").lower())


@dataclass
class Listing:
    files: list[PdfFile] = field(default_factory=list)
    folders: list[str] = field(default_factory=list)  # listed in full, also the empty ones
    warnings: list[str] = field(default_factory=list)


def file_id(path: Path, base: Path) -> str:
    """The same id for the same place every time, and nothing about the place in it."""
    rel = os.path.relpath(path, base).replace("\\", "/").lower()
    return "p" + hashlib.sha256(rel.encode("utf-8", "surrogatepass")).hexdigest()[:24]


def _walk(folder: Path, problems: list[str]) -> Iterator[Path]:
    """Every PDF under ``folder``; links and junctions are not followed."""

    def failed(exc: OSError) -> None:
        problems.append(str(exc))

    for here, dirs, files in os.walk(folder, onerror=failed, followlinks=False):
        dirs[:] = sorted(d for d in dirs if not _is_link(Path(here, d)))
        for name in sorted(files):
            if name.lower().endswith(".pdf") and not name.startswith("~$"):
                path = Path(here, name)
                if not path.is_symlink():
                    yield path


def _is_link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def _add(out: Listing, folder: Path, base: Path, label: str) -> None:
    problems: list[str] = []
    for path in _walk(folder, problems):
        rel = path.relative_to(folder).as_posix()
        out.files.append(PdfFile(id=file_id(path, base), folder=str(folder), rel=rel))
    if problems:
        out.warnings.append(f"The {label} folder could not be read in full.")
    else:
        out.folders.append(str(folder))


def vendor_folders(ap: Path) -> list[Path]:
    """The folders inside *Vendors' Files*, one per vendor."""
    return [v for top in _dirs(ap) if VENDOR_FILES in top.name.lower() for v in _dirs(top)]


@dataclass(frozen=True)
class PaidRow:
    """What the listing needs of a tracker row that is recorded and paid."""

    company: str
    vendor: str


def cutoff(today: date, last_run: date | None) -> date:
    """Rows changed on or after this day are looked up again: the skill's rule."""
    if last_run is None:
        return today - timedelta(days=7)
    return min(last_run - timedelta(days=1), today - timedelta(days=3))


def list_pdfs(folders: Folders, paid: Iterable[PaidRow] = ()) -> Listing:
    out = Listing()
    base = folders.root.parent.parent
    companies = folders.companies()
    for code, ap in companies.items():
        for sub in _dirs(ap):
            for stage in STAGE_NAMES:
                if stage in sub.name.lower():
                    _add(out, sub, base, f"{code} “{sub.name}”")
                    break
    wanted: dict[Path, str] = {}
    by_company: dict[str, list[Path]] = {}
    for row in paid:
        ap = companies.get(row.company)
        if ap is None:
            continue
        if row.company not in by_company:
            by_company[row.company] = vendor_folders(ap)
        for folder in by_company[row.company]:
            # invoices paid by Visa are filed in a folder of their own; the tracker's Paid By does
            # not say which ones, so that folder is always looked at too
            if words(folder.name) & words(row.vendor) or VISA in folder.name.lower():
                wanted[folder] = row.company
    for folder, code in sorted(wanted.items()):
        _add(out, folder, base, f"{code} “{folder.name}”")
    return out


def find_paid_pdf(
    folders: Folders,
    company: str,
    vendor: str,
    number: str,
    file_name: str,
    *,
    own_only: bool = False,
) -> Path | None:
    """One paid invoice's PDF, looked for when the person asks for it: first in the vendor's own
    folder, then (not ``own_only``) in the company's other vendor folders. None unless exactly one
    name fits best."""
    ap = folders.companies().get(company)
    if ap is None:
        return None
    all_folders = vendor_folders(ap)
    own = [f for f in all_folders if words(f.name) & words(vendor)]
    stages = [d for d in _dirs(ap) if any(s in d.name.lower() for s in STAGE_NAMES)]
    rest = [f for f in all_folders if f not in own]
    want, inv = stem(file_name), alnum(number)
    for group in (own,) if own_only else (own, stages + rest):
        near: list[Path] = []
        for folder in group:
            for path in _walk(folder, []):
                if want and stem(path.name) == want:
                    return path
                m = HOUSE_NAME.match(re.sub(r"\.pdf$", "", path.name, flags=re.I))
                if m and inv and alnum(m["inv"]) == inv and words(m["vendor"]) & words(vendor):
                    near.append(path)
        if len(near) == 1:
            return near[0]
    return None
