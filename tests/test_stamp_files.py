"""Carrying out stamps on files: safe overwrite, backups, kills at every step (made-up
PDFs in a temporary folder; nothing real is read or written)."""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import pytest

import apagent.io.stamp_files as sf
import apagent.stamp as stamp_mod
from apagent.filing import list_existing
from apagent.io.files import FileBusyError, LocalFileStore, OutsideRootError
from apagent.io.stamp_files import (
    ChangedError,
    DifferentDriveError,
    NotAPdfError,
    read_pdf_file,
    replace_pdf,
)
from apagent.io.tracker import TrackerRow
from apagent.ledger import Ledger
from apagent.rules import load_companies, load_naming
from apagent.stamp import (
    StampInfo,
    StampJob,
    StampPlan,
    apply_stamp,
    backup_path,
    plan_stamps,
    read_stamp,
    seen_file,
    stamp_files,
    verify_stamp,
    wanted_paths,
)
from apagent.stamp_rules import default_stamp_rules
from stamp_pdfs import DOC, PAY, text_pdf

R = default_stamp_rules()
COMPANIES = load_companies()
NAMING = load_naming()
NAME = "Acme Ltd Inv. 1001 1-5-2026 $100.00"
FOLDER = (
    f"{COMPANIES.by_code('1391').folder}/{COMPANIES.folders.ap}/"
    f"{COMPANIES.folders.awaiting_payment}"
)
PDF = f"{FOLDER}/{NAME}.pdf"


CANARY = b"made-up bytes that must never change"


class Killed(BaseException):
    """Stands for a run that dies at that very point (not an Exception: nothing catches it)."""


@dataclass
class Env:
    root: Path
    agent: Path
    outside: Path
    original: bytes

    @property
    def pdf(self) -> Path:
        return self.root / PDF

    def stores(self) -> tuple[LocalFileStore, Ledger]:
        store = LocalFileStore(self.agent)
        return store, Ledger(store)


@pytest.fixture
def env(tmp_path: Path) -> Env:
    root, agent, outside = tmp_path / "sandbox", tmp_path / "agent", tmp_path / "outside"
    (root / FOLDER).mkdir(parents=True)
    agent.mkdir()
    outside.mkdir()
    (outside / "canary.pdf").write_bytes(CANARY)
    original = text_pdf(pages=2)
    (root / PDF).write_bytes(original)
    return Env(root, agent, outside, original)


def tracker_row(paid: bool = False) -> TrackerRow:
    kw: dict = {}
    if paid:
        kw = dict(sap_payment=PAY, payment_date=date(2026, 2, 1), paid_by="AS")
    return TrackerRow(row=5, company="1391", file_name=NAME, sap_doc=DOC,
                      status="Paid" if paid else "Recorded", **kw)


def make_plan(env: Env, paid: bool = False) -> StampPlan:
    store = LocalFileStore(env.root, make_folders=False)
    existing = list_existing(store, COMPANIES)
    rows = [tracker_row(paid)]
    seen = {
        p: seen_file(p, (env.root / p).read_bytes())
        for p in wanted_paths(rows, existing.files, COMPANIES, NAMING)
    }
    return plan_stamps(rows, existing.files, seen, COMPANIES, NAMING, R)


def run(env: Env, plan: StampPlan, write: bool = True):
    store, ledger = env.stores()
    return stamp_files(plan, env.root, store, ledger, R, write=write)


def snapshot(base: Path) -> dict[str, tuple[str, int]]:
    out = {}
    for here, _, files in os.walk(base):
        for name in files:
            p = Path(here, name)
            out[p.relative_to(base).as_posix()] = (
                hashlib.sha256(p.read_bytes()).hexdigest(),
                p.stat().st_mtime_ns,
            )
    return out


def doc_lines(data: bytes) -> int:
    import pymupdf

    d = pymupdf.open(stream=data, filetype="pdf")
    return sum(1 for ln in d[0].get_text().splitlines() if ln.strip() == f"SAP {DOC}")


def expected(paid: bool = False) -> StampInfo:
    return StampInfo(readable=True, sap_doc=DOC, sap_payment=PAY if paid else None)


# --- the happy path and the trial run -------------------------------------------------


