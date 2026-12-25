"""Reads the tracker and the four SAP exports (never writes them) into plain records.

What was read is kept in memory by path, time and size, because reading Excel takes most of a
refresh. The kept records are never changed: a run copies the PO facts it adjusts.
"""

from __future__ import annotations

import datetime as dt
import re
import threading
import warnings
import zipfile
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from ap.headings import headings

from .notation import parse_prpo
from .util import (
    CENT,
    STATUSES,
    EngineError,
    as_date,
    blank,
    cell_text,
    company_code,
    currency,
    is_nameless,
    is_po,
    money,
    norm_ref,
    odd_tax,
    read_money,
    sap_user,
    total,
    typed_amount,
    unique,
)

OUR_COMPANIES = {1279, 1280, 1320, 1391}
PLANT_TO_COMPANY = {2791: 1279, 2801: 1280, 3201: 1320, 3911: 1391}
USABLE_PO_STATUS = {"approved", "without release strategy"}
VENDOR_SETUP = "Vendor Setup"  # the vendor is not in SAP yet, so the invoice cannot be recorded
WAITING = ("Pending", "Ready to Record", VENDOR_SETUP)  # the statuses of what is not recorded

EXPORTS = {
    "po": "Purchase Order list",
    "md": "Material Documents",
    "rtp": "Requisition to Procurement",
    "mp": "Minor Purchasing",
}
_NEEDED = {
    "po": [
        "Purchase Order",
        "Purchasing Document",
        "Company Code",
        "Supplier",
        "Vendor Name",
        "Status of document",
        "Net Order Value",
        "Delivered amount",
        "Invoiced amount",
        "Amount to deliver",
        "Amount to invoice",
        "Currency",
        "Receptor",
        "Short Text",
    ],
    "md": [
        "Purchase order",
        "Pos.",
        "Plant",
        "Mov. Type",
        "Amount DC",
        "Document currency",
        "Posting Date",
        "Entry Date",
        "Reference",
        "Material Document",
        "User Name",
    ],
    "rtp": [
        "Purchase Requisition / Pos",
        "Purchase Order",
        "Status of document",
        "Company Code",
        "Created By",
        "Short Text",
        "Total value",
        "Currency",
        "Supplier",
        "Vendor Name",
    ],
}
_NEEDED["mp"] = _NEEDED["rtp"]
_ALSO = {  # read when they are there
    "po": ["WBS Element", "Cost Center", "G/L Account", "Delivery Date"],
    "md": ["Short Text"],
    "rtp": ["WBS element", "Delivery Date", "Cost Center", "G/L Account"],
}
_ALSO["mp"] = _ALSO["rtp"]
_SPARE = {"rtp": ["Cost Center", "G/L Account"]}  # there twice: neither is read, nothing stops
_SPARE["mp"] = _SPARE["rtp"]
_AMOUNTS = {
    "po": [
        "Net Order Value", "Delivered amount", "Invoiced amount", "Amount to deliver",
        "Amount to invoice",
    ],
    "md": ["Amount DC"],
    "rtp": ["Total value"],
}  # fmt: skip
_AMOUNTS["mp"] = _AMOUNTS["rtp"]
# text that pandas reads as an empty cell. In an amount it is not empty: it is no number
_AS_EMPTY = [
    "#N/A", "#N/A N/A", "#NA", "-1.#IND", "-1.#QNAN", "-NaN", "-nan", "1.#IND", "1.#QNAN", "<NA>",
    "N/A", "NA", "NULL", "NaN", "None", "n/a", "nan", "null",
    "#REF!", "#VALUE!", "#NAME?", "#DIV/0!", "#NUM!", "#NULL!",
]  # fmt: skip


# -- one read per file version --------------------
_KEPT: dict[tuple, object] = {}
_LOCK = threading.Lock()
_KEEP = 12


