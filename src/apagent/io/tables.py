"""Read one sheet of an Excel workbook as plain data, read-only.

Never saves, writes, moves or deletes. A file that is locked (OneDrive sync)
or an empty placeholder is "busy": retried, then ``FileBusyError``.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from openpyxl import load_workbook
from pydantic import BaseModel, ConfigDict

from apagent.io.files import FileBusyError


class TableError(Exception):
    """The file is not a workbook we can read, or lacks the sheet asked for."""


class Table(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str  # file name
    headers: tuple[str, ...]  # trimmed; an empty header is ""
    rows: tuple[tuple[Any, ...], ...]  # cells as openpyxl gives them; blank rows dropped
    modified: datetime  # the file's last-modified time (local)


def _blank(cell: Any) -> bool:
    return cell is None or (isinstance(cell, str) and not cell.strip())


def _read(path: Path, sheet: str | None, header_row: int) -> Table:
    stat = path.stat()
    if stat.st_size == 0:  # a cloud placeholder that has not been downloaded
        raise FileBusyError(f"{path.name} is empty (not downloaded yet?)")
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        if sheet is not None and sheet not in wb.sheetnames:
            raise TableError(f"{path.name}: no sheet named {sheet!r}")
        ws = wb[sheet] if sheet is not None else wb.worksheets[0]
        raw = list(ws.iter_rows(values_only=True))
    finally:
        wb.close()
    if len(raw) < header_row:
        raise TableError(f"{path.name}: no header row")
    headers = tuple("" if h is None else str(h).strip() for h in raw[header_row - 1])
    rows = tuple(
        tuple(row) + (None,) * (len(headers) - len(row))
        for row in raw[header_row:]
        if not all(_blank(cell) for cell in row)
    )
    return Table(
        name=path.name,
        headers=headers,
        rows=rows,
        modified=datetime.fromtimestamp(stat.st_mtime),
    )


def read_table(
    path: Path,
    sheet: str | None = None,
    *,
    header_row: int = 1,
    retries: int = 3,
    sleep: Callable[[float], None] = time.sleep,
) -> Table:
    """The sheet's header row and data rows. ``sheet=None`` is the first sheet."""
    attempts = max(retries, 1)
    for attempt in range(attempts):
        try:
            return _read(path, sheet, header_row)
        except (TableError, FileBusyError):
            raise
        except PermissionError:
            if attempt + 1 < attempts:
                sleep(0.5 * (attempt + 1))
        except Exception as exc:
            raise TableError(
                f"{path.name}: not a readable workbook ({type(exc).__name__})"
            ) from exc
    raise FileBusyError(f"{path.name} stayed locked")
