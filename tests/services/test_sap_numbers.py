"""Invoice Filing: reading the pasted lines, choosing the PDFs, stamping, moving and undoing."""

from __future__ import annotations

import shutil
from datetime import date
from pathlib import Path

import pymupdf
import pytest

from ap import fillsign, stamping
from ap.app.bridge import Api
from ap.errors import APError
from ap.io.invoice_pdfs import InvoicePdfs, digest
from ap.sap_lines import PaidLine, RecordedLine, read_lines
from ap.sap_numbers import amount_on, fits, on_the_pdf, withheld
from ap.stamping import Ask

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


def look(ws, text, places=None):
    return ws.stamp_look(Ask(text, places or {}))


def stamp(ws, text, ids, places=None):
    return ws.stamp(Ask(text, places or {}), ids)


def pay(ws, text, company="1391", **chosen):
    return ws.stamp_look(Ask(text, company=company, **chosen))


def do_pay(ws, text, company="1391", **chosen):
    """Stamp all that AP would without asking."""
    ask = Ask(text, company=company, **chosen)
    return ws.stamp(ask, [r.id for r in ws.stamp_look(ask).rows if r.state == "ready"])


def numbers(path: Path) -> tuple[str, ...]:
    return fillsign.look(path.read_bytes()).stamp.numbers


@pytest.fixture
def place(root, monkeypatch):
    """The folders by the short names people use."""
    for module in ("ap.sap_numbers", "ap.moving", "ap.io.invoice_pdfs"):  # these are deep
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


def chosen(ws, text, company="1391"):
    """The payment after a person agreed to what AP only offers."""
    first = pay(ws, text, company).payments[0]
    return pay(ws, text, company, picks={first.number: first.picked or first.hint})


def only(plan):
    assert len(plan.rows) == 1, plan
    return plan.rows[0]


# -- the pasted lines ---------------------------------------------------------------------------


def test_the_lines_are_read_as_sap_gives_them():
    found, unread = read_lines(
        "DocumentNo\tType\tDoc. Date\tText\n"
        "5599000412\tRE\t12/21/2026\tHarbor Telecom Inv. HT-90150\n"
        "12/22/2026\t3099000001\tFF\t12/21/2026\tBlue Inv Partners Inv. BLU-CON 26-031"
        "\t4,310.25- USD\n"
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
        "3099000001", "Blue Inv Partners", "BLU-CON 26-031", 4310.25,
    )  # fmt: skip
    assert paid == PaidLine("1599000077", paid.day, "Harbor Telecom", 899.0)
    assert len(unread) == 3 and unread[-1] == "call me about these"


def test_what_is_printed_on_the_pdf():
    assert on_the_pdf("BLU-CON 26-031", "No. BLU-CON-26-031") and not on_the_pdf("5674", "15674")
    assert on_the_pdf("RENT-12-2026", "Rent for December 2026")
    assert not on_the_pdf("RENT-11-2026", "Rent for December 2026")
    assert amount_on(4310.25, "Total 4 310,25 $") and amount_on(6500, "Total $6,500")
    assert not amount_on(6500, "Total $6,500.25") and not amount_on(300, "$1,300.00")


# -- what goes where ------------------------------------------------------------------------------


def record(ws):
    return stamp(ws, HALDEN_LINE, [only(look(ws, HALDEN_LINE)).id])


def test_recorded_goes_to_recorded_and_undo_brings_it_back(place, ready, root):
    ws = ready()
    old = root / NOT_RECORDED / f"{HALDEN}.pdf"
    new = root / AWAITING / f"{HALDEN}.pdf"
    was, before = old.read_bytes(), tree(root.parent.parent)
    row = only(look(ws, HALDEN_LINE))
    assert (row.state, row.goes, row.moves) == ("ready", "1391 Recorded", True)
    assert row.lines == ["SAP 5599000412", "SAP "] and row.why == []
    name, shown = ws.pdf(row.file_id)
    assert name == old.name and fillsign.look(shown).stamp.numbers == ("5599000412", "")
    assert tree(root.parent.parent) == before  # looking changes nothing

    done = stamp(ws, HALDEN_LINE, [row.id])
    assert done.ids == [row.id] and not done.failed
    assert not old.exists() and new.read_bytes()[: len(was)] == was
    assert numbers(new) == ("5599000412", "")
    assert done.acts[0].text == "Filed Halden Fiber 77120, SAP 5599000412"
    assert ws.pdf(ws.invoice("77120|900001").file_id)[1] == new.read_bytes()

    ws.activity.undo(done.acts[0].id)
    assert old.read_bytes() == was and not new.exists()
    assert ws.pdf(ws.invoice("77120|900001").file_id)[1] == was


def test_recorded_and_paid_goes_to_the_vendors_month(place, ready, root):
    ws = ready()  # the tracker has no Payment Date yet
    record(ws)
    plan = pay(ws, HALDEN_PAID)
    [one], row = plan.payments, only(plan)
    assert (one.state, one.picked, one.touched) == ("match", ["77120|900001"], False)
    assert (one.choices[0].row, one.choices[0].recorded) == (row.id, True)
    assert row.state == "ready" and row.goes == "1391 Paid\\Halden Fiber\\2026\\12 2026"
    assert row.given == ["1599000077"] and "month folder" in row.why[0]
    done = do_pay(ws, HALDEN_PAID)
    filed = root / VENDOR_FILES / "Halden Fiber" / "2026" / "12 2026" / f"{HALDEN}.pdf"
    assert not done.failed and numbers(filed) == ("5599000412", "1599000077")
    for again in (only(look(ws, HALDEN_LINE)), only(pay(ws, HALDEN_PAID))):
        assert again.state == "done" and "already" in again.why[0]
    assert pay(ws, HALDEN_PAID).payments[0].state == "match"
    waits = ws.snapshot().paid["77120|900001"]
    assert (waits.sap, waits.day.isoformat()) == ("1599000077", "2026-12-18")
    ws.activity.undo(done.acts[0].id)
    assert not filed.exists() and ws.snapshot().paid == {}
    assert numbers(root / AWAITING / filed.name) == ("5599000412", "")


def test_paid_but_not_recorded_stays_then_goes_all_the_way(place, ready, root):
    ws = ready()
    pdf = root / NOT_RECORDED / f"{HALDEN}.pdf"
    row = only(pay(ws, HALDEN_PAID))
    assert (row.state, row.goes, row.moves) == ("ready", "1391 Pending", False)
    do_pay(ws, HALDEN_PAID)
    assert numbers(pdf) == ("", "1599000077")
    row = only(look(ws, HALDEN_LINE))
    assert row.state == "ready" and row.goes.startswith("1391 Paid")
    assert row.lines == ["SAP 5599000412", "SAP 1599000077"]


def test_a_payment_fills_the_blank_line(place, ready, root):
    pdf = root / AWAITING / f"{HALDEN}.pdf"
    (root / NOT_RECORDED / pdf.name).unlink()
    invoice_pdf(pdf, "77120", stamp=("5599000412", ""))
    row = only(chosen(ready(), HALDEN_PAID))
    assert row.state == "ready" and row.lines == ["SAP 5599000412", "SAP 1599000077"]
    invoice_pdf(pdf, "77120", stamp=("5599000412", "", ""))
    row = only(chosen(ready(), HALDEN_PAID))
    assert row.state == "check" and row.goes == "1391 Recorded" and not row.moves
    assert any("partly paid" in w for w in row.why)
    invoice_pdf(pdf, "77120")  # in Recorded without its own number
    row = only(chosen(ready(), HALDEN_PAID))
    assert row.state == "blocked" and "no SAP invoice number" in row.why[0]


