"""What SAP Data, Match and the Overview need (AP_Design.md §5.1, §5.9, §6.3; AP_Plan.md §5).

Plain functions over a ``Config`` and a ``Store``. The export files are only read, never
changed. The arithmetic is the M2 engine's (``ap.match_rules``), reached through ``ap.flags``.

**What is kept, and where.** A load writes one ``sapdata/load`` record (key ``exports``): each
file's kind, name, size, sha256 and date, what was read, and what changed (who became Ready,
who went back to Pending, flags raised and cleared). That is all the Overview needs, so it works
after a restart without reading a file. The Match page needs the PO lines, receipts and
requisitions themselves; those are read again on demand from the very files of the last load,
checked by their sha256 (a file that has changed or gone is said in words, never used), and kept
in memory for the next call. So the database stays small (the real PO list has thousands of
rows a day), and what Match shows is exactly what the flags were worked out from.
"""

from __future__ import annotations

import hashlib
import logging
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from ap.exports import (
    KIND_LABELS,
    ExportSet,
    MixedPoError,
    PoSummary,
    build_export_set,
    summarize_pos,
)
from ap.flags import (
    OPEN,
    FlagRun,
    InvoiceFlags,
    amount_text,
    exact_text,
    kept_flags,
    work_out,
)
from ap.io.export_files import find_export_files, find_vendor_items_files, load_vendor_items
from ap.io.files import FileBusyError
from ap.io.store import PROGRAM, Store
from ap.io.tables import Table, TableError, read_table
from ap.match_rules import MatchResult, PoMatch, gr_amount, parse_pr_po
from ap.posted import find_posted
from ap.record import (
    FLAG_LABELS,
    FlagCode,
    FlagFields,
    Invoice,
    InvoiceLine,
    LineFields,
    Status,
)
from ap.rules import (
    CompanyRules,
    ExportRules,
    MatchingRules,
    load_companies,
    load_export_rules,
    load_matching,
)
from ap.vendor_items import VendorItems

log = logging.getLogger(__name__)

AREA = "sapdata"
LOAD_KIND = "load"
LOAD_KEY = "exports"
KIND_ORDER = ("po_list", "material_documents", "requisitions", "minor_purchasing")
KIND_TITLES = {
    "po_list": "Purchase Order List",
    "material_documents": "Material Documents",
    "requisitions": "Requisition to Procurement",
    "minor_purchasing": "Minor Purchasing",
    "vendor_items": "Vendor Items",
    "vendor_list": "Vendor List",
}
BANDS = ("0–30", "31–60", "61–90", "90+")  # Decisions 42; the register's own words
REGISTER_OPEN = (Status.PENDING, Status.READY, Status.RECORDED)  # the register's "Open"
MAX_LIST = 40  # invoices listed in a load summary per kind of change
MAX_POS = 40  # PO blocks on the Match page


class SapDataProblem(Exception):
    """Something the person must hear in words; ``code`` is the bridge's error code."""

    def __init__(self, message: str, code: str = "refused") -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Rules:
    exports: ExportRules
    companies: CompanyRules
    matching: MatchingRules


def load_rules() -> Rules:
    return Rules(load_export_rules(), load_companies(), load_matching())


# ---------- small helpers ------------------------------------------------------------------

def _text(value: Decimal | None) -> str | None:
    return None if value is None else format(value, "f")


def label(inv: Invoice) -> str:
    return f"{inv.vendor_name or 'Unknown Vendor'} Inv. {inv.invoice_number or 'No Number'}"


def _brief(inv: Invoice) -> dict[str, Any]:
    return {"id": inv.id, "label": label(inv), "vendor_name": inv.vendor_name,
            "invoice_number": inv.invoice_number, "amount": _text(inv.amount),
            "currency": inv.currency, "company": inv.company}


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _age_word(days: int | None) -> str:
    if days is None:
        return "Missing"
    if days <= 0:
        return "Today"
    return "1 Day Old" if days == 1 else f"{days} Days Old"


def _plain_flags(flags: Iterable[FlagFields]) -> set[tuple[str, str | None, bool]]:
    return {(f.code.value, f.note, f.manual) for f in flags}


# ---------- the last load ------------------------------------------------------------------

def last_load(store: Store) -> dict[str, Any] | None:
    """The newest load record's data (with ``at`` and ``by``), or None."""
    found = store.records(AREA, LOAD_KIND, key=LOAD_KEY)
    if not found:
        return None
    rec = found[-1]
    return {**rec.data, "at": rec.at.isoformat(), "by": rec.by, "record_id": rec.id}


def loads(store: Store, limit: int = 10) -> list[dict[str, Any]]:
    """The last loads, newest first (date, by, counts), for the screen's history list."""
    out = []
    for rec in reversed(store.records(AREA, LOAD_KIND, key=LOAD_KEY, latest_only=False)):
        d = rec.data
        out.append({"at": rec.at.isoformat(), "by": rec.by, "as_of": d.get("as_of"),
                    "became_ready": len(d.get("became_ready", [])),
                    "back_to_pending": len(d.get("back_to_pending", [])),
                    "open": d.get("counts", {}).get("open")})
        if len(out) >= limit:
            break
    return out


# ---------- the folder ---------------------------------------------------------------------

def _folder_files(folder: Path, rules: ExportRules) -> dict[str, Path]:
    try:
        return find_export_files(folder, rules)
    except OSError:
        log.exception("could not list %s", folder)
        return {}


def scan(folder: Path, store: Store | None, today: date, rules: ExportRules) -> dict[str, Any]:
    """The files in ``SAP Exports``: one row per kind, with its date and whether it is the file
    the last load read. Reads no file's content (cheap enough to call on every visit)."""
    last = last_load(store) if store is not None else None
    loaded = {(f["kind"], f["name"], f.get("size"), f.get("mtime_ns")): f
              for f in (last or {}).get("files", [])}
    rows: list[dict[str, Any]] = []
    found = _folder_files(folder, rules)

    def row(kind: str, path: Path | None, required: bool) -> dict[str, Any]:
        r: dict[str, Any] = {"kind": kind, "title": KIND_TITLES[kind], "required": required,
                             "name": None, "size": None, "modified": None, "date": None,
                             "age_days": None, "age_word": "Missing", "loaded": False,
                             "rows": None, "state": "Missing"}
        if path is None:
            if not required:
                r["state"] = "Not There"
            return r
        try:
            st = path.stat()
        except OSError:
            r.update(name=path.name, state="Cannot Read")
            return r
        when = datetime.fromtimestamp(st.st_mtime)
        age = (today - when.date()).days
        same = loaded.get((kind, path.name, st.st_size, st.st_mtime_ns))
        r.update(name=path.name, size=st.st_size, modified=when.isoformat(timespec="minutes"),
                 date=when.date().isoformat(), age_days=age, age_word=_age_word(age),
                 loaded=same is not None, rows=same.get("rows_read") if same else None,
                 state="Loaded" if same else "Not Loaded")
        return r

    for kind in KIND_ORDER:
        rows.append(row(kind, found.get(kind), True))
    items: list[Path] = []
    if rules.vendor_items is not None:
        try:
            items = find_vendor_items_files(folder, rules)
        except OSError:
            items = []
    for path in items or [None]:  # type: ignore[list-item]
        rows.append(row("vendor_items", path, False))
    vendor_list = row("vendor_list", None, False)
    vendor_list["state"] = "Not Used"
    rows.append(vendor_list)
    newest = [r for r in rows if r["required"]]
    complete = all(r["name"] for r in newest)
    all_today = complete and all(r["age_days"] == 0 for r in newest)
    return {
        "folder_present": folder.is_dir(),
        "files": rows,
        "complete": complete,
        "today": all_today,
        "can_load": complete and all_today,
        "why_not": None if complete and all_today else (
            "Some of the four SAP exports are missing from the SAP Exports folder."
            if not complete else
            "The exports in the SAP Exports folder are not today's. Export today's from SAP "
            "and save them there, then load them."),
    }


# ---------- reading the files ---------------------------------------------------------------

_CACHE: dict[tuple[Any, ...], ExportSet] = {}


def _read_set(paths: Mapping[str, Path], rules: Rules) -> ExportSet:
    tables: dict[str, Table] = {}
    problems: list[str] = []
    for kind, path in paths.items():
        try:
            tables[kind] = read_table(path, rules.exports.kinds[kind].sheet)
        except (FileBusyError, TableError, OSError) as exc:
            problems.append(f"{KIND_LABELS[kind]} file could not be read: {exc}")
    result = build_export_set(tables, rules.exports, rules.companies)
    return result.model_copy(update={"problems": result.problems + tuple(problems)})


def exports_of_last_load(folder: Path, store: Store, rules: Rules) -> tuple[ExportSet | None,
                                                                           str | None]:
    """The export set the last load read, from the same files (sha256 checked), or (None,
    a sentence)."""
    last = last_load(store)
    if not last or not last.get("files"):
        return None, "No SAP exports have been loaded yet. Load today's exports on SAP Data."
    paths: dict[str, Path] = {}
    key: list[Any] = [str(folder)]
    for f in last["files"]:
        if f["kind"] not in KIND_LABELS:
            continue
        name = str(f.get("name") or "")
        if not name or Path(name).name != name or "/" in name or "\\" in name or name in (
                ".", ".."):
            return None, "The last load names a file AP will not read. Load today's exports again."
        path = folder / name
        try:
            if not path.is_file() or path.stat().st_size != f["size"] or _sha256(path) != f[
                    "sha256"]:
                return None, (f"{f['name']} has changed or is no longer in SAP Exports since it "
                              f"was loaded. Load today's exports again.")
        except OSError:
            return None, f"{f['name']} cannot be read just now. Try again in a moment."
        paths[f["kind"]] = path
        key.append((f["kind"], f["sha256"]))
    cached = _CACHE.get(tuple(key))
    if cached is not None:
        return cached, None
    result = _read_set(paths, rules)
    want = {f["kind"]: f["sha256"] for f in last["files"] if f["kind"] in KIND_LABELS}
    try:  # a file replaced between the check and the reading is caught here
        changed = [p.name for kind, p in paths.items() if _sha256(p) != want[kind]]
    except OSError:
        changed = ["an export file"]
    if changed:
        return None, (f"{changed[0]} changed while AP was reading it. Load today's exports "
                      f"again.")
    _CACHE.clear()  # one set at a time
    _CACHE[tuple(key)] = result
    return result, None


