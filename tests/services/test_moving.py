"""File Issues: moving a misplaced PDF to the folder the tracker says, and back."""

from __future__ import annotations

import pytest

from ap.engine.audit import KINDS, audit_pdfs
from ap.engine.loading import load_tracker
from ap.errors import APError
from ap.model import FileIssue, Review
from ap.sap_numbers import named

from .conftest import (
    AWAITING,
    HALDEN,
    NOT_RECORDED,
    VENDOR_FILES,
    d,
    fake_engine,
    save_tracker,
    tree,
)
from .test_sap_numbers import invoice_pdf, place  # noqa: F401

STAGES = {
    "pending": "Not Recorded In SAP",
    "recorded": "Awaiting Payment",
    "paid": "Vendors' Files, the Halden Fiber folder",
}


@pytest.fixture
def make(place, make_ws, root):  # noqa: F811
    """A world whose engine finds these PDFs misplaced: [(vendor, to)]."""

    def world(*some):
        def engine(inp, progress) -> Review:
            review = fake_engine(inp, progress)
            files = []
            for vendor, to in some:
                row = next(i for i in review.invoices if i.vendor == vendor)
                pdf = next(p for p in inp.pdfs if vendor in p.rel)
                row.file_id = pdf.id
                files.append(FileIssue(
                    key=f"{row.id}|FILE|{to}", invoice_id=row.id, kind="move", severity="high",
                    title="Wrong Folder", found="", what_to_do="", file_id=pdf.id,
                    correct=f"{row.company}, {STAGES[to]}\n{pdf.rel}", correct_folder="x",
                ))  # fmt: skip
            return review.model_copy(update={"files": files})

        ws = make_ws(engine=engine)
        ws.refresh_now()
        return ws

    return world


def test_it_moves_and_comes_back(make, root):
    ws = make(("Halden Fiber", "recorded"))
    before = tree(root)
    (row,) = ws.look_moves({})
    assert row.state == "ready" and row.goes == "1391 Recorded" and tree(root) == before
    done = ws.move([row.id], {})
    old, new = root / NOT_RECORDED / f"{HALDEN}.pdf", root / AWAITING / f"{HALDEN}.pdf"
    assert not old.exists() and new.exists() and not done.failed
    assert ws.snapshot().files == [] and done.acts[0].kind == "move"
    assert ws.pdf_path(ws.invoice(done.acts[0].undo["files"][0]["invoice"]).file_id) == new
    assert not ws.snapshot().recorded and not ws.snapshot().paid  # nobody recorded anything
    ws.activity.undo(done.acts[0].id)
    assert old.exists() and not new.exists() and len(ws.snapshot().files) == 1


def test_to_another_company(make, root, place):  # noqa: F811
    wrong = place["tech"] / NOT_RECORDED / f"{HALDEN}.pdf"
    wrong.parent.mkdir(parents=True, exist_ok=True)
    (root / NOT_RECORDED / f"{HALDEN}.pdf").rename(wrong)
    ws = make(("Halden Fiber", "pending"))
    (row,) = ws.look_moves({})
    ws.move([row.id], {})
    assert (root / NOT_RECORDED / f"{HALDEN}.pdf").exists() and not wrong.exists()


def test_paid_goes_to_the_vendors_month_after_a_look(make, root):
    ws = make(("Halden Fiber", "paid"))
    (row,) = ws.look_moves({})
    assert row.state == "check" and "no SAP invoice number" in row.why[0] and row.folders
    assert row.goes == "1391 Paid\\Halden Fiber\\2026\\12 2026"
    (root / VENDOR_FILES / "Visa").mkdir()
    (other,) = ws.look_moves({row.key: "Visa"})
    assert "Visa" in other.goes and other.id != row.id
    ws.move([other.id], {row.key: "Visa"})
    assert list((root / VENDOR_FILES / "Visa").rglob("*.pdf"))


def test_a_number_on_it_starts_a_question(make, root):
    invoice_pdf(root / NOT_RECORDED / f"{HALDEN}.pdf", "77120", stamp=("5599000412", ""))
    ws = make(("Halden Fiber", "pending"))
    # it is in Pending: as if the tracker went back while it stood in Recorded
    (root / NOT_RECORDED / f"{HALDEN}.pdf").rename(root / AWAITING / f"{HALDEN}.pdf")
    ws.refresh_now()
    (row,) = ws.look_moves({})
    assert row.state == "check" and "may be recorded already" in row.why[0]


def test_what_changed_since_is_left_alone(make, root):
    ws = make(("Halden Fiber", "recorded"))
    (row,) = ws.look_moves({})
    invoice_pdf(root / NOT_RECORDED / f"{HALDEN}.pdf", "somebody changed it")
    before = tree(root)
    done = ws.move([row.id], {})
    assert not done.acts and "changed since" in done.failed[0] and tree(root) == before


