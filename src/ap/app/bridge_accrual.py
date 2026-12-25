"""Accrual: the month, what a person chooses in it, and the table to copy. One part of ``Api``
(``bridge.py``). pywebview gives each call its own thread, so the page never waits for it."""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Any

from pydantic import BaseModel, Field, StringConstraints

from ap import accrual_table
from ap.accrual_desk import default_month
from ap.app.bridge_base import _api

if TYPE_CHECKING:
    from ap.workspace import Workspace

Month = Annotated[str, StringConstraints(pattern=r"^20\d\d-(0[1-9]|1[0-2])$")]


class _MonthIn(BaseModel):
    month: Month | None = None


class _ChoiceIn(BaseModel):
    month: Month
    invoice: Annotated[str, StringConstraints(min_length=1, max_length=600)]
    change: Annotated[dict[Annotated[str, StringConstraints(max_length=20)], Any],
                      Field(min_length=1, max_length=2)]  # fmt: skip


class AccrualApi:
    def _need(self) -> Workspace:  # Api has it
        raise NotImplementedError

    def _accrual(self, month: str) -> dict[str, Any]:
        ws = self._need()
        found, chosen = ws.accrual_page(month)
        return {
            "month": month,
            "months": ws.accruals.months(ws.today()),
            "choices": chosen,
            "accrual": found.model_dump(mode="json"),
        }

    @_api
    def accrual(self, month: Any = None) -> dict[str, Any]:
        """The month's invoices with their codings. Without a month: the one a person needs now."""
        asked = _MonthIn(month=month).month
        return self._accrual(asked or default_month(self._need().today()))

    @_api
    def choose_accrual(
        self, month: Any = None, invoice: Any = None, change: Any = None
    ) -> dict[str, Any]:
        """Saves one change (``AccrualDesk.choose``), and gives the month as it is with it."""
        data = _ChoiceIn(month=month, invoice=invoice, change=change)
        act = self._need().choose_accrual(data.month, data.invoice, data.change)
        return {**self._accrual(data.month), "act": act.id if act else ""}

    @_api
    def accrual_table(self, month: Any = None) -> dict[str, Any]:
        """What Copy Table puts on the clipboard, and how many lines have no coding."""
        found = self._need().accrual(_MonthIn(month=month).month or default_month(
            self._need().today()))  # fmt: skip
        rows = accrual_table.table(found)
        return {
            "text": accrual_table.as_text(rows), "html": accrual_table.as_html(rows),
            "lines": len(rows), "uncoded": accrual_table.uncoded(rows),
        }  # fmt: skip
