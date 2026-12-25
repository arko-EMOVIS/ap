"""GST and QST missing in the tracker: the rule, the PDFs, and the marks. All made up."""

from __future__ import annotations

import os
from datetime import date
from pathlib import Path

import pymupdf
import pytest

from ap.errors import APError
from ap.model import Invoice, Mark, Review, TaxCells
from ap.tax_review import NEWEST, Read, TaxWatch, check, check_done, no_tax_key, targets
from ap.taxes import Found, find
from ap.workspace import _later

from .conftest import NOT_RECORDED, NOW, TODAY, VENDOR_FILES

GOOD = "Fictional Vendor Ltd, invoice\nSubtotal 1,000.00\nGST 50.00\nQST 99.75\nTotal 1,149.75"
CREDIT = GOOD.replace("invoice", "credit memo")
NO_TAX = "Fictional Vendor Ltd, invoice for advice\nTotal 1,149.75"


def inv(number="A-1", amount=1149.75, gst=0.0, qst=0.0, *, stage="waiting_gr", vendor="900004",
        other=0.0, day=date(2026, 12, 1), tax=True, file=True) -> Invoice:  # fmt: skip
    return Invoice(
        id=f"{number}|{vendor}", row=int("".join(c for c in number if c.isdigit()) or 1) + 2,
        company="1320", vendor_id=vendor, vendor=f"Vendor {vendor}", number=number,
        invoice_date=day, received=day, currency="CAD", amount=amount,
        net=round(amount - (gst or 0) - (qst or 0), 2), requestor="Elena Voss", description="",
        prpo="No", gr="No", stage=stage, file_id=f"p{number}" if file else "",
        tax=TaxCells(gst=gst, qst=qst, other=other, gst_column="P", qst_column="Q")
        if tax else None,
    )  # fmt: skip


def run(*rows, texts=None, marks=None, **read):
    known = Read(found={f"{k}|900004": find(t) for k, t in (texts or {}).items()}, **read)
    return check(list(rows), known, marks or {})


def said(out):
    return [(c.field, c.now, c.to, c.sure) for c in out.changes]


def test_both_missing_and_the_pdf_has_them():
    out = run(inv(), texts={"A-1": GOOD})
    assert said(out) == [("GST", "", "50.00", True), ("QST", "", "99.75", True)]
    one, two = out.changes
    assert (one.title, one.column, two.column, one.row) == ("GST Missing", "P", "Q", 3)
    assert one.why == two.why == (
        "The PDF shows GST of CAD$50.00 and QST of CAD$99.75. The tracker has neither."
    )
    assert [(c.label, c.invoice, c.sap, c.result) for c in one.checks] == [
        ("GST", "CAD$50.00", "Empty", "wrong"), ("QST", "CAD$99.75", "Empty", "wrong"),
        ("Total", "CAD$1,149.75", "CAD$1,149.75", "ok"),
    ]  # fmt: skip


def test_one_of_the_two_missing():
    assert said(run(inv(gst=50.0), texts={"A-1": GOOD})) == [("QST", "", "99.75", True)]
    assert said(run(inv(qst=99.75), texts={"A-1": GOOD})) == [("GST", "", "50.00", True)]


def test_an_amount_that_differs_by_more_than_two_cents():
    assert said(run(inv(gst=50.02, qst=99.75), texts={"A-1": GOOD})) == []
    assert said(run(inv(gst=50.03, qst=99.75), texts={"A-1": GOOD})) == [
        ("GST", "50.03", "50.00", True)
    ]


def test_a_credit_memo_gets_amounts_below_zero():
    out = run(inv(amount=-1149.75), texts={"A-1": CREDIT})
    assert said(out) == [("GST", "", "-50.00", True), ("QST", "", "-99.75", True)]
    assert said(run(inv(amount=-1149.75, gst=-50.0, qst=-99.75), texts={"A-1": CREDIT})) == []


