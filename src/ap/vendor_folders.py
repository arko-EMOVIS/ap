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

from ap.filing import ExistingFile
from ap.folders_rules import FolderRules, load_folder_rules
from ap.io.files import FileStore
from ap.io.tracker import TrackerRow
from ap.naming import UnsafeNameError, safe_name
from ap.review_items import ForYouItem
from ap.rules import CompanyRules, NamingRules, load_companies, load_naming
from ap.vendors import _supplier_key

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
    # Windows drops a trailing dot or space from a folder name ("Example Freight Co." is kept on
    # disk as "Example Freight Co"), so names compare without them.
    return " ".join(name.split()).casefold().rstrip(". ")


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
    if m.supplier_id:
        # A vendor with a supplier ID is only matched by an approval with the same ID.
        return bool(a.supplier_id) and _supplier_key(a.supplier_id) == _supplier_key(m.supplier_id)
    # A vendor without one is only matched by a name-only approval.
    return not a.supplier_id and _name_key(a.vendor_name) == _name_key(m.vendor_name)


def _latest(match: FolderMatch, approvals: Sequence[Approval]) -> Approval | None:
    """The last approval line for this vendor; older ones no longer count."""
    for a in reversed(approvals):
        if _same_vendor(a, match):
            return a
    return None


def approve(
    agent_store: FileStore,
    match: FolderMatch,
    today: date,
    approvals: Sequence[Approval] | None = None,
    *,
    folder: str | None = None,
) -> bool:
    """Record Arko's approval. Without ``folder`` the match must be a "confirm" that
    proposes a folder, and that folder is approved. With ``folder`` (the disk's spelling
    of an existing folder, see ``resolve_folder``) a "confirm" or "none" match gets that
    folder. True when a line was added, False when the same approval is already there.
    Only the one .jsonl file is added to."""
    if folder is None:
        if match.how != "confirm" or match.folder is None:
            raise ValueError("only a match that proposes a folder can be approved without --folder")
        folder = match.folder
    elif match.how not in ("confirm", "none"):
        raise ValueError("this vendor's folder is already settled; there is nothing to approve")
    if approvals is None:
        approvals, _ = load_approvals(agent_store)
    latest = _latest(match, approvals)
    if latest is not None and _name_key(latest.folder) == _name_key(folder):
        return False
    line = Approval(
        company=match.company,
        supplier_id=(match.supplier_id or "").strip() or None,
        vendor_name=match.vendor_name,
        folder=folder,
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


def _top_folder(path: str, month_style: str) -> str | None:
    """The vendor folder of a paid file that sits exactly at
    <company folder>/<AP folder>/<Vendors' Files>/<vendor folder>/<YYYY>/<month folder>/<file>,
    the month folder in the company's style; None for a file anywhere else."""
    parts = path.split("/")
    if len(parts) != 7:
        return None
    year, month = parts[4], parts[5]
    if not re.fullmatch(r"[0-9]{4}", year):
        return None
    pattern = rf"(0[1-9]|1[0-2]) {year}" if month_style == "MM YYYY" else r"0[1-9]|1[0-2]"
    return parts[3] if re.fullmatch(pattern, month) else None


def resolve_folder(name: str, folders: Sequence[str]) -> str | None:
    """The disk's spelling of a folder a person named (case and repeated spaces do not
    count); None when it is not there or the name could mean two folders."""
    exact = [f for f in folders if f == name]
    if exact:
        return exact[0]
    found = [f for f in folders if _name_key(f) == _name_key(name)]
    return found[0] if len(found) == 1 else None


def _approved_folder(
    match: FolderMatch, approvals: Sequence[Approval], folders: Sequence[str]
) -> str | None:
    """The folder of the latest approval for this vendor, if that folder still exists.
    An older approval is never used instead."""
    latest = _latest(match, approvals)
    return resolve_folder(latest.folder, folders) if latest is not None else None


def build_directory(
    rows: Sequence[TrackerRow],
    files: Sequence[ExistingFile],
    vendor_folders: dict[str, tuple[str, ...]],
    approvals: Sequence[Approval],
    *,
    naming: NamingRules | None = None,
    folder_rules: FolderRules | None = None,
    companies: CompanyRules | None = None,
) -> FolderDirectory:
    """One FolderMatch per (company, vendor) in the tracker rows (plan §12.1 #6)."""
    naming = naming or load_naming()
    folder_rules = folder_rules or load_folder_rules()
    companies = companies or load_companies()
    styles = {c.code: c.paid_month_folder for c in companies.company}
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
        if f.folder != "vendor_files" or f.company not in styles:
            continue
        top = _top_folder(f.path, styles[f.company])
        if top is not None:
            by_company.setdefault(f.company, []).append((_stem(f.name), top))

    matches: list[FolderMatch] = []
    for v in vendors:
        ranked_names = sorted(v.names.items(), key=lambda kv: (-kv[1], kv[0]))
        name = ranked_names[0][0]
        tied_spelling = len(ranked_names) > 1 and ranked_names[0][1] == ranked_names[1][1]
        folders = vendor_folders.get(v.company, ())
        found = Counter(top for stem, top in by_company.get(v.company, []) if stem in v.file_names)
        ranked = sorted(found.items(), key=lambda kv: (-kv[1], kv[0]))
        listed = ", ".join(f"'{f}' ({c} file(s))" for f, c in ranked)
        base = {"company": v.company, "supplier_id": v.supplier_id, "vendor_name": name}

        top_names = {_name_key(name)} if not tied_spelling else set()
        primary = sorted(f for f in folders if _name_key(f) in top_names)
        all_names = {_name_key(n) for n in v.names}
        by_any_name = sorted(f for f in folders if _name_key(f) in all_names)

        match: FolderMatch
        if by_any_name:
            history_elsewhere = [f for f in found if f not in by_any_name]
            if len(primary) == 1 and not history_elsewhere:
                match = FolderMatch(
                    **base, folder=primary[0], how="exact",
                    detail="The folder has the vendor's name.",
                )
            else:
                reasons = []
                if tied_spelling:
                    reasons.append("the tracker spells the vendor's name two ways equally often")
                elif not primary:
                    reasons.append("the folder matches a less common spelling of the name")
                elif len(primary) > 1:
                    reasons.append(f"several folders have the name ({', '.join(by_any_name)})")
                if history_elsewhere:
                    reasons.append(f"paid invoices are filed elsewhere: {listed}")
                proposal = by_any_name[0] if len(by_any_name) == 1 else None
                clear_history = (len(ranked) == 1
                    or (len(ranked) > 1 and ranked[0][1] > ranked[1][1]))
                if history_elsewhere and not primary and clear_history:
                    proposal = ranked[0][0]  # where the team files this vendor's invoices
                match = FolderMatch(
                    **base, folder=proposal, how="confirm",
                    detail="Not certain: " + "; ".join(reasons or ["several folders match"]) + ".",
                )
        elif len(found) == 1:
            ((folder, count),) = found.items()
            if count >= 2:
                match = FolderMatch(
                    **base, folder=folder, how="history",
                    detail=f"{count} paid invoices of this vendor are already filed there.",
                )
            else:
                match = FolderMatch(
                    **base, folder=folder, how="confirm",
                    detail="Only one paid invoice of this vendor is filed there.",
                )
        elif len(found) > 1:
            tie = ranked[0][1] == ranked[1][1]
            match = FolderMatch(
                **base, folder=None if tie else ranked[0][0], how="confirm",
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
        if match.how in ("confirm", "none"):
            chosen = _approved_folder(match, approvals, folders)
            if chosen is not None:
                match = match.model_copy(update={
                    "how": "confirm", "folder": chosen, "approved": True,
                    "detail": f"Approved: '{chosen}'. " + match.detail,
                })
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
                        + (f"Proposed: '{m.folder}'. {m.detail} It is not used until you "
                           f"approve it: run  ap folders --approve {key}"
                           if m.folder else
                           f"No folder is proposed. {m.detail} Choose one: run  "
                           f"ap folders --approve {key} --folder \"FOLDER NAME\"")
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
                        "If a folder exists, choose it: run  ap folders --approve "
                        f"{key} --folder \"FOLDER NAME\". Otherwise make the folder in "
                        "Vendors' Files (the program never makes one) or file this vendor's "
                        "paid invoices by hand."
                    ),
                )
            )
    return tuple(items)
