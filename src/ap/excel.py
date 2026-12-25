"""Go to Cell and Update Cell, in the tracker the person has open in Excel (PLAN §3).

Go to Cell looks and selects, and when a filter hides the row a person asked for, clears that
table's filter, which changes no cell and no sorting. Update Cell also enters one value in one cell,
when a person clicks: ``ExcelDoor.enter`` is the only thing here that changes a cell, and it pastes
with the keyboard, because a change through Excel's automation empties Excel's own Undo. Neither
saves or closes: every other call reads properties or values, or is ``Application.Goto``.

The row is found again every time, by the invoice number, the vendor ID and the vendor name,
because rows move when people sort. When the tracker has the invoice twice, the amount, the dates
and the order tell the rows apart. Not sure which row it is: nothing is selected, and AP says so.

The logic talks to the small ``ExcelDoor`` interface; ``ComDoor`` is the real one (Windows).
"""

from __future__ import annotations

import logging
import re
import sys
import time
import traceback
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import unquote

from ap.errors import APError
from ap.headings import headings
from ap.model import Invoice

log = logging.getLogger(__name__)

SHEET = "AP Invoices"
KEYS = ("Invoice #", "Vendor ID", "Vendor Name")
# the marks' field names, and the columns a person may want to go to
FIELDS = {
    "PR/PO": "PR/PO",
    "GR": "GR",
    "GRREQ": "GR",
    "GST": "GST",
    "QST": "QST",
    "FILE": "File Name",
    "File Name": "File Name",
    "Invoice #": "Invoice #",
    "Company": "Company",
    "Date Recorded": "Date Recorded",
    "Payment Date": "Payment Date",
}
HEADINGS = (*KEYS, *FIELDS.values(), "Amount", "Invoice Date", "Date Received")
HEADER_ROWS = 20
HEADER_COLS = 100

BUSY = "Excel is busy. Finish editing the cell, then try again."
NOT_OPEN = "The tracker is not open in Excel. Open it, then try again."
PROTECTED = "The tracker is open in Protected View. Click Enable Editing in Excel, then try again."
NO_ANSWER = "Excel did not answer. Try again."
CLEARED = " AP cleared the filter."
NOT_WINDOWS = "Go to Cell works on Windows, with the tracker open in Excel."


class ExcelBusy(Exception):
    """Excel turned the call away: a cell is being edited or a dialog is open."""


def _nothing() -> None:
    pass


class ExcelDoor(Protocol):
    """What Go to Cell needs from Excel. ``workbooks`` gives Excel's own Workbook objects from
    every running Excel; the others are the only things done with Excel itself."""

    unsure: bool  # an Excel turned the question away, so ``workbooks`` may lack some

    def session(self): ...  # a context manager around one use

    def workbooks(self) -> list[Any]: ...

    def protected(self) -> list[str]: ...  # full names of files open in Protected View

    def clear_filter(self, cell: Any) -> bool: ...  # its table's filter; False: none on

    def to_front(self, workbook: Any) -> bool: ...

    # the only one that writes
    def enter(self, cell: Any, value: Any, ready: Callable[[], None] = _nothing) -> None: ...


@dataclass(frozen=True)
class Target:
    """The tracker to look for: its place on this PC."""

    path: Path
    demo: bool = False


# -- plain helpers ------------------------------------------------------------------------------


def cell_text(value: Any) -> str:
    """A cell as the text a person reads: Excel gives 77120 as 77120.0."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value).upper()
    if isinstance(value, float | Decimal) and value == int(value):
        return str(int(value))
    if isinstance(value, datetime):
        return value.replace(tzinfo=None).strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(value, date):
        return value.isoformat()
    return str(value).strip()


def plain(value: Any) -> str:
    return " ".join(cell_text(value).split()).casefold()


def same(a: Any, b: Any) -> bool:
    return plain(a) == plain(b)


def _as_day(value: Any) -> str:
    """A date cell, or the date AP read from it, as the same text."""
    if isinstance(value, datetime | date):
        return f"{value.year:04}-{value.month:02}-{value.day:02}"
    if isinstance(value, int | float) and not isinstance(value, bool) and 0 < value < 200_000:
        return (date(1899, 12, 30) + timedelta(days=int(value))).isoformat()
    return ""  # AP reads what is not a date as no date


def _as_cents(value: Any) -> str:
    try:
        return str(Decimal(str(value or 0)).quantize(Decimal("0.01")) + 0)
    except ArithmeticError:
        return cell_text(value)


# what tells two rows of one invoice apart: first what does not change, then what people edit
TELL_FIRST = (
    ("Amount", "amount", _as_cents),
    ("Invoice Date", "invoice_date", _as_day),
    ("Date Received", "received", _as_day),
)
TELL_NEXT = (("PR/PO", "prpo", plain), ("File Name", "file_name", plain))


def column_letter(n: int) -> str:
    out = ""
    while n:
        n, rest = divmod(n - 1, 26)
        out = chr(65 + rest) + out
    return out


def _parts(full_name: str) -> list[str]:
    """Folder and file names of a path or a web address, lower case."""
    text = full_name
    if re.match(r"^https?://", text, re.I):
        text = unquote(text.split("?")[0].split("#")[0])
        text = re.sub(r"^https?://[^/]*", "", text, flags=re.I)
    return [p.casefold() for p in re.split(r"[\\/]+", text) if p]


def is_tracker(full_name: str, target: Target) -> bool:
    """Is this open workbook the tracker, and not a copy with the same name?

    A synced file is known to Excel by its SharePoint web address, so the last folders are
    compared, up to the company's ("1391 - …"). A file on this PC must be exactly the tracker's
    path, and one in somebody's own OneDrive on the web must be at the same place in ours.
    """
    ours, theirs = _parts(str(target.path)), _parts(full_name)
    if not theirs or theirs[-1] != ours[-1]:
        return False
    if not re.match(r"^https?://", full_name, re.I):
        return theirs == ours
    if target.demo:
        return False
    if len(theirs) < 3 or len(ours) < 3 or theirs[-3:] != ours[-3:]:
        return False
    if theirs[0] == "personal":  # /personal/<who>/Documents/…: a private OneDrive
        root = next((n for n, p in enumerate(ours) if p.startswith("onedrive")), None)
        return root is not None and theirs[3:] == ours[root + 1 :]
    return True


def _where(full_name: str) -> str:
    """The file and the folders it is in, for a message."""
    text = full_name
    if re.match(r"^https?://", text, re.I):
        text = unquote(re.sub(r"^https?://[^/]*/", "", text.split("?")[0], flags=re.I))
    return text


def _column(ws: Any, col: int, first: int, last: int) -> list[Any]:
    """One column's values in one call. A block comes as rows of cells, a single cell alone."""
    letter = column_letter(col)
    block = ws.Range(f"{letter}{first}:{letter}{last}").Value
    if not isinstance(block, tuple | list):
        return [block]
    return [row[0] if isinstance(row, tuple | list) else row for row in block]


