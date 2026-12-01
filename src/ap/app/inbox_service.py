"""What the Inbox screen needs (AP_Design.md §5.2, AP_Plan.md §4): the PDFs waiting in each
company's ``AP Inbox`` folder, suggestions read from their text, the intake form's checks, and
the two things that move a file: *Add Invoice* and *Not an Invoice* (each undoable).

Plain functions over a ``Config`` and a ``Store``; they return JSON-safe dicts (money as exact
text, dates as ISO text). The bridge (``ap.app.api_inbox``) only validates and calls them.

File safety (CLAUDE.md hard rules 1 and 2), all in ``_move`` and the functions that call it:

- a file is only ever **renamed** into a name that does not exist (``move_no_overwrite``: on
  Windows ``os.rename`` refuses an existing target, elsewhere a hard link does); a name clash
  is refused with a sentence, never overwritten;
- both ends are inside the sandbox root (``Config.guard``, links resolved), and the source is a
  regular ``.pdf`` directly inside a company's ``AP Inbox`` folder (or, for an undo, exactly
  where AP put it);
- every move is written to the ledger (``ap.ledger``) before and after, with its own unique
  action id, and the checks the ledger runs look at the real files, so a stop halfway is
  recognised and never repeated;
- nothing is deleted: *Undo* moves the file back and voids the invoice (status Void, with a
  note).
"""

from __future__ import annotations

import base64
import errno
import hashlib
import logging
import os
import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from ap.app import services
from ap.app.layout import FolderLayout, InboxDir, layout_of
from ap.check import check_totals
from ap.config import Config, OutsideSandboxError
from ap.invoice_number import compare
from ap.io.files import FileBusyError, LocalFileStore
from ap.io.store import NotFoundError, Store, StoreError
from ap.ledger import (
    ABSENT,
    PRESENT,
    UNCLEAR,
    ActionBlockedError,
    ActionNotVerifiedError,
    Ledger,
    LedgerConflictError,
    LedgerCorruptError,
    LedgerUnavailableError,
    State,
)
from ap.match_rules import parse_pr_po
from ap.naming import MissingInformationError, UnsafeNameError, pdf_file_name
from ap.record import (
    DocumentFields,
    FlagCode,
    FlagFields,
    LineFields,
    NewInvoice,
    Status,
)
from ap.rules import CompanyRules, load_checks, load_companies, load_matching, load_naming

log = logging.getLogger(__name__)
AREA = "inbox"
NOT_INVOICES = "Not Invoices"
NOT_INVOICE_REASONS = ("Statement", "Remittance", "Reminder", "Not AP", "Duplicate")
CURRENCIES = ("USD", "CAD", "EUR", "GBP")
NOTE_MAX = 4000
_ID_CHARS = re.compile(r"^[A-Za-z0-9_.-]{3,400}$")
_MOVE_KIND = "inbox_move"
_CREATE_KIND = "inbox_create"  # a PDF written from an email attachment (ap.app.email_service)


class InboxError(Exception):
    """A refusal with a plain sentence (``code`` is for the page)."""

    def __init__(self, message: str, code: str = "refused") -> None:
        super().__init__(message)
        self.code = code


# -- where things are ------------------------------------------------------------------------

def _companies(companies: CompanyRules | None) -> CompanyRules:
    return companies or load_companies()


def company_codes(companies: CompanyRules | None = None) -> list[str]:
    return [c.code for c in _companies(companies).company]


def _layout(config: Config, companies: CompanyRules | None = None) -> FolderLayout:
    return layout_of(config, companies)


def _inbox_dirs(config: Config, companies: CompanyRules | None = None) -> list[InboxDir]:
    return _layout(config, companies).inbox_dirs()


def _inbox_dir(config: Config, key: str, companies: CompanyRules | None = None) -> InboxDir:
    for d in _inbox_dirs(config, companies):
        if d.key == key:
            return d
    raise InboxError("There is no such file in the inbox.", "not_found")


def ap_folder(config: Config, code: str, companies: CompanyRules | None = None) -> Path:
    c = _companies(companies)
    return config.guard(config.sandbox_root / c.by_code(code).folder / c.folders.ap)


def inbox_folder(config: Config, code: str, companies: CompanyRules | None = None) -> Path:
    """The inbox folder whose key is ``code`` (a company code; ``inbox`` in a demo folder)."""
    return _inbox_dir(config, code, companies).path


def to_record_folder(config: Config, code: str | None,
                     companies: CompanyRules | None = None) -> Path:
    """Where an added invoice's PDF goes (``1 To Record``; ``Pending Invoices``)."""
    return _layout(config, companies).pending_dir(code)


def _rel(config: Config, path: Path) -> str:
    return config.guard(path).relative_to(config.sandbox_root).as_posix()


def _norm(path: Path) -> Path:
    return Path(os.path.normcase(path))


def _inside(path: Path, root: Path) -> bool:
    return _norm(path).is_relative_to(_norm(root))


# -- file ids --------------------------------------------------------------------------------

def file_id(code: str, name: str) -> str:
    """A stable id: ``<company>.<file name in base64url>``. Letters, digits and ``_ . -`` only."""
    raw = base64.urlsafe_b64encode(name.encode("utf-8")).decode("ascii").rstrip("=")
    return f"{code}.{raw}"


def parse_file_id(value: str, companies: CompanyRules | None = None,
                  keys: Sequence[str] | None = None,
                  suffixes: Sequence[str] = (".pdf",)) -> tuple[str, str]:
    """(inbox key, file name); ``InboxError`` for anything that is not an id AP made. The keys
    are the layout's inbox keys (the company codes unless ``keys`` says otherwise); the file
    name must end in one of ``suffixes`` (a PDF, or an email for the email screen)."""
    bad = InboxError("There is no such file in the inbox.", "not_found")
    if not _ID_CHARS.match(value) or "." not in value:
        raise bad
    code, _, raw = value.partition(".")
    if code not in (company_codes(companies) if keys is None else keys) or not raw:
        raise bad
    try:
        name = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)).decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        raise bad from None
    if (not name or name in (".", "..") or any(c in name for c in '/\\:\x00')
            or Path(name).suffix.casefold() not in suffixes):
        raise bad
    return code, name


def _keys(config: Config, companies: CompanyRules | None = None) -> list[str]:
    return [d.key for d in _inbox_dirs(config, companies)]


def resolve_file(config: Config, value: str, companies: CompanyRules | None = None,
                 suffixes: Sequence[str] = (".pdf",)) -> Path:
    """The real file for an id: a regular ``.pdf`` (or, for the email screen, an email file)
    directly inside that company's ``AP Inbox`` folder, links not followed out of the sandbox.
    ``InboxError`` otherwise."""
    code, name = parse_file_id(value, companies, _keys(config, companies), suffixes)
    folder = inbox_folder(config, code, companies)
    path = folder / name
    try:
        config.guard(path)
        if path.is_symlink() or not path.is_file():
            raise InboxError("That file is not in the inbox any more.", "not_found")
        real = path.resolve(strict=True)
        if not _inside(real.parent, folder.resolve(strict=True)) or real.parent != folder.resolve():
            raise InboxError("That file is outside the inbox folder, so AP will not use it.")
    except OutsideSandboxError:
        raise InboxError("That file is outside the AP folders, so AP will not use it.") from None
    except OSError:
        raise InboxError("That file is not in the inbox any more.", "not_found") from None
    return path


# -- listing ---------------------------------------------------------------------------------