def test_one_payment_for_several_invoices(place, ready, root):
    rows = [list(r) for r in ROWS]
    credit = [*rows[0]]
    credit[4], credit[7], credit[15] = "CR-1", -200, "Halden Fiber Inv. CR-1 12-2-2026 ($200.00)"
    save_tracker(root / "2026 Accounts Payable.xlsx", [*rows, credit])
    invoice_pdf(root / NOT_RECORDED / f"{credit[15]}.pdf", "CR-1")
    plan = pay(ready(), "1599000077\t12/18/2026\t1,000.00-\tPayment to HALDEN FIBER, INC")
    assert {r.invoice for r in plan.rows} == {"77120", "CR-1"}
    assert all(r.state == "ready" for r in plan.rows) and plan.payments[0].total == 1000


@pytest.mark.parametrize(
    ("line", "state", "why"),
    [
        (HALDEN_LINE.replace("77120", "99999"), "blocked", "No PDF"),
        (HALDEN_LINE.replace("12/01", "12/02"), "check", "date"),
        (HALDEN_LINE.replace("Halden Fiber", "Marlow"), "check", "SAP says Marlow"),
        (HALDEN_LINE.replace("1,200.00", "1,250.00"), "check", "1,250.00"),
        (f"{HALDEN_LINE}\n{HALDEN_LINE.replace('412', '499')}", "blocked", "twice"),
        (f"{HALDEN_LINE}\n{ORCHARD_LINE.replace('413', '412')}", "blocked", "two invoices"),
    ],
)
def test_doubts_are_never_ready(place, ready, line, state, why):
    row = look(ready(), line).rows[0]
    assert row.state == state and why in " ".join(row.why)


def test_lines_for_the_other_tab_are_counted_not_guessed(place, ready):
    ws = ready()
    both = look(ws, f"{HALDEN_LINE}\n{HALDEN_PAID}")
    assert both.others == 1 and only(both).given == ["5599000412"]
    both = pay(ws, f"{HALDEN_LINE}\n{HALDEN_PAID}")
    assert both.others == 1 and only(both).given == ["1599000077"]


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


def got(plan):
    """What AP ticked for each payment."""
    return [[i.split("|")[0] for i in p.picked] for p in plan.payments]


def test_equal_payments_are_never_a_guess(place, ready, root):
    freight = ("Orla Freight", OURS, "USD")
    two = f"{paid_line(77, '899.00')}\n{paid_line(78, '899.00')}"
    orla(root, ("A-1", 899, 18, *freight), ("A-2", 899, None, *freight))
    plan = pay(ready(), two)
    assert got(plan) == [[], []] and plan.rows == []
    assert all("Select" in p.note and len(p.choices) == 2 for p in plan.payments)
    # one invoice of 1,200, and two that come to 1,200
    orla(root, *[(n, a, None, *freight) for n, a in (("A-1", 500), ("A-2", 700), ("A-3", 1200))])
    for lines in (paid_line(77, "1,200.00"),
                  f"{paid_line(77, '1,200.00')}\n{paid_line(78, '1,200.00')}"):  # fmt: skip
        assert not any(got(pay(ready(), lines)))
    # the tracker has the payment's date on one of them: that one
    bills = ("A-1", 500, None, *freight), ("A-2", 700, None, *freight), ("A-3", 1200, 18, *freight)
    orla(root, *bills)
    assert got(pay(ready(), paid_line(77, "1,200.00"))) == [["A-3"]]
    # what one takes leaves a clear answer for the other
    orla(root, ("B-1", 500, None, *freight), ("B-2", 700, None, *freight),
         ("B-3", 300, None, *freight),
         ("B-4", 500, None, *freight))  # fmt: skip
    three = "\n".join([paid_line(77, "1,500.00"), paid_line(78, "500.00")])
    assert got(pay(ready(), three)) == [[], []]
    ids = {x: f"{x}|900050" for x in ("B-1", "B-2", "B-3", "B-4")}
    plan = pay(ready(), three, picks={"1599000078": [ids["B-1"]]})
    assert got(plan) == [["B-2", "B-3", "B-4"], ["B-1"]]
    taken = {c.id: c.taken for c in plan.payments[0].choices}
    assert taken[ids["B-1"]] == "1599000078" and taken[ids["B-2"]] == ""


def test_the_person_decides(place, ready, root):
    freight = (None, "Orla Freight", OURS, "USD")
    orla(root, ("A-1", 500, *freight), ("A-2", 700, *freight))
    line, one = paid_line(77, "500.00"), "A-1|900050"
    ws = ready()
    plan = pay(ws, line, picks={"1599000077": []})
    assert got(plan) == [[]] and plan.payments[0].touched and plan.rows == []
    # a sum that is not the payment is a doubt on each, and never done by itself
    plan = pay(ws, line, picks={"1599000077": [one, "A-2|900050"]})
    assert (plan.payments[0].state, plan.payments[0].total) == ("off", 1200)
    assert {r.state for r in plan.rows} == {"check"} and "1,200.00" in plan.rows[0].why[0]
    # an invoice is paid once, whatever the page sends
    two = f"{line}\n{paid_line(78, '500.00')}"
    plan = pay(ws, two, picks={"1599000077": [one], "1599000078": [one]})
    assert got(plan) == [["A-1"], []]
    # one that is not in the tracker is never taken
    assert got(pay(ws, line, picks={"1599000077": ["OS-9|999999"]})) == [[]]


def test_two_payments_of_one_invoice(place, ready, root):
    freight = (None, "Orla Freight", OURS, "USD")
    orla(root, ("A-1", 1000, *freight), ("A-2", 75, *freight))
    lines = f"{paid_line(77, '600.00', day=11)}\n{paid_line(78, '400.00')}"
    ws, one = ready(), "A-1|900050"
    plan = pay(ws, lines)
    assert got(plan) == [[], []] and plan.rows == []  # offered, never ticked
    assert [p.hint for p in plan.payments] == [[one], [one]]
    assert [p.shares for p in plan.payments] == [["1599000078"], ["1599000077"]]
    assert "Together with payment 1599000078" in plan.payments[0].note

    picks = {"1599000077": [one], "1599000078": [one]}
    plan = pay(ws, lines, picks=picks)
    assert [p.state for p in plan.payments] == ["match", "match"]
    row = only(plan)
    assert row.state == "ready" and row.given == ["1599000077", "1599000078"]
    assert row.lines == ["SAP 5599000900", "SAP 1599000077", "SAP 1599000078"]
    done = do_pay(ws, lines, picks=picks)
    assert len(done.acts) == 1 and done.failed == []
    pdf = next((root / VENDOR_FILES).rglob("Orla*A-1*.pdf"))
    assert numbers(pdf) == ("5599000900", "1599000077", "1599000078")
    assert next(iter(ws.snapshot().paid.values())).day == d(12, 18).date()  # the last one's

    # pasted again, both are done; undone, it is back without either number
    plan = pay(ready(), lines)
    assert only(plan).state == "done" and [p.state for p in plan.payments] == ["match", "match"]
    ws.activity.undo(done.acts[0].id)
    assert numbers(next((root / AWAITING).glob("Orla*A-1*"))) == ("5599000900", "")


def test_parts_that_do_not_add_up_are_a_doubt(place, ready, root):
    freight = (None, "Orla Freight", OURS, "USD")
    orla(root, ("A-1", 1000, *freight))
    lines = f"{paid_line(77, '600.00')}\n{paid_line(78, '300.00')}"
    both = {"1599000077": ["A-1|900050"], "1599000078": ["A-1|900050"]}
    plan = pay(ready(), lines, picks=both)
    row = only(plan)
    assert [p.state for p in plan.payments] == ["off", "off"] and row.state == "check"
    assert row.why.count(row.why[0]) == 1 and "the payments are 900.00" in row.why[0]


