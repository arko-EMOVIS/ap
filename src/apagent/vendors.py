"""The vendor list and each vendor's past POs, built from the tracker's history.

Pure: takes tracker rows, returns plain data, reads no files.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable, Sequence
from datetime import date

from pydantic import BaseModel, ConfigDict

from apagent.io.tracker import TrackerRow
from apagent.match_exceptions import PastUse
from apagent.match_rules import Invoice


class Vendor(BaseModel):
    model_config = ConfigDict(frozen=True)

    supplier_id: str
    names: tuple[str, ...]  # most used first (ties: alphabetical)
    companies: tuple[str, ...]  # company codes it was invoiced in, sorted
    invoices: int  # number of tracker rows


def _supplier_key(vendor_id: str) -> str:
    return vendor_id.strip().lstrip("0")


def vendor_master(rows: Sequence[TrackerRow]) -> dict[str, Vendor]:
    spellings: dict[str, dict[str, Counter[str]]] = defaultdict(lambda: defaultdict(Counter))
    companies: dict[str, set[str]] = defaultdict(set)
    counts: Counter[str] = Counter()
    for row in rows:
        if not row.vendor_id or not row.vendor_name:
            continue
        key = _supplier_key(row.vendor_id)
        name = row.vendor_name.strip()
        spellings[key][name.casefold()][name] += 1
        counts[key] += 1
        if row.company:
            companies[key].add(row.company)
    master: dict[str, Vendor] = {}
    for key, by_name in spellings.items():
        # One entry per name (case-insensitive), spelled the most common way.
        found = [
            (sum(spell.values()), sorted(spell.items(), key=lambda kv: (-kv[1], kv[0]))[0][0])
            for spell in by_name.values()
        ]
        found.sort(key=lambda item: (-item[0], item[1]))
        master[key] = Vendor(
            supplier_id=key,
            names=tuple(name for _, name in found),
            companies=tuple(sorted(companies[key])),
            invoices=counts[key],
        )
    return master


def past_pos(
    rows: Sequence[TrackerRow],
    read_cell: Callable[[str | None], Sequence[str]],
) -> dict[tuple[str, str], tuple[PastUse, ...]]:
    """For each (company, supplier ID): the POs its rows used, most used first."""
    times: dict[tuple[str, str], Counter[str]] = defaultdict(Counter)
    last: dict[tuple[str, str], dict[str, date]] = defaultdict(dict)
    for row in rows:
        if not row.company or not row.vendor_id:
            continue
        key = (row.company, _supplier_key(row.vendor_id))
        when = row.invoice_date or row.date_received
        for po in set(read_cell(row.pr_po)):
            times[key][po] += 1
            if when and (po not in last[key] or when > last[key][po]):
                last[key][po] = when
    return {
        key: tuple(
            PastUse(po=po, times=n, last_used=last[key].get(po))
            for po, n in sorted(counter.items(), key=lambda item: (-item[1], item[0]))
        )
        for key, counter in times.items()
    }


def to_invoice(row: TrackerRow) -> Invoice | None:
    """The matching's view of a tracker row; None when it cannot be matched at all."""
    if not row.company or row.amount is None:
        return None
    return Invoice(
        key=f"row{row.row}",
        company=row.company,
        vendor_id=row.vendor_id,
        invoice_number=row.invoice_number or "",
        invoice_date=row.invoice_date,
        date_received=row.date_received,
        currency=row.currency,
        amount=row.amount,
        gst=row.gst,
        qst=row.qst,
        pr_po=row.pr_po,
        split=None,
    )