def list_inbox(config: Config, companies: CompanyRules | None = None) -> list[dict[str, Any]]:
    """Every company's waiting PDFs (the ``Not Invoices`` subfolder is not looked into), newest
    first. A file that is locked or still syncing is listed with ``busy`` true, never an
    error."""
    found: list[dict[str, Any]] = []
    for box in _inbox_dirs(config, companies):
        code, folder = box.key, box.path
        try:
            entries = sorted(os.scandir(folder), key=lambda e: e.name.casefold())
        except FileNotFoundError:
            continue
        except OSError:
            continue  # the folder is locked this moment: listed again in a few seconds
        for entry in entries:
            if Path(entry.name).suffix.casefold() != ".pdf":
                continue
            try:
                if entry.is_symlink() or not entry.is_file():
                    continue
                st = entry.stat()
                size, added, busy = st.st_size, date.fromtimestamp(st.st_mtime), st.st_size == 0
            except OSError:
                size, added, busy = None, None, True
            found.append({
                "id": file_id(code, entry.name), "name": entry.name, "company": box.company,
                "size": size, "added": added.isoformat() if added else None, "busy": busy,
            })
    found.sort(key=lambda f: (f["added"] or "9999", f["name"].casefold()), reverse=False)
    return found


def read_file(path: Path) -> bytes:
    try:
        return services.read_pdf(path)
    except services.DocumentProblem as exc:
        raise InboxError(str(exc), exc.code) from None


# -- suggestions -----------------------------------------------------------------------------

_NO = re.compile(
    r"(?:invoice|inv|credit\s*memo)\s*(?:no\.?|number|#|nr\.?)?\s*[:#]?\s*([A-Z0-9][A-Z0-9/_-]{2,29})",
    re.IGNORECASE)
_NO_LABEL = re.compile(r"^(?:invoice|credit memo|facture)\s*$", re.IGNORECASE)
_MONTHS = {m: i for i, m in enumerate(
    "january february march april may june july august september october november december"
    .split(), 1)}
_DATE_LONG = re.compile(r"\b([A-Za-z]{3,9})\.? (\d{1,2}),? (\d{4})\b")
_DATE_ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_DATE_US = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b")
_TOTAL = re.compile(r"(?:total\s*due|amount\s*due|balance\s*due|total)\s*"
                    r"(?:\([A-Za-z]{3}\))?[^\d(\-]{0,30}"
                    r"(\(?-?\$?\s?[\d,]+\.\d{2}\)?)", re.IGNORECASE)
_PO = re.compile(r"(?<!\d)45\d{8}(?!\d)")


def _month(name: str) -> int | None:
    key = name.casefold()
    for full, n in _MONTHS.items():
        if full == key or (len(key) >= 3 and full.startswith(key)):
            return n
    return None


def parse_date(text: str | None) -> date | None:
    """A date from text a person selected or the PDF printed: ``November 2, 2026``,
    ``2026-11-02`` or ``11/02/2026`` (month first). None when it is not one."""
    t = (text or "").strip()
    if not t:
        return None
    try:
        if m := _DATE_ISO.fullmatch(t):
            return date(int(m[1]), int(m[2]), int(m[3]))
        if m := _DATE_US.fullmatch(t):
            return date(int(m[3]), int(m[1]), int(m[2]))
        if m := _DATE_LONG.fullmatch(t):
            month = _month(m[1])
            return date(int(m[3]), month, int(m[2])) if month else None
    except ValueError:
        return None
    return None


_AMOUNT = re.compile(r"\d{1,3}(?:[, ]\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?|\.\d+")


def parse_money(text: str | None) -> Decimal | None:
    """An amount from text: ``$1,234.56``, ``CAD$ 12``, ``(1,234.56)`` (a credit) or ``-12.5``.
    Commas (or spaces) are only thousands groups of three: ``12,5`` and ``1,2345`` are not
    amounts. Exact, whole cents; None when blank or not an amount. Never a float."""
    t = (text or "").strip()
    if not t:
        return None
    negative = (t.startswith("(") and t.endswith(")")) or t.startswith("-") or t.endswith("-")
    core = re.sub(r"[A-Za-z$€£()\-]", "", t).strip()
    if not _AMOUNT.fullmatch(core):
        return None
    try:
        value = Decimal(core.replace(",", "").replace(" ", ""))
        cents = value.quantize(Decimal("0.01"))
    except InvalidOperation:
        return None
    if cents != value:
        return None
    return -cents if negative and cents else cents


def _page_text(data: bytes) -> str:
    from ap.io.pdf import read_pdf

    facts = read_pdf(data)
    return "\n".join(facts.page_texts) if facts.state == "ok" else ""


def vendor_list(store: Store | None) -> list[dict[str, Any]]:
    """Vendors already in the record (ID and name, with how many invoices), plus SAP Data's
    vendor records when that screen has made any. Sorted by name."""
    seen: dict[tuple[str, str], dict[str, Any]] = {}
    if store is not None:
        for inv in store.iter_invoices():
            name = (inv.vendor_name or "").strip()
            if not name:
                continue
            key = ((inv.vendor_id or "").strip().lstrip("0"), name.casefold())
            entry = seen.setdefault(key, {"id": (inv.vendor_id or "").strip() or None,
                                          "name": name, "invoices": 0, "source": "record"})
            entry["invoices"] += 1
        try:
            recs = store.records("sapdata", "vendor")
        except StoreError:
            recs = []
        for rec in recs:
            d = rec.data
            name = str(d.get("name") or d.get("vendor_name") or "").strip()
            vid = str(d.get("id") or d.get("vendor_id") or d.get("supplier_id") or "").strip()
            if name:
                key = (vid.lstrip("0"), name.casefold())
                seen.setdefault(key, {"id": vid or None, "name": name, "invoices": 0,
                                      "source": "sapdata"})
    return sorted(seen.values(), key=lambda v: (v["name"].casefold(), v["id"] or ""))


def lookup_vendors(store: Store | None, query: str, limit: int = 20) -> list[dict[str, Any]]:
    q = query.strip().casefold()
    hits = [v for v in vendor_list(store)
            if not q or q in v["name"].casefold() or q in (v["id"] or "").casefold()]
    hits.sort(key=lambda v: (not v["name"].casefold().startswith(q), -v["invoices"],
                             v["name"].casefold()))
    return hits[:limit]


def lookup_people(store: Store | None, query: str, limit: int = 20) -> list[dict[str, Any]]:
    """Requestors already on invoices, plus the Directory's people (Settings)."""
    names: dict[str, str] = {}
    if store is not None:
        for inv in store.iter_invoices():
            n = (inv.requestor or "").strip()
            if n:
                names.setdefault(n.casefold(), n)
        try:
            recs = store.records("settings", "person")
        except StoreError:
            recs = []
        for rec in recs:
            n = str(rec.data.get("name") or "").strip()
            if n and rec.data.get("active", True):
                names.setdefault(n.casefold(), n)
    q = query.strip().casefold()
    hits = sorted((n for k, n in names.items() if not q or q in k),
                  key=lambda n: (not n.casefold().startswith(q), n.casefold()))
    return [{"name": n} for n in hits[:limit]]


def suggest(config: Config, store: Store | None, value: str,
            companies: CompanyRules | None = None) -> dict[str, Any]:
    """What the PDF's text suggests for the form. Every value is a suggestion with where it came
    from; nothing is filled in by the program. Never raises for a PDF that cannot be read: the
    answer is then empty with a ``note``."""
    path = resolve_file(config, value, companies)
    key, _ = parse_file_id(value, companies, _keys(config, companies))
    code = _inbox_dir(config, key, companies).company
    return suggest_from_bytes(store, code, read_file(path))