def _kept(kind: str, paths: list[Path], make: Callable[[], object]):
    try:
        stats = [p.stat() for p in paths]
    except OSError as e:
        raise EngineError(f"{paths[0].name} could not be opened. Is the folder synced?") from e
    key = (kind, *((str(p), s.st_mtime_ns, s.st_size) for p, s in zip(paths, stats, strict=True)))
    with _LOCK:
        if key in _KEPT:
            _KEPT[key] = _KEPT.pop(key)  # the most recent last
            return _KEPT[key]
    value = make()
    with _LOCK:
        _KEPT[key] = value
        while len(_KEPT) > _KEEP:
            _KEPT.pop(next(iter(_KEPT)))
    return value


# -- the SAP exports --------------------
_FOLDER_DATE = re.compile(r"(\d{1,2})[ ._-](\d{1,2})[ ._-](\d{4})")


def folder_date(name: str) -> dt.date | None:
    m = _FOLDER_DATE.search(name)
    try:
        return dt.date(int(m.group(3)), int(m.group(1)), int(m.group(2))) if m else None
    except ValueError:
        return None


def export_date(path: Path) -> dt.date | None:
    """The date in the file's name, or in its folder's ('12 9 2026')."""
    m = re.search(r"(\d{2})-(\d{2})-(\d{4})", path.name)
    if m:
        try:
            return dt.date(int(m.group(3)), int(m.group(1)), int(m.group(2)))
        except ValueError:
            pass
    return folder_date(path.parent.name)


def _which(path: Path) -> str | None:
    name = path.name.lower().replace("_", " ")
    if name.startswith("~$") or path.suffix.lower() not in (".xlsx", ".xls"):
        return None
    return next((k for k, label in EXPORTS.items() if label.lower() in name), None)


def find_exports(where: str | Path) -> dict[str, Path]:
    """The four files in ``where``, or in the newest of its dated subfolders."""
    root = Path(where)
    try:
        inside = list(root.iterdir()) if root.is_dir() else []
        files = [p for p in inside if _which(p)]
        if not files:
            dated = [p for p in inside if folder_date(p.name) and p.is_dir()]
            if dated:
                root = max(dated, key=lambda p: folder_date(p.name))
                files = [p for p in root.iterdir() if _which(p)]
        found: dict[str, Path] = {}
        for p in files:
            k = _which(p)
            if k not in found or p.stat().st_mtime > found[k].stat().st_mtime:
                found[k] = p
    except OSError as e:
        raise EngineError(f"The folder {root.name} could not be read. Is it synced?") from e
    missing = [label for k, label in EXPORTS.items() if k not in found]
    if missing:
        raise EngineError(f"SAP exports missing in the folder {root.name}: {', '.join(missing)}.")
    return found


def _keep_errors(book: pd.ExcelFile) -> None:
    """pandas reads a cell that holds an Excel error as an empty one. This reads it as its text."""
    reader = book._reader
    convert = reader._convert_cell

    def one(cell):
        return str(cell.value) if getattr(cell, "data_type", "") == "e" else convert(cell)

    reader._convert_cell = one


def _frame(kind: str, path: Path) -> pd.DataFrame:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            with pd.ExcelFile(path, engine="openpyxl") as book:
                _keep_errors(book)
                typed = [str(c) for c in book.parse(nrows=0).columns]
                names = headings(typed, _NEEDED[kind] + _ALSO[kind])
                amounts = [t for t, n in zip(typed, names, strict=True) if n in _AMOUNTS[kind]]
                empty = {t: [""] if t in amounts else ["", *_AS_EMPTY] for t in typed}
                as_typed = dict.fromkeys(amounts, object)
                df = book.parse(na_values=empty, keep_default_na=False, dtype=as_typed)
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as e:
        raise EngineError(
            f"{path.name} could not be read. It may still be downloading or syncing."
        ) from e
    unsure = {c for c in _SPARE.get(kind, []) if names.count(c) > 1}
    names = [f"{c} {n}" if c in unsure else c for n, c in enumerate(names)]
    df.columns = names
    gone = [c for c in _NEEDED[kind] if c not in names]
    if gone:
        raise EngineError(f"{path.name} has no column named {', '.join(gone)}.")
    twice = [c for c in _NEEDED[kind] + _ALSO[kind] if names.count(c) > 1]
    if twice:
        raise EngineError(f"{path.name} has two columns named {twice[0]}.")
    _read_amounts(kind, df)
    return df.drop_duplicates()


