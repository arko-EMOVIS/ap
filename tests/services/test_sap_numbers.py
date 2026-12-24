"""SAP Numbers: reading the pasted lines, choosing the PDFs, stamping, moving and undoing."""

from __future__ import annotations

import shutil
from pathlib import Path

import pymupdf
import pytest

from ap import fillsign, stamping
from ap.app.bridge import Api
from ap.errors import APError
from ap.io.invoice_pdfs import InvoicePdfs, digest
from ap.sap_lines import PaidLine, RecordedLine, read_lines
from ap.sap_numbers import amount_on, on_the_pdf

from .conftest import (
    AWAITING,
    HALDEN,
    NOT_RECORDED,
    ORCHARD,
    ROWS,
    TESSERA,
    VENDOR_FILES,
    d,
    save_tracker,
    tree,
)

HALDEN_LINE = "5599000412\tRE\t12/01/2026\tHalden Fiber Inv. 77120\t1,200.00-"
ORCHARD_LINE = "5599000413\tRE\t11/02/2026\tOrchard Staffing Inv. OS-9"
HALDEN_PAID = "1599000077\t12/18/2026\t1,200.00-\tPayment to Halden Fiber"


def invoice_pdf(path: Path, *words: str, stamp=()) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    for n, text in enumerate(words):
        page.insert_text((54, 120 + 20 * n), text)
    data = doc.tobytes()
    if stamp:
        data = fillsign.write(data, stamp, path.parent / "scratch")
        (path.parent / "scratch").rmdir()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return data


def numbers(path: Path) -> tuple[str, ...]:
    return fillsign.look(path.read_bytes()).stamp.numbers


@pytest.fixture
def place(root, monkeypatch):
    """The folders by the short names people use."""
    for module in ("ap.sap_numbers", "ap.io.invoice_pdfs"):  # the tests' own folders are deep
        monkeypatch.setattr(f"{module}.LONGEST", 1000)
    tech = root.parent.parent / "1279 - Tech" / "Accounts Payable"
    invoice_pdf(root / NOT_RECORDED / f"{HALDEN}.pdf", "Halden Fiber", "77120", "$1,200.00")
    invoice_pdf(tech / AWAITING / f"{ORCHARD}.pdf", "Orchard Staffing", "OS-9", "$300.00")
    (root / VENDOR_FILES / "Halden Fiber" / "2026" / "11 2026").mkdir(parents=True)
    return {"root": root, "tech": tech}


def paid_tracker(root, when=(12, 18), **changes) -> None:
    rows = [list(r) for r in ROWS]
    rows[0][13] = d(*when)
    for column, value in changes.items():
        rows[0][int(column[1:])] = value
    save_tracker(root / "2026 Accounts Payable.xlsx", rows)


@pytest.fixture
def ready(place, make_ws):
    def make():
        ws = make_ws()
        ws.refresh_now()
        return ws

    return make


def only(plan):
    assert len(plan.rows) == 1, plan
    return plan.rows[0]


# -- the pasted lines ---------------------------------------------------------------------------


def test_the_lines_are_read_as_sap_gives_them():
    found, unread = read_lines(
        "DocumentNo\tType\tDoc. Date\tText\n"
        "5599000412\tRE\t12/21/2026\tHarbor Telecom Inv. HT-90150\n"
        "12/22/2026\t3099000001\tFF\t12/21/2026\tBlue Inv Partners Inv. SOF-IMO 26-008"
        "\t9,887.85- USD\n"
        "\n"
        "1599000077\t12/18/2026\t899.00-\tPayment to Harbor Telecom\n"
        "1599000078\tRE\t12/18/2026\tHarbor Telecom Inv. HT-1\n"
        "5599000414\tRE\t13/45/2026\tHarbor Telecom Inv. HT-2\n"
        "call me about these"
    )
    one, two, paid = found
    assert isinstance(one, RecordedLine) and (one.vendor, one.invoice) == (
        "Harbor Telecom",
        "HT-90150",
    )
    assert (two.number, two.vendor, two.invoice, two.amount) == (
        "3099000001", "Blue Inv Partners", "SOF-IMO 26-008", 9887.85,
    )  # fmt: skip
    assert paid == PaidLine("1599000077", paid.day, "Harbor Telecom", 899.0)
    assert len(unread) == 3 and unread[-1] == "call me about these"


def test_what_is_printed_on_the_pdf():
    assert on_the_pdf("SOF-IMO 26-008", "No. SOF-IMO-26-008") and not on_the_pdf("5674", "15674")
    assert on_the_pdf("RENT-12-2026", "Rent for December 2026")
    assert not on_the_pdf("RENT-11-2026", "Rent for December 2026")
    assert amount_on(9887.85, "Total 9 887,85 $") and amount_on(6500, "Total $6,500")
    assert not amount_on(6500, "Total $6,500.25") and not amount_on(300, "$1,300.00")


# -- what goes where ------------------------------------------------------------------------------