def suggest_from_bytes(store: Store | None, code: str | None, data: bytes) -> dict[str, Any]:
    """``suggest`` for a PDF already in memory (an email attachment)."""
    out: dict[str, Any] = {"company": code, "note": None, "vendor": None, "invoice_number": None,
                           "invoice_date": None, "amount": None, "credit": False, "po_numbers": []}
    text = _page_text(data)
    if not text.strip():
        out["note"] = ("No text could be read from this PDF (it may be a scan). "
                       "Fill the form by hand.")
        return out
    folded = text.casefold()
    best = None
    for v in vendor_list(store):
        name = v["name"]
        longer = best is None or len(name) > len(best["name"])
        if len(name) >= 4 and name.casefold() in folded and longer:
            best = v
    if best:
        out["vendor"] = {"id": best["id"], "name": best["name"],
                         "source": "vendor list and PDF text"}
    for m in _NO.finditer(text):
        token = m.group(1)
        if re.search(r"\d", token) and not _NO_LABEL.match(token):
            out["invoice_number"] = {"value": token, "source": "Printed on the PDF"}
            break
    for pattern in (_DATE_LONG, _DATE_ISO, _DATE_US):
        for m in pattern.finditer(text):
            d = parse_date(m.group(0))
            if d:
                out["invoice_date"] = {"value": d.isoformat(), "source": "Printed on the PDF"}
                break
        if out["invoice_date"]:
            break
    totals = _TOTAL.findall(text)
    if totals:
        amount = parse_money(totals[-1])
        if amount is not None:
            out["amount"] = {"value": format(amount, "f"), "source": "Printed on the PDF"}
            out["credit"] = amount < 0
    out["po_numbers"] = [{"value": n, "source": "Printed on the PDF"}
                         for n in dict.fromkeys(_PO.findall(text))]
    return out


# -- the form --------------------------------------------------------------------------------

class GlLineIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    gl: str = Field(default="", max_length=40)
    cost_center: str = Field(default="", max_length=60)
    kind: Literal["cost_center", "wbs"] = "cost_center"
    amount: str = Field(default="", max_length=40)
    text: str = Field(default="", max_length=200)


class FormIn(BaseModel):
    """The intake form as the page sends it: all text; Python reads the money and dates."""

    model_config = ConfigDict(extra="ignore")

    date_received: str = Field(default="", max_length=20)
    company: str = Field(default="", max_length=8)
    vendor_id: str = Field(default="", max_length=40)
    vendor_name: str = Field(default="", max_length=200)
    invoice_number: str = Field(default="", max_length=60)
    invoice_date: str = Field(default="", max_length=30)
    currency: str = Field(default="USD", max_length=3)
    tax: str = Field(default="", max_length=40)
    gst: str = Field(default="", max_length=40)
    qst: str = Field(default="", max_length=40)
    amount: str = Field(default="", max_length=40)
    description: str = Field(default="", max_length=500)
    requestor: str = Field(default="", max_length=120)
    coding: Literal["po", "no_po"] = "po"
    po_numbers: list[str] = Field(default_factory=list, max_length=20)
    gl_lines: list[GlLineIn] = Field(default_factory=list, max_length=30)
    service_period: str = Field(default="", max_length=120)
    passthrough: str = Field(default="", max_length=120)
    project: str = Field(default="", max_length=120)
    passthrough_month: str = Field(default="", max_length=20)
    notes: str = Field(default="", max_length=NOTE_MAX)
    # the fields still marked Suggested when the person pressed Add Invoice
    suggested: list[str] = Field(default_factory=list, max_length=20)


@dataclass
class ReadForm:
    """The form as Python understands it. ``problems`` maps a field to a plain sentence for
    what cannot be read or is missing (``missing`` only counts for Add Invoice)."""

    company: str | None = None
    vendor_id: str | None = None
    vendor_name: str | None = None
    invoice_number: str | None = None
    invoice_date: date | None = None
    date_received: date | None = None
    currency: str | None = None
    tax: Decimal | None = None
    gst: Decimal | None = None
    qst: Decimal | None = None
    amount: Decimal | None = None
    description: str | None = None
    requestor: str | None = None
    coding: str = "po"
    refs: list[tuple[str, str]] = field(default_factory=list)  # (kind, number)
    # gl, cost center or WBS, amount, text
    gl_lines: list[tuple[str, str, Decimal | None, str]] = field(default_factory=list)
    service_period: str | None = None
    passthrough: str | None = None
    project: str | None = None
    passthrough_month: date | None = None
    notes: str | None = None
    problems: dict[str, str] = field(default_factory=dict)
    missing: dict[str, str] = field(default_factory=dict)

    @property
    def pr_po_cell(self) -> str:
        if self.coding == "no_po":
            return "N/A"
        parts = [{"po": "", "pr": "PR ", "minor_pr": "Minor PR "}[k] + n for k, n in self.refs]
        return "/".join(parts)


def _blank(text: str) -> str | None:
    t = " ".join(text.split())
    return t or None


def read_form(form: FormIn, today: date, companies: CompanyRules | None = None) -> ReadForm:
    r = ReadForm(coding=form.coding)
    codes = company_codes(companies)
    if form.company and form.company not in codes:
        r.problems["company"] = "That company is not one of the four."
    r.company = form.company if form.company in codes else None
    if not r.company:
        r.missing["company"] = "Choose the company."
    r.vendor_id = _blank(form.vendor_id)
    r.vendor_name = _blank(form.vendor_name)
    if not r.vendor_name:
        r.missing["vendor_name"] = "Enter the vendor."
    r.invoice_number = _blank(form.invoice_number)
    if not r.invoice_number:
        r.missing["invoice_number"] = "Enter the invoice number."
    cur = form.currency.strip().upper()
    if cur and not re.fullmatch(r"[A-Z]{3}", cur):
        r.problems["currency"] = "That currency is not a three-letter code."
    r.currency = cur if re.fullmatch(r"[A-Z]{3}", cur) else None
    if not r.currency:
        r.missing["currency"] = "Choose the currency."

    for name in ("invoice_date", "date_received", "passthrough_month"):
        text = getattr(form, name).strip()
        value = None
        if text:
            value = parse_date(text)
            if value is None and re.fullmatch(r"\d{4}-\d{2}", text):
                value = parse_date(text + "-01")
            if value is None:
                r.problems[name] = "That date is not valid. Use month/day/year."
        setattr(r, name, value)
    if r.date_received is None and "date_received" not in r.problems:
        r.date_received = today
    if r.invoice_date is None and "invoice_date" not in r.problems:
        r.missing["invoice_date"] = "Enter the invoice date."

    for name in ("tax", "gst", "qst", "amount"):
        text = getattr(form, name)
        value = parse_money(text)
        if text.strip() and value is None:
            r.problems[name] = "That is not an amount in dollars and cents."
        setattr(r, name, value)
    if r.amount is None and "amount" not in r.problems:
        r.missing["amount"] = "Enter the amount."
    if r.company != "1320" and (r.gst is not None or r.qst is not None):
        r.problems["gst"] = "GST and QST are only for company 1320."

    r.description, r.requestor = _blank(form.description), _blank(form.requestor)
    r.service_period, r.passthrough = _blank(form.service_period), _blank(form.passthrough)
    r.project = _blank(form.project)
    r.notes = form.notes.strip() or None

    if form.coding == "po":
        rules = load_matching().pr_po
        for raw in form.po_numbers:
            text = raw.strip()
            if not text:
                continue
            cell = parse_pr_po(text, rules)
            if cell.state != "refs":
                r.problems["po_numbers"] = (
                    f"'{text}' is not a PO (45…) or PR (20…) number. Check the digits.")
                continue
            for ref in cell.refs:
                if (ref.kind, ref.number) not in r.refs:
                    r.refs.append((ref.kind, ref.number))
    else:
        for i, line in enumerate(form.gl_lines, 1):
            if not (line.gl.strip() or line.cost_center.strip() or line.amount.strip()):
                continue
            amount = parse_money(line.amount)
            if line.amount.strip() and amount is None:
                r.problems["gl_lines"] = f"Line {i}: that is not an amount."
            if not line.gl.strip():
                r.problems["gl_lines"] = f"Line {i}: enter the GL account."
            r.gl_lines.append(
                (line.gl.strip(), line.cost_center.strip(), amount, line.text.strip()))
        if r.gl_lines and "gl_lines" not in r.problems:
            if any(a is None for _, _, a, _ in r.gl_lines) and len(r.gl_lines) > 1:
                r.problems["gl_lines"] = "Every GL line needs its amount when there are several."
            elif r.amount is not None and all(a is not None for _, _, a, _ in r.gl_lines):
                total = sum((a for _, _, a, _ in r.gl_lines if a is not None), Decimal(0))
                taxes = sum((x for x in (r.tax, r.gst, r.qst) if x is not None), Decimal(0))
                net = r.amount - taxes
                if total not in (r.amount, net):
                    r.problems["gl_lines"] = (
                        f"The GL lines add up to {total:,.2f}, not the invoice amount "
                        f"{r.amount:,.2f}. Left to allocate: {r.amount - total:,.2f}.")
    return r


