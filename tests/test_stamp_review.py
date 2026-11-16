"""Fixes after the independent review: a stamp that cannot be seen, an invoice that must not
change, and the ledger and message edge cases (everything made up)."""

from __future__ import annotations

import hashlib
import os
from datetime import date
from pathlib import Path

import pymupdf
import pytest

import apagent.stamp as stamp_mod
from apagent.filing import ExistingFile, list_existing
from apagent.io.files import LocalFileStore
from apagent.io.tracker import TrackerRow
from apagent.ledger import Ledger
from apagent.rules import load_companies, load_naming
from apagent.stamp import (
    StampError,
    StampInfo,
    apply_stamp,
    backup_path,
    is_signed,
    plan_stamps,
    read_stamp,
    seen_file,
    stamp_action_id,
    stamp_files,
    verify_stamp,
    wanted_paths,
)
from apagent.stamp_rules import default_stamp_rules
from stamp_pdfs import (
    DOC,
    PAY,
    acrobat_like_pdf,
    lazily_repaired_pdf,
    note_stamp_pdf,
    owner_pdf,
    perms_pdf,
    revised_pdf,
    text_pdf,
)

R = default_stamp_rules()
COMPANIES = load_companies()
NAMING = load_naming()
NAME = "Acme Ltd Inv. 1001 1-5-2026 $100.00"
FOLDER = (
    f"{COMPANIES.by_code('1391').folder}/{COMPANIES.folders.ap}/"
    f"{COMPANIES.folders.awaiting_payment}"
)
PDF = f"{FOLDER}/{NAME}.pdf"


def info(doc: str | None = DOC, pay: str | None = None) -> StampInfo:
    return StampInfo(readable=True, sap_doc=doc, sap_payment=pay)


def stamp(data: bytes, doc: str = DOC, pay: str | None = None) -> bytes:
    return apply_stamp(data, doc, pay, R)


def row(**kw) -> TrackerRow:
    base = dict(row=5, company="1391", file_name=NAME, sap_doc=DOC, status="Recorded")
    base.update(kw)
    return TrackerRow(**base)


def ef() -> ExistingFile:
    return ExistingFile(company="1391", folder="awaiting_payment", path=PDF, name=NAME + ".pdf")


def plan_for(data: bytes, rows=None):
    f = ef()
    seen = {f.path: seen_file(f.path, data)}
    return plan_stamps(rows or [row()], [f], seen, COMPANIES, NAMING, R)


def kinds(p) -> list[str]:
    return [i.kind for i in p.items]


def white_box(page) -> None:
    a = page.add_rect_annot(pymupdf.Rect(0, 0, 200, 60))
    a.set_colors(stroke=(1, 1, 1), fill=(1, 1, 1))
    a.update()


# --- 1. a stamp the reader could not see --------------------------------------------------


def nbsp_pdf() -> bytes:
    d = pymupdf.open()
    p = d.new_page(width=612, height=792)
    p.insert_text((100, 400), "Made-up invoice body", fontsize=12)
    p.insert_text((5.23639, 17.716), "SAP 5500000111", fontsize=12, fontname="helv")
    p.insert_text((5.23639, 29.716), "SAP ", fontsize=12, fontname="helv")
    return d.tobytes()


def test_a_stamp_with_no_break_spaces_is_read_and_gets_no_second_stamp() -> None:
    data = nbsp_pdf()
    assert read_stamp(data) == info("5500000111", None)
    with pytest.raises(StampError, match="never replaced"):
        stamp(data, DOC)
    assert read_stamp(stamp(data, "5500000111", PAY)) == info("5500000111", PAY)


@pytest.mark.skipif(not os.path.exists("C:/Windows/Fonts/arial.ttf"), reason="needs Arial")
def test_a_stamp_in_an_embedded_arial_is_read() -> None:
    # an embedded Arial gives the space as U+00A0 in the page text
    d = pymupdf.open()
    p = d.new_page(width=612, height=792)
    p.insert_text((100, 400), "Made-up invoice body", fontsize=12)
    p.insert_font(fontname="F0", fontfile="C:/Windows/Fonts/arial.ttf")
    p.insert_text((5.23639, 17.716), "SAP 5500000111", fontsize=12, fontname="F0")
    p.insert_text((5.23639, 29.716), "SAP ", fontsize=12, fontname="F0")
    data = d.tobytes()
    assert "\u00a0" in pymupdf.open(stream=data, filetype="pdf")[0].get_text()
    assert read_stamp(data) == info("5500000111", None)
    with pytest.raises(StampError, match="never replaced"):
        stamp(data, DOC)


