"""Finding the folder, the exports, the PDFs and Claude's run; private copies."""

from __future__ import annotations

import json
import os
import shutil
from datetime import date, datetime
from pathlib import Path

import openpyxl
import pytest

from ap import claude_run, folders, listing, sources
from ap.errors import APError, FileBroken
from ap.export_check import Counts
from ap.folders import Folders, Settings
from ap.headings import headings
from ap.io.safe import WriteArea

from .conftest import (
    AWAITING,
    HALDEN,
    KEY,
    NOT_RECORDED,
    TODAY,
    VENDOR_FILES,
    pdf,
    save_export,
    save_exports,
    save_tracker,
    save_workbook,
    tree,
)


def quiet(_seconds):
    pass


# -- the folder -------------------------------------------------------------------------------


def test_the_folder_is_found_under_home(home, root):
    before = tree(home)
    assert folders.search(home, TODAY) == root
    assert folders.search(home / "Made Up Operations" / "Finance NA - General", TODAY) is None
    assert tree(home) == before


def test_one_tracker_for_years_on_end(root, home, tmp_path):
    later = date(2029, 3, 1)
    assert folders.search(home, later) == root == folders.pick(root, later)
    source = folders.find_tracker(root, later)
    assert source.name == "2026 Accounts Payable.xlsx"
    copies = sources.Copies(WriteArea(tmp_path / "L"), tmp_path / "L", quiet)
    assert copies.older_tracker(root, source, later) == []


def test_a_newer_tracker_beside_one_with_open_invoices(root, tmp_path):
    save_tracker(root / "2027 Accounts Payable.xlsx", rows=[])
    later = date(2027, 1, 4)
    copies = sources.Copies(WriteArea(tmp_path / "L"), tmp_path / "L", quiet)
    before = tree(root)
    said = copies.older_tracker(root, folders.find_tracker(root, later), later)
    assert len(said) == 1 and "2 invoices are still open in “2026 Accounts Payable.xlsx”" in said[0]
    assert tree(root) == before
    assert copies.older_tracker(root, folders.find_tracker(root, TODAY), TODAY) == []


def test_no_folder_without_a_tracker(home, root):
    (root / "2026 Accounts Payable.xlsx").unlink()
    (root / "~$2026 Accounts Payable.xlsx").write_bytes(b"x")
    (root / "2026 Accounts Payable review.xlsx").write_bytes(b"x")
    assert folders.search(home, TODAY) is None


def test_the_newest_tracker_that_is_not_for_next_year(root):
    save_tracker(root / "2025 Accounts Payable.xlsx")
    save_tracker(root / "2027 Accounts Payable.xlsx")
    assert folders.find_tracker(root, TODAY).name.startswith("2026")
    assert folders.find_tracker(root, date(2027, 1, 4)).name.startswith("2027")


def test_picking_one_step_off_is_understood(root, home):
    data = root / "AP Matching Data"
    data.mkdir()
    for picked in (root, root.parent, data):
        assert folders.pick(picked, TODAY) == root
    for wrong in (home, root.parent.parent, root.parent.parent / "1279 - Tech"):
        with pytest.raises(APError):
            folders.pick(wrong, TODAY)


def test_companies_and_what_ap_owns(root, home):
    f = Folders(root)
    assert list(f.companies()) == ["1279", "1280", "1320", "1391"]
    assert f.owns(root / "x.pdf")
    assert f.owns(f.companies()["1279"] / "a" / "x.pdf")
    assert not f.owns(home / "x.pdf")
    assert not f.owns(root / ".." / ".." / "x.pdf")
    assert not f.owns(root.parent / "Payroll" / "x.pdf")


def test_settings(tmp_path):
    area = WriteArea(tmp_path / "L")
    s = Settings.load(area, tmp_path / "L" / "settings.json")
    assert s.folder is None
    s.remember(tmp_path / "x")
    assert Settings.load(area, tmp_path / "L" / "settings.json").folder == tmp_path / "x"
    (tmp_path / "L" / "settings.json").write_text("{oops")
    broken = Settings.load(area, tmp_path / "L" / "settings.json")
    assert broken.folder is None and broken.broken and not s.broken


