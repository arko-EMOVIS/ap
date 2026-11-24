"""The numbers of the Metrics screen (AP_Plan.md section 10, AP_Design.md 5.8), from the database.

Plain functions: invoices, the Directory, reminder records and a day go in; tables come out.
A table is ``{"id", "title", "note", "columns": [{"key", "label", "kind"}], "rows": [...],
"chart": {...} | None, "total": {...} | None}``; the page draws it and the export writes it, so
what is exported is what is shown. Money is ``Decimal`` (text in the answer), summed per
currency and never mixed. Dates are ``datetime.date``.

Readings (Claude's, not confirmed): *open* means Pending or Ready to Record (not yet recorded)
for flag, accrual and reminder tables, and Pending, Ready or Recorded for aging (the register's
age); *days to record* runs from Date Received to Date Recorded and *days to pay* from Date
Received to Payment Date; the range chooses the invoices received in it for vendors, the
recordings and payments made in it for the days tables, and the reminders sent in it.
"""

from __future__ import annotations

import io
import re
import statistics
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import openpyxl
import openpyxl.utils

from ap.app import reminders_service as rs
from ap.record import FlagCode, Invoice, Status

REGISTER_BANDS = ((0, 30, "0–30"), (31, 60, "31–60"), (61, 90, "61–90"), (91, None, "90+"))
REMINDER_BANDS = ((0, 9, "0–9"), (10, 19, "10–19"), (20, 29, "20–29"), (30, None, "30+"))
OPEN_FOR_AGING = (Status.PENDING, Status.READY, Status.RECORDED)
NOT_RECORDED = (Status.PENDING, Status.READY)
NEEDS_HISTORY = "Needs SAP export history"
NONE = "(None)"
RANGES = {"week": 7, "month": 30, "quarter": 90}

GROUPS = (
    ("no_po", "No PO"), ("pending_approval", "Pending Approval"), ("no_gr", "No GR"),
    ("vendor_setup", "Vendor Not Set Up"), ("other", "Other Flags"),
)
_GROUP_OF: dict[FlagCode, str] = {
    FlagCode.NO_PO: "no_po", FlagCode.NEW_PO_NEEDED: "no_po",
    FlagCode.PR_PENDING_APPROVAL: "pending_approval",
    FlagCode.PO_PENDING_APPROVAL: "pending_approval",
    FlagCode.NO_GR: "no_gr", FlagCode.PARTIAL_GR: "no_gr",
    FlagCode.VENDOR_NOT_SET_UP: "vendor_setup",
}


def col(key: str, label: str, kind: str = "text") -> dict[str, str]:
    return {"key": key, "label": label, "kind": kind}


def no_amount_note(note: str | None, invoices: Iterable[Invoice]) -> str | None:
    """The note, with how many of ``invoices`` have no amount (counted, but adding nothing)."""
    n = sum(1 for i in invoices if i.amount is None)
    if not n:
        return note
    extra = f"{n} without an amount: counted, but they add nothing to the amounts."
    return f"{note} {extra}" if note else extra


def table(id_: str, title: str, columns: list[dict[str, str]], rows: list[dict[str, Any]], *,
          note: str | None = None, chart: dict[str, Any] | None = None,
          total: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"id": id_, "title": title, "note": note, "columns": columns, "rows": rows,
            "chart": chart, "total": total}


def money_text(value: Decimal) -> str:
    return format(value.quantize(Decimal("0.01")), "f")


def date_range(today: date, name: str | None, start: date | None = None,
               end: date | None = None) -> tuple[date, date]:
    """(first day, last day) of the range; ``name`` is week, month, quarter or custom."""
    if name == "custom" and start and end and start <= end:
        return start, end
    days = RANGES.get(name or "month", RANGES["month"])
    return today - timedelta(days=days - 1), today


def band_label(days: int, bands: Sequence[tuple[int, int | None, str]]) -> str:
    for low, high, label in bands:
        if days >= low and (high is None or days <= high):
            return label
    return bands[0][2]


def _by_currency(invoices: Iterable[Invoice]) -> dict[str, tuple[int, Decimal]]:
    out: dict[str, tuple[int, Decimal]] = {}
    for inv in invoices:
        cur = (inv.currency or "USD").upper()
        n, total = out.get(cur, (0, Decimal("0")))
        out[cur] = (n + 1, total + (inv.amount or Decimal("0")))
    return out