@pytest.mark.parametrize("kind", ["note", "freetext", "stamp"])
def test_a_stamp_made_as_a_comment_is_an_item_and_no_job(kind: str) -> None:
    data = note_stamp_pdf(kind)
    assert seen_file("x", data).annotated_sap
    for tracker_doc in (DOC, "5500000999"):
        p = plan_for(data, [row(sap_doc=tracker_doc)])
        assert kinds(p) == ["stamp_in_comment"] and p.jobs == ()


def test_an_sap_number_elsewhere_on_page_one_is_an_item_and_no_job() -> None:
    d = pymupdf.open()
    d.new_page(width=612, height=792).insert_text(
        (100, 400), "Reference 5500000111 of the vendor", fontsize=12
    )
    data = d.tobytes()
    assert seen_file("x", data).stray_numbers == ("5500000111",)
    p = plan_for(data)
    assert kinds(p) == ["stamp_number_elsewhere"] and p.jobs == ()
    d = pymupdf.open()
    d.new_page(width=612, height=792).add_text_annot((300, 300), "paid 1500000555")
    assert seen_file("x", d.tobytes()).stray_numbers == ("1500000555",)


def test_the_programs_own_stamp_is_not_a_stray_number() -> None:
    data = stamp(text_pdf(), DOC, PAY)
    s = seen_file("x", data)
    assert s.stray_numbers == () and not s.annotated_sap
    paid = row(sap_payment=PAY, payment_date=date(2026, 2, 1), paid_by="AS", status="Paid")
    assert plan_for(data, [paid]).already == 1


# --- 2. a stamp nobody can see --------------------------------------------------------------


def test_a_white_annotation_does_not_hide_the_stamp() -> None:
    d = pymupdf.open()
    page = d.new_page(width=612, height=792)
    page.insert_text((100, 400), "Made-up invoice body", fontsize=12)
    white_box(page)
    before = d.tobytes()
    after = stamp(before)
    assert verify_stamp(before, after, info(DOC, None), R) == ()  # it moved off the box
    shown = pymupdf.open(stream=after, filetype="pdf")[0]
    assert min(shown.get_pixmap(clip=pymupdf.Rect(200, 0, 330, 40),
                                colorspace=pymupdf.csGRAY).samples) < 200


def test_a_payment_number_that_would_be_under_a_box_is_refused() -> None:
    d = pymupdf.open(stream=stamp(text_pdf()), filetype="pdf")
    white_box(d[0])
    with pytest.raises(StampError, match="hidden"):
        stamp(d.tobytes(), DOC, PAY)


def test_verify_catches_a_stamp_hidden_under_a_white_box(tmp_path: Path) -> None:
    before = text_pdf()
    stamped = stamp(before)
    path = tmp_path / "hidden.pdf"
    path.write_bytes(stamped)
    d = pymupdf.open(str(path))
    white_box(d[0])
    d.saveIncr()
    d.close()
    problems = verify_stamp(before, path.read_bytes(), info(DOC, None), R)
    assert any("cannot be seen" in p or "annotations" in p for p in problems)


def test_verify_wants_ink_where_the_stamp_is() -> None:
    before = text_pdf()
    d = pymupdf.open(stream=before, filetype="pdf")
    # white text: the characters are there, nothing can be seen
    d[0].insert_text((5.23639, 17.716), f"SAP {DOC}", fontsize=12, color=(1, 1, 1))
    d[0].insert_text((5.23639, 29.716), "SAP ", fontsize=12, color=(1, 1, 1))
    problems = verify_stamp(before, before + d.tobytes()[len(before) :], info(DOC, None), R)
    assert problems  # (at least: the original bytes are not kept; and the stamp is invisible)
    after = d.tobytes()
    assert any("cannot be seen" in p or "looks the same" in p
               for p in verify_stamp(before, after, info(DOC, None), R))