# -- checks (warnings only; they never block) -------------------------------------------------

def _warning(code: str, severity: str, text: str) -> dict[str, str]:
    return {"code": code, "severity": severity, "text": text}


def _same_vendor(inv, r: ReadForm) -> bool:
    mine, theirs = (r.vendor_id or "").lstrip("0"), (inv.vendor_id or "").strip().lstrip("0")
    if mine and theirs and mine == theirs:
        return True
    return bool(r.vendor_name and inv.vendor_name
                and r.vendor_name.casefold() == inv.vendor_name.strip().casefold())


def check_form(store: Store | None, today: date, r: ReadForm, *,
               ignore_invoice: int | None = None) -> list[dict[str, str]]:
    """Warnings for the form as filled so far (the checks of AP_Plan.md §4.2, from ``ap.check``
    and ``ap.invoice_number``): a possible duplicate, a date in the future, the amount against
    the taxes. Each has a ``severity`` ("flag" needs a look, "note" is for information). The
    remit-to check needs the PDF's remit-to, which the form does not hold: it stays with the
    engine's reading (``ap check``)."""
    warns: list[dict[str, str]] = []
    if r.invoice_date and r.invoice_date > today:
        warns.append(_warning(
            "date_future", "flag",
            f"The invoice date {r.invoice_date:%m/%d/%Y} is in the future."))
    if r.amount is not None:
        credit = r.amount < 0
        rules = load_checks().totals
        totals = check_totals("credit_memo" if credit else "invoice", r.amount, r.tax, r.gst,
                              r.qst, (), rules)
        for f in totals.flags:
            if f.code in ("credit_sign_applied",):
                continue
            warns.append(_warning(f"totals_{f.code}", "flag" if f.severity != "note" else "note",
                                  f.text))
    if store is not None and (r.invoice_number or r.amount is not None):
        near = load_checks().duplicates.near_days
        same, probable, amount_hits = [], [], []
        for inv in store.iter_invoices():
            if inv.id == ignore_invoice or inv.status == Status.VOID or not _same_vendor(inv, r):
                continue
            match = compare(r.invoice_number, inv.invoice_number)
            label = f"Inv. {inv.invoice_number} ({inv.status.value})"
            if match == "same":
                same.append(label)
            elif match == "probable":
                probable.append(label)
            elif (r.amount is not None and inv.amount is not None
                  and abs(inv.amount) == abs(r.amount) and r.invoice_date and inv.invoice_date
                  and abs((inv.invoice_date - r.invoice_date).days) <= near):
                amount_hits.append(label)
        if same:
            warns.append(_warning(
                "duplicate_number", "flag",
                "Possible duplicate: this vendor already has " + ", ".join(same[:3]) + "."))
        if probable:
            warns.append(_warning("duplicate_probable", "flag",
                                  "This invoice number may match " + ", ".join(probable[:3]) + "."))
        if amount_hits:
            warns.append(_warning("duplicate_amount", "flag",
                                  "Same vendor, amount and nearly the same date as "
                                  + ", ".join(amount_hits[:3]) + " under another number."))
    return warns


def allocation(r: ReadForm) -> dict[str, str] | None:
    """For No PO Needed: the invoice total, what the GL lines allocate and what is left (exact
    text). None when the coding is PO / PR or there is no amount."""
    if r.coding != "no_po" or r.amount is None:
        return None
    done = sum((a for _, _, a, _ in r.gl_lines if a is not None), Decimal(0))
    return {"total": format(r.amount, "f"), "allocated": format(done, "f"),
            "left": format(r.amount - done, "f")}


def form_result(store: Store | None, today: date, form: FormIn,
                companies: CompanyRules | None = None) -> dict[str, Any]:
    """What the page shows while the form is filled: ``warnings`` (never blocking), ``problems``
    (a field whose text cannot be read), ``required`` (fields Add Invoice still needs),
    ``allocation`` (No PO Needed) and ``vendor_not_set_up``."""
    r = read_form(form, today, companies)
    return {"warnings": check_form(store, today, r), "problems": r.problems,
            "required": r.missing, "allocation": allocation(r),
            "vendor_not_set_up": bool(r.vendor_name and not r.vendor_id)}


# -- the one place a file moves ---------------------------------------------------------------

def move_no_overwrite(src: Path, dst: Path) -> None:
    """Give ``src`` the name ``dst``; ``FileExistsError`` if ``dst`` exists, ``FileNotFoundError``
    if ``src`` is gone, ``PermissionError`` if it is locked. Never replaces a file. Away from
    Windows the file is linked under the new name first; if the old name cannot then be removed
    the file is under both names, which ``_move`` reports."""
    if os.name == "nt":
        os.rename(src, dst)  # Windows refuses an existing target
    else:
        os.link(src, dst)  # refuses an existing target
        os.unlink(src)  # the name it had; the file itself now has the new name


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _safe_folder(config: Config, folder: Path) -> None:
    """``folder`` (which may not exist yet) is inside the sandbox once links are followed, and no
    folder on the way down from the sandbox root is a link or junction. ``InboxError`` otherwise."""
    outside = InboxError("That folder is a link or leads outside the AP folders, so AP will not "
                         "move a file there.", "refused")
    root = config.sandbox_root
    try:
        rel = config.guard(folder).relative_to(root)
    except (OutsideSandboxError, ValueError):
        raise outside from None
    here = root
    for part in rel.parts:
        here = here / part
        if here.exists() and (here.is_symlink() or here.is_junction()):
            raise outside
    if here.exists() and not _inside(here.resolve(), root.resolve()):
        raise outside


def _where(config: Config, src: Path, dst: Path) -> str:
    return f'"{_rel(config, src)}" and "{_rel(config, dst)}"'


