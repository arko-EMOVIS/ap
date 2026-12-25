"""What Claude's daily run left: ``ap-results.json``, or the *AP Matching* workbook until the run
writes that file (docs/PLAN.md §1). Both are read from private copies, never written."""

from __future__ import annotations

import io
import json
import logging
import os
import re
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import openpyxl
from pydantic import ValidationError

from ap.errors import APError
from ap.folders import SETUP, Folders
from ap.io.safe import WriteArea, read_steady
from ap.marks import LONG_AGO, Typed
from ap.model import Mark, Setup

log = logging.getLogger(__name__)

SHEETS = ("To Update", "Files", "GR Requests")  # the workbook's tabs with Your Status and Note
MARK_KEY = re.compile(r"^[^|]*\|[^|]*\|(PR/PO|GR|FILE|GRREQ)\|")
WAITS = (0.2, 0.5, 1.0)


VERSION = 1  # of ap-results.json
NEWER = "Claude's results are from a newer version than this AP knows. Get the latest AP."


@dataclass
class ClaudeRun:
    state: dict[str, Any] = field(default_factory=dict)
    suggestions: list[str] | None = None  # None: no run to compare with
    run_at: datetime | None = None
    source: Path | None = None
    marks: dict[str, Typed] = field(default_factory=dict)  # typed in the workbook
    warnings: list[str] = field(default_factory=list)
    status: str = "ok"  # RunInfo.claude_results
    settings: Any = None  # what the run worked with (model.UsedSettings); None: it did not say
    raw: tuple[bytes, int] = field(default=(b"", 0), repr=False)  # the file and its time

    @property
    def last_run(self) -> date | None:
        """The day the state is from."""
        return _day(self.state.get("run_date")) or self.day

    @property
    def day(self) -> date | None:
        """The day of the run."""
        return self.run_at.astimezone().date() if self.run_at else None