# -- the exports --------------------------------------------------------------------------------


def age(folder: Path, to=datetime(2023, 11, 14)) -> None:
    for p in folder.iterdir():
        os.utime(p, (to.timestamp(), to.timestamp()))


def test_todays_exports(root):
    found = sources.find_exports(root / "SAP Exports", TODAY)
    assert found.day == TODAY and found.fresh and found.warnings == [] and len(found.files) == 4


def test_yesterdays_exports_are_used_and_said(root):
    exports = root / "SAP Exports"
    (exports / "12 22 2026" / "Minor Purchasing.xlsx").unlink()
    age(exports / "12 21 2026", datetime(2026, 12, 21, 8))
    found = sources.find_exports(exports, TODAY)
    assert found.day == date(2026, 12, 21) and not found.fresh
    assert "3 of 4 files. Missing: Minor Purchasing" in found.warnings[0]
    assert "Monday, December 21" in found.warnings[1]


def test_exports_are_fresh_only_when_all_four_are(root):
    folder = root / "SAP Exports" / "12 22 2026"
    old = datetime(2026, 12, 18, 9).timestamp()
    os.utime(folder / "Material Documents.xlsx", (old, old))
    found = sources.find_exports(root / "SAP Exports", TODAY)
    assert not found.fresh and found.day == date(2026, 12, 18) and len(found.warnings) == 1
    assert "Material Documents (December 18)" in found.warnings[0]
    assert "Minor" not in found.warnings[0]


def test_a_second_download_wins_and_lock_files_do_not(root):
    folder = root / "SAP Exports" / "12 22 2026"
    age(folder)
    shutil.copy(folder / "Minor Purchasing.xlsx", folder / "Minor_Purchasing (1).xlsx")
    (folder / "~$Minor Purchasing.xlsx").write_bytes(b"x")
    found = sources.find_exports(root / "SAP Exports", TODAY)
    assert found.files["minor purchasing"].name == "Minor_Purchasing (1).xlsx"


def test_a_folder_dated_after_today_is_left_out(root):
    save_exports(root / "SAP Exports" / "12 21 2027")
    found = sources.find_exports(root / "SAP Exports", TODAY)
    assert found.day == TODAY and "12 21 2027" in found.warnings[0]


@pytest.mark.parametrize(
    ("name", "said"), [("Tuesday", "has no date AP knows"), ("12 25 2026", "dated after today")]
)
def test_an_exports_folder_with_an_odd_name_is_named(root, name, said):
    exports = root / "SAP Exports"
    folders = sorted(p for p in exports.iterdir() if p.is_dir())
    folders[-1].rename(exports / name)
    for p in folders[:-1]:
        shutil.rmtree(p)
    with pytest.raises(APError, match=said) as e:
        sources.find_exports(exports, TODAY)
    assert name in e.value.message


def test_no_exports(root):
    with pytest.raises(APError, match="was not found"):
        sources.find_exports(root / "nothing", TODAY)
    for sub in (root / "SAP Exports").iterdir():
        shutil.rmtree(sub)
    with pytest.raises(APError, match="no SAP exports yet"):
        sources.find_exports(root / "SAP Exports", TODAY)


