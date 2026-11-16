"""Write a ``ReviewBook`` to an .xlsx file with openpyxl (plan §6.4).

Only ever creates a new file: the name is the configured workbook name plus the run's date
and time, in the folder of the configured path; if that name exists, it refuses. The
workbook is built in memory and written in one go, so a failure leaves no half file.
Nothing is deleted, overwritten or created outside that folder (CLAUDE.md hard rule 2).

Text from emails and PDFs is data: every string is stored as a plain string, so a text that
starts with ``=``, ``+``, ``-`` or ``@`` is never a formula.
"""

from __future__ import annotations

import io
import re
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from apagent.review_rules import Formats
from apagent.review_sheet import Column, ReviewBook, Sheet

MAX_TEXT = 32000  # Excel holds at most 32,767 characters in a cell
GRAY = PatternFill(start_color="D9D9D9", end_color="D9D9D9", fill_type="solid")
_WIDTH = {"id": 14, "text": 18, "money": 14, "date": 12, "percent": 11, "int": 10}
WIDE = 60
_NUMBER_ID = re.compile(r"[1-9][0-9]{0,14}")  # at most 15 digits: Excel keeps no more


class ReviewFileExistsError(Exception):
    """The file for this run already exists; nothing was written."""


class ReviewFolderMissingError(Exception):
    """The folder for the workbook is not there; no folder is made."""


def run_file_name(configured: Path, when: datetime) -> str:
    """``AP Review.xlsx`` + 2026-11-16 09:30 -> ``AP Review 2026-11-16 0930.xlsx``."""
    return f"{configured.stem} {when:%Y-%m-%d %H%M}{configured.suffix or '.xlsx'}"


def plain_text(value: str) -> str:
    """The text as it will be stored: control characters off, cut to what a cell holds."""
    return ILLEGAL_CHARACTERS_RE.sub("", value)[:MAX_TEXT]


def _put(ws, row: int, col: int, value, column: Column, formats: Formats) -> None:
    cell = ws.cell(row=row, column=col)
    if value is None or value == "":
        return  # an empty cell has no value and no format
    if isinstance(value, str) and column.kind == "id" and _NUMBER_ID.fullmatch(value):
        # The tracker holds a vendor ID or a single PO as a number.
        cell.value = int(value)
        cell.number_format = "0"
    elif isinstance(value, str):
        cell.value = plain_text(value)
        cell.data_type = "s"  # never a formula, whatever the text starts with
        cell.number_format = "@"
    elif isinstance(value, bool):
        raise TypeError("a yes/no cell must be text")
    elif isinstance(value, date | datetime):
        cell.value = value
        cell.number_format = formats.date
    elif isinstance(value, Decimal):
        cell.value = value
        # Money by default, also in a text column (Updates holds old and new values there).
        cell.number_format = formats.percent if column.kind == "percent" else formats.money
    elif isinstance(value, int):
        cell.value = value
        cell.number_format = "0"
    else:
        raise TypeError(f"cannot write {type(value).__name__}")
    if column.gray:
        cell.fill = GRAY
    if column.wide or (isinstance(value, str) and "\n" in value):
        cell.alignment = Alignment(wrap_text=True, vertical="top")


def _sheet(wb: Workbook, sheet: Sheet, formats: Formats, first: bool) -> None:
    ws = wb.active if first else wb.create_sheet()
    ws.title = sheet.name[:31]
    for c, column in enumerate(sheet.columns, start=1):
        head = ws.cell(row=1, column=c, value=column.header)
        head.data_type = "s"
        head.font = Font(bold=True)
        head.alignment = Alignment(wrap_text=True, vertical="top")
        ws.column_dimensions[get_column_letter(c)].width = max(
            WIDE if column.wide else _WIDTH[column.kind], min(len(column.header) + 2, 40))
    for r, values in enumerate(sheet.rows, start=2):
        if len(values) != len(sheet.columns):
            raise ValueError(f"sheet {sheet.name!r}: a row has {len(values)} cells for "
                             f"{len(sheet.columns)} columns")
        for c, (value, column) in enumerate(zip(values, sheet.columns, strict=True), start=1):
            _put(ws, r, c, value, column, formats)
    if sheet.note:
        note = ws.cell(row=2, column=1, value=plain_text(sheet.note))
        note.data_type = "s"
        note.font = Font(italic=True)
    ws.freeze_panes = "A2"
    if sheet.columns and sheet.rows:
        ws.auto_filter.ref = f"A1:{get_column_letter(len(sheet.columns))}{len(sheet.rows) + 1}"


def render(book: ReviewBook, formats: Formats) -> bytes:
    wb = Workbook()
    for i, sheet in enumerate(book.sheets):
        _sheet(wb, sheet, formats, first=i == 0)
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def write_review(book: ReviewBook, formats: Formats, configured: Path, when: datetime) -> Path:
    """Create the run's workbook next to ``configured``; refuse if it is already there."""
    folder = configured.parent
    if not folder.is_dir():
        raise ReviewFolderMissingError(str(folder))
    target = folder / run_file_name(Path(configured.name), when)
    data = render(book, formats)  # build everything first: a failure writes nothing
    try:
        with target.open("xb") as fh:
            fh.write(data)
    except FileExistsError:
        raise ReviewFileExistsError(str(target)) from None
    return target