# --- 3. the invoice itself is not rewritten -------------------------------------------------


def test_the_stamped_pdf_is_the_original_bytes_plus_an_added_revision() -> None:
    before = text_pdf(pages=3)
    after = stamp(before)
    assert after.startswith(before) and len(after) > len(before)
    assert after.count(b"%%EOF") == before.count(b"%%EOF") + 1
    assert len(after) - len(before) < 4000  # no font is embedded
    assert stamp(after, DOC, PAY).startswith(after)


def test_verify_rejects_a_file_that_does_not_start_with_the_original_bytes() -> None:
    before = text_pdf()
    rewritten = pymupdf.open(stream=stamp(before), filetype="pdf").tobytes(garbage=3)
    assert any("original bytes" in p for p in verify_stamp(before, rewritten, info(), R))


def test_an_owner_password_only_pdf_is_stamped_and_keeps_its_protection() -> None:
    before = owner_pdf()
    assert read_stamp(before) == info(None, None)  # anyone can read it
    after = stamp(before)
    assert after.startswith(before)
    assert b"/Encrypt" in after[len(before) :]  # the added revision carries the encryption
    a = pymupdf.open(stream=before, filetype="pdf")
    b = pymupdf.open(stream=after, filetype="pdf")
    assert b.permissions == a.permissions and not b.needs_pass
    assert read_stamp(after) == info(DOC, None)
    assert verify_stamp(before, after, info(DOC, None), R) == ()
    assert read_stamp(stamp(after, DOC, PAY)) == info(DOC, PAY)


def test_a_revision_that_would_lose_the_protection_is_refused(monkeypatch) -> None:
    # if the added revision ever came without its /Encrypt entry, nothing is stamped
    monkeypatch.setattr(stamp_mod, "_protection_changed", lambda *a: True)
    with pytest.raises(StampError, match="protection"):
        stamp(owner_pdf())


def test_verify_catches_a_lost_protection() -> None:
    before = owner_pdf()
    plain = pymupdf.open(stream=before, filetype="pdf").tobytes(encryption=pymupdf.PDF_ENCRYPT_NONE)
    assert any("protection" in p for p in verify_stamp(before, plain, info(None, None), R))


def test_an_already_revised_pdf_keeps_every_revision(tmp_path: Path) -> None:
    before = revised_pdf(tmp_path)
    assert before.count(b"%%EOF") == 2
    after = stamp(before)
    assert after.startswith(before) and after.count(b"%%EOF") == 3
    assert verify_stamp(before, after, info(DOC, None), R) == ()


def test_a_skill_stamped_pdf_gets_its_payment_as_an_added_revision() -> None:
    before = acrobat_like_pdf()
    after = stamp(before, DOC, PAY)
    assert after.startswith(before) and read_stamp(after) == info(DOC, PAY)


def test_a_pdf_that_mupdf_repairs_only_when_the_page_is_read_is_not_stamped() -> None:
    bad = lazily_repaired_pdf()
    assert read_stamp(bad) == StampInfo(readable=False)
    with pytest.raises(StampError):
        stamp(bad)
    assert kinds(plan_for(bad)) == ["stamp_unreadable"]


def test_a_certified_pdf_counts_as_signed() -> None:
    assert is_signed(perms_pdf())
    assert kinds(plan_for(perms_pdf())) == ["stamp_signed"]


def test_the_work_folder_is_used_and_nothing_is_deleted(tmp_path: Path) -> None:
    work = tmp_path / "work"
    out = apply_stamp(text_pdf(), DOC, None, R, work_dir=work)
    assert read_stamp(out) == info(DOC, None)
    assert len(list(work.iterdir())) == 1  # the scratch copy is left for a person to clear


# --- the files ---------------------------------------------------------------------------


CANARY = b"made-up bytes that must never change"


class Killed(BaseException):
    pass


@pytest.fixture
def env(tmp_path: Path):
    root, agent = tmp_path / "sandbox", tmp_path / "agent"
    (root / FOLDER).mkdir(parents=True)
    agent.mkdir()
    original = text_pdf(pages=2)
    (root / PDF).write_bytes(original)
    return root, agent, original