def test_only_parts_share_an_invoice(place, ready, root):
    """A wrong tick is moved or dropped: a sum over several payments never hides it."""
    freight = (None, "Orla Freight", OURS, "USD")
    orla(root, ("A-1", 1000, *freight), ("B-1", 500, *freight))
    a, b, ws = "A-1|900050", "B-1|900050", ready()
    lines = [paid_line(77, "1,000.00"), paid_line(78, "500.00")]
    for text in (lines, lines[::-1]):
        for mine, theirs in (([a, b], [b]), ([a, b], [a]), ([a], [a])):
            plan = pay(ws, "\n".join(text), picks={"1599000077": mine, "1599000078": theirs})
            for row in plan.rows:
                assert len(row.given) == 1
            # both match only when the wrong tick is gone
            if {p.state for p in plan.payments} == {"match"}:
                assert got(plan) in ([["A-1"], ["B-1"]], [["B-1"], ["A-1"]])
    bigger = [paid_line(77, "1,200.00"), paid_line(78, "400.00")]
    for text in (bigger, bigger[::-1]):
        plan = pay(ws, "\n".join(text), picks={"1599000077": [a], "1599000078": [a]})
        assert len(only(plan).given) == 1


def test_the_pdf_selected_for_one_part_is_for_all(place, ready, root):
    freight = (None, "Orla Freight", OURS, "USD")
    orla(root, ("A-1", 1000, *freight))
    other = root / AWAITING / "Orla Freight Inv. A-1B 12-1-2026 $1,000.00.pdf"
    third = root / AWAITING / "Orla Freight Inv. A-1C 12-1-2026 $1,000.00.pdf"
    for pdf in (other, third):
        invoice_pdf(pdf, pdf.stem, stamp=("5599000901", ""))
    ws, one = ready(), "A-1|900050"
    ids = {p.name: p.id for p in ws.stamp_pdfs()}
    text = f"{paid_line(77, '600.00')}\n{paid_line(78, '400.00')}"
    both = {"1599000077": [one], "1599000078": [one]}
    pdfs = {f"1599000078|{one}": ids[other.stem]}
    row = only(pay(ws, text, picks=both, pdfs=pdfs))
    assert row.state == "check" and row.lines[0] == "SAP 5599000901" and len(row.given) == 2
    pdfs[f"1599000077|{one}"] = ids[third.stem]
    row = only(pay(ws, text, picks=both, pdfs=pdfs))
    assert row.state == "blocked" and "different PDFs" in row.why[0]


def test_a_part_that_is_on_the_pdf_already_in_any_order(place, ready, root):
    orla(root, ("A-1", 1000, None, "Orla Freight", OURS, "USD"))
    pdf = next((root / AWAITING).glob("Orla*A-1*"))
    invoice_pdf(pdf, "A-1", stamp=("5599000900", "1599000077"))
    lines, one = [paid_line(77, "600.00"), paid_line(78, "400.00")], "A-1|900050"
    for text in (lines, lines[::-1]):
        plan = pay(ready(), "\n".join(text), picks={"1599000077": [one], "1599000078": [one]})
        assert only(plan).state == "ready" and only(plan).lines[1:] == [
            "SAP 1599000077", "SAP 1599000078"]  # fmt: skip


def test_parts_that_could_go_two_ways_are_not_offered(place, ready, root):
    freight = (None, "Orla Freight", OURS, "USD")
    orla(root, ("A-1", 1000, *freight), ("A-2", 1000, *freight))
    lines = [paid_line(77, "600.00"), paid_line(78, "400.00"), paid_line(79, "400.00")]
    for some in (lines[:2], lines):
        assert all(not p.hint and not p.shares for p in pay(ready(), "\n".join(some)).payments)


def test_the_rest_of_an_invoice_filed_with_its_first_payment_is_said(place, ready, root):
    orla(root, ("A-1", 1000, None, "Orla Freight", OURS, "USD"))
    ws, one = ready(), "A-1|900050"
    ask = Ask(paid_line(77, "600.00"), company="1391", picks={"1599000077": [one]})
    ws.stamp(ask, [r.id for r in ws.stamp_look(ask).rows])
    lines = f"{paid_line(77, '600.00')}\n{paid_line(78, '400.00')}"
    row = only(pay(ready(), lines, picks={"1599000077": [one], "1599000078": [one]}))
    assert row.state == "blocked" and "without 1599000078" in row.why[0]


def test_a_payment_that_is_stamped_is_not_offered_again(place, ready, root):
    """The same amount each month: the tracker does not have the first one's date yet."""
    freight = (None, "Orla Freight", OURS, "USD")
    orla(root, ("NOV", 899, *freight), ("DEC", 899, *freight))
    ws = ready()
    done = do_pay(ws, paid_line(77, "899.00"), picks={"1599000077": ["NOV|900050"]})
    assert len(done.acts) == 1
    plan = pay(ws, paid_line(78, "899.00"))
    assert got(plan) == [["DEC"]] and [c.number for c in plan.payments[0].choices] == ["DEC"]


def test_any_invoice_can_be_selected_for_a_payment(place, ready, root):
    """AP suggests this vendor's open invoices; the person can still select another one, and AP says
    what is unusual about it."""
    orla(root, ("A-1", 899, None, "Orla Freight", OURS, "USD"),
         ("A-2", 899, 2, "Orla Freight", OURS, "CAD"))  # fmt: skip
    ws, line = ready(), paid_line(77, "899.00", "Another Name Entirely", money=" USD")
    assert pay(ws, line).payments[0].choices == []
    row = only(pay(ws, line, picks={"1599000077": ["A-1|900050"]}))
    assert row.state == "ready" and row.goes == "1391 Paid\\Orla Freight\\2026\\12 2026"
    row = only(pay(ws, line, picks={"1599000077": ["A-2|900050"]}))
    assert row.state == "check" and "paid on 12/2/2026" in row.why[0] and "CAD" in row.why[1]
    row = only(pay(ws, line, "1279", picks={"1599000077": ["A-1|900050"]}))
    assert row.state == "check" and "in 1391, the payment in 1279" in row.why[0]
    assert row.goes.startswith("1391 Paid")
    ask = Ask(line, company="1279", picks={"1599000077": ["A-1|900050"]})
    assert len(ws.stamp(ask, [row.id]).acts) == 1


def pdf_id(ws, start):
    return next(p.id for p in ws.stamp_pdfs() if p.name.startswith(start))


def test_a_pdf_can_be_selected_when_none_or_several_fit(place, ready, root):
    ws = ready()
    line = "5599000412\tRE\t12/01/2026\tHalden Fiber Inv. 7712O\t1,200.00-"  # a typing mistake
    row = only(look(ws, line))
    assert (row.state, row.line, row.file_id) == ("blocked", "5599000412", "")
    ask = Ask(line, pdfs={row.line: pdf_id(ws, "Halden Fiber")})
    row = only(ws.stamp_look(ask))
    assert row.state == "check" and row.why[0] == "SAP says invoice 7712O."
    assert (row.vendor, row.invoice) == ("Halden Fiber", "77120")
    done = ws.stamp(ask, [row.id])
    assert numbers(root / AWAITING / f"{HALDEN}.pdf")[0] == "5599000412"
    assert next(iter(ws.snapshot().recorded.values())).sap == "5599000412"
    ws.activity.undo(done.acts[0].id)
    assert (root / NOT_RECORDED / f"{HALDEN}.pdf").is_file()
    # two with one number: the person says which
    invoice_pdf(place["tech"] / NOT_RECORDED / f"{HALDEN}.pdf", "77120")
    row = only(look(ws, HALDEN_LINE))
    assert row.state == "blocked" and "2 PDFs" in row.why[0]
    both = [p.id for p in ws.stamp_pdfs() if p.name == HALDEN]
    folders = {only(ws.stamp_look(Ask(HALDEN_LINE, pdfs={row.line: x}))).company for x in both}
    assert folders == {"1391", "1279"}
    gone = only(ws.stamp_look(Ask(HALDEN_LINE, pdfs={row.line: "a" * 24})))
    assert gone.state == "blocked" and "no longer" in gone.why[0]


