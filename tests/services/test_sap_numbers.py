"""SAP Numbers: reading the pasted lines, choosing the PDFs, stamping, moving and undoing."""

from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest

from ap import fillsign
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
        (HALDEN_LINE.replace("1,200.00", "1,250.00"), "ready", "1,250.00"),
        (f"{HALDEN_LINE}\n{HALDEN_LINE.replace('412', '499')}", "blocked", "twice"),
        (f"{HALDEN_LINE}\n{ORCHARD_LINE.replace('413', '412')}", "blocked", "two invoices"),
        (HALDEN_PAID, "blocked", "Payment Date"),
    ],
)
def test_doubts_are_never_ready(place, ready, line, state, why):
    row = ready().stamp_look(line).rows[0]
    assert row.state == state and why in " ".join(row.why)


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