def test_recorded_goes_to_recorded_and_undo_brings_it_back(place, ready, root):
    ws = ready()
    old = root / NOT_RECORDED / f"{HALDEN}.pdf"
    new = root / AWAITING / f"{HALDEN}.pdf"
    was, before = old.read_bytes(), tree(root.parent.parent)
    row = only(ws.stamp_look(HALDEN_LINE))
    assert (row.state, row.goes, row.moves) == ("ready", "1391 Recorded", True)
    assert row.lines == ["SAP 5599000412", "SAP "] and row.why == []
    name, shown = ws.pdf(row.file_id)
    assert name == old.name and fillsign.look(shown).stamp.numbers == ("5599000412", "")
    assert tree(root.parent.parent) == before  # looking changes nothing

    done = ws.stamp(HALDEN_LINE, [row.id])
    assert done.ids == [row.id] and not done.failed
    assert not old.exists() and new.read_bytes()[: len(was)] == was
    assert numbers(new) == ("5599000412", "")
    assert done.act.text == "Stamped and moved Halden Fiber 77120, SAP 5599000412"
    assert ws.pdf(ws.invoice("77120|900001").file_id)[1] == new.read_bytes()

    ws.activity.undo(done.act.id)
    assert old.read_bytes() == was and not new.exists()
    assert ws.pdf(ws.invoice("77120|900001").file_id)[1] == was


def test_recorded_and_paid_goes_to_the_vendors_month(place, ready, root):
    paid_tracker(root)
    ws = ready()
    row = only(ws.stamp_look(f"{HALDEN_LINE}\n{HALDEN_PAID}"))
    assert row.state == "ready" and row.goes == "1391 Paid\\Halden Fiber\\2026\\12 2026"
    assert row.given == ["5599000412", "1599000077"] and "month folder" in row.why[0]
    done = ws.stamp(f"{HALDEN_LINE}\n{HALDEN_PAID}", [row.id])
    filed = root / VENDOR_FILES / "Halden Fiber" / "2026" / "12 2026" / f"{HALDEN}.pdf"
    assert not done.failed and numbers(filed) == ("5599000412", "1599000077")
    again = only(ws.stamp_look(f"{HALDEN_LINE}\n{HALDEN_PAID}"))
    assert again.state == "done" and "already" in again.why[0]


def test_paid_but_not_recorded_stays_then_goes_all_the_way(place, ready, root):
    paid_tracker(root)
    ws = ready()
    pdf = root / NOT_RECORDED / f"{HALDEN}.pdf"
    row = only(ws.stamp_look(HALDEN_PAID))
    assert (row.state, row.goes, row.moves) == ("ready", "1391 Pending", False)
    ws.stamp(HALDEN_PAID, [row.id])
    assert numbers(pdf) == ("", "1599000077")
    row = only(ws.stamp_look(HALDEN_LINE))
    assert row.state == "ready" and row.goes.startswith("1391 Paid")
    assert row.lines == ["SAP 5599000412", "SAP 1599000077"]


def test_a_payment_fills_the_blank_line(place, ready, root):
    paid_tracker(root, when=(12, 16))
    pdf = root / AWAITING / f"{HALDEN}.pdf"
    (root / NOT_RECORDED / pdf.name).unlink()
    invoice_pdf(pdf, "77120", stamp=("5599000412", ""))
    row = only(ready().stamp_look(HALDEN_PAID))
    assert row.state == "check" and "few days off" in row.why[0]
    assert row.lines == ["SAP 5599000412", "SAP 1599000077"]
    invoice_pdf(pdf, "77120", stamp=("5599000412", "", ""))
    row = only(ready().stamp_look(HALDEN_PAID))
    assert row.state == "check" and row.goes == "1391 Recorded" and not row.moves
    assert any("partly paid" in w for w in row.why)


def test_one_payment_for_several_invoices(place, ready, root):
    rows = [list(r) for r in ROWS]
    rows[0][13] = d(12, 18)
    credit = [*rows[0]]
    credit[4], credit[7], credit[15] = "CR-1", -200, "Halden Fiber Inv. CR-1 12-2-2026 ($200.00)"
    save_tracker(root / "2026 Accounts Payable.xlsx", [*rows, credit])
    invoice_pdf(root / NOT_RECORDED / f"{credit[15]}.pdf", "CR-1")
    ws = ready()
    plan = ws.stamp_look("1599000077\t12/18/2026\t1,000.00-\tPayment to HALDEN FIBER, INC")
    assert [r.invoice for r in plan.rows] == ["77120", "CR-1"]
    assert all(r.state == "ready" for r in plan.rows)


