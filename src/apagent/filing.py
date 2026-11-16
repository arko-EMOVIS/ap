"""Name and file: put a copy of each new invoice PDF in Not Recorded (plan §4.1 #5).

Two steps, kept apart so the first can be tested without any disk:

``plan_filing`` is pure. For every checked invoice it builds the house file name
and decides, from the names of the files the team already has, whether a copy
should be made at all. The sandbox AP folders are a copy of the live ones, so
most invoices are already there: usually under exactly the house name (with
other bytes), sometimes in another of the three folders, sometimes under the
team's own spelling of the vendor. A second copy is never made beside those,
and they are never touched.

``file_invoices`` carries the plan out: it creates the copy with
``write_new`` (never overwrites) through the ledger (intent, write, check,
done), so a run that dies halfway is finished or reported by the next one.
The only thing it ever creates is one new PDF per filed invoice, in a folder
that is already there. Nothing is read from or listed in the inbox.

Hard rules: CLAUDE.md 1 and 2. No file is deleted, moved, renamed or
overwritten; no folder is created.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict

from apagent.check import CheckedInvoice
from apagent.invoice_number import normalise
from apagent.io.files import FileBusyError, FileStore
from apagent.keep import document_path
from apagent.ledger import (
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
from apagent.naming import MissingInformationError, UnsafeNameError, pdf_file_name
from apagent.rules import CompanyRules, NamingRules

MAX_NAME = 200  # a longer name is not a file name a person can work with
FOLDER_KEYS = ("not_recorded", "awaiting_payment", "vendor_files")
MAX_SHOWN = 3  # existing files named in one detail text

FolderKey = Literal["not_recorded", "awaiting_payment", "vendor_files"]
Decision = Literal[
    "not_new", "not_named", "same_name_elsewhere", "probably_there", "clash_in_run", "file"
]
Outcome = Literal[
    "would_file",
    "filed",
    "already_filed",
    "filed_earlier",
    "name_taken",
    "busy",
    "blocked",
    "not_new",
    "not_named",
    "same_name_elsewhere",
    "probably_there",
    "clash_in_run",
    "not_attempted",
]


# --- the models ----------------------------------------------------------------------


class ExistingFile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    company: str  # four-digit code
    folder: FolderKey
    path: str  # relative to the AP store's root, "/" separators
    name: str  # the file name


class ParsedName(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    vendor: str
    number: str
    day: date
    amount: Decimal  # signed: "(69.87)" is negative


class Planned(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    sha256: str
    checked_status: str
    company: str | None
    vendor_name: str | None
    invoice_number: str | None
    name: str | None  # the house file name; None when none was built
    target: str | None  # relative to the AP store's root; None when no file is made
    decision: Decision
    detail: str  # plain words for an AP clerk
    # Existing files that led to the decision (paths relative to the AP store's root).
    found: tuple[str, ...] = ()
    # What a "hold" invoice is stopped for (the texts of its "stop" flags).
    stop_texts: tuple[str, ...] = ()

    @property
    def short_id(self) -> str:
        return self.sha256[:12]


class Filed(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    planned: Planned
    outcome: Outcome
    detail: str

    @property
    def sha256(self) -> str:
        return self.planned.sha256

    @property
    def name(self) -> str | None:
        return self.planned.name

    @property
    def target(self) -> str | None:
        return self.planned.target

    @property
    def found(self) -> tuple[str, ...]:
        return self.planned.found


class FilingReport(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    results: tuple[Filed, ...]
    # Set when the ledger could not be used and the run stopped early.
    stopped: str = ""

    def count(self, outcome: Outcome) -> int:
        return sum(1 for r in self.results if r.outcome == outcome)

    def counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for r in self.results:
            out[r.outcome] = out.get(r.outcome, 0) + 1
        return out


# --- what is already there -----------------------------------------------------------


def list_existing(ap_store: FileStore, companies: CompanyRules) -> tuple[ExistingFile, ...]:
    """Every PDF under each company's three AP folders. Names only; nothing is read."""
    found: list[ExistingFile] = []
    for company in companies.company:
        for key in FOLDER_KEYS:
            folder = f"{company.folder}/{companies.folders.ap}/{getattr(companies.folders, key)}"
            for path in ap_store.list_tree(folder):
                name = path.rsplit("/", 1)[-1]
                if name.lower().endswith(".pdf"):
                    found.append(
                        ExistingFile(company=company.code, folder=key, path=path, name=name)
                    )
    return tuple(found)