def test_amounts_that_do_not_add_up_are_a_suggestion():
    out = run(inv(amount=1200.0), texts={"A-1": GOOD})
    assert said(out) == [("GST", "", "50.00", False), ("QST", "", "99.75", False)]
    assert "Check it" in out.changes[0].why
    # and say nothing about a row whose own taxes are at their rates
    assert said(run(inv(amount=2299.5, gst=100.0, qst=199.5), texts={"A-1": GOOD})) == []


def test_no_pdf_text_but_the_vendors_other_invoices_have_tax():
    others = [inv(f"B-{n}", gst=50.0, qst=99.75, stage="paid") for n in range(3)]
    scan = Read(found={"A-1|900004": Found(scan=True)})
    out = check([inv(), *others], scan, {})
    assert said(out) == [("GST", "", "", False)]
    assert out.changes[0].title == "GST and QST Missing"
    assert out.changes[0].why == (
        "The PDF is a scan, so AP cannot read the tax. This vendor's other invoices have it."
    )
    # one of the two: only QST is missing, and this vendor has it
    assert said(check([inv(gst=50.0), *others], scan, {})) == [("QST", "", "", False)]


def test_a_vendor_that_charges_no_tax_is_left_alone():
    others = [inv(f"B-{n}", stage="paid") for n in range(3)]
    odd = inv("B-9", gst=50.0, qst=99.75, stage="paid")
    for text in (NO_TAX, "Named only: GST No. 123456789 RT0001, thank you for your business"):
        out = run(inv(), *others, odd, texts={"A-1": text})
        assert (out.changes, out.recorded) == ([], [])


def test_a_new_vendor_whose_pdf_cannot_be_read():
    """Nothing to tell from: no change, but the invoice says so before it is recorded."""
    out = check([inv()], Read(found={"A-1|900004": Found(scan=True)}), {})
    assert out.changes == []
    assert out.notes == {"A-1|900004": "The PDF is a scan, so AP cannot read the tax."}
    # the PDF names GST: that is something to look at
    named = "Named only: GST No. 123456789 RT0001, thank you for your business"
    assert said(run(inv(), texts={"A-1": named})) == [("GST", "", "", False)]


def test_hst_is_for_the_person_to_place():
    text = "Fictional Vendor Ltd, Ontario\nSubtotal 1,000.00\nHST 13% 130.00\nTotal 1,130.00"
    out = run(inv(amount=1130.0), texts={"A-1": text})
    assert said(out) == [("GST", "", "130.00", False)]
    assert out.changes[0].title == "HST on the Invoice"
    for entered in ({"gst": 130.0}, {"other": 130.0}):
        assert run(inv(amount=1130.0, **entered), texts={"A-1": text}).changes == []


def test_a_cell_that_cannot_be_read_or_a_pdf_not_read_yet_says_nothing():
    assert run(inv(gst=None), texts={"A-1": GOOD}).changes == []
    assert run(inv(), waiting={"A-1|900004"}).changes == []
    assert run(inv(tax=False), texts={"A-1": GOOD}).changes == []


def test_a_tax_the_pdf_does_not_have():
    text = "Fictional Vendor Ltd\nSubtotal 1,000.00\nGST 50.00\nTotal 1,050.00"
    out = run(inv(amount=1050.0, gst=50.0, qst=99.75), texts={"A-1": text})
    assert said(out) == [("QST", "99.75", "0.00", False)]


def test_hst_on_a_part_that_is_already_in_the_tax_column():
    text = "Fictional Vendor Ltd\nSubtotal 1,200.00\nGST/HST {}130.00\nTotal 1,330.00"
    for rate in ("13% ", ""):
        t = {"A-1": text.format(rate)}
        assert run(inv(amount=1330.0, other=130.0), texts=t).changes == []
        out = run(inv(amount=1330.0), texts=t)
        assert said(out) == [("GST", "", "130.00", False)]
        assert out.changes[0].title == "HST on the Invoice"