# ---------- applying a run to the record -----------------------------------------------------

def apply_run(store: Store, run: FlagRun, *, as_of: str | None) -> dict[str, Any]:
    """Make the record agree with ``run``: each open invoice's flags (kept ones kept) and its
    status, between Pending and Ready to Record only. Returns what changed. Call inside a
    transaction."""
    became_ready: list[dict[str, Any]] = []
    back: list[dict[str, Any]] = []
    raised: list[dict[str, Any]] = []
    cleared: list[dict[str, Any]] = []
    pr_to_po: list[dict[str, Any]] = []
    unchanged = 0
    when = f" (SAP exports of {as_of})" if as_of else ""
    for invoice_id, outcome in run.results.items():
        inv = store.get_invoice(invoice_id)
        if inv.status not in OPEN:  # changed since the run was worked out: never touched
            continue
        before = _plain_flags(inv.flags)
        after = _plain_flags(outcome.all_flags)
        changed = False
        if before != after:
            store.set_flags(inv.id, outcome.all_flags, by=PROGRAM,
                            note=f"Worked out from the SAP exports{when}")
            for code, note, _manual in sorted(after - before, key=str):
                raised.append({**_brief(inv), "flag": FLAG_LABELS[FlagCode(code)], "note": note})
            for code, note, _manual in sorted(before - after, key=str):
                cleared.append({**_brief(inv), "flag": FLAG_LABELS[FlagCode(code)], "note": note})
            changed = True
        if inv.status != outcome.status:
            if outcome.ready:
                store.set_status(inv.id, Status.READY, by=PROGRAM,
                                 note=f"GR in place by the calculation{when}")
                became_ready.append(_brief(inv))
            else:
                why = next((f.note for f in outcome.all_flags if f.note), "") or ""
                store.set_status(inv.id, Status.PENDING, by=PROGRAM,
                                 note=f"Back to Pending{when}: {why}".rstrip(": "))
                back.append({**_brief(inv), "reason": why})
            changed = True
        if outcome.result is not None:
            pr_to_po += [{**_brief(inv), "pr": pr, "po": po}
                         for pr, po in outcome.result.pr_to_po]
        unchanged += not changed
    return {
        "became_ready": became_ready[:MAX_LIST], "back_to_pending": back[:MAX_LIST],
        "raised": raised[:MAX_LIST], "cleared": cleared[:MAX_LIST], "pr_to_po": pr_to_po[:MAX_LIST],
        "totals": {"became_ready": len(became_ready), "back_to_pending": len(back),
                   "raised": len(raised), "cleared": len(cleared), "unchanged": unchanged},
    }


def write_receptors(store: Store, exports: ExportSet, by: str) -> int:
    """Each PO's receptor (the person who posts its goods receipt, the PO list's "Receptor"),
    for Reminders: ``reminders/receptor/<PO>`` with ``{"po", "receptor"}``, written only when it
    is new or has changed. A PO whose lines name different receptors gets them joined with
    " / ". Returns how many were written."""
    names: dict[str, list[str]] = {}
    for ln in exports.po_lines:
        if ln.receptor.strip():
            names.setdefault(ln.po, [])
            if ln.receptor.strip() not in names[ln.po]:
                names[ln.po].append(ln.receptor.strip())
    known = {r.key: r.data.get("receptor") for r in store.records("reminders", "receptor")}
    written = 0
    for po, people in sorted(names.items()):
        value = " / ".join(people)
        if known.get(po) != value:
            store.add_record("reminders", "receptor", po, {"po": po, "receptor": value}, by=by,
                             note="From the PO list (Load Today's Exports)")
            written += 1
    return written


def _counts(store: Store) -> dict[str, int]:
    by = store.count_by_status()
    return {"open": by.get(Status.PENDING, 0) + by.get(Status.READY, 0),
            "pending": by.get(Status.PENDING, 0), "ready": by.get(Status.READY, 0)}


def _posted(invoices: Sequence[Invoice], items: VendorItems) -> list[dict[str, Any]]:
    """Open invoices SAP's Vendor Items already shows as posted: a note for a person, never a
    status (recording is confirmed by a person, hard rule 8)."""
    out = []
    if not items.items:
        return out
    for inv in invoices:
        if inv.status not in OPEN:
            continue
        found = find_posted(inv.company, inv.vendor_id, inv.invoice_number, inv.amount,
                            inv.currency, items.items)
        if found:
            best = found[0]
            out.append({**_brief(inv), "strength": best.strength,
                        "document_number": best.document_number, "reason": best.reason})
    return out[:MAX_LIST]


def load(config_folder: Path, store: Store, today: date, user: str,
         rules: Rules | None = None) -> dict[str, Any]:
    """*Load Today's Exports*: read the newest file of each kind, refuse anything incomplete,
    unreadable or not today's (nothing changes then), work out every open invoice's flags and
    status, apply them and record the load. Returns the summary."""
    rules = rules or load_rules()
    folder = config_folder
    if not folder.is_dir():
        raise SapDataProblem("The SAP Exports folder is not there. Check Settings → Folders.",
                             "no_folder")
    paths = _folder_files(folder, rules.exports)
    missing = [KIND_TITLES[k] for k in KIND_ORDER if k not in paths]
    if missing:
        raise SapDataProblem(f"These SAP exports are not in the SAP Exports folder: "
                             f"{', '.join(missing)}. Nothing was changed.", "missing_files")
    before: dict[str, tuple[int, int, str]] = {}
    try:
        for kind, path in paths.items():
            st = path.stat()
            before[kind] = (st.st_size, st.st_mtime_ns, _sha256(path))
    except PermissionError:
        raise SapDataProblem("An export file is locked or still downloading from OneDrive. "
                             "Try again in a moment. Nothing was changed.", "busy") from None
    except OSError as exc:
        raise SapDataProblem(f"An export file could not be read ({exc}). Nothing was changed.",
                             "busy") from None
    exports = _read_set(paths, rules)
    for kind, path in paths.items():
        try:
            st = path.stat()
            now = (st.st_size, st.st_mtime_ns, _sha256(path))
        except OSError:
            now = None
        if now != before[kind]:
            raise SapDataProblem(f"{path.name} changed while AP was reading it. Load again in a "
                                 f"moment. Nothing was changed.", "busy")
    if exports.problems:
        raise SapDataProblem("The exports could not be used: " + "; ".join(exports.problems[:5])
                             + ". Nothing was changed.", "unusable")
    if not exports.is_fresh(today):
        dates = sorted({f.modified.date().isoformat() for f in exports.files})
        raise SapDataProblem(
            f"The exports in SAP Exports are from {', '.join(dates)}, not today. Export today's "
            f"from SAP and save them there, then load again. Nothing was changed.", "stale")
    try:
        items = load_vendor_items(folder, rules.exports, rules.companies)
    except OSError:
        items = VendorItems(problems=("The Vendor Items files could not be read.",))
    except Exception as exc:  # a file the loader cannot make sense of: said, nothing changed
        log.exception("Vendor Items could not be read")
        raise SapDataProblem(f"The Vendor Items file could not be read ({exc}). Nothing was "
                             f"changed.", "unusable") from None
    as_of = exports.as_of.isoformat() if exports.as_of else None
    files = []
    for report in exports.files:
        size, mtime_ns, sha = before[report.kind]
        files.append({"kind": report.kind, "title": KIND_TITLES[report.kind],
                      "name": report.file_name, "size": size, "mtime_ns": mtime_ns,
                      "sha256": sha, "modified": report.modified.isoformat(timespec="minutes"),
                      "date": report.modified.date().isoformat(), "rows_read": report.rows_read,
                      "rows_kept": report.rows_kept, "other_companies": report.other_companies,
                      "duplicates_dropped": report.duplicates_dropped,
                      "rejected": len(report.rejected),
                      "rejected_rows": list(report.rejected[:20])})
    item_stats: dict[str, tuple[int, int]] = {}
    for path in find_vendor_items_files(folder, rules.exports):
        try:
            st = path.stat()
        except OSError:
            continue
        item_stats[path.name] = (st.st_size, st.st_mtime_ns)
    for f in items.files:
        size, mtime_ns = item_stats.get(f.file_name, (None, None))
        files.append({"kind": "vendor_items", "title": KIND_TITLES["vendor_items"],
                      "name": f.file_name, "size": size, "mtime_ns": mtime_ns,
                      "modified": f.modified.isoformat(timespec="minutes"),
                      "date": f.modified.date().isoformat(), "rows_read": f.rows_read,
                      "rows_kept": f.rows_kept, "rejected": len(f.rejected)})
    with store.transaction():
        invoices = store.list_invoices()
        run = work_out(invoices, exports, rules.companies, rules.matching, today)
        if not run.fresh:  # a PO whose lines disagree: the PO list cannot be used
            raise SapDataProblem(f"The PO list cannot be used: {run.po_problem}. Nothing was "
                                 f"changed.", "unusable")
        changes = apply_run(store, run, as_of=as_of)
        receptors = write_receptors(store, exports, user)
        data = {
            "receptors_changed": receptors,
            "as_of": as_of, "files": files, "counts": _counts(store),
            "lines": {"po_lines": len(exports.po_lines), "gr_lines": len(exports.gr_lines),
                      "conversions": len(exports.conversions),
                      "vendor_items": len(items.items)},
            "posted": _posted(invoices, items),
            "vendor_items_problems": list(items.problems[:5]),
            **changes,
        }
        rec = store.add_record(AREA, LOAD_KIND, LOAD_KEY, data, by=user,
                               note="Load Today's Exports")
    _CACHE.clear()
    _CACHE[(str(folder), *((f["kind"], f["sha256"]) for f in files
                           if f["kind"] in KIND_LABELS))] = exports
    return {**data, "at": rec.at.isoformat(), "by": rec.by, "record_id": rec.id}