# -- the search ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Spot:
    row: int
    col: int

    @property
    def cell(self) -> str:
        return f"{column_letter(self.col)}{self.row}"


def _sheet(workbook: Any) -> Any:
    sheets = workbook.Worksheets
    for i in range(1, int(sheets.Count) + 1):
        ws = sheets.Item(i)
        if same(ws.Name, SHEET):
            return ws
    raise APError("row_not_found", f"The tracker has no “{SHEET}” tab.")


def find_spot(ws: Any, invoice: Invoice, field: str, twins: Sequence[Invoice] = ()) -> Spot:
    """The one cell for this invoice and field, or an ``APError`` that says why not. ``twins``
    are all of the tracker's rows for this invoice as AP read them, in tracker order."""
    used = ws.UsedRange
    first_row, first_col = int(used.Row), int(used.Column)
    last_row = first_row + int(used.Rows.Count) - 1
    last_col = min(first_col + int(used.Columns.Count) - 1, HEADER_COLS)

    top = ws.Range(f"A1:{column_letter(max(last_col, 2))}{HEADER_ROWS}").Value
    header_row, names = 0, []
    for n, row in enumerate(top, start=1):
        texts = headings(map(cell_text, row), HEADINGS)
        if "Invoice #" in texts and "PR/PO" in texts:
            header_row, names = n, texts
            break
    wanted = FIELDS[field]
    missing = [c for c in (*KEYS, wanted) if c not in names]
    if not header_row or missing:
        what = f"the column “{missing[0]}”" if header_row else "the header row"
        raise APError("row_not_found", f"AP did not find {what} in the tracker.")
    if last_row <= header_row:
        raise APError("row_not_found", "The tracker has no invoices in it.")

    columns = [_column(ws, names.index(c) + 1, header_row + 1, last_row) for c in KEYS]
    keys = (invoice.number, invoice.vendor_id, invoice.vendor)
    number_only = 0
    hits = []
    for n, row in enumerate(zip(*columns, strict=True), start=header_row + 1):
        if same(row[0], keys[0]) and cell_text(row[0]):
            number_only += 1
            if same(row[1], keys[1]) and same(row[2], keys[2]):
                hits.append(n)
    if not hits:
        more = (
            " The number is there, but with another vendor."
            if number_only
            else " It may have been changed or removed: refresh."
        )
        raise APError(
            "row_not_found",
            f"Invoice {invoice.number} from {invoice.vendor} is not in the open tracker." + more,
        )
    if len(twins) > 1:
        hit = _tell_apart(ws, names, hits, invoice, twins)
        hits = [hit] if hit else hits
        if not hit and len(hits) == 1:
            raise APError(
                "row_not_found",
                f"AP read invoice {invoice.number} from {invoice.vendor} {len(twins)} times. The "
                f"open tracker has it once, in row {hits[0]}, and that is not surely this one. "
                "Save the tracker, then refresh.",
            )
    if len(hits) > 1:
        rows = ", ".join(str(h) for h in hits[:5])
        raise APError(
            "not_unique",
            f"Invoice {invoice.number} from {invoice.vendor} is in the tracker {len(hits)} times "
            f"(rows {rows}), so AP did not choose one.",
        )
    return Spot(hits[0], names.index(wanted) + 1)


def _tell_apart(
    ws: Any, names: list[str], hits: list[int], invoice: Invoice, twins: Sequence[Invoice]
) -> int | None:
    """The row that is this invoice among rows with the same number and vendor, or None when that
    is not certain. A step counts only when as many open rows as rows AP read fit it: otherwise
    the tracker changed since."""
    rows, alike = list(hits), list(twins)
    for step in (TELL_FIRST, TELL_NEXT):
        for head, attr, form in step:
            if head not in names:
                continue
            col = names.index(head) + 1
            want = form(getattr(invoice, attr))
            rows = [r for r in rows if form(_column(ws, col, r, r)[0]) == want]
            alike = [t for t in alike if form(getattr(t, attr)) == want]
        if len(rows) != len(alike) or not rows:
            return None
        if len(rows) == 1:
            return rows[0]
    # alike in everything: their order is what is left
    if len(hits) != len(twins):
        return None
    place = next((n for n, t in enumerate(alike) if t.id == invoice.id), None)
    return rows[place] if place is not None else None


