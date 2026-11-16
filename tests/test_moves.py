"""Moves: the plan, the batch file text, writing it, and reading its log. Everything is
made up. The one test that runs a batch file does it inside pytest's tmp_path only."""

from __future__ import annotations

import base64
import os
import re
import subprocess
import sys
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D
from itertools import count
from pathlib import Path

import pytest

from apagent.cli_moves import execute, read_stamps
from apagent.filing import ExistingFile, list_existing
from apagent.io.files import LocalFileStore
from apagent.io.tracker import TrackerRow
from apagent.ledger import Ledger
from apagent.moves import (
    Move,
    batch_action_id,
    batch_file_name,
    log_items,
    log_unreported,
    plan_moves,
    read_log,
    read_log_full,
    render_batch,
    run_id_for,
    ticks_from_ns,
    with_signatures,
    write_batches,
)
from apagent.moves_rules import load_moves_rules
from apagent.naming import safe_name
from apagent.rules import load_companies, load_naming
from apagent.stamp import StampInfo
from apagent.vendor_folders import FolderDirectory, FolderMatch

COMPANIES = load_companies()
NAMING = load_naming()
RULES = load_moves_rules()
FOLDERS = COMPANIES.folders
NOW = datetime(2026, 11, 16, 9, 30)  # UTC
RID = "2026-11-16 0930Z"  # its run id
_ROWS = count(2)

AWKWARD = [
    "Smith & Sons Inv. 100% (A) 1-2-2026 $1,234.56",
    "O'Brien's Café Inv. 7 3-4-2026 CAD$(50.00)",
    "Test  Vendor Inv. A&B^!%TEMP% 5-6-2026 €9.99",
    "Vendor, Inc Inv. 12/3 3-3-2026 $(69.87)",
]


def base_of(code: str) -> str:
    return f"{COMPANIES.by_code(code).folder}/{FOLDERS.ap}"


def folder_of(code: str, which: str) -> str:
    return f"{base_of(code)}/{getattr(FOLDERS, which)}"


def ef(name: str, code: str = "1391", which: str = "not_recorded", sub: str = "") -> ExistingFile:
    folder = folder_of(code, which) + (f"/{sub}" if sub else "")
    return ExistingFile(company=code, folder=which, path=f"{folder}/{name}", name=name)  # type: ignore[arg-type]


def row(**over) -> TrackerRow:
    fields = {
        "row": next(_ROWS),
        "company": "1391",
        "vendor_id": "V1",
        "vendor_name": "Acme Parts",
        "invoice_number": "INV-1",
        "invoice_date": date(2026, 3, 1),
        "currency": "USD",
        "amount": D("100.00"),
        "status": "Recorded",
        "sap_doc": "5500000001",
        "file_name": "Acme Parts Inv. INV-1 3-1-2026 $100.00",
    }
    fields.update(over)
    return TrackerRow(**fields)


def paid(**over) -> TrackerRow:
    fields = {
        "status": "Paid",
        "payment_date": date(2026, 4, 1),
        "paid_by": "Ann",
        "sap_payment": "1500000001",
    }
    fields.update(over)
    return row(**fields)


def directory(folder: str | None = "Acme Parts", how: str = "exact", approved: bool = False):
    return FolderDirectory(
        matches=(
            FolderMatch(
                company="1391",
                supplier_id="V1",
                vendor_name="Acme Parts",
                folder=folder,
                how=how,  # type: ignore[arg-type]
                approved=approved,
            ),
        )
    )


def stamp(doc: str | None = "5500000001", pay: str | None = None, readable: bool = True):
    return StampInfo(readable=readable, sap_doc=doc, sap_payment=pay)


def plan(rows, files, stamps=None, directory_=None):
    return plan_moves(
        rows, files, directory_ or directory(), stamps or {}, COMPANIES, NAMING, RULES
    )


NAME = "Acme Parts Inv. INV-1 3-1-2026 $100.00.pdf"


def kinds(p) -> list[str]:
    return [i.kind for i in p.items]


# --- recorded ------------------------------------------------------------------------


def test_recorded_and_stamped_moves_to_awaiting_payment():
    f = ef(NAME)
    p = plan([row()], [f], {f.path: stamp()})
    assert len(p.moves) == 1 and not p.items
    m = p.moves[0]
    assert m.reason == "recorded" and m.company == "1391"
    assert m.source == f.path
    assert m.target == f"{folder_of('1391', 'awaiting_payment')}/{NAME}"
    assert m.create_folders == ()


def test_recorded_not_stamped_yet_waits():
    f = ef(NAME)
    p = plan([row()], [f], {f.path: stamp(doc=None)})
    assert not p.moves and not p.items and p.waiting_for_stamp == 1


def test_recorded_stamp_with_another_number_is_an_item():
    f = ef(NAME)
    p = plan([row()], [f], {f.path: stamp(doc="5500000099")})
    assert not p.moves and kinds(p) == ["moves_stamp_mismatch"]
    assert "5500000099" in p.items[0].text


def test_recorded_unreadable_or_unread_pdf_is_an_item():
    f = ef(NAME)
    assert kinds(plan([row()], [f], {f.path: stamp(readable=False)})) == ["moves_stamp_unreadable"]
    assert kinds(plan([row()], [f], {})) == ["moves_stamp_unreadable"]


def test_recorded_already_in_awaiting_payment_needs_nothing():
    p = plan([row()], [ef(NAME, which="awaiting_payment")])
    assert not p.moves and not p.items and p.already_done == 1


def test_recorded_file_missing_is_an_item():
    assert kinds(plan([row()], [])) == ["moves_file_missing"]


def test_row_without_sap_doc_gets_no_move_and_no_item():
    f = ef(NAME)
    p = plan([row(sap_doc=None), paid(sap_doc=None)], [f], {f.path: stamp()})
    assert not p.moves and not p.items and p.without_sap_doc == 2


def test_other_statuses_are_ignored():
    f = ef(NAME)
    p = plan([row(status="Ready to Record")], [f], {f.path: stamp()})
    assert not p.moves and not p.items


def test_name_match_is_case_insensitive_and_pdf_upper_case():
    f = ef("ACME PARTS INV. INV-1 3-1-2026 $100.00.PDF")
    p = plan([row()], [f], {f.path: stamp()})
    assert len(p.moves) == 1
    assert p.moves[0].target.endswith("/ACME PARTS INV. INV-1 3-1-2026 $100.00.PDF")