def public_files(data: dict[str, Any]) -> dict[str, Any]:
    """A load's data as the page gets it: without the sha256 and file times (kept in the
    record for the check on reload, of no use on screen)."""
    return {**data, "files": [{k: v for k, v in f.items() if k not in ("sha256", "mtime_ns")}
                              for f in data.get("files", [])]}


# ---------- the screen's state --------------------------------------------------------------

def state(folder: Path, store: Store | None, today: date, rules: Rules | None = None
          ) -> dict[str, Any]:
    rules = rules or load_rules()
    found = scan(folder, store, today, rules.exports)
    last = last_load(store) if store is not None else None
    if last:
        last = public_files(last)
    return {"folder": found, "last_load": last,
            "loads": loads(store) if store is not None else [],
            "vendor_list": ("AP has no vendor master export yet, so Vendor Not Set Up is raised "
                            "for an invoice without an SAP vendor ID, or by a person's flag."),
            "today": today.isoformat()}


# ---------- Overview ------------------------------------------------------------------------

def _band(age: int) -> str:
    return BANDS[0] if age <= 30 else BANDS[1] if age <= 60 else BANDS[2] if age <= 90 else BANDS[3]


def overview(store: Store, today: date) -> dict[str, Any]:
    invoices = store.list_invoices()
    by_status = {s.value: 0 for s in Status}
    for inv in invoices:
        by_status[inv.status.value] += 1
    flag_counts: dict[str, dict[str, Any]] = {}
    for inv in invoices:
        if inv.status not in OPEN:
            continue
        for code in dict.fromkeys(f.code for f in inv.flags):
            entry = flag_counts.setdefault(code.value, {"code": code.value,
                                                        "label": FLAG_LABELS[code], "count": 0})
            entry["count"] += 1
    order = list(FlagCode)
    flags_list = sorted(flag_counts.values(), key=lambda e: order.index(FlagCode(e["code"])))
    bands = {b: 0 for b in BANDS}
    open_rows = [i for i in invoices if i.status in REGISTER_OPEN and i.date_received]
    for inv in open_rows:
        bands[_band((today - inv.date_received).days)] += 1  # type: ignore[operator]
    to_record = [i for i in invoices if i.status in OPEN]
    totals: dict[str, Decimal] = {}
    for inv in to_record:
        if inv.amount is not None:
            cur = (inv.currency or "USD").upper()
            totals[cur] = totals.get(cur, Decimal(0)) + inv.amount
    oldest = sorted((i for i in to_record if i.date_received),
                    key=lambda i: (i.date_received, i.id))[:8]
    last = last_load(store)
    attention: list[dict[str, Any]] = []
    stale = None
    if last is None:
        attention.append({"kind": "exports", "tone": "error", "text":
                          "No SAP exports have been loaded yet, so no invoice can be Ready to "
                          "Record. Load today's exports on SAP Data."})
    elif last.get("as_of") and last["as_of"] < today.isoformat():
        stale = last["as_of"]
        attention.append({"kind": "exports", "tone": "error", "text":
                          f"The SAP exports were last loaded from {last['as_of']}. Load "
                          f"today's exports."})
        ready = by_status[Status.READY.value]
        if ready:
            # Claude's reading, not confirmed: Ready stays "Ready at the time" until the next load
            attention.append({"kind": "exports", "tone": "error", "text":
                              f"{ready} Ready to Record invoice{'s were' if ready != 1 else ' was'}"
                              f" worked out from the exports of {last['as_of']}; check their GR "
                              f"before recording, or load today's exports."})
    if last and last.get("totals", {}).get("back_to_pending"):
        n = last["totals"]["back_to_pending"]
        attention.append({"kind": "back", "tone": "neutral", "text":
                          f"{n} invoice{'s' if n != 1 else ''} went back to Pending at the last "
                          f"load.", "invoices": last.get("back_to_pending", [])[:8]})
    for code in (FlagCode.VENDOR_NOT_SET_UP, FlagCode.NEW_PO_NEEDED, FlagCode.PO_OVER_INVOICED):
        n = flag_counts.get(code.value, {}).get("count", 0)
        if n:
            attention.append({"kind": "flag", "flag": FLAG_LABELS[code], "tone": "neutral",
                              "text": f"{FLAG_LABELS[code]}: {n}"})
    if bands[BANDS[3]]:
        attention.append({"kind": "age", "band": BANDS[3], "tone": "neutral",
                          "text": f"Older than 90 days: {bands[BANDS[3]]}"})
    return {
        "today": today.isoformat(),
        "by_status": by_status,
        "stats": {"open": sum(by_status[s.value] for s in REGISTER_OPEN),
                  "pending": by_status[Status.PENDING.value],
                  "ready": by_status[Status.READY.value],
                  "awaiting": by_status[Status.RECORDED.value],
                  "not_recorded": [{"currency": c, "amount": _text(a)}
                                   for c, a in sorted(totals.items(),
                                                      key=lambda kv: (kv[0] != "USD", kv[0]))]},
        "flags": flags_list,
        "aging": [{"band": b, "count": bands[b]} for b in BANDS],
        "oldest": [{**_brief(i), "date_received": i.date_received.isoformat(),
                    "age_days": (today - i.date_received).days, "status": i.status.value,
                    "flags": [FLAG_LABELS[f.code] for f in i.flags]}
                   for i in oldest if i.date_received],
        "exports": None if last is None else {
            "as_of": last.get("as_of"), "at": last.get("at"), "by": last.get("by"),
            "stale": stale is not None,
            "files": [{"title": f.get("title"), "date": f.get("date")}
                      for f in last.get("files", [])]},
        "attention": attention,
    }


# ---------- Match ---------------------------------------------------------------------------

def _supplier(value: str | None) -> str:
    return (value or "").strip().lstrip("0")


def _invoice_pos(inv: Invoice, rules: MatchingRules) -> tuple[list[str], list[str]]:
    """The POs and PRs an invoice names (its lines, else its PR/PO cell)."""
    pos: list[str] = []
    prs: list[str] = []
    if inv.lines:
        for ln in inv.lines:
            if ln.po and ln.po.strip():
                pos.append(ln.po.strip())
            elif ln.pr and ln.pr.strip():
                prs.append(ln.pr.strip())
    else:
        try:
            cell = parse_pr_po(inv.pr_po, rules.pr_po)
        except TypeError:
            cell = None
        for ref in cell.refs if cell else ():
            (pos if ref.kind == "po" else prs).append(ref.number)
    return list(dict.fromkeys(pos)), list(dict.fromkeys(prs))


_PROBLEM_WORDS = {
    "po_not_in_exports": "the PO is not in the PO list",
    "other_company": "the PO belongs to another company",
    "other_supplier": "the PO is for another supplier than the invoice's vendor ID",
    "currency_mismatch": "the PO is in another currency",
    "po_not_approved": "the PO is not approved in SAP",
    "split_unknown": "the amount on each PO is not known",
    "split_does_not_add_up": "the amounts per PO do not add up to the invoice",
    "unrecognised_pr_po": "part of PR/PO could not be read",
    "pr_not_converted": "a requisition is not a PO yet",
    "credit_memo": "a credit memo a person checks",
    "stale_exports": "the SAP exports are not today's",
    "order_unknown": "invoices of the same date share this PO's open GR",
}


def _gr_part(m: PoMatch, invoice_problems: Sequence[str] = ()) -> dict[str, Any]:
    g = m.gr
    out: dict[str, Any] = {
        "po": m.po, "amount": _text(m.amount), "open_gr": _text(m.open_gr),
        "taken_by_older": _text(m.taken_by_older), "older_invoices": list(m.older_invoices),
        "funds_left": _text(m.funds_left), "new_po_needed": m.new_po_needed,
        "problems": list(m.problems), "call": None, "words": None,
    }
    if g is None:
        why = [_PROBLEM_WORDS.get(p, p.replace("_", " ")) for p in
               (list(m.problems) or list(invoice_problems))]
        out["words"] = "No GR check: " + ("; ".join(dict.fromkeys(why))
                                          or "not enough is known") + "."
        return out
    left = g.open_gr
    out.update(call=g.gr, net=_text(g.net_amount), left=_text(left),
               shortfall=_text(g.shortfall), tolerance=_text(g.tolerance),
               tolerance_text=exact_text(g.tolerance),
               variance=_text(g.variance), within_tolerance=g.within_tolerance,
               reason=g.reason)
    verdict = {"Yes": "GR in place", "Partial": "Partial GR", "No": "No GR",
               "Unclear": "A person decides"}[g.gr]
    if g.net_amount > 0:
        diff = max(left, Decimal(0)) - g.net_amount
        tol = ("within the tolerance" if g.gr == "Yes" else "more than the tolerance"
               if g.shortfall > 0 else "")
        out["words"] = (f"Open GR {amount_text(max(left, Decimal(0)))} − net "
                        f"{amount_text(g.net_amount)} = {amount_text(diff)}"
                        + (f", {tol} ({exact_text(g.tolerance)})" if tol else "")
                        + f" → {verdict}")
    else:
        out["words"] = f"Credit memo: {g.reason} → {verdict}"
    return out


