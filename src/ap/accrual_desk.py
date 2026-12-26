"""The Accrual screen's Python side: the month as it is now, and what a person chooses there.

The matching of the tracker with SAP takes the longest, so it is kept while its files, the marks
and the settings stay the same. A tick or a coding only makes the rows again.
"""

from __future__ import annotations

import math
import re
import secrets
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

from ap.accrual import Matched
from ap.accrual_coding import coding_of, cost_of, worst
from ap.accrual_model import Accrual, AccrualChoice, AccrualCoding, AccrualRow, ChosenLine
from ap.accrual_store import FACTS, MONTH, AccrualStore, Kept, Outdated, earlier, said, same
from ap.accrual_who import Invoices, Who, may_be, same_one
from ap.activity import Activity
from ap.engine.util import unique
from ap.errors import APError
from ap.io.safe import WriteArea
from ap.model import Act, EngineInput, Invoice, Recorded
from ap.new_invoice_model import NewInvoice

KIND = "accrual"
FIRST_DAYS = 10  # of a month, in which the one before is still being closed
BACK = 12  # months to select from
MOST = 50  # lines of one split
TRIES = 5
UNSURE = ("What you chose for an invoice with this number is not used: AP cannot tell which one it "
          "was for. Check this one and choose again.")  # fmt: skip
CENT = 0.005
NAMES = ("January February March April May June July August September October November "
         "December").split()  # fmt: skip
SIGNS = {"USD": "$", "CAD": "CAD$", "EUR": "€", "GBP": "£", "MXN": "MXN$"}
CODE = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._/-]{0,39}")


def default_month(today: date) -> str:
    """The month just ended during the first 10 days of a month, else the present one."""
    return shifted(f"{today:%Y-%m}", -1 if today.day <= FIRST_DAYS else 0)


def shifted(month: str, by: int) -> str:
    n = int(month[:4]) * 12 + int(month[5:]) - 1 + by
    return f"{n // 12}-{n % 12 + 1:02d}"


def month_name(month: str) -> str:
    return f"{NAMES[int(month[5:]) - 1]} {month[:4]}"


def written(amount: float, currency: str) -> str:
    text = f"{SIGNS.get(currency, f'{currency} ' if currency else '')}{abs(amount):,.2f}"
    return f"({text})" if amount < 0 else text


# -- what a person typed -----------------------------------------------------------------------
def typed_amount(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float) or not (
        math.isfinite(value) and abs(value) < 1e12
    ):  # fmt: skip
        raise APError("invalid_input", "Enter an amount, such as 1,234.50.")
    return round(float(value), 2)


def typed_coding(value: Any) -> AccrualCoding:
    """A GL, and a WBS or a cost center: ``{"gl", "cost"}`` as a person types it, or a coding AP
    offered (``{"gl", "wbs", "cost_center"}``)."""
    if not isinstance(value, dict) or not all(isinstance(v, str) for v in value.values()):
        raise APError("invalid_input", "Enter a GL, and a WBS or cost center.")
    if set(value) == {"gl", "cost"}:
        wbs, center = cost_of(value["cost"])
        coding = coding_of(" ".join(value["gl"].split()), wbs, center)
    elif set(value) <= set(AccrualCoding.model_fields):
        coding = AccrualCoding(**value)
    else:
        raise APError("invalid_input", "Enter a GL, and a WBS or cost center.")
    for name, text in (("GL", coding.gl), ("WBS", coding.wbs), ("cost center", coding.cost_center)):
        if text and not CODE.fullmatch(text):
            raise APError("invalid_input", f"That {name} is not valid.")
    if not coding.gl:
        raise APError("invalid_input", "Enter a GL.")
    return coding


@dataclass
class Inputs:
    """What the month is made from. ``read``: what the last refresh gave the engine."""

    read: EngineInput
    recorded: Mapping[str, Recorded] = field(default_factory=dict)
    new: list[NewInvoice] = field(default_factory=list)
    invoices: list[Invoice] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass
class _Found:
    """The entries of a month, by the ids of now."""

    of: dict[str, tuple[str, Kept]] = field(default_factory=dict)  # with its key in the file
    unsure: dict[str, tuple[str, Kept]] = field(default_factory=dict)  # may be about this invoice
    unused: list[Kept] = field(default_factory=list)  # about none, or AP cannot tell which


