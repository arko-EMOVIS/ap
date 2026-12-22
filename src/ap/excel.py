"""Go to Cell: select an invoice's cell in the tracker the person has open in Excel (PLAN §3).

It only looks and selects. It never writes a cell, saves, closes, or changes a filter: the only
Excel calls here read a property, read a block of values, or are ``Application.Goto``.

The row is found again every time, by the invoice number, the vendor ID and the vendor name,
because rows move when people sort. Not found exactly once: nothing is selected, and AP says so.

The logic talks to the small ``ExcelDoor`` interface; ``ComDoor`` is the real one (Windows).
"""

from __future__ import annotations

import logging
import re
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import unquote

from ap.errors import APError
from ap.model import Invoice

log = logging.getLogger(__name__)

SHEET = "AP Invoices"
KEYS = ("Invoice #", "Vendor ID", "Vendor Name")
# the marks' field names, and the columns a person may want to go to
FIELDS = {
    "PR/PO": "PR/PO",
    "GR": "GR",
    "GRREQ": "GR",
    "FILE": "File Name",
    "File Name": "File Name",
    "Invoice #": "Invoice #",
    "Company": "Company",
}
HEADER_ROWS = 20
HEADER_COLS = 100

BUSY = "Excel is busy. Finish editing the cell, then try again."
NOT_OPEN = "The tracker is not open in Excel. Open it, then try again."
PROTECTED = "The tracker is open in Protected View. Click Enable Editing in Excel, then try again."
NO_ANSWER = "Excel did not answer. Try again."
NOT_WINDOWS = "Go to Cell works on Windows, with the tracker open in Excel."


class ExcelBusy(Exception):
    """Excel turned the call away: a cell is being edited or a dialog is open."""


class ExcelDoor(Protocol):
    """What Go to Cell needs from Excel. ``workbooks`` gives Excel's own Workbook objects from
    every running Excel; the others are the only things done with Excel itself."""

    unsure: bool  # an Excel turned the question away, so ``workbooks`` may lack some

    def session(self): ...  # a context manager around one use

    def workbooks(self) -> list[Any]: ...

    def protected(self) -> list[str]: ...  # full names of files open in Protected View

    def to_front(self, workbook: Any) -> bool: ...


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