def _gr_check(outcome: InvoiceFlags | None, fresh: bool, as_of: str | None) -> dict[str, Any]:
    if outcome is None:
        return {"available": False, "words": "This invoice is not open, so AP does not work "
                                             "out its GR."}
    r: MatchResult | None = outcome.result
    return {
        "available": True, "fresh": fresh, "as_of": as_of, "ready": outcome.ready,
        "status": outcome.status.value,
        "gr": r.gr if r else None, "variance": _text(r.variance) if r else None,
        "net_amount": _text(r.net_amount) if r else None,
        "parts": [_gr_part(m, r.problems) for m in r.pos] if r else [],
        "flags": [{"code": f.code.value, "label": FLAG_LABELS[f.code], "note": f.note}
                  for f in outcome.flags],
        "kept": [{"code": f.code.value, "label": FLAG_LABELS[f.code], "note": f.note,
                  "manual": f.manual} for f in outcome.kept],
        "reasons": list(outcome.reasons),
    }


def _po_block(s: PoSummary, named: bool, others: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "po": s.po, "named": named, "company": s.company, "supplier_id": s.supplier_id,
        "currency": s.currency, "statuses": list(s.statuses),
        "ordered": _text(s.net_value), "delivered": _text(s.delivered),
        "invoiced": _text(s.invoiced), "open_gr": _text(s.open_gr),
        "funds_left": _text(s.funds_left),
        "lines": [{"item": ln.item, "short_text": ln.short_text, "status": ln.status,
                   "ordered": _text(ln.net_value), "delivered": _text(ln.delivered),
                   "invoiced": _text(ln.invoiced), "open": _text(ln.delivered - ln.invoiced),
                   "receptor": ln.receptor, "delivery_date": ln.delivery_date.isoformat()
                   if ln.delivery_date else None} for ln in s.lines],
        "other_invoices": others,
    }


def _summaries(lines: Iterable[Any]) -> dict[str, PoSummary]:
    """PO summaries, leaving out a PO whose lines disagree (it is named in words instead)."""
    grouped: dict[str, list[Any]] = {}
    for ln in lines:
        grouped.setdefault(ln.po, []).append(ln)
    out: dict[str, PoSummary] = {}
    for rows in grouped.values():
        try:
            out.update(summarize_pos(rows))
        except MixedPoError:
            continue
    return out


def match_view(folder: Path, store: Store, today: date, invoice_id: int,
               rules: Rules | None = None) -> dict[str, Any]:
    rules = rules or load_rules()
    invoices = store.list_invoices()
    inv = store.get_invoice(invoice_id)
    named_pos, named_prs = _invoice_pos(inv, rules.matching)
    head = {
        **_brief(inv), "status": inv.status.value, "pr_po": inv.pr_po,
        "vendor_id": inv.vendor_id, "invoice_date": inv.invoice_date.isoformat()
        if inv.invoice_date else None, "gst": _text(inv.gst), "qst": _text(inv.qst),
        "flags": [{"code": f.code.value, "label": FLAG_LABELS[f.code], "note": f.note,
                   "manual": f.manual} for f in inv.flags],
        "lines": [{"line_no": ln.line_no, "po": ln.po, "pr": ln.pr, "minor_pr": ln.minor_pr,
                   "no_po_needed": ln.no_po_needed, "amount": _text(ln.amount),
                   "requestor": ln.requestor} for ln in inv.lines],
        "doc_id": f"doc-{inv.id}-{inv.documents[0].id}" if inv.documents else None,
        "editable": inv.status in OPEN,
    }
    exports, why = exports_of_last_load(folder, store, rules)
    if exports is None:
        return {"invoice": head, "exports": None, "message": why, "pos": [], "receipts": [],
                "prs": [], "gr_check": _gr_check(None, False, None) if inv.status not in OPEN
                else {"available": False, "words": why}}
    last = last_load(store) or {}
    as_of = last.get("as_of")
    run = work_out(invoices, exports, rules.companies, rules.matching, today)
    outcome = run.results.get(inv.id)
    summaries = _summaries(exports.po_lines)
    # PRs printed on the invoice and what they became
    prs = []
    for pr in named_prs:
        conv = [c for c in exports.conversions if c.pr == pr and c.company == inv.company]
        became = list(dict.fromkeys(c.po for c in conv if c.po))
        prs.append({"pr": pr, "minor": any(c.minor for c in conv), "pos": became,
                    "statuses": list(dict.fromkeys(c.status for c in conv if c.status)),
                    "found": bool(conv),
                    "words": (f"Became PO {', '.join(became)}." if became and not any(
                        c.po is None for c in conv) else
                        "Not a PO yet." if conv else "Not in the requisition exports.")})
        for po in became:
            if po not in named_pos:
                named_pos.append(po)
    # other open invoices per PO (from the record)
    users: dict[str, list[dict[str, Any]]] = {}
    for other in invoices:
        if other.id == inv.id or other.status not in OPEN:
            continue
        for po in _invoice_pos(other, rules.matching)[0]:
            users.setdefault(po, []).append({**_brief(other), "status": other.status.value})
    vendor = _supplier(inv.vendor_id)
    blocks = []
    for po in named_pos:
        if po in summaries:
            blocks.append(_po_block(summaries[po], True, users.get(po, [])))
    vendor_pos = sorted(
        (s for s in summaries.values() if s.po not in named_pos and vendor
         and _supplier(s.supplier_id) == vendor and s.company == inv.company),
        key=lambda s: (s.open_gr <= 0, -s.open_gr, s.po))
    for s in vendor_pos[: max(0, MAX_POS - len(blocks))]:
        blocks.append(_po_block(s, False, users.get(s.po, [])))
    shown = {b["po"] for b in blocks}
    receipts = [{"po": g.po, "item": g.item, "material_document": g.material_document,
                 "posting_date": g.posting_date.isoformat() if g.posting_date else None,
                 "movement_type": g.movement_type, "amount": _text(g.amount),
                 "currency": g.currency, "reference": g.reference}
                for g in exports.gr_lines if g.po in shown]
    receipts.sort(key=lambda r: (r["po"], r["posting_date"] or "", r["material_document"]))
    missing = [po for po in named_pos if po not in summaries]
    return {
        "invoice": head,
        "exports": {"as_of": as_of, "fresh": run.fresh, "at": last.get("at"),
                    "po_problem": run.po_problem or None},
        "message": None,
        "pos": blocks,
        "missing_pos": missing,
        "more_pos": max(0, len(vendor_pos) - (MAX_POS - min(len(blocks), MAX_POS))),
        "receipts": receipts[:200],
        "prs": prs,
        "gr_check": _gr_check(outcome, run.fresh, as_of),
    }


# ---------- Use These Lines -------------------------------------------------------------------

def parse_amount(text: str | None) -> Decimal | None:
    if text is None or not str(text).strip():
        return None
    raw = str(text).strip()
    if "," in raw:
        if not re.fullmatch(r"-?\d{1,3}(,\d{3})+(\.\d+)?", raw):
            raise SapDataProblem(f"{text} is not an amount.", "invalid_input")
        raw = raw.replace(",", "")
    try:
        value = Decimal(raw)
    except InvalidOperation:
        raise SapDataProblem(f"{text} is not an amount.", "invalid_input") from None
    if not value.is_finite() or value != value.quantize(Decimal("0.01")):
        raise SapDataProblem(f"{text} is not an amount in whole cents.", "invalid_input")
    return value.quantize(Decimal("0.01"))


LINES_CHANGED = "Lines changed; load today's exports to work out GR again."


def _gr_amount_of(inv: Invoice, rules: Rules) -> Decimal | None:
    """What the POs have to cover (``gr_amount``), or None without a company or amount."""
    if inv.amount is None or not (inv.company or "").strip():
        return None
    try:
        company = rules.companies.by_code((inv.company or "").strip())
    except KeyError:
        return None
    return gr_amount(company, inv.amount, inv.gst, inv.qst)


def after_edit(store: Store, invoice_id: int, by: str, note: str = LINES_CHANGED) -> bool:
    """For any screen, after a person changes what the GR depends on (amount, taxes, PR/PO,
    lines, company, vendor): a Ready to Record invoice goes back to Pending and the invoice gets
    a No GR flag saying so, until the next load works it out again (that flag is one the
    program clears). Recorded, Paid and Void are not touched. Returns True when it changed
    anything. Call it inside the edit's transaction."""
    inv = store.get_invoice(invoice_id)
    if inv.status not in OPEN:
        return False
    flag = FlagFields(code=FlagCode.NO_GR, note=note)
    changed = False
    with store.transaction():
        if flag not in [FlagFields(code=f.code, note=f.note, manual=f.manual) for f in inv.flags]:
            store.set_flags(inv.id, [FlagFields(code=f.code, note=f.note, manual=f.manual)
                                     for f in inv.flags] + [flag], by=PROGRAM, note=note)
            changed = True
        if inv.status == Status.READY:
            store.set_status(inv.id, Status.PENDING, by=PROGRAM, note=note)
            changed = True
    return changed