def _group_counts(inv: Invoice) -> set[str]:
    groups: set[str] = set()
    for f in inv.flags:
        groups.add(_GROUP_OF.get(f.code, "other"))
    return groups


def _flag_rows(label_key: str, label_name: str, buckets: Mapping[str, list[Invoice]],
               table_id: str, title: str, note: str | None,
               chart_group: str | None) -> dict[str, Any]:
    rows = []
    for who, invs in buckets.items():
        row: dict[str, Any] = {label_key: who, "open": len(invs)}
        for key, _ in GROUPS:
            row[key] = sum(1 for i in invs if key in _group_counts(i))
        row["flagged"] = sum(1 for i in invs if i.flags)
        rows.append(row)
    sort_key = chart_group or "flagged"
    rows.sort(key=lambda r: (-r[sort_key], -r["flagged"], str(r[label_key]).casefold()))
    cols = [col(label_key, label_name), col("open", "Open", "int")]
    cols += [col(k, label, "int") for k, label in GROUPS] + [col("flagged", "With Any Flag", "int")]
    chart = ({"type": "bar", "label_key": label_key, "value_key": chart_group, "limit": 10,
              "title": f"{dict(GROUPS)[chart_group]} by {label_name}"} if chart_group else None)
    return table(table_id, title, cols, rows, note=note, chart=chart)


def open_tables(invoices: Sequence[Invoice], people: Mapping[str, rs.Person],
                items: Sequence[rs.Item]) -> list[dict[str, Any]]:
    """Open invoices by flag, by requestor, receptor, department and manager."""
    open_inv = [i for i in invoices if i.status in NOT_RECORDED]
    by_req: dict[str, list[Invoice]] = defaultdict(list)
    by_dept: dict[str, list[Invoice]] = defaultdict(list)
    by_mgr: dict[str, list[Invoice]] = defaultdict(list)
    for inv in open_inv:
        who = (inv.requestor or "").strip()
        by_req[who or NONE].append(inv)
        p = people.get(who.casefold())
        by_dept[(p.department if p and p.department else None) or NONE].append(inv)
        by_mgr[(p.manager if p and p.manager else None) or NONE].append(inv)
    by_id = {inv.id: inv for inv in open_inv}
    by_rec: dict[str, list[Invoice]] = defaultdict(list)
    seen: set[tuple[str, int]] = set()
    for it in items:  # the same lines the chase list sends to the receptor
        if it.kind != "missing_gr" or it.invoice_id not in by_id:
            continue
        who = it.person or NONE
        if (who, it.invoice_id) not in seen:
            seen.add((who, it.invoice_id))
            by_rec[who].append(by_id[it.invoice_id])
    return [
        _flag_rows("requestor", "Requestor", by_req, "by_requestor",
                   "Without PO by Requestor",
                   "Open invoices (Pending or Ready to Record) by who asked for them.", "no_po"),
        _flag_rows("receptor", "Receptor", by_rec, "by_receptor", "Without GR by Receptor",
                   "The goods-receipt lines of the chase list, by the PO's receptor when known, "
                   "else the requestor.",
                   "no_gr"),
        _flag_rows("department", "Department", by_dept, "by_department", "By Department",
                   "From the Directory (Settings, People).", None),
        _flag_rows("manager", "Manager", by_mgr, "by_manager", "By Manager",
                   "The requestor's manager, from the Directory.", None),
    ]