def test_a_line_with_only_its_number_can_still_be_used(place, ready):
    ws, line = ready(), "5599000412 something SAP wrote another way"
    plan = look(ws, f"{line}\nnothing here 12")
    assert plan.unread == ["nothing here 12"]
    assert only(plan).state == "blocked" and "Select the PDF" in only(plan).why[0]
    row = only(ws.stamp_look(Ask(line, pdfs={"5599000412": pdf_id(ws, "Halden Fiber")})))
    assert row.state == "ready" and row.lines[0] == "SAP 5599000412" and row.invoice_id


def test_one_pdf_never_gets_two_numbers(place, ready):
    ws, other = ready(), "5599000413 another line"
    text = f"{HALDEN_LINE}\n{other}"
    rows = ws.stamp_look(Ask(text, pdfs={"5599000413": pdf_id(ws, "Halden Fiber")})).rows
    assert [r.state for r in rows] == ["ready", "blocked"] and "already used" in rows[1].why[0]


def test_a_payments_pdf_can_be_selected(place, ready, root):
    """The tracker's invoice has no PDF by its number: it was saved under another name."""
    orla(root, ("A-1", 899, None, "Orla Freight", OURS, "USD"), pdfs=())
    invoice_pdf(root / AWAITING / "scan 0412.pdf", "A-1", stamp=("5599000900", ""))
    ws, line = ready(), paid_line(77, "899.00")
    picks = {"1599000077": ["A-1|900050"]}
    row = only(pay(ws, line, picks=picks))
    assert (row.state, row.line) == ("blocked", "1599000077|A-1|900050")
    row = only(pay(ws, line, picks=picks, pdfs={row.line: pdf_id(ws, "scan")}))
    assert row.state == "check" and row.goes == "1391 Paid\\Orla Freight\\2026\\12 2026"
    assert any("month is from the tracker" in w for w in row.why)


def test_a_payment_is_for_that_vendor_company_and_currency(place, ready, root):
    orla(root, ("A-1", 899, None, "Orla Freight", OURS, "USD"))
    ws = ready()
    for name, money, picked in (
        ("Orla Freight, LLC", "", ["A-1"]), ("Orla Freight", " USD", ["A-1"]),
        ("Orla Freight", " CAD", []), ("Birch Catering", "", []),
    ):  # fmt: skip
        assert got(pay(ws, paid_line(77, "899.00", name, money=money))) == [picked]
    assert got(pay(ws, paid_line(77, "899.00"), "1279")) == [[]]
    # a similar name does not count when one has the very name
    orla(root, ("A-1", 899, None, "Orla Freight Canada", OURS, "USD"),
         ("A-2", 100, None, "Orla Freight", OURS, "USD"))  # fmt: skip
    assert got(pay(ready(), paid_line(77, "899.00"))) == [[]]
    # the same number in another company is another invoice
    orla(root, ("RENT-12-2026", 2500, None, "Orla Rent", OURS, "USD"), pdfs=())
    other = place["tech"] / NOT_RECORDED / "Orla Rent Inv. RENT-12-2026 12-1-2026 $1,000.00.pdf"
    invoice_pdf(other, "December 2026")
    row = only(chosen(ready(), paid_line(77, "2,500.00", "Orla Rent")))
    assert row.state == "blocked" and "1279" in row.why[0]


def test_two_currencies_are_never_added(place, ready, root):
    orla(root, ("A-1", 500, None, "Orla Freight", OURS, "USD"),
         ("A-2", 400, None, "Orla Freight", OURS, "CAD"))  # fmt: skip
    ws, line = ready(), paid_line(77, "900.00")
    assert got(pay(ws, line)) == [[]]
    plan = pay(ws, line, picks={"1599000077": ["A-1|900050", "A-2|900050"]})
    assert plan.payments[0].state == "mixed" and {r.state for r in plan.rows} == {"check"}


def test_a_paid_stamp_is_never_added_to(place, ready, root):
    orla(root, ("A-1", 899, 18, "Orla Freight", OURS, "USD"))
    pdf = next((root / AWAITING).glob("Orla*A-1*"))
    invoice_pdf(pdf, "A-1", stamp=("5599000900", "1599000001"))
    plan = pay(ready(), paid_line(77, "899.00"), picks={"1599000077": ["A-1|900050"]})
    assert only(plan).state == "blocked" and "1599000001" in only(plan).why[0]
    assert pay(ready(), paid_line(77, "899.00")).payments[0].choices == []


@pytest.mark.parametrize(
    "words", ["SAP: 5599000001", "SAP  5599000001", "Sap 5599000001", "1599000001"]
)
def test_another_sap_number_on_the_page_is_a_doubt(place, ready, root, words):
    invoice_pdf(root / NOT_RECORDED / f"{HALDEN}.pdf", words, "Halden Fiber", "77120", "$1,200.00")
    row = only(look(ready(), HALDEN_LINE))
    assert row.state != "ready" and "99000001" in " ".join(row.why)


def test_a_signed_pdf_is_a_doubt(place, ready, root):
    pdf = root / NOT_RECORDED / f"{HALDEN}.pdf"
    with pymupdf.open(pdf) as doc:
        x = doc.get_new_xref()
        doc.update_object(x, "<</Type/Sig/Filter/Adobe.PPKLite/ByteRange[0 1 2 3]>>")
        doc.xref_set_key(doc.pdf_catalog(), "Perms", f"<</DocMDP {x} 0 R>>")
        data = doc.tobytes()
    pdf.write_bytes(data)
    row = only(look(ready(), HALDEN_LINE))
    assert row.state == "check" and "signed" in row.why[0]


def test_what_is_on_the_pdf_decides_too(place, ready, root):
    ws = ready()
    pdf = root / NOT_RECORDED / f"{HALDEN}.pdf"
    clean = invoice_pdf(pdf, "Something else")
    assert "invoice number" in only(look(ws, HALDEN_LINE)).why[0]
    invoice_pdf(pdf, "77120", stamp=("5599000001", ""))
    row = only(look(ws, HALDEN_LINE))
    assert row.state == "blocked" and "5599000001" in row.why[0]
    pdf.write_bytes(clean)
    invoice_pdf(root / AWAITING / pdf.name, "77120")
    row = only(look(ws, HALDEN_LINE))
    assert row.state == "blocked" and "2 PDFs" in row.why[0]


def test_vendor_folders_are_guessed_only_with_a_tick(place, ready, root):
    record(ready())
    folder = root / VENDOR_FILES / "Halden Fiber"
    folder = folder.rename(folder.with_name("Halden Fiber Networks"))
    row = only(chosen(ready(), HALDEN_PAID))
    assert row.state == "check" and "matched by name" in row.why[0]
    (folder.with_name("Halden")).mkdir()
    assert "2 folders" in only(chosen(ready(), HALDEN_PAID)).why[0]
    for old in (folder, folder.with_name("Halden")):
        old.rename(old.with_name(old.name.replace("Halden", "Zzz")))
    row = only(chosen(ready(), HALDEN_PAID))
    assert "no folder" in row.why[0] and row.vendor_key
    # the person selects it; one that is not there is refused, and so is a way out of the folder
    ws = ready()
    first = chosen(ws, HALDEN_PAID).payments[0]
    picks = {first.number: first.picked}
    assert "Zzz" in ws.stamp_folders("1391")
    row = only(pay(ws, HALDEN_PAID, picks=picks, into={row.vendor_key: "Zzz"}))
    assert row.state == "ready" and row.goes.startswith("1391 Paid\\Zzz\\2026")
    for bad in ("..", "Zzz\\..", "Nobody"):
        row = only(pay(ws, HALDEN_PAID, picks=picks, into={row.vendor_key: bad}))
        assert row.state == "blocked" and "no longer" in row.why[0]