def use_lines(folder: Path, store: Store, today: date, user: str, invoice_id: int,
              picked: Sequence[tuple[str, str | None]], rules: Rules | None = None
              ) -> dict[str, Any]:
    """Make the picked POs the invoice's lines (``set_lines``), one per PO with its amount.
    The person picks; the GR still follows only from the calculation: if today's exports are
    loaded, every open invoice's flags and status are worked out again at once."""
    rules = rules or load_rules()
    inv = store.get_invoice(invoice_id)
    if inv.status not in OPEN:
        raise SapDataProblem("Lines can be changed only while an invoice is Pending or Ready to "
                             "Record.", "refused")
    seen: list[str] = []
    amounts: list[Decimal | None] = []
    for po, amount in picked:
        po = (po or "").strip()
        if not re.fullmatch(rules.matching.pr_po.po_number, po):
            raise SapDataProblem(f"{po or 'That'} is not a PO number.", "invalid_input")
        if po in seen:
            raise SapDataProblem(f"PO {po} is picked twice.", "invalid_input")
        seen.append(po)
        amounts.append(parse_amount(amount))
    if not seen:
        raise SapDataProblem("Pick at least one PO line.", "invalid_input")
    if len(seen) > 1 and any(a is None for a in amounts):
        raise SapDataProblem("With several POs, give the amount for each.", "invalid_input")
    others = [ln for ln in inv.lines if not (ln.po or "").strip()]
    if others:
        raise SapDataProblem("This invoice has requisition or No PO Needed lines. Change them on "
                             "the invoice page; Use These Lines only sets PO lines.", "refused")
    net = _gr_amount_of(inv, rules)
    if net is None:
        raise SapDataProblem("The invoice needs its company and amount before its lines can be "
                             "set.", "refused")
    if len(seen) == 1 and amounts[0] is None:
        amounts = [net]
    total = sum((a for a in amounts if a is not None), Decimal(0))
    if total != net:
        what = "the amount less GST and QST" if net != inv.amount else "the invoice amount"
        raise SapDataProblem(f"The amounts on the POs add up to {amount_text(total)}; they must "
                             f"add up to {what}, {amount_text(net)}.", "invalid_input")
    old = {(ln.po or "").strip(): ln for ln in inv.lines}
    lines = []
    for po, amount in zip(seen, amounts, strict=True):
        was = old.get(po)
        lines.append(LineFields(
            po=po, amount=amount,
            requestor=was.requestor if was else inv.requestor,
            gl=was.gl if was else inv.gl, cost_center=was.cost_center if was else inv.cost_center,
            note=was.note if was else None))
    with store.transaction():
        store.set_lines(inv.id, lines, by=user, note="Use These Lines (Match)")
        cell = " / ".join(seen)
        if (inv.pr_po or "").strip() != cell:
            store.update_invoice(inv.id, {"pr_po": cell}, by=user, note="Use These Lines (Match)")
        recomputed = False
        exports, _why = exports_of_last_load(folder, store, rules)
        if exports is not None and exports.is_fresh(today):
            run = work_out(store.list_invoices(), exports, rules.companies, rules.matching,
                           today)
            if run.fresh:
                last = last_load(store) or {}
                apply_run(store, run, as_of=last.get("as_of"))
                recomputed = True
        if not recomputed:
            after_edit(store, inv.id, user)
    view = match_view(folder, store, today, inv.id, rules)
    view["recomputed"] = recomputed
    return view


# ---------- the Match panel (Decisions 48) ------------------------------------------------------
#
# The person ticks PO line(s) and goods receipt(s); the picked POs become the invoice's lines (one
# per PO, with its amount). Whether the GR covers the invoice is the M2 engine's answer
# (``flags.work_out`` over the whole record, so each PO's open GR is shared oldest invoice first
# and GR already claimed by older invoices, or by invoices recorded since the exports, is never
# used twice). If it covers, the invoice becomes Ready to Record at once, by the person, with the
# note ``READY_NOTE``; if not, it stays Pending with the shortfall in words, and the page offers
# *Mark Ready to Record by Hand* (``status_service``). The receipts ticked are kept with the pick
# as the GR the invoice is for; the coverage is worked out on the PO (Delivered − Invoiced), never
# by adding receipts up here. Every pick can be undone.

MATCH_KIND = "match"
READY_NOTE = "Ready: GR picked in Match"
PICK_NOTE = "Picked in Match"
UNDO_NOTE = "Match pick undone"
MAX_RECEIPTS = 60  # receipts listed per PO on the panel
_APPROVED = re.compile(r"approved|without release strategy", re.IGNORECASE)


@dataclass(frozen=True)
class Picks:
    """What a person ticked: PO lines ``(po, item)``, receipts ``(po, ref)`` (``ref`` is the
    material document, with ``/item`` when it has one) and, with several POs, the amount on each
    (text, as typed)."""

    lines: tuple[tuple[str, str], ...] = ()
    receipts: tuple[tuple[str, str], ...] = ()
    amounts: Mapping[str, str | None] | None = None


@dataclass(frozen=True)
class Draft:
    """An invoice not added yet (the Inbox form): only for looking, never saved."""

    company: str | None
    amount: Decimal | None
    currency: str | None = None
    vendor_id: str | None = None
    vendor_name: str | None = None
    gst: Decimal | None = None
    qst: Decimal | None = None
    invoice_date: date | None = None
    po_numbers: tuple[str, ...] = ()


def receipt_ref(g: Any) -> str:
    return f"{g.material_document}/{g.item}" if g.item else str(g.material_document)


def _draft_invoice(draft: Draft, today: date) -> Invoice:
    now = datetime.now().astimezone()
    pos = [p.strip() for p in draft.po_numbers if p and p.strip()]
    return Invoice(
        id=0, status=Status.PENDING, created_at=now, updated_at=now,
        company=(draft.company or "").strip() or None, amount=draft.amount,
        currency=draft.currency, vendor_id=(draft.vendor_id or "").strip() or None,
        vendor_name=draft.vendor_name, gst=draft.gst, qst=draft.qst,
        invoice_date=draft.invoice_date, date_received=today,
        pr_po=" / ".join(dict.fromkeys(pos)) or None,
    )


def _target(store: Store, today: date, invoice_id: int | None, draft: Draft | None) -> Invoice:
    if invoice_id is not None:
        return store.get_invoice(invoice_id)
    if draft is None:
        raise SapDataProblem("Say which invoice to match.", "invalid_input")
    return _draft_invoice(draft, today)


def _plain_lines(inv: Invoice) -> list[dict[str, Any]]:
    """The invoice's lines as JSON-safe dicts, in order (what a pick saves and Undo compares)."""
    fields = set(LineFields.model_fields)
    return [LineFields(**ln.model_dump(include=fields)).model_dump(mode="json")
            for ln in sorted(inv.lines, key=lambda ln: ln.line_no)]


def _plain_flag_list(inv: Invoice) -> list[dict[str, Any]]:
    return [FlagFields(code=f.code, note=f.note, manual=f.manual).model_dump(mode="json")
            for f in inv.flags]


def _state_of(inv: Invoice) -> dict[str, Any]:
    return {"lines": _plain_lines(inv), "pr_po": inv.pr_po, "status": inv.status.value,
            "flags": _plain_flag_list(inv)}


def _split(inv: Invoice, pos: Sequence[str], typed: Mapping[str, str | None],
           rules: Rules) -> list[Decimal]:
    """The amount on each picked PO: with one PO, what the POs have to cover; with several, the
    amounts typed, which must add up to it (as Use These Lines)."""
    net = _gr_amount_of(inv, rules)
    if net is None:
        raise SapDataProblem("The invoice needs its company and amount before it can be "
                             "matched.", "refused")
    amounts = [parse_amount(typed.get(po)) for po in pos]
    if len(pos) == 1 and amounts[0] is None:
        return [net]
    if any(a is None for a in amounts):
        raise SapDataProblem("With several POs, give the amount on each.", "invalid_input")
    for po, a in zip(pos, amounts, strict=True):
        if a is not None and net > 0 and a <= 0:
            raise SapDataProblem(f"The amount on PO {po} must be above zero, as the invoice "
                                 f"is.", "invalid_input")
        if a is not None and net < 0 and a >= 0:
            raise SapDataProblem(f"The amount on PO {po} must be below zero, as the credit "
                                 f"memo is.", "invalid_input")
    total = sum((a for a in amounts if a is not None), Decimal(0))
    if total != net:
        what = "the amount less GST and QST" if net != inv.amount else "the invoice amount"
        raise SapDataProblem(f"The amounts on the POs add up to {amount_text(total)}; they must "
                             f"add up to {what}, {amount_text(net)}.", "invalid_input")
    return [a for a in amounts if a is not None]


def _checked_picks(inv: Invoice, picks: Picks, exports: ExportSet, rules: Rules
                   ) -> tuple[list[str], list[LineFields], list[dict[str, Any]]]:
    """The picked POs (in the order first ticked), the invoice lines they make and the receipts
    ticked. Refused in words when a pick is not in the loaded exports or does not fit."""
    if not picks.lines:
        raise SapDataProblem("Tick the PO line or lines this invoice is for.", "invalid_input")
    summaries = _summaries(exports.po_lines)
    pos: list[str] = []
    items: dict[str, list[str]] = {}
    for po, item in picks.lines:
        po, item = (po or "").strip(), (item or "").strip()
        if not re.fullmatch(rules.matching.pr_po.po_number, po):
            raise SapDataProblem(f"{po or 'That'} is not a PO number.", "invalid_input")
        s = summaries.get(po)
        if s is None:
            raise SapDataProblem(f"PO {po} is not in the loaded PO list.", "invalid_input")
        if item not in {ln.item for ln in s.lines}:
            raise SapDataProblem(f"PO {po} has no line {item or '(blank)'}.", "invalid_input")
        if item in items.setdefault(po, []):
            raise SapDataProblem(f"PO {po} line {item} is ticked twice.", "invalid_input")
        if po not in pos:
            pos.append(po)
        items[po].append(item)
    receipts: list[dict[str, Any]] = []
    by_ref = {(g.po, receipt_ref(g)): g for g in exports.gr_lines}
    for po, ref in picks.receipts:
        po, ref = (po or "").strip(), (ref or "").strip()
        if po not in pos:
            raise SapDataProblem(f"The receipt {ref or '(none)'} is on PO {po or '(none)'}, "
                                 f"which is not ticked.", "invalid_input")
        g = by_ref.get((po, ref))
        if g is None:
            raise SapDataProblem(f"There is no goods receipt {ref or '(none)'} on PO {po} in "
                                 f"the loaded exports.", "invalid_input")
        if any(r["po"] == po and r["ref"] == ref for r in receipts):
            raise SapDataProblem(f"The receipt {ref} is ticked twice.", "invalid_input")
        receipts.append({"po": po, "ref": ref, "material_document": g.material_document,
                         "amount": _text(g.amount), "movement_type": g.movement_type})
    if any(not (ln.po or "").strip() for ln in inv.lines):
        raise SapDataProblem("This invoice has requisition or No PO Needed lines. Change them on "
                             "the invoice page; Match only sets PO lines.", "refused")
    extra = [po for po in (picks.amounts or {}) if po not in pos]
    if extra:
        raise SapDataProblem(f"An amount is given for PO {extra[0]}, which is not ticked.",
                             "invalid_input")
    amounts = _split(inv, pos, picks.amounts or {}, rules)
    old = {(ln.po or "").strip(): ln for ln in inv.lines}
    lines = []
    for po, amount in zip(pos, amounts, strict=True):
        was = old.get(po)
        lines.append(LineFields(
            po=po, amount=amount, requestor=was.requestor if was else inv.requestor,
            gl=was.gl if was else inv.gl, cost_center=was.cost_center if was else inv.cost_center,
            note=was.note if was else None))
    return pos, lines, receipts


