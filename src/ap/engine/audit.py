"""Checks that every open or recently changed invoice's PDF is where the tracker says it is:
the right company, the right folder for its status, the right name.

Small differences in the vendor's name are fine. Only another invoice number, date or amount
counts as a wrong name. Nothing is moved: an issue says what was found and what is right.
"""

from __future__ import annotations

import datetime as dt
import re
from collections import defaultdict
from dataclasses import dataclass, field

from ap.model import PdfFile

from .loading import OUR_COMPANIES, Tracker
from .notation import update_key
from .util import as_date, cell_text, fmt_date, is_nameless, odd_company, odd_status

STAGE = {
    "not_recorded": "Not Recorded In SAP",
    "awaiting": "Awaiting Payment",
    "paid": "Vendors' Files",
    "other": "Other Folder",
}
_NAME = re.compile(
    r"^(?P<vendor>.+?)\s+(?:Inv(?:\.|oice)?|Cr\.)(?:\s+no\.)?\s+(?P<inv>\S+)\s+"
    r"(?P<date>\d{1,2}-\d{1,2}-\d{2,4})\s+(?P<amt>.+)$",
    re.I,
)
_MADE_UP = re.compile(r"(RENT|ELEC|EXPENSE|UTIL|WATER|INTERNET|INS)-", re.I)
_PAID_ROOT = re.compile(r"vendors' files \(invoices & payments\)/?", re.I)
_COMMON = {"inc", "llc", "the", "and", "services", "service", "group"}


# what each issue is called in the app; the first words are part of its key
KINDS = {
    "Wrong company folder": ("move", "Wrong Company Folder"),
    "Wrong folder for status": ("move", "Wrong Folder"),
    "Check vendor folder": ("move", "Check the Vendor Folder"),
    "PDF not found": ("missing", "PDF Not Found"),
    "Name differs": ("rename", "Name Differs"),
    "No tracker row": ("other", "Not in the Tracker"),
    "Duplicate PDF": ("other", "Two Copies"),
    "Company not readable": ("other", "Company Not Readable"),
    "No File Name in tracker": ("other", "No File Name in the Tracker"),
}


@dataclass
class Pdf:
    id: str
    folder: str
    rel: str
    name: str
    key: str
    company: int | None
    stage: str
    vendor_folder: str
    parts: dict | None
    inv: str

    @property
    def where(self) -> str:
        out = f"{self.company or 'Unknown company'}, {STAGE[self.stage]}"
        if self.vendor_folder:
            return f"{out}, {self.vendor_folder}"
        inside = self.rel.rpartition("/")[0]
        return f"{out}, {inside}" if inside else out


@dataclass
class Issue:
    level: int  # 0 high, 1 medium, 2 low
    label: str  # part of the mark key: never reworded
    key: str
    row: dict | None
    found: str
    correct: str
    do: str
    detail: str = ""
    pdf: Pdf | None = None
    correct_name: str = ""
    correct_folder: str = ""
    company: int = 0
    vendor: str = ""


@dataclass
class Audit:
    issues: list[Issue] = field(default_factory=list)
    checked: int = 0
    by_row: dict[int, Pdf] = field(default_factory=dict)  # the PDF of each tracker row


def _stem(name: str) -> str:
    return re.sub(r"\.pdf$", "", name.strip(), flags=re.I)


def _norm(name: str) -> str:
    return re.sub(r"\s+", " ", _stem(name)).strip().lower()


def _alnum(v) -> str:
    return re.sub(r"[^0-9a-z]", "", cell_text(v).lower())


def _words(v) -> set[str]:
    return set(re.findall(r"[a-z0-9]{3,}", cell_text(v).lower())) - _COMMON


def _place(path: str) -> tuple[int | None, str, str]:
    """(company, stage, vendor folder) of a folder or file path, "/" between parts."""
    m = re.search(r"/(1279|1280|1320|1391) - ", "/" + path)
    low = path.lower()
    stage = (
        "not_recorded"
        if "not recorded in sap" in low
        else "awaiting"
        if "awaiting payment" in low
        else "paid"
        if "vendors' files" in low
        else "other"
    )
    after = _PAID_ROOT.split(path, maxsplit=1) if stage == "paid" else []
    vendor = after[1].strip("/").split("/")[0] if len(after) > 1 else ""
    return (int(m.group(1)) if m else None), stage, vendor