def test_a_correct_tracker_is_never_told_to_take_a_part_or_nothing():
    parts = ("Fictional Vendor Ltd\nServices 1,000.00\nGST 50.00\nQST 99.75\nBooks 400.00\n"
             "GST 20.00\nTotal 1,569.75")  # fmt: skip
    assert run(inv(amount=1569.75, gst=70.0, qst=99.75), texts={"A-1": parts}).changes == []
    others = [inv(f"B-{n}", gst=50.0, qst=99.75, stage="paid") for n in range(3)]
    for line in ("Taxes 149.75", "Taxes included", "Sales tax 149.75"):
        t = {"A-1": f"Fictional Vendor Ltd\nSubtotal 1,000.00\n{line}\nTotal 1,149.75"}
        assert run(inv(gst=50.0, qst=99.75), *others, texts=t).changes == []
        assert said(run(inv(), *others, texts=t)) == [("GST", "", "", False)]


def test_one_tax_read_and_the_other_only_named():
    others = [inv(f"B-{n}", gst=50.0, qst=99.75, stage="paid") for n in range(3)]
    t = {"A-1": "Fictional Vendor Ltd\nGST 50.00\nQST 99\nTotal 1,149.75"}
    look = ("QST", "", "", False)
    out = run(inv(gst=50.0), *others, texts=t)
    assert said(out) == [look]
    assert out.changes[0].why == (
        "The PDF names QST, but AP cannot read the amount. This vendor's other invoices have it."
    )
    assert said(run(inv(), *others, texts=t)) == [("GST", "", "50.00", False), look]
    assert run(inv(gst=50.0, qst=99.75), *others, texts=t).changes == []
    only = [inv(f"B-{n}", gst=50.0, stage="paid") for n in range(3)]
    assert run(inv(gst=50.0), *only, texts=t).changes == []
    t = {"A-1": "Fictional Vendor Ltd\nGST 50\nQST 99.75\nTotal 1,149.75"}
    assert said(run(inv(qst=99.75), *others, texts=t)) == [("GST", "", "", False)]


def test_two_rows_alike_have_a_mark_each():
    a, b = inv(), inv()
    b.id, b.row = "A-1|900004|2", 9
    known = Read(found={a.id: find(GOOD), b.id: find(GOOD)})
    keys = [c.key for c in check([a, b], known, {}).changes]
    assert len(set(keys)) == 4
    # the first one is entered: the second keeps its own key
    a.tax.gst, a.tax.qst = 50.0, 99.75
    assert [c.key for c in check([a, b], known, {}).changes] == keys[2:]
    # and it is the second that is checked once it is entered
    marks = {keys[2]: mark("done")}
    a.tax.gst, b.tax.gst = 0.0, 50.0
    out = check([a, b], known, marks)
    assert [c.ok for c in check_done([a, b], out.changes, marks, TODAY)] == [True]


def test_recorded_invoices_are_listed_apart_and_never_as_a_change():
    out = run(inv(stage="to_pay"), inv("A-2", gst=50.0, stage="paid", qst=99.75),
              texts={"A-1": GOOD})  # fmt: skip
    assert out.changes == []
    (one,) = out.recorded
    assert (one.invoice_id, one.field) == ("A-1|900004", "GST")
    assert one.text == "GST CAD$50.00 and QST CAD$99.75 on the PDF"
    # what only differs is not listed
    assert run(inv(gst=51.0, qst=99.75, stage="paid"), texts={"A-1": GOOD}).recorded == []


def mark(status, note=""):
    return Mark(status=status, note=note, at=NOW)


def test_no_gst_or_qst_for_a_vendor():
    row = inv()
    key = no_tax_key(row)
    assert key == "|900004|TAX|1320"
    out = run(row, texts={"A-1": GOOD}, marks={key: mark("wrong")})
    assert (out.changes, out.recorded, out.notes) == ([], [], {})
    # an amount that is there and wrong is still said
    out = run(inv(gst=1.0, qst=99.75), texts={"A-1": GOOD}, marks={key: mark("wrong")})
    assert said(out) == [("GST", "1.00", "50.00", True)]