def _with_lines(inv: Invoice, lines: Sequence[LineFields]) -> Invoice:
    return inv.model_copy(update={
        "lines": tuple(InvoiceLine(id=-(n + 1), line_no=n + 1, **ln.model_dump())
                       for n, ln in enumerate(lines)),
        "pr_po": " / ".join(dict.fromkeys(ln.po or "" for ln in lines)) or inv.pr_po,
    })


def _trial(store: Store, trial: Invoice, exports: ExportSet, rules: Rules, today: date
           ) -> tuple[FlagRun, InvoiceFlags | None]:
    """The engine's answer for ``trial`` (an invoice with the picked lines, or a draft) among
    every other invoice of the record, without saving anything."""
    invoices = [i for i in store.list_invoices() if i.id != trial.id] + [trial]
    run = work_out(invoices, exports, rules.companies, rules.matching, today)
    return run, run.results.get(trial.id)


def _part_words(m: PoMatch) -> str:
    g = m.gr
    older = ""
    if m.taken_by_older > 0:
        who = f" ({', '.join(m.older_invoices)})" if m.older_invoices else ""
        older = (f" Older invoices on PO {m.po}{who} take {amount_text(m.taken_by_older)} of its "
                 f"open GR first.")
    if g is None:
        return f"PO {m.po}: " + str(_gr_part(m)["words"]) + older
    left = max(g.open_gr, Decimal(0))
    if g.net_amount <= 0:
        return f"PO {m.po}, credit memo: {g.reason}." + older
    if g.gr == "Yes":
        return (f"Covers: open GR {amount_text(left)} vs net {amount_text(g.net_amount)}, within "
                f"{exact_text(g.tolerance)}." + older)
    if g.gr == "Partial":
        return (f"Short: open GR {amount_text(left)} vs net {amount_text(g.net_amount)}, short "
                f"{amount_text(g.shortfall)}, more than the tolerance of "
                f"{exact_text(g.tolerance)}." + older)
    if g.gr == "No":
        return (f"Not covered: open GR {amount_text(left)} vs net "
                f"{amount_text(g.net_amount)}; nothing is left for this invoice." + older)
    return f"PO {m.po}: a person decides: {g.reason}." + older


def _empty_check(words: str, **extra: Any) -> dict[str, Any]:
    return {"covers": None, "ready": False, "words": [words], "parts": [], "blockers": [],
            "why": "", **extra}


def _vendor_missing_words(m: PoMatch, offered: bool) -> str:
    if offered:
        return (f"PO {m.po}: Vendor ID missing. The invoice has no vendor ID yet; use the PO's "
                f"vendor, then the GR can be checked.")
    return (f"PO {m.po}: Vendor ID missing. The invoice has no vendor ID yet; type it on the "
            f"invoice page, then the GR can be checked.")


def _check(run: FlagRun, outcome: InvoiceFlags | None, as_of: str | None,
           vendor_blank: bool = False, offered: bool = False) -> dict[str, Any]:
    """The live answer under the panel, in words. ``covers`` is True only when the engine says
    Ready (every PO's GR in place by the calculation and nothing else in the way). ``why`` says
    in one sentence what keeps it Pending (empty when Ready). With ``vendor_blank`` (the invoice
    has no vendor ID) a PO of any supplier is not "another supplier": the answer is "Vendor ID
    missing" and no GR call is made until a person accepts the PO's vendor."""
    if outcome is None:
        return _empty_check("AP could not work this out.", why="AP could not work this out.")
    if not run.fresh:
        when = f" of {as_of}" if as_of else ""
        said = run.po_problem or (
            f"The SAP exports{when} are not today's, so AP does not check the GR. Load today's "
            f"exports on SAP Data, or mark it Ready to Record by hand.")
        return _empty_check(said, why=said)
    r = outcome.result
    missing = {m.po for m in (r.pos if r is not None else ())
               if vendor_blank and tuple(m.problems) == ("other_supplier",)}
    parts = [{"po": m.po, "call": None if m.po in missing else (m.gr.gr if m.gr else None),
              "words": _vendor_missing_words(m, offered) if m.po in missing else _part_words(m),
              "amount": _text(m.amount), "vendor_missing": m.po in missing}
             for m in (r.pos if r is not None else ())]
    # the flags that are not just "the GR of a PO above is short" (that is said in the parts)
    po_codes = {FlagCode.NO_GR, FlagCode.PARTIAL_GR}
    blockers = [{"label": FLAG_LABELS[f.code], "note": f.note} for f in outcome.all_flags
                if f.manual or not (f.code in po_codes and parts)]
    words = [p["words"] for p in parts]
    covers: bool | None
    why = ""
    if outcome.ready:
        covers = True
        words.append("Use This Match marks it Ready to Record.")
    else:
        called = [p for p in parts if p["call"] is not None]
        covers = False if called and any(p["call"] != "Yes" for p in called) else None
        words += [b["note"] or b["label"] for b in blockers][:4]
        if parts and not blockers and covers is None:
            words += [f.note for f in outcome.all_flags if f.note][:2]
        words.append("It stays Pending. You can mark it Ready to Record by hand.")
        # what keeps it Pending: the first part that does not cover, else the flags in the way
        short = [p["words"] for p in parts if p["call"] != "Yes"]
        why = " ".join(short[:2]) if short else "; ".join(
            dict.fromkeys(b["note"] or b["label"] for b in blockers))
    return {"covers": covers, "ready": outcome.ready, "words": words, "parts": parts,
            "blockers": blockers, "net": _text(r.net_amount) if r is not None else None,
            "why": why}


def _latest_pick(store: Store, invoice_id: int) -> dict[str, Any] | None:
    found = store.records(AREA, MATCH_KIND, key=str(invoice_id))
    return found[-1].data if found else None


def _undo_open(store: Store, inv: Invoice) -> bool:
    data = _latest_pick(store, inv.id)
    if not data or data.get("state") != "picked":
        return False
    after = data["after"]
    return (_plain_lines(inv) == after["lines"] and inv.pr_po == after["pr_po"]
            and inv.status.value == after["status"])


def _receipt_row(g: Any) -> dict[str, Any]:
    return {"ref": receipt_ref(g), "po": g.po, "item": g.item,
            "material_document": g.material_document,
            "posting_date": g.posting_date.isoformat() if g.posting_date else None,
            "movement_type": g.movement_type, "amount": _text(g.amount), "currency": g.currency,
            "reference": g.reference}


