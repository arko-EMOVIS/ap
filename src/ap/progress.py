"""``ap-progress.json``: when AP first saw each invoice, its PR or PO, and its GR.

The SAP exports do not say when a PO was made, so "a PO before the invoice" can only be known from
what AP sees day by day. These facts are about people, so what is not proven stays unknown: a
first day is written once, and "no PO" gives way when something shows otherwise. ``days`` are the
days AP looked: what came up while AP was closed has no known day.
"""

from __future__ import annotations

import json
import logging
import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from copy import deepcopy
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Literal, NamedTuple

from ap.blank_id import name_key
from ap.errors import APError
from ap.io.jsondoc import JsonDoc
from ap.io.safe import WriteArea, open_shared
from ap.model import Invoice, PurchaseOrder, SharedInvoice

log = logging.getLogger(__name__)

NAME = "ap-progress.json"
KEEP = timedelta(days=400)
LATE = timedelta(days=7)  # seen longer after it came, the first look proves nothing either way
GAP = timedelta(days=3)  # a weekend: with a longer one before it, a first day is not known
DATES = ("seen", "po", "gr", "posted", "recorded")
OPEN = ("vendor_setup", "no_po", "approval", "waiting_gr", "ready", "to_pay")

# what the engine's stage "no_po" rests on, for one whose stage is its vendor
NO_PO = {
    "no po", "new po needed", "part has no po yet", "possible pr/po found", "po on invoice",
    "pr cancelled", "pr not in exports", "replacement pr needed",
}  # fmt: skip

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
    received: date | None = None  # with the vendor, to know that it is the same invoice
    vendor: str = ""


@dataclass(frozen=True)
class Watched:
    start: date | None = None
    invoices: dict[str, Seen] = field(default_factory=dict)
    days: frozenset[date] = frozenset()  # AP looked

    def about(self, invoices: list[Invoice]) -> Watched:
        """Only what is surely about these invoices."""
        sure, named = {}, {i.id for i in invoices if i.vendor_id.strip()}
        before: dict[str, list[Seen]] = defaultdict(list)
        for key, x in self.invoices.items():
            if key not in named:  # another Vendor ID, or none, than any row has now
                before[key.split("|")[0]].append(x)
        for i in single(invoices):
            x = self.invoices.get(i.id)
            if x and (x.received, x.vendor) == (i.received, name_key(i.vendor)):
                sure[i.id] = _with_before(x, before[i.number.strip()]) if i.id in named else x
        return replace(self, invoices=sure)

    def known(self, day: date | None) -> date | None:
        """The day something was first seen, when AP had also looked shortly before it."""
        return day if day and any(day - GAP <= d < day for d in self.days) else None

    def po_first(self, i: Invoice) -> bool | None:
        """Whether a PR or PO was there when the invoice came; None when nobody can know."""
        x = self.invoices.get(i.id)
        if x is None or self.start is None or i.received is None or i.received < self.start:
            return None
        if x.had == "unsure" or x.seen - i.received > LATE:
            return None
        return x.had == "yes"

    def came_early(self, i: Invoice) -> bool:
        """AP saw it without a PR or PO: also true of one from before AP began to watch."""
        x = self.invoices.get(i.id)
        return x is not None and x.had == "no"


def _with_before(x: Seen, others: list[Seen]) -> Seen:
    """With what AP saw of the number before its Vendor ID was typed or corrected. One that came
    without a PO never becomes one that came with it."""
    same = [o for o in others if (o.received, o.vendor) == (x.received, x.vendor)]
    if any(o.had == "no" for o in same):
        return replace(x, had="no", seen=min(o.seen for o in [x, *same]))
    doubt = x.had == "yes" and any(o.had != "yes" for o in others)
    return replace(x, had="unsure") if doubt else x


def _day(value: Any) -> date | None:
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def _seen(x: Any) -> Seen | None:
    if not isinstance(x, dict) or x.get("had") not in ("yes", "no", "unsure"):
        return None
    dates = {k: _day(x.get(k)) for k in (*DATES, "received")}
    if dates["seen"] is None:
        return None
    return Seen(had=x["had"], vendor=str(x.get("vendor") or ""), **dates)


def _looked(raw: dict[str, Any]) -> set[date]:
    days = raw.get("days")
    return {d for x in (days if isinstance(days, list) else []) if (d := _day(x))}