@pytest.mark.parametrize(
    ("have", "goes"), [("11 2026", "12 2026"), ("2026/11", "2026\\12"), ("", "2026\\12 2026")]
)
def test_each_vendors_own_month_folders(place, ready, root, have, goes):
    record(ready())
    vendor = root / VENDOR_FILES / "Halden Fiber"
    (vendor / "2026" / "11 2026").rmdir()
    (vendor / "2026").rmdir()
    (vendor / have).mkdir(parents=True, exist_ok=True)
    row = only(pay(ready(), HALDEN_PAID))
    assert row.goes == f"1391 Paid\\Halden Fiber\\{goes}"


# -- files are safe -----


def test_what_changed_since_looking_is_left_alone(place, ready, root):
    ws = ready()
    row = only(look(ws, HALDEN_LINE))
    pdf = root / NOT_RECORDED / f"{HALDEN}.pdf"
    invoice_pdf(pdf, "77120", "a newer scan")
    before = tree(root.parent.parent)
    done = stamp(ws, HALDEN_LINE, [row.id])
    assert not done.acts and "changed" in done.failed[0]
    assert tree(root.parent.parent) == before


def test_a_failed_move_takes_the_stamp_off_again(place, ready, root, monkeypatch):
    ws = ready()
    both = f"{HALDEN_LINE}\n{ORCHARD_LINE}"
    rows = look(ws, both).rows
    was = (root / NOT_RECORDED / f"{HALDEN}.pdf").read_bytes()

    def no(*a):
        raise APError("file_busy", "It is open somewhere.")

    monkeypatch.setattr(ws.stamper.pdfs, "move", no)
    done = stamp(ws, both, [r.id for r in rows])
    assert len(done.ids) == 1 and "open somewhere" in done.failed[0]
    assert (root / NOT_RECORDED / f"{HALDEN}.pdf").read_bytes() == was
    acts = {a.text: a for a in ws.activity.load()}
    assert set(acts) == {
        "Stamped Orchard Staffing OS-9, SAP 5599000413",
        "Not done: Filed Halden Fiber 77120, SAP 5599000412",
    }
    assert [a.undo is None for a in acts.values() if a.text.startswith("Not")] == [True]
    monkeypatch.undo()
    assert ws.activity.undo_batch(done.acts[0].batch)[1] == []
    assert numbers(place["tech"] / AWAITING / f"{ORCHARD}.pdf") == ()


def test_a_pdf_ap_could_not_stamp_is_not_in_the_undo(place, ready, root, monkeypatch):
    ws = ready()
    both = f"{HALDEN_LINE}\n{ORCHARD_LINE}"
    rows, real = look(ws, both).rows, ws.stamper.pdfs.add_to

    def no(path, *a):
        if "Halden" in path.name:
            raise APError("file_busy", "It is open somewhere.")
        return real(path, *a)

    monkeypatch.setattr(ws.stamper.pdfs, "add_to", no)
    done = stamp(ws, both, [r.id for r in rows])
    pdf = root / NOT_RECORDED / f"{HALDEN}.pdf"
    by_hand = pdf.rename(root / AWAITING / pdf.name)
    ws.activity.undo(done.acts[0].id)
    assert by_hand.exists() and not pdf.exists()


def test_half_done_is_said_and_can_be_undone(place, ready, root, monkeypatch):
    ws = ready()

    def no(*a):
        raise APError("file_busy", "It is open somewhere.")

    row = only(look(ws, HALDEN_LINE))
    pdf = root / NOT_RECORDED / f"{HALDEN}.pdf"
    was = pdf.read_bytes()
    with monkeypatch.context() as m:
        m.setattr(ws.stamper.pdfs, "move", no)
        m.setattr(ws.stamper.pdfs, "take_off", no)
        done = stamp(ws, HALDEN_LINE, [row.id])
    assert "History" in done.failed[0] and pdf.read_bytes() != was
    act = ws.activity.load()[0]
    assert act.text.startswith("Not finished: ")
    ws.activity.undo(act.id)
    assert pdf.read_bytes() == was


def test_without_a_saved_undo_nothing_is_touched(place, ready, root, monkeypatch):
    ws = ready()
    row = only(look(ws, HALDEN_LINE))
    before = tree(root.parent.parent)

    def no(*a):
        raise APError("file_busy", "locked")

    monkeypatch.setattr(ws.activity.doc, "update", no)
    with pytest.raises(APError, match="Nothing was changed"):
        stamp(ws, HALDEN_LINE, [row.id])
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
        look(ws, HALDEN_LINE)


def test_a_vendor_folder_that_is_a_link_is_refused(place, ready, root):
    inside = root / "AP Matching Data" / "x"
    inside.mkdir(parents=True)
    link = root / VENDOR_FILES / "Linked"
    link.symlink_to(inside, target_is_directory=True)
    pdf = root / NOT_RECORDED / f"{HALDEN}.pdf"
    with pytest.raises(APError):
        InvoicePdfs(ready().folders, sleep=lambda s: None).move(pdf, link / pdf.name)


def test_each_pdf_is_taken_back_by_itself(place, ready, root):
    ws = ready()
    both = f"{HALDEN_LINE}\n{ORCHARD_LINE}"
    done = stamp(ws, both, [r.id for r in look(ws, both).rows])
    assert len(done.acts) == 2 and len({a.batch for a in done.acts}) == 1 and done.acts[0].batch
    halden = next(a for a in done.acts if "Halden" in a.text)
    ws.activity.undo(halden.id)
    assert numbers(root / NOT_RECORDED / f"{HALDEN}.pdf") == ()
    orchard = place["tech"] / AWAITING / f"{ORCHARD}.pdf"
    assert numbers(orchard) == ("5599000413", "")
    back, failed = ws.activity.undo_batch(halden.batch)
    assert [a.text.split()[1] for a in back] == ["Orchard"] and not failed
    assert numbers(orchard) == ()


def test_undo_leaves_a_pdf_that_is_not_as_ap_left_it(place, ready, root):
    ws = ready()
    both = f"{HALDEN_LINE}\n{ORCHARD_LINE}"
    done = stamp(ws, both, [r.id for r in look(ws, both).rows])
    act = next(a for a in done.acts if "Halden" in a.text)
    new = root / AWAITING / f"{HALDEN}.pdf"
    stamped = new.read_bytes()
    new.write_bytes(changed := stamped + b"\n% a person's note")
    with pytest.raises(APError, match="nothing was undone"):
        ws.activity.undo(act.id)
    back, failed = ws.activity.undo_batch(act.batch)  # the other one still goes back
    assert len(back) == len(failed) == 1 and new.read_bytes() == changed
    assert numbers(place["tech"] / AWAITING / f"{ORCHARD}.pdf") == ()
    new.write_bytes(stamped)
    in_the_way = root / NOT_RECORDED / new.name
    in_the_way.write_bytes(b"another")
    with pytest.raises(APError, match="Another"):
        ws.activity.undo(act.id)
    in_the_way.unlink()
    new.rename(in_the_way)  # AP stopped after moving it back: undo goes on from there
    ws.activity.undo(act.id)
    assert numbers(in_the_way) == ()
    assert next(a for a in ws.activity.load() if a.id == act.id).undone