def test_slash_in_invoice_number_matches_the_safe_name():
    name = "Vendor Inv. 12/3 3-3-2026 $(69.87)"
    on_disk = safe_name(name, NAMING) + ".pdf"
    assert "/" not in on_disk
    f = ef(on_disk)
    p = plan([row(file_name=name)], [f], {f.path: stamp()})
    assert len(p.moves) == 1


def test_credit_memo_name_with_parentheses():
    name = "Acme Parts Inv. CM-5 3-1-2026 $(50.00)"
    f = ef(name + ".pdf")
    p = plan([row(file_name=name)], [f], {f.path: stamp()})
    assert len(p.moves) == 1 and p.moves[0].name == name + ".pdf"


# --- paid ----------------------------------------------------------------------------


def test_paid_moves_to_vendor_year_month_folder():
    f = ef(NAME, which="awaiting_payment")
    p = plan([paid()], [f], {f.path: stamp(pay="1500000001")})
    assert len(p.moves) == 1 and not p.items
    m = p.moves[0]
    vendor = f"{folder_of('1391', 'vendor_files')}/Acme Parts"
    assert m.reason == "paid"
    assert m.target == f"{vendor}/2026/03 2026/{NAME}"
    assert m.must_exist == vendor
    assert m.create_folders == (f"{vendor}/2026", f"{vendor}/2026/03 2026")


def test_paid_from_not_recorded_also_moves():
    f = ef(NAME)
    p = plan([paid()], [f], {f.path: stamp(pay="1500000001")})
    assert len(p.moves) == 1


def test_company_1280_month_folder_is_two_digits_only():
    name = NAME
    f = ef(name, code="1280", which="awaiting_payment")
    dr = FolderDirectory(
        matches=(
            FolderMatch(
                company="1280",
                supplier_id="V1",
                vendor_name="Acme Parts",
                folder="Acme Parts",
                how="exact",
            ),
        )
    )
    p = plan([paid(company="1280")], [f], {f.path: stamp(pay="1500000001")}, dr)
    assert p.moves[0].target.endswith("/Acme Parts/2026/03/" + name)


def test_paid_stamp_checks():
    f = ef(NAME, which="awaiting_payment")
    r = paid()
    # no payment number on the stamp yet: wait
    p = plan([r], [f], {f.path: stamp(pay=None)})
    assert not p.moves and not p.items and p.waiting_for_stamp == 1
    # wrong payment number, wrong invoice number, unreadable: items
    assert kinds(plan([r], [f], {f.path: stamp(pay="1500000002")})) == ["moves_stamp_mismatch"]
    assert kinds(plan([r], [f], {f.path: stamp(doc="5500000009", pay="1500000001")})) == [
        "moves_stamp_mismatch"
    ]
    assert kinds(plan([r], [f], {f.path: stamp(readable=False)})) == ["moves_stamp_unreadable"]


def test_paid_by_na_and_incomplete_paid_rows_are_left_alone():
    f = ef(NAME, which="awaiting_payment")
    st = {f.path: stamp(pay="1500000001")}
    for r in (
        paid(paid_by="N/A"),
        paid(sap_payment=None),
        paid(payment_date=None),
        paid(paid_by=None),
    ):
        p = plan([r], [f], st)
        assert not p.moves and not p.items and p.left_alone == 1


def test_paid_vendor_folder_not_known_or_unconfirmed():
    f = ef(NAME, which="awaiting_payment")
    st = {f.path: stamp(pay="1500000001")}
    assert kinds(plan([paid()], [f], st, FolderDirectory(matches=()))) == [
        "moves_vendor_folder_unknown"
    ]
    assert kinds(plan([paid()], [f], st, directory(folder=None, how="none"))) == [
        "moves_vendor_folder_unknown"
    ]
    assert kinds(plan([paid()], [f], st, directory(how="confirm"))) == [
        "moves_vendor_folder_confirm"
    ]
    assert len(plan([paid()], [f], st, directory(how="confirm", approved=True)).moves) == 1
    assert len(plan([paid()], [f], st, directory(how="history")).moves) == 1


def test_paid_odd_vendor_folder_name_is_refused():
    f = ef(NAME, which="awaiting_payment")
    st = {f.path: stamp(pay="1500000001")}
    for bad in ("../Other", "A/B", "A\\B", "..", " Acme"):
        assert kinds(plan([paid()], [f], st, directory(folder=bad))) == [
            "moves_vendor_folder_unknown"
        ]


def test_paid_without_invoice_date_is_an_item():
    f = ef(NAME, which="awaiting_payment")
    p = plan([paid(invoice_date=None)], [f], {f.path: stamp(pay="1500000001")})
    assert kinds(p) == ["moves_no_invoice_date"]


def test_paid_already_in_vendor_files_needs_nothing():
    f = ef(NAME, which="vendor_files", sub="Acme Parts/2026/03 2026")
    p = plan([paid()], [f])
    assert not p.moves and not p.items and p.already_done == 1


# --- never plan an unsafe move -------------------------------------------------------


def test_target_name_already_taken():
    src = ef(NAME)
    there = ef(NAME, which="awaiting_payment")
    p = plan([row()], [src, there], {src.path: stamp()})
    # the file is in two places: refused, both named
    assert not p.moves and kinds(p) == ["moves_file_in_several_places"]
    assert there.path in p.items[0].text and src.path in p.items[0].text


def test_target_taken_by_a_different_case_name():
    src = ef(NAME)
    taken = ef(NAME.upper().replace(".PDF", ".pdf"), which="awaiting_payment")
    # same name apart from case: also "the file is in two places" because names match
    p = plan([row()], [src, taken], {src.path: stamp()})
    assert not p.moves and p.items


def test_paid_target_exists_in_vendor_folder():
    src = ef(NAME, which="awaiting_payment")
    # a file of the same name in the vendor month folder is the same file in two places
    there = ef(NAME, which="vendor_files", sub="Acme Parts/2026/03 2026")
    p = plan([paid()], [src, there], {src.path: stamp(pay="1500000001")})
    assert not p.moves and p.items


def test_target_taken_by_another_row_in_the_plan():
    # same file name apart from the safe-name replacement: the two rows have different
    # File Names, but their PDFs would land on one target. Here two PDFs, one name.
    a = ef(NAME)
    b = ef(NAME, code="1279")  # other company: not this row's file
    p = plan([row()], [a, b], {a.path: stamp(), b.path: stamp()})
    assert not p.moves and kinds(p) == ["moves_other_company"]


def test_two_rows_with_one_file_name_get_no_move_and_one_item():
    f = ef(NAME)
    p = plan([row(), row(sap_doc="5500000002")], [f], {f.path: stamp()})
    assert not p.moves and kinds(p) == ["moves_duplicate_row"]