def _find(entries: dict[str, Kept], there: Invoices) -> _Found:
    out = _Found()
    for key, one in sorted(entries.items(), key=lambda x: x[1].at):  # the newest counts
        now, maybe = there.find(one.who)
        if now:
            out.of[now] = key, one
        elif not one.empty:
            out.unsure |= {k: (key, one) for k in maybe}
            out.unused.append(one)
    out.unsure = {
        k: x for k, x in out.unsure.items()
        if k not in out.of or out.of[k][1].empty or out.of[k][1].at < x[1].at
    }  # fmt: skip
    return out


def _in_force(entries: dict[str, Kept], there: Invoices) -> list[Kept]:
    """The entries that no newer one about the same invoice replaced. An invoice of another year is
    not in the tracker any more."""
    found = _find(entries, there)
    now = [one for _, one in found.of.values()]
    return now + [
        x for x in found.unused
        if not any(may_be(x.who, y.who) and y.at > x.at for y in entries.values())
    ]  # fmt: skip


def _what(choice: AccrualChoice, currency: str) -> str:
    """The choice in words."""
    out = [] if choice.on is None else ["included" if choice.on else "left out"]
    if choice.amount is not None:
        out.append(f"amount {written(choice.amount, currency)}")
    out += unique(f"coding {coded(c)}" for c in (choice.coding, *choice.parts.values()) if c)
    if choice.lines:
        each = [f"{written(x.amount, currency)} on {coded(x.coding)}" for x in choice.lines]
        out.append(f"split over {', '.join(each)}")
    return ", ".join(out + ["a line netted against another"] * bool(choice.net))


def _not_used(one: Kept) -> str:
    who = one.who
    name = f"{who.company} {who.vendor} {who.number or 'without an invoice number'}"
    name += f", {written(who.amount, who.currency)}"
    return (f"What you chose for {name} is not used ({_what(one.choice, who.currency)}): AP cannot "
            "tell which invoice in the tracker it is now. To remove "
            "this note, undo it in History.")  # fmt: skip