def test_a_job_stamps_the_pdf_keeps_the_original_and_logs_it(env: Env) -> None:
    plan = make_plan(env)
    assert len(plan.jobs) == 1
    before = snapshot(env.root.parent)
    report = run(env, plan)
    assert [r.outcome for r in report.results] == ["stamped"] and report.items == ()

    stamped = env.pdf.read_bytes()
    assert read_stamp(stamped) == expected()
    assert verify_stamp(env.original, stamped, expected(), R) == ()
    kept = env.agent / backup_path(hashlib.sha256(env.original).hexdigest())
    assert kept.read_bytes() == env.original  # the untouched original, byte for byte

    after = snapshot(env.root.parent)
    changed = {p for p in before if before[p] != after.get(p)}
    created = set(after) - set(before)
    assert changed == {f"sandbox/{PDF}"}
    scratch = {p for p in created if p.startswith("agent/stamp_tmp/")}
    assert created - scratch == {kept.relative_to(env.root.parent).as_posix(),
                                 "agent/ledger.jsonl"}
    assert len(scratch) == 1 and report.tmp_files == 1  # the scratch copy: never deleted
    assert stamped.startswith(env.original)  # an added revision: the original bytes stay
    ledger = Ledger(LocalFileStore(env.agent))
    assert [a.phase for a in ledger.actions("stamp_pdf")] == ["done"]


def test_a_payment_job_stamps_both_lines_in_one_go(env: Env) -> None:
    run(env, make_plan(env, paid=True))
    assert read_stamp(env.pdf.read_bytes()) == expected(paid=True)


def test_the_second_stamp_is_added_to_the_first(env: Env) -> None:
    run(env, make_plan(env))
    first = env.pdf.read_bytes()
    plan = make_plan(env, paid=True)
    assert [j.kind for j in plan.jobs] == ["payment"]
    report = run(env, plan)
    assert [r.outcome for r in report.results] == ["stamped"]
    final = env.pdf.read_bytes()
    assert read_stamp(final) == expected(paid=True)
    assert verify_stamp(first, final, expected(paid=True), R) == ()
    assert doc_lines(final) == 1


def test_a_trial_run_changes_no_byte_anywhere(env: Env) -> None:
    plan = make_plan(env)
    before = snapshot(env.root.parent)
    report = run(env, plan, write=False)
    assert [r.outcome for r in report.results] == ["would_stamp"]
    assert snapshot(env.root.parent) == before  # same bytes, same times, no new file


def test_a_trial_run_reports_what_would_fail(env: Env, monkeypatch) -> None:
    monkeypatch.setattr(stamp_mod, "apply_stamp", lambda *a, **k: text_pdf())
    before = snapshot(env.root.parent)
    report = run(env, make_plan(env), write=False)
    assert [r.outcome for r in report.results] == ["not_stamped"]
    assert [i.kind for i in report.items] == ["stamp_failed"]
    assert snapshot(env.root.parent) == before


# --- a file that is not as the plan saw it -------------------------------------------------


def test_a_file_that_changed_since_the_plan_is_not_touched(env: Env) -> None:
    plan = make_plan(env)
    other = text_pdf(pages=3)
    env.pdf.write_bytes(other)
    before = snapshot(env.root.parent)
    report = run(env, plan)
    assert [i.kind for i in report.items] == ["stamp_changed"]
    assert env.pdf.read_bytes() == other
    assert snapshot(env.root.parent) == before  # no backup, no ledger line either


def test_a_file_that_changes_during_the_run_is_not_overwritten(env: Env, monkeypatch) -> None:
    plan = make_plan(env)
    other = text_pdf(pages=4)
    real = stamp_mod.replace_pdf

    def change_then_replace(*a, **k):
        env.pdf.write_bytes(other)  # somebody saves the file just before it is replaced
        return real(*a, **k)

    monkeypatch.setattr(stamp_mod, "replace_pdf", change_then_replace)
    report = run(env, plan)
    monkeypatch.undo()
    assert [i.kind for i in report.items] == ["stamp_changed"]
    assert env.pdf.read_bytes() == other


def test_stamping_twice_changes_nothing_the_second_time(env: Env) -> None:
    plan = make_plan(env)
    run(env, plan)
    once = env.pdf.read_bytes()
    assert make_plan(env).jobs == ()  # a new plan sees the stamp
    report = run(env, plan)  # the old plan again: the PDF is not the one it saw
    assert [i.kind for i in report.items] == ["stamp_changed"]
    assert env.pdf.read_bytes() == once