def read_listing(files: list[PdfFile]) -> list[Pdf]:
    out = []
    for f in files:
        folder, rel = f.folder.replace("\\", "/").rstrip("/"), f.rel.replace("\\", "/")
        name = rel.split("/")[-1]
        if not name.lower().endswith(".pdf"):
            continue
        company, stage, vendor = _place(f"{folder}/{rel}")
        if vendor == name:
            vendor = ""  # loose in the root of Vendors' Files
        m = _NAME.match(_stem(name))
        out.append(
            Pdf(
                f.id,
                f.folder,
                rel,
                name,
                _norm(name),
                company,
                stage,
                vendor,
                m.groupdict() if m else None,
                _alnum(m.group("inv")) if m else "",
            )
        )
    return out


def expected_stage(r: dict) -> str | None:
    """Not recorded yet: Not Recorded, even when it is paid already. Then Awaiting Payment, and
    the vendor's folder once it is paid. None: no folder is the right one."""
    if r["_status"] == "N/A" or odd_status(r):
        return None
    if r["_status"] in ("Pending", "Ready to Record"):
        return "not_recorded"
    return "paid" if as_date(r.get("Payment Date")) else "awaiting"


def _status_words(r: dict) -> str:
    paid = as_date(r.get("Payment Date"))
    if paid and r["_status"] in ("Pending", "Ready to Record"):
        return f"{r['_status']}, paid {fmt_date(paid)}"
    return f"Paid {fmt_date(paid)}" if paid else r["_status"]


def _name_diffs(file_name: str, tracker_name: str) -> list[tuple[str, str, str]]:
    t, f = _NAME.match(_stem(tracker_name)), _NAME.match(_stem(file_name))
    if not (t and f):
        a, b = _stem(file_name), _stem(tracker_name)
        return [] if _alnum(a) == _alnum(b) else [("Name", a, b)]
    out = [
        (label, f.group(part), t.group(part))
        for part, label in (("inv", "Invoice number"), ("date", "Date"), ("amt", "Amount"))
        if _alnum(t.group(part)) != _alnum(f.group(part))
    ]
    if not _words(t.group("vendor")) & _words(f.group("vendor")):
        out.append(("Vendor", f.group("vendor"), t.group("vendor")))
    return out