def watched(raw: dict[str, Any]) -> Watched:
    """The file as facts. A line that makes no sense is left out."""
    found = {key: seen for key, x in raw["invoices"].items() if (seen := _seen(x))}
    return Watched(_day(raw.get("start")), found, frozenset(_looked(raw)))


# -- what a refresh shows ----------------------------------------------------------------------
def needs_po(i: Invoice) -> bool:
    """Not a credit memo, and not one the tracker says needs no PO."""
    return i.stage != "na" and i.amount >= 0 and i.prpo.strip().upper() != "N/A"


def single(invoices: list[Invoice]) -> list[Invoice]:
    """The ones whose id is theirs alone: with a number that no other row of the vendor has. The
    id of the others can be another invoice's tomorrow."""
    rows = Counter((i.number.strip(), i.vendor_id) for i in invoices)
    return [i for i in invoices if i.number.strip() and rows[i.number.strip(), i.vendor_id] == 1]


def lacks_po(i: Invoice) -> bool:
    """No PR or PO that is enough, whether or not its vendor is in SAP."""
    waits = i.stage == "vendor_setup" and any(f.casefold() in NO_PO for f in i.flags)
    return i.stage == "no_po" or waits


def to_check(i: Invoice) -> str:
    """Why nobody can say yet that it misses a PO or a GR, in a few words; empty when it is
    clear."""
    flags = {f.casefold() for f in i.flags}
    if "po number looks wrong" in flags:
        return "PO Number Looks Wrong"
    if lacks_po(i):
        if flags & {"po on invoice", "possible pr/po found"}:
            return "PO to Confirm"
        if flags & {"new po needed", "part has no po yet"}:
            return "PO Too Small"
        if re.search(r"\d{6}", i.prpo) or i.po_numbers:
            return "PR or PO to Check"
    return "GR to Check" if i.stage == "waiting_gr" and (i.doubt or i.unread) else ""


def had_order(i: Invoice) -> Had:
    """Whether it has a PR or PO. A number that is only suggested, cancelled, mistyped or not
    enough is neither a yes nor a no."""
    if lacks_po(i):
        return "unsure" if to_check(i) else "no"
    known = re.search(r"\d{6}", i.prpo) or i.po_numbers
    return "yes" if known and to_check(i) in ("", "GR to Check") else "unsure"


def _has_po(i: Invoice) -> bool:
    numbers = [*re.findall(r"\d{6,}", i.prpo), *i.po_numbers]
    return had_order(i) == "yes" and any(re.fullmatch(r"45\d{8}", n) for n in numbers)


def _has_gr(i: Invoice) -> bool:
    gr = i.gr.strip().upper()
    if i.stage == "vendor_setup":  # the GR does not wait for the vendor
        return gr == "YES"
    return i.stage in ("ready", "to_pay", "paid") and gr != "N/A"


class Posted(NamedTuple):
    first: date
    last: date


def posted_days(pos: Iterable[PurchaseOrder], shared: Iterable[SharedInvoice]) -> dict[str, Posted]:
    """SAP's dates of the first and the last GR that is known to be for each invoice."""
    out: dict[str, Posted] = {}
    grs = [(g.counts_for, g) for p in pos for g in p.grs]
    grs += [(s.invoice_id, g) for s in shared for x in s.shares for g in x.grs]
    for key, g in grs:
        if key and g.date and g.amount > 0:
            x = out.get(key, Posted(g.date, g.date))
            out[key] = Posted(min(x.first, g.date), max(x.last, g.date))
    return out


def _note(x: dict[str, Any], key: str, day: date | None) -> None:
    if day and not x.get(key):
        x[key] = day.isoformat()


def _look(x: dict[str, Any], i: Invoice, posted: Posted | None, today: date) -> None:
    """What one refresh adds to one invoice's record."""
    if x["had"] == "no":
        if posted and i.received and posted.first <= i.received:
            # a GR needs a PO. One of the same day does not tell which came first
            x["had"] = "yes" if posted.first < i.received else "unsure"
        elif x["seen"] == today.isoformat() and had_order(i) != "no":
            x["had"] = "unsure"  # entered on the day it was first seen: it may have been there
    done = _has_gr(i)
    _note(x, "po", today if _has_po(i) else None)
    _note(x, "gr", today if done else None)
    _note(x, "posted", posted.last if posted and done else None)
    _note(x, "recorded", i.date_recorded)