def test_copies_are_made_once_and_keep_the_time(root, tmp_path, monkeypatch):
    area = WriteArea(tmp_path / "L")
    copies = sources.Copies(area, tmp_path / "L", quiet)
    source = root / "2026 Accounts Payable.xlsx"
    before = tree(root)
    copy, _ = copies.tracker(source)
    assert copy.read_bytes() == source.read_bytes()
    assert copy.stat().st_mtime_ns == source.stat().st_mtime_ns
    folder = copies.exports(sources.find_exports(root / "SAP Exports", TODAY))
    assert folder.name == "12 22 2026" and len(list(folder.iterdir())) == 4
    assert tree(root) == before

    def never(*a, **k):
        raise AssertionError("read again")

    with monkeypatch.context() as m:
        m.setattr(sources, "read_steady", never)
        assert copies.tracker(source)[0] == copy
    save_tracker(source, rows=[])
    os.utime(source, (1_800_000_000, 1_800_000_000))
    assert copies.tracker(source)[0].read_bytes() == source.read_bytes()
    # the next day: yesterday's copies go, the exports themselves stay
    save_exports(root / "SAP Exports" / "12 23 2026")
    folder = copies.exports(sources.find_exports(root / "SAP Exports", date(2026, 12, 23)))
    assert [p.name for p in folder.parent.iterdir()] == ["12 23 2026"]
    assert len(list((root / "SAP Exports").iterdir())) == 3