def aging_tables(invoices: Sequence[Invoice], today: date,
                 chase_ids: set[int]) -> list[dict[str, Any]]:
    out = []
    for tid, title, bands, subset, note in (
        ("aging_register", "Aging (Register Bands)", REGISTER_BANDS, OPEN_FOR_AGING,
         "Open invoices by days since Date Received: 0–30, 31–60, 61–90, 90+."),
        ("aging_reminders", "Aging (Reminder Bands)", REMINDER_BANDS, NOT_RECORDED,
         "Invoices a reminder is due on, in the reminder tool's bands: 0–9, 10–19, 20–29, 30+."),
    ):
        groups: dict[tuple[str, str], list[Invoice]] = defaultdict(list)
        for inv in invoices:
            if inv.status not in subset or inv.date_received is None:
                continue
            if tid == "aging_reminders" and inv.id not in chase_ids:
                continue
            days = (today - inv.date_received).days
            cur = (inv.currency or "USD").upper()
            groups[(band_label(days, bands), cur)].append(inv)
        order = {label: n for n, (_, _, label) in enumerate(bands)}
        rows = []
        ordered = sorted(groups.items(), key=lambda kv: (order[kv[0][0]], kv[0][1]))
        for (label, cur), invs in ordered:
            rows.append({"band": label, "currency": cur, "invoices": len(invs),
                         "amount": money_text(sum((i.amount or Decimal("0") for i in invs),
                                                  Decimal("0")))})
        per_band = {label: 0 for _, _, label in bands}
        for r in rows:
            per_band[r["band"]] += r["invoices"]
        chart = {"type": "column", "labels": list(per_band), "values": list(per_band.values()),
                 "title": "Invoices by Age (Days)", "name": "Invoices"}
        out.append(table(tid, title, [col("band", "Days"), col("currency", "Currency"),
                                      col("invoices", "Invoices", "int"),
                                      col("amount", "Amount", "money")], rows,
                         note=no_amount_note(note, [i for g in groups.values() for i in g]),
                         chart=chart))
    return out


def _stats(values: list[int]) -> dict[str, Any]:
    if not values:
        return {"invoices": 0, "median": None, "average": None, "shortest": None, "longest": None}
    return {"invoices": len(values), "median": str(statistics.median(values)).removesuffix(".0"),
            "average": f"{statistics.mean(values):.1f}", "shortest": min(values),
            "longest": max(values)}


def days_table(invoices: Sequence[Invoice], start: date, end: date) -> dict[str, Any]:
    record = [(i.date_recorded - i.date_received).days for i in invoices
              if i.date_recorded and i.date_received and start <= i.date_recorded <= end
              and i.status != Status.VOID]
    pay = [(i.payment_date - i.date_received).days for i in invoices
           if i.payment_date and i.date_received and start <= i.payment_date <= end
           and i.status != Status.VOID]
    rows = [
        {"stage": "To PO Approval", "note": NEEDS_HISTORY, **_stats([])},
        {"stage": "To GR", "note": NEEDS_HISTORY, **_stats([])},
        {"stage": "To Record", "note": "", **_stats(record)},
        {"stage": "To Pay", "note": "", **_stats(pay)},
    ]
    return table("days_to", "Days to PO Approval, to GR, to Record, to Pay",
                 [col("stage", "From Receipt"), col("invoices", "Invoices", "int"),
                  col("median", "Median Days", "days"), col("average", "Average Days", "days"),
                  col("shortest", "Shortest", "int"), col("longest", "Longest", "int"),
                  col("note", "Note")], rows,
                 note="Days to PO approval and to GR need the SAP export history (P4); the other "
                      "two come from Date Received, Date Recorded and Payment Date.")


def reminders_table(
    sent: Sequence[rs.SentRecord], invoices: Mapping[int, Invoice],
    status_changed: Callable[[int, date], date | None], start: date, end: date,
) -> dict[str, Any]:
    """Reminders sent per person in the range, and how long they took to act: an invoice is
    acted on when it left Pending after the first reminder (its status history says when)."""
    per: dict[str, dict[str, Any]] = {}
    first: dict[tuple[str, int], date] = {}
    for s in sent:
        if s.mode != "sent" or s.invoice_id is None or not start <= s.sent_on <= end:
            continue
        row = per.setdefault(s.person, {"person": s.person, "emails": set(), "lines": 0,
                                        "invoices": set(), "last": s.sent_on})
        row["emails"].add(s.sent_on)
        row["lines"] += 1
        row["invoices"].add(s.invoice_id)
        row["last"] = max(row["last"], s.sent_on)
        k = (s.person, s.invoice_id)
        first[k] = min(first.get(k, s.sent_on), s.sent_on)
    rows = []
    for name, r in per.items():
        took: list[int] = []
        for inv_id in r["invoices"]:
            inv = invoices.get(inv_id)
            if inv is None or inv.status == Status.PENDING:
                continue
            when = status_changed(inv_id, first[(name, inv_id)])
            if when is not None:
                took.append((when - first[(name, inv_id)]).days)
        rows.append({
            "person": name, "emails": len(r["emails"]), "lines": r["lines"],
            "invoices": len(r["invoices"]), "last": r["last"].isoformat(),
            "acted": len(took), "median_days": (str(statistics.median(took)).removesuffix(".0")
                                                 if took else None)})
    rows.sort(key=lambda r: (-r["lines"], r["person"].casefold()))
    return table("reminders_sent", "Reminders Sent and Acted On",
                 [col("person", "Person"), col("emails", "Emails", "int"),
                  col("lines", "Reminder Lines", "int"), col("invoices", "Invoices", "int"),
                  col("last", "Last Sent", "date"), col("acted", "Invoices Acted On", "int"),
                  col("median_days", "Median Days to Act", "days")], rows,
                 note="Only reminders recorded as sent count; drafts do not. Acted on means the "
                      "invoice has left Pending since the first reminder.",
                 chart={"type": "bar", "label_key": "person", "value_key": "lines", "limit": 10,
                        "title": "Reminder Lines by Person"})