def test_a_backup_that_is_already_there_with_other_bytes_stops_the_job(env: Env) -> None:
    plan = make_plan(env)
    kept = env.agent / backup_path(plan.jobs[0].sha256)
    kept.parent.mkdir(parents=True)
    kept.write_bytes(b"something else")
    report = run(env, plan)
    assert report.items == ()  # the next free name is used; the bad copy is left alone
    assert kept.read_bytes() == b"something else"
    second = env.agent / backup_path(plan.jobs[0].sha256, 1)
    assert second.read_bytes() == env.original
    assert read_stamp(env.pdf.read_bytes()) == expected()


def test_a_backup_that_is_already_there_with_the_same_bytes_is_fine(env: Env) -> None:
    plan = make_plan(env)
    kept = env.agent / backup_path(plan.jobs[0].sha256)
    kept.parent.mkdir(parents=True)
    kept.write_bytes(env.original)
    assert [r.outcome for r in run(env, plan).results] == ["stamped"]


def test_a_stamp_that_fails_its_check_is_never_written(env: Env, monkeypatch) -> None:
    monkeypatch.setattr(stamp_mod, "apply_stamp", lambda data, *a, **k: text_pdf(pages=1))
    report = run(env, make_plan(env))
    assert [i.kind for i in report.items] == ["stamp_failed"]
    assert env.pdf.read_bytes() == env.original
    assert not (env.agent / "ledger.jsonl").exists()


def test_a_pdf_with_no_clear_place_becomes_an_item(env: Env) -> None:
    from stamp_pdfs import black_pdf

    env.pdf.write_bytes(black_pdf())
    report = run(env, make_plan(env))
    assert [i.kind for i in report.items] == ["stamp_failed"]
    assert "no clear place" in report.items[0].text


def test_a_locked_file_is_reported_busy_and_left_alone(env: Env, monkeypatch) -> None:
    def locked(src, dst):
        raise PermissionError("locked")

    monkeypatch.setattr(sf.os, "replace", locked)
    monkeypatch.setattr(sf.time, "sleep", lambda s: None)
    plan = make_plan(env)
    report = run(env, plan)
    monkeypatch.undo()
    assert [i.kind for i in report.items] == ["stamp_busy"]
    assert env.pdf.read_bytes() == env.original
    # the next run, with the lock gone, finishes it
    assert [r.outcome for r in run(env, make_plan(env)).results] == ["stamped"]


def test_a_job_pointing_outside_the_root_touches_nothing(env: Env) -> None:
    canary = env.outside / "canary.pdf"
    before = snapshot(env.root.parent)
    job = StampJob(kind="invoice", path="../outside/canary.pdf", company="1391", tracker_row=5,
                   subject="x", sha256=hashlib.sha256(canary.read_bytes()).hexdigest(),
                   sap_doc=DOC)
    report = run(env, StampPlan(jobs=(job,)))
    assert [i.kind for i in report.items] == ["stamp_changed"]
    assert snapshot(env.root.parent) == before


def test_the_ledger_says_done_but_the_file_is_as_before(env: Env) -> None:
    plan = make_plan(env)
    run(env, plan)
    env.pdf.write_bytes(env.original)  # e.g. a sync put the old version back
    before = snapshot(env.root.parent)
    report = run(env, make_plan(env))
    assert [i.kind for i in report.items] == ["stamp_blocked"]
    assert env.pdf.read_bytes() == env.original
    after = snapshot(env.root.parent)
    assert {p for p in after if after[p] != before.get(p)} == set()


def test_a_replaced_file_that_reads_back_wrong_is_never_stamped_again(
    env: Env, monkeypatch
) -> None:
    real = stamp_mod.replace_pdf

    def wrong(root, rel, sha, new, agent, **kw):
        other = apply_stamp(env.original, "5500000999", None, R)  # not what was checked
        return real(root, rel, sha, other, agent, **kw)

    monkeypatch.setattr(stamp_mod, "replace_pdf", wrong)
    report = run(env, make_plan(env))
    monkeypatch.undo()
    assert [i.kind for i in report.items] == ["stamp_blocked"]
    assert "stamp_backups" in report.items[0].text
    damaged = env.pdf.read_bytes()
    assert read_stamp(damaged).sap_doc == "5500000999"
    # a rerun neither stamps again nor changes it; it is reported for a person
    again = run(env, make_plan(env))
    assert env.pdf.read_bytes() == damaged
    assert again.results == () and any(i.kind == "stamp_other_number" for i in make_plan(env).items)
    assert any(i.kind == "stamp_blocked" for i in again.items)