def test_no_history_no_move(make, root, monkeypatch):
    ws = make(("Halden Fiber", "recorded"))
    (row,) = ws.look_moves({})
    before = tree(root)

    def locked(change):
        raise APError("file_busy", "locked")

    monkeypatch.setattr(ws.activity.doc, "update", locked)
    with pytest.raises(APError):
        ws.move([row.id], {})
    assert tree(root) == before


def test_the_page_can_only_name_what_ap_showed(make):
    ws = make(("Halden Fiber", "recorded"))
    assert not ws.move(["0" * 24], {}).acts


# -- with the issues the engine really finds ------------------------------------------------------
BOTH = ("5599000412", "1599000077")


def audited(inp, progress) -> Review:
    review = fake_engine(inp, progress)
    found = audit_pdfs(load_tracker(inp.tracker), inp.pdfs, inp.pdf_folders, {}, inp.today)
    rows = {i.row: i for i in review.invoices}
    for i in review.invoices:
        pdf = found.by_row.get(i.row)
        i.file_id = pdf.id if pdf else ""
    files = [
        FileIssue(
            key=x.key, invoice_id=rows[x.row["_row"]].id if x.row else "", severity="high",
            kind=KINDS[x.label][0], title=KINDS[x.label][1], found=x.found, correct=x.correct,
            what_to_do=x.do, file_id=x.pdf.id if x.pdf else "", correct_folder=x.correct_folder,
            correct_name=x.correct_name,
        )
        for x in found.issues
    ]  # fmt: skip
    return review.model_copy(update={"files": files, "changes": []})


@pytest.fixture
def real(place, make_ws, root):  # noqa: F811
    def world(*rows):
        save_tracker(root / "2026 Accounts Payable.xlsx", list(rows))
        ws = make_ws(engine=audited)
        ws.refresh_now()
        return ws

    return world


def row(number, name, vendor="Halden Fiber", amount=55, recorded=None, paid=None, day=None):
    return [
        d(12, 2), "1391 - US", 900001, vendor, number, day or d(12, 1), "USD", amount, "P", "N/A",
        "N/A" if recorded else "No", paid or d(12, 20), recorded, paid, None, name,
    ]  # fmt: skip


def test_another_vendors_pdf_is_never_certain(real, root):
    invoice_pdf(root / AWAITING / "Zeta Power Inv. 1234567 12-1-2026 $55.00.pdf", "x")
    name = "Halden Fiber Inv. 1234567 12-10-2026 $999.00"
    ws = real(row(1234567, name, amount=999, day=d(12, 10)))
    (move,) = ws.look_moves({})
    why = " ".join(move.why)
    assert move.state == "check" and "vendor Zeta Power" in why and "amount 55.00" in why


def test_the_vendor_folder_is_the_trackers_or_a_question(real, root):
    invoice_pdf(root / AWAITING / "Zeta Inv. 1234567 12-1-2026 $55.00.pdf", "x", stamp=BOTH)
    (root / VENDOR_FILES / "Zeta").mkdir()
    name = "Halden Fiber Inv. 1234567 12-1-2026 $55.00"
    (move,) = real(row(1234567, name, recorded=d(12, 5), paid=d(12, 18))).look_moves({})
    assert move.state == "check" and "vendor Zeta" in " ".join(move.why)


def test_two_copies_in_the_wrong_folder_are_left(real, root):
    name = "Halden Fiber Inv. 88 1-1-2026 $55.00"
    for folder in (AWAITING, NOT_RECORDED):
        invoice_pdf(root / folder / f"{name}.pdf", folder, stamp=BOTH)
    ws = real(row(88, name, recorded=d(1, 5), paid=d(1, 20), day=d(1, 1)))
    before, moves = tree(root), ws.look_moves({})
    assert len(moves) == 2 and {m.state for m in moves} == {"blocked"}
    assert "2 PDFs of this invoice" in moves[0].why[0]
    assert not ws.move([m.id for m in moves], {}).acts and tree(root) == before


def test_cr_in_a_vendor(real, root):
    name = "Stone Cr. Partners Inv. 123456 12-1-2026 $55.00"
    invoice_pdf(root / AWAITING / f"{name}.pdf", "x", stamp=BOTH)
    for vendor in ("Stone", "Stone Cr. Partners"):
        (root / VENDOR_FILES / vendor).mkdir()
    ws = real(row(123456, name, "Stone Cr. Partners", recorded=d(12, 5), paid=d(12, 18)))
    (move,) = ws.look_moves({})
    assert move.state == "ready", move.why
    assert move.state == "ready" and move.goes == "1391 Paid\\Stone Cr. Partners\\2026\\12 2026"