def accrual_table(invoices: Sequence[Invoice]) -> dict[str, Any]:
    """Received, not recorded: by company, GL and cost center, per currency, with totals."""
    groups: dict[tuple[str, str, str, str], list[Invoice]] = defaultdict(list)
    for inv in invoices:
        if inv.status not in NOT_RECORDED:
            continue
        groups[(inv.company or NONE, inv.gl or NONE, inv.cost_center or NONE,
                (inv.currency or "USD").upper())].append(inv)
    rows = []
    totals: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
    for (company, gl, cc, cur), invs in sorted(groups.items()):
        amount = sum((i.amount or Decimal("0") for i in invs), Decimal("0"))
        totals[cur] += amount
        rows.append({"company": company, "gl": gl, "cost_center": cc, "currency": cur,
                     "invoices": len(invs), "amount": money_text(amount)})
    total_rows = [{"currency": c, "amount": money_text(a),
                   "invoices": sum(r["invoices"] for r in rows if r["currency"] == c)}
                  for c, a in sorted(totals.items())]
    return table("accrual", "Not Recorded by Company, GL and Cost Center",
                 [col("company", "Company"), col("gl", "GL"), col("cost_center", "Cost Center"),
                  col("currency", "Currency"), col("invoices", "Invoices", "int"),
                  col("amount", "Amount", "money")], rows,
                 note=no_amount_note(
                     "The accrual list: invoices received but not yet recorded in SAP "
                     "(Pending and Ready to Record). Each currency is summed on its own.",
                     [i for g in groups.values() for i in g]),
                 total={"label": "Total", "rows": total_rows})


def vendor_table(invoices: Sequence[Invoice], start: date, end: date) -> dict[str, Any]:
    groups: dict[tuple[str, str], list[Invoice]] = defaultdict(list)
    for inv in invoices:
        got = inv.date_received
        if inv.status == Status.VOID or not got or not start <= got <= end:
            continue
        groups[(inv.vendor_name or NONE, (inv.currency or "USD").upper())].append(inv)
    rows = [{"vendor": v, "currency": c, "invoices": len(invs),
             "amount": money_text(sum((i.amount or Decimal("0") for i in invs), Decimal("0")))}
            for (v, c), invs in groups.items()]
    rows.sort(key=lambda r: (-r["invoices"], r["vendor"].casefold(), r["currency"]))
    return table("per_vendor", "Invoices per Vendor",
                 [col("vendor", "Vendor"), col("currency", "Currency"),
                  col("invoices", "Invoices", "int"), col("amount", "Amount", "money")], rows,
                 note=no_amount_note("Invoices received in the range, Void left out.",
                                     [i for g in groups.values() for i in g]),
                 chart={"type": "bar", "label_key": "vendor", "value_key": "invoices",
                        "limit": 10, "title": "Invoices per Vendor"})


def month_table(invoices: Sequence[Invoice], today: date) -> dict[str, Any]:
    """The last 12 months (not the range): invoices received per month."""
    months = []
    y, m = today.year, today.month
    for _ in range(12):
        months.append(f"{y:04d}-{m:02d}")
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    months.reverse()
    groups: dict[tuple[str, str], list[Invoice]] = defaultdict(list)
    for inv in invoices:
        if inv.status == Status.VOID or not inv.date_received:
            continue
        key = f"{inv.date_received:%Y-%m}"
        if key in months:
            groups[(key, (inv.currency or "USD").upper())].append(inv)
    rows = [{"month": k, "currency": c, "invoices": len(invs),
             "amount": money_text(sum((i.amount or Decimal("0") for i in invs), Decimal("0")))}
            for (k, c), invs in sorted(groups.items())]
    per = {mo: sum(r["invoices"] for r in rows if r["month"] == mo) for mo in months}
    return table("per_month", "Invoices per Month",
                 [col("month", "Month"), col("currency", "Currency"),
                  col("invoices", "Invoices", "int"), col("amount", "Amount", "money")], rows,
                 note=no_amount_note(
                     "Invoices received in each of the last 12 months, whatever the range.",
                     [i for g in groups.values() for i in g]),
                 chart={"type": "column", "labels": list(per), "values": list(per.values()),
                        "title": "Invoices Received per Month", "name": "Invoices"})