class AccrualDesk:
    def __init__(
        self, area: WriteArea, folder: Path, backups: Path, activity: Activity, *,
        now: Callable[[], datetime],
    ) -> None:  # fmt: skip
        self.activity = activity
        self.store = AccrualStore(area, folder, backups, now=now)
        self._lock = threading.Lock()  # one calculation at a time
        self._choosing = threading.Lock()
        self._made: Matched | None = None
        self.matched = 0  # how often it was made, for the tests

    # -- the month ---------------------------------------------------------------------------------
    def month(self, month: str, inputs: Inputs) -> Accrual:
        return self.page(month, inputs)[0]

    def page(self, month: str, inputs: Inputs) -> tuple[Accrual, dict[str, dict[str, Any]]]:
        """The month, and what a person chose in it by the ids of now."""
        kept = self.store.load()
        there = Invoices(inputs.invoices, inputs.new)
        found = _find(kept.get(month, {}), there)
        chosen = {k: said(one.choice) for k, (_, one) in found.of.items() if not one.empty}
        return self._month(month, inputs, kept, found, there), chosen

    def _month(
        self, month: str, inputs: Inputs, kept: dict[str, dict[str, Kept]], found: _Found,
        there: Invoices,
    ) -> Accrual:
        choices = {k: one.choice for k, (_, one) in found.of.items() if not one.empty}
        before = {m: _in_force(some, there) for m, some in kept.items() if m < month}
        with self._lock:
            if self._made is None or not _same(self._made.inp, inputs.read):
                self._made = None  # what was kept is large
                self._made = Matched(inputs.read)
                self.matched += 1
            out = self._made.accrual(month, choices, earlier=earlier(before, month),
                                     recorded=inputs.recorded, new=inputs.new)  # fmt: skip
        out.warnings = [*self.store.warnings, *inputs.warnings, *out.warnings,
                        *(_not_used(one) for one in found.unused)]  # fmt: skip
        for row in out.rows:
            if row.id in found.unsure:
                row.notes.insert(0, UNSURE)
                for x in (row, *row.lines):
                    x.match = worst(x.match, "Check")
        return out

    def months(self, today: date) -> list[str]:
        """The newest first: the last year, and any other with a choice in it."""
        last = [shifted(f"{today:%Y-%m}", -n) for n in range(BACK)]
        old = {
            m for m, some in self.store.load().items() if any(not k.empty for k in some.values())
        }
        return sorted({*last, *old}, reverse=True)

    # -- choosing ----------------------------------------------------------------------------------
    def choose(
        self, month: str, invoice: str, change: dict[str, Any], inputs: Inputs,
        about: dict[str, Any] | None = None,
    ) -> Act | None:
        """One change to what is chosen for an invoice: ``on``, ``amount``, ``coding``, ``part``
        (with its ``coding``), ``lines`` or ``net``; None or empty is AP's own answer again.
        Gives None when nothing changed. ``about``: the company, number and amount that the person
        saw with that id."""
        if not MONTH.fullmatch(month):
            raise APError("invalid_input", "That month is not valid.")
        there = Invoices(inputs.invoices, inputs.new)
        who = there.get(invoice)
        if who is None:
            raise APError("not_found", "AP does not know that invoice. Refresh, then try again.")
        if about is not None and not _is(who, about):
            raise APError("changed", "The tracker changed. Look at the invoice again.")
        with self._choosing:
            for _ in range(TRIES):
                try:
                    return self._choose(month, who, change, inputs, there)
                except Outdated:  # another window saved at this moment: look at what it says now
                    continue
        raise APError("changed", "Another window is changing the accrual. Try again.")

    def _choose(
        self, month: str, who: Who, change: dict[str, Any], inputs: Inputs, there: Invoices
    ) -> Act | None:
        kept = self.store.load()
        found = _find(kept.get(month, {}), there)
        page = self._month(month, inputs, kept, found, there)
        row = next((r for r in page.rows if r.id == who.id), None)
        key, before = found.of.get(who.id, (secrets.token_hex(8), None))
        old = before.choice if before else AccrualChoice()
        if before:
            before = before.model_copy(update={"who": who})
        if who.id in found.unsure and not before:
            other, unsure = found.unsure[who.id]
            # chosen again: this takes the place of the one AP cannot use, when it can be about no
            # other invoice. Else that one stays, and is named until it is undone
            if who.alone and may_be(unsure.who, who):
                key, before = other, unsure
        new, text = self._changed(old, change, row, row or _facts(who))
        if said(new) == said(old) and who.id not in found.unsure and (
            not said(new) or all(getattr(new, f) == getattr(old, f) for f in FACTS)
        ):  # fmt: skip
            return None

        def still(entries: dict[str, Kept]) -> bool:
            now = _find(entries, there)
            return (now.of.get(who.id), now.unsure.get(who.id)) == (
                found.of.get(who.id), found.unsure.get(who.id))  # fmt: skip

        saved = Kept(at=self.store.now(), who=who, choice=new)
        self.store.put(month, key, saved, still)
        undo = {
            "do": KIND, "key": f"{month}|{key}", "month": month, "entry": key,
            "made": saved.model_dump(mode="json"),
            "before": before.model_dump(mode="json") if before else None,
        }  # fmt: skip
        name = f"{who.vendor} {who.number}".strip()
        return self.activity.add(KIND, f"Accrual {month_name(month)}, {name}: {text}", undo)

    def _changed(
        self, old: AccrualChoice, change: dict[str, Any], row: AccrualRow | None, now: AccrualRow
    ) -> tuple[AccrualChoice, str]:
        """The new choice, and what was done in words."""
        new, cur = old.model_copy(deep=True), now.currency
        seen = {was: getattr(now, name) for was, name in FACTS.items()}
        if row is None:  # not in the month's list: its GR is not known
            seen |= {"gr_was": None, "credits_was": None}
        if not said(old):
            new = new.model_copy(update=seen)
        if set(change) == {"on"} and isinstance(change["on"], bool):
            new.on = change["on"]
            return new, "included" if new.on else "left out"
        if row is None:
            raise APError("not_found", "Add the invoice to the accrual first.")
        if _moved(old, now):  # typed for another amount, GR or currency: not used any more
            new.amount, new.lines, new.net = None, [], {}
        new = new.model_copy(update=seen)
        keys = {x.key for x in row.lines} | {k for x in row.lines for k in x.netted}
        if set(change) == {"amount"}:
            value = change["amount"]
            new.amount = None if value is None else typed_amount(value)
            if value is None:
                return new, "restored the amount"
            return new, f"amount to accrue {written(new.amount, cur)}"
        if set(change) == {"coding"}:
            new.coding = None if change["coding"] is None else typed_coding(change["coding"])
            return new, f"coding {coded(new.coding)}" if new.coding else "restored the coding"
        if set(change) == {"part", "coding"}:
            part = self._line(change["part"], keys)
            label = next((x.label for x in row.lines if x.key == part), "") or "one line"
            if change["coding"] is None:
                new.parts.pop(part, None)
                return new, f"restored the coding of {label}"
            new.parts[part] = typed_coding(change["coding"])
            return new, f"coding of {label} {coded(new.parts[part])}"
        if set(change) == {"lines"}:
            new.lines = self._lines(change["lines"], row)
            if not new.lines:
                return new, "removed the split"
            new.net = {}
            return new, f"split over {len(new.lines)} lines"
        if set(change) == {"net", "onto"}:
            return self._net(new, change, row, keys)
        raise APError("invalid_input", "AP does not know that change.")

    @staticmethod
    def _line(key: Any, keys: set[str]) -> str:
        if not isinstance(key, str) or key not in keys:
            raise APError("changed", "The lines of this invoice changed. Look at them again.")
        return key

    def _net(
        self, new: AccrualChoice, change: dict[str, Any], row: AccrualRow, keys: set[str]
    ) -> tuple[AccrualChoice, str]:
        one = self._line(change["net"], keys)
        if change["onto"] is None:
            new.net.pop(one, None)
            return new, "a line is on its own coding again"
        onto = self._line(change["onto"], keys)
        if one == onto or onto in new.net or one in new.net.values():
            raise APError("invalid_input", "Select another line.")
        new.net[one] = onto
        name = {x.key: x.label or x.key for x in row.lines}
        return new, f"{name.get(one, 'a line')} netted against {name.get(onto, 'another line')}"

    @staticmethod
    def _lines(value: Any, row: AccrualRow) -> list[ChosenLine]:
        if value in (None, []):
            return []
        if not isinstance(value, list) or len(value) > MOST or not all(
            isinstance(x, dict) and set(x) == {"amount", "coding"} for x in value
        ):  # fmt: skip
            raise APError("invalid_input", "Those lines are not valid.")
        lines = [
            ChosenLine(amount=typed_amount(x["amount"]), coding=typed_coding(x["coding"]))
            for x in value
        ]
        off = round(row.to_accrue - sum(x.amount for x in lines), 2)
        if abs(off) > CENT:
            more = "less" if off > 0 else "more"
            raise APError("invalid_input", f"The lines are {written(abs(off), row.currency)} "
                          f"{more} than the amount to accrue.")  # fmt: skip
        return lines

    def undo(self, saved: dict[str, Any]) -> None:
        """Puts back what was chosen before, while nobody changed it since."""
        month, key = str(saved.get("month")), str(saved.get("entry"))
        made = Kept.model_validate(saved.get("made"))
        put = Kept.model_validate(saved.get("before") or {**saved["made"], "choice": {}})

        def still(entries: dict[str, Kept]) -> bool:
            now = entries.get(key)
            return now is not None and same(now, made) and not any(
                k != key and x.at > now.at and same_one(x.who, made.who)
                for k, x in entries.items()
            )  # fmt: skip

        with self._choosing:
            entries = self.store.load().get(month, {})
            if not still(entries) and same(entries.get(key), put):
                return  # it is as it was already
            try:
                self.store.put(month, key, put, still)
            except Outdated as exc:
                raise APError("changed", "It changed again since, so nothing was undone.") from exc