def test_partly_paid_is_a_question(real, root):
    name = "Halden Fiber Inv. 1234567 12-1-2026 $55.00"
    invoice_pdf(root / AWAITING / f"{name}.pdf", "x", stamp=(*BOTH, ""))
    (move,) = real(row(1234567, name, recorded=d(12, 5), paid=d(12, 18))).look_moves({})
    assert move.state == "check" and "partly paid" in " ".join(move.why)


def test_another_vendors_folder_is_a_question(real, root):
    name = "Halden Fiber Inv. 1234567 12-1-2026 $55.00"
    folder = root / VENDOR_FILES / "Umbra Holdings" / "2026" / "12 2026"
    invoice_pdf(folder / f"{name}.pdf", "x", stamp=BOTH)
    other = "Umbra Holdings Inv. 5 12-1-2026 $5.00"
    ws = real(
        row(1234567, name, recorded=d(12, 5), paid=d(12, 18)),
        row(5, other, "Umbra Holdings", 5, recorded=d(12, 5), paid=d(12, 18)),
    )
    moves = ws.look_moves({})
    assert moves and all(m.state != "ready" for m in moves)


def test_changed_just_before_the_move(make, root, monkeypatch):
    ws = make(("Halden Fiber", "recorded"))
    (move,) = ws.look_moves({})
    old, write = root / NOT_RECORDED / f"{HALDEN}.pdf", ws.activity.add_all

    def swapped(*a, **k):
        acts = write(*a, **k)
        invoice_pdf(old, "somebody changed it")
        return acts

    monkeypatch.setattr(ws.activity, "add_all", swapped)
    done = ws.move([move.id], {})
    assert not done.moved and "changed" in done.failed[0] and old.exists()
    assert "half done" not in done.failed[0]


def test_a_name_that_is_taken_moves_nothing(make, root, monkeypatch):
    ws = make(("Halden Fiber", "recorded"))
    (move,) = ws.look_moves({})
    old, new = (root / f / f"{HALDEN}.pdf" for f in (NOT_RECORDED, AWAITING))
    write = ws.activity.add_all

    def meanwhile(*a, **k):
        acts = write(*a, **k)
        new.write_bytes(old.read_bytes())  # the same PDF, saved there by somebody
        return acts

    monkeypatch.setattr(ws.activity, "add_all", meanwhile)
    done = ws.move([move.id], {})
    assert not done.moved and old.exists() and "half done" not in done.failed[0]


def test_the_folder_of_the_name_in_the_tracker_is_a_question_too(real, root):
    name = "Zeta Inv. 1234567 12-1-2026 $55.00"  # the tracker's own File Name says Zeta
    invoice_pdf(root / AWAITING / f"{name}.pdf", "x", stamp=BOTH)
    (root / VENDOR_FILES / "Zeta").mkdir()
    (move,) = real(row(1234567, name, recorded=d(12, 5), paid=d(12, 18))).look_moves({})
    assert move.state == "check" and "vendor Zeta" in move.why[0]


def test_one_pdf_for_an_invoice_entered_twice(real, root):
    name = "Halden Fiber Inv. 1234567 12-1-2026 $55.00"
    invoice_pdf(root / AWAITING / f"{name}.pdf", "x")
    moves = real(row(1234567, name), row(1234567, name)).look_moves({})
    assert moves and {m.state for m in moves} == {"blocked"}
    assert all("more than once" in m.why[0] for m in moves)


def test_the_vendor_in_a_name():
    for name, vendor, number in (
        ("Stone Cr. Partners Cr. 77 12-1-2026 $5.00.pdf", "Stone Cr. Partners", "77"),
        ("Stone Cr. Partners Inv. 77 12-1-2026 $5.00.pdf", "Stone Cr. Partners", "77"),
        ("Halden Fiber Cr. no. 77 12-1-2026.pdf", "Halden Fiber", "77"),
        ("Halden Fiber Inv. INV 77 12-1-2026.pdf", "Halden Fiber", "INV 77"),
    ):
        said = named(name)
        assert (said.vendor, said.number) == (vendor, number)


def test_a_path_too_long_for_windows_stays(make, root, monkeypatch):
    ws = make(("Halden Fiber", "recorded"))
    monkeypatch.setattr("ap.moving.LONGEST", 60)
    before, (move,) = tree(root), ws.look_moves({})
    assert move.state == "blocked" and "too long" in move.why[0]
    assert not ws.move([move.id], {}).acts and tree(root) == before