@pytest.mark.parametrize(
    ("line", "state", "why"),
    [
        (HALDEN_LINE.replace("77120", "99999"), "blocked", "No PDF"),
        (HALDEN_LINE.replace("12/01", "12/02"), "check", "date"),
        (HALDEN_LINE.replace("Halden Fiber", "Marlow"), "check", "SAP says Marlow"),
        (HALDEN_LINE.replace("1,200.00", "1,250.00"), "check", "1,250.00"),
        (f"{HALDEN_LINE}\n{HALDEN_LINE.replace('412', '499')}", "blocked", "twice"),
        (f"{HALDEN_LINE}\n{ORCHARD_LINE.replace('413', '412')}", "blocked", "two invoices"),
        (HALDEN_PAID, "blocked", "Payment Date"),
    ],
)
def test_doubts_are_never_ready(place, ready, line, state, why):
    row = ready().stamp_look(line).rows[0]
    assert row.state == state and why in " ".join(row.why)


def orla(root, *rows, pdfs=None):
    """More rows for one vendor: (number, amount, paid day in December or None, vendor, company)."""
    made = []
    for number, amount, paid, vendor, company, currency in rows:
        name = f"{vendor} Inv. {number} 12-1-2026 ${amount:,.2f}"
        when = d(12, paid) if paid else None
        made.append([d(12, 2), company, 900050, vendor, number, d(12, 1), currency, amount,
                     "Priya Nair", "N/A", "N/A", d(12, 2), d(12, 3), when, None, name])  # fmt: skip
        (root / VENDOR_FILES / vendor).mkdir(exist_ok=True)
        if pdfs is None or number in pdfs:
            invoice_pdf(root / AWAITING / f"{name}.pdf", number, f"${amount:,.2f}",
                        stamp=("5599000900", ""))  # fmt: skip
    save_tracker(root / "2026 Accounts Payable.xlsx", [*ROWS, *made])


def paid_line(last, amount, vendor="Orla Freight", day=18, money=""):
    return f"15990000{last}\t12/{day}/2026\t{amount}-{money}\tPayment to {vendor}"


OURS = "1391 - US"


def states(plan):
    return [(r.state, r.invoice) for r in plan.rows]


def test_equal_payments_are_never_a_guess(place, ready, root):
    freight = ("Orla Freight", OURS, "USD")
    two = f"{paid_line(77, '899.00')}\n{paid_line(78, '899.00')}"
    orla(root, ("A-1", 899, 18, *freight), ("A-2", 899, None, *freight))
    plan = ready().stamp_look(two)
    assert [r.state for r in plan.rows] == ["blocked"] * 2 and "2 payments" in plan.rows[0].why[0]
    orla(root, ("A-1", 899, 18, *freight), ("A-2", 899, 18, *freight))
    plan = ready().stamp_look(two)
    assert (
        states(plan) == [("check", "A-1"), ("check", "A-2")] and "your order" in plan.rows[0].why[0]
    )
    # one invoice of 1,200, and two that come to 1,200
    orla(root, ("A-1", 500, 18, *freight), ("A-2", 700, 18, *freight), ("A-3", 1200, 18, *freight))
    for lines in (paid_line(77, "1,200.00"),
                  f"{paid_line(77, '1,200.00')}\n{paid_line(78, '1,200.00')}"):  # fmt: skip
        assert {r.state for r in ready().stamp_look(lines).rows} == {"blocked"}
    # what one takes leaves a clear answer for the other
    orla(root, ("B-1", 500, 18, *freight), ("B-2", 700, 18, *freight), ("B-3", 300, 18, *freight))
    plan = ready().stamp_look(f"{paid_line(77, '1,000.00')}\n{paid_line(78, '500.00')}")
    assert states(plan) == [("ready", "B-2"), ("ready", "B-3"), ("ready", "B-1")]


def test_the_exact_date_comes_first(place, ready, root):
    orla(root, ("A-1", 899, 18, "Orla Freight", OURS, "USD"))
    plan = ready().stamp_look(f"{paid_line(77, '899.00', day=16)}\n{paid_line(78, '899.00')}")
    assert [r.state for r in plan.rows] == ["blocked", "ready"]
    assert plan.rows[1].given == ["1599000078"]


def test_a_payment_is_for_that_vendor_company_and_currency(place, ready, root):
    orla(root, ("A-1", 899, 18, "Orla Freight", OURS, "USD"))
    row = only(ready().stamp_look(paid_line(77, "899.00", "Orla Freight Canada")))
    assert row.state == "check" and "Orla Freight Canada" in row.why[0]
    assert only(ready().stamp_look(paid_line(77, "899.00", "Orla Freight, LLC"))).state == "ready"
    assert only(ready().stamp_look(paid_line(77, "899.00", money=" USD"))).state == "ready"
    assert only(ready().stamp_look(paid_line(77, "899.00", money=" CAD"))).state == "blocked"
    orla(root, ("A-1", 899, 18, "Orla Freight (Canada)", OURS, "USD"))
    row = only(ready().stamp_look(paid_line(77, "899.00", "Birch Catering (Canada)")))
    assert row.state == "blocked"
    # the same number in another company is another invoice
    orla(root, ("RENT-12-2026", 2500, 18, "Orla Rent", OURS, "USD"), pdfs=())
    other = place["tech"] / NOT_RECORDED / "Orla Rent Inv. RENT-12-2026 12-1-2026 $1,000.00.pdf"
    invoice_pdf(other, "December 2026")
    row = only(ready().stamp_look(paid_line(77, "2,500.00", "Orla Rent")))
    assert row.state == "blocked" and "1279" in row.why[0]