def test_the_same_name_in_two_companies_is_cautious():
    # one name in two companies' folders: each row sees a file in another company's folder
    a, b = ef(NAME), ef(NAME, code="1279")
    p = plan([row(), row(company="1279")], [a, b], {a.path: stamp(), b.path: stamp()})
    assert not p.moves and kinds(p) == ["moves_other_company"] * 2


def test_different_names_in_two_companies_both_move():
    other = "Beta Inv. 1 3-1-2026 $5.00"
    a, b = ef(NAME), ef(other + ".pdf", code="1279")
    p = plan(
        [row(), row(company="1279", file_name=other)],
        [a, b],
        {a.path: stamp(), b.path: stamp()},
        FolderDirectory(matches=()),
    )
    assert len(p.moves) == 2


def test_file_in_another_companys_folder_is_an_item():
    other = ef(NAME, code="1279")
    p = plan([row()], [other], {other.path: stamp()})
    assert not p.moves and kinds(p) == ["moves_other_company"]
    assert "1279" in p.items[0].text


def test_same_file_twice_in_one_folder_tree():
    a = ef(NAME)
    b = ef(NAME, sub="old")
    p = plan([row()], [a, b], {a.path: stamp(), b.path: stamp()})
    assert not p.moves and kinds(p) == ["moves_file_in_several_places"]


def test_row_without_company_or_file_name_is_an_item():
    assert kinds(plan([row(company=None)], [])) == ["moves_row_incomplete"]
    assert kinds(plan([row(file_name=None)], [])) == ["moves_row_incomplete"]


def test_moves_are_sorted_by_company_then_source():
    other = "Beta Inv. 1 3-1-2026 $5.00"
    a, b = ef(NAME, code="1391"), ef(other + ".pdf", code="1279")
    p = plan(
        [row(), row(company="1279", file_name=other)],
        [a, b],
        {a.path: stamp(), b.path: stamp()},
        FolderDirectory(matches=()),
    )
    assert [m.company for m in p.moves] == ["1279", "1391"]
    assert len(p.moves_for("1279")) == 1 and p.count("recorded") == 2


# --- the batch file text -------------------------------------------------------------


def moves_for_names(names: list[str], code: str = "1391") -> list[Move]:
    out = []
    for n in names:
        file = safe_name(n, NAMING) + ".pdf"
        out.append(
            Move(
                company=code,
                base=base_of(code),
                source=f"{folder_of(code, 'not_recorded')}/{file}",
                target=f"{folder_of(code, 'awaiting_payment')}/{file}",
                name=file,
                reason="recorded",
                tracker_row=2,
                must_exist=folder_of(code, "awaiting_payment"),
            )
        )
    return out


def decode_moves(text: str) -> list[tuple[str, str, str, str]]:
    found = [f[:4] for f in decode_moves_raw(text)]
    return [
        (
            base64.b64decode(a).decode(),
            base64.b64decode(b).decode(),
            r,
            base64.b64decode(m).decode(),
        )
        for a, b, r, m in found
    ]


def test_batch_text_is_ascii_crlf_and_keeps_every_name_exactly():
    moves = moves_for_names(AWKWARD)
    text = render_batch("1391", moves, RID, RULES)
    assert text.isascii()
    assert "\n" not in text.replace("\r\n", "")
    assert text.startswith("<# :\r\n")
    got = decode_moves(text)
    assert len(got) == len(AWKWARD)
    for m, (src, dst, reason, must) in zip(moves, got, strict=True):
        prefix = base_of("1391") + "/"
        assert src == m.source.removeprefix(prefix)
        assert dst == m.target.removeprefix(prefix)
        assert reason == "recorded" and must == FOLDERS.awaiting_payment
    # no name appears in clear text, and the nine awkward characters never reach the script
    for n in AWKWARD:
        assert n not in text
    assert "TEMP%" not in text and "Caf" not in text


def test_batch_pauses_unless_the_variable_is_set_and_never_deletes():
    text = render_batch("1391", moves_for_names(AWKWARD[:1]), RID, RULES)
    assert f"if not defined {RULES.no_pause_variable} pause" in text
    lowered = text.lower()
    for bad in (
        "remove-item",
        "del ",
        "[io.file]::delete",
        "copy-item",
        "-force",
        "/purge",
        "/mir",
    ):
        assert bad not in lowered


def test_batch_one_move_is_still_a_list_of_moves():
    text = render_batch("1391", moves_for_names(AWKWARD[:1]), RID, RULES)
    assert "List[object]" in text and len(decode_moves(text)) == 1


def test_batch_refuses_bad_input():
    moves = moves_for_names(AWKWARD[:1])
    with pytest.raises(ValueError):
        render_batch("1391", [], RID, RULES)
    with pytest.raises(ValueError):
        render_batch("1391", moves, "run'; evil", RULES)
    with pytest.raises(ValueError):
        render_batch("1279", moves, RID, RULES)
    bad = moves[0].model_copy(update={"source": base_of("1391") + "/../x.pdf"})
    with pytest.raises(ValueError):
        render_batch("1391", [bad], RID, RULES)
    outside = moves[0].model_copy(update={"target": "Elsewhere/x.pdf"})
    with pytest.raises(ValueError):
        render_batch("1391", [outside], RID, RULES)


def test_a_target_over_260_characters_is_in_the_batch_text():
    long_vendor = "V" * 150
    name = "Vendor Inv. 1 1-1-2026 $1.00.pdf"
    vendor = f"{folder_of('1391', 'vendor_files')}/{long_vendor}"
    target = f"{vendor}/2026/01 2026/{name}"
    assert len(target) > 260
    m = Move(
        company="1391",
        base=base_of("1391"),
        source=f"{folder_of('1391', 'not_recorded')}/{name}",
        target=target,
        name=name,
        reason="paid",
        tracker_row=2,
        must_exist=vendor,
        create_folders=(f"{vendor}/2026", f"{vendor}/2026/01 2026"),
    )
    got = decode_moves(render_batch("1391", [m], RID, RULES))
    assert got[0][1] == target.removeprefix(base_of("1391") + "/")
    assert got[0][3] == f"{FOLDERS.vendor_files}/{long_vendor}"


# --- writing the batch files ---------------------------------------------------------


def make_ap(tmp_path: Path) -> LocalFileStore:
    for c in COMPANIES.company:
        for key in ("not_recorded", "awaiting_payment", "vendor_files"):
            (tmp_path / "ap" / folder_of(c.code, key)).mkdir(parents=True)
    return LocalFileStore(tmp_path / "ap", make_folders=False)