def test_a_half_synced_tracker_is_not_used(root, tmp_path):
    source = root / "2026 Accounts Payable.xlsx"
    whole = source.read_bytes()
    source.write_bytes(whole[: len(whole) // 2])
    copies = sources.Copies(WriteArea(tmp_path / "L"), tmp_path / "L", quiet)
    with pytest.raises(FileBroken, match="The tracker is not complete yet"):
        copies.tracker(source)
    assert not (tmp_path / "L" / "tracker").exists()


# -- the PDFs -----------------------------------------------------------------------------------


def test_listing_by_name_only(root, monkeypatch):
    f = Folders(root)
    pdf(f.companies()["1280"] / NOT_RECORDED / "2026" / "Pinegate Inv. 1 1-1-2026 $1.00.PDF")
    (root / NOT_RECORDED / "notes.docx").write_bytes(b"x")
    paid = [listing.PaidRow("1391", "Tessera Print")]

    def never(*a, **k):
        raise AssertionError("a file was opened")

    monkeypatch.setattr("builtins.open", never)
    monkeypatch.setattr(Path, "open", never)
    one, two = listing.list_pdfs(f, paid), listing.list_pdfs(f, paid)
    names = [p.rel for p in one.files]
    assert "2026/Pinegate Inv. 1 1-1-2026 $1.00.PDF" in names and "notes.docx" not in names
    assert any(n.startswith("2026/10 2026/Tessera") for n in names)
    assert not any("Corvane" in n for n in names)
    assert len(one.folders) == 9 and one.warnings == []  # the empty ones too
    assert [p.id for p in one.files] == [p.id for p in two.files]
    assert len({p.id for p in one.files}) == len(names)
    assert "Halden" not in "".join(p.id for p in one.files)


def test_a_folder_that_cannot_be_read_does_not_count_as_empty(root, monkeypatch):
    real = os.scandir

    def denied(path="."):
        if str(path).endswith(AWAITING) and "1391" in str(path):
            raise PermissionError(13, "in use", str(path))
        return real(path)

    monkeypatch.setattr(os, "scandir", denied)
    out = listing.list_pdfs(Folders(root))
    assert str(root / AWAITING) not in out.folders and str(root / NOT_RECORDED) in out.folders
    assert "1391" in out.warnings[0]


def test_a_paid_pdf_is_found_on_request(root):
    f = Folders(root)
    hit = listing.find_paid_pdf(f, "1391", "Tessera Print", "5501", "Tessera Print Inv. 5501 x")
    assert hit.name.startswith("Tessera Print Inv. 5501")
    hit = listing.find_paid_pdf(f, "1320", "Corvane Legal", "88", "Corvane Legal Inv. 88 $50")
    assert "CAD$50.00" in hit.name
    # filed under another vendor's folder, by its exact name
    pdf(root / VENDOR_FILES / "Visa" / "12 2026" / "Quill Inv. 7 12-1-2026 $5.00.pdf")
    name = "Quill Inv. 7 12-1-2026 $5.00"
    assert listing.find_paid_pdf(f, "1391", "Quill & Marrow LLP", "7", name) is not None
    # two that could be it: neither
    pdf(root / VENDOR_FILES / "Nimbus" / "Nimbus Cloud Inv. 4 1-1-2025 $1.00.pdf")
    pdf(root / VENDOR_FILES / "Nimbus" / "Nimbus Cloud Inv. 4 1-1-2026 $1.00.pdf")
    assert listing.find_paid_pdf(f, "1391", "Nimbus Cloud", "4", "Nimbus Cloud Inv. 4") is None
    assert listing.find_paid_pdf(f, "9999", "Nimbus Cloud", "4", "") is None


# -- the exports' content -------------------------------------------------------------------------


def files_in(folder):
    return {n: folder / f"{n}.xlsx" for n in sources.EXPORTS.values()}


@pytest.mark.parametrize("name", list(sources.EXPORTS.values()))
@pytest.mark.parametrize(
    ("made", "why"),
    [
        ({"rows": 0}, "has headings but no rows"),
        ({"company": 1500, "plant": 9999}, "no rows for our companies"),
        ({"without": ("Company Code", "Plant")}, "has no column"),
    ],
)
def test_an_export_that_says_nothing_is_refused(root, tmp_path, name, made, why):
    folder = root / "SAP Exports" / "12 22 2026"
    save_export(folder / f"{name}.xlsx", **made)
    counts = Counts(WriteArea(tmp_path / "L"), tmp_path / "L" / "c.json")
    for strict in (True, False):
        with pytest.raises(APError) as e:
            counts.check(folder, files_in(folder), strict)
        assert name in e.value.message and why in e.value.message
        assert "12 22 2026" in e.value.message and e.value.message.count("“") >= 2


@pytest.mark.parametrize("name", list(sources.EXPORTS.values()))
def test_an_export_under_half_of_the_last_one(root, tmp_path, name):
    folder = root / "SAP Exports" / "12 21 2026"
    for path in files_in(folder).values():
        save_export(path, rows=20)
    area, path = WriteArea(tmp_path / "L"), tmp_path / "L" / "c.json"
    counts = Counts(area, path)
    assert counts.check(folder, files_in(folder), True) == []
    counts.keep()
    new = root / "SAP Exports" / "12 22 2026"
    for p in files_in(new).values():
        save_export(p, rows=10)  # half is fine
    save_export(new / f"{name}.xlsx", rows=9)
    counts = Counts(area, path)
    said = f"“{name}” has 9 rows for our companies, the one before had 20"
    if name in ("Purchase Order list", "Material Documents"):
        with pytest.raises(APError, match=said):
            counts.check(new, files_in(new), True)
        with pytest.raises(APError, match=said):  # the same file again is no better
            counts.check(new, files_in(new), True)
    for strict in (False,) if name in ("Purchase Order list", "Material Documents") else (True,):
        (note,) = counts.check(new, files_in(new), strict)
        assert note.startswith(said)
        counts.keep()
        # said for as long as this file is used, also by a refresh with an earlier result
        assert Counts(area, path).check(new, files_in(new), True) == [note]


def test_one_export_saved_under_two_names_is_refused(root, tmp_path):
    folder = root / "SAP Exports" / "12 22 2026"
    files = files_in(folder)
    one, two = files["Requisition to Procurement"], files["Minor Purchasing"]
    save_export(one, rows=5)
    save_export(two, rows=6)
    area, path = WriteArea(tmp_path / "L"), tmp_path / "L" / "c.json"
    counts = Counts(area, path)
    assert counts.check(folder, files, True) == []
    counts.keep()
    # downloaded a second time: another file, the same rows
    save_export(tmp_path / one.name, rows=5)
    two.write_bytes((tmp_path / one.name).read_bytes())
    for strict in (True, False):
        with pytest.raises(APError) as e:  # also when only one of the two is new
            Counts(area, path).check(folder, files, strict)
        said = e.value.message
        assert "“Requisition to Procurement” and “Minor Purchasing” have the same rows" in said
        assert "were not used" in said and "Download again" in said


# -- Claude's run ---------------------------------------------------------------------------------

STATE = {"run_date": "2026-12-21", "keywords": {"77120": "matter 12"}, "rows": []}


def load(root):
    """As a refresh does, with the cache beside the made-up home."""
    cache = root.parents[4] / "cache"
    return claude_run.load_run(Folders(root), quiet, TODAY, WriteArea(cache), cache)


def test_the_workbook_is_read(root):
    save_workbook(
        root / "AP Matching.xlsx",
        state=STATE,
        keys=["1|2|GR|YES"],
        marks=[
            (KEY, "Done", ""),
            ("5|6|PR/PO|PR2099000001", "wrong ", "no"),
            ("7|8|GR|YES", "", ""),
        ],
    )
    run = load(root)
    assert run.state == STATE and run.last_run == date(2026, 12, 21)
    assert run.suggestions == ["1|2|GR|YES", KEY, "5|6|PR/PO|PR2099000001", "7|8|GR|YES"]
    assert {k: (m.mark.status, m.mark.note) for k, m in run.marks.items()} == {
        KEY: ("done", ""),
        "5|6|PR/PO|PR2099000001": ("wrong", "no"),
    }
    assert run.run_at is not None and "Monday, December 21, not today" in run.warnings[0]


def test_the_results_file_wins_and_the_workbooks_marks_still_count(root):
    save_workbook(root / "AP Matching.xlsx", state=STATE, marks=[(KEY, "Done", "")])
    data = root / "AP Matching Data"
    data.mkdir()
    results = {
        "version": 1,
        "run_at": "2026-12-22T07:05:00-05:00",
        "state": {"run_date": "2026-12-22"},
        "suggestions": ["9|9|GR|YES"],
        "review": {},
    }
    (data / "ap-results.json").write_text(json.dumps(results), encoding="utf-8")
    run = load(root)
    assert run.suggestions == ["9|9|GR|YES"] and run.state["run_date"] == "2026-12-22"
    assert run.run_at.isoformat() == "2026-12-22T07:05:00-05:00" and KEY in run.marks


@pytest.mark.parametrize("junk", [b"", b'{"state": {"a"', b"[1]", b'{"state": 5}'])
def test_broken_results_fall_back_to_the_workbook(root, junk):
    save_workbook(root / "AP Matching.xlsx", state=STATE)
    (root / "AP Matching Data").mkdir()
    (root / "AP Matching Data" / "ap-results.json").write_bytes(junk)
    run = load(root)
    assert run.state == STATE and run.status == "kept"
    assert "results file" in run.warnings[0] and "Monday, December 21" in run.warnings[1]


def results_of(root, day, hour=7):
    data = root / "AP Matching Data"
    data.mkdir(exist_ok=True)
    at = datetime(2026, 12, day, hour).astimezone().isoformat()
    raw = {"version": 1, "run_at": at, "state": {"run_date": f"2026-12-{day}"}, "suggestions": []}
    (data / "ap-results.json").write_text(json.dumps(raw), encoding="utf-8")


def test_the_later_of_the_results_file_and_the_workbook(root):
    save_workbook(root / "AP Matching.xlsx", state={"run_date": "2026-12-22", "new": 1})
    results_of(root, 20)
    run = load(root)
    assert run.state.get("new") == 1 and run.source.suffix == ".xlsx" and run.warnings == []
    results_of(root, 22)
    assert load(root).source.suffix == ".json"


def test_a_half_synced_results_file_does_not_undo_claudes_run(root):
    results_of(root, 22)
    good = load(root)
    assert good.status == "ok" and good.warnings == []
    path = root / "AP Matching Data" / "ap-results.json"
    whole = path.read_bytes()
    path.write_bytes(whole[: len(whole) // 2])
    run = load(root)
    assert (run.state, run.suggestions, run.run_at) == (good.state, good.suggestions, good.run_at)
    assert run.status == "kept"
    assert "results file is not complete" in run.warnings[0]
    assert "Tuesday, December 22, 07:00" in run.warnings[1]
    path.unlink()
    assert load(root).status == "kept" and "is missing" in load(root).warnings[0]
    path.write_bytes(whole)
    assert load(root).status == "ok"


def test_a_half_synced_workbook_keeps_its_marks(root):
    path = root / "AP Matching.xlsx"
    save_workbook(path, state={"run_date": "2026-12-22"}, marks=[(KEY, "Done", "")])
    assert KEY in load(root).marks
    path.write_bytes(path.read_bytes()[:300])
    run = load(root)
    assert KEY in run.marks and run.status == "kept" and "workbook" in run.warnings[0]


def test_unreadable_is_not_never_ran(root):
    (root / "AP Matching Data").mkdir()
    (root / "AP Matching Data" / "ap-results.json").write_bytes(b"{")
    run = load(root)
    assert run.status == "unreadable" and run.run_at is None and "not complete" in run.warnings[0]


def test_a_run_that_is_not_from_today_is_said(root):
    results_of(root, 21)
    run = load(root)
    assert run.source and "Monday, December 21, not today" in run.warnings[0]


def test_when_a_workbook_mark_can_have_been_typed(root):
    state = {"run_date": "2026-12-21", "gr_emailed": {"7|8|GRREQ|x": "2026-12-15"}}
    marks = [(KEY, "Done", ""), ("7|8|GRREQ|x", "Emailed", "")]
    save_workbook(root / "AP Matching.xlsx", state=state, marks=marks)
    at = datetime(2026, 12, 21, 16)
    os.utime(root / "AP Matching.xlsx", (at.timestamp(), at.timestamp()))
    run = load(root)
    new, kept = run.marks[KEY], run.marks["7|8|GRREQ|x"]
    assert new.mark.at == at.astimezone() and new.since == datetime(2026, 12, 21).astimezone()
    assert kept.carried and not new.carried
    assert kept.since == datetime(2026, 12, 15).astimezone()
    assert kept.mark.at == datetime(2026, 12, 21).astimezone()


def test_no_run_at_all(root):
    run = load(root)
    assert run.suggestions is None and run.run_at is None and len(run.warnings) == 1
    assert run.status == "none"


def test_setup(root):
    f = Folders(root)
    setup, notes = claude_run.load_setup(f, quiet)
    assert setup.cloud_groups == [] and "ap-setup.json was not found" in notes[0]
    f.data.mkdir()
    f.setup.write_text(json.dumps({"version": 1, "closed_wbs": ["X-1"], "later": 1}))
    setup, notes = claude_run.load_setup(f, quiet)
    assert setup.closed_wbs == ["X-1"] and notes == []
    f.setup.write_text(json.dumps({"closed_wbs": 5}))
    assert "could not be understood" in claude_run.load_setup(f, quiet)[1][0]
    f.setup.write_text("{half")
    assert "not complete" in claude_run.load_setup(f, quiet)[1][0]


def test_house_names_give_the_number():
    m = listing.HOUSE_NAME.match(HALDEN)
    assert (m["vendor"], m["inv"]) == ("Halden Fiber", "77120")


# -- headings ------------------------------------------------------------------------------------
def test_headings_with_stray_spaces():
    typed = ["PR/\nPO", " Invoice  # ", "Vendor\u00a0Name", "My  own", None, 5, "GR"]
    known = ["PR/PO", "Invoice #", "Vendor Name", "GR"]
    want = ["PR/PO", "Invoice #", "Vendor Name", "My own", "", "5", "GR"]
    assert headings(typed, known) == want


def test_an_export_with_stray_spaces_in_its_headings_is_counted(root, tmp_path):
    folder = root / "SAP Exports" / "12 22 2026"
    for path in files_in(folder).values():
        wb = openpyxl.load_workbook(path)
        for cell in wb.active[1]:
            cell.value = f" {cell.value}\u00a0".replace(" ", "  ")
        wb.save(path)
    counts = Counts(WriteArea(tmp_path / "L"), tmp_path / "L" / "c.json")
    assert counts.check(folder, files_in(folder), True) == []
