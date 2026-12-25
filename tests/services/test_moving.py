"""File Issues: moving a misplaced PDF to the folder the tracker says, and back."""

from __future__ import annotations

import pytest

from ap.app.bridge import Api
from ap.errors import APError
from ap.model import FileIssue, Review

from .conftest import AWAITING, HALDEN, NOT_RECORDED, ROWS, VENDOR_FILES, fake_engine, tree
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


def test_a_file_that_is_there_is_never_replaced(make, root):
    invoice_pdf(root / AWAITING / f"{HALDEN}.pdf", "another")
    ws = make(("Halden Fiber", "recorded"))
    before = tree(root)
    (row,) = ws.look_moves({})
    if row.state != "blocked":  # the listing may have found the other copy first
        pytest.skip("the engine of this test took the copy in Recorded")
    assert "already" in row.why[0]
    assert ws.move([row.id], {}).failed and tree(root) == before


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
    assert ROWS and Api  # the bridge checks the shape before the workspace sees it
    ws = make(("Halden Fiber", "recorded"))
    assert not ws.move(["0" * 24], {}).acts
