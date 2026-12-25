"""Update Cell: enter one value in the tracker open in Excel, when a person clicks (hard rule 3).

``ap.excel`` talks to Excel. Here is what may be entered and the way back: the value comes from AP's
own list, never from the page; the cell must still hold what AP read; and the history says what was
there before anything changes, so there is no update without an Undo.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import date
from typing import Any

from ap import excel, recorded
from ap.activity import Activity
from ap.errors import APError
from ap.model import Act, Invoice

KIND = "cell"
UseExcel = Callable[[], AbstractContextManager[tuple[excel.ExcelDoor, excel.Target]]]


def _shown(text: str, field: str) -> str:
    if field in excel.DATES and text[:4].isdigit() and text[4:5] == "-":
        try:
            day = date.fromisoformat(text[:10])
        except ValueError:
            return text
        return f"{day.month}/{day.day}/{day.year}"
    return text or "blank"


class Enterer:
    def __init__(
        self, use: UseExcel, activity: Activity, *, sleep: Callable[[float], None]
    ) -> None:
        self.use, self.activity, self.sleep = use, activity, sleep

    def enter(
        self, invoice: Invoice, field: str, reads: str, value: str,
        key: str = "", still: Callable[[], None] = lambda: None,
    ) -> tuple[dict[str, Any], Act | None]:  # fmt: skip
        """``reads`` is what AP read in the cell, ``value`` what goes in. ``key`` is the change this
        settles. No act: the cell had the value already."""
        with self.use() as (door, target):
            held = excel.look(door, target, invoice, field, sleep=self.sleep)
            wanted = date.fromisoformat(value) if field in excel.DATES else value
            if excel.reads_as(held.raw, field) == excel.reads_as(wanted, field):
                return {"cell": held.cell, "saves": True, "already": True}, None
            if excel.plain(held.text) != excel.plain(reads):
                raise APError(
                    "cell_changed",
                    f"{held.cell} now has “{_shown(held.text, field)}”, not "
                    f"“{_shown(reads, field)}”. Nothing was updated. Save the tracker and refresh.",
                )
            says = (
                f"{invoice.vendor} {invoice.number}, {field} {_shown(reads, field)} to "
                f"{_shown(value, field)}"
            )
            saved = {
                "do": KIND, "key": f"{invoice.id}|{field}|CELL", "invoice": invoice.id,
                "facts": recorded.facts(invoice), "field": field, "before": held.raw,
                "value": value, "change": key,
            }  # fmt: skip
            act = self.activity.add(KIND, f"Updated {held.cell}: {says}", saved, must=True)
            try:
                got = excel.put(
                    door, target, invoice, field,
                    was=held.raw, value=value, still=still, sleep=self.sleep,
                )  # fmt: skip
            except excel.NotConfirmed:
                self.activity.amend(act, f"Not confirmed: {held.cell}, {says}", saved)
                raise
            except BaseException:
                self.activity.amend(act, f"Not updated: {says}", None)
                raise
            return {**got, "already": False}, act

    def undo(self, saved: dict[str, Any], invoice: Invoice) -> None:
        """Put back what was there, unless the cell holds something else by now."""
        field, before = saved["field"], saved["before"]
        with self.use() as (door, target):
            held = excel.look(door, target, invoice, field, sleep=self.sleep)
            if excel.is_back(held.raw, before):
                return  # it is there already: never entered, or closed without saving
            value = saved["value"]
            wanted = date.fromisoformat(value) if field in excel.DATES else value
            if excel.reads_as(held.raw, field) != excel.reads_as(wanted, field):
                raise APError(
                    "cell_changed",
                    f"{held.cell} now has “{_shown(held.text, field)}”, which AP did not enter. "
                    "Correct it in the tracker.",
                )
            excel.put(
                door, target, invoice, field,
                was=held.raw, value=before, back=True, sleep=self.sleep,
            )  # fmt: skip