def test_a_paid_stamp_is_never_added_to(place, ready, root):
    orla(root, ("A-1", 899, 18, "Orla Freight", OURS, "USD"))
    pdf = next((root / AWAITING).glob("Orla*A-1*"))
    invoice_pdf(pdf, "A-1", stamp=("5599000900", "1599000001"))
    row = only(ready().stamp_look(paid_line(77, "899.00")))
    assert row.state == "blocked" and "1599000001" in row.why[0]


@pytest.mark.parametrize(
    "words", ["SAP: 5599000001", "SAP  5599000001", "Sap 5599000001", "1599000001"]
)
def test_another_sap_number_on_the_page_is_a_doubt(place, ready, root, words):
    invoice_pdf(root / NOT_RECORDED / f"{HALDEN}.pdf", words, "Halden Fiber", "77120", "$1,200.00")
    row = only(ready().stamp_look(HALDEN_LINE))
    assert row.state != "ready" and "99000001" in " ".join(row.why)


def test_a_signed_pdf_is_a_doubt(place, ready, root):
    pdf = root / NOT_RECORDED / f"{HALDEN}.pdf"
    with pymupdf.open(pdf) as doc:
        x = doc.get_new_xref()
        doc.update_object(x, "<</Type/Sig/Filter/Adobe.PPKLite/ByteRange[0 1 2 3]>>")
        doc.xref_set_key(doc.pdf_catalog(), "Perms", f"<</DocMDP {x} 0 R>>")
        data = doc.tobytes()
    pdf.write_bytes(data)
    row = only(ready().stamp_look(HALDEN_LINE))
    assert row.state == "check" and "signed" in row.why[0]


def test_what_is_on_the_pdf_decides_too(place, ready, root):
    ws = ready()
    pdf = root / NOT_RECORDED / f"{HALDEN}.pdf"
    clean = invoice_pdf(pdf, "Something else")
    assert "invoice number" in only(ws.stamp_look(HALDEN_LINE)).why[0]
    invoice_pdf(pdf, "77120", stamp=("5599000001", ""))
    row = only(ws.stamp_look(HALDEN_LINE))
    assert row.state == "blocked" and "5599000001" in row.why[0]
    pdf.write_bytes(clean)
    invoice_pdf(root / AWAITING / pdf.name, "77120")
    row = only(ws.stamp_look(HALDEN_LINE))
    assert row.state == "blocked" and "2 PDFs" in row.why[0]


def test_vendor_folders_are_guessed_only_with_a_tick(place, ready, root):
    paid_tracker(root)
    both = f"{HALDEN_LINE}\n{HALDEN_PAID}"
    folder = root / VENDOR_FILES / "Halden Fiber"
    folder = folder.rename(folder.with_name("Halden Fiber Networks"))
    row = only(ready().stamp_look(both))
    assert row.state == "check" and "guessed" in row.why[0]
    (folder.with_name("Halden")).mkdir()
    assert "2 folders" in only(ready().stamp_look(both)).why[0]
    for old in (folder, folder.with_name("Halden")):
        old.rename(old.with_name(old.name.replace("Halden", "Zzz")))
    assert "no folder" in only(ready().stamp_look(both)).why[0]


@pytest.mark.parametrize(
    ("have", "goes"), [("11 2026", "12 2026"), ("2026/11", "2026\\12"), ("", "2026\\12 2026")]
)
def test_each_vendors_own_month_folders(place, ready, root, have, goes):
    paid_tracker(root)
    vendor = root / VENDOR_FILES / "Halden Fiber"
    (vendor / "2026" / "11 2026").rmdir()
    (vendor / "2026").rmdir()
    (vendor / have).mkdir(parents=True, exist_ok=True)
    row = only(ready().stamp_look(f"{HALDEN_LINE}\n{HALDEN_PAID}"))
    assert row.goes == f"1391 Paid\\Halden Fiber\\{goes}"


# -- files are safe -----


def test_what_changed_since_looking_is_left_alone(place, ready, root):
    ws = ready()
    row = only(ws.stamp_look(HALDEN_LINE))
    pdf = root / NOT_RECORDED / f"{HALDEN}.pdf"
    invoice_pdf(pdf, "77120", "a newer scan")
    before = tree(root.parent.parent)
    done = ws.stamp(HALDEN_LINE, [row.id])
    assert done.act is None and "changed" in done.failed[0]
    assert tree(root.parent.parent) == before