def test_a_newer_stamp_is_undone_first(place, ready, root):
    ws = ready()
    first, second = record(ws), do_pay(ws, HALDEN_PAID)
    with pytest.raises(APError, match="nothing was undone"):
        ws.activity.undo(first.acts[0].id)
    ws.activity.undo(second.acts[0].id)
    ws.activity.undo(first.acts[0].id)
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
    row = only(look(ws, HALDEN_LINE))
    assert row.state == "blocked" and "too long" in row.why[0]


def test_a_folder_that_cannot_be_read_stops_it(place, ready, monkeypatch):
    ws = ready()
    monkeypatch.setattr(
        "ap.sap_numbers._walk", lambda folder, failed: failed.append("no") or iter(())
    )
    with pytest.raises(APError, match="in full"):
        look(ws, HALDEN_LINE)


def test_the_bridge_checks_what_the_page_sends(tmp_path):
    api = Api(home=tmp_path, local=tmp_path / "l")
    for args in ((None,), (5,), ("x" * 50_000,)):
        assert api.stamp_look({"lines": args[0]})["error"]["code"] == "invalid_input"
    for more in (
        {"company": "../x"}, {"picks": {"x": []}}, {"pdfs": {"1": "../x"}}, {"into": {"1": "x"}},
        {"picks": 5},
    ):  # fmt: skip
        assert api.stamp_look({"lines": "x", **more})["error"]["code"] == "invalid_input"
    assert api.stamp_look(None)["error"]["code"] == "invalid_input"
    for rows in (None, [], ["../x"], ["a" * 24] * 500):
        assert api.stamp({"lines": "x", "rows": rows})["error"]["code"] == "invalid_input"


def test_paid_rows_stay_out(place, ready):
    assert TESSERA  # its PDF is in Paid: nothing in Pending or Recorded has its number
    row = only(look(ready(), "5599000500\tRE\t10/01/2026\tTessera Print Inv. 5501"))
    assert row.state == "blocked"


@pytest.mark.parametrize("how", ["edited", "moved away", "moved to Recorded"])
def test_a_pdf_somebody_changed_meanwhile_does_not_block_undo(place, ready, root, monkeypatch, how):
    ws = ready()
    both = f"{HALDEN_LINE}\n{ORCHARD_LINE}"
    rows, real = look(ws, both).rows, ws.stamper.pdfs.add_to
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
    done = stamp(ws, both, [r.id for r in rows])
    assert "History" not in done.failed[0]
    assert ws.activity.undo_batch(done.acts[0].batch)[1] == []
    assert numbers(place["tech"] / AWAITING / f"{ORCHARD}.pdf") == ()
    assert old.exists() == (how == "edited") and recorded.exists() == (how == "moved to Recorded")


def test_undo_leaves_a_pdf_a_person_moved_before_ap_got_to_it(place, ready, root):
    """AP stopped after writing the act down; the person filed the PDF by hand, without a stamp."""
    ws = ready()
    done = stamp(ws, HALDEN_LINE, [only(look(ws, HALDEN_LINE)).id])
    saved = done.acts[0].undo
    ws.activity.undo(done.acts[0].id)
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
    row = only(look(ready(), line))
    assert row.state == "check" and "1391" in row.why[0]


def test_an_invoice_two_payments_want_goes_to_no_third(place, ready, root):
    freight = (None, "Orla Freight", OURS, "USD")
    orla(root, ("C-1", 899, *freight), ("C-2", 500, *freight), ("C-3", 300, *freight))
    twice = f"{paid_line(77, '899.00')}\n{paid_line(78, '899.00')}"
    plan = pay(ready(), f"{twice}\n{paid_line(79, '300.00')}\n{paid_line(80, '1,399.00')}")
    assert got(plan) == [[], [], ["C-3"], []]
    assert "Another payment" in plan.payments[3].note


def test_a_payment_number_twice_is_said(place, ready):
    plan = pay(ready(), f"{HALDEN_PAID}\n{HALDEN_PAID.replace('1,200', '1,300')}")
    assert all("twice" in p.problem and not p.picked for p in plan.payments) and not plan.rows


def test_clear_cases_stay_clear(place, ready, root):
    orla(
        root,
        ("RENT-12-2026", 2500, None, "Orla Rent", OURS, "USD"),
        ("RENT-12-2026", 900, None, "Orla Rent Parking", OURS, "USD"),
        ("Q-1", 899, None, "Québec Fibre", OURS, "CAD"),
    )
    shutil.rmtree(root.parent.parent / "1280 - Rico" / "Accounts Payable" / AWAITING)
    ws = ready()
    assert only(pay(ws, paid_line(77, "2,500.00", "Orla Rent"))).state == "ready"
    assert only(pay(ws, paid_line(77, "899.00", "Quebec Fibre"))).state == "ready"


# -- the spot and the color a person chooses ----------------------------------------------------


def test_no_clear_space_is_said_first_and_a_chosen_spot_solves_it(place, ready, root):
    path = root / NOT_RECORDED / f"{HALDEN}.pdf"
    doc = pymupdf.open(stream=path.read_bytes())
    doc[0].draw_rect(doc[0].rect, fill=(0.1, 0.2, 0.4), color=None, overlay=False)
    path.write_bytes(old := doc.tobytes())
    ws = ready()
    row = only(look(ws, HALDEN_LINE))
    assert row.state == "blocked" and "no clear space" in row.why[0]
    assert row.can_place and row.lines == ["SAP 5599000412", "SAP "]
    assert stamp(ws, HALDEN_LINE, [row.id]).acts == [] and path.read_bytes() == old
    assert ws.pdf(f"{row.file_id}-plain")[1] == old

    places = {row.key: fillsign.Place(300, 40, white=True)}
    chosen = only(look(ws, HALDEN_LINE, places))
    assert (chosen.state, chosen.placed, chosen.white, chosen.key) == ("ready", True, True, row.key)
    assert chosen.id != row.id
    shown = ws.pdf(chosen.file_id)[1]
    assert fillsign.look(shown).stamp.numbers == ("5599000412", "")
    assert ws.pdf(f"{chosen.file_id}-plain")[1] == old
    # another spot than the one that was looked at is not done
    moved = {row.key: fillsign.Place(200, 40, white=True)}
    assert stamp(ws, HALDEN_LINE, [chosen.id], moved).acts == [] and path.read_bytes() == old
    done = stamp(ws, HALDEN_LINE, [chosen.id], places)
    new = root / AWAITING / path.name
    assert done.acts and b"1 1 1 rg" in new.read_bytes()
    ws.activity.undo(done.acts[0].id)
    assert path.read_bytes() == old and not new.exists()


def test_white_on_white_is_not_ready(place, ready):
    ws = ready()
    row = only(look(ws, HALDEN_LINE))
    assert row.can_place and not row.placed
    got = only(look(ws, HALDEN_LINE, {row.key: fillsign.Place(300, 500, white=True)}))
    assert got.state == "blocked" and "does not show there" in got.why[0] and got.can_place


def test_a_stamp_that_is_filled_in_has_no_spot_to_choose(place, ready, root):
    path = root / NOT_RECORDED / f"{HALDEN}.pdf"
    invoice_pdf(path, "Halden Fiber", "77120", "$1,200.00", stamp=("", "1599000077"))
    row = only(look(ready(), HALDEN_LINE))
    assert row.state != "blocked" and not row.can_place and not row.key


# -- paid with 10% withheld (1280 only) ------------------------------------------------------------


def row(number, amount, company="1280", money="USD", day=None, recorded=None):
    from types import SimpleNamespace

    return SimpleNamespace(
        id=number, number=number, amount=amount, company=company, currency=money,
        payment_date=day, date_recorded=recorded,
    )  # fmt: skip