def _disk(src: Path, dst: Path, sha256: str) -> str:
    """What is true on disk after a move was tried: ``untouched`` (only at the source),
    ``moved`` (only at the target, with the expected content), ``both`` (the same content under
    both names) or ``unclear``."""
    try:
        s, d = src.exists(), dst.exists()
        if s and not d:
            return "untouched"
        if d and not s:
            return "moved" if _sha(dst) == sha256 else "unclear"
        if s and d:
            return "both" if _sha(src) == sha256 == _sha(dst) else "unclear"
    except OSError:
        pass
    return "unclear"


def _too_long(exc: OSError) -> bool:
    return exc.errno == errno.ENAMETOOLONG or getattr(exc, "winerror", None) == 206


def _untouched(exc: Exception, src: Path, dst: Path) -> InboxError:
    """The sentence for a move that failed with the file still at its source."""
    if isinstance(exc, FileExistsError):
        return InboxError(f'A file named "{dst.name}" appeared in {dst.parent.name} just now. '
                          "Nothing was overwritten.", "name_taken")
    if isinstance(exc, FileNotFoundError):
        return InboxError("The file disappeared before it could be moved. Nothing was changed.",
                          "gone")
    if isinstance(exc, PermissionError | FileBusyError):
        return InboxError(f'"{src.name}" is locked or still syncing from OneDrive. '
                          "Nothing was moved; try again in a moment.", "busy")
    if isinstance(exc, ActionBlockedError):
        return InboxError("What is on disk is not what AP expected, so it left the files alone. "
                          "Look at the folder, then try again.", "blocked")
    if isinstance(exc, ActionNotVerifiedError):
        return InboxError("The move did not check out afterwards. Look at the folders before "
                          "trying again.", "blocked")
    if isinstance(exc, LedgerConflictError | LedgerUnavailableError | LedgerCorruptError):
        return InboxError("AP's move log refused this move, so the file was not touched.",
                          "blocked")
    if isinstance(exc, OSError) and _too_long(exc):
        return InboxError("The file's new name or folder path is too long for Windows. Nothing "
                          "was moved; shorten the vendor name or the invoice number.",
                          "name_too_long")
    return InboxError(f"The file could not be moved ({type(exc).__name__}). "
                      "Nothing was overwritten.", "failed")


def _move(config: Config, src: Path, dst: Path, sha256: str, action_id: str, why: str) -> bool:
    """Move ``src`` to ``dst`` through the ledger. Returns True when the move and its ledger line
    are both done, False when the file DID move but the ledger's "done" line could not be
    written (the caller carries on and says so). Raises ``InboxError`` with a sentence when it
    did not move. After ANY failure the disk is looked at and the sentence says what is true:
    untouched, or exactly where the file is (both names, or not clear)."""
    src, dst = config.guard(src), config.guard(dst)
    root = config.sandbox_root
    if not src.is_file() or src.is_symlink():
        raise InboxError("The file is not where AP expected it. Nothing was moved.", "gone")
    _safe_folder(config, src.parent)
    _safe_folder(config, dst.parent)
    if len(str(dst)) > MAX_PATH:
        raise InboxError("The file's new path is too long for Windows. Nothing was moved; "
                         "shorten the vendor name or the invoice number.", "name_too_long")
    if dst.exists():
        raise InboxError(f'A file named "{dst.name}" is already in {dst.parent.name}. '
                         "AP never overwrites a file, so nothing was moved. "
                         "Rename or remove one of them yourself, then try again.", "name_taken")
    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
        ledger = Ledger(LocalFileStore(config.agent_state_dir))
    except (LedgerUnavailableError, LedgerCorruptError, FileBusyError, OSError) as exc:
        if isinstance(exc, OSError) and _too_long(exc):
            raise _untouched(exc, src, dst) from None
        raise InboxError("AP's move log could not be opened, so nothing was moved. "
                         f"Try again in a moment. ({type(exc).__name__})", "busy") from None

    def check() -> State:
        s, d = src.exists(), dst.exists()
        if s and not d:
            return ABSENT
        if d and not s:
            try:
                return PRESENT if _sha(dst) == sha256 else UNCLEAR
            except OSError:
                return UNCLEAR
        return UNCLEAR

    def do() -> dict[str, Any]:
        move_no_overwrite(src, dst)
        return {"to": _rel(config, dst)}

    params = {"from": src.relative_to(root).as_posix(), "to": dst.relative_to(root).as_posix(),
              "sha256": sha256, "why": why}
    try:
        ledger.run(action_id, _MOVE_KIND, params, do, check)
    except Exception as exc:
        state = _disk(src, dst, sha256)
        if state == "moved":
            return False  # in place and intact; only the ledger's line is missing
        if state == "untouched" or (isinstance(exc, FileExistsError) and src.exists()):
            raise _untouched(exc, src, dst) from None
        if state == "both":
            raise InboxError(
                f"The file is now under both names, {_where(config, src, dst)}: the old name "
                "could not be removed. Remove one of them yourself.", "both_names") from None
        raise InboxError(
            "AP cannot tell where the file is now. Look in both places, "
            f"{_where(config, src, dst)}, before trying again.", "unclear") from None
    return True


def _new_token() -> str:
    return uuid.uuid4().hex[:16]


def _action(kind: str, token: str) -> str:
    return f"inbox-{kind}-{token}"


# -- Add Invoice ------------------------------------------------------------------------------

def _stamp(config: Config) -> str:
    return config.user_name


def _flags(r: ReadForm, warnings: Sequence[dict[str, str]]) -> list[FlagFields]:
    flags: list[FlagFields] = []
    if r.coding == "po" and not r.refs:
        flags.append(FlagFields(code=FlagCode.NO_PO, note="No PO or PR was given at intake."))
    if not r.vendor_id:
        flags.append(FlagFields(code=FlagCode.VENDOR_NOT_SET_UP,
                                note="Typed at intake with no SAP vendor ID."))
    for w in warnings:
        if w["severity"] == "flag":
            # no flag code of its own yet: a program-raised "manual" flag carrying the warning
            flags.append(FlagFields(code=FlagCode.MANUAL, manual=False,
                                    note=f"Check at intake: {w['text']}"))
    return flags


def _lines(r: ReadForm) -> list[LineFields]:
    if r.coding == "no_po":
        out = []
        for gl, cc, amount, text in r.gl_lines:
            out.append(LineFields(no_po_needed=True, gl=gl or None, cost_center=cc or None,
                                  amount=amount, requestor=r.requestor, note=text or None))
        return out or [LineFields(no_po_needed=True, amount=r.amount, requestor=r.requestor)]
    if not r.refs:
        return [LineFields(amount=r.amount, requestor=r.requestor)]
    single = len(r.refs) == 1
    return [LineFields(po=n if k == "po" else None, pr=n if k != "po" else None,
                       minor_pr=k == "minor_pr", amount=r.amount if single else None,
                       requestor=r.requestor) for k, n in r.refs]


MAX_PATH = 259  # Windows' limit on a full path, less the end mark
NAME_MAX = 150  # characters of the house name before ".pdf"; the vendor part is cut to fit
_SUGGESTED_LABELS = {"vendor_name": "vendor", "vendor_id": "vendor ID", "company": "company",
                     "invoice_number": "invoice no.",
                     "invoice_date": "invoice date", "amount": "amount", "po_numbers": "PO / PR"}


