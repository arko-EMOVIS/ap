"""The review workbook as plain data (plan §6.4). Pure: no files, no openpyxl.

``prepare_new`` turns the checked invoices that are new into ``NewInvoice``s (what goes in
PR/PO, the invoice the matching sees). The caller runs the matching on them together with
the tracker's open rows (``run_match(..., extra_invoices=...)``) and hands the result to
``build_review``, which returns a ``ReviewBook`` of six sheets.

Hard rules at work here: the program never fills Recorder, Date Recorded, Paid By, Payment
Date, Reviewed By or the SAP numbers; GR = Yes comes only from the matching's result
(``MatchResult.gr``); text from emails and PDFs is data (the writer keeps formula-looking
text as plain text).
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict

from apagent.check import CheckedInvoice, Flag
from apagent.exports import PoSummary, PrConversion
from apagent.filing import Planned
from apagent.io.tracker import TrackerRead, TrackerRow
from apagent.match_rules import Invoice, MatchResult, parse_pr_po
from apagent.match_run import MatchRun
from apagent.remind import ChaseList
from apagent.review_items import ForYouItem
from apagent.review_rules import ReviewRules
from apagent.rules import CompanyRules, MatchingRules

Cell = str | Decimal | date | int | None
Kind = Literal["text", "money", "date", "percent", "int", "id"]

_PO_DIGITS = re.compile(r"(?<![0-9])45[0-9]{8}(?![0-9])")
PO_SEPARATOR = " / "  # how the team writes several POs in one cell
_PO_IN_CELL = re.compile(r"[^/,;\s][^/,;]*")
_NOTE_LABEL = {"stop": "Stop", "flag": "Check", "note": "Note"}
_SEVERITY_ORDER = {"stop": 0, "flag": 1, "note": 2}
STOP_KINDS = frozenset({"invoice_stop", "invoice_held", "bill_to_other_group"})


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Column(_M):
    header: str
    kind: Kind = "text"
    wide: bool = False  # long text: wide column, wrapped
    gray: bool = False  # light gray fill when the cell has a value


class Sheet(_M):
    name: str
    columns: tuple[Column, ...]
    rows: tuple[tuple[Cell, ...], ...]
    note: str = ""  # one line under the header, for a sheet that is not built yet


class ReviewBook(_M):
    sheets: tuple[Sheet, ...]

    def sheet(self, name: str) -> Sheet:
        for s in self.sheets:
            if s.name == name:
                return s
        raise KeyError(name)


@dataclass(frozen=True)
class NewInvoice:
    """One new invoice, ready for the matching and for its row in New Rows."""

    item: CheckedInvoice
    pr_po: str  # "No" when no PO is known; never "N/A"
    pos: tuple[str, ...]  # the POs in pr_po that are in SAP's PO list (for GL, WBS)
    po_notes: tuple[str, ...]
    invoice: Invoice | None  # None: cannot be matched (no company or no amount)
    date_received: date | None
    file_name: str | None
    pdf_path: str | None


# --- preparing the new invoices ---------------------------------------------------------------


def _supplier_key(text: str | None) -> str:
    return (text or "").strip().lstrip("0")


def _earliest(item: CheckedInvoice) -> date | None:
    days = []
    for carrier in item.carriers:
        if not carrier.sent:
            continue
        try:
            sent = datetime.fromisoformat(carrier.sent)
            # An email's timestamp may be in another zone: the day is the laptop's local day.
            days.append((sent.astimezone() if sent.tzinfo else sent).date())
        except ValueError:
            try:
                days.append(date.fromisoformat(carrier.sent[:10]))
            except ValueError:
                continue
    return min(days) if days else None


def _po_numbers(cell: str) -> list[str]:
    return [m.group(0).strip() for m in _PO_IN_CELL.finditer(cell)]


def new_key(item: CheckedInvoice) -> str:
    return f"new-{item.sha256[:12]}"


def _choose_pos(
    item: CheckedInvoice, pos: Mapping[str, PoSummary] | None
) -> tuple[str, tuple[str, ...], tuple[str, ...]]:
    """(PR/PO text, the POs in it that SAP lists, notes). The AWS map wins; then printed POs
    that SAP lists for the same company and supplier; else "No"."""
    known = pos or {}
    if item.pr_po:
        listed = tuple(p for p in _po_numbers(item.pr_po) if p in known)
        return item.pr_po, listed, ()
    printed = tuple(dict.fromkeys(p.strip() for p in item.printed_pos if p.strip()))
    if not printed:
        return "No", (), ()
    if pos is None:
        return "No", (), (
            f"The PO number(s) printed on the invoice ({', '.join(printed)}) were not checked "
            "against SAP's PO list, so they are not in PR/PO.",
        )
    if not (item.supplier_id or "").strip():
        return "No", (), (
            f"The PO number(s) printed on the invoice ({', '.join(printed)}) are not in PR/PO: "
            "the vendor is not known, so the PO's supplier cannot be checked.",
        )
    chosen: list[str] = []
    notes: list[str] = []
    for po in printed:
        summary = known.get(po)
        if summary is None:
            notes.append(f"PO {po} is printed on the invoice but is not in SAP's PO list, so it "
                         "is not in PR/PO.")
        elif item.company is not None and summary.company != item.company:
            notes.append(f"PO {po} is printed on the invoice but belongs to company "
                         f"{summary.company}, not {item.company}, so it is not in PR/PO.")
        elif _supplier_key(summary.supplier_id) != _supplier_key(item.supplier_id):
            notes.append(f"PO {po} is printed on the invoice but belongs to another supplier "
                         "than this vendor, so it is not in PR/PO.")
        else:
            chosen.append(po)
    return (PO_SEPARATOR.join(chosen) if chosen else "No"), tuple(chosen), tuple(notes)


def _invoice_for_matching(item: CheckedInvoice, pr_po: str, received: date | None,
                          companies: CompanyRules) -> Invoice | None:
    if item.company is None or item.amount is None:
        return None
    try:
        companies.by_code(item.company)
    except KeyError:
        return None
    split = None
    if item.aws is not None and item.aws.state == "ok" and len(item.aws.per_po) > 1:
        split = tuple((p.po, p.amount) for p in item.aws.per_po)
    return Invoice(
        key=new_key(item), company=item.company, vendor_id=item.supplier_id,
        invoice_number=item.invoice_number or "", invoice_date=item.invoice_date,
        date_received=received, currency=item.currency, amount=item.amount,
        gst=item.gst, qst=item.qst, pr_po=pr_po, split=split,
    )


def prepare_new(
    items: Sequence[CheckedInvoice],
    planned: Sequence[Planned],
    pos: Mapping[str, PoSummary] | None,
    companies: CompanyRules,
) -> tuple[NewInvoice, ...]:
    """The invoices with status "new", in the order of ``items``.

    ``pos``: SAP's PO list as summaries, or None when it cannot be trusted (not read, or not
    from today): then no printed PO goes into PR/PO.
    """
    by_sha = {p.sha256: p for p in planned}
    out = []
    for item in items:
        if item.status != "new":
            continue
        pr_po, listed, notes = _choose_pos(item, pos)
        received = _earliest(item)
        plan = by_sha.get(item.sha256)
        path = None
        if plan is not None:
            path = plan.target or (plan.found[0] if plan.found else None)
        out.append(NewInvoice(
            item=item, pr_po=pr_po, pos=listed, po_notes=notes,
            invoice=_invoice_for_matching(item, pr_po, received, companies),
            date_received=received, file_name=plan.name if plan else None, pdf_path=path,
        ))
    return tuple(out)


# --- GL, WBS / cost center, requestor from the PO list ------------------------------------------


def _agreed(values: Sequence[str]) -> tuple[str | None, tuple[str, ...]]:
    """(the one value all agree on, or None; the distinct non-empty values)."""
    distinct = tuple(dict.fromkeys(v for v in values if v))
    if len(distinct) == 1 and all(values):
        return distinct[0], distinct
    return None, distinct


def _from_po_list(new: NewInvoice, pos: Mapping[str, PoSummary]) -> tuple[
    str | None, str | None, list[str]
]:
    """(GL, WBS/Cost Center, notes). The PO's receiver is only named in the notes: Requestor
    is left to a person."""
    lines = [ln for po in new.pos if po in pos for ln in pos[po].lines]
    if not lines:
        return None, None, []
    notes: list[str] = []
    gl, gl_seen = _agreed([ln.gl_account for ln in lines])
    if gl is None and gl_seen:
        notes.append("The PO lines have different G/L accounts: " + ", ".join(gl_seen)
                     + ". GL is left empty.")
    cost, cost_seen = _agreed([ln.wbs or ln.cost_center for ln in lines])
    if cost is None and cost_seen:
        notes.append("The PO lines have different WBS elements / cost centers: "
                     + ", ".join(cost_seen) + ". WBS/Cost Center is left empty.")
    who, _ = _agreed([ln.receptor for ln in lines])
    if who:
        notes.append(f"PO receiver: {who}")
    return gl, cost, notes


# --- the GR column ---------------------------------------------------------------------------


def gr_cell(result: MatchResult | None, fresh: bool) -> tuple[str | None, Decimal | None, bool]:
    """(GR, GR Variance, could_not_decide) for a new invoice.

    The tracker's dropdown has only Yes, Partial, No, N/A. "Yes" comes out only when the
    matching's calculation said Yes; Unclear is written as No and flagged; stale exports
    never give a call. The program never writes N/A.
    """
    if result is None:
        return None, None, False
    if not fresh:
        return "No", None, False
    if result.gr in ("Yes", "Partial", "No"):
        return result.gr, result.variance, False
    return "No", None, True


# --- building the sheets -----------------------------------------------------------------------


def _name(row_or_item_vendor: str | None, number: str | None) -> str:
    return f"{row_or_item_vendor or '(no vendor)'} Inv. {number or '(no number)'}"


def _label(code: str | None, companies: CompanyRules) -> str | None:
    if code is None:
        return None
    try:
        return companies.by_code(code).tracker_label
    except KeyError:
        return code


def _flag_lines(flags: Sequence[Flag]) -> list[str]:
    ordered = sorted(flags, key=lambda f: _SEVERITY_ORDER[f.severity])
    return [f"{_NOTE_LABEL[f.severity]}: {f.text}" for f in ordered]


def _text(value: str | None) -> str | None:
    return value if value else None




def _norm(header: str) -> str:
    """A header for comparison: spaces collapsed, capitals ignored."""
    return " ".join(header.split()).casefold()


def _block_headers(tracker: TrackerRead, rules: ReviewRules) -> tuple[list[str], str]:
    """(the tracker's input columns in its own order, a problem in words or "")."""
    layout = rules.new_rows
    if not tracker.headers:
        return list(layout.fallback_headers), ""
    headers = list(tracker.headers)
    names = [_norm(h) for h in headers]
    if _norm(layout.stop_before) in names:
        return headers[: names.index(_norm(layout.stop_before))], ""
    cuts = [names.index(_norm(f)) for f in layout.formula_headers if _norm(f) in names]
    if cuts:
        return headers[: min(cuts)], ""
    return [], (
        f"The tracker's header row has no '{layout.stop_before}' column or any other formula "
        "column, so the program cannot tell where the columns to paste end. New Rows has no "
        "tracker columns this time."
    )


def nothing_open(result: MatchResult | None) -> tuple[str, ...]:
    """The POs of an invoice when none of them has any open goods receipt (no receipt at all,
    or all of it taken by older invoices); () when some GR is open on any of them."""
    if result is None or result.gr == "Unclear":
        return ()
    graded = [m for m in result.pos if m.gr is not None]
    if graded and all(m.gr.open_gr <= 0 for m in graded if m.gr is not None):
        return tuple(m.po for m in graded)
    return ()


def no_receipt_notes(result: MatchResult | None) -> list[str]:
    """Agent Notes for POs with no open goods receipt (none received, or taken by older
    invoices). Names each such PO, so the GR Variance can be read with it."""
    if result is None or result.gr == "Unclear":
        return []
    graded = [m for m in result.pos if m.gr is not None]
    every = bool(graded) and all(m.gr.open_gr <= 0 for m in graded if m.gr is not None)
    notes = []
    for m in graded:
        if m.gr is None or m.gr.open_gr > 0:
            continue
        if m.taken_by_older > 0:
            older = ", ".join(m.older_invoices)  # their invoice numbers
            notes.append(f"The goods receipt on PO {m.po} is taken by older invoices ({older}).")
        elif every:
            notes.append(f"No goods receipt yet on PO {m.po}.")
        else:
            notes.append(f"Nothing received on PO {m.po}.")
    return notes


UNRECORDED_NOT = ("recorded", "paid", "n/a")  # a row with another (or no) status is open


def _unrecorded(row: TrackerRow) -> bool:
    return (row.status or "").strip().casefold() not in UNRECORDED_NOT


def _converted(cell: str | None, company: str | None, matching: MatchingRules,
               conversions: Sequence[PrConversion]) -> tuple[set[str], bool]:
    """(the POs the cell's requisitions became, whether the matching can turn the whole cell
    into POs). "No", an empty or unreadable cell and a requisition with no (or only a partial)
    conversion cannot be turned into POs; "N/A" needs none."""
    parsed = parse_pr_po(cell, matching.pr_po)
    if parsed.state == "not_needed":
        return set(), True
    if parsed.state in ("none", "unrecognised"):
        found: set[str] = set()
        ok = False
    else:
        found, ok = set(), True
    for ref in parsed.refs:
        if ref.kind == "po":
            found.add(ref.number)
            continue
        same = [c for c in conversions if c.pr == ref.number and c.company == company]
        got = {c.po for c in same if c.po is not None}
        found |= got
        if not got or any(c.po is None for c in same):
            ok = False
    return found, ok


def lone_po_holds(
    tracker_rows: Sequence[TrackerRow], tracker_run: MatchRun, combined: MatchRun,
    news: Sequence[NewInvoice], matching: MatchingRules, conversions: Sequence[PrConversion],
) -> dict[str, str]:
    """New invoices whose GR must not be given: key -> the sentence for Agent Notes.

    A new invoice may get Yes or Partial only when, on every PO it is matched on, (i) no other
    new invoice of the run is on that PO (blocked or not, invoice or credit memo) and (ii) no
    unrecorded tracker row touches it (in the row's matching result, its PO digits anywhere in
    the row's PR/PO text, or a requisition that became this PO). Also (iii) no unrecorded
    tracker row of the same company and supplier has a PR/PO cell the matching cannot turn
    into POs. The tracker's rows are judged alone; this is the only way a new invoice's GR
    can be wrong in the team's favour, so any doubt holds it.
    """
    mine: dict[str, set[str]] = {}
    for n in news:
        if n.invoice is None:
            continue
        mine[n.invoice.key] = set(n.pos) | {p for p in _PO_DIGITS.findall(n.pr_po)}
    results = dict(zip(mine, combined.extra, strict=True))
    for key, res in results.items():
        mine[key] |= {m.po for m in res.pos}
    others: dict[str, set[str]] = {}  # every new invoice's POs, also those without a result
    for n in news:
        key = n.invoice.key if n.invoice else new_key(n.item)
        others[key] = mine.get(key, set()) | set(n.pos) | set(_PO_DIGITS.findall(n.pr_po))
    labels = {(n.invoice.key if n.invoice else new_key(n.item)): n.item.invoice_number or "?"
              for n in news}
    matched = {c.row.row: {m.po for m in c.result.pos} for c in tracker_run.compared}
    open_rows = [r for r in tracker_rows if _unrecorded(r)]
    touched: list[tuple[TrackerRow, set[str], bool]] = []
    for row in open_rows:
        text = row.pr_po or ""
        pos = set(matched.get(row.row, set())) | set(_PO_DIGITS.findall(text))
        converted, ok = _converted(row.pr_po, row.company, matching, conversions)
        touched.append((row, pos | converted, ok))
    out: dict[str, str] = {}
    for key, res in results.items():
        if res.gr not in ("Yes", "Partial"):
            continue
        new = next(n for n in news if n.invoice is not None and n.invoice.key == key)
        why: list[str] = []
        for po in sorted(mine[key]):
            partners = [f"invoice {labels[k]}" for k, pos in others.items()
                        if k != key and po in pos]
            partners += [f"tracker row {row.row}" for row, pos, _ in touched if po in pos]
            if partners:
                why.append(f"PO {po} is also used by {', '.join(partners)}")
        supplier = _supplier_key(new.item.supplier_id)
        for row, _, ok in touched:
            if (not ok and row.company == new.item.company and row.vendor_id
                    and _supplier_key(row.vendor_id) == supplier and supplier):
                why.append(f"tracker row {row.row} (same company and vendor) has a PR/PO the "
                           "program cannot turn into POs")
        if why:
            out[key] = "GR not decided: " + "; ".join(why) + ". The receipt may be counted twice."
    return out


def _new_rows_sheet(
    news: Sequence[NewInvoice], results: Mapping[str, MatchResult], tracker: TrackerRead,
    run: MatchRun, rules: ReviewRules, companies: CompanyRules,
    pos: Mapping[str, PoSummary] | None, held: Mapping[str, str],
    suggestions: Mapping[str, str] = {},  # noqa: B006 - read only
) -> tuple[Sheet, list[ForYouItem], set[str]]:
    layout = rules.new_rows
    side: list[ForYouItem] = []
    excluded: set[str] = set()  # new invoices whose GR was written as No, not computed
    headers, header_problem = _block_headers(tracker, rules)
    if header_problem:
        side.append(ForYouItem(source="match", kind="tracker_no_formula_column", company=None,
                               subject="Tracker", text=header_problem))
    dates = {_norm(h) for h in layout.date_headers}
    moneys = {_norm(h) for h in layout.money_headers}
    grays = {_norm(h) for h in layout.gray_headers}
    wides = {_norm(h) for h in layout.wide_headers}
    ids = {_norm(h) for h in layout.id_headers}
    canon = {_norm(h): h for h in layout.filled_headers}

    def kind_of(h: str) -> Kind:
        n = _norm(h)
        return ("date" if n in dates else "money" if n in moneys else "id" if n in ids
                else "text")

    columns = [Column(header=h, kind=kind_of(h), wide=_norm(h) in wides, gray=_norm(h) in grays)
               for h in headers]
    if headers:
        present = {_norm(h) for h in headers} | {_norm(m) for m in tracker.missing_columns}
        absent = [h for h in layout.filled_headers if _norm(h) not in present]
        if absent:
            side.append(ForYouItem(
                source="match", kind="tracker_columns_not_found", company=None,
                subject="Tracker",
                text="The tracker has no column for: " + ", ".join(absent)
                     + ". New Rows cannot fill them; check the header row."))
    columns.append(Column(header=layout.separator_header))
    columns += [Column(header=h, wide=h in ("Agent Notes", "Agent Suggestion"))
                for h in layout.not_pasted]
    rows = []
    for new in news:
        item = new.item
        result = results.get(new.invoice.key) if new.invoice else None
        gr, variance, undecided = gr_cell(result, run.fresh)
        notes = _flag_lines(item.flags)
        notes += list(new.po_notes)
        gl = cost = None
        if pos is not None and run.fresh:
            gl, cost, gl_notes = _from_po_list(new, pos)
            notes += gl_notes
        subject = _name(item.vendor_name, item.invoice_number)
        blockers = [f for f in item.flags
                    if f.severity == "stop" or f.code in layout.no_yes_flags]
        if not run.fresh:
            if new.invoice is not None:
                notes.append(f"GR not checked: {run.po_problem}" if run.po_problem
                             else "The SAP exports are not from today; GR not checked.")
        elif result is None:
            notes.append("The invoice has no company or no amount, so the GR was not checked.")
        else:
            if undecided:
                notes.append("The GR could not be decided, so GR is written as No. "
                             + " ".join(result.reasons))
                side.append(ForYouItem(
                    source="match", kind="gr_unclear", company=item.company, subject=subject,
                    text="The program could not decide the GR (written as No in New Rows). "
                         + " ".join(result.reasons) + " Check the goods receipt before pasting.",
                    path=new.pdf_path))
            elif result.reasons:
                notes += list(result.reasons)
            if gr in ("Yes", "Partial") and blockers:
                excluded.add(new.invoice.key)
                gr, variance = "No", None
                notes.append("GR is written as No: the invoice has a problem a person must "
                             "settle first (see the lines above).")
                if not any(f.severity == "stop" for f in blockers):  # stops are listed already
                    side.append(ForYouItem(
                        source="checks", kind="gr_not_given", company=item.company,
                        subject=subject, path=new.pdf_path,
                        text="GR is written as No because: "
                             + " ".join(f.text for f in blockers)))
            elif gr in ("Yes", "Partial") and new.invoice is not None and (
                new.invoice.key in held
            ):
                excluded.add(new.invoice.key)
                gr, variance = "No", None
                notes.append(held[new.invoice.key])
                side.append(ForYouItem(
                    source="match", kind="gr_maybe_counted", company=item.company,
                    subject=subject, path=new.pdf_path,
                    text=held[new.invoice.key]
                    + " GR is written as No: check the goods receipt before pasting."))
            if nothing_open(result):
                variance = None
            notes += no_receipt_notes(result)
        if item.read_notes:
            notes.append(f"Reading: {item.read_notes}")
        service = item.service_period if item.service_period in layout.service_periods else None
        values: dict[str, Cell] = {
            "Date Received": new.date_received,
            "Company": _label(item.company, companies),
            "Vendor ID": _text(item.supplier_id),
            "Vendor Name": _text(item.vendor_name),
            "Invoice #": _text(item.invoice_number),
            "Invoice Date": item.invoice_date,
            "Currency": _text(item.currency),
            "Tax": item.tax, "GST": item.gst, "QST": item.qst, "Amount": item.amount,
            "Description": _text(item.description),
            "PR/PO": new.pr_po,
            "GR": gr, "GR Variance": variance,
            "GL": gl, "WBS/Cost Center": cost,
            "Service Period": service,
        }
        row: list[Cell] = [values.get(canon.get(_norm(h), "")) for h in headers]
        row.append(None)
        suggestion = suggestions.get(new.invoice.key if new.invoice else new_key(item))
        row += [new.file_name, new.pdf_path, item.confidence.value, "\n".join(notes) or None,
                suggestion or None]
        rows.append(tuple(row))
    return (Sheet(name=rules.sheets.new_rows, columns=tuple(columns), rows=tuple(rows)),
            side, excluded)


def _updates_sheet(run: MatchRun, rules: ReviewRules, companies: CompanyRules) -> Sheet:
    cols = (Column(header=rules.headers.updates[0], kind="int"),
            *[Column(header=h, wide=h == "Evidence") for h in rules.headers.updates[1:]])
    rows: list[tuple[Cell, ...]] = []
    if run.fresh:
        for c in run.compared:
            row, res = c.row, c.result
            base: tuple[Cell, ...] = (
                row.row, _label(row.company, companies) or row.company_label,
                row.vendor_name, row.invoice_number,
            )
            evidence = "\n".join(
                [*res.reasons, *(f"PO {m.po}: {m.gr.reason}" for m in res.pos if m.gr)]
            ) or None
            if res.gr == "Yes" and c.team_gr != "Yes":
                rows.append((*base, "GR", c.team_gr or None, "Yes", evidence))
            if res.variance is not None and res.variance != row.gr_variance and (
                res.gr == "Yes" or res.gr == c.team_gr
            ) and not nothing_open(res):
                rows.append((*base, "GR Variance", row.gr_variance, res.variance, evidence))
            if res.pr_to_po and not {"pr_not_converted", "unrecognised_pr_po"} & set(
                res.problems
            ):
                new_cell = PO_SEPARATOR.join(m.po for m in res.pos)
                if new_cell and new_cell != (row.pr_po or ""):
                    rows.append((*base, "PR/PO", row.pr_po, new_cell, evidence))
    return Sheet(name=rules.sheets.updates, columns=cols, rows=tuple(rows))


def _percent(shortfall: Decimal, net: Decimal) -> Decimal | None:
    if net <= 0:
        return None
    return (shortfall / net * 100).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _variances_sheet(
    run: MatchRun, news: Sequence[NewInvoice], results: Mapping[str, MatchResult],
    rules: ReviewRules, companies: CompanyRules, excluded: set[str],
) -> Sheet:
    h = rules.headers.variances
    kinds: tuple[Kind, ...] = ("text", "text", "text", "text", "text", "money", "money",
                               "money", "percent", "text")
    cols = tuple(Column(header=name, kind=kind) for name, kind in zip(h, kinds, strict=True))
    rows: list[tuple[Cell, ...]] = []

    def add(label: str, company: str | None, vendor: str | None, number: str | None,
            result: MatchResult) -> None:
        if result.gr == "Unclear":
            return
        for m in result.pos:
            gr = m.gr
            # Only a PO where some GR is open but short: "nothing received" is not listed.
            if gr is None or gr.shortfall <= 0 or gr.open_gr <= 0:
                continue
            rows.append((label, _label(company, companies), vendor, number, m.po, gr.open_gr,
                         gr.net_amount, gr.shortfall, _percent(gr.shortfall, gr.net_amount),
                         "yes" if gr.within_tolerance else "no"))

    if run.fresh:
        for c in run.compared:
            add(str(c.row.row), c.row.company, c.row.vendor_name, c.row.invoice_number, c.result)
        for new in news:
            if (new.invoice is not None and new.invoice.key in results
                    and new.invoice.key not in excluded):
                add("new", new.item.company, new.item.vendor_name, new.item.invoice_number,
                    results[new.invoice.key])
    return Sheet(name=rules.sheets.variances, columns=cols, rows=tuple(rows))


def _checks_items(items: Sequence[CheckedInvoice], pdf_of: Mapping[str, str | None]
                  ) -> list[ForYouItem]:
    out = []
    for item in items:
        if item.status not in ("new", "hold"):
            continue
        stops = [f for f in item.flags if f.severity == "stop"]
        other_group = any(f.code == "bill_to_other_group" for f in item.flags)
        if not stops and not other_group and item.status != "hold":
            continue
        kind = ("bill_to_other_group" if other_group
                else "invoice_held" if item.status == "hold" else "invoice_stop")
        lead = {
            "bill_to_other_group": "Billed to another company of the group: pass it on, do not "
                                   "record it here. ",
            "invoice_held": "Held, no file was made and it is not in New Rows. ",
            "invoice_stop": "",
        }[kind]
        out.append(ForYouItem(
            source="checks", kind=kind, company=item.company,
            subject=_name(item.vendor_name, item.invoice_number),
            text=lead + " ".join(f.text for f in stops), path=pdf_of.get(item.sha256),
        ))
    return out


def _match_item(subject: str, company: str | None, row: int | None, result: MatchResult,
                yes_not_confirmed: bool, path: str | None = None) -> ForYouItem | None:
    reasons = " ".join(result.reasons)
    if yes_not_confirmed:
        kind, lead = "yes_not_confirmed", (
            f"The tracker says GR = Yes but the calculation gives {result.gr}; check the goods "
            "receipt. ")
    elif result.new_po_needed:
        kind, lead = "new_po_needed", "A new PO is needed. "
    elif result.gr == "Unclear":
        kind, lead = "gr_unclear", "The program could not decide the GR. "
    elif result.needs_review:
        kind, lead = "gr_review", "The GR needs a person to look. "
    else:
        return None
    return ForYouItem(source="match", kind=kind, company=company, subject=subject,
                      text=(lead + reasons).strip(), tracker_row=row, path=path)


def _rank(item: ForYouItem) -> int:
    if item.source == "checks" or item.kind in STOP_KINDS:
        return 0
    if item.source in ("match", "posted", "exports"):
        return 1
    return 2


def _suggestion_items(found: list[ForYouItem], run: MatchRun,
                      suggestions: Mapping[str, str]) -> list[ForYouItem]:
    """Claude's suggestion for a tracker row is added to that row's matching item as "Claude
    suggests: ...". A row with no item gets one of its own. It never goes anywhere else."""
    extra: list[ForYouItem] = []
    for c in run.compared:
        text = suggestions.get(c.result.key)
        if not text:
            continue
        add = f"Claude suggests: {text}"
        at = next((i for i, f in enumerate(found)
                   if f.source == "match" and f.tracker_row == c.row.row), None)
        if at is not None:
            found[at] = found[at].model_copy(update={"text": f"{found[at].text} {add}".strip()})
        else:
            extra.append(ForYouItem(
                source="match", kind="suggestion", company=c.row.company,
                subject=_name(c.row.vendor_name, c.row.invoice_number), text=add,
                tracker_row=c.row.row))
    return extra


def _for_you_sheet(
    items: Sequence[CheckedInvoice], news: Sequence[NewInvoice], results: Mapping[str, MatchResult],
    run: MatchRun, new_run: MatchRun, tracker: TrackerRead, rules: ReviewRules,
    companies: CompanyRules, side: Sequence[ForYouItem], extra_items: Sequence[ForYouItem],
    suggestions: Mapping[str, str] = {},  # noqa: B006 - read only
) -> Sheet:
    found: list[ForYouItem] = []
    pdf_of = {n.item.sha256: n.pdf_path for n in news}
    found += _checks_items(items, pdf_of)
    if new_run.po_problem:
        found.append(ForYouItem(
            source="exports", kind="po_list_unusable", company=None, subject="SAP PO list",
            text=f"{new_run.po_problem}. The PO list cannot be used, so no GR was checked: new "
                 "invoices are written with GR = No and no open row got a call. Fix the PO "
                 "list in SAP (or the export) and run the review again.",
        ))
    elif not run.fresh:
        waiting = sum(1 for n in news if n.invoice is not None)
        found.append(ForYouItem(
            source="exports", kind="exports_stale", company=None,
            subject="SAP exports",
            text="The SAP exports are not all from today, so no GR was checked: new invoices "
                 f"({waiting}) are written with GR = No and no open row got a call. Export "
                 "the four files again today and run the review again.",
        ))
    else:
        # The tracker's own rows come from the tracker-only run (what `apagent match` gives).
        for c in run.compared:
            item = _match_item(_name(c.row.vendor_name, c.row.invoice_number), c.row.company,
                               c.row.row, c.result, c.verdict == "stricter")
            if item is not None:
                found.append(item)
    found += _suggestion_items(found, run, suggestions)
    found += side
    if run.fresh:
        for n in news:
            res = results.get(n.invoice.key) if n.invoice else None
            if res is None or res.gr == "Unclear":
                continue  # Unclear is already listed above
            item = _match_item(_name(n.item.vendor_name, n.item.invoice_number), n.item.company,
                               None, res, False, n.pdf_path)
            if item is not None:
                found.append(item)
    if tracker.missing_columns:
        found.append(ForYouItem(
            source="match", kind="tracker_columns_missing", company=None, subject="Tracker",
            text="These columns are not in the tracker, so the program could not use them: "
                 + ", ".join(tracker.missing_columns) + ". Check the header row.",
        ))
    found += list(extra_items)
    found.sort(key=_rank)  # stable: stops first, then money, then the rest
    names = rules.headers.for_you
    cols = (Column(header=names[0]), Column(header=names[1]), Column(header=names[2]),
            Column(header=names[3], wide=True), Column(header=names[4], kind="int"),
            Column(header=names[5]))
    rows = tuple(
        (rules.texts.sources.get(i.source, i.source), _label(i.company, companies), i.subject,
         i.text, i.tracker_row, i.path)
        for i in found
    )
    return Sheet(name=rules.sheets.for_you, columns=cols, rows=rows)


def _chase_sheet(rules: ReviewRules, chase: ChaseList | None = None) -> Sheet:
    h = rules.new_rows
    dates, moneys = {_norm(x) for x in h.date_headers}, {_norm(x) for x in h.money_headers}
    ids, wides = {_norm(x) for x in h.id_headers}, {_norm(x) for x in h.wide_headers}

    def kind_of(name: str) -> Kind:
        n = _norm(name)
        return ("date" if n in dates else "money" if n in moneys else "id" if n in ids
                else "int" if n.startswith("# of") else "text")

    if chase is None:
        cols = tuple(Column(header=name, kind=kind_of(name)) for name in rules.headers.chase_list)
        return Sheet(name=rules.sheets.chase_list, columns=cols, rows=(),
                     note=rules.texts.chase_note)
    after = rules.headers.chase_after
    paste = [Column(header=name, kind=kind_of(name), wide=_norm(name) in wides)
             for name in chase.headers]
    # One empty column, then what the program adds (Owner, Owner is, Missing, What to do,
    # Days waiting, 30+ days, Tracker row). The paste block ends before the empty column.
    tail = [Column(header=""), Column(header=after[0]), Column(header=after[1]),
            Column(header=after[2]), Column(header=after[3], wide=True),
            Column(header=after[4], kind="int"), Column(header=after[5]),
            Column(header=after[6], kind="int")]
    rows = tuple(
        (*r.paste, None, r.owner, r.owner_is, r.missing, r.what_to_do, r.days_waiting,
         rules.texts.chase_over_mark if r.over_30 else None, r.tracker_row)
        for r in chase.rows
    )
    return Sheet(name=rules.sheets.chase_list, columns=(*paste, *tail), rows=rows,
                 note="" if rows else rules.texts.chase_empty)


def build_review(
    *,
    items: Sequence[CheckedInvoice],
    news: Sequence[NewInvoice],
    run: MatchRun,
    tracker: TrackerRead,
    rules: ReviewRules,
    companies: CompanyRules,
    new_run: MatchRun | None = None,
    matching: MatchingRules | None = None,
    conversions: Sequence[PrConversion] = (),
    pos: Mapping[str, PoSummary] | None = None,
    extra_items: Sequence[ForYouItem] = (),
    log_lines: Sequence[str] = (),
    chase: ChaseList | None = None,
    suggestions: Mapping[str, str] = {},  # noqa: B006 - read only
) -> ReviewBook:
    """The six sheets.

    ``run``: the matching of the tracker's open rows alone (what ``apagent match`` gives);
    Updates, the tracker rows of Variances and the matching items on For You come from it.
    ``new_run``: the same rows together with the new invoices (``run_match(...,
    extra_invoices=...)``, in the order of ``news``); the new invoices take their results from
    it. Default: ``run`` itself. ``pos``: SAP's PO list summaries for GL / WBS (None: not
    used). ``chase``: the chase list (None: the Chase List sheet is header only).
    ``suggestions``: Claude's texts by ``MatchResult.key``; a new invoice's goes in Agent
    Suggestion, a tracker row's is added to its For You item; never in PR/PO or GR.
    """
    combined = new_run or run
    keys = [n.invoice.key for n in news if n.invoice is not None]
    if len(keys) != len(combined.extra):
        raise ValueError("the matching must hold one result for each new invoice that has one")
    if any(k != r.key for k, r in zip(keys, combined.extra, strict=True)):
        raise ValueError("the matching's results are not in the order of the new invoices")
    results = dict(zip(keys, combined.extra, strict=True))
    if matching is None:
        from apagent.rules import load_matching
        matching = load_matching()
    held = lone_po_holds(tracker.rows, run, combined, news, matching, conversions)
    new_rows, side, excluded = _new_rows_sheet(news, results, tracker, combined, rules,
                                               companies, pos, held, suggestions)
    sheets = (
        new_rows,
        _updates_sheet(run, rules, companies),
        _variances_sheet(run, news, results, rules, companies, excluded),
        _for_you_sheet(items, news, results, run, combined, tracker, rules, companies, side,
                       list(extra_items) + (list(chase.items) if chase else []), suggestions),
        _chase_sheet(rules, chase),
        Sheet(name=rules.sheets.run_log,
              columns=(Column(header=rules.headers.run_log[0], wide=True),),
              rows=tuple((line,) for line in log_lines)),
    )
    return ReviewBook(sheets=sheets)


__all__ = [
    "Cell", "Column", "NewInvoice", "ReviewBook", "Sheet", "build_review",
    "gr_cell", "lone_po_holds", "new_key", "nothing_open", "prepare_new",
]