def _same(a: EngineInput, b: EngineInput) -> bool:
    """The same refresh, the same marks and the same settings. Each refresh makes a new ``pdfs``."""
    small = {"pdfs", "pdf_folders", "state"}
    return a.pdfs is b.pdfs and a.model_dump(exclude=small) == b.model_dump(exclude=small)


def coded(c: AccrualCoding) -> str:
    return " / ".join(x for x in (c.gl, c.wbs or c.cost_center) if x)


def _moved(choice: AccrualChoice, now: AccrualRow) -> bool:
    """What a typed amount or split was about is not so any more (as in ``ap.accrual``)."""
    for name in ("amount_was", "gr_was", "credits_was"):
        was, today = getattr(choice, name), getattr(now, FACTS[name])
        if was is not None and (today is None or abs(was - today) >= CENT):
            return True
    return choice.currency_was not in (None, now.currency)



def _facts(who: Who) -> AccrualRow:
    """What is known of an invoice that is not in the month's list."""
    return AccrualRow(
        id=who.id, company=who.company, vendor_id=who.vendor_id, vendor=who.vendor,
        number=who.number, currency=who.currency, amount=who.amount, on=False, match="No Match",
    )  # fmt: skip


def _is(who: Who, about: dict[str, Any]) -> bool:
    """It is the invoice that the person saw: an id can be another row's after a refresh."""
    amount = about.get("amount")
    return (who.company, who.number) == (about.get("company"), about.get("number")) and (
        amount is None or abs(who.amount - amount) < CENT
    )