def a_plan(codes=("1391",)):
    moves = []
    for code in codes:
        moves += moves_for_names(AWKWARD[:2], code)
    from apagent.moves import MovePlan

    return MovePlan(moves=tuple(moves), items=())


def test_write_batches_writes_one_new_file_per_company_with_moves(tmp_path):
    ap = make_ap(tmp_path)
    ledger = Ledger(LocalFileStore(tmp_path / "agent"))
    report = write_batches(a_plan(("1279", "1391")), ap, ledger, COMPANIES, NOW, True, RULES)
    assert [r.outcome for r in report.results] == ["written", "written"]
    for r in report.results:
        assert r.path.endswith(f"Moves - {r.company} 2026-11-16 0930Z.bat")
        assert r.path.startswith(base_of(r.company) + "/")
        data = (tmp_path / "ap" / r.path).read_bytes()
        assert data.isascii() and b"\r\n" in data
    names = {p.name for p in (tmp_path / "ap").rglob("*.bat")}
    assert len(names) == 2  # none for 1280 or 1320


def test_write_batches_trial_writes_nothing(tmp_path):
    ap = make_ap(tmp_path)
    ledger = Ledger(LocalFileStore(tmp_path / "agent"))
    report = write_batches(a_plan(), ap, ledger, COMPANIES, NOW, False, RULES)
    assert [r.outcome for r in report.results] == ["would_write"]
    assert not list((tmp_path / "ap").rglob("*.bat"))
    assert not (tmp_path / "agent" / "ledger.jsonl").exists()


def test_write_batches_no_moves_no_file(tmp_path):
    from apagent.moves import MovePlan

    ap = make_ap(tmp_path)
    report = write_batches(
        MovePlan(moves=(), items=()),
        ap,
        Ledger(LocalFileStore(tmp_path / "agent")),
        COMPANIES,
        NOW,
        True,
        RULES,
    )
    assert report.results == () and not list((tmp_path / "ap").rglob("*.bat"))


def test_write_batches_never_overwrites(tmp_path):
    ap = make_ap(tmp_path)
    path = f"{base_of('1391')}/{batch_file_name('1391', NOW, RULES)}"
    (tmp_path / "ap" / path).write_bytes(b"somebody else's file")
    ledger = Ledger(LocalFileStore(tmp_path / "agent"))
    report = write_batches(a_plan(), ap, ledger, COMPANIES, NOW, True, RULES)
    assert report.results[0].outcome == "name_taken"
    assert (tmp_path / "ap" / path).read_bytes() == b"somebody else's file"


def test_write_batches_twice_in_a_minute_is_clean_and_a_later_minute_is_a_new_file(tmp_path):
    ap = make_ap(tmp_path)
    ledger = Ledger(LocalFileStore(tmp_path / "agent"))
    first = write_batches(a_plan(), ap, ledger, COMPANIES, NOW, True, RULES)
    again = write_batches(a_plan(), ap, ledger, COMPANIES, NOW, True, RULES)
    assert first.results[0].outcome == "written"
    assert again.results[0].outcome == "already_written"
    later = datetime(2026, 11, 16, 13, 30)
    third = write_batches(a_plan(), ap, ledger, COMPANIES, later, True, RULES)
    assert third.results[0].outcome == "written"
    assert len(list((tmp_path / "ap").rglob("*.bat"))) == 2


def test_write_batches_missing_company_folder_is_blocked(tmp_path):
    (tmp_path / "ap").mkdir()
    ap = LocalFileStore(tmp_path / "ap", make_folders=False)
    report = write_batches(
        a_plan(), ap, Ledger(LocalFileStore(tmp_path / "agent")), COMPANIES, NOW, True, RULES
    )
    assert report.results[0].outcome == "blocked"
    assert not list((tmp_path / "ap").rglob("*"))


class KilledBeforeDone(Ledger):
    """A run that dies after the file is written but before the ledger says done."""

    def _write(self, event):
        if event.get("phase") == "done":
            raise KeyboardInterrupt
        super()._write(event)


def test_rerun_after_a_kill_between_intent_and_done_finishes_cleanly(tmp_path):
    ap = make_ap(tmp_path)
    agent = LocalFileStore(tmp_path / "agent")
    with pytest.raises(KeyboardInterrupt):
        write_batches(a_plan(), ap, KilledBeforeDone(agent), COMPANIES, NOW, True, RULES)
    path = tmp_path / "ap" / base_of("1391") / batch_file_name("1391", NOW, RULES)
    assert path.exists()
    before = path.read_bytes()
    ledger = Ledger(agent)
    assert ledger.status(batch_action_id("1391", NOW)) == "intent"
    report = write_batches(a_plan(), ap, ledger, COMPANIES, NOW, True, RULES)
    assert report.results[0].outcome == "recovered"
    assert ledger.status(batch_action_id("1391", NOW)) == "done"
    assert path.read_bytes() == before
    # and a third run has nothing left to do
    third = write_batches(a_plan(), ap, Ledger(agent), COMPANIES, NOW, True, RULES)
    assert third.results[0].outcome == "already_written"


def test_a_cut_off_batch_file_is_not_touched(tmp_path):
    ap = make_ap(tmp_path)
    agent = LocalFileStore(tmp_path / "agent")
    path = tmp_path / "ap" / base_of("1391") / batch_file_name("1391", NOW, RULES)
    path.write_bytes(b"<# :\r\n@echo off")  # half a file from a run that died
    report = write_batches(a_plan(), ap, Ledger(agent), COMPANIES, NOW, True, RULES)
    assert report.results[0].outcome == "name_taken"
    assert path.read_bytes() == b"<# :\r\n@echo off"


# --- the log -------------------------------------------------------------------------

SRC = f"{FOLDERS.not_recorded}/A Inv. 1 1-1-2026 $1.00.pdf"
DST = f"{FOLDERS.awaiting_payment}/A Inv. 1 1-1-2026 $1.00.pdf"


def log_line(
    status: str, why: str = "", src: str = SRC, dst: str = DST, when="2026-11-16 09:31:00"
):
    return "\t".join([when, "2026-11-16 0930", status, "recorded", src, dst, why])


def test_read_log_reads_lines_and_counts_the_unreadable():
    text = "\r\n".join(
        [
            log_line("MOVED"),
            "# 2026-11-16 0930 summary: moved 1, skipped 0, failed 0",
            "",
            "garbage with no tabs",
            log_line("SKIPPED", "file not found where expected"),
            log_line("EXPLODED"),
            log_line("FAILED", src="../../outside.pdf"),
            "2026-11-16 09:31:00\tr\tMOVED\trecorded\tonly",
        ]
    )
    got = read_log_full(text, base_of("1391"))
    assert [e.status for e in got.entries] == ["MOVED", "SKIPPED"]
    assert got.unreadable == 4
    assert got.entries[0].source == f"{base_of('1391')}/{SRC}"
    assert len(read_log(text)) == 2


