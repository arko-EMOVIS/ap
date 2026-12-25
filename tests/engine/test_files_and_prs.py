"""The PDF check, and the PRs to convert."""

import datetime as dt

import pytest

from .world import TODAY, invoice

ROOT = "C:/AP/1391 - Emovis US"
OPEN = f"{ROOT}/Not Recorded in SAP"
WAIT = f"{ROOT}/Awaiting Payment"
PAID = f"{ROOT}/Vendors' Files (Invoices & Payments)"
NAME = "Halden Fiber Inv. 77120 12-01-2026 $3,960.00"


def test_pdf_in_its_place(world):
    world.inv("77120", 3960, file=NAME)
    world.pdf(OPEN, NAME + ".pdf")
    rev = world.run()
    assert rev.files == []
    assert invoice(rev, "77120").file_id == "f1"


def test_pdf_missing(world):
    world.inv("77120", 3960, file=NAME)
    world.pdf(OPEN, "Tessera Print Inv. 5 12-01-2026 $1.00.pdf")
    assert ("missing", "77120|500101") in [(f.kind, f.invoice_id) for f in world.run().files]


def test_recorded_invoice_still_in_not_recorded(world):
    world.inv("77120", 3960, "N/A", "N/A", recorded=TODAY - dt.timedelta(days=3), file=NAME)
    world.pdf(OPEN, NAME + ".pdf")
    world.pdf(WAIT, "Tessera Print Inv. 5 12-01-2026 $1.00.pdf")
    f = next(f for f in world.run().files if f.invoice_id)
    assert (f.kind, f.title, f.file_id) == ("move", "Wrong Folder", "f1")
    assert "Awaiting Payment" in f.correct_folder


def test_pdf_with_another_name(world):
    world.inv("77120", 3960, file=NAME)
    world.pdf(OPEN, "Halden Fiber Inv. 77120 12-02-2026 $3,960.00.pdf")
    f = next(f for f in world.run().files if f.invoice_id)
    assert (f.kind, f.correct_name.removesuffix(".pdf")) == ("rename", NAME)


def test_file_marked_wrong_is_hidden_and_done_is_checked(world):
    world.inv("77120", 3960, file=NAME)
    world.pdf(OPEN, "Halden Fiber Inv. 77120 12-02-2026 $3,960.00.pdf")
    key = next(f.key for f in world.run().files if f.invoice_id)
    world.mark(key, "done")
    (c,) = world.run().checked
    assert (c.kind, c.ok) == ("file", False)
    world.mark(key, "wrong")
    assert key not in [f.key for f in world.run().files]


def test_no_folders_no_file_issues(world):
    world.inv("77120", 3960, file=NAME)
    assert world.run().files == []


@pytest.mark.parametrize(
    ("more", "said"),
    [
        ({}, ""),
        ({"vendor": None}, "No vendor yet"),
        ({"wbs": "1391-100200"}, "closed WBS"),
    ],
)
def test_approved_pr_without_a_po(world, more, said):
    world.setup.closed_wbs = ["1391-100"]
    world.pr(2000111222, 900, **more)
    world.inv("77120", 900, "PR 2000111222")
    (p,) = [p for p in world.run().prs if p.to_convert]
    assert (p.number, p.value, p.invoice_ids) == ("2000111222", 900, ["77120|500101"])
    assert said in p.note


def test_pr_waiting_for_approval_is_listed_but_not_to_convert(world):
    world.pr(2000111222, 900, status="Awaiting Approval")
    world.inv("77120", 900, "PR 2000111222")
    rev = world.run()
    assert [(p.approved, p.to_convert) for p in rev.prs] == [(False, False)]
    assert invoice(rev, "77120").stage == "approval"


def test_news_since_the_last_run(world):
    world.po(4500111222, 5000, received=3960)
    world.gr(4500111222, 3960, day=TODAY)
    world.inv("77120", 3960, "4500111222")
    world.inv("77121", 10, "No")
    old = {
        "row": 2, "status": "Pending", "vendor": "Halden Fiber", "invoice": "77120",
        "amount": 3960, "cur_prpo": "4500111222", "cur_gr": "No", "sap_prpo": "4500111222",
        "sap_gr": "No", "flags": ["No GR"],
    }  # fmt: skip
    world.state = {"run_date": "2026-12-17", "rows": [old]}
    assert [(n.kind, n.invoice_id) for n in world.run().news] == [
        ("new_invoice", "77121|500101"),
        ("sap", "77120|500101"),
    ]


def test_a_credit_memo_may_say_cr_or_inv():
    from ap.engine.audit import _name_diffs

    old, new = "Halden Fiber Inv. 7 12-1-2026 $5.00.pdf", "Halden Fiber Cr. 7 12-1-2026 $5.00.pdf"
    assert _name_diffs(new, old) == _name_diffs(old, new) == []
    assert _name_diffs(new.replace(" 7 ", " 8 "), old)