def test_a_failed_move_takes_the_stamp_off_again(place, ready, root, monkeypatch):
    ws = ready()
    both = f"{HALDEN_LINE}\n{ORCHARD_LINE}"
    rows = ws.stamp_look(both).rows
    was = (root / NOT_RECORDED / f"{HALDEN}.pdf").read_bytes()

    def no(*a):
        raise APError("file_busy", "It is open somewhere.")

    monkeypatch.setattr(ws.stamper.pdfs, "move", no)
    done = ws.stamp(both, [r.id for r in rows])
    assert len(done.ids) == 1 and "open somewhere" in done.failed[0]
    assert (root / NOT_RECORDED / f"{HALDEN}.pdf").read_bytes() == was
    assert ws.activity.load()[0].text == "Stamped Orchard Staffing OS-9, SAP 5599000413"
    monkeypatch.undo()
    ws.activity.undo(done.act.id)  # also with the one that never happened in it
    assert numbers(place["tech"] / AWAITING / f"{ORCHARD}.pdf") == ()


def test_a_pdf_ap_could_not_stamp_is_not_in_the_undo(place, ready, root, monkeypatch):
    ws = ready()
    both = f"{HALDEN_LINE}\n{ORCHARD_LINE}"
    rows, real = ws.stamp_look(both).rows, ws.stamper.pdfs.add_to

    def no(path, *a):
        if "Halden" in path.name:
            raise APError("file_busy", "It is open somewhere.")
        return real(path, *a)

    monkeypatch.setattr(ws.stamper.pdfs, "add_to", no)
    done = ws.stamp(both, [r.id for r in rows])
    pdf = root / NOT_RECORDED / f"{HALDEN}.pdf"
    by_hand = pdf.rename(root / AWAITING / pdf.name)
    ws.activity.undo(done.act.id)
    assert by_hand.exists() and not pdf.exists()


def test_half_done_is_said_and_can_be_undone(place, ready, root, monkeypatch):
    ws = ready()

    def no(*a):
        raise APError("file_busy", "It is open somewhere.")

    row = only(ws.stamp_look(HALDEN_LINE))
    pdf = root / NOT_RECORDED / f"{HALDEN}.pdf"
    was = pdf.read_bytes()
    with monkeypatch.context() as m:
        m.setattr(ws.stamper.pdfs, "move", no)
        m.setattr(ws.stamper.pdfs, "take_off", no)
        done = ws.stamp(HALDEN_LINE, [row.id])
    assert "History" in done.failed[0] and pdf.read_bytes() != was
    act = ws.activity.load()[0]
    assert act.text == "1 not finished"
    ws.activity.undo(act.id)
    assert pdf.read_bytes() == was


def test_without_a_saved_undo_nothing_is_touched(place, ready, root, monkeypatch):
    ws = ready()
    row = only(ws.stamp_look(HALDEN_LINE))
    before = tree(root.parent.parent)

    def no(*a):
        raise APError("file_busy", "locked")

    monkeypatch.setattr(ws.activity.doc, "update", no)
    with pytest.raises(APError, match="Nothing was changed"):
        ws.stamp(HALDEN_LINE, [row.id])
    assert tree(root.parent.parent) == before and ws.activity.load() == []


def test_a_company_that_cannot_be_listed_stops_it(place, ready, monkeypatch):
    import os

    ws, real = ready(), os.scandir

    def scandir(path="."):
        if Path(path) == place["tech"]:
            raise PermissionError("no")
        return real(path)

    monkeypatch.setattr(os, "scandir", scandir)
    with pytest.raises(APError):
        ws.stamp_look(HALDEN_LINE)


def test_a_vendor_folder_that_is_a_link_is_refused(place, ready, root):
    inside = root / "AP Matching Data" / "x"
    inside.mkdir(parents=True)
    link = root / VENDOR_FILES / "Linked"
    link.symlink_to(inside, target_is_directory=True)
    pdf = root / NOT_RECORDED / f"{HALDEN}.pdf"
    with pytest.raises(APError):
        InvoicePdfs(ready().folders, sleep=lambda s: None).move(pdf, link / pdf.name)


def test_undo_touches_nothing_when_a_pdf_is_not_as_ap_left_it(place, ready, root):
    ws = ready()
    both = f"{HALDEN_LINE}\n{ORCHARD_LINE}"
    done = ws.stamp(both, [r.id for r in ws.stamp_look(both).rows])
    new = root / AWAITING / f"{HALDEN}.pdf"
    stamped = new.read_bytes()
    new.write_bytes(stamped + b"\n% a person's note")
    before = tree(root.parent.parent)
    with pytest.raises(APError, match="nothing was undone"):
        ws.activity.undo(done.act.id)
    assert tree(root.parent.parent) == before
    new.write_bytes(stamped)
    in_the_way = root / NOT_RECORDED / new.name
    in_the_way.write_bytes(b"another")
    with pytest.raises(APError, match="Another"):
        ws.activity.undo(done.act.id)
    in_the_way.unlink()
    new.rename(in_the_way)  # AP stopped after moving it back: undo goes on from there
    ws.activity.undo(done.act.id)
    assert numbers(in_the_way) == () and ws.activity.load()[0].undone


