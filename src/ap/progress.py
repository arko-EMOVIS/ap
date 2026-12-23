"""``ap-progress.json``: when AP first saw each invoice, its PR or PO, and its GR.

The SAP exports do not say when a PO was made, so "a PO before the invoice" can only be known from
what AP sees day by day. Each fact is written once and never changed. An invoice from before AP
began to watch (``start``) only tells that it had no PO by then, never that it had one in time.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from ap.errors import APError
from ap.io.jsondoc import JsonDoc
from ap.io.safe import WriteArea
from ap.model import Invoice, PurchaseOrder, SharedInvoice

log = logging.getLogger(__name__)

NAME = "ap-progress.json"
KEEP = timedelta(days=400)
LATE = timedelta(days=7)  # seen longer after it came, a PO proves nothing about that day
OPEN = ("no_po", "approval", "waiting_gr", "ready", "to_pay")

Had = Literal["yes", "no", "unsure"]


# -- what the file says ------------------------------------------------------------------------
@dataclass(frozen=True)
class Seen:
    seen: date  # the first day AP saw the invoice
    had: Had  # a PR or PO, on that day
    po: date | None = None  # the first day it had a PO
    gr: date | None = None  # the first day all of its GR was there
    posted: date | None = None  # the date of that GR in SAP, when AP could tell which one it is
    recorded: date | None = None


@dataclass(frozen=True)
class Watched:
    start: date | None = None
    invoices: dict[str, Seen] = field(default_factory=dict)

    def po_first(self, i: Invoice) -> bool | None:
        """Whether a PR or PO was there when the invoice came; None when nobody can know."""
        x = self.invoices.get(i.id)
        if x is None or self.start is None or i.received is None or i.received < self.start:
            return None
        if x.had == "no":
            return False
        return True if x.had == "yes" and x.seen - i.received <= LATE else None

    def came_early(self, i: Invoice) -> bool:
        """It was seen without a PR or PO: a fact, also for one from before AP began to watch."""
        x = self.invoices.get(i.id)
        return x is not None and x.had == "no"


def _day(value: Any) -> date | None:
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def watched(raw: dict[str, Any]) -> Watched:
    """The file as facts. A line that makes no sense is left out."""
    out = {}
    for key, x in raw["invoices"].items():
        seen = _day(x.get("seen")) if isinstance(x, dict) else None
        if seen is None or x.get("had") not in ("yes", "no", "unsure"):
            continue
        days = {k: _day(x.get(k)) for k in ("po", "gr", "posted", "recorded")}
        out[key] = Seen(seen=seen, had=x["had"], **days)
    return Watched(_day(raw.get("start")), out)


# -- what a refresh shows ----------------------------------------------------------------------
def needs_po(i: Invoice) -> bool:
    """Not a credit memo, and not one the tracker says needs no PO."""
    return i.stage != "na" and i.amount >= 0 and i.prpo.strip().upper() != "N/A"


def had_order(i: Invoice) -> Had:
    """Whether it has a PR or PO. A number that is only suggested, cancelled or not enough is
    neither a yes nor a no."""
    numbers = re.search(r"\d{6}", i.prpo) or i.po_numbers
    if i.stage == "no_po":
        maybe = numbers or any(f.casefold().startswith(("possible pr", "po on")) for f in i.flags)
        return "unsure" if maybe else "no"
    return "yes" if numbers else "unsure"


def _has_po(i: Invoice) -> bool:
    numbers = [*re.findall(r"\d{6,}", i.prpo), *i.po_numbers]
    return i.stage != "no_po" and any(re.fullmatch(r"45\d{8}", n) for n in numbers)


def _has_gr(i: Invoice) -> bool:
    return i.stage in ("ready", "to_pay", "paid") and i.gr.strip().upper() != "N/A"


def posted_days(pos: Iterable[PurchaseOrder], shared: Iterable[SharedInvoice]) -> dict[str, date]:
    """The date of the last GR that is known to be for each invoice."""
    out: dict[str, date] = {}
    grs = [(g.counts_for, g) for p in pos for g in p.grs]
    grs += [(s.invoice_id, g) for s in shared for x in s.shares for g in x.grs]
    for key, g in grs:
        if key and g.date and g.amount > 0:
            out[key] = max(out.get(key, g.date), g.date)
    return out


def _note(x: dict[str, Any], key: str, day: date | None) -> bool:
    if day is None or x.get(key):
        return False
    x[key] = day.isoformat()
    return True


def note_down(
    raw: dict[str, Any], invoices: Iterable[Invoice], posted: dict[str, date], today: date
) -> bool:
    """Put what is new in the file's content. False when there is nothing new."""
    changed = False
    if (start := _day(raw.get("start"))) is None:
        known = [d for x in raw["invoices"].values() if isinstance(x, dict)
                 if (d := _day(x.get("seen")))]  # fmt: skip
        start = min(known, default=today)
        raw["start"] = start.isoformat()
        changed = True
    have, still_open = raw["invoices"], set()
    for i in invoices:
        if not needs_po(i):
            continue
        if i.stage in OPEN:
            still_open.add(i.id)
        x = have.get(i.id)
        if x is None:
            recent = i.received is not None and i.received >= max(start, today - KEEP)
            if i.stage not in OPEN and not recent:
                continue
            x = have[i.id] = {"seen": today.isoformat(), "had": had_order(i)}
            changed = True
        elif not isinstance(x, dict):
            continue
        done = _has_gr(i)
        changed |= _note(x, "po", today if _has_po(i) else None)
        changed |= _note(x, "gr", today if done else None)
        changed |= _note(x, "posted", posted.get(i.id) if done else None)
        changed |= _note(x, "recorded", i.date_recorded)
    old = [
        key
        for key, x in have.items()
        if key not in still_open
        and isinstance(x, dict)
        and (seen := _day(x.get("seen")))
        and seen < today - KEEP
    ]
    for key in old:
        del have[key]
    return changed or bool(old)


class Progress:
    def __init__(
        self, area: WriteArea, folder: Path, backups: Path, *, now: Callable[[], datetime]
    ) -> None:
        self.doc = JsonDoc(
            area, folder / NAME, backups,
            section="invoices", kind=dict, what="The progress file", now=now,
        )  # fmt: skip

    def save(self, invoices: list[Invoice], posted: dict[str, date], today: date) -> Watched:
        """Write down what this refresh saw first. It is not worth failing a refresh for: when the
        file is locked, the next refresh tries again."""
        try:
            raw = self.doc.update(lambda raw: note_down(raw, invoices, posted, today))
        except (APError, OSError):
            log.warning("the progress file was not saved", exc_info=True)
            raw = self.doc.read()
            if self.doc.problem:  # a start made up here would pass old invoices off as new
                return watched(raw)
            note_down(raw, invoices, posted, today)
        return watched(raw)

    @property
    def warnings(self) -> list[str]:
        return list(self.doc.kept)
