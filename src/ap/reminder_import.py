"""What the reminder workbook already knows: its directory, its settings and what it sent.

Read once, when a person chooses the workbook. It is read into memory and never written. Sheets,
columns and settings are found by their names, so an older or changed copy still works. Its email
wording is not read: AP has its own approved wording.
"""

from __future__ import annotations

import io
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import openpyxl
from openpyxl.utils.datetime import from_excel

from ap.errors import APError, FileBroken
from ap.io.safe import read_steady
from ap.model import Person, ReminderSettings

NOT_IT = (
    "This is not the reminder workbook: AP found no Directory, Send Log or Settings in it. "
    "Choose “AP Reminder Emails.xlsm”."
)
# How a date typed as text may look. Month first, as the workbook shows it.
DAYS = ("%Y-%m-%d", "%m/%d/%Y", "%m-%d-%Y", "%m/%d/%y", "%m-%d-%y")
TIMES = ("", " %H:%M", " %H:%M:%S", " %I:%M %p", " %I:%M:%S %p")


@dataclass
class Imported:
    people: list[Person] = field(default_factory=list)
    sent: list[dict[str, Any]] = field(default_factory=list)  # {at, name, to, invoices}
    settings: ReminderSettings = field(default_factory=ReminderSettings)
    warnings: list[str] = field(default_factory=list)


def read_workbook(path: Path) -> Imported:
    data, _ = read_steady(Path(path), "The reminder workbook")
    try:
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:
        raise FileBroken(
            "This file could not be opened as an Excel workbook. It may be damaged or have a "
            "password."
        ) from exc
    try:
        sheets = {ws.title.strip().casefold(): ws for ws in wb.worksheets}
        out = Imported()
        people = _table(sheets.get("directory"), ("Name", "Email"))
        sent = _table(sheets.get("send log"), ("Sent On", "Mode", "Sent To"))
        labels = _labels(sheets.get("settings"), 1)
        known = "send from (shared mailbox)" in labels or "days between reminders" in labels
        if people is None and sent is None and not known:
            raise APError("wrong_file", NOT_IT)
        if people is None:
            out.warnings.append("The workbook has no Directory, so no people were read.")
        if sent is None:
            out.warnings.append("The workbook has no Send Log, so past reminders were not read.")
        if not known:
            out.warnings.append("The workbook has no Settings, so AP keeps its own.")
        out.people = _people(people or [], out.warnings)
        out.sent = _sent(sent or [], out.warnings)
        # the deadline and the pending approval switch are at the top of the Reminders sheet
        out.settings = _settings(labels, _labels(sheets.get("reminders"), 2, rows=12))
        return out
    except APError:
        raise
    except Exception as exc:
        raise FileBroken("The reminder workbook could not be read. It may be damaged.") from exc
    finally:
        wb.close()


# -- sheets ----------------------------------------------------------------------------------------


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value).replace("\r\n", "\n").replace("_x000D_", "").strip()


def _rows(ws: Any, last: int | None = None) -> Iterator[tuple]:
    if ws is None:
        return
    ws.reset_dimensions()  # some programs save a wrong sheet size, and rows would be missed
    yield from ws.iter_rows(values_only=True, max_row=last)


def _table(ws: Any, needed: tuple[str, ...]) -> list[dict[str, Any]] | None:
    """The rows under the line with these headers, by header name. None: there is no such line."""
    names: list[str] | None = None
    out = []
    for row in _rows(ws):
        if names is None:
            heads = [" ".join(_text(v).split()).casefold() for v in row]
            if all(n.casefold() in heads for n in needed):
                names = heads
        elif any(_text(v) for v in row):
            # reversed: when a header is there twice, the first one counts
            out.append(dict(reversed(list(zip(names, row, strict=False)))))
    return out if names is not None else None


