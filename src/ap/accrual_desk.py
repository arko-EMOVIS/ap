"""The Accrual screen's Python side: the month as it is now, and what a person chooses there.

The matching of the tracker with SAP takes the longest, so it is kept while its files, the marks
and the settings stay the same. A tick or a coding only makes the rows again.
"""

from __future__ import annotations

import math
import re
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

from ap.accrual import _Month
from ap.accrual_coding import coding_of, cost_of
from ap.accrual_model import Accrual, AccrualChoice, AccrualCoding, AccrualRow, ChosenLine
from ap.accrual_store import FACTS, MONTH, AccrualStore, Kept, earlier, said, same
from ap.activity import Activity
from ap.duplicates import plain_number
from ap.engine.loading import load_exports, load_tracker
from ap.engine.result import analyse, build
from ap.engine.util import same_vendor_name, using
from ap.errors import APError
from ap.io.safe import WriteArea
from ap.model import Act, EngineInput, Invoice, Recorded
from ap.new_invoice_model import NewInvoice

KIND = "accrual"
FIRST_DAYS = 10  # of a month, in which the one before is still being closed
BACK = 12  # months to select from
MOST = 50  # lines of one split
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


class AccrualDesk:
    def __init__(
        self, area: WriteArea, folder: Path, backups: Path, activity: Activity, *,
        now: Callable[[], datetime],
    ) -> None:  # fmt: skip
        self.activity = activity
        self.store = AccrualStore(area, folder, backups, now=now)
        self._lock = threading.Lock()  # one calculation at a time
        self._choosing = threading.Lock()
        self._made: tuple[EngineInput, Any, Any, dict[str, Any]] | None = None
        self.matched = 0  # how often it was made, for the tests

    # -- the month ---------------------------------------------------------------------------------
    def month(self, month: str, inputs: Inputs) -> Accrual:
        return self._month(month, inputs, self.store.load())

    def chosen(self, month: str, inputs: Inputs) -> dict[str, dict[str, Any]]:
        """What a person chose in the month, by the ids of now."""
        found = self._of(month, inputs, self.store.load())
        return {k: said(v.choice) for k, v in found.items() if not v.empty}

    def _month(self, month: str, inputs: Inputs, kept: dict[str, dict[str, Kept]]) -> Accrual:
        choices = {k: v.choice for k, v in self._of(month, inputs, kept).items() if not v.empty}
        with self._lock, using(inputs.read.setup):
            work = self._matching(month, inputs.read, earlier(kept, month))
            out = work.all(choices, inputs.recorded, inputs.new)
        out.warnings = [*self.store.warnings, *inputs.warnings, *out.warnings]
        return out

    def _matching(self, month: str, read: EngineInput, before: list) -> Any:
        """What ``ap.accrual.accrue`` makes before it looks at the choices."""
        if self._made and _same(self._made[0], read):
            _, run, review, months = self._made
        else:
            self._made = None  # what was kept is large
            run = analyse(read, load_exports(read.exports), load_tracker(read.tracker),
                          lambda _: None)  # fmt: skip
            review, months = build(read, run), {}
            self._made = read, run, review, months
            self.matched += 1
        if month not in months or months[month][0] != before:
            months[month] = before, _Month(run, review, month, before)
        return months[month][1]

    @staticmethod
    def _of(month: str, inputs: Inputs, kept: dict[str, dict[str, Kept]]) -> dict[str, Kept]:
        """The month's entries by the ids of now. An invoice gets another id when its vendor gets
        an ID, or when it moves from New Invoices to the tracker: its choice goes with it when
        only one invoice can be the one."""
        mine = dict(kept.get(month, {}))
        ids = {i.id for i in inputs.invoices} | {f"new|{i.id}" for i in inputs.new}
        by_number: dict[str, list[Invoice]] = {}
        for i in inputs.invoices:
            by_number.setdefault(plain_number(i.number), []).append(i)
        for key in [k for k in mine if k not in ids]:
            c = mine[key].choice
            fit = [
                i for i in by_number.get(plain_number(c.number or ""), []) if plain_number(i.number)
                and same_vendor_name(i.vendor, c.vendor) and i.id not in mine
                and (c.amount_was is None or abs(i.amount - c.amount_was) < CENT)
            ]  # fmt: skip
            if len(fit) == 1:
                mine[fit[0].id] = mine.pop(key)
        return mine

    def months(self, today: date) -> list[str]:
        """The newest first: the last year, and any other with a choice in it."""
        last = [shifted(f"{today:%Y-%m}", -n) for n in range(BACK)]
        old = {
            m for m, some in self.store.load().items() if any(not k.empty for k in some.values())
        }
        return sorted({*last, *old}, reverse=True)

    # -- choosing ----------------------------------------------------------------------------------
    def choose(
        self, month: str, invoice: str, change: dict[str, Any], inputs: Inputs
    ) -> Act | None:
        """One change to what is chosen for an invoice: ``on``, ``amount``, ``coding``, ``part``
        (with its ``coding``), ``lines`` or ``net``; None or empty is AP's own answer again.
        Gives None when nothing changed."""
        if not MONTH.fullmatch(month):
            raise APError("invalid_input", "That month is not valid.")
        with self._choosing:
            kept = self.store.load()
            before = self._of(month, inputs, kept).get(invoice)
            row = next((r for r in self._month(month, inputs, kept).rows if r.id == invoice), None)
            facts = self._facts(invoice, row, inputs)
            old = before.choice if before else AccrualChoice()
            if other_invoice(old, facts):
                old = AccrualChoice()
            new, text = self._changed(old, change, row, facts)
            if said(new) == said(old) and all(getattr(new, f) == getattr(old, f) for f in FACTS):
                return None
            saved = Kept(at=self.store.now(), choice=new, company=facts.company,
                         vendor_id=facts.vendor_id, currency=facts.currency)  # fmt: skip
            self.store.put(month, invoice, saved)
            undo = {
                "do": KIND, "key": f"{month}|{invoice}", "month": month, "invoice": invoice,
                "made": saved.model_dump(mode="json"),
                "before": before.model_dump(mode="json") if before else None,
            }  # fmt: skip
            who = f"{facts.vendor} {facts.number}".strip()
            return self.activity.add(KIND, f"Accrual {month_name(month)}, {who}: {text}", undo)

    @staticmethod
    def _facts(invoice: str, row: AccrualRow | None, inputs: Inputs) -> AccrualRow:
        """What is known of the invoice, also of one that is not in the month's list."""
        if row is not None:
            return row
        i = next((i for i in inputs.invoices if i.id == invoice), None)
        if i is None:
            raise APError("not_found", "AP does not know that invoice. Refresh, then try again.")
        return AccrualRow(
            id=i.id, row=i.row, company=i.company, vendor_id=i.vendor_id, vendor=i.vendor,
            number=i.number, currency=i.currency, amount=i.amount, on=False, match="No Match",
        )  # fmt: skip

    def _changed(
        self, old: AccrualChoice, change: dict[str, Any], row: AccrualRow | None, now: AccrualRow
    ) -> tuple[AccrualChoice, str]:
        """The new choice, and what was done in words."""
        new, cur = old.model_copy(deep=True), now.currency
        seen = {was: getattr(now, name) for was, name in FACTS.items()}
        if row is None:  # not in the month's list: its GR is not known
            seen |= {"gr_was": None, "credits_was": None}
        if new.number is None:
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
        month, invoice = str(saved.get("month")), str(saved.get("invoice"))
        before = Kept.model_validate(saved["before"]) if saved.get("before") else None
        made = Kept.model_validate(saved.get("made"))
        with self._choosing:
            now = self.store.load().get(month, {}).get(invoice)
            if same(now, before):
                return  # it is as it was already
            put = before or Kept(at=self.store.now(), company=made.company)
            self.store.put(month, invoice, put, only=made)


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


def other_invoice(choice: AccrualChoice, now: AccrualRow) -> bool:
    """The choice is about an invoice that had this id before (``ap.accrual`` does not use it)."""
    if choice.number is not None and choice.number.strip() != now.number:
        was, number = plain_number(choice.number), plain_number(now.number)
        if not (was and was == number):
            return True
    if choice.vendor is None or same_vendor_name(choice.vendor, now.vendor):
        return False
    return choice.vendor.strip().casefold() != now.vendor.strip().casefold()