def _day(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _day_start(day: date | None) -> datetime:
    return datetime(day.year, day.month, day.day).astimezone() if day else LONG_AGO


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def is_workbook(data: bytes) -> bool:
    """A whole .xlsx: a half-synced one has no readable directory at its end."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            return "xl/workbook.xml" in z.namelist()
    except (zipfile.BadZipFile, ValueError, OSError):
        return False


def _json_object(data: bytes) -> dict[str, Any] | None:
    try:
        raw = json.loads(data.decode("utf-8-sig"))
    except (ValueError, RecursionError):
        return None
    return raw if isinstance(raw, dict) else None


def _aware(value: Any) -> datetime | None:
    try:
        at = datetime.fromisoformat(str(value))
        return at if at.tzinfo else at.astimezone()
    except (ValueError, OSError, OverflowError):
        return None


def _is_results(raw: dict[str, Any] | None) -> bool:
    return raw is not None and isinstance(raw.get("state"), dict)


def read_results(path: Path, sleep) -> ClaudeRun:
    data, st = read_steady(
        path,
        "Claude's results file",
        check=lambda b: _is_results(_json_object(b)),
        waits=WAITS,
        sleep=sleep,
    )
    raw = _json_object(data) or {}
    keys = raw.get("suggestions")
    newer = isinstance(raw.get("version"), int) and raw["version"] > VERSION
    return ClaudeRun(
        warnings=[NEWER] if newer else [],
        state=raw["state"],
        suggestions=[k for k in keys if isinstance(k, str)] if isinstance(keys, list) else None,
        run_at=_aware(raw.get("run_at")) or datetime.fromtimestamp(st.st_mtime, UTC).astimezone(),
        source=path,
        settings=raw.get("settings"),
        raw=(data, st.st_mtime_ns),
    )


def read_workbook(path: Path, sleep) -> ClaudeRun:
    """The hidden ``_data`` sheet, the keys on *To Update*, and the marks typed on the tabs."""
    data, st = read_steady(
        path, "The AP Matching workbook", check=is_workbook, waits=WAITS, sleep=sleep
    )
    saved = datetime.fromtimestamp(st.st_mtime, UTC).astimezone()
    run = ClaudeRun(source=path, raw=(data, st.st_mtime_ns))
    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    try:
        if "_data" in wb.sheetnames:
            rows = wb["_data"].iter_rows(values_only=True)
            state = _json_object("".join(str(r[0]) for r in rows if r and r[0]).encode())
            if state is None:
                run.warnings.append(
                    "What Claude learned in earlier runs could not be read from the AP Matching "
                    "workbook, so AP knows less about the PDFs today."
                )
            run.state = state or {}
        if "To Update" in wb.sheetnames:
            # Every item offered on the tab: one the run was sure of may be only a suggestion by
            # now, and Claude did offer it.
            run.suggestions = [k for k, _, _ in _marked_rows(wb["To Update"]) if k]
        day = run.last_run
        if run.state or run.suggestions is not None:
            # The file is saved again whenever the person types a mark, so its own time counts
            # as the run's only on the same day.
            if day is None or day == saved.date():
                run.run_at = saved
            else:
                run.run_at = datetime(day.year, day.month, day.day).astimezone()
        since = _day_start(day)
        carried = run.state.get("gr_emailed")
        carried = carried if isinstance(carried, dict) else {}
        for sheet in SHEETS:
            if sheet not in wb.sheetnames:
                continue
            for key, status, note in _marked_rows(wb[sheet]):
                if status in ("done", "wrong", "emailed"):
                    mark, first = Mark(status=status, note=note, at=saved), since
                    again = status == "emailed" and key in carried
                    if again:
                        # the run itself copies an Emailed from the workbook before: it was typed
                        # after the run noted here and before this one
                        first = min(_day_start(_day(carried[key])), since)
                        mark = mark.model_copy(update={"at": min(saved, max(first, since))})
                    run.marks[key] = Typed(mark, first, again)
    finally:
        wb.close()
    return run


def _marked_rows(ws):
    """(key, status, note) of every row that has a mark key. The columns come from the header
    row above ("Your Status", "Note"); the key is found by its shape, whatever its column."""
    i_status, i_note = 9, 10  # the oldest layout, without a header
    for row in ws.iter_rows(values_only=True):
        cells = [_text(v) for v in row]
        if "Your Status" in cells:
            i_status = cells.index("Your Status")
            i_note = cells.index("Note") if "Note" in cells else i_status + 1
            continue
        key = next((c for c in cells if MARK_KEY.match(c)), "")
        if key:
            cells += [""] * (max(i_status, i_note) + 1 - len(cells))
            yield key, cells[i_status].lower(), cells[i_note]


def _or_last_good(
    path: Path, read: Callable[..., ClaudeRun], sleep, area: WriteArea, home: Path
) -> tuple[ClaudeRun, str]:
    """The file's content and, when it cannot be read, why. Then the content is that of AP's own
    copy of the last one that could be, if there is one."""
    copy = home / "claude" / path.name
    try:
        if not path.exists():
            raise APError("file_missing", f"“{path.name}” is missing.")
        run = read(path, sleep)
    except Exception as exc:
        if not isinstance(exc, APError):
            log.exception("%s could not be read", path.name)
        why = exc.message if isinstance(exc, APError) else f"“{path.name}” could not be read."
        try:
            return (read(copy, sleep) if copy.exists() else ClaudeRun()), why
        except Exception:
            log.warning("AP's copy of %s could not be read", path.name, exc_info=True)
            return ClaudeRun(), why
    data, saved_ns = run.raw
    run.raw = (b"", 0)
    try:
        if not copy.exists() or copy.read_bytes() != data:
            area.write_bytes(copy, data)
        os.utime(copy, ns=(saved_ns, saved_ns))
    except (OSError, APError):
        log.warning("%s could not be kept for later", path.name, exc_info=True)
    return run, ""


def load_run(folders: Folders, sleep, today: date, area: WriteArea, home: Path) -> ClaudeRun:
    """Claude's results: from the data file or the workbook, whichever is from the later run; on
    the same day the data file. The workbook's marks are read in both cases, since a person may
    still type there. ``home``: the cache, where the last readable ones are kept."""
    warnings: list[str] = []
    workbook, broken = ClaudeRun(), ""
    if folders.workbook is not None:
        workbook, broken = _or_last_good(folders.workbook, read_workbook, sleep, area, home)
        if broken:
            warnings.append(f"{broken} Marks typed in it since then are not shown yet.")
    run, lost = workbook, broken
    if folders.results.exists() or (home / "claude" / folders.results.name).exists():
        results, why = _or_last_good(folders.results, read_results, sleep, area, home)
        if why:
            warnings.append(why)
        if results.run_at and (workbook.day or date.min) <= (results.day or date.min):
            run, lost = results, why
            run.marks = workbook.marks
        else:
            lost = why or broken
    if run.run_at is None:
        run.status = "unreadable" if warnings else "none"
        warnings.append(
            "No results from Claude's daily run could be used, so every suggestion comes from "
            "the rules alone."
        )
    else:
        at = run.run_at.astimezone()
        day = f"{at:%A}, {at:%B} {at.day}"
        if lost:
            run.status = "kept"
            warnings.append(
                f"For now AP uses Claude's results from {day}, {at:%H:%M}."
            )
        elif run.day != today:
            warnings.append(
                f"Claude's last run is from {day}, not today. New suggestions wait for its next "
                "run."
            )
    run.warnings = warnings + run.warnings
    return run


def last_settings(folders: Folders, sleep) -> Any:
    """The ``settings`` in the results of Claude's last run, as they are; None when there are none.
    Raises an ``APError`` when the results are there and cannot be read."""
    return read_results(folders.results, sleep).settings if folders.results.exists() else None


def load_setup(folders: Folders, sleep) -> tuple[Setup, list[str]]:
    """``ap-setup.json``, from which AP makes its settings (``match_settings``). Without either
    it cannot split shared invoices or tell closed projects."""
    path = folders.setup
    without = "so shared invoices and closed projects may be incomplete."
    if not path.exists():
        return Setup(), [f"{SETUP} was not found in AP Matching Data, {without}"]
    try:
        data, _ = read_steady(
            path,
            SETUP,
            check=lambda b: _json_object(b) is not None,
            waits=WAITS,
            sleep=sleep,
        )
        raw = _json_object(data) or {}
        known = {k: v for k, v in raw.items() if k in Setup.model_fields}
        return Setup.model_validate(known), []
    except APError as exc:
        return Setup(), [f"{exc.message} It was left out, {without}"]
    except ValidationError:
        log.warning("%s is not in the expected shape", SETUP, exc_info=True)
        return Setup(), [f"{SETUP} could not be understood, {without}"]