def make_plan(root: Path, rows) -> object:
    store = LocalFileStore(root, make_folders=False)
    existing = list_existing(store, COMPANIES)
    seen = {
        p: seen_file(p, (root / p).read_bytes())
        for p in wanted_paths(rows, existing.files, COMPANIES, NAMING)
    }
    return plan_stamps(rows, existing.files, seen, COMPANIES, NAMING, R)


def run(root: Path, agent: Path, plan, write: bool = True):
    store = LocalFileStore(agent)
    return stamp_files(plan, root, store, Ledger(store), R, write=write)


def kill_after_replace(monkeypatch) -> None:
    real = stamp_mod.replace_pdf

    def after(*a, **k):
        real(*a, **k)
        raise Killed

    monkeypatch.setattr(stamp_mod, "replace_pdf", after)


def killed_run(root, agent, plan, monkeypatch, before_replace: bool = True) -> None:
    def boom(*a, **k):
        raise Killed

    with monkeypatch.context() as m:
        m.setattr(stamp_mod, "replace_pdf", boom)
        with pytest.raises(Killed):
            run(root, agent, plan)


# 4a. the path in the action id is exact


def test_the_action_id_follows_the_exact_path(env) -> None:
    root, agent, _ = env
    job = make_plan(root, [row()]).jobs[0]
    other = job.model_copy(update={"path": job.path.replace("Awaiting", "awaiting")})
    assert stamp_action_id(job) != stamp_action_id(other)


def test_a_path_that_differs_only_in_case_does_not_stop_the_run(env, monkeypatch) -> None:
    root, agent, original = env
    plan = make_plan(root, [row()])
    killed_run(root, agent, plan, monkeypatch)  # intent is in the ledger, the PDF is untouched
    job = plan.jobs[0]
    recased = job.model_copy(update={"path": job.path.replace("Awaiting", "awaiting")})
    report = run(root, agent, type(plan)(jobs=(recased,)))
    assert report.stopped is None
    assert read_stamp((root / PDF).read_bytes()) == info(DOC, None)


def test_a_ledger_conflict_on_one_action_is_an_item_not_a_stop(env, monkeypatch) -> None:
    root, agent, _ = env
    plan = make_plan(root, [row()])

    def conflict(self, *a, **k):
        from apagent.ledger import LedgerConflictError

        raise LedgerConflictError("same id, other action")

    monkeypatch.setattr(Ledger, "run", conflict)
    report = run(root, agent, plan)
    monkeypatch.undo()
    assert report.stopped is None
    assert [i.kind for i in report.items] == ["stamp_blocked"]
    assert (root / PDF).read_bytes() == env[2]


# 4b. a stopped run's entry that became obsolete is closed once


def test_an_obsolete_ledger_entry_is_closed_as_superseded(env, monkeypatch) -> None:
    root, agent, original = env
    killed_run(root, agent, make_plan(root, [row(sap_doc="5500000111")]), monkeypatch)
    # the tracker's number was corrected; the next run stamps with the right one
    report = run(root, agent, make_plan(root, [row()]))
    assert [r.outcome for r in report.results] == ["stamped"]
    # the run after that sees the PDF carries the right stamp and closes the old entry
    report = run(root, agent, make_plan(root, [row()]))
    assert report.items == ()
    ledger = Ledger(LocalFileStore(agent))
    assert ledger.unfinished() == []
    note = [a for a in ledger.actions("stamp_superseded")]
    assert len(note) == 1 and note[0].phase == "done" and "note" in (note[0].result or {})
    # and it stays quiet
    assert run(root, agent, make_plan(root, [row()])).items == ()


def test_another_copy_with_the_same_stamp_is_reported_not_closed_quietly(env, monkeypatch) -> None:
    root, agent, original = env
    killed_run(root, agent, make_plan(root, [row()]), monkeypatch)
    (root / PDF).write_bytes(stamp(text_pdf(pages=4)))  # somebody stamped another copy
    report = run(root, agent, make_plan(root, [row()]))
    # it reads as expected but is not the original plus the stamp: a person looks
    assert [i.kind for i in report.items] == ["stamp_blocked"]