def _new_invoice(r: ReadForm, warnings: Sequence[dict[str, str]], document: str, sha: str,
                 size: int) -> NewInvoice:
    """The invoice Add Invoice records for a form read without problems (a PDF already filed
    at ``document``, a path inside the root)."""
    assert r.company and r.vendor_name and r.invoice_number and r.invoice_date
    assert r.amount is not None
    no_po = r.coding == "no_po"
    gl_text = (", ".join(g for g, *_ in r.gl_lines if g) or None) if no_po else None
    cc_text = (", ".join(c for _, c, *_ in r.gl_lines if c) or None) if no_po else None
    return NewInvoice(
        date_received=r.date_received, company=r.company, vendor_id=r.vendor_id,
        vendor_name=r.vendor_name, invoice_number=r.invoice_number,
        invoice_date=r.invoice_date, currency=r.currency, tax=r.tax,
        gst=r.gst, qst=r.qst, amount=r.amount, description=r.description,
        requestor=r.requestor, pr_po=r.pr_po_cell,
        gl=gl_text, cost_center=cc_text,
        service_period=r.service_period, passthrough=r.passthrough, project=r.project,
        passthrough_month=r.passthrough_month, notes=r.notes,
        status=Status.PENDING, lines=tuple(_lines(r)), flags=tuple(_flags(r, warnings)),
        documents=(DocumentFields(path=document, sha256=sha, size=size),),
    )


def house_name(r: ReadForm, folder: Path | None = None) -> str:
    """The house-rule file name (``ap.naming``), with the vendor part cut when the whole would be
    longer than ``NAME_MAX`` characters or the full path (``folder`` plus the name) longer than
    Windows allows. ``InboxError`` if it cannot be made."""
    assert r.vendor_name and r.invoice_number and r.invoice_date and r.amount is not None
    vendor, naming = r.vendor_name, load_naming()
    limit = NAME_MAX if folder is None else min(NAME_MAX, MAX_PATH - len(str(folder)) - 1 - 4)
    if limit < 40:
        raise InboxError("The folder path is already too long for Windows to add a file name "
                         "to. Tell Arko.", "name_too_long")
    for _ in range(4):
        try:
            name = pdf_file_name(vendor, r.invoice_number, r.invoice_date, r.currency, r.amount,
                                 naming)
        except (MissingInformationError, UnsafeNameError) as exc:
            raise InboxError(f"A file name cannot be made from these details: {exc}.",
                             "invalid_input") from None
        excess = len(name) - len(".pdf") - limit
        if excess <= 0:
            return name
        if len(vendor) - excess < 5:
            break
        vendor = vendor[:len(vendor) - excess].rstrip(" .")
    raise InboxError("The invoice number is too long to make a file name from. Check it.",
                     "name_too_long")


def _clash(dst: Path) -> InboxError:
    return InboxError(f'A file named "{dst.name}" is already in {dst.parent.name}. '
                      "AP never overwrites a file, so nothing was moved. "
                      "Rename or remove one of them yourself, then try again.", "name_taken")


_LEDGER_NOTE = ("The file was moved, but AP's move log could not write its last line "
                "(it will show under Needs a Look until the log is mended).")


def add_invoice(config: Config, store: Store, today: date, file_value: str, form: FormIn,
                companies: CompanyRules | None = None) -> dict[str, Any]:
    """Validate, name, move and record. ``InboxError`` (a sentence) when it cannot; then the
    file has not moved and nothing is in the record, or the sentence says where the file is."""
    companies = _companies(companies)
    r = read_form(form, today, companies)
    if r.problems:
        field_, text = next(iter(r.problems.items()))
        raise InboxError(text, "invalid_input")
    if r.missing:
        raise InboxError(next(iter(r.missing.values())), "invalid_input")
    assert r.company and r.vendor_name and r.invoice_number and r.invoice_date
    assert r.amount is not None
    src = resolve_file(config, file_value, companies)  # the chosen Company decides the folder
    target_folder = to_record_folder(config, r.company, companies)
    name = house_name(r, target_folder)
    data = read_file(src)
    sha = hashlib.sha256(data).hexdigest()
    dst = target_folder / name
    warnings = check_form(store, today, r)
    token = _new_token()
    accepted = [_SUGGESTED_LABELS[k] for k in form.suggested if k in _SUGGESTED_LABELS]
    note = "Added from the Inbox"
    if accepted:
        note += ". Accepted suggestions on Add: " + ", ".join(accepted)
    ledger_ok = _move(config, src, dst, sha, _action("add", token), "add invoice")
    by = _stamp(config)
    try:
        with store.transaction():
            inv = store.add_invoice(
                _new_invoice(r, warnings, _rel(config, dst), sha, len(data)), by=by, note=note)
            store.add_record(AREA, "move", token, {
                "state": "added", "invoice_id": inv.id, "from": _rel(config, src),
                "to": _rel(config, dst), "sha256": sha, "name": src.name,
                "ledger_written": ledger_ok}, by=by, invoice_id=inv.id)
    except Exception as exc:
        # the record refused or failed: put the file back, and if that fails say where it is
        try:
            _move(config, dst, src, sha, _action("rollback", token), "rollback of a failed add")
        except InboxError as back:
            raise InboxError(
                "The invoice could not be saved, and the PDF could not be put back in the "
                f'inbox: it is now at "{_rel(config, dst)}". {back}', "failed") from exc
        raise
    label = f"{r.vendor_name} Inv. {r.invoice_number}"
    return {"token": token, "invoice_id": inv.id, "label": label, "file_name": name,
            "warnings": warnings, "message": f"{label} added",
            "notice": None if ledger_ok else _LEDGER_NOTE}


def _move_record(store: Store, token: str) -> dict[str, Any]:
    recs = store.records(AREA, "move", key=token) if re.fullmatch(r"[0-9a-f]{16}", token) else []
    if not recs:
        raise InboxError("There is nothing to undo for that.", "not_found")
    return recs[-1].data


def undo_add(config: Config, store: Store, token: str) -> dict[str, Any]:
    """Move the file back to where it came from and void the invoice (status Void, with a note).
    Refused, with nothing changed, if the file is not where AP put it, is not the same file
    (its content changed), its old name is taken again, or the invoice has moved on from Pending.
    The record is changed first and put back if the move then fails, so file and record never
    disagree; every failure says where the file is."""
    data = _move_record(store, token)
    if data.get("state") != "added":
        raise InboxError("That was already undone.", "already")
    inv_id = int(data["invoice_id"])
    try:
        inv = store.get_invoice(inv_id)
    except NotFoundError:
        raise InboxError("That invoice is not in the record any more.", "not_found") from None
    if inv.status != Status.PENDING:
        raise InboxError(f"This invoice is now {inv.status.value}, so it can't be undone here. "
                         "Use Void on the invoice page.", "moved_on")
    root = config.sandbox_root
    try:
        src = config.guard(root / data["to"])
        dst = config.guard(root / data["from"])
    except OutsideSandboxError:
        raise InboxError("That path is outside the AP folders, so AP will not move it.") from None
    if not src.is_file() or src.is_symlink():
        raise InboxError("The PDF is no longer where AP put it (it may have been moved or "
                         "renamed). Nothing was changed; move it back by hand if you want it in "
                         "the inbox.", "gone")
    _safe_folder(config, src.parent)
    _safe_folder(config, dst.parent)
    try:
        same = _sha(src) == data["sha256"]
    except OSError:
        raise InboxError(f'"{src.name}" is locked or still syncing from OneDrive. Nothing was '
                         "changed; try again in a moment.", "busy") from None
    if not same:
        raise InboxError(f'The PDF at "{_rel(config, src)}" is not the file AP put there (its '
                         "content has changed), so AP will not move it. Nothing was changed.",
                         "changed")
    if dst.exists():
        raise _clash(dst)
    by = _stamp(config)
    with store.transaction():
        store.set_status(inv_id, Status.VOID, by=by,
                         note="Add undone in the Inbox; the PDF was moved back to the inbox.")
        store.add_record(AREA, "move", token, {**data, "state": "undone"}, by=by,
                         invoice_id=inv_id)
    try:
        ledger_ok = _move(config, src, dst, data["sha256"],
                          _action("undo", token + "-" + uuid.uuid4().hex[:6]), "undo add")
    except InboxError as exc:
        try:
            with store.transaction():
                store.set_status(inv_id, Status.PENDING, by=by,
                                 note="Undo did not move the PDF; the invoice is Pending again.")
                store.add_record(AREA, "move", token, data, by=by, invoice_id=inv_id)
        except Exception:
            raise InboxError(
                f"{exc} The invoice is marked Void but the PDF may still be at "
                f'"{_rel(config, src)}" (or "{_rel(config, dst)}"). Tell Arko.',
                "failed") from None
        raise InboxError(f'{exc} The invoice is Pending again; the PDF is at or near '
                         f'"{_rel(config, src)}".', exc.code) from None
    return {"invoice_id": inv_id, "file_id": file_id(_code_of(config, dst, None), dst.name),
            "message": "Undone. The PDF is back in the inbox and the invoice is void.",
            "notice": None if ledger_ok else _LEDGER_NOTE}