def _open_tracker(door: ExcelDoor, target: Target) -> Any:
    copies = 0
    found = []
    for wb in door.workbooks():
        full = str(wb.FullName)
        if is_tracker(full, target):
            found.append((full, wb))
        elif _parts(full)[-1:] == _parts(target.path.name):
            copies += 1
    if len(found) > 1:
        files = " and ".join(f"“{_where(full)}”" for full, _ in found)
        raise APError(
            "tracker_not_open",
            f"The tracker is open more than once in Excel: {files}. Close all but the one you "
            "work in, then try again.",
        )
    if found:
        return found[0][1]
    if door.unsure:
        raise ExcelBusy
    if any(_parts(n)[-1:] == _parts(target.path.name) for n in door.protected()):
        raise APError("tracker_not_open", PROTECTED)
    if copies:
        raise APError(
            "tracker_not_open",
            "A copy of the tracker is open in Excel, not the tracker itself. Open the tracker, "
            "then try again.",
        )
    raise APError("tracker_not_open", NOT_OPEN)


def go_to(
    door: ExcelDoor, target: Target, invoice: Invoice, field: str, twins: Sequence[Invoice] = (),
    cleared: list[bool] | None = None,
) -> dict[str, Any]:
    """One try. ``ExcelBusy`` when Excel turned a call away. ``cleared`` gets an entry when a filter
    was cleared, so a later try, or an error, can still say so."""
    cleared = [] if cleared is None else cleared
    wb = _open_tracker(door, target)
    ws = _sheet(wb)
    spot = find_spot(ws, invoice, field, twins)
    cell = ws.Range(spot.cell)
    hidden_row = bool(cell.EntireRow.Hidden)
    hidden_col = bool(cell.EntireColumn.Hidden)
    if hidden_row and not cleared and door.clear_filter(cell):
        cleared.append(True)
        hidden_row = bool(cell.EntireRow.Hidden)
    wb.Application.Goto(cell, False)
    front = door.to_front(wb)
    if hidden_row:
        text = f"Cell {spot.cell} is selected, but row {spot.row} is hidden."
    elif hidden_col:
        text = f"Cell {spot.cell} is selected, but its column is hidden."
    elif not front:
        text = f"Cell {spot.cell} is selected. Switch to Excel to see it."
    else:
        text = f"Cell {spot.cell} is selected."
    if cleared:
        text += CLEARED
    if bool(wb.ReadOnly):
        text += " The tracker is open read-only, so changes to it cannot be saved."
    return {
        "ok": True, "cell": spot.cell, "hidden": hidden_row or hidden_col,
        "cleared": bool(cleared), "message": text,
    }  # fmt: skip


def _try(*args: Any) -> dict[str, Any] | tuple[str, str] | None:
    """``go_to`` with its error as plain text (None: busy). An error keeps every variable of the
    calls it went through, Excel's objects too, and those must be gone before COM closes."""
    try:
        return go_to(*args)
    except ExcelBusy:
        return None
    except APError as exc:
        return exc.code, exc.message
    except Exception:
        log.warning("Excel answered with an error\n%s", traceback.format_exc())
        return "not_available", NO_ANSWER