def _labels(ws: Any, value_col: int, rows: int | None = None) -> dict[str, Any]:
    """Label in the first column -> value. The first of a label counts, as in the workbook."""
    out: dict[str, Any] = {}
    for row in _rows(ws, rows):
        label = _text(row[0]).casefold() if row else ""
        if label and label not in out:
            out[label] = row[value_col] if len(row) > value_col else None
    return out


# -- what is on them -------------------------------------------------------------------------------


def _people(rows: list[dict[str, Any]], warnings: list[str]) -> list[Person]:
    out: dict[str, Person] = {}
    for row in rows:
        name = " ".join(_text(row.get("name")).split())
        email = _email(row.get("email"))
        if not name:
            continue
        if not email and _text(row.get("email")):
            warnings.append(f"The email address of {name} is not one, so it was left empty.")
        out.setdefault(name.casefold(), Person(name=name, email=email))
    return list(out.values())


def _email(value: Any) -> str:
    text = re.sub(r"^mailto:", "", _text(value), flags=re.I)
    return text if re.fullmatch(r"[^@\s;,<>]+@[^@\s;,<>]+", text) else ""


def _sent(rows: list[dict[str, Any]], warnings: list[str]) -> list[dict[str, Any]]:
    """Only what really went out: no tests, no drafts, no line that says it failed."""
    out, no_date = [], 0
    for row in rows:
        mode = _text(row.get("mode")).casefold()
        if not mode.startswith("send") or mode.startswith("send (draft)"):
            continue
        if _text(row.get("result")).casefold().startswith("error"):
            continue
        at = _when(row.get("sent on"))
        if at is None:
            no_date += 1
            continue
        out.append(
            {
                "at": at,
                "name": _text(row.get("requestor")),
                "to": _text(row.get("sent to")),
                "invoices": _count(row),
            }
        )
    if no_date:
        lines = "1 line" if no_date == 1 else f"{no_date} lines"
        warnings.append(f"{lines} of the Send Log had no date AP could read and were left out.")
    return out


def _count(row: dict[str, Any]) -> int:
    counts = [_whole(row.get(c)) or 0 for c in ("missing po", "pending approval", "missing gr")]
    return sum(counts) or len([i for i in _text(row.get("invoices")).split(";") if i.strip()])


def _whole(value: Any) -> int | None:
    text = _text(value)
    return int(text) if re.fullmatch(r"\d{1,6}", text) else None


def _when(value: Any) -> datetime | None:
    """A date cell, a bare Excel number or a text, as this PC's time."""
    if isinstance(value, int | float) and not isinstance(value, bool) and 0 < value < 200_000:
        value = from_excel(value)
    if not isinstance(value, datetime):
        text = " ".join(_text(value).replace("T", " ").split())
        value = next(filter(None, (_parse(text, d + t) for d in DAYS for t in TIMES)), None)
    if value is None or value.year < 2000:
        return None
    # Excel keeps times as fractions: 9:30:00 can come back as 9:29:59.999
    return (value + timedelta(milliseconds=500)).replace(microsecond=0).astimezone()


def _parse(text: str, form: str) -> datetime | None:
    try:
        return datetime.strptime(text, form)
    except ValueError:
        return None


def _settings(labels: dict[str, Any], quick: dict[str, Any]) -> ReminderSettings:
    out = ReminderSettings()
    out.sender = _text(labels.get("send from (shared mailbox)"))
    out.cc = _text(labels.get("cc (optional)"))
    days = _whole(labels.get("days between reminders"))
    if days is not None:
        out.days_between = days
    for n in (1, 2):
        name = _text(labels.get(f"contact {n} name"))
        if name:
            out.contacts.append(Person(name=name, email=_email(labels.get(f"contact {n} email"))))
    out.signature = _text(labels.get("signature")) or out.signature
    day = _whole(quick.get("gr deadline"))
    out.gr_deadline_day = day if day and day <= 31 else None
    out.pending_approval = _text(quick.get("pending approval")).casefold() == "on"
    return out