def test_a_newer_stamp_is_undone_first(place, ready, root):
    paid_tracker(root)
    ws = ready()
    first = ws.stamp(HALDEN_LINE, [only(ws.stamp_look(HALDEN_LINE)).id])
    second = ws.stamp(HALDEN_PAID, [only(ws.stamp_look(HALDEN_PAID)).id])
    with pytest.raises(APError, match="nothing was undone"):
        ws.activity.undo(first.act.id)
    ws.activity.undo(second.act.id)
    ws.activity.undo(first.act.id)
    assert numbers(root / NOT_RECORDED / f"{HALDEN}.pdf") == ()


def test_the_writer_refuses_everything_else(place, ready, root):
    pdfs = InvoicePdfs(ready().folders, sleep=lambda s: None)
    pdf = root / NOT_RECORDED / f"{HALDEN}.pdf"
    data = pdf.read_bytes()
    exports = root / "SAP Exports" / "a.pdf"
    exports.write_bytes(data)
    outside = root.parent.parent / "a.pdf"
    outside.write_bytes(data)
    (root / NOT_RECORDED / "link.pdf").symlink_to(outside)
    for path in (
        root / "2026 Accounts Payable.xlsx", exports, outside, root / "a.pdf",
        root / "AP Matching Data" / "a.pdf", root / NOT_RECORDED / ".." / "a.pdf",
        root / NOT_RECORDED / "link.pdf",
    ):  # fmt: skip
        with pytest.raises(APError):
            pdfs.add_to(path, data, data + b"x")
        with pytest.raises(APError):
            pdfs.move(pdf, path)
        with pytest.raises(APError):
            pdfs.move(path, pdf)
    with pytest.raises(ValueError):
        pdfs.add_to(pdf, data, b"new" + data)
    with pytest.raises(APError, match="changed"):
        pdfs.add_to(pdf, data[:-1], data)
    with pytest.raises(APError, match="changed"):
        pdfs.take_off(pdf, digest(data), len(data) - 5, digest(data))
    taken = root / AWAITING / pdf.name
    taken.write_bytes(b"mine")
    with pytest.raises(APError, match="already"):
        pdfs.move(pdf, taken)
    assert taken.read_bytes() == b"mine" and pdf.read_bytes() == data
    assert not list(root.rglob("*.tmp"))


def test_a_path_too_long_for_windows_is_said(place, ready, monkeypatch):
    ws = ready()
    monkeypatch.setattr("ap.sap_numbers.LONGEST", 60)
    row = only(ws.stamp_look(HALDEN_LINE))
    assert row.state == "blocked" and "too long" in row.why[0]


def test_a_folder_that_cannot_be_read_stops_it(place, ready, monkeypatch):
    ws = ready()
    monkeypatch.setattr(
        "ap.sap_numbers._walk", lambda folder, failed: failed.append("no") or iter(())
    )
    with pytest.raises(APError, match="in full"):
        ws.stamp_look(HALDEN_LINE)


def test_the_bridge_checks_what_the_page_sends(tmp_path):
    api = Api(home=tmp_path, local=tmp_path / "l")
    for args in ((None,), (5,), ("x" * 50_000,)):
        assert api.stamp_look(*args)["error"]["code"] == "invalid_input"
    for rows in (None, [], ["../x"], ["a" * 24] * 500):
        assert api.stamp("x", rows)["error"]["code"] == "invalid_input"


def test_paid_rows_stay_out(place, ready):
    assert TESSERA  # its PDF is in Paid: nothing in Pending or Recorded has its number
    row = only(ready().stamp_look("5599000500\tRE\t10/01/2026\tTessera Print Inv. 5501"))
    assert row.state == "blocked"


@pytest.mark.parametrize("how", ["edited", "moved away", "moved to Recorded"])
def test_a_pdf_somebody_changed_meanwhile_does_not_block_undo(place, ready, root, monkeypatch, how):
    ws = ready()
    both = f"{HALDEN_LINE}\n{ORCHARD_LINE}"
    rows, real = ws.stamp_look(both).rows, ws.stamper.pdfs.add_to
    old, recorded = (root / f / f"{HALDEN}.pdf" for f in (NOT_RECORDED, AWAITING))

    def add(path, *a):
        if "Halden" in path.name:
            if how == "edited":
                path.write_bytes(path.read_bytes() + b"\n% note")
            elif how == "moved away":
                path.rename(root / VENDOR_FILES / "Halden Fiber" / path.name)
            else:
                path.rename(recorded)
        return real(path, *a)

    monkeypatch.setattr(ws.stamper.pdfs, "add_to", add)
    done = ws.stamp(both, [r.id for r in rows])
    assert "History" not in done.failed[0]
    ws.activity.undo(done.act.id)
    assert numbers(place["tech"] / AWAITING / f"{ORCHARD}.pdf") == ()
    assert old.exists() == (how == "edited") and recorded.exists() == (how == "moved to Recorded")