def test_log_text_is_never_used_as_a_place_or_command():
    nasty = "x\x07y" + "a" * 500
    got = read_log(log_line("FAILED", nasty), "B")
    assert len(got[0].why) <= 300 and "\x07" not in got[0].why


def files_for(*which: str) -> list[ExistingFile]:
    base = base_of("1391")
    out = []
    for w in which:
        folder = "not_recorded" if w == "src" else "awaiting_payment"
        name = "A Inv. 1 1-1-2026 $1.00.pdf"
        out.append(
            ExistingFile(
                company="1391",
                folder=folder,
                path=f"{base}/{getattr(FOLDERS, folder)}/{name}",
                name=name,
            )  # type: ignore[arg-type]
        )
    return out


def test_log_items_tick_off_moved_and_report_skipped_and_failed():
    base = base_of("1391")
    moved = read_log(log_line("MOVED"), base)
    assert log_items(moved, files_for("dst")) == ()
    skipped = read_log(log_line("SKIPPED", "file not found where expected"), base)
    items = log_items(skipped, files_for("src"))
    assert [i.kind for i in items] == ["move_skipped"] and "file not found" in items[0].text
    failed = read_log(log_line("FAILED", "access denied"), base)
    assert [i.kind for i in log_items(failed, files_for("src"))] == ["move_failed"]
    # a later MOVED wins; a skip whose PDF is gone is nothing to chase
    later = read_log("\r\n".join([log_line("FAILED", "x"), log_line("MOVED")]), base)
    assert log_items(later, files_for("src")) == ()
    assert log_items(skipped, []) == ()


def test_log_items_report_unreadable_lines():
    items = log_items((), [], unreadable=3)
    assert [i.kind for i in items] == ["move_log_unreadable"] and "3" in items[0].text


# --- the command ---------------------------------------------------------------------


def test_execute_trial_and_write_with_fakes(tmp_path):
    ap = make_ap(tmp_path)
    (tmp_path / "ap" / folder_of("1391", "not_recorded") / NAME).write_bytes(b"%PDF fake")
    (tmp_path / "ap" / folder_of("1391", "not_recorded") / "unrelated.pdf").write_bytes(b"x")
    agent = LocalFileStore(tmp_path / "agent")
    asked: list[bytes] = []

    def reader(data: bytes) -> StampInfo:
        asked.append(data)
        return stamp()

    lines: list[str] = []

    def go(write: bool) -> int:
        return execute(
            [row()],
            ap,
            agent,
            COMPANIES,
            NAMING,
            RULES,
            read_stamp=reader,
            build_directory=lambda *a: directory(),
            list_vendor_folders=lambda *a: (),
            load_approvals=lambda *a: ((), ()),
            now=NOW,
            write=write,
            show_list=True,
            out=lines.append,
        )

    assert go(False) == 0
    assert asked == [b"%PDF fake"]  # only the PDF a Recorded row names was opened
    assert not list((tmp_path / "ap").rglob("*.bat"))
    assert any("TRIAL RUN" in x for x in lines) and any("1391: 1" in x for x in lines)
    assert go(True) == 0
    assert len(list((tmp_path / "ap").rglob("*.bat"))) == 1
    # the program itself moved nothing
    assert (tmp_path / "ap" / folder_of("1391", "not_recorded") / NAME).exists()


def test_execute_write_refuses_when_a_folder_is_missing(tmp_path):
    ap = make_ap(tmp_path)
    os.rmdir(tmp_path / "ap" / folder_of("1320", "vendor_files"))
    lines: list[str] = []
    kw = dict(
        read_stamp=lambda d: stamp(),
        build_directory=lambda *a: directory(),
        list_vendor_folders=lambda *a: (),
        load_approvals=lambda *a: ((), ()),
        now=NOW,
        show_list=False,
        out=lines.append,
    )
    agent = LocalFileStore(tmp_path / "agent")
    assert execute([], ap, agent, COMPANIES, NAMING, RULES, write=True, **kw) == 1
    assert any("REFUSED" in x for x in lines)
    assert execute([], ap, agent, COMPANIES, NAMING, RULES, write=False, **kw) == 0


def test_read_stamps_survives_a_reader_that_fails(tmp_path):
    ap = make_ap(tmp_path)
    (tmp_path / "ap" / folder_of("1391", "not_recorded") / NAME).write_bytes(b"data")
    files = list_existing(ap, COMPANIES).files

    def boom(data: bytes) -> StampInfo:
        raise RuntimeError("damaged")

    got = read_stamps(files, [row()], ap, NAMING, RULES, boom)
    assert [s.readable for s in got.values()] == [False]


# --- a real batch file, run for real (Windows only, inside tmp_path) ------------------

WIN = pytest.mark.skipif(sys.platform != "win32", reason="runs cmd.exe and PowerShell")


def utc_now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None, second=0, microsecond=0)


def long_path(path: Path) -> str:
    return "\\\\?\\" + str(path)


def signed(root: Path, move: Move) -> Move:
    """The move with its source's size and time, as the command records them."""
    try:
        st = os.stat(long_path(root / move.source))
    except OSError:
        return move
    return move.model_copy(
        update={"source_size": st.st_size, "source_ticks": ticks_from_ns(st.st_mtime_ns)}
    )


