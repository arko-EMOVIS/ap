"""A refresh that AP refuses never changes the copies of the last good one: New Invoices reads those
again later."""

from __future__ import annotations

from datetime import UTC, date, datetime
from types import SimpleNamespace

import openpyxl
import pytest

from ap import sources
from ap.app.bridge import Api
from ap.demo import build_world
from ap.errors import APError
from ap.io.safe import WriteArea

TODAY = date(2026, 12, 22)


@pytest.fixture
def ready(tmp_path):
    build_world(tmp_path / "home" / "Made Up", TODAY)
    out = Api(home=tmp_path / "home", local=tmp_path / "local", today=lambda: TODAY,
              now=lambda: datetime(2026, 12, 22, 9, 30, tzinfo=UTC))  # fmt: skip
    out.refresh()
    assert out._current().wait(90)
    yield out
    out._close()


def keep_rows(path, sheet, first):
    wb = openpyxl.load_workbook(path)
    ws = wb[sheet] if sheet else wb.worksheets[0]
    ws.delete_rows(first, ws.max_row)
    wb.save(path)


def test_refused_exports_are_not_used_by_new_invoices(ready, tmp_path):
    ws = ready._current()
    ws.new_invoices()
    was = len(ws._known.po)
    lists = [p for p in (tmp_path / "home").rglob("*.xlsx")
             if "purchase order list" in p.name.lower()]  # fmt: skip
    for path in lists:
        keep_rows(path, None, 5)
    with pytest.raises(APError, match="were not used"):
        ws.refresh_now()
    ws._known = None  # as after a change in Settings
    ws.new_invoices()
    assert len(ws._known.po) == was > 10


def test_the_tracker_of_a_failed_refresh_is_not_used_either(ready, tmp_path):
    ws = ready._current()
    ws.new_invoices()
    kept = ws._read_from[0]
    was = kept.read_bytes()
    keep_rows(ws.folders.tracker(TODAY), "AP Invoices", 40)
    for p in (tmp_path / "home").rglob("*.xlsx"):
        if "material documents" in p.name.lower():
            p.write_bytes(b"not a workbook")
    with pytest.raises(APError):
        ws.refresh_now()
    assert ws._read_from[0] == kept and kept.read_bytes() == was


def book(path, value):
    wb = openpyxl.Workbook()
    wb.active["A1"] = value
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)


def value(path):
    return openpyxl.load_workbook(path).active["A1"].value


@pytest.fixture
def copies(tmp_path):
    return sources.Copies(WriteArea(tmp_path / "L"), tmp_path / "L", lambda _: None)


def test_a_file_saved_while_ap_copies_it_does_not_replace_the_accepted_copy(
    copies, tmp_path, monkeypatch
):
    folder = tmp_path / "SAP Exports" / "12 22 2026"
    names = list(sources.EXPORTS)
    found = SimpleNamespace(folder=folder, files={n: folder / f"{n}.xlsx" for n in names})
    for p in found.files.values():
        book(p, "accepted")
    tracker = tmp_path / "Tracker.xlsx"
    book(tracker, "accepted")
    first, exports = copies.tracker(tracker)[0], copies.exports(found)
    copies.used(first, exports)
    copies._seen.clear()  # they are read again
    real = sources.read_steady

    def saved_meanwhile(source, *a, **kw):
        book(source, "saved meanwhile, and longer than before")
        return real(source, *a, **kw)

    monkeypatch.setattr(sources, "read_steady", saved_meanwhile)
    second, others = copies.tracker(tracker)[0], copies.exports(found)
    assert second != first and others != exports
    assert value(first) == "accepted" and value(second).startswith("saved")
    assert {value(p) for p in exports.iterdir()} == {"accepted"}
    assert {value(p)[:5] for p in others.iterdir()} == {"saved"} and others.name == folder.name


def test_only_the_accepted_and_the_newest_copy_stay(copies, tmp_path):
    tracker, home = tmp_path / "Tracker.xlsx", tmp_path / "L" / "tracker"
    book(home / "Tracker.xlsx", "of an older AP")
    for i in range(5):
        book(tracker, "x" * 50 * (i + 1))
        path = copies.tracker(tracker)[0]
        if i == 1:
            copies.used(path, path)
            accepted = path
    assert {p.name for p in home.iterdir()} == {accepted.parent.name, path.parent.name}
    assert accepted.is_file() and value(path) == "x" * 250
    again = copies.tracker(tracker)[0]
    assert again == path