# --- killed at every step, then run again -------------------------------------------------


def kill_points():
    pts = ["after_backup", "before_replace", "after_tmp_written", "after_replace"]
    pts += [f"ledger_{when}_{n}" for n in (1, 2) for when in ("before", "after")]
    return pts


@pytest.mark.parametrize("where", kill_points())
@pytest.mark.parametrize("paid", [False, True])
def test_a_run_killed_anywhere_is_finished_by_the_next_run(
    env: Env, monkeypatch, where: str, paid: bool
) -> None:
    plan = make_plan(env, paid=paid)
    want = expected(paid)
    real_replace = stamp_mod.replace_pdf
    real_write_new = LocalFileStore.write_new
    real_append = LocalFileStore.append_text
    count = {"n": 0}

    with monkeypatch.context() as m:
        if where == "after_backup":
            def write_new(self, path, data):
                real_write_new(self, path, data)
                if path.startswith("stamp_backups/"):
                    raise Killed

            m.setattr(LocalFileStore, "write_new", write_new)
        elif where == "before_replace":
            def boom(*a, **k):
                raise Killed

            m.setattr(stamp_mod, "replace_pdf", boom)
        elif where == "after_tmp_written":
            def boom2(src, dst):
                raise Killed

            m.setattr(sf.os, "replace", boom2)
        elif where == "after_replace":
            def after(*a, **k):
                real_replace(*a, **k)
                raise Killed

            m.setattr(stamp_mod, "replace_pdf", after)
        else:
            _, when, n = where.split("_")

            def append(self, path, text):
                if path.endswith("ledger.jsonl"):
                    count["n"] += 1
                    if count["n"] == int(n) and when == "before":
                        raise Killed
                    real_append(self, path, text)
                    if count["n"] == int(n) and when == "after":
                        raise Killed
                else:
                    real_append(self, path, text)

            m.setattr(LocalFileStore, "append_text", append)
        with pytest.raises(Killed):
            run(env, plan)

    # the next run: a fresh ledger read from disk, a fresh plan from what is on disk
    report = run(env, make_plan(env, paid=paid))
    final = env.pdf.read_bytes()
    assert read_stamp(final) == want, (where, report)
    assert verify_stamp(env.original, final, want, R) == ()  # undamaged, nothing else changed
    assert doc_lines(final) == 1  # exactly one stamp
    assert not report.items
    ledger = Ledger(LocalFileStore(env.agent))
    assert [a.phase for a in ledger.actions("stamp_pdf")] == ["done"]
    # and a third run has nothing to do
    assert make_plan(env, paid=paid).jobs == ()
    assert env.pdf.read_bytes() == final
    # nothing outside the two folders was ever written
    assert (env.outside / "canary.pdf").read_bytes() == CANARY
    assert sorted(p.name for p in env.outside.iterdir()) == ["canary.pdf"]


def test_a_stopped_run_that_left_a_strange_file_is_reported_not_repaired(
    env: Env, monkeypatch
) -> None:
    real_replace = stamp_mod.replace_pdf

    def after(*a, **k):
        real_replace(*a, **k)
        raise Killed

    monkeypatch.setattr(stamp_mod, "replace_pdf", after)
    with pytest.raises(Killed):
        run(env, make_plan(env))
    monkeypatch.undo()
    # then someone saved another file over it, one with a different number on it
    env.pdf.write_bytes(apply_stamp(text_pdf(pages=5), "5500000999", None, R))
    odd = env.pdf.read_bytes()
    report = run(env, make_plan(env))
    assert any(i.kind == "stamp_blocked" for i in report.items)
    assert env.pdf.read_bytes() == odd


# --- replace_pdf on its own ---------------------------------------------------------------


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def test_replace_pdf_replaces_exactly_when_the_file_is_as_expected(env: Env) -> None:
    new = text_pdf(pages=3)
    replace_pdf(env.root, PDF, sha(env.original), new, env.agent)
    assert env.pdf.read_bytes() == new