# 4c. a half-written backup does not block the PDF forever


def test_a_half_written_backup_is_skipped_for_the_next_free_name(env) -> None:
    root, agent, original = env
    plan = make_plan(root, [row()])
    sha = plan.jobs[0].sha256
    (agent / "stamp_backups").mkdir()
    (agent / backup_path(sha)).write_bytes(original[:100])  # cut off by a kill
    (agent / backup_path(sha, 1)).write_bytes(original[:50])
    report = run(root, agent, plan)
    assert report.items == ()
    assert (agent / backup_path(sha, 2)).read_bytes() == original
    assert (agent / backup_path(sha)).read_bytes() == original[:100]  # never touched


def test_the_ledger_check_uses_the_good_backup_under_a_later_name(env, monkeypatch) -> None:
    root, agent, original = env
    plan = make_plan(root, [row()])
    sha = plan.jobs[0].sha256
    (agent / "stamp_backups").mkdir()
    (agent / backup_path(sha)).write_bytes(b"cut off")
    kill_after_replace(monkeypatch)
    with pytest.raises(Killed):
        run(root, agent, plan)
    monkeypatch.undo()
    report = run(root, agent, make_plan(root, [row()]))
    assert report.items == ()
    assert Ledger(LocalFileStore(agent)).unfinished() == []


# 5. messages tell the truth about the file


def test_a_stop_before_the_replace_says_nothing_was_changed(env, monkeypatch) -> None:
    root, agent, original = env
    plan = make_plan(root, [row()])
    monkeypatch.setattr(stamp_mod, "apply_stamp", lambda *a, **k: text_pdf())
    item = run(root, agent, plan).items[0]
    assert "Nothing was changed on this PDF" in item.text


def test_a_stop_after_the_replace_says_it_was_replaced(env, monkeypatch) -> None:
    root, agent, original = env
    plan = make_plan(root, [row()])
    real = stamp_mod.replace_pdf

    def wrong(r, rel, sha, new, ag, **kw):
        return real(r, rel, sha, apply_stamp(original, "5500000999", None, R), ag, **kw)

    monkeypatch.setattr(stamp_mod, "replace_pdf", wrong)
    item = run(root, agent, plan).items[0]
    assert "Nothing was changed" not in item.text
    assert "was replaced" in item.text and "stamp_backups" in item.text


def test_a_failed_read_back_after_the_replace_says_it_was_replaced(env, monkeypatch) -> None:
    root, agent, original = env
    plan = make_plan(root, [row()])
    real = stamp_mod.read_pdf_file

    def flaky(*a, **k):
        data = real(*a, **k)
        if data != original:  # the read back after the replace
            raise OSError(362, "cloud file provider not running")
        return data

    monkeypatch.setattr(stamp_mod, "read_pdf_file", flaky)
    item = run(root, agent, plan).items[0]
    assert "Nothing was changed" not in item.text and "was replaced" in item.text


# 6. an odd OS error is an item, never a traceback


def test_an_os_error_while_reading_a_pdf_is_an_item(env, monkeypatch) -> None:
    root, agent, original = env
    plan = make_plan(root, [row()])

    def cloud(*a, **k):
        raise OSError(362, "the cloud file provider is not running")

    monkeypatch.setattr(stamp_mod, "read_pdf_file", cloud)
    report = run(root, agent, plan)
    assert [i.kind for i in report.items] == ["stamp_busy"]
    assert (root / PDF).read_bytes() == original


def test_an_os_error_in_the_ledger_check_reads_as_unclear(env, monkeypatch) -> None:
    root, agent, _ = env

    def cloud(*a, **k):
        raise OSError(362, "the cloud file provider is not running")

    monkeypatch.setattr(stamp_mod, "read_pdf_file", cloud)
    store = LocalFileStore(agent)
    state = stamp_mod._state(root, store, PDF, "0" * 64, info(), R)
    assert state == "unclear"


# 7. scratch files are counted, never deleted


