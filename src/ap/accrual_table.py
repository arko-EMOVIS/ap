"""The accrual as a table: one line for each coding of each ticked invoice. For the clipboard, and
for Excel (``ap.export``). The two always have the same lines.

An invoice's amount is on its first line only, so that its column adds up as *To Accrue* does.
"""

from __future__ import annotations

import html
from datetime import date

from ap.accrual_model import Accrual, AccrualLine, AccrualRow, Source

HEADS = [
    "Company", "Vendor ID", "Vendor", "Invoice #", "Invoice Date", "Currency", "Amount",
    "To Accrue", "Description", "PR/PO", "GL", "WBS/Cost Center", "Match", "Source",
]  # fmt: skip
MONEY = ("Amount", "To Accrue")
SOURCES: dict[Source, str] = {
    "you": "Entered in AP", "tracker": "Tracker", "po": "PO", "pr": "PR",
    "earlier": "Earlier Accrual", "suggested": "Suggested", "vendor": "Earlier Invoices",
    "settings": "Settings",
}  # fmt: skip
CENT = 0.005
Cell = str | float | date | None


def source_of(line: AccrualLine) -> str:
    """Where its coding came from, with the PO or PR."""
    if line.source is None:
        return ""
    ref = next((o.ref for o in line.options if o.coding == line.coding), "")
    name = SOURCES[line.source]
    if line.source == "suggested" and ref:
        name = f"Suggested {'PO' if ref.startswith('45') else 'PR'}"
    return f"{name} {ref}" if ref and line.source in ("po", "pr", "suggested") else name


def _lines(row: AccrualRow) -> list[AccrualLine]:
    """Not the parts of which nothing is left."""
    return [x for x in row.lines if abs(x.amount) >= CENT] or row.lines[:1]


def table(accrual: Accrual) -> list[list[Cell]]:
    out: list[list[Cell]] = []
    for r in accrual.rows:
        if not r.on:
            continue
        for n, x in enumerate(_lines(r)):
            c = x.coding
            what = ", ".join(t for t in (r.description, x.label) if t)
            out.append([
                r.company, r.vendor_id, r.vendor, r.number, r.invoice_date, r.currency,
                None if n else r.amount, x.amount, what, r.prpo, c.gl if c else "",
                (c.wbs or c.cost_center) if c else "", x.match, source_of(x),
            ])  # fmt: skip
    return out


def uncoded(rows: list[list[Cell]]) -> int:
    """How many of its lines have no GL."""
    return sum(not r[HEADS.index("GL")] for r in rows)


# -- the clipboard -----------------------------------------------------------------------------
def _plain(value: Cell) -> str:
    if value is None:
        return ""
    if isinstance(value, float | int):
        return f"{value:.2f}"
    if isinstance(value, date):
        return f"{value:%m/%d/%Y}"
    text = " ".join(value.split())  # a tab or a line break would start another cell
    text = f"'{text}" if text[:1] in tuple("=+-@'") else text
    # Excel takes all up to the next quote as one cell, over tabs and lines
    return '"' + text.replace('"', '""') + '"' if '"' in text else text


def as_text(rows: list[list[Cell]]) -> str:
    return "\r\n".join("\t".join(_plain(v) for v in r) for r in [HEADS, *rows])


def as_html(rows: list[list[Cell]]) -> str:
    """The same for Excel, which takes this one first: here a text can be marked as text, so an
    invoice number never becomes a date and nothing becomes a formula."""

    def cell(value: Cell) -> str:
        if isinstance(value, float | int):
            return f"<td style=\"mso-number-format:'\\#\\,\\#\\#0\\.00'\">{value:.2f}</td>"
        if isinstance(value, date):
            return f"<td style=\"mso-number-format:'mm\\/dd\\/yyyy'\">{value:%m/%d/%Y}</td>"
        text = html.escape(" ".join((value or "").split()))
        return f"<td style=\"mso-number-format:'\\@'\">{text}</td>"

    body = "".join(f"<tr>{''.join(cell(v) for v in r)}</tr>" for r in [HEADS, *rows])
    return f"<table>{body}</table>"