def go_to_cell(
    door: ExcelDoor,
    target: Target,
    invoice: Invoice,
    field: str,
    twins: Sequence[Invoice] = (),
    *,
    patience: float = 3.0,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> dict[str, Any]:
    """Try for a few seconds while Excel is busy, then say so."""
    if field not in FIELDS:
        raise APError("invalid_input", "That is not a tracker column AP knows.")
    end = clock() + patience
    cleared: list[bool] = []
    with door.session():
        while True:
            got = _try(door, target, invoice, field, twins, cleared)
            if got is not None or clock() >= end:
                break
            sleep(0.25)
    if got is None:
        raise APError("excel_busy", BUSY + CLEARED * bool(cleared))
    if isinstance(got, tuple):
        raise APError(got[0], got[1] + CLEARED * bool(cleared))
    return got


# -- Update Cell -----------------------------------------------------------------------------------
#
# Two steps, with the Undo written down between them (``ap.entering``): ``look`` says what the cell
# holds, ``put`` enters the value if it still holds exactly that, and reads it back.

ENTERED = ("PR/PO", "GR", "Date Recorded", "Payment Date")
DATES = ("Date Recorded", "Payment Date")
REFUSED = "Excel did not accept the value. Finish editing in Excel, or enter it by hand."
UNSURE = "Excel did not confirm it. Check the cell in the tracker."


class NotTaken(ExcelBusy):
    """Excel answered every question, and turned the value itself away."""


class NotTyped(APError):
    """AP pressed no key, so the cell holds what it held."""

    def __init__(self, message: str) -> None:
        super().__init__("not_typed", message)


class KeySent(Exception):
    """The keys went to Excel, and it has not shown the new value: it can still come."""


class NotConfirmed(APError):
    """AP entered something, and cannot say for sure what the cell holds now."""

    def __init__(self, message: str) -> None:
        super().__init__("not_confirmed", message)


@dataclass(frozen=True)
class Held:
    """What a cell holds: ``raw`` as Excel stores it (a date is a number), and as text."""

    cell: str
    raw: Any
    text: str


def reads_as(value: Any, field: str) -> str:
    return _as_day(value) if field in DATES and value is not None else plain(value)


def exactly(a: Any, b: Any) -> bool:
    """The same thing in the cell, not only the same text: 77 is not "0077", and True is not 1."""
    if a in (None, "") or b in (None, ""):  # an empty text cannot be told from nothing
        return a in (None, "") and b in (None, "")
    return a == b and isinstance(a, bool) == isinstance(b, bool)


def _to_change(
    door: ExcelDoor, target: Target, invoice: Invoice, field: str
) -> tuple[Any, Any, Held]:
    """The workbook, the cell and what it holds, or why AP may not change it. An invoice that the
    open tracker has twice is refused: to select the wrong row is harmless, to change it is not."""
    wb = _open_tracker(door, target)
    if bool(wb.ReadOnly):
        raise APError("read_only", "The tracker is open read-only, so AP cannot update it.")
    ws = _sheet(wb)
    spot = find_spot(ws, invoice, field)
    _as_read(ws, spot.row, invoice)
    cell = ws.Range(spot.cell)
    if bool(cell.EntireRow.Hidden):
        raise APError(
            "hidden", f"A filter hides row {spot.row} in the tracker. Go to Cell clears "
            "it; then try again.")
    if bool(cell.EntireColumn.Hidden):
        raise APError("hidden", f"The column of {spot.cell} is hidden. Show it, then try again.")
    if bool(ws.ProtectContents) and cell.Locked is not False:
        raise APError("protected", "The tracker's sheet is protected, so AP cannot update it.")
    if cell.HasFormula is not False:
        raise APError("formula", f"{spot.cell} has a formula, so AP did not change it.")
    if cell.MergeCells is not False:
        raise APError("merged", f"{spot.cell} is merged with others, so AP did not change it.")
    raw = cell.Value2
    if isinstance(raw, str) and re.search(r"[\t\r\n]", raw):  # pasted, it fills more cells
        raise APError("several_lines", f"{spot.cell} has more than one line. Change it by hand.")
    if isinstance(raw, int) and not isinstance(raw, bool):  # numbers are floats, an error is not
        raise APError("cell_error", f"{spot.cell} shows an Excel error. Correct it by hand.")
    return wb, cell, Held(spot.cell, raw, cell_text(cell.Value))


def _as_read(ws: Any, row: int, invoice: Invoice) -> None:
    """The row's amount and dates are what AP read, or it may be another row by now. What AP cannot
    read as an amount or a date says nothing."""
    names: list[str] = []
    for texts in ws.Range(f"A1:{column_letter(HEADER_COLS)}{HEADER_ROWS}").Value:
        names = [" ".join(cell_text(v).split()) for v in texts]
        if "Invoice #" in names and "PR/PO" in names:
            break
    for name, attr, form in TELL_FIRST:
        if name not in names:
            continue
        has = _column(ws, names.index(name) + 1, row, row)[0]
        if has is None or isinstance(has, str):
            continue
        read = getattr(invoice, attr)
        if attr == "amount":  # half a cent can be rounded either way
            alike = abs(float(has) - float(read)) < 0.01
        else:
            alike = form(has) == form(read)
        if not alike:
            raise APError(
                "row_changed",
                f"Row {row} has another {name.lower()} than AP read. Nothing was updated. "
                "Save the tracker and refresh.",
            )


def _put(
    door: ExcelDoor, target: Target, invoice: Invoice, field: str,
    was: Any, value: Any, back: bool, still: Callable[[], None], tried: list[bool],
    again: Callable[..., Any],
) -> dict[str, Any]:  # fmt: skip
    wb, cell, held = _to_change(door, target, invoice, field)
    if not exactly(held.raw, was):
        raise APError(
            "cell_changed", f"{held.cell} was changed a moment ago. Nothing was updated. Try again."
        )
    if find_spot(_sheet(wb), invoice, field).cell != held.cell:  # sorted this very moment
        raise ExcelBusy
    still()

    def ready() -> None:  # until the last moment a co-author can change or sort the tracker
        try:
            ws = _sheet(wb)
            spot = find_spot(ws, invoice, field)
            _as_read(ws, spot.row, invoice)
            same = spot.cell == held.cell
        except ExcelBusy:
            raise
        except APError as e:
            raise NotTyped(e.message) from None
        if not same or not exactly(cell.Value2, was):
            raise NotTyped(f"{held.cell} was changed a moment ago. Nothing was updated. Try again.")

    try:
        door.enter(cell, _typing(value), ready)
    except ExcelBusy:  # Excel turned it away: nothing was entered
        raise NotTaken from None
    except NotTyped:  # it did not come to pasting
        raise
    except KeySent:
        tried.append(True)
        if again(lambda: exactly(cell.Value2, was)):
            raise NotConfirmed(UNSURE) from None
    except Exception:
        log.warning("Excel answered the update with an error\n%s", traceback.format_exc())
        tried.append(True)  # it may have been entered
        if again(lambda: exactly(cell.Value2, was)):
            raise APError(
                "not_taken", f"Excel did not accept the value. {held.cell} is unchanged."
            ) from None
    tried.append(True)

    if back:
        if _put_back(door, cell, value, again, typed=True):
            return _entered(wb, held.cell)
    else:
        wanted = date.fromisoformat(value) if field in DATES else value
        if again(lambda: reads_as(cell.Value, field) == reads_as(wanted, field)):
            return _entered(wb, held.cell)
    # Excel made something else of it
    if not _put_back(door, cell, was, again):
        raise NotConfirmed(f"Excel changed what AP entered in {held.cell}. Check the cell.")
    raise APError(
        "not_taken", f"Excel did not keep the value in {held.cell}, so AP left it as it was."
    )


def _typing(raw: Any) -> Any:
    """What to type for this content. A text that would become a formula needs its apostrophe."""
    if isinstance(raw, str) and raw[:1] in ("=", "+", "-", "@"):
        return "'" + raw
    return "" if raw is None else raw


def _put_back(
    door: ExcelDoor, cell: Any, raw: Any, again: Callable[..., Any], *, typed: bool = False
) -> bool:
    """The cell holds what was there before. ``typed``: it was entered once already. A text that
    looks like a number needs its apostrophe; a number in a cell formatted as text comes back as
    the same digits, which is as near as Excel lets it."""
    try:
        if not typed:
            again(lambda: door.enter(cell, _typing(raw)))
        return _is_put_back(door, cell, raw, again)
    except (NotTyped, KeySent):  # something was entered before, and this did not take it back
        return False


def _is_put_back(door: ExcelDoor, cell: Any, raw: Any, again: Callable[..., Any]) -> bool:
    if again(lambda: exactly(cell.Value2, raw)):
        return True
    if isinstance(raw, str):
        again(lambda: door.enter(cell, "'" + raw))
        return bool(again(lambda: exactly(cell.Value2, raw)))
    return bool(again(lambda: is_back(cell.Value2, raw)))


def is_back(now: Any, before: Any) -> bool:
    """The cell has its old content, or for a number in a cell formatted as text the same digits."""
    return exactly(now, before) or (
        isinstance(now, str) and not isinstance(before, str) and plain(now) == plain(before) != ""
    )


def _entered(wb: Any, name: str) -> dict[str, Any]:
    """The cell is selected already. Does Excel save by itself?"""
    try:
        saves = bool(wb.AutoSaveOn)
    except Exception:  # an Excel without AutoSave
        saves = False
    return {"cell": name, "saves": saves}


def _patiently(
    door: ExcelDoor, work: Callable[[], Any], tried: list[bool],
    patience: float, sleep: Callable[[float], None], clock: Callable[[], float],
) -> Any:  # fmt: skip
    """Do it, and again for a few seconds while Excel is busy. Once something was entered it never
    starts over. Errors come out as plain ones, without Excel's objects in them (see ``_try``)."""

    refused: list[bool] = []

    def one() -> tuple[bool, Any]:
        try:
            return True, work()
        except ExcelBusy as exc:
            refused[:] = [isinstance(exc, NotTaken)]
            return bool(tried), (NotConfirmed, UNSURE) if tried else None
        except NotConfirmed as exc:
            return True, (NotConfirmed, exc.message)
        except APError as exc:
            return True, (APError, exc.code, exc.message)
        except Exception:
            log.warning("Excel answered with an error\n%s", traceback.format_exc())
            return True, (NotConfirmed, UNSURE) if tried else (APError, "not_available", NO_ANSWER)

    end = clock() + patience
    with door.session():
        while True:
            over, got = one()
            if over or clock() >= end:
                break
            sleep(0.25)
    if not over:
        raise APError("excel_busy", REFUSED if refused == [True] else BUSY)
    if isinstance(got, tuple):
        raise got[0](*got[1:])
    return got


def look(
    door: ExcelDoor, target: Target, invoice: Invoice, field: str,
    *, patience: float = 3.0, sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> Held:  # fmt: skip
    """What the cell holds now. Raises when AP may not change it. Changes nothing."""
    if field not in ENTERED:
        raise APError("invalid_input", "AP does not update that column.")
    return _patiently(
        door, lambda: _to_change(door, target, invoice, field)[2], [], patience, sleep, clock)


def put(
    door: ExcelDoor, target: Target, invoice: Invoice, field: str,
    *, was: Any, value: Any, back: bool = False, still: Callable[[], None] = lambda: None,
    patience: float = 3.0,
    sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic,
) -> dict[str, Any]:  # fmt: skip
    """Enter ``value`` if the cell still holds exactly ``was``, and read it back. ``value`` is what
    a person would type; a date is ``2026-12-28``, which Excel reads as a date in every language.
    With ``back`` it is the raw content that was there before. ``still`` is asked at the last
    moment, and raises when the person no longer wants it.

    ``NotConfirmed``: something was entered and AP cannot say what the cell holds. Any other
    ``APError``: the cell holds what it held."""
    if field not in ENTERED:
        raise APError("invalid_input", "AP does not update that column.")
    if not back and not (isinstance(value, str) and re.match(r"[A-Za-z0-9]", value)):
        raise APError("invalid_input", "AP does not enter that in the tracker.")  # a formula
    tried: list[bool] = []
    until: list[float] = []

    def again(ask: Callable[[], Any]) -> Any:
        """One question or correction after the value went in, while Excel is busy for a moment."""
        until[:] = until or [clock() + patience]
        while True:
            try:
                return ask()
            except ExcelBusy:
                if clock() >= until[0]:
                    raise
                sleep(0.25)

    return _patiently(
        door,
        lambda: _put(
            door, target, invoice, field, was, value, back, still, tried, again),
        tried, patience, sleep, clock,
    )  # fmt: skip


# -- the real Excel ------------------------------------------------------------------------------

RPC_E_CALL_REJECTED = 0x80010001
RPC_E_SERVERCALL_RETRYLATER = 0x8001010A
VBA_E_IGNORE = 0x800AC472  # Excel while a cell is being edited
APPLICATION_ERROR = 0x800A03EC  # "1004": Goto while a cell is being edited or a dialog is open
BUSY_CODES = {RPC_E_CALL_REJECTED, RPC_E_SERVERCALL_RETRYLATER, VBA_E_IGNORE, APPLICATION_ERROR}


def busy_error(exc: BaseException, busy: set[int] = BUSY_CODES) -> bool:
    """Is this COM error Excel saying "not now"? The code is on the error itself or, for an
    error inside Excel, in its details."""
    codes = [getattr(exc, "hresult", None)]
    info = getattr(exc, "excepinfo", None)
    if isinstance(info, tuple) and len(info) >= 6:
        codes.append(info[5])
    return any(isinstance(c, int) and (c & 0xFFFFFFFF) in busy for c in codes)


class _Guarded:
    """Wraps one of Excel's objects: "not now" errors become ``ExcelBusy``, and nothing can be
    set or called except what this module uses, so no change here can start writing by accident.
    Update Cell does not go around it: it presses keys (``type_in``)."""

    CALLS = frozenset({"Item", "Range", "Goto"})
    READS = frozenset(
        {
            "ActiveCell", "ActiveWindow", "Address", "Application", "AutoSaveOn", "Count",
            "EntireColumn", "EntireRow", "FullName",
            "HasFormula", "Hidden", "Hwnd", "Locked", "MergeCells", "Name", "ProtectContents",
            "Parent", "ProtectedViewWindows", "ReadOnly", "Row", "Column", "Rows", "Columns",
            "SelectedSheets", "Selection", "UsedRange",
            "Value", "Value2", "Windows", "Workbook", "Workbooks", "Worksheet", "Worksheets",
        }
    )  # fmt: skip

    def __init__(self, obj: Any) -> None:
        object.__setattr__(self, "_obj", obj)

    def __setattr__(self, name: str, value: Any) -> None:
        raise PermissionError(f"AP never sets anything in Excel ({name})")

    def __getattr__(self, name: str) -> Any:
        if name not in self.CALLS and name not in self.READS:
            raise PermissionError(f"AP never uses {name} in Excel")
        got = _asking(lambda: getattr(self._obj, name))
        if name in self.CALLS:

            def call(*args: Any) -> Any:
                plain = [a._obj if isinstance(a, _Guarded) else a for a in args]
                return _wrap(_asking(lambda: got(*plain)))

            return call
        return _wrap(got)


def _wrap(value: Any) -> Any:
    """Excel's objects stay guarded; plain values pass."""
    plain = (type(None), bool, int, float, str, tuple, list, datetime, date, Decimal)
    return value if isinstance(value, plain) else _Guarded(value)


def _asking(fn: Callable[[], Any]) -> Any:
    try:
        return fn()
    except AttributeError as exc:
        # pywin32 says "no such attribute" when Excel turned away the question about it
        raise ExcelBusy from exc
    except Exception as exc:
        if busy_error(exc):
            raise ExcelBusy from exc
        raise


def clear_filter(cell: Any) -> bool:
    """Show all rows of the table the cell is in, or of the sheet's own filter. The filter buttons,
    the sorting and every other table stay. It is outside ``_Guarded`` so the guard can go on
    refusing ``AutoFilter`` and ``ShowAllData`` everywhere else. Excel refusing it (a protected
    sheet, error 1004) is no error: the row stays hidden, and AP says so. Busy is tried again."""
    raw = cell._obj if isinstance(cell, _Guarded) else cell
    try:
        table = raw.ListObject
        kept = (table if table is not None else raw.Worksheet).AutoFilter
        if kept is None or not kept.FilterMode:
            return False
        kept.ShowAllData()
    except AttributeError as exc:  # as in ``_asking``
        raise ExcelBusy from exc
    except Exception as exc:
        if busy_error(exc, BUSY_CODES - {APPLICATION_ERROR}):
            raise ExcelBusy from exc
        log.info("Excel did not clear the filter", exc_info=True)
        return False
    return True


# -- entering a value as a person does -------------------------------------------------------------


class Keys(Protocol):
    """The keyboard, the clipboard and which window is in front."""

    def front(self) -> int: ...

    def bring(self, hwnd: int) -> bool: ...

    def held(self) -> bool: ...  # a key that would change what AP presses is down

    def copy(self, text: str) -> None: ...

    def in_cells(self, hwnd: int) -> bool: ...  # the keys go to the cells, not a comment or Search

    def paste(self) -> None: ...  # Ctrl+V

    def delete(self) -> None: ...

    def write(self, text: str) -> None: ...  # these characters, then Enter


NO_FRONT = "Excel did not come to the front, so nothing was updated. Try again."
NO_CELLS = "Click a cell in the tracker, then try again. Nothing was updated."
CLIPBOARD = "The clipboard is in use. Nothing was updated. Try again."
KEY_DOWN = "Let go of the keyboard, then try again. Nothing was updated."


def _address(cell: Any) -> str:
    return str(cell.Address).replace("$", "")


def type_in(
    keys: Keys, cell: Any, value: Any, ready: Callable[[], None] = _nothing,
    *, patience: float = 3.0,
    sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic,
) -> None:  # fmt: skip
    """Select the cell, put ``value`` in it with the keyboard and wait until Excel has it. Changed
    through automation, Excel would forget its Undo; so it gets one paste, as from a person.

    Only letters and digits are pasted. Excel splits pasted text over the next cells the way the
    person last used Text to Columns, at a space or a slash for example, so the rest is typed.

    ``ready`` looks once more whether the cell is still the right one. ``KeySent``: the keys were
    pressed, and Excel does not show it. With any other error none was."""
    before = cell.Value2
    sheet, app = cell.Worksheet, cell.Application
    book = sheet.Parent
    hwnd = int(book.Windows.Item(1).Hwnd)
    came_from = keys.front()

    end = clock() + 2.0  # Ctrl+Enter starts this: both keys must be up, or Excel gets them too
    while keys.held():
        if clock() >= end:
            raise NotTyped(KEY_DOWN)
        sleep(0.03)

    app.Goto(cell, False)
    text = value if isinstance(value, str) else cell_text(value)  # "4500000001/ " keeps its space
    pasted = re.fullmatch("[A-Za-z0-9]+", text) is not None
    try:
        if not keys.bring(hwnd):
            raise NotTyped(NO_FRONT)
        end = clock() + 1.0
        while not keys.in_cells(hwnd):
            if clock() >= end:
                raise NotTyped(NO_CELLS)
            sleep(0.05)
        if pasted:
            keys.copy(text)
        ready()
        if int(app.ActiveWindow.SelectedSheets.Count) != 1:  # each of them would get the value
            raise NotTyped("Several tabs are selected in Excel. Select one tab, then try again.")
        # the last look: the right window, workbook, tab and one cell
        there = app.ActiveCell
        sheet_now = there.Worksheet
        if (
            _address(there) != _address(cell) or _address(app.Selection) != _address(cell)
            or str(sheet_now.Name) != str(sheet.Name)
            or str(sheet_now.Parent.FullName) != str(book.FullName)
        ):  # fmt: skip
            raise NotTyped("Another cell was selected in Excel. Nothing was updated. Try again.")
        if not exactly(cell.Value2, before):
            raise NotTyped("The cell was changed a moment ago. Nothing was updated. Try again.")
        if keys.held():
            raise NotTyped(KEY_DOWN)
        if keys.front() != hwnd or not keys.in_cells(hwnd):
            raise NotTyped(NO_FRONT)
        if not text:
            keys.delete()
        elif pasted:
            keys.paste()
        else:
            keys.write(text)
        end = clock() + patience
        while True:
            sleep(0.05)
            try:
                if not exactly(cell.Value2, before):
                    break
            except Exception:
                log.debug("Excel is still taking the value")
            if clock() >= end:
                raise KeySent
        try:
            app.Goto(cell, False)  # Enter went on to the next cell
        except Exception:
            log.debug("the cell stays unselected")
    finally:
        if came_from and came_from != hwnd and keys.front() == hwnd:
            keys.bring(came_from)  # back to AP


class WinKeys:  # pragma: no cover - needs Windows
    CTRL, V, DELETE, RETURN = 0x11, 0x56, 0x2E, 0x0D
    DOWN = (0x10, 0x11, 0x12, 0x5B, 0x5C, 0x0D, 0x56, 0x2E)  # Shift, Ctrl, Alt, Windows, and ours

    def __init__(self) -> None:
        import ctypes
        from ctypes import wintypes

        class KeyInput(ctypes.Structure):
            _fields_ = [
                ("vk", wintypes.WORD), ("scan", wintypes.WORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("extra", ctypes.c_size_t),
            ]  # fmt: skip

        class Either(ctypes.Union):  # as large as the largest kind, the mouse's
            room = ctypes.c_byte * (24 + ctypes.sizeof(ctypes.c_size_t))
            _fields_ = [("key", KeyInput), ("room", room)]

        class Input(ctypes.Structure):
            _fields_ = [("kind", wintypes.DWORD), ("is_", Either)]

        self._size, self._ctypes = ctypes.sizeof(Input), ctypes
        self._key, self._either, self._input = KeyInput, Either, Input
        self._user32 = ctypes.WinDLL("user32", use_last_error=True)
        self._user32.GetForegroundWindow.restype = wintypes.HWND
        self._user32.GetAsyncKeyState.restype = ctypes.c_short
        self._user32.SendInput.argtypes = [wintypes.UINT, ctypes.c_void_p, ctypes.c_int]
        self._user32.SendInput.restype = wintypes.UINT

    def front(self) -> int:
        return int(self._user32.GetForegroundWindow() or 0)

    def bring(self, hwnd: int) -> bool:
        return bring_to_front(hwnd)

    def held(self) -> bool:
        return any(self._user32.GetAsyncKeyState(k) & 0x8000 for k in self.DOWN)

    def copy(self, text: str) -> None:
        import win32clipboard

        for n in range(10):  # another program can have it open for a moment
            try:
                win32clipboard.OpenClipboard()
                break
            except Exception:
                if n == 9:
                    raise NotTyped(CLIPBOARD) from None
                time.sleep(0.05)
        try:
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardText(text, win32clipboard.CF_UNICODETEXT)
        finally:
            win32clipboard.CloseClipboard()

    def in_cells(self, hwnd: int) -> bool:
        ctypes, wintypes = self._ctypes, self._ctypes.wintypes

        windows = ("active", "focus", "capture", "menu", "move", "caret")

        class Info(ctypes.Structure):  # GUITHREADINFO
            _fields_ = [
                ("size", wintypes.DWORD), ("flags", wintypes.DWORD),
                *((n, wintypes.HWND) for n in windows),
                ("rect", wintypes.RECT),
            ]  # fmt: skip

        info = Info(size=ctypes.sizeof(Info))
        thread = self._user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), None)
        if not self._user32.GetGUIThreadInfo(thread, ctypes.byref(info)):
            return False
        name = ctypes.create_unicode_buffer(64)
        self._user32.GetClassNameW(wintypes.HWND(info.focus), name, 64)
        if name.value in ("EXCEL7", "XLDESK", "XLMAIN"):  # the cells; while editing it is EXCEL6
            return True
        log.info("The keyboard is in %r in Excel, not in the cells", name.value)
        return False

    def _press(self, keys: list[tuple[int, int, int]]) -> None:
        """(key, character, flags), all in one call, so nothing comes in between."""
        made = [self._either(key=self._key(vk, ch, flags, 0, 0)) for vk, ch, flags in keys]
        rows = [self._input(1, one) for one in made]
        block = (self._input * len(rows))(*rows)
        sent = self._user32.SendInput(len(rows), self._ctypes.byref(block), self._size)
        if sent == 0:
            raise NotTyped("Windows did not let AP paste. Nothing was updated.")
        if sent != len(rows):
            raise OSError("Windows took only some of the keys")

    def paste(self) -> None:
        self._press([(self.CTRL, 0, 0), (self.V, 0, 0), (self.V, 0, 2), (self.CTRL, 0, 2)])

    def delete(self) -> None:
        self._press([(self.DELETE, 0, 1), (self.DELETE, 0, 3)])  # 1: the key beside Home

    def write(self, text: str) -> None:
        units = text.encode("utf-16-le")
        chars = [int.from_bytes(units[n : n + 2], "little") for n in range(0, len(units), 2)]
        # Delete takes away what AutoComplete added
        end = [(self.DELETE, 0, 1), (self.DELETE, 0, 3), (self.RETURN, 0, 0), (self.RETURN, 0, 2)]
        self._press([(0, c, f) for c in chars for f in (4, 6)] + end)


class ComDoor:  # pragma: no cover - needs Windows and Excel
    """Excel through COM. Every running Excel is found through Windows' Running Object Table,
    where each open workbook is listed by its path or web address."""

    def __init__(self) -> None:
        self.unsure = False

    @contextmanager
    def session(self) -> Iterator[None]:
        try:
            import pythoncom
        except ImportError:
            raise APError("not_available", NOT_WINDOWS) from None
        pythoncom.CoInitialize()
        try:
            yield
        finally:
            import gc

            gc.collect()  # let go of Excel's objects before COM closes on this thread
            pythoncom.CoUninitialize()

    def clear_filter(self, cell: Any) -> bool:
        return clear_filter(cell)

    def _applications(self) -> list[Any]:
        import pythoncom
        import win32com.client

        found: dict[int, Any] = {}

        def add(app: Any) -> None:
            app = _Guarded(app)
            found.setdefault(int(app.Hwnd), app)

        self.unsure = False
        rot = pythoncom.GetRunningObjectTable()
        context = pythoncom.CreateBindCtx(0)
        for moniker in rot.EnumRunning():
            try:
                name = moniker.GetDisplayName(context, None)
                if not re.search(r"\.xls[xmb]?$", unquote(name), re.I):
                    continue
                unknown = rot.GetObject(moniker)
                book = win32com.client.Dispatch(unknown.QueryInterface(pythoncom.IID_IDispatch))
                add(_asking(lambda book=book: book.Application))
            except ExcelBusy:
                self.unsure = True
            except Exception:  # an entry left by a closed program, or not a workbook
                log.debug("skipped a running object", exc_info=True)
        try:
            add(win32com.client.GetActiveObject("Excel.Application"))
        except ExcelBusy:
            self.unsure = True
        except Exception:  # Excel is not running, or was found above
            log.debug("no active Excel", exc_info=True)
        return list(found.values())

    def workbooks(self) -> list[Any]:
        out = []
        for app in self._applications():
            try:
                books = app.Workbooks
                out += [books.Item(i) for i in range(1, int(books.Count) + 1)]
            except ExcelBusy:
                self.unsure = True  # this one is being typed in; the tracker may be in another
        return out

    def protected(self) -> list[str]:
        out = []
        for app in self._applications():
            windows = app.ProtectedViewWindows
            for i in range(1, int(windows.Count) + 1):
                try:
                    out.append(str(windows.Item(i).Workbook.Name))
                except ExcelBusy:
                    raise
                except Exception:
                    log.debug("a Protected View window did not answer", exc_info=True)
        return out

    def enter(self, cell: Any, value: Any, ready: Callable[[], None] = _nothing) -> None:
        type_in(WinKeys(), cell, value, ready)

    def to_front(self, workbook: Any) -> bool:
        try:
            hwnd = int(workbook.Windows.Item(1).Hwnd)
        except Exception:
            try:
                hwnd = int(workbook.Application.Hwnd)
            except Exception:
                return False
        try:
            return bring_to_front(hwnd)
        except Exception:
            log.warning("Excel's window could not be brought to the front", exc_info=True)
            return False


def bring_to_front(hwnd: int) -> bool:  # pragma: no cover - needs Windows
    """Restore the window if it is minimised, then make it the foreground window.

    Windows refuses that to a program without the latest input, and here the click went to the
    web view's own process. An empty mouse event (no movement, no button) counts as input. If
    that is not enough, share the foreground window's input queue for the moment of the call.
    """
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    user32.GetForegroundWindow.restype = wintypes.HWND
    for fn in ("IsIconic", "SetForegroundWindow", "BringWindowToTop"):
        getattr(user32, fn).argtypes = [wintypes.HWND]
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.c_void_p]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
    user32.mouse_event.argtypes = [wintypes.DWORD] * 4 + [ctypes.c_size_t]

    def in_front() -> bool:
        return int(user32.GetForegroundWindow() or 0) == hwnd

    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    user32.mouse_event(1, 0, 0, 0, 0)  # MOUSEEVENTF_MOVE by nothing
    user32.SetForegroundWindow(hwnd)
    if in_front():
        return True
    me = kernel32.GetCurrentThreadId()
    other = user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), None)
    joined = bool(other and other != me and user32.AttachThreadInput(me, other, True))
    try:
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    finally:
        if joined:
            user32.AttachThreadInput(me, other, False)
    time.sleep(0.05)
    return in_front()


def default_door() -> ExcelDoor:
    if sys.platform != "win32":
        raise APError("not_available", NOT_WINDOWS)
    return ComDoor()