def test_ten_percent_withheld_only_in_1280():
    one, two = row("M-1", 400.0), row("M-2", 600.0)
    assert withheld([one, two], 900.0) and not withheld([one, two], 901.0) and not withheld([], 0)
    assert not withheld([row("M-1", 1000.0, "1391")], 900.0)
    odd = [row("M-1", 100.05)]  # 90.045: what is left, or the tax, can be the rounded one
    assert withheld(odd, 90.05) and withheld(odd, 90.04) and not withheld(odd, 90.03)


def test_withheld_is_offered_but_never_ticked(place, ready, root):
    farm = (None, "Mango Farm", "1280 - Rico", "USD")
    orla(root, ("M-1", 1000, *farm), pdfs=())
    rico = root.parent.parent / "1280 - Rico" / "Accounts Payable"
    name = "Mango Farm Inv. M-1 12-1-2026 $1,000.00.pdf"
    invoice_pdf(rico / AWAITING / name, "M-1", "$1,000.00", stamp=("5599000900", ""))
    (rico / VENDOR_FILES / "Mango Farm").mkdir()
    ws, line = ready(), paid_line(77, "900.00", "Mango Farm")
    [one] = pay(ws, line, "1280").payments
    assert (one.picked, one.hint, one.state) == ([], ["M-1|900050"], "none")
    plan = pay(ws, line, "1280", picks={"1599000077": one.hint})
    assert plan.payments[0].state == "withheld" and only(plan).state == "ready"
    assert only(plan).goes == "1280 Paid\\Mango Farm\\2026\\12"


def test_the_sets_of_invoices_a_payment_fits():
    day = date(2026, 12, 18)
    a, b, c = row("A", 0.1), row("B", 0.2), row("C", 0.3)
    names = lambda ways: [[r.id for r in w] for w in ways]  # noqa: E731
    assert names(fits(30, [a, b], day)) == [["A", "B"]]  # in cents: 0.1 + 0.2 is 0.3
    assert sorted(names(fits(30, [a, b, c], day))) == [["A", "B"], ["C"]]
    done = row("C", 0.3, recorded=day)
    assert names(fits(30, [a, b, done], day)) == [["C"]]  # recorded comes before pending
    dated = [row("A", 0.1, day=day), row("B", 0.2, day=day)]
    assert names(fits(30, [*dated, done], day)) == [["A", "B"]]  # the tracker's date before both
    credit = [row("D", 5.0, day=day), row("E", 1.0, day=day), row("F", -1.0, day=day)]
    assert names(fits(500, credit, day)) == [["D", "E", "F"]]  # all of that day, though D fits too
    many = [row(str(n), float(2**n)) for n in range(13)]
    assert names(fits(400, many, day)) == [["2"]] and fits(300, many, day) == []


def test_a_slower_older_look_does_not_replace_the_newer(place, ready, monkeypatch):
    ws = ready()
    row = only(look(ws, HALDEN_LINE))
    places = {row.key: fillsign.Place(300, 500)}
    real, newer = stamping.Stamper._jobs, []

    def slow(self, *args):
        plan = real(self, *args)
        if not newer:  # while the first looks, the second starts and ends
            newer.append(None)
            newer[0] = only(look(ws, HALDEN_LINE, places))
        return plan

    monkeypatch.setattr(stamping.Stamper, "_jobs", slow)
    look(ws, HALDEN_LINE)
    assert ws.pdf(newer[0].file_id)


# -- what the review of the payments found ------------------------------------------------------
def test_an_invoice_ap_cannot_stamp_is_offered_not_selected(place, ready, root):
    """One of the two PDFs is missing: nothing is filed until a person agrees."""
    freight = (None, "Orla Freight", OURS, "USD")
    orla(root, ("A-1", 500, *freight), ("A-2", 700, *freight), pdfs=("A-1",))
    plan = pay(ready(), paid_line(77, "1,200.00"))
    (one,) = plan.payments
    assert one.picked == [] and plan.rows == [] and one.note
    assert sorted(i.split("|")[0] for i in one.hint) == ["A-1", "A-2"]


def test_what_ap_only_offers_is_free_for_another_payment(place, ready, root):
    freight = (None, "Orla Freight", OURS, "USD")
    orla(root, ("A-1", 500, *freight), ("A-2", 700, *freight), pdfs=("A-1",))
    plan = pay(ready(), f"{paid_line(77, '1,200.00')}\n{paid_line(78, '1,200.00')}")
    assert not any(c.taken for p in plan.payments for c in p.choices)


def test_a_pdf_in_recorded_counts_as_recorded(place, ready, root):
    """The tracker does not have the date yet, but the PDF is in Recorded with its number."""
    orla(root, ("A-1", 899, None, "Orla Freight", OURS, "USD"))
    plan = pay(ready(), paid_line(77, "899.00"))
    assert [c.recorded for c in plan.payments[0].choices] == [True]


def test_a_date_in_front_of_a_payment_line_is_no_reason_to_lose_it(place, ready, root):
    line = "12/18/2026\t" + HALDEN_PAID
    plan = pay(ready(), line)
    assert len(plan.payments) + len(plan.unread) == 1  # read, or said


def test_many_invoices_with_two_answers_are_never_matched(place, ready, root):
    freight = (None, "Orla Freight", OURS, "USD")
    orla(root, *[(f"M-{n}", 100, *freight) for n in range(14)])
    (one,) = pay(ready(), paid_line(77, "300.00")).payments
    assert one.picked == [] and one.state != "match"


def test_a_stop_while_filing_is_settled_at_the_next_look(place, ready, root, monkeypatch):
    """AP was closed after it wrote down what it was about to do: the PDF was not touched."""
    ws = ready()
    ask = Ask(HALDEN_LINE)
    row = only(ws.stamp_look(ask))
    before = tree(root.parent.parent)

    class Closed(BaseException):
        pass

    def stop(*a):
        raise Closed

    monkeypatch.setattr(type(ws.stamper.pdfs), "add_to", stop)
    with pytest.raises(Closed):
        ws.stamp(ask, [row.id])
    monkeypatch.undo()
    for module in ("ap.sap_numbers", "ap.moving", "ap.io.invoice_pdfs"):
        monkeypatch.setattr(f"{module}.LONGEST", 1000)
    again = ready()
    assert again.snapshot().recorded == {}
    (act,) = [a for a in again.activity.load() if a.kind == "stamp"]
    assert act.text.startswith("Not done: ") and act.undo is None
    after = tree(root.parent.parent)
    assert {k for k in before if before[k] != after.get(k) and k.endswith(".pdf")} == set()
    assert only(look(again, HALDEN_LINE)).state == "ready"


def test_a_payment_stamped_in_acrobat_is_still_to_enter(place, ready, root):
    """The number was on the PDF already: AP only moves it, and the tracker still needs the date."""
    pdf = root / AWAITING / f"{HALDEN}.pdf"
    (root / NOT_RECORDED / pdf.name).unlink()
    invoice_pdf(pdf, "77120", "$1,200.00", stamp=("5599000412", "1599000077"))
    ws = ready()
    plan = chosen(ws, HALDEN_PAID)
    done = ws.stamp(Ask(HALDEN_PAID, company="1391",
                        picks={p.number: p.picked for p in plan.payments}),
                    [r.id for r in plan.rows])  # fmt: skip
    assert len(done.acts) == 1 and "77120|900001" in ws.snapshot().paid


def test_the_recorded_stamp_and_the_payment_stamp_are_two_acts(place, ready, root):
    ws = ready()
    first = ws.stamp(Ask(HALDEN_LINE), [only(look(ws, HALDEN_LINE)).id]).acts[0].id
    do_pay(ws, HALDEN_PAID)
    snap = ws.snapshot()
    (key,) = snap.paid
    assert snap.recorded[key].stamp == first != snap.paid[key].act


