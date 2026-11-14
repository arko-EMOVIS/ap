"""Reading a workbook as a table. Synthetic workbooks built in tmp_path only."""

from datetime import datetime
from pathlib import Path

import pytest
from openpyxl import Workbook

from apagent.io import tables
from apagent.io.files import FileBusyError
from apagent.io.tables import TableError, read_table


def make(path: Path, rows, sheet="SAPUI5 Export", extra_sheet=None) -> Path:
    wb = Workbook()
    ws = wb.active
    ws.title = sheet
    for row in rows:
        ws.append(row)
    if extra_sheet:
        wb.create_sheet(extra_sheet).append(["other"])
    wb.save(path)
    return path


def test_reads_headers_and_rows(tmp_path):
    path = make(
        tmp_path / "a & b.xlsx",
        [
            [" PO ", None, "Amount"],
            ["4500000001", "x", 13409.6],
            [None, None, None],
            [None, "  ", None],
            ["2", "y", 5],
        ],
    )
    t = read_table(path, "SAPUI5 Export")
    assert t.name == "a & b.xlsx"
    assert t.headers == ("PO", "", "Amount")
    assert t.rows == (("4500000001", "x", 13409.6), ("2", "y", 5))
    assert isinstance(t.modified, datetime)


def test_first_sheet_by_default_and_missing_sheet(tmp_path):
    path = make(tmp_path / "a.xlsx", [["h"], ["v"]], extra_sheet="Second")
    assert read_table(path).headers == ("h",)
    with pytest.raises(TableError, match="Nope"):
        read_table(path, "Nope")


def test_zero_byte_file_is_busy(tmp_path):
    path = tmp_path / "empty.xlsx"
    path.write_bytes(b"")
    with pytest.raises(FileBusyError):
        read_table(path)


def test_not_a_workbook(tmp_path):
    path = tmp_path / "bad.xlsx"
    path.write_bytes(b"this is not a zip file")
    with pytest.raises(TableError):
        read_table(path)


def test_permission_error_is_retried(tmp_path, monkeypatch):
    path = make(tmp_path / "a.xlsx", [["h"], ["v"]])
    real, calls, naps = tables.load_workbook, [], []

    def flaky(*args, **kwargs):
        calls.append(1)
        if len(calls) < 3:
            raise PermissionError("locked")
        return real(*args, **kwargs)

    monkeypatch.setattr(tables, "load_workbook", flaky)
    assert read_table(path, sleep=naps.append).rows == (("v",),)
    assert len(calls) == 3 and len(naps) == 2


def test_stays_locked_is_busy(tmp_path, monkeypatch):
    path = make(tmp_path / "a.xlsx", [["h"]])

    def locked(*args, **kwargs):
        raise PermissionError("locked")

    monkeypatch.setattr(tables, "load_workbook", locked)
    with pytest.raises(FileBusyError):
        read_table(path, retries=2, sleep=lambda s: None)