def test_scratch_files_are_counted_in_the_report(env) -> None:
    root, agent, _ = env
    report = run(root, agent, make_plan(root, [row()]))
    assert report.tmp_files == 1
    assert len(os.listdir(agent / "stamp_tmp")) == 1
    other = hashlib.sha256(b"x").hexdigest()
    assert other  # (the folder is only ever read by the program after that)


def test_a_trial_run_leaves_no_scratch_file_in_the_state_folder(env) -> None:
    root, agent, _ = env
    report = run(root, agent, make_plan(root, [row()]), write=False)
    assert report.tmp_files == 0 and not (agent / "stamp_tmp").exists()


# --- second review: A to D ------------------------------------------------------------------


def two_page_pdf() -> bytes:
    d = pymupdf.open()
    d.new_page(width=612, height=792).insert_text((100, 400), "Made-up body", fontsize=12)
    d.new_page(width=612, height=792).insert_text((100, 400), "page two total 1,234.00",
                                                  fontsize=12)
    return d.tobytes()


@pytest.mark.parametrize("with_settled", [False, True])
def test_a_stamped_file_changed_beyond_the_stamp_is_not_closed_as_superseded(
    tmp_path: Path, monkeypatch, with_settled: bool
) -> None:
    root, agent = tmp_path / "sandbox", tmp_path / "agent"
    (root / FOLDER).mkdir(parents=True)
    agent.mkdir()
    (root / PDF).write_bytes(two_page_pdf())
    plan = make_plan(root, [row()])
    kill_after_replace(monkeypatch)
    with pytest.raises(Killed):
        run(root, agent, plan)
    monkeypatch.undo()
    # the stamped file is then changed on page 2 (a sync conflict, another program)
    d = pymupdf.open(str(root / PDF))
    d[1].draw_rect(pymupdf.Rect(95, 385, 330, 405), color=(1, 1, 1), fill=(1, 1, 1))
    d[1].insert_text((100, 400), "page two total 9,999.00", fontsize=12)
    d.saveIncr()
    d.close()
    changed = (root / PDF).read_bytes()
    from apagent.stamp import SettledFile, StampPlan

    settled = (SettledFile(path=PDF, sap_doc=DOC),) if with_settled else ()
    report = run(root, agent, StampPlan(settled=settled, already=1 if with_settled else 0))
    assert [i.kind for i in report.items] == ["stamp_blocked"]
    assert Ledger(LocalFileStore(agent)).unfinished() != []  # still open, not closed quietly
    assert (root / PDF).read_bytes() == changed


