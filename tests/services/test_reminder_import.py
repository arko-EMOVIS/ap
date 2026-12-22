"""Reading the reminder workbook, on small made-up ones."""

from __future__ import annotations

from datetime import datetime

import openpyxl
import pytest
from openpyxl.worksheet.table import Table

from ap import reminder_import
from ap.errors import APError
from ap.reminder_import import read_workbook

LOG = [
    "Sent On", "Mode", "Requestor", "Sent To", "Missing PO", "Pending Approval", "Missing GR",
    "Invoices", "Attachments", "Result",
]  # fmt: skip
SETTINGS = {
    "Send from (shared mailbox)": "payables@example.com",
    "CC (optional)": "lead@example.com; second@example.com",
    "Days between reminders": 3,
    "Contact 1 name": "Priya Nair",
    "Contact 1 email": "priya@example.com",
    "Contact 2 name": None,
    "Signature": "Accounts Payable_x000D_\nMade Up Roads",  # how Excel saves a macro's line break
}
AT = datetime(2026, 12, 14, 9, 30)


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    real = reminder_import.read_steady
    monkeypatch.setattr(
        reminder_import, "read_steady", lambda p, w: real(p, w, sleep=lambda s: None)
    )


def line(at=AT, mode="Send", name="Dana Whitlock", to="dana@example.com", counts=(1, 0, 2),
         invoices="Halden 1; Halden 2; Tessera 3", result="OK"):  # fmt: skip
    return [at, mode, name, to, *counts, invoices, 1, result]


def workbook(path, *, people=(), log=(), settings=SETTINGS, quick=(23, "On"), drop=(),
             heads=("Name", "Email", "Source", "Added On"), log_heads=LOG):  # fmt: skip
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Reminders"
    ws["A1"] = "AP Reminder Emails"
    ws["A6"], ws["C6"] = "GR deadline", quick[0]
    ws["A7"], ws["C7"] = "Pending approval", quick[1]
    st = wb.create_sheet("Settings")
    st["A5"], st["B5"] = "Setting", "Value"
    for n, (label, value) in enumerate(settings.items(), start=8):
        st.cell(n, 1, label)
        st.cell(n, 2, value)
    for title, name, top, head, rows in (
        ("Directory", "tblDirectory", 6, heads, people),
        ("Send Log", "tblLog", 5, log_heads, log),
    ):
        sh = wb.create_sheet(title)
        sh["A1"] = title
        for r, row in enumerate([head, *rows], start=top):
            for c, value in enumerate(row, start=1):
                sh.cell(r, c, value)
        last = f"{openpyxl.utils.get_column_letter(len(head))}{top + max(1, len(rows))}"
        sh.add_table(Table(displayName=name, ref=f"A{top}:{last}"))
    for title in drop:
        del wb[title]
    wb.save(path)
    return path


def test_the_whole_workbook(tmp_path):
    path = workbook(
        tmp_path / "AP Reminder Emails.xlsm",
        people=[["Dana Whitlock", "dana@example.com", "Outlook", AT], ["Marcus Hale", None]],
        log=[line()],
    )
    before = path.read_bytes()
    got = read_workbook(path)
    assert [(p.name, p.email) for p in got.people] == [
        ("Dana Whitlock", "dana@example.com"),
        ("Marcus Hale", ""),
    ]
    assert got.sent == [
        {"at": AT.astimezone(), "name": "Dana Whitlock", "to": "dana@example.com", "invoices": 3}
    ]
    assert got.sent[0]["at"].tzinfo is not None
    s = got.settings
    assert (s.sender, s.days_between) == ("payables@example.com", 3)
    assert s.cc == "lead@example.com; second@example.com"
    assert [(c.name, c.email) for c in s.contacts] == [("Priya Nair", "priya@example.com")]
    assert s.signature == "Accounts Payable\nMade Up Roads"
    assert (s.gr_deadline_day, s.pending_approval) == (23, True)
    assert got.warnings == []
    assert path.read_bytes() == before


