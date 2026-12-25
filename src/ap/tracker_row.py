"""The tracker's row of a new invoice, as text with tabs to paste under its last row.

From Date Received to Paid By, in the order of the tracker's columns, found by heading. The table
of the workbook says which columns are formulas: nothing at or past the first one is ever in it.
What Excel would turn into something else (``10-2026`` into a date, ``0042`` into 42) is not.
"""

from __future__ import annotations

import re
import zipfile
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any
from xml.etree import ElementTree

from ap.engine.notation import candidate_notation, parse_prpo
from ap.engine.util import as_date, cell_text
from ap.errors import APError
from ap.headings import headings
from ap.model import M

if TYPE_CHECKING:
    from ap.new_invoices import Known

FIRST, LAST = "Date Received", "Paid By"
NUMBER = "Invoice #"
FILLED = (
    FIRST, "Company", "Vendor ID", "Vendor Name", NUMBER, "Invoice Date", "Currency", "Tax",
    "GST", "QST", "Amount", "Description", "Requestor", "PR/PO", "GR", "Recorder", "GL",
    "WBS/Cost Center", "Passthrough",
)  # fmt: skip
LATEST = 30  # rows that say who records invoices now
SOME = 5  # earlier invoices of a vendor that say its GL
CLIENT = "1391"  # the company that bills some invoices on to a client
BEFORE = "From the vendor’s earlier invoices"

_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_MONTH = (
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|"
    r"sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
)
_OTHER = [
    re.compile(p, re.I)
    for p in (
        r"[(\s$€£]*[\d,]*\d[\d,]*\.?\d*(?:E[+-]?\d+)?[)%\s-]*",  # a number, a percentage
        r"[(\s$€£]*\.\d+(?:E[+-]?\d+)?[)%\s-]*",
        rf"(?:\d{{1,4}}[\s/.,-]*)?{_MONTH}\.?[\s/.,-]*\d{{1,4}}(?:[\s/.,-]+\d{{2,4}})?",
        rf"\d{{1,4}}[\s/.,-]*{_MONTH}\.?",
        r"\d{1,4}(?::\d{1,2}){1,2}(?:\.\d+)?\s*(?:[ap]m?)?|\d{1,2}\s*[ap]m?",  # a time
        r"\d+\s+\d+/\d+",  # 1 1/2
        r"\d{1,4}\s*[-/.]\s*\d{1,2}\s*[-/.]\s*\d{1,4}(?:\s+\d.*)?",
        r"true|false",
    )
]
_TWO = re.compile(r"(\d{1,4})\s*[-/]\s*(\d{1,4})")


class Cell(M):
    heading: str
    value: str
    note: str = ""


class TrackerRow(M):
    cells: list[Cell] = []  # those that are not empty, for the page
    text: str = ""  # what is copied
    number: str = ""  # the invoice number, when Excel would change it: it is not in ``text``
    notes: list[str] = []


@dataclass(frozen=True)
class Columns:
    names: list[str]  # from the first to the last one that is copied


def excel_changes(text: str) -> bool:
    """Excel would store this text as something else: a formula, a number that looks different, a
    date, a time. In doubt, yes."""
    text = text.strip()
    if not text:
        return False
    if text[0] in "=+-@'":
        return True
    if re.fullmatch(r"\d{1,15}", text):
        return len(text) > 1 and text[0] == "0"
    if any(p.fullmatch(text) for p in _OTHER):
        return True
    if m := _TWO.fullmatch(text):  # a day and a month, or a month and a year
        a, b = int(m[1]), int(m[2])
        return any(1 <= x <= 12 and (y <= 99 or y >= 1900) for x, y in ((a, b), (b, a)))
    return False


# -- the tracker's columns -------------------------------------------------------------------------
def read_columns(tracker: Path) -> Columns:
    """What the table of the invoices says about its columns."""
    try:
        with zipfile.ZipFile(tracker) as book:
            tables = [
                ElementTree.fromstring(book.read(n)) for n in book.namelist()
                if re.fullmatch(r"xl/tables/[^/]+\.xml", n)
            ]  # fmt: skip
    except (OSError, KeyError, zipfile.BadZipFile, ElementTree.ParseError) as exc:
        raise APError("no_table", "The tracker could not be read. Refresh, then try again.") \
            from exc  # fmt: skip
    for table in tables:
        columns = list(table.iter(f"{_NS}tableColumn"))
        names = headings((_plain(c.get("name", "")) for c in columns), (*FILLED, LAST))
        if {NUMBER, "PR/PO"} <= set(names):
            formulas = [n for c, n in zip(columns, names, strict=True)
                        if c.find(f"{_NS}calculatedColumnFormula") is not None]  # fmt: skip
            return check_columns(names, formulas)
    raise APError("no_table", "The invoices in the tracker are not an Excel table any more, so AP "
                  "cannot tell its formulas apart and does not copy the row.")  # fmt: skip


def _plain(name: str) -> str:
    """A line break in a heading is written as ``_x000a_``."""
    return re.sub(r"_x([0-9A-Fa-f]{4})_", lambda m: chr(int(m[1], 16)), name)