_DATE = re.compile(r"([0-9]{1,2})-([0-9]{1,2})-([0-9]{4})")
_PREFIX = re.compile(r"(?:[A-Za-z]{1,4}\$|\$|€|£)")
_NUMBER = re.compile(r"(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?")


def _strip_prefix(text: str) -> str:
    match = _PREFIX.match(text)
    return text[match.end() :] if match else text


def _amount(text: str) -> Decimal | None:
    text = _strip_prefix(text)
    negative = False
    if text.startswith("(") and text.endswith(")"):
        negative, text = True, _strip_prefix(text[1:-1])
    elif text.startswith("-"):
        negative, text = True, _strip_prefix(text[1:])
    if not _NUMBER.fullmatch(text):
        return None
    value = Decimal(text.replace(",", ""))
    return -value if negative else value


def parse_house_name(name: str) -> ParsedName | None:
    """Split ``<vendor> Inv. <number> <m-d-yyyy> <amount>.pdf``; None if it does not fit."""
    if not name.lower().endswith(".pdf"):
        return None
    stem = name[:-4]
    at = stem.rfind(" Inv. ")  # the last one: a vendor's own name may hold " Inv. "
    if at < 0:
        return None
    vendor, rest = stem[:at], stem[at + len(" Inv. ") :]
    parts = rest.rsplit(" ", 2)
    if len(parts) != 3:
        return None
    number, day_text, amount_text = parts
    if not vendor.strip() or not number.strip():
        return None
    match = _DATE.fullmatch(day_text)
    if match is None:
        return None
    try:
        day = date(int(match[3]), int(match[1]), int(match[2]))
    except ValueError:
        return None
    amount = _amount(amount_text)
    if amount is None:
        return None
    return ParsedName(vendor=vendor, number=number, day=day, amount=amount)


# --- the plan ------------------------------------------------------------------------


def _unsafe_reason(name: str) -> str | None:
    """Why ``name`` is not safe as one plain file name, or None."""
    if len(name) > MAX_NAME:
        return f"the name would be longer than {MAX_NAME} characters"
    if name != name.strip():
        return "the name would start or end with a space"
    if "/" in name or "\\" in name:
        return "the name would hold a slash"
    if name in (".", ".."):
        return "the name would be only dots"
    stem = name[:-4] if name.lower().endswith(".pdf") else name
    if stem.endswith((" ", ".")):
        return "the name would end with a space or a dot"
    return None


def _shown(paths: Sequence[str]) -> str:
    listed = "; ".join(paths[:MAX_SHOWN])
    more = len(paths) - MAX_SHOWN
    return listed + (f"; and {more} more" if more > 0 else "")


