"""The bridge for Metrics (AP_Design.md 5.8):
the counts and charts of the Metrics screen, each table exportable to a new dated workbook.

The numbers are in ``ap.app.metrics_service`` (plain functions on the database).
"""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ValidationError

from ap.app import metrics_service as ms
from ap.app import reminders_service as rs
from ap.app.bridge_base import ApiParts, _api, _invalid, error
from ap.record import HistoryAction, Status
from ap.remind_rules import load_remind

# Calls recorded for the browser preview by ``scripts/make_mock_data.py``.
RECORD: list[tuple[str, tuple]] = [
    ("metrics_overview", ("month", None, None)),
    ("metrics_overview", ("quarter", None, None)),
    ("metrics_overview", ("week", None, None)),
]

BAD_RANGE = "Pick a first and a last day, the first not after the last."
_SAFE = "That table is not in the list."


class _RangeIn(BaseModel):
    range: Literal["week", "month", "quarter", "custom"] = "month"
    start: date | None = None
    end: date | None = None


class _ExportIn(_RangeIn):
    table: str | None = None


class MetricsApi(ApiParts):
    """Metrics (AP_Design.md 5.8). Every public method is decorated ``@_api()``."""

    def _metric_tables(self, args: _RangeIn) -> tuple[list[dict[str, Any]], date, date]:
        store = self._store
        assert store is not None
        today = self._today()
        start, end = ms.date_range(today, args.range, args.start, args.end)
        invoices = store.list_invoices()
        people = rs.directory(store.records("settings", "person"))
        receptor_of = rs.receptors(store.records(rs.AREA, "receptor"))
        recs = store.records(rs.AREA, "sent", latest_only=False)
        sent = rs.sent_records(recs)
        rules = load_remind()
        items = rs.build_items(invoices, receptor_of, sent, today,
                               count_drafts=rules.app.drafts_count_as_sent)
        chase_ids = {i.invoice_id for i in items}

        def status_changed(invoice_id: int, after: date) -> date | None:
            for h in store.history(invoice_id):
                if (h.action == HistoryAction.STATUS and h.new != Status.PENDING.value
                        and h.at.astimezone().date() >= after):
                    return h.at.astimezone().date()
            return None

        tables = ms.all_tables(invoices, people, items, sent, status_changed, chase_ids,
                               today, start, end)
        return tables, start, end

    @_api()
    def metrics_overview(self, range: str = "month", start: str | None = None,
                         end: str | None = None) -> dict[str, Any]:
        """Every table of the Metrics screen for a range (Week, Month, Quarter or Custom)."""
        try:
            args = _RangeIn(range=range, start=start, end=end)
        except ValidationError as exc:
            return _invalid(exc)
        if self._store is None:
            return error("no_database", "There is no database yet.")
        if args.range == "custom" and not (args.start and args.end and args.start <= args.end):
            return error("invalid_input", BAD_RANGE)
        tables, first, last = self._metric_tables(args)
        return {"range": args.range, "start": first.isoformat(), "end": last.isoformat(),
                "today": self._today().isoformat(), "tables": tables}

    @_api()
    def metrics_export(self, table: str | None = None, range: str = "month",
                       start: str | None = None, end: str | None = None) -> dict[str, Any]:
        """Write a NEW dated workbook in ``<automation>/AP App/Metrics/`` (one table when
        ``table`` is given, else every table). Never overwrites: a second export the same day
        gets a new name."""
        try:
            args = _ExportIn(table=table, range=range, start=start, end=end)
        except ValidationError as exc:
            return _invalid(exc)
        if self._store is None or self._config is None:
            return error("no_database", "There is no database yet.")
        if args.range == "custom" and not (args.start and args.end and args.start <= args.end):
            return error("invalid_input", BAD_RANGE)
        tables, first, last = self._metric_tables(args)
        chosen = tables
        if args.table is not None:
            chosen = [t for t in tables if t["id"] == args.table]
            if not chosen:
                return error("not_found", _SAFE)
        today = self._today()
        label = chosen[0]["title"] if args.table else "All Tables"
        data = ms.workbook_bytes(chosen, f"Range {first:%m/%d/%Y} to {last:%m/%d/%Y}.", today)
        folder = self._config.guard(self._config.automation_dir / "AP App" / "Metrics")
        stem = f"Metrics {ms._SHEET_BAD.sub('', label)} {today:%Y-%m-%d}"
        stem = stem.replace("  ", " ")
        path = ms.write_new_file(folder, stem, data)
        return {"file": path.relative_to(self._config.sandbox_root).as_posix(),
                "name": path.name, "tables": len(chosen)}