def _read_amounts(kind: str, df: pd.DataFrame) -> None:
    """Amounts typed as text become numbers. One that is no number refuses the file, when it is on
    a line that AP reads: as 0 it could make a GR look open, or gone."""
    currencies = df["Document currency" if kind == "md" else "Currency"].map(currency).tolist()
    for column in _AMOUNTS[kind]:
        values = df[column].tolist()
        for n, v in enumerate(values):
            if blank(v) or (isinstance(v, int | float) and not isinstance(v, bool)):
                continue
            text = v.strip() if isinstance(v, str) else str(v)
            values[n] = typed_amount(text, currencies[n]) if isinstance(v, str) else None
            if values[n] is None and text and _is_read(kind, df.iloc[n]):
                raise EngineError(
                    f"The SAP export “{EXPORTS[kind]}” was not used: “{text[:40]}” in the column "
                    f"{column}, row {n + 2}, is not a number. Download it again, then refresh."
                )
        df[column] = pd.Series(values, index=df.index, dtype=float)


def _is_read(kind: str, r) -> bool:
    if kind == "md":
        return bool(_number(r["Purchase order"]))
    return _int(r["Company Code"]) in OUR_COMPANIES


@dataclass
class Receipt:
    """One Material Documents line: a GR (101), or a reversal (102, a negative amount)."""

    po: str
    line: str
    company: int | None  # None: a plant that is not ours
    plant: int
    doc: str
    reference: str
    date: dt.date | None
    entered: dt.date | None
    movement: int
    amount: float
    currency: str
    user: str
    text: str


@dataclass
class Exports:
    files: dict[str, Path]
    file_dates: dict[str, dt.date | None]
    md_latest: dt.date | None
    po: dict[str, dict]
    pr: dict[str, dict]
    receipts: dict[str, list[Receipt]]  # our plants, by PO, in the file's order
    references: list[tuple[str, str, Receipt]]  # every plant: (as typed, letters and digits, line)


def _int(v) -> int:
    try:
        return 0 if blank(v) else int(float(v))
    except (TypeError, ValueError):
        return 0


def _number(v) -> str:
    n = _int(v)
    return str(n) if n else ""


def _load_receipts(df: pd.DataFrame):
    by_po: dict[str, list[Receipt]] = defaultdict(list)
    refs = []
    for r in df.to_dict("records"):
        po = _number(r["Purchase order"])
        if not po:
            continue
        plant = _int(r["Plant"])
        x = Receipt(
            po=po,
            line=str(_int(r["Pos."]) * 10),
            company=PLANT_TO_COMPANY.get(plant),
            plant=plant,
            doc=cell_text(r["Material Document"]),
            reference=cell_text(r["Reference"]).strip(),
            date=as_date(r["Posting Date"]),
            entered=as_date(r["Entry Date"]) or as_date(r["Posting Date"]),
            movement=_int(r["Mov. Type"]),
            amount=money(r["Amount DC"]),
            currency=currency(r["Document currency"]),
            user=sap_user(r["User Name"]),
            text=cell_text(r.get("Short Text")),
        )
        if x.company:
            by_po[po].append(x)
        if x.reference:
            typed = re.sub(r"[\s\-/._]", "", x.reference.upper())
            refs.append((typed, norm_ref(x.reference), x))
    return dict(by_po), refs