def _plan_one(
    item: CheckedInvoice,
    by_name: dict[str, list[ExistingFile]],
    parsed: list[tuple[ExistingFile, ParsedName | None]],
    taken: dict[str, str],
    companies: CompanyRules,
    naming: NamingRules,
) -> Planned:
    base = {
        "sha256": item.sha256,
        "checked_status": item.status,
        "company": item.company,
        "vendor_name": item.vendor_name,
        "invoice_number": item.invoice_number,
    }
    if item.status != "new":
        stop_texts: tuple[str, ...] = ()
        if item.status == "known":
            detail = f"already in the tracker (row {item.tracker_row})"
        elif item.status == "repeat":
            detail = "the same invoice as another PDF of this run"
        else:
            detail = "held for a person: company, vendor, number, date or amount is missing"
            stop_texts = tuple(f.text for f in item.flags if f.severity == "stop")
        return Planned(
            **base, name=None, target=None, decision="not_new", detail=detail, stop_texts=stop_texts
        )

    def not_named(why: str, name: str | None = None) -> Planned:
        return Planned(
            **base,
            name=name,
            target=None,
            decision="not_named",
            detail=f"no file name could be built: {why}",
        )

    company = None
    if item.company is not None:
        company = next((c for c in companies.company if c.code == item.company), None)
    if company is None:
        return not_named("the company is not one of the four")
    try:
        name = pdf_file_name(
            item.vendor_name,
            item.invoice_number,
            item.invoice_date,
            item.currency,
            item.amount,
            naming,
        )
    except MissingInformationError:
        return not_named("the vendor, invoice number, invoice date or amount is blank")
    except UnsafeNameError as exc:
        return not_named(f"the name holds a character that cannot be used ({exc})")
    reason = _unsafe_reason(name)
    if reason is not None:
        return not_named(reason)

    folder = f"{company.folder}/{companies.folders.ap}/{companies.folders.not_recorded}"
    target = f"{folder}/{name}"
    named = {**base, "name": name, "target": target}

    first = taken.get(target.casefold())
    if first is not None and first != item.sha256:
        return Planned(
            **named,
            decision="clash_in_run",
            detail="another invoice of this run already has this file name",
        )

    same = by_name.get(name.casefold(), [])
    at_target = [e for e in same if e.path.casefold() == target.casefold()]
    elsewhere = [e for e in same if e.path.casefold() != target.casefold()]
    if at_target:
        taken[target.casefold()] = item.sha256
        return Planned(
            **named,
            decision="file",
            detail="a file of this name is already in the folder; its content decides",
            found=tuple(e.path for e in at_target),
        )
    if elsewhere:
        paths = tuple(e.path for e in elsewhere)
        return Planned(
            **named,
            decision="same_name_elsewhere",
            detail=f"a file of this name is already saved elsewhere: {_shown(paths)}",
            found=paths,
        )
    wanted = normalise(item.invoice_number)
    if wanted:
        similar = tuple(
            e.path
            for e, p in parsed
            if p is not None
            and normalise(p.number) == wanted
            and (p.day == item.invoice_date or p.amount == item.amount)
        )
        if similar:
            return Planned(
                **named,
                decision="probably_there",
                detail=(
                    "an existing file has the same invoice number and the same date or "
                    f"amount (another spelling?): {_shown(similar)}"
                ),
                found=similar,
            )
    taken[target.casefold()] = item.sha256
    return Planned(**named, decision="file", detail=f"to be copied to {target}")


def plan_filing(
    items: Sequence[CheckedInvoice],
    existing: Sequence[ExistingFile],
    companies: CompanyRules,
    naming: NamingRules,
) -> tuple[Planned, ...]:
    """One ``Planned`` per invoice, in the given order. Pure: no disk, no clock."""
    by_name: dict[str, list[ExistingFile]] = {}
    for e in existing:
        by_name.setdefault(e.name.casefold(), []).append(e)
    parsed = [(e, parse_house_name(e.name)) for e in existing]
    taken: dict[str, str] = {}  # casefolded target -> sha256 of the invoice that will make it
    return tuple(_plan_one(i, by_name, parsed, taken, companies, naming) for i in items)


# --- carrying it out -----------------------------------------------------------------


def _probe(store: FileStore, target: str, sha256: str) -> tuple[State, bool]:
    """What is at ``target``: ABSENT; PRESENT (this very PDF); UNCLEAR (anything else,
    or locked). The flag is True when it is unclear only because it is locked."""
    if not store.exists(target):
        return ABSENT, False
    try:
        data = store.read_bytes(target)
    except FileBusyError:
        return UNCLEAR, True
    except FileNotFoundError:
        return ABSENT, False
    return (PRESENT if hashlib.sha256(data).hexdigest() == sha256 else UNCLEAR), False


def _safe_state(store: FileStore, target: str, sha256: str) -> State | None:
    try:
        return _probe(store, target, sha256)[0]
    except Exception:
        return None


def _short(sha256: str) -> str:
    return sha256[:12]