def test_undo_leaves_a_pdf_a_person_moved_before_ap_got_to_it(place, ready, root):
    """AP stopped after writing the act down; the person filed the PDF by hand, without a stamp."""
    ws = ready()
    done = ws.stamp(HALDEN_LINE, [only(ws.stamp_look(HALDEN_LINE)).id])
    saved = done.act.undo
    ws.activity.undo(done.act.id)
    old, new = (root / f / f"{HALDEN}.pdf" for f in (NOT_RECORDED, AWAITING))
    old.rename(new)
    ws.stamper.undo(saved)
    assert new.exists() and not old.exists()


def test_a_correction_that_was_not_saved_is_kept(place, ready, monkeypatch):
    ws = ready()
    act = ws.activity.add("stamp", "Two", {"do": "stamp", "files": [1, 2]})

    def no(*a):
        raise APError("file_busy", "locked")

    with monkeypatch.context() as m:
        m.setattr(ws.activity.doc, "update", no)
        ws.activity.amend(act, "One", {"do": "stamp", "files": [1]})
        assert ws.activity.load()[0].text == "One"
    ws.activity.add("export", "Something else")
    again = next(a for a in ready().activity.load() if a.id == act.id)
    assert again.text == "One" and again.undo["files"] == [1]


def test_a_recorded_line_for_another_company_is_a_doubt(place, ready, root):
    orla(root, ("RENT-12-2026", 2500, None, "Orla Rent", OURS, "USD"), pdfs=())
    pdf = place["tech"] / NOT_RECORDED / "Orla Rent Inv. RENT-12-2026 12-1-2026 $1,000.00.pdf"
    invoice_pdf(pdf, "December 2026", "$1,000.00")
    line = "5599000412\tRE\t12/01/2026\tOrla Rent Inv. RENT-12-2026"
    row = only(ready().stamp_look(line))
    assert row.state == "check" and "1391" in row.why[0]


def test_an_invoice_two_payments_want_goes_to_no_third(place, ready, root):
    freight = (18, "Orla Freight", OURS, "USD")
    orla(root, ("C-1", 899, *freight), ("C-2", 500, *freight), ("C-3", 300, *freight))
    twice = f"{paid_line(77, '899.00')}\n{paid_line(78, '899.00')}"
    plan = ready().stamp_look(f"{twice}\n{paid_line(79, '300.00')}\n{paid_line(80, '1,399.00')}")
    assert [r.state for r in plan.rows] == ["blocked", "blocked", "ready", "blocked"]
    plan = ready().stamp_look(f"{twice}\n{paid_line(79, '899.00', day=16)}")
    assert {r.state for r in plan.rows} == {"blocked"}
    assert "Other payments" in plan.rows[2].why[0]


def test_clear_cases_stay_clear(place, ready, root):
    orla(
        root,
        ("RENT-12-2026", 2500, 18, "Orla Rent", OURS, "USD"),
        ("RENT-12-2026", 900, 18, "Orla Rent Parking", OURS, "USD"),
        ("Q-1", 899, 18, "Québec Fibre", OURS, "CAD"),
    )
    shutil.rmtree(root.parent.parent / "1280 - Rico" / "Accounts Payable" / AWAITING)
    ws = ready()
    assert only(ws.stamp_look(paid_line(77, "2,500.00", "Orla Rent"))).state == "ready"
    assert only(ws.stamp_look(paid_line(77, "899.00", "Quebec Fibre"))).state == "ready"


# -- the spot and the color a person chooses ----------------------------------------------------


def test_no_clear_space_is_said_first_and_a_chosen_spot_solves_it(place, ready, root):
    path = root / NOT_RECORDED / f"{HALDEN}.pdf"
    doc = pymupdf.open(stream=path.read_bytes())
    doc[0].draw_rect(doc[0].rect, fill=(0.1, 0.2, 0.4), color=None, overlay=False)
    path.write_bytes(old := doc.tobytes())
    ws = ready()
    row = only(ws.stamp_look(HALDEN_LINE))
    assert row.state == "blocked" and "no clear space" in row.why[0]
    assert row.can_place and row.lines == ["SAP 5599000412", "SAP "]
    assert ws.stamp(HALDEN_LINE, [row.id]).act is None and path.read_bytes() == old
    assert ws.pdf(f"{row.file_id}-plain")[1] == old

    places = {row.key: fillsign.Place(300, 40, white=True)}
    chosen = only(ws.stamp_look(HALDEN_LINE, places))
    assert (chosen.state, chosen.placed, chosen.white, chosen.key) == ("ready", True, True, row.key)
    assert chosen.id != row.id
    shown = ws.pdf(chosen.file_id)[1]
    assert fillsign.look(shown).stamp.numbers == ("5599000412", "")
    assert ws.pdf(f"{chosen.file_id}-plain")[1] == old
    # another spot than the one that was looked at is not done
    moved = {row.key: fillsign.Place(200, 40, white=True)}
    assert ws.stamp(HALDEN_LINE, [chosen.id], moved).act is None and path.read_bytes() == old
    done = ws.stamp(HALDEN_LINE, [chosen.id], places)
    new = root / AWAITING / path.name
    assert done.act and b"1 1 1 rg" in new.read_bytes()
    ws.activity.undo(done.act.id)
    assert path.read_bytes() == old and not new.exists()