def test_the_key_changes_only_with_the_row_or_the_pdf():
    first = run(inv(), texts={"A-1": GOOD}).changes[0].key
    assert first.startswith("A-1|900004|GST|50.00(")
    assert run(inv(), texts={"A-1": GOOD + "\nSAP 5500000001"}).changes[0].key == first
    assert run(inv(amount=1149.76), texts={"A-1": GOOD}).changes[0].key != first


def test_done_is_checked_against_the_tracker():
    before = run(inv(), texts={"A-1": GOOD}).changes
    marks = {c.key: mark("done") for c in before}
    day = date(2026, 12, 23)
    late = check_done([inv()], before, marks, day)
    assert [(c.ok, c.detail) for c in late] == [
        (False, "The tracker's GST is blank."), (False, "The tracker's QST is blank.")
    ]  # fmt: skip
    fixed = inv(gst=50.0, qst=99.75)
    now = run(fixed, texts={"A-1": GOOD}).changes
    assert now == []
    assert [c.ok for c in check_done([fixed], now, marks, day)] == [True, True]
    # another amount was typed: the new item says so, the old one is not repeated
    other = inv(gst=5.0, qst=99.75)
    now = run(other, texts={"A-1": GOOD}).changes
    assert [c.ok for c in check_done([other], now, marks, day)] == [True]


def test_which_pdfs_are_read():
    old = [inv(f"B-{n}", stage="paid", day=date(2026, 1, n)) for n in range(1, 7)]
    got = targets([*old, inv(), inv("A-2", file=False), inv("A-3", stage="na")])
    assert [i.number for i in got] == ["A-1", "B-6", "B-5", "B-4"]
    assert len(got) == 1 + NEWEST