def _index_pos(df: pd.DataFrame, receipts: dict[str, list[Receipt]]) -> dict[str, dict]:
    groups: dict[str, list[dict]] = defaultdict(list)
    for r in df.to_dict("records"):
        num = _number(r["Purchasing Document"])
        if num and _int(r["Company Code"]) in OUR_COMPANIES:
            groups[num].append(r)
    out = {}
    for num in sorted(groups):
        g = groups[num]
        lines = []
        for r in g:
            line = cell_text(r["Purchase Order"]).split("/")[-1].strip()
            n, d, i = (
                money(r[c]) for c in ("Net Order Value", "Delivered amount", "Invoiced amount")
            )
            to_deliver, to_invoice = money(r["Amount to deliver"]), money(r["Amount to invoice"])
            lines.append(
                {
                    "line": int(line) if line.isdigit() else 0,
                    "text": cell_text(r["Short Text"]),
                    "N": n,
                    "D": d,
                    "I": i,
                    # received, not yet invoiced
                    "open_gr": round(min(d - i, to_invoice - to_deliver), 2),
                    # still invoiceable; 0 when SAP closed the line (final invoice)
                    "left": round(min(n - i, to_invoice), 2),
                    "receptor": cell_text(r["Receptor"]),
                    "status": cell_text(r["Status of document"]),
                    "wbs": cell_text(r.get("WBS Element")),
                    "cost_center": cell_text(r.get("Cost Center")),
                    "gl": cell_text(r.get("G/L Account")),
                }
            )
        lines.sort(key=lambda x: x["line"])
        first = g[0]
        got = sorted(receipts.get(num, []), key=lambda x: x.date or dt.date.min)
        last_gr = got[-1].date if got else None
        delivery = max(filter(None, (as_date(r.get("Delivery Date")) for r in g)), default=None)
        bad = [x["status"] for x in lines if x["status"].lower() not in USABLE_PO_STATUS]
        gls = unique(cell_text(r.get("G/L Account")) for r in g)
        out[num] = {
            "po": num,
            "company": _int(first["Company Code"]),
            "supplier": _int(first["Supplier"]),
            "vendor": cell_text(first["Vendor Name"]),
            "currency": currency(first["Currency"]),
            "status": bad[0] if bad else lines[0]["status"],
            "usable": not bad,
            "N": total(x["N"] for x in lines),
            "D": total(x["D"] for x in lines),
            "I": total(x["I"] for x in lines),
            "open_gr": total(max(x["open_gr"], 0) for x in lines),
            "over_inv": total(-x["open_gr"] for x in lines if x["open_gr"] < -CENT),
            "left": total(max(x["left"], 0) for x in lines),
            "over_value": total(max(-x["left"], 0) for x in lines),  # invoiced above its value
            "receptor": ", ".join(unique(x["receptor"] for x in lines if x["receptor"])),
            "texts": "; ".join(unique(x["text"] for x in lines if x["text"]))[:120],
            "last_gr": last_gr,
            "receipts": got,  # oldest first
            "lines": lines,
            "wbs": cell_text(first.get("WBS Element")),
            "cost_center": cell_text(first.get("Cost Center")),
            "gl": ", ".join(x for x in gls if x),
            "delivery": delivery,
            "last_date": max(filter(None, (delivery, last_gr)), default=None),
        }
    return out


def _pr_line(r: dict) -> dict:
    """What a PR's line is coded to, like a PO's line. ``po``: the PO it became."""
    line = cell_text(r["Purchase Requisition / Pos"]).split("/")[-1].strip()
    return {
        "line": int(line) if line.isdigit() else 0,
        "text": cell_text(r["Short Text"]),
        "N": money(r["Total value"]),
        "po": r["_po"],
        "wbs": cell_text(r.get("WBS element")),
        "cost_center": cell_text(r.get("Cost Center")),
        "gl": cell_text(r.get("G/L Account")),
    }