def test_white_on_white_is_not_ready(place, ready):
    ws = ready()
    row = only(ws.stamp_look(HALDEN_LINE))
    assert row.can_place and not row.placed
    got = only(ws.stamp_look(HALDEN_LINE, {row.key: fillsign.Place(300, 500, white=True)}))
    assert got.state == "blocked" and "does not show there" in got.why[0] and got.can_place


def test_a_stamp_that_is_filled_in_has_no_spot_to_choose(place, ready, root):
    path = root / NOT_RECORDED / f"{HALDEN}.pdf"
    invoice_pdf(path, "Halden Fiber", "77120", "$1,200.00", stamp=("", "1599000077"))
    row = only(ready().stamp_look(HALDEN_LINE))
    assert row.state != "blocked" and not row.can_place and not row.key


# -- paid with 10% withheld (1280 only) ------------------------------------------------------------


def paid(number, day, vendor, amount, company="1280", id=""):
    from types import SimpleNamespace

    return SimpleNamespace(
        id=id or number, number=number, vendor=vendor, amount=amount, company=company,
        currency="USD", payment_date=day, file_name="",
    )  # fmt: skip


def matched(lines, rows):
    """What each payment line was matched to, with what AP says about it."""
    from ap.sap_numbers import Planner

    plan = object.__new__(Planner)
    plan.invoices, plan.order, got = rows, [], {}
    plan._pay = lambda line, row, notes: got.setdefault(line.number, []).append((row.id, notes))
    plan._blocked = lambda line, why: got.setdefault(line.number, []).append((None, [why]))
    plan._payments(lines)
    return got


def test_ten_percent_withheld_is_a_doubt_and_only_in_1280():
    day = d(12, 18)
    line = PaidLine("1599000001", day, "Mango Farm", 900.0)
    [(row, notes)] = matched([line], [paid("M-1", day, "Mango Farm", 1000.0)])["1599000001"]
    assert row == "M-1" and "900.00 of 1,000.00" in notes[0] and "withheld" in notes[0]
    [(row, _)] = matched([line], [paid("M-1", day, "Mango Farm", 1000.0, "1391")])["1599000001"]
    assert row is None
    two = [paid("M-1", day, "Mango Farm", 400.0), paid("M-2", day, "Mango Farm", 600.0)]
    assert [r for r, n in matched([line], two)["1599000001"]] == ["M-1", "M-2"]
    for amount in (90.05, 90.04):  # 90.045: what is left, or the tax, can be the rounded one
        odd = PaidLine("1599000001", day, "Mango Farm", amount)
        assert matched([odd], [paid("M-1", day, "Mango Farm", 100.05)])["1599000001"][0][0] == "M-1"
    far = PaidLine("1599000001", day, "Mango Farm", 90.03)
    assert matched([far], [paid("M-1", day, "Mango Farm", 100.05)])["1599000001"][0][0] is None


def test_the_full_amount_comes_first_and_says_when_the_other_fits_too():
    day = d(12, 18)
    line = PaidLine("1599000001", day, "Mango Farm", 900.0)
    rows = [paid("M-1", day, "Mango Farm", 1000.0), paid("M-2", day, "Mango Farm", 900.0)]
    [(row, notes)] = matched([line], rows)["1599000001"]
    assert row == "M-2" and "10% withheld it would fit Mango Farm M-1" in notes[0]
    both = [paid("M-1", day, "Mango Farm", 1000.0), paid("M-3", day, "Mango Farm", 1000.0)]
    [(row, notes)] = matched([line], both)["1599000001"]
    assert row is None and "2 invoices" in notes[0]


def test_a_slower_older_look_does_not_replace_the_newer(place, ready, monkeypatch):
    ws = ready()
    row = only(ws.stamp_look(HALDEN_LINE))
    places = {row.key: fillsign.Place(300, 500)}
    real, newer = stamping.Stamper._jobs, []

    def slow(self, *args):
        plan = real(self, *args)
        if not newer:  # while the first looks, the second starts and ends
            newer.append(None)
            newer[0] = only(ws.stamp_look(HALDEN_LINE, places))
        return plan

    monkeypatch.setattr(stamping.Stamper, "_jobs", slow)
    ws.stamp_look(HALDEN_LINE)
    assert ws.pdf(newer[0].file_id)