def _code_of(config: Config, path: Path, companies: CompanyRules | None) -> str:
    for box in _inbox_dirs(config, companies):
        if _inside(path, box.path):
            return box.key
    raise InboxError("That path is not in an inbox folder.")


# -- Not an Invoice ---------------------------------------------------------------------------

def not_invoice(config: Config, store: Store, file_value: str, reason: str,
                companies: CompanyRules | None = None) -> dict[str, Any]:
    """Move the file to ``AP Inbox/Not Invoices`` (made if missing), with the reason kept in the
    record. A name already used there gets ``(2)``, ``(3)``… so nothing is overwritten."""
    word = reason.strip()
    known = any(word == r or word.startswith(r + " ") for r in NOT_INVOICE_REASONS)
    if not known or len(word) > 200:
        raise InboxError("Choose Statement, Remittance, Reminder, Not AP or Duplicate.",
                         "invalid_input")
    code, _ = parse_file_id(file_value, companies, _keys(config, companies))
    src = resolve_file(config, file_value, companies)
    sha = hashlib.sha256(read_file(src)).hexdigest()
    folder = _layout(config, companies).not_invoices_dir(inbox_folder(config, code, companies))
    dst = folder / src.name
    n = 2
    while dst.exists():
        dst = folder / f"{src.stem} ({n}){src.suffix}"
        n += 1
    token = _new_token()
    ledger_ok = _move(config, src, dst, sha, _action("notinv", token), "not an invoice: " + word)
    by = _stamp(config)
    try:
        store.add_record(AREA, "move", token, {
            "state": "not_invoice", "reason": word, "from": _rel(config, src),
            "to": _rel(config, dst), "sha256": sha, "name": src.name, "ledger_written": ledger_ok},
            by=by)
    except Exception:
        log.exception("could not record a Not an Invoice move")
        return {"token": None, "undo_available": False,
                "message": f'{src.name} was moved to Not Invoices ({word}), but AP could not '
                           f'save that, so Undo is not available. It is at "{_rel(config, dst)}".',
                "notice": None if ledger_ok else _LEDGER_NOTE}
    return {"token": token, "undo_available": True,
            "message": f"{src.name} moved to Not Invoices ({word})",
            "notice": None if ledger_ok else _LEDGER_NOTE}


def undo_not_invoice(config: Config, store: Store, token: str) -> dict[str, Any]:
    data = _move_record(store, token)
    if data.get("state") != "not_invoice":
        raise InboxError("That was already undone.", "already")
    root = config.sandbox_root
    try:
        src = config.guard(root / data["to"])
        dst = config.guard(root / data["from"])
    except OutsideSandboxError:
        raise InboxError("That path is outside the AP folders, so AP will not move it.") from None
    if not src.is_file():
        raise InboxError("The PDF is no longer in Not Invoices (it may have been moved or "
                         "renamed). Nothing was changed.", "gone")
    _safe_folder(config, src.parent)
    _safe_folder(config, dst.parent)
    ledger_ok = _move(config, src, dst, data["sha256"],
                      _action("undo", token + "-" + uuid.uuid4().hex[:6]), "undo not an invoice")
    try:
        store.add_record(AREA, "move", token, {**data, "state": "undone"}, by=_stamp(config))
    except Exception:
        log.exception("could not record an undone Not an Invoice move")
    return {"file_id": file_id(_code_of(config, dst, None), dst.name),
            "message": "Undone. The PDF is back in the inbox.",
            "notice": None if ledger_ok else _LEDGER_NOTE}


# -- recovery: moves the ledger knows of that the record does not ----------------------------------

def needs_a_look(config: Config, store: Store | None) -> list[dict[str, Any]]:
    """Files an Add Invoice or Not an Invoice moved of which the record has no trace (a stop
    between the move and the record, or a record that could not be written). Nothing is fixed
    here: each item says which file, where it is and what to do. Never raises."""
    if store is None:
        return []
    try:
        root = config.sandbox_root
        log_path = config.agent_state_dir / "ledger.jsonl"
        if not log_path.is_file():
            return []
        ledger = Ledger(LocalFileStore(config.agent_state_dir))
        found: list[dict[str, Any]] = []
        actions = ledger.actions(_MOVE_KIND) + ledger.actions(_CREATE_KIND)
        for action in actions:
            kind, _, token = action.action_id.removeprefix("inbox-").partition("-")
            if kind not in ("add", "notinv", "emailadd", "emaildone") \
                    or store.records(AREA, "move", key=token):
                continue
            to = config.guard(root / str(action.params.get("to", "")))
            origin = config.guard(root / str(action.params.get("from", "")).partition("#")[0])
            if not to.is_file():
                continue  # it is not there (never moved, or put back): nothing to look at
            what = {
                "add": "It is filed, but AP has no invoice for it. Move it back into the inbox "
                       "folder yourself and add it again.",
                "emailadd": "AP wrote this PDF from an email attachment, but has no invoice for "
                            "it. The email is still in the inbox: move this PDF out of the "
                            "filing folder yourself, then add it again from the email.",
                "emaildone": "The email was moved to Done, but AP did not save that. It can "
                             "stay there, or move it back by hand.",
                "notinv": "It was moved out of the inbox, but AP did not save why. It can stay "
                          "there, or move it back by hand."}[kind]
            found.append({"name": origin.name, "where": to.relative_to(root).as_posix(),
                          "action": kind, "what": what})
        for action in ledger.actions(_IMPORT_KIND):
            to = config.guard(root / str(action.params.get("to", "")))
            partial = to.with_name(to.name + ".partial")
            half = partial.is_file()
            if action.phase == "done" or (action.phase == "failed" and not half):
                continue  # finished, or it failed before anything was written
            if not half and to.is_file():
                continue  # the file is in place (only the log's last line is missing)
            where = (partial if half else to).relative_to(root).as_posix()
            found.append({
                "name": to.name, "where": where, "action": "import",
                "what": ("AP was adding this file to the Inbox when it stopped, and a "
                         "half-written copy ending in .partial is left. AP ignores it. Look at "
                         "it, then remove it yourself and add the file again." if half else
                         "AP started adding this file to the Inbox but it is not there. Add "
                         "the file again.")})
        return found
    except Exception:
        log.exception("could not look for moves the record has no trace of")
        return []