def match_candidates(folder: Path, store: Store, today: date, *, invoice_id: int | None = None,
                     draft: Draft | None = None, picks: Picks | None = None,
                     rules: Rules | None = None) -> dict[str, Any]:
    """What the Match panel shows for an invoice (or a draft from the Inbox form): the POs on
    it and the vendor's other POs from the last loaded exports (lines with ordered, delivered,
    invoiced and open GR; the receipts), what is ticked now, and the live check for it."""
    rules = rules or load_rules()
    inv = _target(store, today, invoice_id, draft)
    is_draft = invoice_id is None
    editable = not is_draft and inv.status in OPEN
    net = _gr_amount_of(inv, rules)
    head = {
        **_brief(inv), "status": inv.status.value, "pr_po": inv.pr_po,
        "vendor_id": inv.vendor_id, "net": _text(net), "draft": is_draft,
        "lines": [{"line_no": ln.line_no, "po": ln.po, "pr": ln.pr,
                   "no_po_needed": ln.no_po_needed, "amount": _text(ln.amount)}
                  for ln in inv.lines],
        "editable": editable,
        "vendor_offer": None,
        "read_only": None if editable or is_draft else
        f"This invoice is {inv.status.value}, so Match only shows it.",
    }
    by_hand = editable and inv.status == Status.PENDING
    undo = (not is_draft) and _undo_open(store, inv)
    exports, why = exports_of_last_load(folder, store, rules)
    if exports is None:
        return {"invoice": head, "exports": None, "message": why, "pos": [], "missing_pos": [],
                "more_pos": 0, "picked": {"lines": [], "receipts": [], "amounts": {}},
                "check": _empty_check(why or ""), "can_pick": False,
                "can_mark_ready": by_hand, "undo": undo}
    last = last_load(store) or {}
    summaries = _summaries(exports.po_lines)
    named, prs = _invoice_pos(inv, rules.matching)
    for pr in prs:
        for c in exports.conversions:
            if c.pr == pr and c.company == inv.company and c.po and c.po not in named:
                named.append(c.po)
    # what is ticked: the picks asked for, else the last pick if the invoice still has its
    # lines, else the POs on the invoice (all their lines, no receipt)
    if picks is None:
        data = _latest_pick(store, inv.id) if not is_draft else None
        if data and data.get("state") == "picked" and _plain_lines(inv) == data["after"]["lines"]:
            p = data["picks"]
            picks = Picks(tuple((a, b) for a, b in p["lines"]),
                          tuple((a, b) for a, b in p["receipts"]), p.get("amounts") or {})
        else:
            on = [po for po in named if po in summaries]
            amounts = {(ln.po or "").strip(): _text(ln.amount) for ln in inv.lines
                       if ln.po and len(inv.lines) > 1}
            picks = Picks(tuple((po, ln.item) for po in on for ln in summaries[po].lines),
                          (), amounts)
    users: dict[str, list[dict[str, Any]]] = {}
    for other in store.list_invoices():
        if other.id == inv.id or other.status not in OPEN:
            continue
        for po in _invoice_pos(other, rules.matching)[0]:
            users.setdefault(po, []).append({**_brief(other), "status": other.status.value})
    vendor = _supplier(inv.vendor_id)
    receipts: dict[str, list[Any]] = {}
    for g in exports.gr_lines:
        receipts.setdefault(g.po, []).append(g)
    picked_lines = set(picks.lines)
    picked_pos = {po for po, _ in picks.lines}
    picked_refs = set(picks.receipts)

    def block(s: PoSummary, on_invoice: bool) -> dict[str, Any]:
        b = _po_block(s, on_invoice, users.get(s.po, []))
        b["approved"] = bool(s.statuses) and all(
            _APPROVED.fullmatch(st.strip()) for st in s.statuses)
        for ln in b["lines"]:
            ln["picked"] = (s.po, ln["item"]) in picked_lines
        rows = sorted(receipts.get(s.po, []), key=lambda g: (
            g.posting_date or date.min, g.material_document), reverse=True)[:MAX_RECEIPTS]
        b["receipts"] = [{**_receipt_row(g), "picked": (s.po, receipt_ref(g)) in picked_refs}
                         for g in rows]
        b["picked"] = s.po in picked_pos
        b["amount"] = (picks.amounts or {}).get(s.po)
        return b

    blocks = [block(summaries[po], True) for po in named if po in summaries]
    vendor_pos = sorted(
        (s for s in summaries.values() if s.po not in named and vendor
         and _supplier(s.supplier_id) == vendor and s.company == inv.company),
        key=lambda s: (s.po not in picked_pos, s.open_gr <= 0, -s.open_gr, s.po))
    room = max(0, MAX_POS - len(blocks))
    blocks += [block(s, False) for s in vendor_pos[:room]]
    shown = {b["po"] for b in blocks}
    picks = Picks(tuple(p for p in picks.lines if p[0] in shown),
                  tuple(p for p in picks.receipts if p[0] in shown),
                  {po: a for po, a in (picks.amounts or {}).items()
                   if any(po == ln[0] for ln in picks.lines if ln[0] in shown)})
    head["vendor_offer"] = _vendor_offer(inv, named, summaries) if editable else None
    return {
        "invoice": head,
        "exports": {"as_of": last.get("as_of"), "fresh": exports.is_fresh(today),
                    "at": last.get("at")},
        "message": None,
        "pos": blocks,
        "missing_pos": [po for po in named if po not in summaries],
        "more_pos": max(0, len(vendor_pos) - room),
        "picked": {"lines": [list(p) for p in picks.lines],
                   "receipts": [list(p) for p in picks.receipts],
                   "amounts": dict(picks.amounts or {})},
        "check": _live(store, today, inv, picks, exports, rules, last.get("as_of")),
        "can_pick": editable,
        "can_mark_ready": by_hand,
        "undo": undo,
    }


VENDOR_KIND = "vendor"
VENDOR_NOTE = "Vendor ID taken from the PO in Match"
VENDOR_UNDO_NOTE = "Vendor ID from Match undone"
VENDOR_FLAG_NOTE = "Vendor ID changed"


def _vendor_offer(inv: Invoice, pos: Sequence[str], summaries: Mapping[str, PoSummary]
                  ) -> dict[str, Any] | None:
    """The PO's vendor, offered when the invoice has no vendor ID: only when every PO named on
    the invoice is in the PO list, in the invoice's company and for the same supplier. Never
    applied by itself."""
    if (inv.vendor_id or "").strip() or not pos or any(po not in summaries for po in pos):
        return None
    mine = [summaries[po] for po in pos]
    if any(s.company != inv.company or not (s.supplier_id or "").strip() for s in mine):
        return None
    if len({s.supplier_id.strip() for s in mine}) != 1:
        return None
    first = mine[0]
    name = next((ln.supplier_name.strip() for s in mine for ln in s.lines
                 if ln.supplier_name and ln.supplier_name.strip()), "")
    return {"vendor_id": first.supplier_id.strip(), "vendor_name": name,
            "po": ", ".join(s.po for s in mine)}


def vendor_changed(store: Store, invoice_id: int) -> bool:
    """After an invoice's Vendor ID changed (any screen): raise or clear Vendor Not Set Up, the
    one flag that follows from the vendor ID alone (the engine's rule: blank means not set up),
    so it need not wait for the next load. Recorded, Paid and Void are not touched. Call it
    inside the edit's transaction or right after it. True when the flags changed."""
    inv = store.get_invoice(invoice_id)
    if inv.status not in OPEN:
        return False
    blank = not (inv.vendor_id or "").strip()
    # a person's own Vendor Not Set Up flag is kept as it is; only the program's follows the ID
    ours = [f for f in inv.flags if f.code == FlagCode.VENDOR_NOT_SET_UP and not f.manual]
    keep = [FlagFields(code=f.code, note=f.note, manual=f.manual) for f in inv.flags
            if f not in ours]
    mine = ours
    want = [FlagFields(code=FlagCode.VENDOR_NOT_SET_UP,
                       note="There is no SAP vendor ID on the invoice.")] if blank else []
    if (blank and mine) or (not blank and not mine):
        return False
    store.set_flags(inv.id, want + keep if blank else keep, by=PROGRAM,
                    note=VENDOR_FLAG_NOTE)
    return True


def use_vendor(folder: Path, store: Store, today: date, user: str, invoice_id: int,
               rules: Rules | None = None) -> dict[str, Any]:
    """*Use This Vendor*: a person accepts the PO's vendor, and the invoice's Vendor ID is set
    to the PO's (the ordinary edit, so History names the person and the field). Only offered
    and only done when the invoice has no vendor ID. The status is not changed here; the pick
    does that. Answers the panel again plus ``vendor: {vendor_id, vendor_name}``."""
    from ap.app.edit_service import update_fields

    rules = rules or load_rules()
    inv = store.get_invoice(invoice_id)
    if inv.status not in OPEN:
        raise SapDataProblem(f"This invoice is {inv.status.value}, so Match only shows it.",
                             "read_only")
    if (inv.vendor_id or "").strip():
        raise SapDataProblem(f"The invoice already has vendor ID {inv.vendor_id}; it is not "
                             f"changed here.", "refused")
    exports, why = exports_of_last_load(folder, store, rules)
    if exports is None:
        raise SapDataProblem(why or "No SAP exports are loaded.", "no_exports")
    summaries = _summaries(exports.po_lines)
    named, _prs = _invoice_pos(inv, rules.matching)
    offer = _vendor_offer(inv, named, summaries)
    if offer is None:
        raise SapDataProblem("The POs on this invoice do not point to one vendor, so AP cannot "
                             "take it from them.", "refused")
    with store.transaction():
        update_fields(store, inv.id, {"vendor_id": offer["vendor_id"]}, by=user,
                      company_codes=[c.code for c in rules.companies.company],
                      note=f"Vendor ID from Match (PO {offer['po']})")
        vendor_changed(store, inv.id)
        store.add_record(AREA, VENDOR_KIND, str(inv.id), {
            "state": "set", "vendor_id": offer["vendor_id"], "po": offer["po"],
            "status": inv.status.value},
            by=user, invoice_id=inv.id, note=VENDOR_NOTE)
    view = match_candidates(folder, store, today, invoice_id=inv.id, rules=rules)
    view["vendor"] = offer
    view["vendor_undo"] = True
    return view


def undo_vendor(folder: Path, store: Store, today: date, user: str, invoice_id: int,
                rules: Rules | None = None) -> dict[str, Any]:
    """Put the Vendor ID back to blank after *Use This Vendor*, while it is still the one set."""
    from ap.app.edit_service import update_fields

    rules = rules or load_rules()
    inv = store.get_invoice(invoice_id)
    found = store.records(AREA, VENDOR_KIND, key=str(inv.id))
    data = found[-1].data if found else None
    if not data or data.get("state") != "set" or (inv.vendor_id or "").strip() != data["vendor_id"]:
        raise SapDataProblem("There is no vendor from Match to undo for this invoice.",
                             "nothing_to_undo")
    if inv.status not in OPEN:
        raise SapDataProblem(f"This invoice is {inv.status.value}, so Match only shows it.",
                             "read_only")
    if inv.status.value != data.get("status"):
        raise SapDataProblem(f"This invoice is {inv.status.value} now, not {data.get('status')} "
                             f"as when the vendor was taken, so it can no longer be undone here. "
                             f"Undo the pick first, or change the vendor ID on the invoice page.",
                             "moved_on")
    with store.transaction():
        update_fields(store, inv.id, {"vendor_id": ""}, by=user,
                      company_codes=[c.code for c in rules.companies.company],
                      note=VENDOR_UNDO_NOTE)
        vendor_changed(store, inv.id)
        # A blank vendor ID never stands as Ready to Record, however the status got there
        # (Ready, Pending, Ready again; or Ready by hand): back to Pending until worked out again.
        after_edit(store, inv.id, user, note=VENDOR_UNDO_NOTE)
        store.add_record(AREA, VENDOR_KIND, str(inv.id), {**data, "state": "undone"},
                         by=user, invoice_id=inv.id, note=VENDOR_UNDO_NOTE)
    return match_candidates(folder, store, today, invoice_id=inv.id, rules=rules)


