"""SAP exports as plain data (plan §4.1 #6).

M2, first piece: the shapes the matching works on. The loaders that read the
real PO list, Material Documents, Requisition to Procurement and Minor
Purchasing files come once the exports are in the sandbox; they turn each
file into these models and do the filtering (four companies only, exact
duplicates dropped, freshness).

Amounts are in the PO's own currency. Nothing here does I/O.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from apagent.io.tables import Table
from apagent.money import Money, money_from_cell
from apagent.rules import CompanyRules, ExportFile, ExportRules

Number = Field(min_length=1, max_length=40)


class _Row(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)


class PoLine(_Row):
    """One line of the PO list."""

    company: str = Number  # company code, for example "1391"
    po: str = Number
    item: str = ""
    supplier_id: str = ""
    supplier_name: str = ""
    short_text: str = ""  # cut off at 40 characters in SAP: a hint, not a key
    # None until the export has a currency column (plan §12.1 #16).
    currency: str | None = None
    delivered: Money  # value of goods received
    invoiced: Money  # value already invoiced in SAP
    # The export's "Net Order Value": what was ordered. None when not given.
    net_value: Money | None = None
    # The export's "Amount to invoice" and "Amount to deliver": what is left
    # of the order to invoice and to receive. PoSummary uses them as a second
    # view of the open GR and the funds left (DATA_PROFILE.md).
    to_invoice: Money | None = None
    to_deliver: Money | None = None
    status: str = ""  # the export's "Status of document"
    delivery_date: date | None = None
    receptor: str = ""
    cost_center: str = ""
    gl_account: str = ""
    wbs: str = ""


class GrLine(_Row):
    """One goods-receipt line of Material Documents."""

    company: str = Number
    po: str = Number
    item: str = ""
    # The export's "Pos.": seems to be the PO item divided by 10; not relied on.
    pos: int | None = None
    material_document: str = ""
    posting_date: date | None = None
    movement_type: str = ""  # 101 = goods receipt, 102 = its reversal (negative)
    amount: Money  # in the document currency
    currency: str | None = None
    # Holds an invoice number on only about 29% of lines (plan §2.3).
    reference: str = ""


class PrConversion(_Row):
    """A requisition and the PO it became (Requisition to Procurement, Minor Purchasing)."""

    company: str = Number
    pr: str = Number
    # None while the requisition has not been turned into a PO.
    po: str | None = None
    minor: bool = False
    status: str = ""  # the export's "Status of document", e.g. Cancelled


class PoSummary(_Row):
    """All lines of one PO added up. The matching works per PO, not per line."""

    company: str
    po: str
    supplier_id: str
    currency: str | None
    delivered: Decimal
    invoiced: Decimal
    # None when any line's amount to invoice is unknown.
    to_invoice: Decimal | None
    # What was ordered; None when any line's net order value is unknown.
    net_value: Decimal | None = None
    # None when any line's amount to deliver is unknown.
    to_deliver: Decimal | None = None
    statuses: tuple[str, ...] = ()  # the distinct line statuses, in line order
    lines: tuple[PoLine, ...]

    @property
    def funds_left(self) -> Decimal | None:
        """What can still be invoiced on the PO; None = not known.

        Ordered - Invoiced, and the export's own "Amount to invoice"; the lower
        of the two when both are known.
        """
        known = [] if self.net_value is None else [self.net_value - self.invoiced]
        if self.to_invoice is not None:
            known.append(self.to_invoice)
        return min(known) if known else None

    @property
    def open_gr(self) -> Decimal:
        """Goods received and not yet invoiced, over all lines.

        Delivered - Invoiced (plan §12.1 #5). When the export also gives the
        amounts still to invoice and to deliver, their difference is the same
        figure seen from the other side (Arko, Nov 14, 2026); where SAP's two
        views disagree the lower one counts. A line invoiced beyond its
        deliveries lowers the total. Both are the cautious side: they can only
        make a GR = Yes less likely.
        """
        received = self.delivered - self.invoiced
        if self.to_invoice is None or self.to_deliver is None:
            return received
        return min(received, self.to_invoice - self.to_deliver)

    @property
    def open_cancellation(self) -> Decimal:
        """How far the PO is delivered below invoiced; 0 when it is not.

        A cancellation goods receipt (movement type 102) lowers Delivered at
        once, while Invoiced goes down only when the credit memo is posted in
        SAP. So a cancellation still waiting for its credit memo shows as
        Delivered - Invoiced below zero; this is that amount, made positive.

        When the export also gives the amounts still to invoice and to deliver,
        their difference is the same figure seen from the other side, and the
        HIGHER of the two views counts. That is the opposite of ``open_gr`` on
        purpose: here a bigger figure makes a credit memo's GR = Yes more
        likely, so the cautious side is the one that leaves less below zero.
        """
        balance = self.delivered - self.invoiced
        if self.to_invoice is not None and self.to_deliver is not None:
            balance = max(balance, self.to_invoice - self.to_deliver)
        return max(Decimal(0), -balance)


class MixedPoError(ValueError):
    """The lines of one PO disagree on company, supplier or currency."""


def summarize_pos(lines: Iterable[PoLine]) -> dict[str, PoSummary]:
    """Group PO lines by PO number. Raises MixedPoError if a PO's lines disagree."""
    grouped: dict[str, list[PoLine]] = {}
    for line in lines:
        grouped.setdefault(line.po, []).append(line)
    out: dict[str, PoSummary] = {}
    for po, rows in grouped.items():
        first = rows[0]
        items = [r.item.lstrip("0") for r in rows]
        if len(set(items)) != len(items):
            # The loader drops exact duplicates; a line counted twice would
            # double the PO's goods receipts.
            raise MixedPoError(f"PO {po}: an item appears more than once")
        for name in ("company", "supplier_id", "currency"):
            values = {getattr(r, name) for r in rows}
            if len(values) > 1:
                raise MixedPoError(f"PO {po}: lines disagree on {name}: {sorted(map(str, values))}")
        unknown = any(r.to_invoice is None for r in rows)
        no_net = any(r.net_value is None for r in rows)
        no_deliver = any(r.to_deliver is None for r in rows)
        out[po] = PoSummary(
            company=first.company,
            po=po,
            supplier_id=first.supplier_id,
            currency=first.currency,
            delivered=sum((r.delivered for r in rows), Decimal(0)),
            invoiced=sum((r.invoiced for r in rows), Decimal(0)),
            to_invoice=None if unknown else sum((r.to_invoice for r in rows), Decimal(0)),
            net_value=None if no_net else sum((r.net_value for r in rows), Decimal(0)),
            to_deliver=None if no_deliver else sum((r.to_deliver for r in rows), Decimal(0)),
            statuses=tuple(dict.fromkeys(r.status for r in rows if r.status)),
            lines=tuple(rows),
        )
    return out


# ---------------------------------------------------------------------------
# Loading: turn the four export tables into the models above. No file access.
# ---------------------------------------------------------------------------

KIND_LABELS = {
    "po_list": "PO list",
    "material_documents": "Material Documents",
    "requisitions": "Requisition to Procurement",
    "minor_purchasing": "Minor Purchasing",
}


class FileReport(BaseModel):
    """What happened to one export file, for the run report."""

    model_config = ConfigDict(frozen=True)

    kind: str
    file_name: str
    modified: datetime
    rows_read: int
    other_companies: int
    duplicates_dropped: int
    rows_kept: int  # after the company filter and duplicates, rejected rows included
    rejected: tuple[str, ...]  # "row 17: PO 4500000001: <column> ..."; row = sheet row


class ExportSet(BaseModel):
    model_config = ConfigDict(frozen=True)

    po_lines: tuple[PoLine, ...]
    gr_lines: tuple[GrLine, ...]
    conversions: tuple[PrConversion, ...]
    files: tuple[FileReport, ...]
    problems: tuple[str, ...]  # anything that makes the set unusable for GR calls
    as_of: date | None  # the oldest file's modified date; None if a file is missing

    def is_fresh(self, today: date) -> bool:
        """No problems, and all four files were saved today."""
        return (
            not self.problems
            and len(self.files) == len(KIND_LABELS)
            and all(f.modified.date() == today for f in self.files)
        )


class _Bad(Exception):
    """A row that cannot be read; the message names the column."""


def _plain(v: Any) -> str:
    if v is None:
        return ""
    return str(int(v)) if isinstance(v, float) and v.is_integer() else str(v).strip()


def _empty(v: Any) -> bool:
    return v is None or (isinstance(v, str) and not v.strip())


class _Cells:
    """One data row, read by field name."""

    def __init__(self, spec: ExportFile, index: dict[str, int], row: tuple[Any, ...]) -> None:
        self._spec, self._index = spec, index
        self.row = row

    def header(self, field: str) -> str:
        return self._spec.columns[field]

    def raw(self, field: str) -> Any:
        return self.row[self._index[self.header(field)]]

    def text(self, field: str) -> str:
        return _plain(self.raw(field))

    def money(self, field: str, *, required: bool = False) -> Decimal | None:
        v = self.raw(field)
        if _empty(v):
            if required:
                raise _Bad(f"{self.header(field)} is blank")
            return None
        try:
            return money_from_cell(v)
        except ValueError:
            raise _Bad(f"{self.header(field)} is not an amount in whole cents") from None

    def day(self, field: str) -> date | None:
        v = self.raw(field)
        if isinstance(v, datetime):
            return v.date()
        if isinstance(v, date):
            return v
        if _empty(v):
            return None
        raise _Bad(f"{self.header(field)} is not a date")

    def whole(self, field: str) -> int | None:
        v = self.raw(field)
        if _empty(v):
            return None
        try:
            if isinstance(v, float) and not v.is_integer():
                raise ValueError
            return int(v)
        except (TypeError, ValueError):
            raise _Bad(f"{self.header(field)} is not a whole number") from None


_Kept = tuple[int, _Cells, str]  # sheet row number, cells, company code
_Parsed = tuple[list[Any], list[tuple[int, str]]]  # models, (row number, reject text)


def _split(cell: str) -> tuple[str, str]:
    """ "4500000001/10" -> ("4500000001", "10")."""
    head, _, item = cell.partition("/")
    return head.strip(), item.strip()


def _model(cls: type[BaseModel], **values: Any) -> Any:
    try:
        return cls(**values)
    except ValidationError as exc:
        fields = sorted({str(e["loc"][0]) for e in exc.errors() if e["loc"]})
        raise _Bad(f"not valid: {', '.join(fields)}") from None


def _po_lines(rows: list[_Kept]) -> _Parsed:
    parsed: list[tuple[int, PoLine]] = []
    rejected: list[tuple[int, str]] = []
    bad_pos: set[str] = set()
    for n, c, company in rows:
        po, head = "", ""
        try:
            po = c.text("po")
            head, item = _split(c.text("po_item"))
            if not po:
                raise _Bad(f"{c.header('po')} is blank")
            if head != po:
                raise _Bad(f"{c.header('po_item')} does not match {c.header('po')}")
            line = _model(
                PoLine,
                company=company,
                po=po,
                item=item,
                supplier_id=c.text("supplier_id"),
                supplier_name=c.text("supplier_name"),
                short_text=c.text("short_text"),
                currency=c.text("currency").upper() or None,
                delivered=c.money("delivered", required=True),
                invoiced=c.money("invoiced", required=True),
                net_value=c.money("net_value"),
                to_invoice=c.money("to_invoice"),
                to_deliver=c.money("to_deliver"),
                status=c.text("status"),
                delivery_date=c.day("delivery_date"),
                receptor=c.text("receptor"),
                cost_center=c.text("cost_center"),
                gl_account=c.text("gl_account"),
                wbs=c.text("wbs"),
            )
            parsed.append((n, line))
        except _Bad as exc:
            bad_pos.update(x for x in (po, head) if x)
            ref = f"PO {po or head}: " if (po or head) else ""
            rejected.append((n, f"{ref}{exc}"))
    # The same PO and item twice, with different values: neither can be trusted.
    seen = Counter((line.po, line.item) for _, line in parsed)
    kept: list[PoLine] = []
    for n, line in parsed:
        if seen[(line.po, line.item)] > 1:
            bad_pos.add(line.po)
            rejected.append(
                (n, f"PO {line.po}: item {line.item or '(none)'} appears more than once")
            )
        else:
            kept.append(line)
    # A PO known only in part must not be matched.
    return [line for line in kept if line.po not in bad_pos], rejected


def _gr_lines(rows: list[_Kept]) -> _Parsed:
    out: list[GrLine] = []
    rejected: list[tuple[int, str]] = []
    for n, c, company in rows:
        po = c.text("po")
        try:
            if not po:
                raise _Bad(f"{c.header('po')} is blank")
            out.append(
                _model(
                    GrLine,
                    company=company,
                    po=po,
                    pos=c.whole("pos"),
                    material_document=c.text("material_document"),
                    posting_date=c.day("posting_date"),
                    movement_type=c.text("movement_type"),
                    amount=c.money("amount", required=True),
                    currency=c.text("currency").upper() or None,
                    reference=c.text("reference"),
                )
            )
        except _Bad as exc:
            rejected.append((n, f"{'PO ' + po + ': ' if po else ''}{exc}"))
    return out, rejected


def _conversions(rows: list[_Kept], minor: bool) -> _Parsed:
    out: dict[tuple[str, str, str | None], PrConversion] = {}
    rejected: list[tuple[int, str]] = []
    for n, c, company in rows:
        pr = _split(c.text("pr_item"))[0]
        po = _split(c.text("po_item"))[0] or None
        if not pr:
            rejected.append((n, f"{c.header('pr_item')} is blank"))
            continue
        out.setdefault(
            (company, pr, po),
            PrConversion(company=company, pr=pr, po=po, minor=minor, status=c.text("status")),
        )
    return list(out.values()), rejected


def _plant_map(
    tables: Mapping[str, Table], rules: ExportRules, problems: list[str]
) -> dict[str, set[str]]:
    """Plant -> Company Codes, from every row of the two requisition files."""
    plants: dict[str, set[str]] = {}
    for kind in ("requisitions", "minor_purchasing"):
        table, cols = tables.get(kind), rules.kinds[kind].columns
        if table is None or any(cols[f] not in table.headers for f in ("plant", "company")):
            continue
        p, k = table.headers.index(cols["plant"]), table.headers.index(cols["company"])
        for row in table.rows:
            plant, company = _plain(row[p]), _plain(row[k])
            if plant and company:
                plants.setdefault(plant, set()).add(company)
    for plant, codes in sorted(plants.items()):
        if len(codes) > 1:
            problems.append(
                f"Plant {plant} has more than one Company Code in the requisition files"
            )
    return plants


def build_export_set(
    tables: Mapping[str, Table], rules: ExportRules, companies: CompanyRules
) -> ExportSet:
    ours = {c.code for c in companies.company}
    problems: list[str] = []
    plants = _plant_map(tables, rules, problems)
    po_lines: list[PoLine] = []
    gr_lines: list[GrLine] = []
    conversions: list[PrConversion] = []
    reports: list[FileReport] = []

    for kind, spec in rules.kinds.items():
        table = tables.get(kind)
        if table is None:
            problems.append(f"{KIND_LABELS[kind]} file not found")
            continue
        missing = [h for h in spec.columns.values() if h not in table.headers]
        for header in missing:
            problems.append(f"{KIND_LABELS[kind]} file: column {header!r} not found")
        index = {h: i for i, h in enumerate(table.headers)}

        kept: list[_Kept] = []
        rejected: list[tuple[int, str]] = []
        other = dupes = 0
        seen: set[tuple[Any, ...]] = set()
        for n, row in enumerate(() if missing else table.rows, start=2):
            cells = _Cells(spec, index, row)
            if kind == "material_documents":
                found = plants.get(cells.text("plant"), set())
                if len(found) > 1:
                    rejected.append((n, f"{spec.columns['plant']} has more than one Company Code"))
                    continue
                company = next(iter(found), "")
            else:
                company = cells.text("company")
            if company not in ours:
                other += 1
            elif row in seen:
                dupes += 1
            else:
                seen.add(row)
                kept.append((n, cells, company))

        if kind == "po_list":
            models, bad = _po_lines(kept)
            po_lines += models
        elif kind == "material_documents":
            models, bad = _gr_lines(kept)
            gr_lines += models
        else:
            models, bad = _conversions(kept, minor=kind == "minor_purchasing")
            conversions += models
        rejected += bad
        reports.append(
            FileReport(
                kind=kind,
                file_name=table.name,
                modified=table.modified,
                rows_read=len(table.rows),
                other_companies=other,
                duplicates_dropped=dupes,
                rows_kept=len(kept),
                rejected=tuple(f"row {n}: {text}" for n, text in sorted(rejected)),
            )
        )

    complete = len(reports) == len(KIND_LABELS)
    return ExportSet(
        po_lines=tuple(po_lines),
        gr_lines=tuple(gr_lines),
        conversions=tuple(conversions),
        files=tuple(reports),
        problems=tuple(problems),
        as_of=min(r.modified.date() for r in reports) if complete else None,
    )