def _index_prs(frames: list[tuple[str, pd.DataFrame]]) -> dict[str, dict]:
    groups: dict[str, list[dict]] = defaultdict(list)
    for source, df in frames:
        for r in df.to_dict("records"):
            num = cell_text(r["Purchase Requisition / Pos"]).split("/")[0].strip()
            if num and _int(r["Company Code"]) in OUR_COMPANIES:
                po = cell_text(r["Purchase Order"]).split("/")[0].strip()
                groups[num].append(r | {"_source": source, "_po": po})
    out = {}
    for num in sorted(groups):
        g = groups[num]
        status = [cell_text(r["Status of document"]) for r in g]
        live = [r for r, s in zip(g, status, strict=True) if s.lower() != "cancelled"]

        def first(col, rows=g):
            return next((r[col] for r in rows if not blank(r[col])), None)

        out[num] = {
            "pr": num,
            "source": g[0]["_source"],
            "company": _int(g[0]["Company Code"]),
            "statuses": unique(status),
            "pos": unique(r["_po"] for r in g if is_po(r["_po"])),
            "unconverted": [r for r in live if not r["_po"]],  # lines that are not a PO yet
            "total": money(sum(money(r["Total value"]) for r in live)),
            "currency": currency(g[0]["Currency"]),
            "vendor": cell_text(first("Vendor Name")),
            "supplier": _int(first("Supplier")) or None,
            "created_by": cell_text(first("Created By")),
            "text": "; ".join(unique(t for r in g if (t := cell_text(r["Short Text"]))))[:120],
            "lines": len(g),
            "coding": sorted(map(_pr_line, live), key=lambda x: x["line"]),
            "wbs": "; ".join(unique(t for r in g if (t := cell_text(r.get("WBS element"))))),
            "delivery": min(
                filter(None, (as_date(r.get("Delivery Date")) for r in g)), default=None
            ),
        }
    return out


def load_exports(where: str | Path) -> Exports:
    files = find_exports(where)

    def make() -> Exports:
        md = _frame("md", files["md"])
        receipts, refs = _load_receipts(md)
        ours = [x for rows in receipts.values() for x in rows]
        dates = [d for x in ours for d in (x.date, x.entered) if d]
        return Exports(
            files=files,
            file_dates={k: export_date(p) for k, p in files.items()},
            md_latest=max(dates, default=None),
            po=_index_pos(_frame("po", files["po"]), receipts),
            pr=_index_prs([(EXPORTS[k], _frame(k, files[k])) for k in ("rtp", "mp")]),
            receipts=receipts,
            references=refs,
        )

    return _kept("exports", [files[k] for k in EXPORTS], make)  # type: ignore[return-value]


# -- the tracker --------------------
TRACKER_SHEET = "AP Invoices"
CLOUD_SHEET = "AWS PO Tracker"  # the side sheet that splits a cloud invoice by account
# without one of these a sure answer could be wrong, so the run stops
_TRACKER_NEEDED = [
    "Company", "Vendor ID", "Vendor Name", "Invoice #", "Amount", "PR/PO", "GR",
    "Invoice Date", "Currency", "Date Recorded", "Payment Date",
]  # fmt: skip
_TAXES = ["GST", "QST"]  # needed too, but for a tracker of US invoices that never had them
# only shown, so no answer depends on them: one that is there twice does not stop the run
_TRACKER_SHOWN = ["Notes", "Tax", "GL", "WBS/Cost Center", "Last Update"]
# without one of these AP works, and says so
_TRACKER_USED = [
    "Date Received", "Requestor", "Description", "Paid By", "Status", "File Name",
    "Service Period", *_TRACKER_SHOWN,
]  # fmt: skip


@dataclass
class Tracker:
    # header -> value, plus _row, _status, _says, _matched, _cell, _cc, _ours, _net
    rows: list[dict]
    letters: dict[str, str]  # header -> column letter
    cloud: dict | None = None
    no_column: list[str] = field(default_factory=list)  # headings AP uses that are not there
    twice: list[str] = field(default_factory=list)  # and those that are there twice, in words
    recorded_on: dict[str, list[dict]] = field(default_factory=dict)  # PO -> recorded rows


def _known_status(text: str) -> str:
    """The cell's status. " pending" is Pending; any other text stays as it is."""
    text = " ".join(text.split())
    return next((s for s in STATUSES if s.upper() == text.upper()), text)