def test_only_what_really_went_out_counts(tmp_path):
    log = [
        line(mode="Send"),
        line(mode="Send (confirmed)"),
        line(mode="Send (draft)"),
        line(mode="Test"),
        line(mode="Test (draft)"),
        line(mode="Send", result="Error: send - no permission"),
        line(mode=None),
    ]
    assert len(read_workbook(workbook(tmp_path / "w.xlsm", log=log)).sent) == 2


@pytest.mark.parametrize(
    "written, read",
    [
        ("2026-12-14 09:30", AT),
        ("2026-12-14T09:30:00", AT),
        ("12/14/2026 9:30 AM", AT),
        ("12-14-26 9:30 AM", AT),
        ("12/14/2026", datetime(2026, 12, 14)),
        (46370.395833333336, AT),
        (datetime(2026, 12, 14, 9, 29, 59, 999000), AT),
    ],
)
def test_dates_as_cells_numbers_and_text(tmp_path, written, read):
    got = read_workbook(workbook(tmp_path / "w.xlsx", log=[line(at=written)]))
    assert [s["at"] for s in got.sent] == [read.astimezone()]


def test_a_date_nobody_can_read_is_said(tmp_path):
    log = [line(at="last week"), line(at=None), line()]
    got = read_workbook(workbook(tmp_path / "w.xlsx", log=log))
    assert len(got.sent) == 1 and "2 lines" in got.warnings[0]


def test_other_columns_blank_rows_and_doubles(tmp_path):
    path = workbook(
        tmp_path / "w.xlsm",
        heads=("Team", " email", "Name ", "Email"),
        people=[
            ["Ops", "mailto:dana@example.com", " Dana  Whitlock ", "old"],
            [None] * 4,
            ["Ops", "ask reception", "Elena Voss", None],
            ["Ops", "other@example.com", "dana whitlock", None],
            ["Ops", "nobody@example.com", None, None],
        ],
        log_heads=[h for h in LOG if h != "Pending Approval"],  # an older workbook
        log=[
            [AT, "Send", "Dana Whitlock", "dana@example.com", 1, 1, "a; b", 0, "OK"],
            [None] * 9,
            [AT, "Send", "Dana Whitlock", "dana@example.com", None, None, "a; b; c;", 0, "OK"],
        ],
    )
    got = read_workbook(path)
    assert [(p.name, p.email) for p in got.people] == [
        ("Dana Whitlock", "dana@example.com"),
        ("Elena Voss", ""),
    ]
    assert "Elena Voss" in got.warnings[0]
    assert [s["invoices"] for s in got.sent] == [2, 3]


def test_missing_sheets(tmp_path):
    path = workbook(
        tmp_path / "w.xlsm", people=[["Dana Whitlock", "dana@example.com"]],
        drop=("Settings", "Send Log", "Reminders"),
    )  # fmt: skip
    got = read_workbook(path)
    assert len(got.people) == 1 and got.sent == [] and got.settings.days_between == 2
    assert len(got.warnings) == 2


@pytest.mark.parametrize("day, read", [("Off", None), (None, None), (31, 31), (32, None)])
def test_the_deadline_day(tmp_path, day, read):
    got = read_workbook(workbook(tmp_path / "w.xlsm", quick=(day, "Off")))
    assert got.settings.gr_deadline_day == read and not got.settings.pending_approval


def test_another_workbook(tmp_path):
    wb = openpyxl.Workbook()
    wb.active.title = "Directory"
    wb.active.append(["Extension", "Room"])
    wb.create_sheet("Settings").append(["Colour", "Blue"])
    wb.save(tmp_path / "phones.xlsx")
    with pytest.raises(APError) as e:
        read_workbook(tmp_path / "phones.xlsx")
    assert e.value.code == "wrong_file" and "not the reminder workbook" in e.value.message


def test_not_a_workbook_at_all(tmp_path):
    (tmp_path / "notes.xlsm").write_text("hello")
    with pytest.raises(APError) as e:
        read_workbook(tmp_path / "notes.xlsm")
    assert e.value.code == "file_broken"
    with pytest.raises(APError) as e:
        read_workbook(tmp_path / "gone.xlsm")
    assert e.value.code == "file_missing"