def check_columns(names: list[str], formulas: Iterable[str]) -> Columns:
    twice = next((n for n in (*FILLED, LAST) if names.count(n) > 1), "")
    if twice:
        raise APError("columns", f"The tracker has two columns named {twice}. Rename "
                       "or remove one.")  # fmt: skip
    for name in (FIRST, NUMBER, LAST):
        if name not in names:
            raise APError("columns", f"The tracker has no column named {name}.")
    at, end = names.index(FIRST), names.index(LAST)
    if at > end:
        raise APError("columns", f"The column {LAST} of the tracker is before {FIRST}.")
    formulas = set(formulas)
    if bad := next((n for n in names[at : end + 1] if n in formulas), ""):
        raise APError("formula", f"The column {bad} of the tracker is a formula now. AP does not "
                      "copy the row, because pasting would replace the formula.")  # fmt: skip
    return Columns(names[at : end + 1])


# -- one row ---------------------------------------------------------------------------------------
def recorder(known: Known) -> str:
    """Who records invoices, as the newest rows of the tracker say."""
    said = [n for r in known.rows if (n := _text(r, "Recorder"))][-LATEST:]
    return Counter(said).most_common(1)[0][0] if said else ""


def _text(row: Mapping[str, Any], name: str) -> str:
    return " ".join(cell_text(row.get(name)).split())


def make_row(values: Mapping[str, Any], known: Known, columns: Columns) -> TrackerRow:
    """``values``: the fields as they were when the invoice was saved."""

    def said(name: str) -> str:
        return " ".join(str(values.get(name) or "").split())

    def day(name: str) -> str:
        d = as_date(values.get(name))
        return f"{d:%m/%d/%Y}" if d else ""

    def money(name: str) -> str:
        v = values.get(name)
        return f"{v:.2f}" if isinstance(v, int | float) and not isinstance(v, bool) else ""

    code, notes = said("company")[:4], []
    prpo = said("prpo")
    no_po = parse_prpo(prpo).kind == "na" if prpo else False
    vendors = known.named(said("vendor"), said("vendor_id"))
    before = [r for v in vendors for r in known.before.get(v, []) if str(r.get("_cc")) == code]
    out = {
        FIRST: day("received"),
        "Company": known.companies.get(code, said("company")),
        "Vendor ID": said("vendor_id"),
        "Vendor Name": said("vendor"),
        NUMBER: said("number"),
        "Invoice Date": day("invoice_date"),
        "Currency": said("currency"),
        "Tax": money("tax"),
        "GST": money("gst"),
        "QST": money("qst"),
        "Amount": money("amount"),
        "Description": said("description"),
        "Requestor": said("requestor"),
        "PR/PO": "N/A" if no_po else prpo,
        "GR": "N/A" if no_po else "No",
        "Recorder": recorder(known),
        "Passthrough": "No",
    }
    why: dict[str, str] = {}
    if code == CLIENT and any(_text(r, "Passthrough").casefold() == "yes" for r in before):
        out["Passthrough"] = ""
        notes.append("Earlier invoices of this vendor were passthrough. Enter Passthrough in the "
                     "tracker.")  # fmt: skip
    if no_po:
        same = [r for r in before if parse_prpo(r.get("PR/PO")).kind == "na"][-SOME:]
        for name in ("GL", "WBS/Cost Center"):
            found = {_text(r, name) for r in same}
            if len(found) == 1 and (one := found.pop()):
                out[name], why[name] = one, BEFORE
    missing = [n for n, v in out.items() if v and n not in columns.names]
    if missing:
        raise APError("columns", f"The tracker has no column named {missing[0]}.")
    number = out[NUMBER] if excel_changes(out[NUMBER]) else ""
    return TrackerRow(
        cells=[Cell(heading=n, value=out[n], note=why.get(n, "")) for n in columns.names
               if out.get(n)],
        text="\t".join(_cell(n, "" if n == NUMBER and number else out.get(n, ""))
                       for n in columns.names),
        number=number, notes=notes,
    )  # fmt: skip


PLAIN = {FIRST, "Invoice Date", "Tax", "GST", "QST", "Amount"}  # Excel reads these as they are


def _cell(name: str, text: str) -> str:
    if name not in PLAIN and excel_changes(text):
        text = "'" + text  # Excel's own mark for text: never a formula, never a date
    return '"' + text.replace('"', '""') + '"' if text.startswith('"') else text


# -- what can be selected --------------------------------------------------------------------------
def choices(known: Known) -> dict[str, Any]:
    """For the pickers: the vendors, the people and the POs and PRs that can still be used."""
    vendors = {v for some in known.alias.values() for v in some}
    pos = []
    for ref in (*known.po, *known.pr):
        f = known.facts(ref)
        if f is None or f.ref != ref:  # a PR that is a PO now
            continue
        pos.append({
            "ref": ref, "value": candidate_notation(f.kind, ref, f.status), "kind": f.kind,
            "vendor": f.vendor.name, "vendor_id": f.vendor.id,
            "company": f.company, "text": f.text, "left": f.left, "currency": f.currency,
            "people": ", ".join(p for p in f.people if p), "usable": f.usable, "status": f.status,
        })  # fmt: skip
    return {
        "vendors": sorted(({"name": v.name, "id": v.id} for v in vendors),
                          key=lambda x: (x["name"].casefold(), x["id"])),
        "people": sorted(known.people, key=str.casefold),
        "pos": pos,
    }  # fmt: skip
