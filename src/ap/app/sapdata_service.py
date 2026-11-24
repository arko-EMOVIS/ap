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
from ap.flags import OPEN, FlagRun, InvoiceFlags, amount_text, exact_text, work_out
from ap.io.export_files import find_export_files, find_vendor_items_files, load_vendor_items
from ap.io.files import FileBusyError
from ap.io.store import PROGRAM, Store
from ap.io.tables import Table, TableError, read_table
from ap.match_rules import MatchResult, PoMatch, gr_amount, parse_pr_po
from ap.posted import find_posted
from ap.record import FLAG_LABELS, FlagCode, FlagFields, Invoice, LineFields, Status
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
