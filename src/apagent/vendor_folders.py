"""The vendor folder directory (plan §12.1 #6): which folder under a company's
*Vendors' Files* a vendor's paid invoices go to.

This file holds the shared contract (the models and the lookup). How the
directory is built from the folders and the tracker is below the models.

A match can be used for a move only when ``usable`` is true: the folder's name
is the vendor's name ("exact"), the team already files this vendor's paid
invoices there ("history"), or Arko has approved a close match ("confirm" with
``approved``). The program never creates a vendor folder.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter
from collections.abc import Sequence
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from apagent.filing import ExistingFile
from apagent.folders_rules import FolderRules, load_folder_rules
from apagent.io.files import FileStore
from apagent.io.tracker import TrackerRow
from apagent.naming import UnsafeNameError, safe_name
from apagent.review_items import ForYouItem
from apagent.rules import CompanyRules, NamingRules, load_naming
from apagent.vendors import _supplier_key

How = Literal["exact", "history", "confirm", "none"]


class FolderMatch(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    company: str  # four-digit code
    supplier_id: str | None
    vendor_name: str  # the tracker's spelling
    folder: str | None  # the folder's name under Vendors' Files; None when how == "none"
    how: How
    approved: bool = False  # a "confirm" match Arko has approved
    detail: str = ""  # plain words: why this folder, or why none

    @property
    def usable(self) -> bool:
        if self.folder is None:
            return False
        return self.how in ("exact", "history") or (self.how == "confirm" and self.approved)


def _name_key(name: str) -> str:
    return " ".join(name.split()).casefold()


class FolderDirectory(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    matches: tuple[FolderMatch, ...]

    def lookup(
        self, company: str, supplier_id: str | None, vendor_name: str | None
    ) -> FolderMatch | None:
        """The match for a vendor in a company: by supplier ID first, then by the
        tracker's vendor name. None when the directory has no line for it."""
        if supplier_id and supplier_id.strip():
            key = _supplier_key(supplier_id)
            for m in self.matches:
                if m.company == company and m.supplier_id and _supplier_key(m.supplier_id) == key:
                    return m
        if vendor_name and vendor_name.strip():
            name = _name_key(vendor_name)
            for m in self.matches:
                if m.company == company and _name_key(m.vendor_name) == name:
                    return m
        return None


# --- the folders on disk ---------------------------------------------------------------

APPROVALS_FILE = "vendor_folders.jsonl"


def list_vendor_folders(ap_store: FileStore, companies: CompanyRules) -> dict[str, tuple[str, ...]]:
    """The top-level folder names under each company's Vendors' Files. Names only."""
    out: dict[str, tuple[str, ...]] = {}
    for company in companies.company:
        folder = f"{company.folder}/{companies.folders.ap}/{companies.folders.vendor_files}"
        out[company.code] = tuple(ap_store.list_dirs(folder))
    return out


# --- approvals -------------------------------------------------------------------------