@WIN
def test_the_batch_file_really_moves_only_what_it_should(tmp_path):
    code = "1391"
    root = tmp_path / "ap"
    base = root / base_of(code)
    nr = base / FOLDERS.not_recorded
    aw = base / FOLDERS.awaiting_payment
    vf = base / FOLDERS.vendor_files
    for d in (nr, aw, vf):
        d.mkdir(parents=True)
    rel = base_of(code) + "/"

    def mk(path: Path, data: bytes) -> None:
        Path(long_path(path)).parent.mkdir(parents=True, exist_ok=True)
        with open(long_path(path), "xb") as fh:
            fh.write(data)

    def read(path: Path) -> bytes:
        with open(long_path(path), "rb") as fh:
            return fh.read()

    moves: list[Move] = []
    originals: dict[Path, bytes] = {}
    expect_moved: list[tuple[Path, Path]] = []

    # 1. recorded: every awkward name goes from Not Recorded to Awaiting Payment
    for n in AWKWARD:
        file = safe_name(n, NAMING) + ".pdf"
        data = f"PDF of {n}".encode()
        mk(nr / file, data)
        originals[nr / file] = data
        expect_moved.append((nr / file, aw / file))
        moves.append(
            Move(
                company=code,
                base=base_of(code),
                source=f"{base_of(code)}/{FOLDERS.not_recorded}/{file}",
                target=f"{base_of(code)}/{FOLDERS.awaiting_payment}/{file}",
                name=file,
                reason="recorded",
                tracker_row=2,
                must_exist=f"{base_of(code)}/{FOLDERS.awaiting_payment}",
            )
        )
    # an upper-case .PDF
    up = "Upper Inv. 1 1-1-2026 $1.00.PDF"
    mk(nr / up, b"upper")
    expect_moved.append((nr / up, aw / up))
    moves.append(
        Move(
            company=code,
            base=base_of(code),
            source=f"{base_of(code)}/{FOLDERS.not_recorded}/{up}",
            target=f"{base_of(code)}/{FOLDERS.awaiting_payment}/{up}",
            name=up,
            reason="recorded",
            tracker_row=3,
            must_exist=f"{base_of(code)}/{FOLDERS.awaiting_payment}",
        )
    )

    # 2. paid: a long target (over 260), year and month folders made on the way
    vendor = "Padded Vendor, Inc (Test) & Sons " + "P" * 140
    (vf / vendor).mkdir()
    paid_name = "Padded Inv. 9 2-2-2026 $9.00 " + "n" * 60 + ".pdf"
    mk(aw / paid_name, b"paid file")
    target_dir = vf / vendor / "2026" / "02 2026"
    assert len(str(target_dir / paid_name)) > 260
    expect_moved.append((aw / paid_name, target_dir / paid_name))
    vrel = f"{base_of(code)}/{FOLDERS.vendor_files}/{vendor}"
    moves.append(
        Move(
            company=code,
            base=base_of(code),
            source=f"{base_of(code)}/{FOLDERS.awaiting_payment}/{paid_name}",
            target=f"{vrel}/2026/02 2026/{paid_name}",
            name=paid_name,
            reason="paid",
            tracker_row=4,
            must_exist=vrel,
            create_folders=(f"{vrel}/2026", f"{vrel}/2026/02 2026"),
        )
    )

    # 3. target already there: skipped, both files untouched
    clash = "Clash Inv. 2 1-1-2026 $2.00.pdf"
    mk(nr / clash, b"source of the clash")
    mk(aw / clash, b"the file that was already there")
    moves.append(
        Move(
            company=code,
            base=base_of(code),
            source=f"{base_of(code)}/{FOLDERS.not_recorded}/{clash}",
            target=f"{base_of(code)}/{FOLDERS.awaiting_payment}/{clash}",
            name=clash,
            reason="recorded",
            tracker_row=5,
            must_exist=f"{base_of(code)}/{FOLDERS.awaiting_payment}",
        )
    )

    # 4. source missing: skipped
    gone = "Gone Inv. 3 1-1-2026 $3.00.pdf"
    moves.append(
        Move(
            company=code,
            base=base_of(code),
            source=f"{base_of(code)}/{FOLDERS.not_recorded}/{gone}",
            target=f"{base_of(code)}/{FOLDERS.awaiting_payment}/{gone}",
            name=gone,
            reason="recorded",
            tracker_row=6,
            must_exist=f"{base_of(code)}/{FOLDERS.awaiting_payment}",
        )
    )

    # 5. vendor folder missing: skipped, and never created
    nov = "Nov Inv. 4 1-1-2026 $4.00.pdf"
    mk(aw / nov, b"no vendor folder")
    nrel = f"{base_of(code)}/{FOLDERS.vendor_files}/No Such Vendor"
    moves.append(
        Move(
            company=code,
            base=base_of(code),
            source=f"{base_of(code)}/{FOLDERS.awaiting_payment}/{nov}",
            target=f"{nrel}/2026/01 2026/{nov}",
            name=nov,
            reason="paid",
            tracker_row=7,
            must_exist=nrel,
            create_folders=(f"{nrel}/2026", f"{nrel}/2026/01 2026"),
        )
    )

    # 6. bystanders: files that no move names
    bystanders = {nr / "Bystander Inv. 5.pdf": b"leave me", aw / "Other.pdf": b"me too"}
    for p, d in bystanders.items():
        mk(p, d)

    moves = [signed(root, m) for m in moves]
    made = utc_now()
    bat = base / batch_file_name(code, made, RULES)
    bat.write_bytes(render_batch(code, moves, run_id_for(made), RULES).encode("ascii"))

    def run_it() -> subprocess.CompletedProcess:
        env = {**os.environ, RULES.no_pause_variable: "1"}
        return subprocess.run(
            ["cmd", "/c", str(bat)], cwd=base, env=env, capture_output=True, timeout=180
        )

    first = run_it()
    assert first.returncode == 0, first.stderr
    for src, dst in expect_moved:
        assert not Path(long_path(src)).exists(), src
        assert Path(long_path(dst)).exists(), dst
    for src, data in originals.items():
        dst = aw / src.name
        assert read(dst) == data  # the bytes arrived unchanged
    assert read(nr / clash) == b"source of the clash"
    assert read(aw / clash) == b"the file that was already there"
    assert not (vf / "No Such Vendor").exists()
    assert read(aw / nov) == b"no vendor folder"
    for p, d in bystanders.items():
        assert read(p) == d

    log = read_log_full((base / RULES.log_name).read_text(encoding="utf-8"), base_of(code))
    assert log.unreadable == 0
    statuses = [e.status for e in log.entries]
    assert statuses.count("MOVED") == len(expect_moved)
    assert statuses.count("SKIPPED") == 3 and "FAILED" not in statuses
    why = {e.source.rsplit("/", 1)[-1]: e.why for e in log.entries if e.status == "SKIPPED"}
    assert "already in the target folder" in why[clash]
    assert "not found" in why[gone]
    assert "never created" in why[nov]
    del rel

    # a second run changes nothing but the log
    snapshot = {
        p: read(p) for p in (*(d for _, d in expect_moved), nr / clash, aw / clash, aw / nov)
    }
    second = run_it()
    assert second.returncode == 0
    assert {p: read(p) for p in snapshot} == snapshot
    assert not (vf / "No Such Vendor").exists()
    log2 = read_log_full((base / RULES.log_name).read_text(encoding="utf-8"), base_of(code))
    second_run = log2.entries[len(log.entries) :]
    assert [e.status for e in second_run].count("MOVED") == 0
    assert any(e.why == "already moved" for e in second_run)


# --- fixes after review ----------------------------------------------------------------