def tracker_status(r: dict) -> str:
    """The tracker's own Status formula. Excel ignores case, so "yes" counts as "Yes"."""
    prpo = cell_text(r.get("PR/PO")).strip().upper()
    gr = cell_text(r.get("GR")).strip().upper()
    if cell_text(r.get("Paid By")).strip().upper() == "N/A":
        return "N/A"
    has_ref = prpo not in ("N/A", "NO", "")
    ok = prpo == "N/A" or (has_ref and gr == "YES")
    if ok and as_date(r.get("Date Recorded")):
        return "Recorded"
    named = cell_text(r.get("Vendor ID")) and cell_text(r.get("Invoice #"))
    if prpo == "N/A" or (ok and named):
        return "Ready to Record"
    return "Pending"


def _status(r: dict, says: str) -> str:
    """The status AP works with. Vendor Setup is for what is not recorded, whatever the tracker
    calls it: with a Date Recorded it never is."""
    if as_date(r.get("Date Recorded")):
        return "Recorded" if says == VENDOR_SETUP else says
    blank = not cell_text(r.get("Vendor ID")).strip()
    return VENDOR_SETUP if says in WAITING and blank else says


def _is_matched(r: dict) -> bool:
    """Ready to Record, or that but for its vendor: a person matched it already."""
    cell = r["_cell"]
    done = cell_text(r.get("GR")).strip().upper() == "YES" and (cell.pos or cell.prs)
    waits = r["_status"] == VENDOR_SETUP and (cell.kind == "na" or bool(done))
    return "Ready to Record" in (r["_status"], r["_says"]) or waits


def net_amount(r: dict) -> float:
    """POs never include GST or QST; US sales tax (the Tax column) stays in. 0 when it is not
    known, as for an amount that cannot be read."""
    if odd_tax(r):
        return 0.0
    return round(money(r.get("Amount")) - money(r.get("GST")) - money(r.get("QST")), 2)


def _letter(i: int) -> str:
    out = ""
    i += 1
    while i:
        i, rest = divmod(i - 1, 26)
        out = chr(65 + rest) + out
    return out


def _may_have_tax(names: list[str], rows: list[tuple[int, tuple]]) -> bool:
    """A tracker without GST and QST columns may have had them: a heading looks like one of them, or
    an invoice is not in USD."""
    if any(re.search(r"GST|QST|HST|TPS|TVQ", h.upper()) for h in names):
        return True
    at = names.index("Currency") if "Currency" in names else None
    typed = {currency(v[at]) for _, v in rows if at is not None and at < len(v)}
    return bool(typed - {"", "USD"})


def _tracker_headings(row) -> list[str]:
    return headings(row, [*_TRACKER_NEEDED, *_TAXES, *_TRACKER_USED])


def make_tracker(header: list, rows: list[tuple[int, tuple]], cloud: dict | None) -> Tracker:
    """``rows`` are (Excel row number, values)."""
    names = [h or f"col{j}" for j, h in enumerate(_tracker_headings(header))]
    gone = [c for c in _TRACKER_NEEDED if c not in names]
    no_tax = [c for c in _TAXES if c not in names]
    if len(no_tax) == 1 or (no_tax and _may_have_tax(names, rows)):
        gone += no_tax
    if gone:
        raise EngineError(f"The tracker has no column named {', '.join(gone)}.")
    twice = []
    for name in (*_TRACKER_NEEDED, *_TAXES, *_TRACKER_USED):
        at = [_letter(j) for j, h in enumerate(names) if h == name]
        if len(at) < 2:
            continue
        many = "two" if len(at) == 2 else len(at)
        said = f"The tracker has {many} columns named {name} ({' and '.join(at)})."
        if name not in _TRACKER_SHOWN:  # nobody knows which one is right
            raise EngineError(f"{said} Rename or remove the extra one.")
        twice.append(f"{said} AP reads column {at[0]}. Rename or remove the extra one.")
        names = [f"col{j}" if h == name and _letter(j) != at[0] else h for j, h in enumerate(names)]
    out = Tracker(
        rows=[], letters={h: _letter(j) for j, h in enumerate(names)}, cloud=cloud, twice=twice
    )
    out.no_column = no_tax + [c for c in _TRACKER_USED if c not in names]
    recorded = defaultdict(list)
    for number, values in rows:
        r = dict(zip(names, values, strict=False))
        if all(r.get(c) in (None, "") for c in ("Vendor Name", "Invoice #", "Amount")):
            continue
        r["_cell"] = parse_prpo(r.get("PR/PO"))
        kept = ("File Name", "Date Recorded", "Invoice Date", "Requestor")
        used = r["_cell"].pos or r["_cell"].prs or any(r.get(c) for c in kept)
        if is_nameless(r) and not used:
            continue
        cached = r.get("Status")  # what the workbook worked out, when it is there
        good = isinstance(cached, str) and cached.strip() and not cached.startswith("#")
        r["_row"] = number
        r["Currency"] = currency(r.get("Currency")) or None
        for tax in ("GST", "QST"):  # one typed as text is the number, when that is certain
            if isinstance(r.get(tax), str) and (
                typed := read_money(r[tax], r["Currency"] or "")
            ) is not None:
                r[tax] = typed
        r["_says"] = _known_status(cached) if good else tracker_status(r)
        r["_status"] = _status(r, r["_says"])
        r["_matched"] = _is_matched(r)
        r["_cc"] = company_code(r.get("Company"))
        r["_ours"] = r["_cc"] in OUR_COMPANIES
        r["_net"] = net_amount(r)
        out.rows.append(r)
        if r["_status"] == "Recorded":
            for po in r["_cell"].pos:
                recorded[po].append(r)
    out.recorded_on = dict(recorded)
    return out


