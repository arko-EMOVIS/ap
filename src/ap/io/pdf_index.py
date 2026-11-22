"""Read-only index of the PDFs under the companies' Accounts Payable folders (AP_Plan.md §9.1).

The tracker import links each tracker row to its PDF by name. This module only lists and reads
(size, sha256); it never moves, renames or writes a file. A file that is locked, a cloud-only
placeholder or empty becomes an entry marked ``unreadable`` (the import then flags the row);
it never stops the walk.
"""

from __future__ import annotations

import hashlib
import time
from collections.abc import Callable, Sequence
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from ap.io.files import LocalFileStore
from ap.rules import CompanyRules

# Folder names the live folders get at go-live (STATUS.md, Decisions); also accepted so the
# import works before and after the rename. The old names come from rules/companies.toml.
NEW_FOLDER_NAMES: tuple[str, ...] = ("1 To Record", "2 Awaiting Payment")

_CHUNK = 1024 * 1024


class PdfEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    company: str  # four-digit code
    path: str  # relative to the root, "/" between the parts
    size: int | None = None
    sha256: str | None = None
    unreadable: str | None = None  # why it could not be read ("locked" or "empty")

    @property
    def name(self) -> str:
        return self.path.rsplit("/", 1)[-1]


def _sha256_of(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as fh:
        while chunk := fh.read(_CHUNK):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def folder_names(companies: CompanyRules) -> tuple[str, ...]:
    f = companies.folders
    return (f.not_recorded, f.awaiting_payment, f.vendor_files, *NEW_FOLDER_NAMES)


def build_pdf_index(
    root: Path,
    companies: CompanyRules,
    *,
    folders: Sequence[str] | None = None,
    retries: int = 3,
    sleep: Callable[[float], None] = time.sleep,
) -> tuple[PdfEntry, ...]:
    """Every PDF under each company's AP folders (recursively), with size and sha256.

    Only reads. Folders that are not there are skipped. A locked file is retried briefly
    (``PermissionError``), then kept as an unreadable entry; so is a zero-byte file.
    """
    store = LocalFileStore(root, make_folders=False)
    names = tuple(folders) if folders is not None else folder_names(companies)
    found: list[PdfEntry] = []
    for company in companies.company:
        for name in names:
            folder = f"{company.folder}/{companies.folders.ap}/{name}"
            if not store.is_dir(folder):
                continue
            for rel in store.list_tree(folder):
                if not rel.lower().endswith(".pdf"):
                    continue
                found.append(_entry(store.root, company.code, rel, retries, sleep))
    return tuple(sorted(found, key=lambda e: (e.company, e.path)))


def _entry(
    root: Path, company: str, rel: str, retries: int, sleep: Callable[[float], None]
) -> PdfEntry:
    full = root / rel
    attempts = max(retries, 1)
    for attempt in range(attempts):
        try:
            digest, size = _sha256_of(full)
        except PermissionError:
            if attempt + 1 < attempts:
                sleep(0.5 * (attempt + 1))
            continue
        except OSError:
            break
        if size == 0:
            return PdfEntry(company=company, path=rel, size=0, unreadable="empty")
        return PdfEntry(company=company, path=rel, size=size, sha256=digest)
    return PdfEntry(company=company, path=rel, unreadable="locked")