def decode_moves_raw(text: str) -> list[tuple[str, ...]]:
    one = "'([^']*)'"
    pattern = r"\$Moves\.Add\(@\(" + ", ".join([one] * 6) + r"\)\)"
    return re.findall(pattern, text)


def test_no_robocopy_anywhere_in_the_batch_text():
    text = render_batch("1391", moves_for_names(AWKWARD[:1]), RID, RULES)
    assert "robocopy" not in text.lower() and "/MOV" not in text


def test_batch_text_checks_its_own_place_and_age():
    text = render_batch("1391", moves_for_names(AWKWARD[:1]), RID, RULES)
    expected = base64.b64encode(base_of("1391").encode()).decode()
    assert f"$ExpectBase = '{expected}'" in text
    assert "$BatPrefix = 'Moves - 1391 '" in text


def test_a_signature_is_in_the_batch_text_and_empty_when_unknown():
    m = moves_for_names(AWKWARD[:1])[0]
    plain = decode_moves_raw(render_batch("1391", [m], RID, RULES))
    assert plain[0][4:] == ("", "")
    signed_move = m.model_copy(update={"source_size": 12, "source_ticks": 638000000000000000})
    got = decode_moves_raw(render_batch("1391", [signed_move], RID, RULES))
    assert got[0][4:] == ("12", "638000000000000000")


def test_with_signatures_fills_only_what_can_be_seen():
    from apagent.moves import MovePlan

    a, b = moves_for_names(AWKWARD[:2])
    plan = MovePlan(moves=(a, b), items=())
    got = with_signatures(plan, {a.source: (5, 77)}.get)
    assert (got.moves[0].source_size, got.moves[0].source_ticks) == (5, 77)
    assert (got.moves[1].source_size, got.moves[1].source_ticks) == (None, None)


def test_ticks_from_ns_is_the_dotnet_value():
    assert ticks_from_ns(0) == 621355968000000000
    assert ticks_from_ns(1_000_000_000) == 621355968000000000 + 10_000_000


def test_relative_paths_do_not_depend_on_the_case_of_the_company_folder():
    m = moves_for_names(AWKWARD[:1])[0]
    shouting = m.model_copy(
        update={
            "source": m.source.replace(base_of("1391"), base_of("1391").upper()),
            "target": m.target.replace(base_of("1391"), base_of("1391").lower()),
            "must_exist": m.must_exist.replace(base_of("1391"), base_of("1391").upper()),
        }
    )
    assert decode_moves(render_batch("1391", [shouting], RID, RULES)) == decode_moves(
        render_batch("1391", [m], RID, RULES)
    )


def test_log_items_only_for_planned_moves_and_wording():
    base = base_of("1391")
    skipped = read_log(log_line("SKIPPED", "file changed since the plan"), base)
    files = files_for("src")
    mine = Move(
        company="1391",
        base=base,
        source=files[0].path,
        target=f"{base}/{DST}",
        name="x.pdf",
        reason="recorded",
        tracker_row=2,
        must_exist=base,
    )
    items = log_items(skipped, files, planned=[mine])
    assert [i.kind for i in items] == ["move_skipped"]
    text = items[0].text
    assert "will be planned again" not in text
    assert "file changed since the plan" in text and "every run" in text
    assert log_items(skipped, files, planned=[]) == ()
    assert log_unreported(skipped, files, []) == 1
    assert log_unreported(skipped, files, [mine]) == 0


def test_execute_stops_with_a_plain_message_when_a_folder_cannot_be_read(tmp_path):
    ap = make_ap(tmp_path)
    agent = LocalFileStore(tmp_path / "agent")

    def locked(*a):
        raise PermissionError("locked by another program")

    for broken in ("list_vendor_folders", "load_approvals"):
        lines: list[str] = []
        fakes = {"list_vendor_folders": lambda *a: (), "load_approvals": lambda *a: ((), ())}
        fakes[broken] = locked
        code = execute(
            [row()],
            ap,
            agent,
            COMPANIES,
            NAMING,
            RULES,
            read_stamp=lambda d: stamp(),
            build_directory=lambda *a: directory(),
            now=NOW,
            write=True,
            show_list=False,
            out=lines.append,
            **fakes,
        )
        assert code == 1
        assert any("could not be read" in x for x in lines)
    assert not list((tmp_path / "ap").rglob("*.bat"))


def test_execute_records_size_and_time_of_each_source(tmp_path):
    ap = make_ap(tmp_path)
    src = tmp_path / "ap" / folder_of("1391", "not_recorded") / NAME
    src.write_bytes(b"%PDF fake")
    code = execute(
        [row()],
        ap,
        LocalFileStore(tmp_path / "agent"),
        COMPANIES,
        NAMING,
        RULES,
        read_stamp=lambda d: stamp(),
        build_directory=lambda *a: directory(),
        list_vendor_folders=lambda *a: (),
        load_approvals=lambda *a: ((), ()),
        now=NOW,
        write=True,
        show_list=False,
        out=lambda x: None,
    )
    assert code == 0
    bat = next((tmp_path / "ap").rglob("*.bat"))
    got = decode_moves_raw(bat.read_text())
    st = os.stat(src)
    assert got[0][4:] == (str(st.st_size), str(ticks_from_ns(st.st_mtime_ns)))


# --- the real batch file again: the safety checks (Windows only, inside tmp_path) -----


class Scene:
    """One recorded move and its batch file, in a temp folder."""

    def __init__(self, tmp_path: Path, *, signature: bool = True):
        self.code = "1391"
        self.root = tmp_path / "ap"
        self.base = self.root / base_of(self.code)
        self.nr = self.base / FOLDERS.not_recorded
        self.aw = self.base / FOLDERS.awaiting_payment
        for d in (self.nr, self.aw):
            d.mkdir(parents=True)
        self.name = "Scene Inv. 1 1-1-2026 $1.00.pdf"
        self.src = self.nr / self.name
        self.dst = self.aw / self.name
        self.src.write_bytes(b"scene pdf")
        move = Move(
            company=self.code,
            base=base_of(self.code),
            source=f"{base_of(self.code)}/{FOLDERS.not_recorded}/{self.name}",
            target=f"{base_of(self.code)}/{FOLDERS.awaiting_payment}/{self.name}",
            name=self.name,
            reason="recorded",
            tracker_row=2,
            must_exist=f"{base_of(self.code)}/{FOLDERS.awaiting_payment}",
        )
        self.move = signed(self.root, move) if signature else move
        self.now = utc_now()
        self.bat = self.base / batch_file_name(self.code, self.now, RULES)
        self.write(self.bat)

    def write(self, path: Path, made: datetime | None = None) -> None:
        text = render_batch(self.code, [self.move], run_id_for(made or self.now), RULES)
        path.write_bytes(text.encode("ascii"))

    def run(self, bat: Path | None = None) -> str:
        bat = bat or self.bat
        env = {**os.environ, RULES.no_pause_variable: "1"}
        done = subprocess.run(
            ["cmd", "/c", str(bat)], cwd=bat.parent, env=env, capture_output=True, timeout=180
        )
        assert done.returncode == 0, done.stderr
        log = bat.parent / RULES.log_name
        return log.read_text(encoding="utf-8") if log.exists() else ""