def _merge(raw: dict[str, Any], other: dict[str, Any]) -> None:
    """Bring in another PC's copy: the earliest dates, and "unsure" where the two differ."""
    starts = [d for r in (raw, other) if (d := _day(r.get("start")))]
    if starts:
        raw["start"] = min(starts).isoformat()
    raw["days"] = sorted(d.isoformat() for d in _looked(raw) | _looked(other))
    for key, x in other["invoices"].items():
        if (theirs := _seen(x)) is None:
            continue
        have = raw["invoices"].get(key)
        if have is None:
            raw["invoices"][key] = dict(x)
        elif ours := _seen(have):
            same = (ours.received, ours.vendor) == (theirs.received, theirs.vendor)
            if not same or ours.had != theirs.had:
                have["had"] = "unsure"
            for k in DATES if same else ():
                known = [d for d in (getattr(ours, k), getattr(theirs, k)) if d]
                if known:
                    have[k] = min(known).isoformat()


def note_down(
    raw: dict[str, Any],
    invoices: list[Invoice],
    posted: dict[str, Posted],
    today: date,
    copies: Iterable[dict[str, Any]] = (),
) -> bool:
    """Put what is new in the file's content. False when there is nothing new."""
    before = deepcopy(raw)
    for other in copies:
        _merge(raw, other)
    if (start := _day(raw.get("start"))) is None:
        known = [x.seen for x in map(_seen, raw["invoices"].values()) if x]
        start = min(known, default=today)
        raw["start"] = start.isoformat()
    looked = {*_looked(raw), today}
    raw["days"] = [d.isoformat() for d in sorted(looked) if d >= today - KEEP]

    have = raw["invoices"]
    for i in single(invoices):
        if not needs_po(i):
            continue
        x, ours = have.get(i.id), _seen(have.get(i.id))
        if x is not None and ours is None:
            continue  # nobody can read it: it stays as it is
        if ours is None:
            recent = i.received is not None and i.received >= max(start, today - KEEP)
            if i.stage not in OPEN and not recent:
                continue
        same = ours is not None and (ours.received, ours.vendor) == (i.received, name_key(i.vendor))
        if not same:
            # new, or not the invoice the record was about: then its first day is not known,
            # nor when the first look of the same day said something else
            first_day = ours is None or ours.seen == today and ours.had == had_order(i)
            x = have[i.id] = {
                "seen": today.isoformat(),
                "had": had_order(i) if first_day else "unsure",
                "received": i.received.isoformat() if i.received else "",
                "vendor": name_key(i.vendor),
            }
        _look(x, i, posted.get(i.id), today)

    still_open = {i.id for i in invoices if i.stage in OPEN}
    for key, x in list(have.items()):
        seen = _seen(x)
        if seen and key not in still_open and seen.seen < today - KEEP:
            del have[key]
    return raw != before


class Progress:
    def __init__(
        self, area: WriteArea, folder: Path, backups: Path, *, now: Callable[[], datetime]
    ) -> None:
        self.folder = folder
        self.doc = JsonDoc(
            area, folder / NAME, backups,
            section="invoices", kind=dict, what="The progress file", now=now,
        )  # fmt: skip

    def _copies(self) -> list[dict[str, Any]]:
        """OneDrive's conflict copies (``ap-progress-<PC name>.json``)."""
        out = []
        for path in sorted(self.folder.glob("ap-progress-*.json")):
            try:
                with open_shared(path) as fh:
                    other = json.loads(fh.read().decode("utf-8-sig"))
                if not isinstance(other["invoices"], dict):
                    raise TypeError("no invoices")
            except (OSError, ValueError, KeyError, TypeError, RecursionError):
                log.warning("could not read the conflict copy %s", path.name)
                continue
            out.append(other)
        return out

    def save(
        self, invoices: list[Invoice], posted: dict[str, Posted], today: date, *, fresh: bool = True
    ) -> Watched:
        """Write down what this refresh saw first. It is not worth failing a refresh for: when the
        file is locked, the next refresh tries again. With SAP exports that are not ``fresh``
        nothing is written: SAP may have a PO or a GR they do not show."""
        if not fresh:
            return watched(self.doc.read())
        copies = self._copies()
        try:
            raw = self.doc.update(lambda raw: note_down(raw, invoices, posted, today, copies))
        except (APError, OSError):
            log.warning("the progress file was not saved", exc_info=True)
            raw = self.doc.read()
            if self.doc.problem:  # a start made up here would pass old invoices off as new
                return watched(raw)
            note_down(raw, invoices, posted, today, copies)
        return watched(raw)

    @property
    def warnings(self) -> list[str]:
        return list(self.doc.kept)