class _Auditor:
    def __init__(self, folders: list[str], files: list[Pdf]):
        self.out: list[Issue] = []
        self.folders: dict[tuple[int | None, str], str] = {}
        self.listed: set[tuple[int | None, str, str]] = set()
        for path in folders:
            company, stage, vendor = _place(path.replace("\\", "/").rstrip("/"))
            self.listed.add((company, stage, vendor.lower()))
            if not vendor:
                self.folders.setdefault((company, stage), path)

    def add(self, level, label, r, found, correct, do, **more) -> Issue:
        inv = cell_text(r.get("Invoice #")) if r else more.pop("name")
        vid = cell_text(r.get("Vendor ID")) if r else ""
        x = Issue(level, label, update_key(inv, vid, "FILE", label), r, found, correct, do, **more)
        if r:
            x.company, x.vendor = r["_cc"] or 0, cell_text(r.get("Vendor Name"))
        self.out.append(x)
        return x

    def place(self, company, stage, vendor="") -> str:
        out = f"{company}, {STAGE[stage]}"
        return f"{out}, the {vendor} folder" if stage == "paid" and vendor else out

    def folder(self, company, stage) -> str:
        """The folder's real path when it was listed, or its name."""
        return self.folders.get((company, stage), f"{company}, {STAGE[stage]}")

    def location(self, r: dict, pdf: Pdf, stage: str, name: str) -> None:
        company, vendor = r["_cc"], cell_text(r.get("Vendor Name"))
        right = name + ".pdf" if name else pdf.name
        correct = f"{self.place(company, stage, vendor)}\n{right}"
        # the name to copy is only given when it changes too
        more = {
            "pdf": pdf,
            "correct_folder": self.folder(company, stage),
            "correct_name": right if _name_diffs(pdf.name, right) else "",
        }
        found = f"{pdf.where}\n{pdf.name}"
        if pdf.company != company:
            do = (
                f"Move the PDF to the {company} folder {STAGE[stage]}. If the PDF is right, change "
                f"the tracker's Company to {pdf.company or 'the right one'} instead."
            )
            self.add(0, "Wrong company folder", r, found, correct, do, **more)
        else:
            do = f"Move the PDF to {STAGE[stage]}: the tracker says {_status_words(r)}."
            self.add(1, "Wrong folder for status", r, found, correct, do, **more)

    def no_company(self, r: dict, pdf: Pdf | None) -> None:
        """Without a company there is no right folder to name."""
        if is_nameless(r) or any(x.row is r for x in self.out):
            return
        self.add(
            1,
            "Company not readable",
            r,
            f"{pdf.where}\n{pdf.name}" if pdf else "The company in the tracker cannot be read",
            f"The invoice's company: {', '.join(map(str, sorted(OUR_COMPANIES)))}",
            f"{odd_company(r)} Correct it there, so the PDF's folder can be checked.",
            pdf=pdf,
        )

    def name(self, r: dict, pdf: Pdf, name: str) -> None:
        diffs = _name_diffs(pdf.name, name)
        if diffs:
            detail = "; ".join(
                f"{part}: {a} in the file, {b} in the tracker" for part, a, b in diffs
            )
            self.add(
                2,
                "Name differs",
                r,
                pdf.name,
                name + ".pdf",
                "Rename the PDF to the tracker's File Name, or correct the tracker if the PDF "
                "is right.",
                detail=detail,
                pdf=pdf,
                correct_name=name + ".pdf",
            )


def audit_pdfs(
    tracker: Tracker, files: list[PdfFile], folders: list[str], previous: dict, today: dt.date
) -> Audit:
    pdfs = read_listing(files)
    paths = list(dict.fromkeys([*folders, *(f.folder for f in files)]))
    if not paths:
        return Audit()
    a = _Auditor(paths, pdfs)
    out = Audit(issues=a.out)
    by_key, by_inv = defaultdict(list), defaultdict(list)
    for p in pdfs:
        by_key[p.key].append(p)
        if p.inv:
            by_inv[p.inv].append(p)

    last = as_date(str(previous.get("run_date") or "")[:10] or None)
    day = dt.timedelta(days=1)
    cutoff = min(last - day, today - 3 * day) if last else today - 7 * day
    was_open = {(str(x.get("invoice")), str(x.get("vendor"))) for x in previous.get("rows") or []}

    seen: set[int] = set()
    for r in tracker.rows:
        stage, company = expected_stage(r), r["_cc"]
        vendor, number = cell_text(r.get("Vendor Name")), cell_text(r.get("Invoice #")).strip()
        name = _stem(cell_text(r.get("File Name")).strip())
        found = _find(r, name, by_key, by_inv) if name else []
        good = [p for p in found if p.company == company and p.stage == stage]
        best = (good or sorted(found, key=lambda p: (p.company != company, p.stage != stage)))[:1]
        if best:
            out.by_row[r["_row"]] = best[0]
        changed = any(
            (as_date(r.get(c)) or dt.date.min) >= cutoff
            for c in ("Date Recorded", "Payment Date", "Last Update")
        )
        if stage is None or not (
            r["_status"] in ("Pending", "Ready to Record")
            or changed
            or (number, vendor.strip()) in was_open
        ):
            continue
        if not r["_ours"]:
            seen |= {id(p) for p in found}
            a.no_company(r, best[0] if best else None)
            continue
        looked = (company, stage, "") in a.listed or (
            stage == "paid"
            and any(
                c == company and s == "paid" and v and _words(v) & _words(vendor)
                for c, s, v in a.listed
            )
        )
        if not name:
            if looked:
                a.add(
                    2,
                    "No File Name in tracker",
                    r,
                    "The tracker's File Name is blank",
                    "A File Name for this row",
                    "Fill in the File Name, so the PDF can be checked.",
                )
            continue
        if not found:
            if looked:
                out.checked += 1
                a.add(
                    0,
                    "PDF not found",
                    r,
                    "No PDF was found in the folders checked",
                    f"{a.place(company, stage, vendor)}\n{name}.pdf",
                    "Save the invoice's PDF there under this name. If it went to another company, "
                    "check the tracker's Company too.",
                    correct_name=name + ".pdf",
                    correct_folder=a.folder(company, stage),
                )
            continue
        out.checked += 1
        seen |= {id(p) for p in found}
        pdf = best[0]
        if not good:
            a.location(r, pdf, stage, name)
        elif (
            stage == "paid"
            and "visa" not in pdf.vendor_folder.lower()
            and not _words(pdf.vendor_folder) & _words(vendor)
        ):
            a.add(
                2,
                "Check vendor folder",
                r,
                f"{pdf.where}\n{pdf.name}",
                a.place(company, stage, vendor),
                f"It is filed under {pdf.vendor_folder or 'no vendor'}, which does not look like "
                f"{vendor}. Move it if that is wrong.",
                pdf=pdf,
            )
        a.name(r, pdf, name)
        others = [p for p in found if p is not pdf and p.key == pdf.key]
        if good and others:
            a.add(
                2,
                "Duplicate PDF",
                r,
                "\n".join(p.where for p in others),
                pdf.where,
                "Keep the copy in the right folder and remove the other one.",
                pdf=others[0],
            )

    _unexplained(a, tracker, pdfs, seen, out)
    a.out.sort(key=lambda x: (x.level, x.company, x.vendor.lower(), x.row["_row"] if x.row else 0))
    return out