@WIN
def test_a_source_held_open_fails_cleanly_with_no_copy(tmp_path):
    scene = Scene(tmp_path)
    with open(scene.src, "rb"):  # read-share, no delete-share: a move cannot take the file
        log = scene.run()
    assert "\tFAILED\t" in log and "\tMOVED\t" not in log
    assert scene.src.read_bytes() == b"scene pdf"
    assert not scene.dst.exists()
    assert list(scene.aw.iterdir()) == []


@WIN
def test_a_batch_file_in_its_own_folder_runs(tmp_path):
    scene = Scene(tmp_path)
    assert "\tMOVED\t" in scene.run()
    assert scene.dst.read_bytes() == b"scene pdf" and not scene.src.exists()


@WIN
def test_a_batch_file_in_the_wrong_folder_does_nothing(tmp_path):
    scene = Scene(tmp_path)
    other = tmp_path / "ap" / "Somewhere else"
    other.mkdir()
    copy = other / scene.bat.name
    scene.write(copy)
    log = scene.run(copy)
    assert "refused, nothing moved" in log and "not in the folder" in log
    assert scene.src.exists() and not scene.dst.exists()


@WIN
def test_the_folder_check_ignores_case(tmp_path):
    scene = Scene(tmp_path)
    text = render_batch(scene.code, [scene.move], run_id_for(scene.now), RULES)
    shouting = base64.b64encode(base_of(scene.code).upper().encode()).decode()
    real = base64.b64encode(base_of(scene.code).encode()).decode()
    scene.bat.write_bytes(text.replace(real, shouting, 1).encode("ascii"))
    assert "\tMOVED\t" in scene.run()


@WIN
def test_an_old_batch_file_next_to_a_newer_one_refuses(tmp_path):
    scene = Scene(tmp_path)
    later = scene.now + timedelta(hours=2)
    newer = scene.base / batch_file_name(scene.code, later, RULES)
    scene.write(newer, later)
    log = scene.run()  # the older one
    assert "refused, nothing moved" in log and "newer batch file" in log
    assert scene.src.exists() and not scene.dst.exists()
    assert "\tMOVED\t" in scene.run(newer)  # the newest one runs
    assert scene.dst.exists()


@WIN
def test_a_renamed_batch_file_refuses(tmp_path):
    scene = Scene(tmp_path)
    renamed = scene.base / "Moves - 1391 copy.bat"
    scene.write(renamed)
    assert "refused, nothing moved" in scene.run(renamed)
    assert scene.src.exists() and not scene.dst.exists()


@WIN
def test_an_old_batch_file_renamed_to_look_newer_refuses(tmp_path):
    scene = Scene(tmp_path)
    forged = scene.base / batch_file_name(scene.code, scene.now + timedelta(minutes=5), RULES)
    forged.write_bytes(scene.bat.read_bytes())  # this run id, another date in the name
    scene.bat.unlink()
    log = scene.run(forged)
    assert "refused, nothing moved" in log and "not the ones it was made with" in log
    assert scene.src.exists() and not scene.dst.exists()


@WIN
def test_a_batch_file_older_than_the_limit_refuses(tmp_path):
    scene = Scene(tmp_path)
    old = scene.now - timedelta(days=RULES.max_age_days, minutes=5)
    old_bat = scene.base / batch_file_name(scene.code, old, RULES)
    scene.write(old_bat, old)
    scene.bat.unlink()
    log = scene.run(old_bat)
    assert "refused, nothing moved" in log and "too old" in log
    assert "apagent moves --write" in log
    assert scene.src.exists() and not scene.dst.exists()


@WIN
def test_a_batch_file_a_little_under_the_limit_still_runs(tmp_path):
    scene = Scene(tmp_path)
    ok = scene.now - timedelta(days=RULES.max_age_days - 1)
    ok_bat = scene.base / batch_file_name(scene.code, ok, RULES)
    scene.write(ok_bat, ok)
    scene.bat.unlink()
    assert "	MOVED	" in scene.run(ok_bat)


@WIN
def test_no_year_or_month_folder_is_made_when_the_source_is_in_use(tmp_path):
    scene = Scene(tmp_path)
    vf = scene.base / FOLDERS.vendor_files
    (vf / "Some Vendor").mkdir(parents=True)
    vrel = f"{base_of(scene.code)}/{FOLDERS.vendor_files}/Some Vendor"
    paid_move = scene.move.model_copy(
        update={
            "reason": "paid",
            "target": f"{vrel}/2026/03 2026/{scene.name}",
            "must_exist": vrel,
            "create_folders": (f"{vrel}/2026", f"{vrel}/2026/03 2026"),
        }
    )
    scene.move = signed(scene.root, paid_move)
    scene.write(scene.bat)
    with open(scene.src, "rb"):
        log = scene.run()
    assert "	FAILED	" in log
    assert list((vf / "Some Vendor").iterdir()) == []
    assert "	MOVED	" in scene.run()  # free again: the same file now moves
    assert (vf / "Some Vendor" / "2026" / "03 2026" / scene.name).exists()


@WIN
def test_a_file_changed_since_the_plan_is_skipped(tmp_path):
    scene = Scene(tmp_path)
    scene.src.write_bytes(b"scene pdf, now stamped by somebody")
    log = scene.run()
    assert "\tSKIPPED\t" in log and "file changed since the plan" in log
    assert scene.src.read_bytes() == b"scene pdf, now stamped by somebody"
    assert not scene.dst.exists()


@WIN
def test_same_size_but_a_new_time_is_also_a_change(tmp_path):
    scene = Scene(tmp_path)
    st = os.stat(scene.src)
    os.utime(scene.src, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
    assert "file changed since the plan" in scene.run()
    assert scene.src.exists() and not scene.dst.exists()


@WIN
def test_a_move_without_a_recorded_size_and_time_is_refused(tmp_path):
    scene = Scene(tmp_path, signature=False)
    log = scene.run()
    assert "\tSKIPPED\t" in log and "not recorded" in log
    assert scene.src.exists() and not scene.dst.exists()