def _cloud_sheet(rows: list[list]) -> dict | None:
    """Rows are cloud accounts (Owner, PO), then a column per month with its amount. Row 1 names
    the invoice above some months; a Total row closes the table."""
    header = rows[1] if len(rows) >= 3 else []
    names = headings(header, ["PO"])
    if "PO" not in names:
        return None
    po_col = names.index("PO")
    months = [
        j for j, h in enumerate(header) if j > po_col and h and not str(h).upper().startswith("GR")
    ]
    items, totals = [], {}
    for r in rows[2:]:
        if r[0] is None:
            continue
        if str(r[0]).strip().lower() == "total":
            totals = {j: money(r[j]) for j in months}
            break
        items.append(r)
    by_invoice = {}
    for j, v in enumerate(rows[0]):
        m = re.search(r"(\d{6,})", cell_text(v))
        if m:
            by_invoice[m.group(1)] = j
    return {
        "items": items,
        "total": totals,
        "by_invoice": by_invoice,
        "po_col": po_col,
        "header": header,
    }


def _sheet_rows(wb, name: str) -> list[list]:
    ws = wb[name]
    ws.reset_dimensions()  # some programs write the wrong size, which would cut the sheet short
    rows = [list(r) for r in ws.iter_rows(values_only=True)]
    width = max((len(r) for r in rows), default=0)
    return [r + [None] * (width - len(r)) for r in rows]


def load_tracker(path: str | Path) -> Tracker:
    p = Path(path)

    def make() -> Tracker:
        import openpyxl

        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                wb = openpyxl.load_workbook(p, data_only=True, read_only=True)
        except (OSError, ValueError, KeyError, zipfile.BadZipFile) as e:
            raise EngineError(
                "The tracker could not be read. It may still be saving or syncing; try again."
            ) from e
        try:
            if TRACKER_SHEET not in wb.sheetnames:
                raise EngineError(f"The tracker has no sheet named {TRACKER_SHEET}.")
            rows = _sheet_rows(wb, TRACKER_SHEET)
            found = (set(_tracker_headings(r)) >= {"Invoice #", "PR/PO"} for r in rows)
            at = next((i for i, yes in enumerate(found) if yes), None)
            if at is None:
                raise EngineError("The tracker's header row (Invoice #, PR/PO) was not found.")
            cloud = (
                _cloud_sheet(_sheet_rows(wb, CLOUD_SHEET)) if CLOUD_SHEET in wb.sheetnames else None
            )
        finally:
            wb.close()
        body = [(at + 2 + k, tuple(r)) for k, r in enumerate(rows[at + 1 :])]
        return make_tracker(rows[at], body, cloud)

    return _kept("tracker", [p], make)  # type: ignore[return-value]