def test_replace_pdf_refuses_a_changed_file(env: Env) -> None:
    with pytest.raises(ChangedError):
        replace_pdf(env.root, PDF, sha(b"other"), text_pdf(pages=3), env.agent)
    assert env.pdf.read_bytes() == env.original


@pytest.mark.parametrize("bad", ["../outside/canary.pdf", "..\\outside\\canary.pdf",
                                 "C:/Windows/x.pdf", "/outside/canary.pdf", "x:evil.pdf"])
def test_replace_pdf_refuses_a_path_outside_the_root(env: Env, bad: str) -> None:
    canary = (env.outside / "canary.pdf").read_bytes()
    with pytest.raises((OutsideRootError, NotAPdfError)):
        replace_pdf(env.root, bad, sha(canary), text_pdf(pages=3), env.agent)
    assert (env.outside / "canary.pdf").read_bytes() == canary


def test_replace_pdf_refuses_what_is_not_an_existing_pdf(env: Env) -> None:
    (env.root / FOLDER / "notes.txt").write_text("hi")
    for rel in (f"{FOLDER}/notes.txt", f"{FOLDER}/missing.pdf", FOLDER):
        with pytest.raises(NotAPdfError):
            replace_pdf(env.root, rel, sha(b"x"), text_pdf(), env.agent)
    assert (env.root / FOLDER / "notes.txt").read_text() == "hi"


def test_replace_pdf_refuses_a_link_that_leads_out_of_the_root(env: Env) -> None:
    link = env.root / FOLDER / "link.pdf"
    try:
        os.symlink(env.outside / "canary.pdf", link)
    except (OSError, NotImplementedError):
        pytest.skip("this machine does not allow links")
    canary = (env.outside / "canary.pdf").read_bytes()
    with pytest.raises(OutsideRootError):
        replace_pdf(env.root, f"{FOLDER}/link.pdf", sha(canary), text_pdf(pages=3), env.agent)
    assert (env.outside / "canary.pdf").read_bytes() == canary


def test_replace_pdf_refuses_another_drive(env: Env, monkeypatch) -> None:
    real = sf.os.path.splitdrive
    monkeypatch.setattr(
        sf.os.path, "splitdrive",
        lambda p: ("Z:", real(p)[1]) if "agent" in str(p) else real(p),
    )
    with pytest.raises(DifferentDriveError):
        replace_pdf(env.root, PDF, sha(env.original), text_pdf(pages=3), env.agent)
    assert env.pdf.read_bytes() == env.original


def test_replace_pdf_retries_a_locked_file_then_says_busy(env: Env, monkeypatch) -> None:
    attempts, waits = [], []

    def locked(src, dst):
        attempts.append(1)
        raise PermissionError

    monkeypatch.setattr(sf.os, "replace", locked)
    with pytest.raises(FileBusyError):
        replace_pdf(env.root, PDF, sha(env.original), text_pdf(pages=3), env.agent,
                    retries=3, sleep=waits.append)
    monkeypatch.undo()
    assert len(attempts) == 3 and len(waits) == 2
    assert env.pdf.read_bytes() == env.original


def test_replace_pdf_refuses_to_replace_by_nothing(env: Env) -> None:
    with pytest.raises(ValueError):
        replace_pdf(env.root, PDF, sha(env.original), b"", env.agent)
    assert env.pdf.read_bytes() == env.original


def test_read_pdf_file_stays_inside_the_root(env: Env) -> None:
    assert read_pdf_file(env.root, PDF) == env.original
    with pytest.raises(OutsideRootError):
        read_pdf_file(env.root, "../outside/canary.pdf")


# --- the command module -------------------------------------------------------------------


def test_the_command_parses_and_prints_plain_words(env: Env) -> None:
    import argparse

    from apagent.cli_stamp import add_parser, report_lines

    parser = argparse.ArgumentParser()
    add_parser(parser.add_subparsers(dest="command"))
    args = parser.parse_args(["stamp", "--write", "--list"])
    assert (args.command, args.write, args.list) == ("stamp", True, True)
    assert parser.parse_args(["stamp"]).write is False

    plan = make_plan(env)
    report = run(env, plan, write=False)
    text = "\n".join(report_lines(plan, report, show_list=True))
    assert "TRIAL" not in text  # the header is printed by run(), the body by report_lines
    assert "need the invoice stamp" in text and "would be stamped" in text
    assert PDF in text