def test_a_file_name_copied_down_is_said_also_when_the_pdf_is_selected(place, ready, root):
    """The PDF is the right one, the tracker row that names it is not: its number is no credit to
    that other invoice."""
    rows = [list(r) for r in ROWS]
    other = list(rows[0])
    other[4], other[7], rows[0][15] = 77121, 555, ""
    save_tracker(root / "2026 Accounts Payable.xlsx", [*rows, other])
    ws = ready()
    ask = Ask(HALDEN_LINE, pdfs={"5599000412": pdf_id(ws, "Halden Fiber")})
    row = only(ws.stamp_look(ask))
    assert row.state == "check" and "on another invoice" in " ".join(row.why)
    ws.stamp(ask, [row.id])
    assert [k.split("|")[0] for k in ws.snapshot().recorded] == ["77120"]


def test_a_selected_pdf_is_still_known_after_it_is_filed(place, ready, root):
    ws, line = ready(), "5599000412 other text"
    ask = Ask(line, pdfs={"5599000412": pdf_id(ws, "Halden Fiber")})
    done = ws.stamp(ask, [only(ws.stamp_look(ask)).id])
    assert only(ws.stamp_look(ask)).state == "done"
    # one SAP number is one invoice: not on a second PDF as well
    invoice_pdf(root / NOT_RECORDED / "Halden Fiber Inv. 9 12-1-2026 $5.00.pdf", "9")
    second = Ask(line, pdfs={"5599000412": pdf_id(ws, "Halden Fiber Inv. 9 ")})
    row = only(ws.stamp_look(second))
    assert row.state == "blocked" and "already on Halden Fiber Inv. 77120" in row.why[0]
    ws.activity.undo(done.acts[0].id)
    assert only(ws.stamp_look(second)).state != "blocked"


def test_a_payments_selected_pdf_after_it_is_filed_and_another_vendors(place, ready, root):
    orla(root, ("A-1", 899, None, "Orla Freight", OURS, "USD"))
    ws, line = ready(), paid_line(77, "899.00")
    key = "1599000077|A-1|900050"
    ask = Ask(line, company="1391", picks={"1599000077": ["A-1|900050"]},
              pdfs={key: pdf_id(ws, "Orla Freight Inv. A-1")})  # fmt: skip
    ws.stamp(ask, [only(ws.stamp_look(ask)).id])
    assert only(ws.stamp_look(ask)).state == "done"


def test_a_payments_pdf_of_another_vendor_is_said(place, ready, root):
    orla(root, ("RENT-1", 899, None, "Orla Freight", OURS, "USD"), pdfs=())
    name = "Zed Realty Inv. RENT-1 12-1-2026 $899.00.pdf"
    invoice_pdf(root / AWAITING / name, "RENT-1", stamp=("5599000900", ""))
    (root / VENDOR_FILES / "Zed Realty").mkdir(parents=True)
    ws = ready()
    ask = Ask(paid_line(77, "899.00"), company="1391", picks={"1599000077": ["RENT-1|900050"]},
              pdfs={"1599000077|RENT-1|900050": pdf_id(ws, "Zed")})  # fmt: skip
    row = only(ws.stamp_look(ask))
    assert "The tracker says Orla Freight." in row.why, row
    assert row.state == "check"


SECOND = "Halden Fiber Inv. 9 12-1-2026 $5.00"


def test_the_lines_own_pdf_is_refused_when_its_number_is_on_another(place, ready, root):
    ws, own = ready(), root / NOT_RECORDED / f"{HALDEN}.pdf"
    keep = own.read_bytes()
    own.unlink()
    invoice_pdf(root / NOT_RECORDED / f"{SECOND}.pdf", "9")
    ask = Ask(HALDEN_LINE, pdfs={"5599000412": pdf_id(ws, "Halden Fiber Inv. 9")})
    ws.stamp(ask, [only(ws.stamp_look(ask)).id])
    own.write_bytes(keep)  # it arrives after all
    row = only(look(ws, HALDEN_LINE))
    assert row.state == "blocked" and "already on Halden Fiber Inv. 9" in row.why[0]


@pytest.mark.parametrize("how", ["renamed", "stamped before AP moved it"])
def test_a_number_ap_used_before_is_never_simply_ready(place, ready, root, how):
    if how != "renamed":
        invoice_pdf(root / NOT_RECORDED / f"{HALDEN}.pdf", "77120", stamp=("5599000412", ""))
    ws, line = ready(), "5599000412 other text"
    ask = Ask(line, pdfs={"5599000412": pdf_id(ws, "Halden Fiber")})
    ws.stamp(ask, [only(ws.stamp_look(ask)).id])
    filed = root / AWAITING / f"{HALDEN}.pdf"
    if how == "renamed":
        filed.rename(filed.with_name("another name.pdf"))
    invoice_pdf(root / NOT_RECORDED / f"{SECOND}.pdf", "9")
    row = only(
        ws.stamp_look(Ask(line, pdfs={"5599000412": pdf_id(ws, "Halden Fiber Inv. 9")}))
    )
    if how == "renamed":  # it cannot be told: the person looks, and it starts without a tick
        assert row.state == "check" and row.doubt and "put this number on" in row.why[0]
    else:
        assert row.state == "blocked" and "already on" in row.why[0]


def test_a_file_name_copied_down_does_not_leave_the_pdf_behind(place, ready, root):
    rows = [list(r) for r in ROWS]
    other = list(rows[0])
    other[4], other[7] = 77121, 555
    save_tracker(root / "2026 Accounts Payable.xlsx", [*rows, other])
    ws = ready()
    first = "5599000413\tRE\t12/01/2026\tHalden Fiber Inv. 77121\t555.00-"
    rows = ws.stamp_look(Ask(f"{first}\n{HALDEN_LINE}")).rows
    (row,) = [r for r in rows if r.given == ["5599000412"]]
    assert row.moves and row.goes == "1391 Recorded"


def test_a_payment_number_on_another_invoices_pdf_is_said(place, ready, root):
    who = ("Orla Freight", OURS, "USD")
    orla(root, ("A-1", 899, None, *who), ("A-2", 899, None, *who), pdfs=())
    name = "Zed Realty Inv. A-1 12-1-2026 $899.00.pdf"
    invoice_pdf(root / AWAITING / name, "A-1", stamp=("5599000900", "1599000077"))
    (root / VENDOR_FILES / "Zed Realty").mkdir(parents=True)
    ws = ready()
    ask = Ask(paid_line(77, "899.00"), company="1391", picks={"1599000077": ["A-2|900050"]},
              pdfs={"1599000077|A-2|900050": pdf_id(ws, "Zed")})  # fmt: skip
    row = only(ws.stamp_look(ask))
    assert row.state == "check" and "The tracker says invoice A-2." in row.why


@pytest.mark.parametrize("bad", [5, [5], [{"from": "a", "to": "b", "sap": ["x"]}]])
def test_a_damaged_history_does_not_stop_filing(place, ready, bad):
    ws = ready()
    ws.activity.add("stamp", "Filed something", {"do": "stamp", "files": bad})
    assert only(ws.stamper.look(Ask(HALDEN_LINE), *ws._for_stamping())).state == "ready"


def test_a_credit_memos_line_says_cr():
    text = "Halden Fiber Cr. CM-7\t200.00\n5599000415\tRE\t12/02/2026\tAcme Cr. Union Inv. 5"
    (one, two), _ = read_lines("5599000414\tRE\t12/02/2026\t" + text)
    assert (one.vendor, one.invoice, one.amount) == ("Halden Fiber", "CM-7", 200.0)
    assert (two.vendor, two.invoice) == ("Acme Cr. Union", "5")