class Approval(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    company: str
    supplier_id: str | None
    vendor_name: str
    folder: str
    approved_on: date


def match_key(match: FolderMatch) -> str:
    """The key a person types to approve a match: ``<company>:<supplier id>``; for a
    vendor with no supplier ID in the tracker, ``<company>:<vendor name>``."""
    return f"{match.company}:{(match.supplier_id or '').strip() or match.vendor_name}"


def load_approvals(agent_store: FileStore) -> tuple[tuple[Approval, ...], tuple[str, ...]]:
    """(approvals, problems). A line that cannot be read is reported (by its number,
    never its text) and skipped."""
    if not agent_store.exists(APPROVALS_FILE):
        return (), ()
    text = agent_store.read_bytes(APPROVALS_FILE).decode("utf-8", errors="replace")
    found: list[Approval] = []
    problems: list[str] = []
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            found.append(Approval.model_validate_json(line))
        except ValidationError:
            problems.append(f"{APPROVALS_FILE}, line {number}, cannot be read and was skipped")
    return tuple(found), tuple(problems)


def _same_vendor(a: Approval, m: FolderMatch) -> bool:
    if a.company != m.company:
        return False
    if a.supplier_id and m.supplier_id:
        return _supplier_key(a.supplier_id) == _supplier_key(m.supplier_id)
    return _name_key(a.vendor_name) == _name_key(m.vendor_name)


def _approved(
    match: FolderMatch, approvals: Sequence[Approval], folders: Sequence[str] | None
) -> bool:
    """An approval names this vendor and this folder; with ``folders`` given, the
    folder must still be there."""
    if match.folder is None:
        return False
    for a in approvals:
        if _same_vendor(a, match) and _name_key(a.folder) == _name_key(match.folder):
            if folders is None or any(_name_key(f) == _name_key(a.folder) for f in folders):
                return True
    return False


def approve(
    agent_store: FileStore,
    match: FolderMatch,
    today: date,
    approvals: Sequence[Approval] | None = None,
) -> bool:
    """Record Arko's approval of a "confirm" match. True when a line was added, False
    when the same approval is already there. Only the one .jsonl file is added to."""
    if match.how != "confirm" or match.folder is None:
        raise ValueError("only a match that needs confirming can be approved")
    if approvals is None:
        approvals, _ = load_approvals(agent_store)
    if _approved(match, approvals, None):
        return False
    line = Approval(
        company=match.company,
        supplier_id=(match.supplier_id or "").strip() or None,
        vendor_name=match.vendor_name,
        folder=match.folder,
        approved_on=today,
    )
    agent_store.append_text(
        APPROVALS_FILE, json.dumps(line.model_dump(mode="json"), ensure_ascii=False) + "\n"
    )
    return True


# --- close names -----------------------------------------------------------------------


def name_words(name: str, rules: FolderRules) -> tuple[str, ...]:
    """The words of a name without capitals, punctuation and legal endings (Inc, LLC...)."""
    text = unicodedata.normalize("NFKC", name).casefold().replace("&", " and ")
    words = re.findall(r"\w+", text)
    endings = {e.casefold() for e in rules.legal_endings}
    while len(words) > 1 and words[-1] in endings:
        words.pop()
    return tuple(words)


def is_close(vendor: str, folder: str, rules: FolderRules) -> bool:
    a, b = name_words(vendor, rules), name_words(folder, rules)
    if not a or not b:
        return False
    if a == b:
        return True
    short, long = (a, b) if len(a) <= len(b) else (b, a)
    if len(short) < rules.min_contained_words:
        return False
    return any(long[i : i + len(short)] == short for i in range(len(long) - len(short) + 1))


# --- build the directory ---------------------------------------------------------------


class _Vendor:
    def __init__(self, company: str, supplier_id: str | None) -> None:
        self.company = company
        self.supplier_id = supplier_id
        self.names: Counter[str] = Counter()
        self.file_names: set[str] = set()

    def has_row(self, row: TrackerRow) -> bool:
        if row.company != self.company:
            return False
        if row.vendor_id and row.vendor_id.strip():
            return bool(self.supplier_id) and (
                _supplier_key(row.vendor_id) == _supplier_key(self.supplier_id or "")
            )
        if self.supplier_id:
            return False
        return any(_name_key(n) == _name_key(row.vendor_name or "") for n in self.names)


def _group(rows: Sequence[TrackerRow]) -> list[_Vendor]:
    by_id: dict[tuple[str, str], _Vendor] = {}
    by_name: dict[tuple[str, str], _Vendor] = {}
    order: list[_Vendor] = []
    pending: list[TrackerRow] = []
    for row in rows:
        if not row.company or not (row.vendor_name or "").strip():
            continue
        if row.vendor_id and row.vendor_id.strip():
            key = (row.company, _supplier_key(row.vendor_id))
            if key not in by_id:
                by_id[key] = _Vendor(row.company, row.vendor_id.strip())
                order.append(by_id[key])
            by_id[key].names[(row.vendor_name or "").strip()] += 1
        else:
            pending.append(row)
    # A row with no supplier ID joins the vendor that has the same name, if any.
    for v in order:
        for n in v.names:
            by_name.setdefault((v.company, _name_key(n)), v)
    for row in pending:
        key = (row.company or "", _name_key(row.vendor_name or ""))
        if key not in by_name:
            by_name[key] = _Vendor(key[0], None)
            order.append(by_name[key])
        by_name[key].names[(row.vendor_name or "").strip()] += 1
    return order


def _stem(name: str) -> str:
    stem = name[:-4] if name.lower().endswith(".pdf") else name
    return stem.strip().casefold()


def _top_folder(path: str) -> str | None:
    """<company folder>/<AP folder>/<Vendors' Files>/<vendor folder>/...: the fourth part."""
    parts = path.split("/")
    return parts[3] if len(parts) >= 5 else None


def build_directory(
    rows: Sequence[TrackerRow],
    files: Sequence[ExistingFile],
    vendor_folders: dict[str, tuple[str, ...]],
    approvals: Sequence[Approval],
    *,
    naming: NamingRules | None = None,
    folder_rules: FolderRules | None = None,
) -> FolderDirectory:
    """One FolderMatch per (company, vendor) in the tracker rows (plan §12.1 #6)."""
    naming = naming or load_naming()
    folder_rules = folder_rules or load_folder_rules()
    vendors = _group(rows)
    for row in rows:
        if not row.company or not row.file_name or not row.file_name.strip():
            continue
        try:
            stem = safe_name(row.file_name, naming).strip().casefold()
        except UnsafeNameError:
            continue
        for v in vendors:
            if v.has_row(row):
                v.file_names.add(stem)
    by_company: dict[str, list[tuple[str, str]]] = {}
    for f in files:
        if f.folder != "vendor_files":
            continue
        top = _top_folder(f.path)
        if top is not None:
            by_company.setdefault(f.company, []).append((_stem(f.name), top))

    matches: list[FolderMatch] = []
    for v in vendors:
        name = sorted(v.names.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
        folders = vendor_folders.get(v.company, ())
        found = Counter(top for stem, top in by_company.get(v.company, []) if stem in v.file_names)
        base = {"company": v.company, "supplier_id": v.supplier_id, "vendor_name": name}
        exact = sorted(f for f in folders if any(_name_key(f) == _name_key(n) for n in v.names))
        if exact:
            match = FolderMatch(
                **base, folder=exact[0], how="exact", detail="The folder has the vendor's name."
            )
        elif len(found) == 1:
            ((folder, count),) = found.items()
            match = FolderMatch(
                **base, folder=folder, how="history",
                detail=f"{count} paid invoice(s) of this vendor are already filed there.",
            )
        elif len(found) > 1:
            ranked = sorted(found.items(), key=lambda kv: (-kv[1], kv[0]))
            listed = ", ".join(f"'{f}' ({c} file(s))" for f, c in ranked)
            match = FolderMatch(
                **base, folder=ranked[0][0], how="confirm",
                detail=f"Paid invoices of this vendor are in several folders: {listed}.",
            )
        else:
            close = sorted(f for f in folders if any(is_close(n, f, folder_rules) for n in v.names))
            if close:
                more = f" Other close folders: {', '.join(close[1:])}." if len(close) > 1 else ""
                match = FolderMatch(
                    **base, folder=close[0], how="confirm",
                    detail=f"No paid invoice of this vendor is filed yet; the name is close.{more}",
                )
            else:
                match = FolderMatch(
                    **base, folder=None, how="none",
                    detail="No folder has this vendor's name and no paid invoice is filed.",
                )
        if match.how == "confirm" and _approved(match, approvals, folders):
            match = match.model_copy(update={"approved": True})
        matches.append(match)
    return FolderDirectory(matches=tuple(matches))


# --- what a person has to look at ------------------------------------------------------


def _open_status(row: TrackerRow) -> bool:
    return (row.status or "").strip().casefold() not in ("paid", "n/a")


def folder_items(directory: FolderDirectory, rows: Sequence[TrackerRow]) -> tuple[ForYouItem, ...]:
    """One item per vendor whose folder is not settled and who has a row still open,
    so the list stays short."""
    open_vendors: set[tuple[str, str]] = set()
    for row in rows:
        if not row.company or not _open_status(row):
            continue
        m = directory.lookup(row.company, row.vendor_id, row.vendor_name)
        if m is not None:
            open_vendors.add((m.company, match_key(m)))
    items: list[ForYouItem] = []
    for m in directory.matches:
        key = match_key(m)
        if (m.company, key) not in open_vendors:
            continue
        if m.how == "confirm" and not m.approved:
            items.append(
                ForYouItem(
                    source="folders",
                    kind="vendor_folder_confirm",
                    company=m.company,
                    subject=m.vendor_name,
                    text=(
                        f"Which vendor folder do {m.vendor_name}'s paid invoices go to? "
                        f"Proposed: '{m.folder}'. {m.detail} It is not used until you "
                        f"approve it: run  apagent folders --approve {key}"
                    ),
                )
            )
        elif m.how == "none":
            items.append(
                ForYouItem(
                    source="folders",
                    kind="vendor_folder_none",
                    company=m.company,
                    subject=m.vendor_name,
                    text=(
                        f"No vendor folder was found for {m.vendor_name}. {m.detail} "
                        "Make the folder in Vendors' Files (the program never makes one) "
                        "or file this vendor's paid invoices by hand."
                    ),
                )
            )
    return tuple(items)
