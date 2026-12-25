"""File Issues: giving a misnamed PDF the name the tracker has, and the old one back."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from ap.errors import APError
from ap.io import invoice_pdfs
from ap.io.invoice_pdfs import InvoicePdfs, digest
from ap.renaming import new_name

from .conftest import AWAITING, NOT_RECORDED, VENDOR_FILES, d, save_tracker, tree
from .test_moving import BOTH, real, row  # noqa: F401
from .test_sap_numbers import invoice_pdf, look, place, stamp  # noqa: F401

NAME = "Halden Fiber Inv. HF-88 12-1-2026 $55.00"
WRONG = "Halden Fiber Inv. HF-88 12-13-2026 $55.00"


@pytest.fixture
def folder(place, root) -> Path:  # noqa: F811
    (root / NOT_RECORDED / "Halden Fiber Inv. 77120 12-1-2026 $1,200.00.pdf").unlink()
    invoice_pdf(root / NOT_RECORDED / f"{WRONG}.pdf", "Halden Fiber", "HF-88")
    return root / NOT_RECORDED


@pytest.fixture
def world(folder, real):  # noqa: F811
    def make(*rows):
        return real(*(rows or [row("HF-88", NAME)]))

    return make


def only(ws):
    (one,) = ws.look_renames()
    return one


def tracker(root, *rows):
    save_tracker(root / "2026 Accounts Payable.xlsx", list(rows))


def refused(ws, folder, *words):
    """Blocked with these words, and a click changes nothing either."""
    before, one = tree(folder.parent), only(ws)
    assert one.state == "blocked" and all(w in one.why[0] for w in words), one
    with pytest.raises(APError) as why:
        ws.rename(one.key, one.id)
    assert why.value.message == one.why[0] and tree(folder.parent) == before
    assert not ws.activity.load()


def renames(ws):
    return [f for f in ws.snapshot().files if f.kind == "rename"]


def test_it_gets_the_trackers_name_and_the_old_one_back(world, folder):
    ws, old, new = world(), folder / f"{WRONG}.pdf", folder / f"{NAME}.pdf"
    before, data = tree(folder), old.read_bytes()
    one = only(ws)
    assert (one.state, one.was, one.name, one.why) == ("ready", old.name, new.name, [])
    assert tree(folder) == before
    done = ws.rename(one.key, one.id)
    assert not old.exists() and new.read_bytes() == data and not done.failed
    (act,) = done.acts
    assert act.kind == "rename"
    assert act.text == f"Renamed Halden Fiber HF-88, previously “{WRONG}.pdf”"
    assert "open" not in act.undo["files"][0]
    assert not renames(ws) and not ws.look_renames()
    assert ws.pdf_path(ws.snapshot().invoices[0].file_id) == new
    ws.refresh_now()
    assert not renames(ws)
    ws.activity.undo(act.id)
    assert tree(folder) == before and old.read_bytes() == data
    ws.refresh_now()
    assert len(renames(ws)) == 1


@pytest.mark.parametrize("name", [f"{NAME}.pdf", NAME.upper() + ".PDF"])
def test_a_taken_name_is_never_replaced(world, folder, monkeypatch, name):
    ws = world()
    one = only(ws)
    write = ws.activity.add_all

    def meanwhile(*a, **k):
        acts = write(*a, **k)
        (folder / name).write_bytes(b"%PDF somebody's")
        return acts

    monkeypatch.setattr(ws.activity, "add_all", meanwhile)
    done = ws.rename(one.key, one.id)
    assert not done.acts and "with this name already" in done.failed[0]
    assert "half done" not in done.failed[0]
    assert (folder / name).read_bytes() == b"%PDF somebody's" and (folder / f"{WRONG}.pdf").exists()
    (act,) = ws.activity.load()
    assert act.text.startswith("Not done: ") and act.undo is None


def test_a_taken_name_blocks_it(world, folder):
    ws = world()
    os.mkdir(folder / f"{NAME.lower()}.pdf")  # whatever it is, and in lower case
    refused(ws, folder, "with this name is in the folder")


def test_the_file_itself_refuses_too(world, folder):
    pdfs = InvoicePdfs(world().folders, sleep=lambda s: None)
    old = folder / f"{WRONG}.pdf"
    sha = digest(old.read_bytes())
    for name in ("../x.pdf", "sub/x.pdf", "x.txt"):
        with pytest.raises((APError, ValueError)):
            pdfs.rename(old, name, sha)
    with pytest.raises(APError) as why:
        pdfs.rename(old, "x.pdf", "0" * 64)
    assert why.value.code == "changed" and old.exists()


@pytest.mark.parametrize(("name", "why"), [
    ("Halden Inv. HF/88 12-1-2026", "does not allow: /"),
    ("Halden Inv. HF-88: 12-1-2026", "does not allow: :"),
    ("Halden Inv. HF-88 $55.00.", "ends with a space or a period"),
    ("Halden Inv. HF-88 .pdf", "ends with a space or a period"),
    ("Halden\nInv. HF-88", "hidden character"),
    ("Halden Inv.\u00a0HF-88", "hidden character"),
    ("CON", "Windows does not allow"),
    ("lpt1.HF-88", "Windows does not allow"),
    ("~$HF-88", "Windows does not allow"),
    (" .pdf", "blank"),
    ("", "blank"),
])  # fmt: skip
def test_names_windows_does_not_take(name, why):
    with pytest.raises(APError) as exc:
        new_name(name)
    assert why in exc.value.message


def test_the_ending_stays():
    assert new_name(" HF-88.PDF ") == new_name("HF-88") == "HF-88.pdf"


def test_a_name_windows_does_not_take_blocks_it(world, folder):
    refused(world(row("HF-88", NAME.replace("$", "?"))), folder, "does not allow: ?")


def test_a_path_too_long_for_windows(world, folder, monkeypatch):
    ws = world()
    monkeypatch.setattr(invoice_pdfs, "LONGEST", 60)
    refused(ws, folder, "too long")


def test_an_invoice_entered_twice(world, folder):
    ws = world(row("HF-88", NAME), row("HF-88", NAME))
    before = tree(folder)
    found = ws.look_renames()
    assert found and all("more than once" in r.why[0] for r in found)
    for r in found:
        with pytest.raises(APError):
            ws.rename(r.key, r.id)
    assert tree(folder) == before


def test_two_invoices_for_one_pdf(world, folder):
    other = row("HF-88", WRONG, vendor="Fiber Works")
    other[2] = 900002
    ws = world(row("HF-88", NAME), other)
    before = tree(folder)
    found = ws.look_renames()
    assert found and all(r.state == "blocked" for r in found) and tree(folder) == before


def test_another_row_has_this_pdfs_name(world, folder):
    other = row("ZP-4", WRONG, vendor="Zeta Power")
    other[2] = 900002
    ws = world(row("HF-88", NAME))
    ws._snapshot = ws._snapshot.model_copy(update={"invoices": [
        *ws._snapshot.invoices,
        ws._snapshot.invoices[0].model_copy(update={
            "id": "ZP-4|900002", "number": "ZP-4", "vendor": "Zeta Power", "vendor_id": "900002",
            "file_name": WRONG, "file_id": ""}),
    ]})  # fmt: skip
    one = only(ws)
    assert one.state == "blocked" and one.why == ["Zeta Power ZP-4 fits this PDF too."]


def test_two_rows_with_one_file_name(world, folder):
    other = row("ZP-4", NAME, vendor="Zeta Power")
    other[2] = 900002
    refused(world(row("HF-88", NAME), other), folder, "Zeta Power ZP-4 has the same File Name")


@pytest.mark.parametrize("where", [NOT_RECORDED, AWAITING])
def test_two_pdfs_for_one_invoice(world, folder, root, where):
    ws = world()
    invoice_pdf(root / where / "Halden Fiber Inv. HF-88 12-14-2026 $55.00.pdf", "another")
    refused(ws, folder, "Another PDF fits this invoice")


def test_a_second_pdf_of_a_paid_invoice(world, folder, root):
    paid = root / VENDOR_FILES / "Halden Fiber" / "2026" / "12 2026"
    (folder / f"{WRONG}.pdf").unlink()
    invoice_pdf(paid / f"{WRONG}.pdf", "x", stamp=BOTH)
    ws = world(row("HF-88", NAME, recorded=d(12, 15), paid=d(12, 18)))
    assert only(ws).state == "ready"
    invoice_pdf(paid.parent / "Halden Fiber Inv. HF-88 12-14-2026 $55.00.pdf", "another")
    refused(ws, paid, "Another PDF fits this invoice")


def test_a_file_name_for_another_number(world, folder):
    refused(world(row("HF-88", NAME.replace("88", "89"))), folder, "invoice number HF-88")


def test_a_folder_that_was_not_read(world, folder, monkeypatch):
    ws = world()
    from ap import renaming

    def partly(*a):
        out = list_pdfs(*a)
        out.warnings.append("The 1391 folder could not be read in full.")
        return out

    list_pdfs = renaming.list_pdfs
    monkeypatch.setattr(renaming, "list_pdfs", partly)
    refused(ws, folder, "could not be read in full")


@pytest.mark.parametrize(("rows", "why"), [
    ([row("HF-88", NAME.replace("$55", "$56"))], "changed since you looked"),
    ([row("HF-88", None)], "blank"),
    ([row("HF-90", NAME)], "not in the tracker any more"),
    ([row("HF-88", NAME), row("HF-88", NAME)], "more than once"),
])  # fmt: skip
def test_the_tracker_is_read_again_at_the_click(world, folder, root, rows, why):
    ws = world()
    one = only(ws)
    tracker(root, *rows)
    before = tree(folder)
    with pytest.raises(APError) as exc:
        ws.rename(one.key, one.id)
    assert why in exc.value.message and tree(folder) == before and not ws.activity.load()


def test_another_pdf_since_the_look(world, folder):
    ws = world()
    one = only(ws)
    invoice_pdf(folder / f"{WRONG}.pdf", "somebody changed it")
    before = tree(folder)
    with pytest.raises(APError) as exc:
        ws.rename(one.key, one.id)
    assert "changed since you looked" in exc.value.message and tree(folder) == before


def test_changed_just_before_the_rename(world, folder, monkeypatch):
    ws, old = world(), folder / f"{WRONG}.pdf"
    one, write = only(ws), ws.activity.add_all

    def swapped(*a, **k):
        acts = write(*a, **k)
        invoice_pdf(old, "somebody changed it")
        return acts

    monkeypatch.setattr(ws.activity, "add_all", swapped)
    done = ws.rename(one.key, one.id)
    assert not done.moved and "changed" in done.failed[0] and old.exists()
    assert not (folder / f"{NAME}.pdf").exists()


def test_a_pdf_that_is_gone(world, folder):
    ws = world()
    (folder / f"{WRONG}.pdf").unlink()
    refused(ws, folder, "not found")


def test_the_page_can_only_name_what_ap_showed(world):
    ws = world()
    with pytest.raises(APError):
        ws.rename("no such issue", "0" * 24)
    with pytest.raises(APError):
        ws.rename(only(ws).key, "0" * 24)


def test_an_open_pdf_is_tried_again_then_said(world, folder, monkeypatch):
    ws = world()
    one, tries, link = only(ws), [], os.link

    def held(*a, **k):
        tries.append(a)
        raise PermissionError(13, "in use")

    monkeypatch.setattr("os.link", held)
    monkeypatch.setattr("os.rename", held)
    done = ws.rename(one.key, one.id)
    assert len(tries) > 3 and "is open somewhere. Close it" in done.failed[0]
    assert (folder / f"{WRONG}.pdf").exists() and ws.activity.load()[0].undo is None
    monkeypatch.setattr("os.link", link)


def test_numbers_on_it_stay_and_are_said(world, folder):
    data = invoice_pdf(folder / f"{WRONG}.pdf", "x", stamp=("5599000412", ""))
    ws = world()
    one = only(ws)
    assert one.state == "check" and "may be recorded already" in one.why[0]
    ws.rename(one.key, one.id)
    assert (folder / f"{NAME}.pdf").read_bytes() == data
    assert not ws.snapshot().recorded and not ws.snapshot().paid


def test_a_file_name_that_differs_from_its_own_row(world):
    one = only(world(row("HF-88", NAME, amount=56, day=d(12, 2))))
    assert one.state == "check" and "Invoice Date and Amount" in one.why[0]


def test_another_vendor_in_the_old_name(world, folder):
    (folder / f"{WRONG}.pdf").rename(folder / "Zeta Inv. 1234567 12-13-2026 $55.00.pdf")
    one = only(world(row(1234567, NAME.replace("HF-88", "1234567"))))
    assert one.state == "check" and "vendor Zeta" in one.why[0]


def test_no_history_no_rename(world, folder, monkeypatch):
    ws = world()
    one, before = only(ws), tree(folder)

    def locked(change):
        raise APError("file_busy", "locked")

    monkeypatch.setattr(ws.activity.doc, "update", locked)
    with pytest.raises(APError):
        ws.rename(one.key, one.id)
    assert tree(folder) == before


class Stopped(BaseException):
    """AP was closed at this moment."""


@pytest.mark.parametrize("after", [False, True])
def test_stopped_between_the_history_and_the_rename(world, folder, monkeypatch, after):
    ws, old, new = world(), folder / f"{WRONG}.pdf", folder / f"{NAME}.pdf"
    one, rename = only(ws), ws.stamper.pdfs.rename

    def stop(*a):
        if after:
            rename(*a)
        raise Stopped

    monkeypatch.setattr(ws.stamper.pdfs, "rename", stop)
    with pytest.raises(Stopped):
        ws.rename(one.key, one.id)
    monkeypatch.undo()
    for module in ("ap.sap_numbers", "ap.moving", "ap.io.invoice_pdfs"):
        monkeypatch.setattr(f"{module}.LONGEST", 1000)
    ws.refresh_now()
    ws.snapshot()
    (act,) = ws.activity.load()
    assert (new.exists(), old.exists()) == (after, not after)
    if after:
        assert not act.text.startswith("Not") and not renames(ws)
        ws.activity.undo(act.id)
        assert old.exists() and not new.exists()
    else:
        assert act.text.startswith("Not done: ") and act.undo is None
        assert only(ws).state == "ready"


# -- taking it back -------------------------------------------------------------------------------
def renamed(ws):
    one = only(ws)
    return ws.rename(one.key, one.id).acts[0]


@pytest.mark.parametrize("name", [f"{WRONG}.pdf", WRONG.upper() + ".PDF"])
def test_undo_never_takes_a_name_in_use(world, folder, name):
    ws = world()
    act = renamed(ws)
    (folder / name).write_bytes(b"%PDF another")
    before = tree(folder)
    with pytest.raises(APError):
        ws.activity.undo(act.id)
    assert tree(folder) == before and ws.activity.load()[0].undone is None


def test_undo_only_the_same_pdf(world, folder):
    ws = world()
    act = renamed(ws)
    invoice_pdf(folder / f"{NAME}.pdf", "somebody changed it")
    before = tree(folder)
    with pytest.raises(APError) as why:
        ws.activity.undo(act.id)
    assert "changed or moved since" in why.value.message and tree(folder) == before


def test_named_back_by_hand_is_undone(world, folder):
    ws = world()
    act = renamed(ws)
    (folder / f"{NAME}.pdf").rename(folder / f"{WRONG}.pdf")
    before = tree(folder)
    ws.activity.undo(act.id)
    assert tree(folder) == before


def test_renamed_then_moved_and_both_taken_back(folder, real, root):  # noqa: F811
    ws = real(row("HF-88", NAME, recorded=d(12, 15)))  # in the wrong folder and misnamed
    before, first = tree(root), renamed(ws)
    (move,) = ws.look_moves({})
    assert not any("name" in w for w in move.why)
    second = ws.move([move.id], {}).acts[0]
    assert (root / AWAITING / f"{NAME}.pdf").exists() and not renames(ws)
    with pytest.raises(APError):
        ws.activity.undo(first.id)
    ws.activity.undo(second.id)
    ws.activity.undo(first.id)
    assert set(tree(root)) == set(before) | {k for k in tree(root) if "Matching" in k}


# -- what the independent review found -------------------------------------------------------------
@pytest.mark.parametrize(("number", "name"), [
    ("HF-8", NAME),
    (12, "Halden Fiber Inv. 345 12-1-2026 $55.00"),  # only its date has a 12
])  # fmt: skip
def test_the_file_name_has_exactly_this_number(world, folder, number, name):
    says = f"Halden Fiber Inv. {number} 12-13-2026 $55.00.pdf"
    (folder / f"{WRONG}.pdf").rename(folder / says)
    refused(world(row(number, name)), folder, f"invoice number {number}")


@pytest.mark.parametrize("kind", ["stamp", "move"])
def test_filed_then_renamed_is_not_offered_back(folder, real, kind):  # noqa: F811
    invoice_pdf(folder / f"{WRONG}.pdf", "Halden Fiber", "HF-88", "$55.00")
    line = "5599000412\tRE\t12/01/2026\tHalden Fiber Inv. HF-88\t55.00-"
    ws = real(row("HF-88", NAME, recorded=d(12, 15) if kind == "move" else None))
    if kind == "stamp":
        first = stamp(ws, line, [look(ws, line).rows[0].id]).acts[0]
        ws.refresh_now()
    else:
        first = ws.move([ws.look_moves({})[0].id], {}).acts[0]
    second = renamed(ws)
    assert not ws.look_moves({}) and not [f for f in ws.snapshot().files if f.kind == "move"]
    if kind == "stamp":
        ws.refresh_now()
        assert not [f for f in ws.snapshot().files if f.kind == "move"]
    with pytest.raises(APError) as why:
        ws.activity.undo(first.id)
    assert "first" in why.value.message and second.text in why.value.message
    ws.activity.undo(second.id)
    ws.activity.undo(first.id)
    assert (folder / f"{WRONG}.pdf").exists()


@pytest.mark.parametrize("name", [
    "HF-88", "hf 88", "Halden Fiber HF-88 corrected", "Halden Fiber Inv. HF-88",
    "Halden Fiber Inv HF-88 (1)", "Halden Fiber Inv. HF-88 rev 12-1-2026 $55.00",
    "Halden_HF-88_new", "scan HF-88-corrected",
])  # fmt: skip
def test_a_second_pdf_with_a_looser_name(world, folder, name):
    ws = world()
    invoice_pdf(folder / f"{name}.pdf", "another")
    refused(ws, folder, "Another PDF fits this invoice")


@pytest.mark.parametrize(("number", "name"), [
    ("HF-88", "Halden Fiber HF-881"),
    ("HF-88", "Halden Fiber HF-88-2"),
    ("HF-88", "Zeta Power HF-88"),
    (12, "Halden Fiber Inv. 77 12-1-2026 $12.00"),
    (12, "Halden Fiber 77 1-12-2026 $1,012.00"),
    (12, "Halden Fiber HF-12"),
    (1, "Halden Fiber 77 (1)"),
])  # fmt: skip
def test_a_pdf_of_something_else_is_no_second_one(world, folder, number, name):
    (folder / f"{WRONG}.pdf").rename(
        folder / f"Halden Fiber Inv. {number} 12-13-2026 $55.00.pdf")  # fmt: skip
    zeta = row("ZP-4", "Zeta Power Inv. ZP-4 12-1-2026 $5.00", vendor="Zeta Power", amount=5)
    zeta[2] = 900002
    ws = world(row(number, f"Halden Fiber Inv. {number} 12-1-2026 $55.00"), zeta)
    invoice_pdf(folder / f"{name}.pdf", "another")
    assert only(ws).state == "ready", only(ws)


def test_a_looser_name_in_another_company(world, folder, place):  # noqa: F811
    ws = world()
    invoice_pdf(place["tech"] / NOT_RECORDED / "HF-88.pdf", "another")
    assert only(ws).state == "ready"


def test_the_pdf_of_another_invoice_with_a_longer_number(world, folder):
    other = "Halden Fiber Inv. HF-88-A 12-1-2026 $5.00"
    invoice_pdf(folder / f"{other}.pdf", "another")
    ws = world(row("HF-88", NAME), row("HF-88-A", other, amount=5))
    assert only(ws).state == "ready"


def test_dates_typed_as_text(world, folder, root):
    (folder / f"{WRONG}.pdf").unlink()
    invoice_pdf(root / AWAITING / f"{WRONG}.pdf", "x", stamp=("5599000412", ""))
    line = row("HF-88", NAME, recorded="12/15/2026", day="12/01/2026")
    line[13] = None
    ws = world(line)
    one = only(ws)
    assert one.state == "ready", one
    assert not ws.rename(one.key, one.id).failed


@pytest.mark.parametrize("change", [{"day": d(12, 2)}, {"amount": 56}])
def test_the_date_and_amount_are_the_trackers_now(world, folder, root, change):
    ws = world()
    one = only(ws)
    tracker(root, row("HF-88", NAME, **change))
    before = tree(folder)
    with pytest.raises(APError) as why:
        ws.rename(one.key, one.id)
    assert "changed since you looked" in why.value.message and tree(folder) == before


def test_undo_names_the_newest_act_first(folder, real, root):  # noqa: F811
    ws = real(row("HF-88", NAME, recorded=d(12, 15)))
    first = renamed(ws)
    second = ws.move([ws.look_moves({})[0].id], {}).acts[0]
    tracker(root, row("HF-88", NAME.replace("12-1-", "12-2-"), recorded=d(12, 15)))
    ws.refresh_now()
    third = renamed(ws)
    for act, newest in ((first, third), (second, third)):
        with pytest.raises(APError) as why:
            ws.activity.undo(act.id)
        assert newest.text in why.value.message
    for act in (third, second, first):
        ws.activity.undo(act.id)
    assert (folder / f"{WRONG}.pdf").exists()


def test_an_old_path_undo_could_not_restore(world, folder, monkeypatch):
    ws = world()
    monkeypatch.setattr(invoice_pdfs, "LONGEST", len(str(folder / f"{NAME}.pdf")))
    refused(ws, folder, "Undo could not")


def test_stopped_then_moved_by_hand_keeps_undo(world, folder, root, monkeypatch):
    ws, new = world(), folder / f"{NAME}.pdf"
    one, rename = only(ws), ws.stamper.pdfs.rename

    def stop(*a):
        rename(*a)
        raise Stopped

    monkeypatch.setattr(ws.stamper.pdfs, "rename", stop)
    with pytest.raises(Stopped):
        ws.rename(one.key, one.id)
    monkeypatch.setattr(ws.stamper.pdfs, "rename", rename)
    away = root / AWAITING / new.name
    new.rename(away)
    ws.snapshot()
    (act,) = ws.activity.load()
    assert act.text.startswith("Not finished: ") and act.undo
    away.rename(new)
    ws.activity.undo(act.id)
    assert (folder / f"{WRONG}.pdf").exists()


@pytest.mark.parametrize("name", [
    "Halden Fiber HF-88", "Halden Fiber HF-88 rev 12-1-2026 $55.00",
    "Halden Fiber Inv. HF-88 rev 12-1-2026 $55.00", "Halden Fiber 12-1-2026",
])  # fmt: skip
def test_a_file_name_ap_cannot_read_is_called_that(world, folder, name):
    refused(world(row("HF-88", name)), folder, "format of the tracker’s File Name could not be read")


@pytest.mark.parametrize(("number", "name"), [
    ("HF88", "Halden Fiber HF-88"),
    ("HF-88", "Halden Fiber HF88"),
    (10012345, "Halden Fiber 1001-2345"),
    ("1001-2345", "Halden Fiber 10012345"),
    ("HF-88", "HFN Inv. HF-88 12-1-2026 $55.00"),
    (4471, "INV-4471"),
    (4471, "Halden Fiber INV4471 new"),
    ("INV-4471", "Halden Fiber 4471"),
])  # fmt: skip
def test_a_second_pdf_with_its_number_written_another_way(world, folder, number, name):
    (folder / f"{WRONG}.pdf").rename(
        folder / f"Halden Fiber Inv. {number} 12-13-2026 $55.00.pdf")  # fmt: skip
    new = row("NW-1", "New Wave Inv. NW-1 12-1-2026 $5.00", vendor="New Wave", amount=5)
    new[2] = 900002  # a word of its name is no sign of it
    ws = world(row(number, f"Halden Fiber Inv. {number} 12-1-2026 $55.00"), new)
    invoice_pdf(folder / f"{name}.pdf", "another")
    refused_one = only(ws)
    assert refused_one.state == "blocked" and "Another PDF fits" in refused_one.why[0]


@pytest.mark.parametrize(("number", "name"), [
    (1212026, "Halden Fiber Inv. 77 12-1-2026 $5.00"),
    (1212026, "Halden Fiber 77 12.1.2026"),
    (1200, "Halden Fiber 77 1,200"),
    (120000, "Halden Fiber 77 $1,200.00"),
    ("HF-88", "Zeta Inv. HF-88 12-1-2026 $55.00"),
])  # fmt: skip
def test_a_date_an_amount_or_another_vendor_is_no_second_one(world, folder, number, name):
    (folder / f"{WRONG}.pdf").rename(
        folder / f"Halden Fiber Inv. {number} 12-13-2026 $55.00.pdf")  # fmt: skip
    zeta = row("ZP-4", "Zeta Power Inv. ZP-4 12-1-2026 $5.00", vendor="Zeta Power", amount=5)
    zeta[2] = 900002
    ws = world(row(number, f"Halden Fiber Inv. {number} 12-1-2026 $55.00"), zeta)
    invoice_pdf(folder / f"{name}.pdf", "another")
    assert only(ws).state == "ready", only(ws)