def _find(r: dict, name: str, by_key, by_inv) -> list[Pdf]:
    """By the tracker's File Name, or by the invoice number under a slightly other name."""
    if exact := by_key.get(_norm(name)):
        return exact
    inv = _alnum(r.get("Invoice #"))
    if not inv:
        return []
    long_ = len(inv) >= 6 and not _MADE_UP.search(cell_text(r.get("Invoice #")))
    vendor = _words(r.get("Vendor Name"))
    return [p for p in by_inv.get(inv, []) if long_ or _words(p.parts["vendor"]) & vendor]


def _unexplained(a: _Auditor, tracker: Tracker, pdfs: list[Pdf], seen: set[int], out: Audit):
    """PDFs waiting in Not Recorded or Awaiting Payment that no checked row accounts for."""
    by_name, by_inv = {}, defaultdict(list)
    for r in tracker.rows:
        if cell_text(r.get("File Name")).strip():
            by_name[_norm(cell_text(r.get("File Name")))] = r
        if _alnum(r.get("Invoice #")):
            by_inv[_alnum(r.get("Invoice #"))].append(r)
    for p in pdfs:
        if id(p) in seen or p.stage not in ("not_recorded", "awaiting"):
            continue
        r = by_name.get(p.key)
        if r is None and p.inv:
            vendor = _words(p.parts["vendor"])
            hits = [x for x in by_inv[p.inv] if _words(x.get("Vendor Name")) & vendor]
            r = hits[0] if len(hits) == 1 else None
        if r is None:
            x = a.add(
                2,
                "No tracker row",
                None,
                f"{p.where}\n{p.name}",
                "A tracker row for this invoice",
                "Add the invoice to the tracker, or move the PDF out if it is not an invoice "
                "to record.",
                name=p.name,
                pdf=p,
            )
            x.company, x.vendor = p.company or 0, (p.parts or {}).get("vendor", "")
            continue
        out.by_row.setdefault(r["_row"], p)
        stage = expected_stage(r)
        if stage is None:
            continue
        name = _stem(cell_text(r.get("File Name")).strip())
        if not r["_ours"]:
            a.no_company(r, p)
            continue
        if (r["_cc"], stage) != (p.company, p.stage):
            a.location(r, p, stage, name)
        if name:
            a.name(r, p, name)