def _file_one(
    p: Planned,
    agent_store: FileStore,
    ap_store: FileStore,
    ledger: Ledger,
    companies: CompanyRules,
    write: bool,
) -> Filed:
    def done(outcome: Outcome, detail: str) -> Filed:
        return Filed(planned=p, outcome=outcome, detail=detail)

    target = p.target
    action_id = f"file-{p.sha256}"
    if p.checked_status == "new" and target is not None:
        known = ledger.action(action_id)
        if known is not None:
            old = known.params.get("path")
            if old != target:
                return done(
                    "blocked",
                    f"the ledger has this PDF as {old}; the name would now be {target}; "
                    "a person decides",
                )
            if known.phase == "done":
                gone = "" if ap_store.exists(target) else "; it is no longer in that folder"
                return done("filed_earlier", f"filed by an earlier run{gone}")

    if p.decision != "file" or target is None:
        return done(p.decision, p.detail)  # type: ignore[arg-type]  # same names as outcomes

    folder = target.rpartition("/")[0]
    if not ap_store.exists(folder):
        return done("blocked", f"the folder {folder} is not there; no folder is ever created")

    doc = document_path(p.sha256)
    if not agent_store.exists(doc):
        return done("blocked", f"the stored PDF {doc} is not in the program's folder")
    try:
        data = agent_store.read_bytes(doc)
    except FileBusyError:
        return done("busy", f"the stored PDF {doc} is locked; try again later")
    if not data or hashlib.sha256(data).hexdigest() != p.sha256:
        return done("blocked", f"the stored PDF {doc} is damaged or not synced")

    state, locked = _probe(ap_store, target, p.sha256)
    if locked:
        return done("busy", f"{target} is locked; try again later")
    if not write:
        if state == ABSENT:
            return done("would_file", f"would be copied to {target}")
        if state == PRESENT:
            return done("already_filed", "this very PDF is already there")
        return done("name_taken", "a file of that name is already there with other content")

    last_locked = [False]

    def check() -> State:
        result, last_locked[0] = _probe(ap_store, target, p.sha256)
        return result

    def do() -> dict[str, object]:
        ap_store.write_new(target, data)
        return {"path": target, "size": len(data)}

    try:
        outcome = ledger.run(
            action_id,
            "file_invoice",
            {"sha256": p.sha256, "path": target},
            do,  # type: ignore[arg-type]
            check,
        )
    except ActionBlockedError:
        if last_locked[0]:
            return done("busy", f"{target} is locked; try again later")
        return done(
            "name_taken",
            "a file of that name is already there with other content; not touched",
        )
    except ActionNotVerifiedError:
        return done("blocked", "written but did not check out afterwards")
    except FileExistsError:
        return done("name_taken", "a file of that name appeared while it was being written")
    except LedgerConflictError as exc:
        return done("blocked", f"the ledger refused this action: {exc}")
    except (LedgerUnavailableError, LedgerCorruptError):
        raise
    except (FileBusyError, OSError) as exc:
        # The ledger or the folder failed. Say what is true on disk now.
        after = _safe_state(ap_store, target, p.sha256)
        if after == PRESENT:
            return done(
                "blocked",
                "the copy is in the folder but the ledger could not write it down "
                f"({type(exc).__name__}); the next run will confirm it",
            )
        if isinstance(exc, FileBusyError):
            return done("busy", f"{target} or the ledger is locked; try again later")
        extra = "" if after is ABSENT else "; a file is now there (maybe half written), not touched"
        return done("blocked", f"could not be written ({type(exc).__name__}: {exc}){extra}")
    if outcome.status == "done":
        return done("filed", f"copied to {target}")
    if outcome.status == "recovered":
        return done("already_filed", "this very PDF was already there; recorded as filed")
    return done("filed_earlier", "filed by an earlier run")


def file_invoices(
    plan: Sequence[Planned],
    agent_store: FileStore,
    ap_store: FileStore,
    ledger: Ledger,
    companies: CompanyRules,
    *,
    write: bool,
) -> FilingReport:
    """Carry out the plan. With ``write=False`` nothing is written anywhere, not even
    to the ledger (the caller must also not open a ledger that needs healing)."""
    results: list[Filed] = []
    stopped = ""
    for index, p in enumerate(plan):
        try:
            results.append(_file_one(p, agent_store, ap_store, ledger, companies, write))
        except (LedgerUnavailableError, LedgerCorruptError) as exc:
            stopped = f"{type(exc).__name__}: {exc} (at {_short(p.sha256)})"
            for rest in plan[index:]:
                results.append(
                    Filed(
                        planned=rest,
                        outcome="not_attempted",
                        detail="the run stopped before this one",
                    )
                )
            break
        except Exception as exc:  # one odd invoice must not stop the others
            results.append(
                Filed(
                    planned=p,
                    outcome="blocked",
                    detail=f"unexpected error ({type(exc).__name__}); nothing was done for it",
                )
            )
    return FilingReport(results=tuple(results), stopped=stopped)


# --- the text for the clerk ----------------------------------------------------------