def hybrid_pdf() -> bytes:
    """Classic xref table plus /XRefStm, with page 1's /Resources inside an object stream."""
    content = b"BT /F1 12 Tf 100 400 Td (Made-up hybrid invoice body) Tj ET"
    hdr = b"5 0 "
    objstm = hdr + b"<</Font<</F1 6 0 R>>>>"
    out = bytearray(b"%PDF-1.5\n%\xe2\xe3\xcf\xd3\n")
    off: dict[int, int] = {}

    def obj(n: int, body: bytes) -> None:
        off[n] = len(out)
        out.extend(f"{n} 0 obj\n".encode() + body + b"\nendobj\n")

    obj(1, b"<</Type/Catalog/Pages 2 0 R>>")
    obj(2, b"<</Type/Pages/Kids[3 0 R]/Count 1>>")
    obj(3, b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources 5 0 R/Contents 4 0 R>>")
    obj(4, f"<</Length {len(content)}>>\nstream\n".encode() + content + b"\nendstream")
    obj(6, b"<</Type/Font/Subtype/Type1/BaseFont/Times-Roman/Encoding/WinAnsiEncoding>>")
    obj(7, f"<</Type/ObjStm/N 1/First {len(hdr)}/Length {len(objstm)}>>\nstream\n".encode()
        + objstm + b"\nendstream")
    rows = bytearray()
    for n in range(9):
        if n == 5:
            rows += bytes([2]) + (7).to_bytes(2, "big") + (0).to_bytes(2, "big")
        elif n == 8:
            rows += bytes([1]) + (0).to_bytes(2, "big") + (0).to_bytes(2, "big")
        else:
            rows += bytes([0]) + (0).to_bytes(2, "big") + (0).to_bytes(2, "big")
    off8 = len(out)
    rows[8 * 5 + 1 : 8 * 5 + 3] = off8.to_bytes(2, "big")
    obj(8, f"<</Type/XRef/Size 9/W[1 2 2]/Index[0 9]/Length {len(rows)}>>\nstream\n".encode()
        + bytes(rows) + b"\nendstream")
    xref_at = len(out)
    lines = [b"xref\n0 9\n", b"0000000000 65535 f \n"]
    for n in range(1, 9):
        lines.append(f"{off[n]:010d} 00000 n \n".encode() if n in off and n != 5
                     else b"0000000000 65535 f \n")
    out.extend(b"".join(lines))
    out.extend(f"trailer\n<</Size 9/Root 1 0 R/XRefStm {off[8]}>>\nstartxref\n{xref_at}\n"
               "%%EOF\n".encode())
    return bytes(out)


def test_a_hybrid_reference_pdf_is_not_stamped() -> None:
    data = hybrid_pdf()
    assert b"/XRefStm" in data
    with pytest.raises(StampError, match="hybrid"):
        stamp(data)


def helv_pdf(damage: str) -> bytes:
    d = pymupdf.open()
    p = d.new_page()
    p.insert_text((100, 400), "Made-up invoice body", fontsize=12)  # uses /helv
    fx = [f[0] for f in p.get_fonts() if f[4] == "helv"][0]
    if damage == "differences":
        cmap = (b"/CIDInit /ProcSet findresource begin 12 dict begin begincmap "
                b"/CMapName /X def 1 begincodespacerange <00> <FF> endcodespacerange "
                b"1 beginbfrange <20> <7E> <0020> endbfrange endcmap CMapName currentdict "
                b"/CMap defineresource pop end end")
        tu = d.get_new_xref()
        d.update_object(tu, "<<>>")
        d.update_stream(tu, cmap)
        d.xref_set_key(fx, "Encoding", "<</Type/Encoding/BaseEncoding/WinAnsiEncoding"
                       "/Differences[55/space/space]>>")
        d.xref_set_key(fx, "ToUnicode", f"{tu} 0 R")
    elif damage == "times":
        d.xref_set_key(fx, "BaseFont", "/Times-Roman")
    return d.tobytes()


@pytest.mark.parametrize("damage", ["differences", "times"])
def test_a_vendor_font_called_helv_is_not_reused_for_the_stamp(damage: str) -> None:
    with pytest.raises(StampError, match="font called helv"):
        stamp(helv_pdf(damage))


def test_the_plain_helvetica_of_an_earlier_stamp_is_reused() -> None:
    once = stamp(text_pdf())  # text_pdf's own text is in plain helv too
    assert read_stamp(stamp(once, DOC, PAY)) == info(DOC, PAY)
    assert read_stamp(stamp(helv_pdf("none"))) == info(DOC, None)


def test_a_scratch_folder_that_leads_outside_is_refused(tmp_path: Path) -> None:
    import subprocess

    root, agent, outside = tmp_path / "sandbox", tmp_path / "agent", tmp_path / "outside"
    (root / FOLDER).mkdir(parents=True)
    agent.mkdir()
    outside.mkdir()
    original = text_pdf()
    (root / PDF).write_bytes(original)
    made = subprocess.run(["cmd", "/c", "mklink", "/J", str(agent / "stamp_tmp"), str(outside)],
                          capture_output=True)
    if made.returncode != 0:
        pytest.skip("this machine does not allow junctions")
    plan = make_plan(root, [row()])
    report = run(root, agent, plan)
    assert [i.kind for i in report.items] == ["stamp_blocked"]
    assert list(outside.iterdir()) == []  # nothing was written through the junction
    assert (root / PDF).read_bytes() == original
    from apagent.io.files import OutsideRootError
    from apagent.io.stamp_files import replace_pdf

    with pytest.raises(OutsideRootError):
        replace_pdf(root, PDF, hashlib.sha256((root / PDF).read_bytes()).hexdigest(),
                    text_pdf(pages=2), agent)
    assert list(outside.iterdir()) == []