def _live(store: Store, today: date, inv: Invoice, picks: Picks, exports: ExportSet,
          rules: Rules, as_of: str | None) -> dict[str, Any]:
    if inv.status not in OPEN:
        return _empty_check(f"This invoice is {inv.status.value}, so Match only shows it.")
    if not picks.lines:
        return _empty_check("Tick the PO line or lines this invoice is for. The answer is "
                            "worked out on the PO's open GR (Delivered − Invoiced); a goods "
                            "receipt ticked records which GR it is for.")
    try:
        _pos, lines, _receipts = _checked_picks(inv, picks, exports, rules)
    except SapDataProblem as exc:
        return _empty_check(str(exc), problem=True)
    run, outcome = _trial(store, _with_lines(inv, lines), exports, rules, today)
    named, _prs = _invoice_pos(inv, rules.matching)  # the POs named on the invoice, as the button
    offered = _vendor_offer(inv, named, _summaries(exports.po_lines)) is not None
    return _check(run, outcome, as_of, vendor_blank=not (inv.vendor_id or "").strip(),
                  offered=offered)


def match_check(folder: Path, store: Store, today: date, *, invoice_id: int | None = None,
                draft: Draft | None = None, picks: Picks, rules: Rules | None = None
                ) -> dict[str, Any]:
    """The live check for what is ticked, from the engine, without saving anything."""
    rules = rules or load_rules()
    inv = _target(store, today, invoice_id, draft)
    exports, why = exports_of_last_load(folder, store, rules)
    if exports is None:
        return _empty_check(why or "")
    return _live(store, today, inv, picks, exports, rules, (last_load(store) or {}).get("as_of"))


def _rework(store: Store, exports: ExportSet, rules: Rules, today: date,
            skip: int | None = None) -> dict[str, Any] | None:
    """Work the whole record out again and make every open invoice agree with it (except
    ``skip``, the invoice just picked, whose status the pick has set from the same engine), as a
    load and Use These Lines do: a pick can change who gets a PO's open GR first, and an
    invoice may reach the PO through its requisition. None when the exports are not today's."""
    run = work_out(store.list_invoices(), exports, rules.companies, rules.matching, today)
    if not run.fresh:
        return None
    mine = {iid: res for iid, res in run.results.items() if iid != skip}
    last = last_load(store) or {}
    changed = apply_run(store, FlagRun(fresh=True, results=mine), as_of=last.get("as_of"))
    return {"became_ready": changed["became_ready"], "back_to_pending": changed["back_to_pending"]}


def _by_hand(store: Store, inv: Invoice) -> bool:
    """Whether the invoice's present status was set by hand (its last status change)."""
    from ap.app.status_service import HAND

    last = [h for h in store.history(inv.id) if h.action.value == "status"]
    return bool(last) and (last[-1].note or "").startswith(HAND)


def match_pick(folder: Path, store: Store, today: date, user: str, invoice_id: int,
               picks: Picks, rules: Rules | None = None) -> dict[str, Any]:
    """*Use This Match*: the picked POs become the invoice's lines; if the engine says the GR
    covers the invoice it becomes Ready to Record (by ``user``, note ``READY_NOTE``), else it
    stays (or goes back to) Pending with the reason. Other open invoices on the same POs are
    worked out again. Recorded, Paid and Void are refused; so is a pick without exports."""
    rules = rules or load_rules()
    inv = store.get_invoice(invoice_id)
    if inv.status not in OPEN:
        raise SapDataProblem(f"This invoice is {inv.status.value}, so Match only shows it.",
                             "read_only")
    exports, why = exports_of_last_load(folder, store, rules)
    if exports is None:
        raise SapDataProblem(why or "No SAP exports are loaded.", "no_exports")
    pos, lines, receipts = _checked_picks(inv, picks, exports, rules)
    before = {**_state_of(inv), "by_hand": _by_hand(store, inv)}
    as_of = (last_load(store) or {}).get("as_of")
    words: list[str]
    why = ""
    others: dict[str, Any] | None = None
    recomputed = False
    with store.transaction():
        store.set_lines(inv.id, lines, by=user, note=PICK_NOTE)
        cell = " / ".join(pos)
        if (inv.pr_po or "").strip() != cell:
            store.update_invoice(inv.id, {"pr_po": cell}, by=user, note=PICK_NOTE)
        run = work_out(store.list_invoices(), exports, rules.companies, rules.matching, today) \
            if exports.is_fresh(today) else None
        outcome = run.results.get(inv.id) if run is not None and run.fresh else None
        if run is not None and outcome is not None:
            recomputed = True
            now = store.get_invoice(inv.id)
            when = f" (SAP exports of {as_of})" if as_of else ""
            if _plain_flags(now.flags) != _plain_flags(outcome.all_flags):
                store.set_flags(inv.id, outcome.all_flags, by=PROGRAM,
                                note=f"Worked out in Match{when}")
            named, _prs = _invoice_pos(now, rules.matching)
            offered = _vendor_offer(now, named, _summaries(exports.po_lines)) is not None
            checked = _check(run, outcome, as_of, vendor_blank=not (inv.vendor_id or "").strip(),
                             offered=offered)
            words = [w for w in checked["words"] if not w.startswith("Use This Match")]
            why = checked["why"]
            if outcome.ready:
                if now.status != Status.READY:
                    store.set_status(inv.id, Status.READY, by=user, note=READY_NOTE)
            elif now.status == Status.READY:
                why_not = next((f.note for f in outcome.all_flags if f.note), "") or ""
                store.set_status(inv.id, Status.PENDING, by=user,
                                 note=f"Pending after Match: {why_not}".rstrip(": "))
            others = _rework(store, exports, rules, today, skip=inv.id)
        else:
            after_edit(store, inv.id, user)
            when = f" of {as_of}" if as_of else ""
            words = [f"The lines are set. The SAP exports{when} are not today's, so AP did not "
                     f"check the GR and it stays Pending. Load today's exports, or mark it Ready "
                     f"to Record by hand."]
            why = f"the SAP exports{when} are not today's"
        after = store.get_invoice(inv.id)
        store.add_record(AREA, MATCH_KIND, str(inv.id), {
            "state": "picked", "before": before,
            "after": {"lines": _plain_lines(after), "pr_po": after.pr_po,
                      "status": after.status.value},
            "picks": {"lines": [list(p) for p in picks.lines],
                      "receipts": [[r["po"], r["ref"]] for r in receipts],
                      "amounts": {po: _text(ln.amount) for po, ln in zip(pos, lines, strict=True)}
                      if len(pos) > 1 else {}},
            "receipts": receipts, "others": others,
        }, by=user, invoice_id=inv.id, note=PICK_NOTE)
    view = match_candidates(folder, store, today, invoice_id=inv.id, rules=rules)
    view["result"] = {"status": after.status.value, "ready": after.status == Status.READY,
                      "words": words, "why": why, "others": others, "recomputed": recomputed}
    return view


def match_undo(folder: Path, store: Store, today: date, user: str, invoice_id: int,
               rules: Rules | None = None) -> dict[str, Any]:
    """Put back the lines and PR/PO the last pick changed, then work the invoice (and every
    other open invoice) out again with the engine: its status follows from the calculation, as
    after a load, except a Ready to Record a person had set by hand, which is set again by hand.
    Without today's exports it goes (or stays) Pending. Refused when the invoice has moved on
    since the pick (other lines, another status)."""
    rules = rules or load_rules()
    inv = store.get_invoice(invoice_id)
    data = _latest_pick(store, inv.id)
    if not data or data.get("state") != "picked":
        raise SapDataProblem("There is no Match pick to undo for this invoice.",
                             "nothing_to_undo")
    if not _undo_open(store, inv):
        raise SapDataProblem(f"This invoice has changed since the pick (it is "
                             f"{inv.status.value} now), so the pick can no longer be undone "
                             f"here.", "moved_on")
    before = data["before"]
    others = None
    with store.transaction():
        store.set_lines(inv.id, [LineFields(**ln) for ln in before["lines"]], by=user,
                        note=UNDO_NOTE)
        if inv.pr_po != before["pr_po"]:
            store.update_invoice(inv.id, {"pr_po": before["pr_po"]}, by=user, note=UNDO_NOTE)
        # Never the old flags or status copied back: the record may have moved on since (a
        # newer load, an older invoice now taking the GR). The flags a person or the import
        # raised stay as they are now; the rest, and the status, the engine works out again.
        now = store.get_invoice(inv.id)
        kept = list(kept_flags(now.flags))
        if _plain_flags(now.flags) != _plain_flags(kept):
            store.set_flags(inv.id, kept, by=user, note=UNDO_NOTE)
        exports, _why = exports_of_last_load(folder, store, rules)
        if exports is not None and exports.is_fresh(today):
            others = _rework(store, exports, rules, today)
        if others is None:  # no GR call possible: never Ready by the calculation
            after_edit(store, inv.id, user)
        now = store.get_invoice(inv.id)
        if before["status"] == Status.READY.value and before.get("by_hand") \
                and now.status != Status.READY:
            from ap.app.status_service import HAND

            store.set_status(inv.id, Status.READY, by=user,
                             note=f"{HAND}: put back by {UNDO_NOTE}")
        store.add_record(AREA, MATCH_KIND, str(inv.id),
                         {**data, "state": "undone", "undo_others": others},
                         by=user, invoice_id=inv.id, note=UNDO_NOTE)
    view = match_candidates(folder, store, today, invoice_id=inv.id, rules=rules)
    view["result"] = {"status": store.get_invoice(inv.id).status.value, "others": others}
    return view