def same(a: Any, b: Any) -> bool:
    return " ".join(cell_text(a).split()).casefold() == " ".join(cell_text(b).split()).casefold()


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
    compared. A file on this PC must be exactly the tracker's path.
    """
    ours, theirs = _parts(str(target.path)), _parts(full_name)
    if not theirs or theirs[-1] != ours[-1]:
        return False
    if not re.match(r"^https?://", full_name, re.I):
        return theirs == ours
    if target.demo:
        return False
    if len(theirs) < 2 or len(ours) < 2 or theirs[-2] != ours[-2]:
        return False
    if len(theirs) >= 3 and len(ours) >= 3:
        # "1391 - …": another company's folder is another file
        mine, other = (re.match(r"^(\d{4})\b", p[-3]) for p in (ours, theirs))
        if mine and other and mine.group(1) != other.group(1):
            return False
    return True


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


def find_spot(ws: Any, invoice: Invoice, field: str) -> Spot:
    """The one cell for this invoice and field, or an ``APError`` that says why not."""
    used = ws.UsedRange
    first_row, first_col = int(used.Row), int(used.Column)
    last_row = first_row + int(used.Rows.Count) - 1
    last_col = min(first_col + int(used.Columns.Count) - 1, HEADER_COLS)

    top = ws.Range(f"A1:{column_letter(max(last_col, 2))}{HEADER_ROWS}").Value
    header_row, names = 0, []
    for n, row in enumerate(top, start=1):
        texts = [" ".join(cell_text(v).split()) for v in row]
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
    if len(hits) > 1:
        rows = ", ".join(str(h) for h in hits[:5])
        raise APError(
            "not_unique",
            f"Invoice {invoice.number} from {invoice.vendor} is in the tracker {len(hits)} times "
            f"(rows {rows}), so AP did not choose one.",
        )
    return Spot(hits[0], names.index(wanted) + 1)


def _open_tracker(door: ExcelDoor, target: Target) -> Any:
    copies = 0
    ours, read_only = [], []
    for wb in door.workbooks():
        full = str(wb.FullName)
        if is_tracker(full, target):
            (read_only if bool(wb.ReadOnly) else ours).append(wb)
        elif _parts(full)[-1:] == _parts(target.path.name):
            copies += 1
    if ours or read_only:
        return (ours or read_only)[0]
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


def go_to(door: ExcelDoor, target: Target, invoice: Invoice, field: str) -> dict[str, Any]:
    """One try. ``ExcelBusy`` when Excel turned a call away."""
    wb = _open_tracker(door, target)
    ws = _sheet(wb)
    spot = find_spot(ws, invoice, field)
    cell = ws.Range(spot.cell)
    hidden_row = bool(cell.EntireRow.Hidden)
    hidden_col = bool(cell.EntireColumn.Hidden)
    wb.Application.Goto(cell, False)
    front = door.to_front(wb)
    if hidden_row:
        text = f"Cell {spot.cell} is selected, but a filter hides row {spot.row}."
    elif hidden_col:
        text = f"Cell {spot.cell} is selected, but its column is hidden."
    elif not front:
        text = f"Cell {spot.cell} is selected. Switch to Excel to see it."
    else:
        text = f"Cell {spot.cell} is selected."
    return {"ok": True, "cell": spot.cell, "hidden": hidden_row or hidden_col, "message": text}


def go_to_cell(
    door: ExcelDoor,
    target: Target,
    invoice: Invoice,
    field: str,
    *,
    patience: float = 3.0,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> dict[str, Any]:
    """Try for a few seconds while Excel is busy, then say so."""
    if field not in FIELDS:
        raise APError("invalid_input", "That is not a tracker column AP knows.")
    end = clock() + patience
    with door.session():
        while True:
            try:
                return go_to(door, target, invoice, field)
            except ExcelBusy as exc:
                if clock() >= end:
                    raise APError("excel_busy", BUSY) from exc
                sleep(0.25)


# -- the real Excel ------------------------------------------------------------------------------

RPC_E_CALL_REJECTED = 0x80010001
RPC_E_SERVERCALL_RETRYLATER = 0x8001010A
VBA_E_IGNORE = 0x800AC472  # Excel while a cell is being edited
APPLICATION_ERROR = 0x800A03EC  # "1004": Goto while a cell is being edited or a dialog is open
BUSY_CODES = {RPC_E_CALL_REJECTED, RPC_E_SERVERCALL_RETRYLATER, VBA_E_IGNORE, APPLICATION_ERROR}


def busy_error(exc: BaseException) -> bool:
    """Is this COM error Excel saying "not now"? The code is on the error itself or, for an
    error inside Excel, in its details."""
    codes = [getattr(exc, "hresult", None)]
    info = getattr(exc, "excepinfo", None)
    if isinstance(info, tuple) and len(info) >= 6:
        codes.append(info[5])
    return any(isinstance(c, int) and (c & 0xFFFFFFFF) in BUSY_CODES for c in codes)


class _Guarded:
    """Wraps one of Excel's objects: "not now" errors become ``ExcelBusy``, and nothing can be
    set or called except what Go to Cell uses, so no change here can start writing by accident."""

    CALLS = frozenset({"Item", "Range", "Goto"})
    READS = frozenset(
        {
            "Application", "Count", "EntireColumn", "EntireRow", "FullName", "Hidden", "Hwnd",
            "Name", "ProtectedViewWindows", "ReadOnly", "Row", "Column", "Rows", "Columns",
            "UsedRange", "Value", "Windows", "Workbook", "Workbooks", "Worksheets",
        }
    )  # fmt: skip

    def __init__(self, obj: Any) -> None:
        object.__setattr__(self, "_obj", obj)

    def __setattr__(self, name: str, value: Any) -> None:
        raise PermissionError(f"Go to Cell never changes Excel ({name})")

    def __getattr__(self, name: str) -> Any:
        if name not in self.CALLS and name not in self.READS:
            raise PermissionError(f"Go to Cell never uses {name}")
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
        except (APError, ExcelBusy):
            raise
        except pythoncom.com_error as exc:
            log.warning("Excel answered with an error", exc_info=True)
            raise APError("not_available", NO_ANSWER) from exc
        finally:
            import gc

            gc.collect()  # let go of Excel's objects before COM closes on this thread
            pythoncom.CoUninitialize()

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