# -- putting files in by hand (Add Files…, or a drop on the Inbox) -----------------------------

IMPORT_SUFFIXES = (".pdf", ".msg", ".eml")
IMPORT_MAX_BYTES = 25 * 1024 * 1024
IMPORT_NAME_MAX = 100  # characters of the name before its extension
_IMPORT_KIND = "inbox_import"
_BIDI = "‪‫‬‭‮⁦⁧⁨⁩‎‏؜"
_NAME_BAD = re.compile(r'[\x00-\x1f\x7f:<>"|?*' + _BIDI + "]")
_RESERVED = re.compile(r"^(?:con|prn|aux|nul|conin\$|conout\$|com[0-9¹²³]|lpt[0-9¹²³])$",
                       re.IGNORECASE)


def import_name(name: str) -> str:
    """A safe file name for a file a person gives AP: no folder parts, no control, bidi or
    reserved characters, no Windows reserved name, no trailing dot or space, at most
    ``IMPORT_NAME_MAX`` characters before its extension, and only a ``.pdf``, ``.msg`` or
    ``.eml`` extension (any case; the extension is written in lower case). ``InboxError`` for
    anything else."""
    only = InboxError("AP takes PDF, MSG and EML files here. Other kinds are not added.",
                      "bad_type")
    base = re.split(r"[\\/]", name or "")[-1]
    base = " ".join(_NAME_BAD.sub(" ", base).split())
    stem, dot, ext = base.rpartition(".")
    if not dot or f".{ext.casefold()}" not in IMPORT_SUFFIXES:
        raise only
    stem = stem.strip(" .")[:IMPORT_NAME_MAX].strip(" .")
    if not stem:
        stem = "Imported file"
    if _RESERVED.match(stem.split(".")[0].strip()):
        stem += "_"
    return f"{stem}.{ext.casefold()}"


def _import_free(folder: Path, name: str) -> str:
    """``name``, or ``name (2)``, ``name (3)``… the first that is free (also as a ``.partial``
    and ignoring case), so nothing is ever replaced."""
    try:
        taken = {e.name.casefold() for e in os.scandir(folder)}
    except OSError:
        taken = set()
    stem, _, ext = name.rpartition(".")
    for n in range(1, 100):
        cand = name if n == 1 else f"{stem} ({n}).{ext}"
        if cand.casefold() not in taken and f"{cand}.partial".casefold() not in taken:
            return cand
    raise InboxError("There are already many files with that name in the Inbox. Rename the "
                     "file and try again.", "name_taken")


def _import_same(folder: Path, data: bytes, sha: str) -> str | None:
    """The name of a file already in the Inbox folder with exactly these bytes, if any."""
    try:
        for e in os.scandir(folder):
            if (Path(e.name).suffix.casefold() in IMPORT_SUFFIXES and e.is_file()
                    and not e.is_symlink() and e.stat().st_size == len(data)
                    and _sha(Path(e.path)) == sha):
                return e.name
    except OSError:
        return None
    return None


def import_file(config: Config, name: str, data: bytes, key: str | None = None,
                companies: CompanyRules | None = None) -> dict[str, Any]:
    """Copy a file a person gave AP (``name``, its bytes) into an Inbox folder as a NEW file.

    Only ``.pdf``, ``.msg`` and ``.eml``, at most ``IMPORT_MAX_BYTES``. The name is made safe
    (``import_name``); on a clash it gets `` (2)`` and so on. The Inbox folder must exist and be
    inside the configured root with no link on the way. The bytes are written to
    ``<name>.partial`` (created exclusively), then renamed to the final name without
    overwriting, through the ledger (before and after). Nothing is ever replaced or deleted.
    ``key`` is the inbox (company code) when there are several; ``InboxError`` otherwise.
    """
    safe = import_name(name)
    if not data:
        raise InboxError("That file is empty, so it was not added.", "empty")
    if len(data) > IMPORT_MAX_BYTES:
        raise InboxError(f"That file is over {IMPORT_MAX_BYTES // 1048576} MB, so it was not "
                         "added.", "too_big")
    dirs = _inbox_dirs(config, companies)
    if key is None:
        if len(dirs) != 1:
            raise InboxError("Pick which company's Inbox the file is for, then add it again.",
                             "invalid_input")
        box = dirs[0]
    else:
        box = next((d for d in dirs if d.key == key), None)
        if box is None:
            raise InboxError("There is no such Inbox folder.", "not_found")
    folder = config.guard(box.path)
    _safe_folder(config, folder)
    if not folder.is_dir():
        raise InboxError("The Inbox folder is not there, and AP does not make it here.",
                         "not_found")
    final = _import_free(folder, safe)
    dst, partial = folder / final, folder / f"{final}.partial"
    if len(str(partial)) > MAX_PATH:
        raise InboxError("The file's path would be too long for Windows. Nothing was added; "
                         "shorten the name.", "name_too_long")
    sha = hashlib.sha256(data).hexdigest()
    same = _import_same(folder, data, sha)
    if same:
        raise InboxError(f'That file is already in the Inbox as "{same}", so it was not added '
                         "again.", "duplicate")
    token = _new_token()
    ledger_ok = True
    try:
        ledger = Ledger(LocalFileStore(config.agent_state_dir))
    except (LedgerUnavailableError, LedgerCorruptError, FileBusyError, OSError) as exc:
        raise InboxError("AP's file log could not be opened, so nothing was added. "
                         f"Try again in a moment. ({type(exc).__name__})", "busy") from None

    def check() -> State:
        try:
            if not dst.exists():
                return ABSENT
            return PRESENT if _sha(dst) == sha else UNCLEAR
        except OSError:
            return UNCLEAR

    def do() -> dict[str, Any]:
        with partial.open("xb") as fh:  # exclusive: never opens an existing file
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        move_no_overwrite(partial, dst)  # refuses an existing name
        return {"to": _rel(config, dst)}

    params = {"from": "(given by the person)",
              "to": dst.relative_to(config.sandbox_root).as_posix(),
              "sha256": sha, "why": "file added to the Inbox by hand"}
    try:
        ledger.run(_action("import", token), _IMPORT_KIND, params, do, check)
    except Exception as exc:
        state = check()
        if state == PRESENT:
            ledger_ok = False  # in place and intact; only the ledger's last line is missing
        elif state == ABSENT:
            if isinstance(exc, FileExistsError):
                raise InboxError(f'A file named "{final}" appeared just now. Nothing was '
                                 "overwritten; add it again.", "name_taken") from None
            if isinstance(exc, PermissionError):
                raise InboxError("The Inbox folder is locked or still syncing from OneDrive. "
                                 "Nothing was added; try again in a moment.", "busy") from None
            left = (" A half-written file ending in .partial is in the Inbox folder; AP "
                    "ignores it and never deletes it." if partial.exists() else "")
            raise InboxError(f"The file could not be written ({type(exc).__name__}). Nothing "
                             f"was added.{left}", "failed") from None
        else:
            raise InboxError(f'A file is at "{_rel(config, dst)}" but it is not what AP wrote. '
                             "AP did not touch it. Look at it yourself.", "unclear") from None
    return {"name": final, "id": file_id(box.key, final), "size": len(data), "token": token,
            "renamed": final != Path(name.replace("\\", "/")).name,
            "message": f"{final} added to the Inbox",
            "notice": None if ledger_ok else _LEDGER_NOTE}