def all_tables(
    invoices: Sequence[Invoice], people: Mapping[str, rs.Person], items: Sequence[rs.Item],
    sent: Sequence[rs.SentRecord], status_changed: Callable[[int, date], date | None],
    chase_ids: set[int], today: date, start: date, end: date,
) -> list[dict[str, Any]]:
    by_id = {i.id: i for i in invoices}
    return [
        *open_tables(invoices, people, items),
        *aging_tables(invoices, today, chase_ids),
        days_table(invoices, start, end),
        reminders_table(sent, by_id, status_changed, start, end),
        accrual_table(invoices),
        vendor_table(invoices, start, end),
        month_table(invoices, today),
    ]


_SHEET_BAD = re.compile(r"[\\/*?:\[\]]")


def _cell(kind: str, value: Any) -> Any:
    if value is None or value == "":
        return None
    if kind == "money":
        return Decimal(str(value))
    if kind in ("int", "days"):
        try:
            return Decimal(str(value)) if "." in str(value) else int(value)
        except (ValueError, ArithmeticError):
            return value
    if kind == "date":
        try:
            return date.fromisoformat(str(value))
        except ValueError:
            return value
    return value


_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def _put(ws: Any, values: Sequence[Any]) -> None:
    """Append a row; a text cell that starts like a formula is stored as plain text, never
    run (a vendor name or a note could be anything)."""
    ws.append([None] * len(values))
    row = ws.max_row
    for col_no, v in enumerate(values, start=1):
        cell = ws.cell(row=row, column=col_no)
        cell.value = v
        if isinstance(v, str) and v.startswith(_FORMULA_START):
            cell.data_type = "s"


def workbook_bytes(tables: Sequence[dict[str, Any]], title: str, today: date) -> bytes:
    """One sheet per table (header row, the rows, then any totals), as an .xlsx."""
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    used: set[str] = set()
    for t in tables:
        name = _SHEET_BAD.sub("", t["title"])[:31] or t["id"]
        n = 2
        while name.casefold() in used:
            name = f"{name[:28]} {n}"
            n += 1
        used.add(name.casefold())
        ws = wb.create_sheet(name)
        _put(ws, [t["title"]])
        if t.get("note"):
            _put(ws, [t["note"]])
        _put(ws, [f"As of {today:%m/%d/%Y}. {title}"])
        _put(ws, [c["label"] for c in t["columns"]])
        for r in t["rows"]:
            _put(ws, [_cell(c["kind"], r.get(c["key"])) for c in t["columns"]])
        for tr in (t.get("total") or {}).get("rows", []):
            _put(ws, [t["total"]["label"]] + [_cell(c["kind"], tr.get(c["key"]))
                                              for c in t["columns"][1:]])
        for row in ws.iter_rows():
            for cell in row:
                if isinstance(cell.value, Decimal):
                    cell.number_format = "#,##0.00"
        for i, c in enumerate(t["columns"], start=1):
            letter = openpyxl.utils.get_column_letter(i)
            ws.column_dimensions[letter].width = max(14, len(c["label"]) + 4)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def write_new_file(folder: Path, stem: str, data: bytes) -> Path:
    """A NEW ``<stem>.xlsx`` in ``folder`` (``(2)``, ``(3)``... when taken). Never overwrites."""
    folder.mkdir(parents=True, exist_ok=True)
    for n in range(1, 1000):
        path = folder / (f"{stem}.xlsx" if n == 1 else f"{stem} ({n}).xlsx")
        try:
            with path.open("xb") as fh:
                fh.write(data)
        except FileExistsError:
            continue
        return path
    raise FileExistsError(f"no free name for {stem} in {folder}")


__all__ = ["all_tables", "date_range", "band_label", "money_text", "workbook_bytes",
           "write_new_file"]