# -- the PDFs --------------------------------------------------------------------------
def make_pdf(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with pymupdf.open() as doc:
        page = doc.new_page()
        for n, line in enumerate(text.split("\n")):
            label, _, amount = line.rpartition(" ")
            page.insert_text((50, 60 + 20 * n), label)
            page.insert_text((450, 60 + 20 * n), amount)
        doc.save(path)
    return path


@pytest.fixture
def watch(make_ws, root):
    ws = make_ws()
    folder = root / NOT_RECORDED
    paths, seen, naps = {}, [], []

    def pdf_path(file_id):
        if file_id not in paths:
            raise APError("pdf_missing", "not there")
        return paths[file_id]

    def make():
        w = TaxWatch(ws.area, ws.cache / "taxes.json", pdf_path, today=lambda: TODAY,
                     emit=lambda *a: seen.append(a), sleep=naps.append)  # fmt: skip
        w.paths, w.folder, w.seen, w.make = paths, folder, seen, make
        return w

    return make()


def test_a_pdf_is_read_once_and_only_read(watch, monkeypatch):
    path = watch.paths["pA-1"] = make_pdf(watch.folder / "a.pdf", GOOD)
    before = (path.read_bytes(), path.stat().st_mtime_ns)
    assert watch.known([inv()]).waiting == {"A-1|900004"}
    assert watch.read_now([inv()]) is True
    assert said(check([inv()], watch.known([inv()]), {})) == [
        ("GST", "", "50.00", True), ("QST", "", "99.75", True)
    ]  # fmt: skip
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before

    again = watch.make()  # the next start of AP
    monkeypatch.setattr("ap.tax_review.pdf_text", lambda data: pytest.fail("read twice"))
    assert len(again.known([inv()]).found) == 1
    assert again.read_now([inv()]) is False
    # filed in another folder: still the same PDF
    moved = path.with_name("Filed") / path.name
    moved.parent.mkdir()
    watch.paths["pA-1"] = path.rename(moved)
    assert again.read_now([inv()]) is False


def test_a_pdf_that_changed_is_read_again(watch):
    path = watch.paths["pA-1"] = make_pdf(watch.folder / "a.pdf", GOOD)
    watch.read_now([inv()])
    make_pdf(path, GOOD.replace("50.00", "55.00"))
    os.utime(path, ns=(1, 1))
    assert watch.read_now([inv()]) is True
    assert watch.known([inv()]).found["A-1|900004"].amounts["gst"] == [[55.0]]


def test_one_pdf_that_fails_does_not_stop_the_others(watch, monkeypatch):
    import ap.tax_review as tr

    watch.paths["pA-1"] = make_pdf(watch.folder / "a.pdf", GOOD.replace("Fictional", "Boom"))
    watch.paths["pA-2"] = make_pdf(watch.folder / "b.pdf", GOOD.replace("50.00", "9" * 400 + ".00"))
    watch.paths["pA-3"] = make_pdf(watch.folder / "c.pdf", GOOD)
    good = tr.find
    monkeypatch.setattr(tr, "find", lambda t: 1 / 0 if "Boom" in t else good(t))
    rows = [inv(), inv("A-2"), inv("A-3")]
    watch.read_now(rows)
    found = watch.known(rows).found
    assert found["A-1|900004"].damaged
    assert "gst" not in found["A-2|900004"].amounts
    assert found["A-3|900004"].amounts["gst"] == [[50.0]]


def test_a_scan_and_a_damaged_pdf(watch):
    with pymupdf.open() as doc:
        doc.new_page().draw_rect((10, 10, 90, 90))
        watch.folder.mkdir(exist_ok=True)
        doc.save(watch.folder / "scan.pdf")
    watch.paths["pA-1"] = watch.folder / "scan.pdf"
    watch.paths["pA-2"] = watch.folder / "bad.pdf"
    watch.paths["pA-2"].write_bytes(b"not a pdf at all")
    rows = [inv(), inv("A-2")]
    watch.read_now(rows)
    found = watch.known(rows).found
    assert (found["A-1|900004"].scan, found["A-2|900004"].damaged) == (True, True)


def test_a_locked_pdf_is_tried_again_then_named(watch, monkeypatch):
    from ap import tax_review

    watch.paths["pA-1"] = make_pdf(watch.folder / "a.pdf", GOOD)
    real, tries = tax_review.read_steady, []

    def locked(*a, **kw):
        tries.append(1)
        raise APError("busy", "The PDF is in use. Try again in a moment.")

    monkeypatch.setattr(tax_review, "read_steady", locked)
    watch.read_now([inv()])
    assert len(tries) == 2
    assert watch.known([inv()]).busy == {"A-1|900004": "The PDF is in use. Try again in a moment."}
    (note,) = watch.warnings([inv()])
    assert note.startswith("AP could not open the PDF to check GST and QST: Vendor 900004 A-1.")
    assert watch.warnings([inv(gst=50.0, qst=99.75)]) == []  # not needed: the tracker has both
    monkeypatch.setattr(tax_review, "read_steady", real)
    assert watch.read_now([inv()]) is True
    assert (watch.known([inv()]).busy, watch.warnings([inv()])) == ({}, [])


def test_a_damaged_cache_is_made_again(watch):
    watch.paths["pA-1"] = make_pdf(watch.folder / "a.pdf", GOOD)
    watch.read_now([inv()])
    watch.path.write_text('{"rules": 1, "pdfs": [')
    assert watch.make().known([inv()]).waiting == {"A-1|900004"}


# -- in the app ----------------------------------------------------------------------
@pytest.fixture
def ws(make_ws, root):
    """Two open invoices of one vendor without tax, one of them paid long ago."""
    rows = [inv(), inv("A-2", stage="paid"), inv("A-3", 1149.75, 50.0, 99.75)]
    general = root.parent.parent
    folder = next(general.glob("1320*")) / "Accounts Payable"
    make_pdf(folder / NOT_RECORDED / "A-1.pdf", GOOD)
    make_pdf(folder / VENDOR_FILES / "Vendor 900004" / "Vendor 900004 Inv. A-2 12-1-2026 $1.pdf",
             GOOD)  # fmt: skip
    seen = []

    def engine(inp, progress):
        ids = {Path(p.rel).stem: p.id for p in inp.pdfs}
        return Review(invoices=[
            _later(i.model_copy(update={"file_id": ids.get(i.number, "")})) for i in rows
        ])  # fmt: skip

    out = make_ws(engine=engine, emit=lambda *a: seen.append(a))
    out.rows, out.seen = rows, seen
    out.refresh()
    assert out.wait(20) and out.taxes.wait(20)
    return out


def test_the_app_finds_them_after_its_own_result(ws):
    names = [n for n, _ in ws.seen]
    assert names.index("snapshot") < names.index("taxes")
    assert ws.seen[-1] == ("taxes", {"done": True, "changed": True})
    snap = ws.snapshot()
    assert [(c.invoice_id, c.field, c.to) for c in snap.changes] == [
        ("A-1|900004", "GST", "50.00"), ("A-1|900004", "QST", "99.75"),
    ]  # fmt: skip
    assert [m.invoice_id for m in snap.tax.recorded] == ["A-2|900004"]
    assert snap.tax.reading is False


def test_marks_undo_and_history(ws):
    change = ws.snapshot().changes[0]
    ws.mark(change.key, "wrong", "")
    assert ws.activity.load()[0].text == "Dismissed: Vendor 900004 A-1: GST (blank) to 50.00"
    assert ws.snapshot().marks[change.key].status == "wrong"

    _, act = ws.mark(change.no_tax_key, "wrong", "")
    assert act.text == "No GST or QST: Vendor 900004"
    snap = ws.snapshot()
    assert (snap.changes, snap.tax.recorded) == ([], [])
    ws.activity.undo(act.id)
    assert len(ws.snapshot().changes) == 2


def test_done_leaves_when_the_tracker_has_the_value(ws):
    for c in ws.snapshot().changes:
        ws.mark(c.key, "done", "")
    late = ws.refresh_now()
    assert [c.ok for c in late.checked] == [False, False]
    ws.rows[0] = inv(gst=50.0, qst=99.75)
    ws.refresh_now()
    snap = ws.snapshot()
    assert (snap.changes, [c.ok for c in snap.checked]) == ([], [True, True])


def test_reminders_do_not_take_a_missing_tax_for_a_gr(ws):
    (person,) = ws.reminders().people
    assert not any(r.update or r.warning for r in person.rows)


def test_a_missing_tax_shows_for_an_invoice_that_waits_for_its_vendor(ws):
    """Its marks count once the vendor has an ID; what a person is asked for stays the vendor."""
    ws.rows[0] = inv(stage="vendor_setup", vendor="")
    ws.refresh()
    assert ws.wait(20) and ws.taxes.wait(20)
    snap = ws.snapshot()
    assert [(c.key.rpartition("(")[0], c.field, c.to, c.sure) for c in snap.changes] == [
        ("A-1||GST|50.00", "GST", "50.00", True), ("A-1||QST|99.75", "QST", "99.75", True),
    ]  # fmt: skip
    (row,) = [r for p in ws.reminders().people for r in p.rows if r.invoice_id == "A-1|"]
    assert (row.missing, row.update, row.warning) == ("VENDOR", False, "")
    ws.mark(snap.changes[0].key, "wrong", "")
    ws.rows[0] = inv().model_copy(update={"vendor": ws.rows[0].vendor})
    ws.refresh_now()
    assert {k[:14]: m.status for k, m in ws.current_marks().items()} == {"A-1|900004|GST": "wrong"}