_MEANING: tuple[tuple[str, str], ...] = (
    ("would_file", "would be copied into Not Recorded (a trial run: nothing was written)"),
    ("filed", "copied into Not Recorded"),
    ("already_filed", "already in Not Recorded under this name, with the same content"),
    ("filed_earlier", "copied by an earlier run (it may have been moved on since)"),
    ("name_taken", "a different file of that name is already in Not Recorded; left alone"),
    ("same_name_elsewhere", "a file of that name is already saved in another folder; not copied"),
    ("probably_there", "a file for the same invoice number is already saved; not copied"),
    ("not_named", "no safe file name could be built; not copied"),
    ("clash_in_run", "another invoice of this run has the same file name; not copied"),
    ("blocked", "could not be copied; a person needs to look"),
    ("busy", "a file was locked just now; try again later"),
    ("not_attempted", "the run stopped before this one"),
)


def report_lines(report: FilingReport, show_list: bool) -> list[str]:
    """The text the command prints, in plain words."""
    results = report.results
    lines: list[str] = []
    if report.stopped:
        lines.append(f"THE RUN STOPPED EARLY: {report.stopped}")
        lines.append("Nothing after that point was done; run it again once that is cleared up.")
    lines.append(f"Invoices looked at: {len(results)}")

    def of(outcome: str) -> list[Filed]:
        return [r for r in results if r.outcome == outcome]

    def not_new(status: str) -> list[Filed]:
        return [r for r in of("not_new") if r.planned.checked_status == status]

    for outcome, meaning in _MEANING:
        if (n := len(of(outcome))) :
            lines.append(f"  {n:>4}  {meaning}")
    for status, meaning in (
        ("known", "already in the tracker; no file made"),
        ("repeat", "the same invoice as another PDF of this run; no file made"),
        ("hold", "held for a person (see the list below); no file made"),
    ):
        if (n := len(not_new(status))) :
            lines.append(f"  {n:>4}  {meaning}")

    def section(title: str, rows: list[str]) -> None:
        if rows:
            lines.append("")
            lines.append(title)
            lines.extend(f"  {row}" for row in rows)

    def where(r: Filed) -> str:
        return f"{r.planned.company}  {r.name}"

    section("Copied (or would be copied):", [where(r) for r in of("filed") + of("would_file")])
    section(
        "A different file of the same name is already there (left alone):",
        [where(r) for r in of("name_taken")],
    )
    section(
        "The same file name is already saved elsewhere (our name -> where):",
        [f"{r.name} -> {_shown(r.found)}" for r in of("same_name_elsewhere")],
    )
    section(
        "Probably already saved under another spelling (our name -> where):",
        [f"{r.name} -> {_shown(r.found)}" for r in of("probably_there")],
    )
    section(
        "No file name could be built:",
        [
            f"{r.planned.short_id}  {r.planned.vendor_name or '(no vendor)'}  "
            f"{r.planned.invoice_number or '(no number)'}: {r.detail}"
            for r in of("not_named")
        ],
    )
    section(
        "Could not be copied (a person needs to look):",
        [f"{r.name or r.planned.short_id}: {r.detail}" for r in of("blocked")],
    )
    section(
        "Locked just now (try again later):",
        [f"{r.name or r.planned.short_id}: {r.detail}" for r in of("busy")],
    )
    section(
        "Two invoices with the same file name in this run (only the first is copied):",
        [where(r) for r in of("clash_in_run")],
    )
    section(
        "Held for a person:",
        [
            f"{r.planned.short_id}  {r.planned.vendor_name or '(no vendor)'}  "
            f"{r.planned.invoice_number or '(no number)'}: "
            + (" | ".join(r.planned.stop_texts) or r.detail)
            for r in not_new("hold")
        ],
    )
    if show_list:
        section(
            "Already in the tracker:",
            [
                f"{r.planned.short_id}  {r.planned.vendor_name}  {r.planned.invoice_number}: "
                f"{r.detail}"
                for r in not_new("known")
            ],
        )
        section(
            "The same invoice as another PDF of this run:",
            [
                f"{r.planned.short_id}  {r.planned.vendor_name}  {r.planned.invoice_number}"
                for r in not_new("repeat")
            ],
        )
        section(
            "Filed earlier or already there:",
            [where(r) for r in of("filed_earlier") + of("already_filed")],
        )
    return lines
