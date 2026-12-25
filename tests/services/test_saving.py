"""New Invoices: Save, Undo and ``ap-new-invoices.json``. Nothing is ever replaced or deleted."""

from __future__ import annotations

import errno
import json
import os
import threading
from datetime import timedelta
from pathlib import Path

import pytest

from ap import saving
from ap.errors import APError
from ap.io import invoice_pdfs
from ap.saving import NAME, REMOVED
from tests.msg_file import File, Mail

from .conftest import AWAITING, NOT_RECORDED, NOW, ROWS, d, save_tracker, tree
from .paper import pdf
from .test_moving import real, row  # noqa: F401
from .test_sap_numbers import place  # noqa: F401

PAPER = pdf(
    "Halden Fiber  INVOICE\nInvoice Number: HF-1001\nInvoice Date: December 1, 2026\n"
    "Total Due  USD 1,000.00"
)
IN_USD = ROWS[:3]  # a tracker with other currencies needs the tax columns
SAVED = "Halden Fiber Inv. HF-1001 12-1-2026 $1,000.00.pdf"


@pytest.fixture(autouse=True)
def deep_folders(monkeypatch):
    """The folders of the tests are deeper than the real ones, above all on Windows."""
    for module in ("ap.new_invoices", "ap.saving", "ap.io.invoice_pdfs"):
        monkeypatch.setattr(f"{module}.LONGEST", 1000)


@pytest.fixture
def emails(tmp_path) -> Path:
    out = tmp_path / "Emails"
    out.mkdir()
    (out / "one.msg").write_bytes(Mail(attached=[File("scan 1.pdf", PAPER)]).bytes())
    return out


@pytest.fixture
def folder(root) -> Path:
    return root / NOT_RECORDED


@pytest.fixture
def open_ws(make_ws, emails, root):
    save_tracker(root / "2026 Accounts Payable.xlsx", IN_USD)

    def make(**kw):
        ws = make_ws(**kw)
        ws.desk.emails = emails
        ws.refresh_now()
        ws.inbox.read_now(emails)
        return ws

    return make


@pytest.fixture
def ws(open_ws):
    return open_ws()


def item(ws):
    (one,) = ws.new_invoices().items
    return one


def save(ws):
    one = item(ws)
    return ws.save_new(one.id, one.file_name, one.company.value)


def refused(ws, folder, *words, code=""):
    """Not saved, with these words; the folder is as it was and nothing is left to undo."""
    before = tree(folder)
    with pytest.raises(APError) as why:
        save(ws)
    assert all(w in why.value.message for w in words), why.value.message
    assert not code or why.value.code == code
    assert tree(folder) == before
    assert not [a for a in ws.activity.load() if a.undo]
    assert item(ws).saved == []


def undo(ws):
    return ws.activity.undo(next(a for a in ws.activity.load() if a.undo).id)


def removed(ws) -> list[Path]:
    folder = ws.folders.data / REMOVED
    return sorted(folder.iterdir()) if folder.is_dir() else []


def test_save_and_undo(ws, folder, emails, root):
    before, mail = tree(root.parent), (tree(emails), (emails / "one.msg").read_bytes())
    one = item(ws)
    assert (one.state, one.file_name) == ("to_save", SAVED)
    done = save(ws)
    assert (folder / SAVED).read_bytes() == PAPER and done.name == SAVED and done.company == "1391"
    new = set(tree(root.parent)) - set(before)
    assert {Path(n).name for n in new} <= {SAVED, NAME, "ap-activity.json", "AP Matching Data"}
    one = item(ws)
    assert one.state == "enter" and [c.act for c in one.saved] == [done.act]
    (act,) = ws.activity.load()
    assert act.text == "Saved Halden Fiber HF-1001 to 1391, Not Recorded"
    undo(ws)
    assert not (folder / SAVED).exists()
    assert [p.read_bytes() for p in removed(ws)] == [PAPER]
    assert item(ws).state == "to_save" and item(ws).saved == []
    assert (tree(emails), (emails / "one.msg").read_bytes()) == mail
    save(ws)  # and again: the second removed copy does not replace the first
    undo(ws)
    assert len(removed(ws)) == 2 and all(p.stem.startswith(SAVED[:-4]) for p in removed(ws))


def test_the_record_holds_what_the_row_needs(ws):
    save(ws)
    raw = json.loads((ws.folders.data / NAME).read_text("utf-8"))
    ((key, entry),) = raw["items"].items()
    (copy,) = entry["copies"]
    assert key == copy["source"] == item(ws).id and copy["email"] == "one.msg"
    assert (copy["pages"], copy["added"]) == ([], [])
    assert copy["values"]["number"] == "HF-1001" and copy["values"]["amount"] == 1000.0


# -- never replaced --------------------------------------------------------------------------------
@pytest.mark.parametrize("name", [SAVED, SAVED.upper()])
def test_another_file_with_the_name_stays(ws, folder, name):
    (folder / name).write_bytes(b"%PDF other")
    refused(ws, folder, "Another file is there", code="taken")


def test_the_same_content_counts_as_saved(ws, folder):
    (folder / SAVED).write_bytes(PAPER)
    before = tree(folder)
    assert save(ws).act == "" and tree(folder) == before  # not AP's copy: no Undo
    assert item(ws).state == "enter" and not ws.activity.load()


def test_a_file_that_appears_between_the_check_and_the_save(ws, folder, monkeypatch):
    real_go = invoice_pdfs.InvoicePdfs._go

    def late(self, source, target, sha, busy=""):
        target.write_bytes(b"%PDF from OneDrive")
        return real_go(self, source, target, sha, busy)

    monkeypatch.setattr(invoice_pdfs.InvoicePdfs, "_go", late)
    with pytest.raises(APError, match="a file with this name already"):
        save(ws)
    assert (folder / SAVED).read_bytes() == b"%PDF from OneDrive"
    assert not list(folder.glob("~*")) and item(ws).saved == []
    assert not [a for a in ws.activity.load() if a.undo]


@pytest.mark.skipif(os.name == "nt", reason="the other system's way")
def test_a_file_that_appears_at_the_very_last_moment(ws, folder, monkeypatch):
    link = os.link

    def late(source, target, **kw):
        Path(target).write_bytes(b"%PDF from OneDrive")
        return link(source, target, **kw)

    monkeypatch.setattr(os, "link", late)
    with pytest.raises(APError, match="a file with this name already"):
        save(ws)
    assert (folder / SAVED).read_bytes() == b"%PDF from OneDrive" and not list(folder.glob("~*"))


def test_twice_quickly_makes_one_copy(ws, folder):
    one, out = item(ws), []
    start = threading.Barrier(2)

    def go():
        start.wait()
        out.append(ws.save_new(one.id, one.file_name, one.company.value))

    both = [threading.Thread(target=go) for _ in range(2)]
    for t in both:
        t.start()
    for t in both:
        t.join(30)
    assert out[0].id == out[1].id and len(ws.activity.load()) == 1
    assert [p.name for p in folder.glob("*HF-1001*")] == [SAVED]


# -- what stops it ---------------------------------------------------------------------------------
def test_a_copy_cut_short_leaves_nothing(ws, folder, monkeypatch):
    def full(fd):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(invoice_pdfs.os, "fsync", full)
    before = tree(folder)
    with pytest.raises(APError):
        save(ws)
    assert tree(folder) == before


def test_the_disk_is_full_only_for_the_copy(ws, folder, monkeypatch):
    def full(self, path, data):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(invoice_pdfs.InvoicePdfs, "create", full)
    refused(ws, folder, "room on the disk", code="not_saved")
    assert not ws.activity.load()


def test_onedrive_holds_the_folder(ws, folder, monkeypatch):
    def locked(*a, **kw):
        raise PermissionError(errno.EACCES, "in use")

    monkeypatch.setattr(invoice_pdfs.os, "link", locked)
    monkeypatch.setattr(invoice_pdfs.os, "rename", locked)
    refused(ws, folder, "in use")


def test_the_path_is_too_long(ws, folder, monkeypatch):
    for module in ("ap.new_invoices", "ap.io.invoice_pdfs"):
        monkeypatch.setattr(f"{module}.LONGEST", len(str(folder / SAVED)) - 1)
    refused(ws, folder, "1 character too long")
    ws.desk.type(item(ws).id, "vendor", "Halden")
    ws.desk.type(item(ws).id, "company", "1391")
    assert save(ws).name.startswith("Halden Inv.")


def test_the_folder_is_missing(ws, folder):
    folder.rename(folder.with_name("Elsewhere"))
    with pytest.raises(APError, match="was not found") as why:
        save(ws)
    assert why.value.code == "no_folder" and not folder.exists() and not ws.activity.load()


def test_no_undo_no_save(ws, folder, monkeypatch):
    def broken(change):
        raise APError("file_busy", "in use")

    monkeypatch.setattr(ws.activity.doc, "update", broken)
    refused(ws, folder, "not saved", "no Undo")
    assert [p.read_bytes() for p in removed(ws)] == [PAPER]


def test_the_record_cannot_be_written(ws, folder, monkeypatch):
    def broken(change):
        raise APError("file_busy", "The file with your new invoices is in use.")

    monkeypatch.setattr(ws.desk.store.doc, "update", broken)
    refused(ws, folder, "not saved", "in use")
    assert ws.activity.load()[0].text.startswith("Not done: ")
    assert [p.read_bytes() for p in removed(ws)] == [PAPER]


@pytest.mark.parametrize("doc, how", [("activity", "no Undo"), ("store", "Undo it in History")])
def test_neither_written_down_nor_taken_out(ws, folder, monkeypatch, doc, how):
    def broken(*a):
        raise APError("file_busy", "in use")

    with monkeypatch.context() as m:
        m.setattr((ws.activity if doc == "activity" else ws.desk.store).doc, "update", broken)
        m.setattr(invoice_pdfs.InvoicePdfs, "take_out", broken)
        with pytest.raises(APError, match=how):
            save(ws)
    assert (folder / SAVED).read_bytes() == PAPER
    if doc == "store":
        undo(ws)
        assert not (folder / SAVED).exists()
    else:
        assert not ws.activity.load() and save(ws).act == ""


def test_the_email_changed_or_is_gone(ws, folder, emails):
    other = pdf("Halden Fiber\nInvoice Number: HF-7")
    (emails / "one.msg").write_bytes(Mail(attached=[File("scan 1.pdf", other)]).bytes())
    refused(ws, folder, "does not have this PDF")
    (emails / "one.msg").unlink()
    refused(ws, folder, "not in the folder any more")


def test_the_name_is_the_one_the_person_saw(ws, folder):
    one = item(ws)
    ws.desk.type(one.id, "number", "HF-1002")
    with pytest.raises(APError, match="HF-1002"):
        ws.save_new(one.id, one.file_name, one.company.value)
    assert not (folder / SAVED).exists()


def test_the_company_is_the_one_the_person_saw(ws, folder, root):
    one, before = item(ws), tree(root.parent.parent)
    assert one.company.value.startswith("1391")
    ws.desk.type(one.id, "company", "1279")
    for seen in (one.company.value, "1391", "", None):
        with pytest.raises(APError, match="company is now 1279") as why:
            ws.save_new(one.id, one.file_name, seen)
        assert why.value.code == "changed"
    new = set(tree(root.parent.parent)) - set(before)
    assert not [n for n in new if n.endswith(".pdf")]
    assert ws.save_new(one.id, one.file_name, "1279").company == "1279"


def test_another_name_after_the_save_needs_undo_first(ws, folder):
    save(ws)
    ws.desk.type(item(ws).id, "number", "HF-1002")
    with pytest.raises(APError, match="Undo that first"):
        save(ws)
    assert len(list(folder.glob("*HF-100*"))) == 1


def test_a_field_that_is_missing(ws, folder):
    ws.desk.type(item(ws).id, "amount", "")
    refused(ws, folder, "amount")
    ws.desk.type(item(ws).id, "amount", 1000)
    ws.desk.type(item(ws).id, "company", "")
    refused(ws, folder, "company")


def test_a_typed_name_stays_in_the_folder(ws, folder, root):
    before = tree(root.parent.parent)
    ws.desk.type(item(ws).id, "vendor", "..\\..\\x/../y")
    ws.desk.type(item(ws).id, "company", "1391")
    done = save(ws)
    assert "/" not in done.name and "\\" not in done.name and (folder / done.name).is_file()
    new = set(tree(root.parent.parent)) - set(before)
    assert [Path(n).name for n in new if n.endswith(".pdf")] == [done.name]


# -- Undo refuses ----------------------------------------------------------------------------------
def test_undo_after_a_change(ws, folder):
    save(ws)
    path = folder / SAVED
    path.write_bytes(PAPER + b"\n% stamped")
    with pytest.raises(APError, match="changed in the meantime"):
        undo(ws)
    assert path.read_bytes() == PAPER + b"\n% stamped"
    assert not (ws.folders.data / REMOVED).exists() and item(ws).state == "enter"


def test_undo_after_a_move(ws, folder, root):
    save(ws)
    there = root / AWAITING / SAVED
    (folder / SAVED).rename(there)
    with pytest.raises(APError, match="not where AP saved it"):
        undo(ws)
    assert there.read_bytes() == PAPER


def test_undo_with_a_changed_record(ws, folder, root):
    """The history is a synced file: what it says never reaches outside the invoice folders."""
    save(ws)
    tracker = root / "2026 Accounts Payable.xlsx"
    (act,) = ws.activity.load()
    for path in ("../x.pdf", str(tracker), tracker.relative_to(ws.desk._base).as_posix()):
        with pytest.raises(APError):
            ws.desk.undo({**act.undo, "path": path})
    assert tracker.exists() and (folder / SAVED).exists()


class Closed(BaseException):
    """AP was ended right there."""


def closed_in(monkeypatch, owner, name, after=False):
    """AP is ended at the start of ``owner.name``, or right after it."""
    was = getattr(owner, name)

    def end(*a, **kw):
        if after:
            was(*a, **kw)
        raise Closed

    monkeypatch.setattr(owner, name, end)
    return lambda: monkeypatch.setattr(owner, name, was)


@pytest.mark.parametrize("step, after", [
    ("create", False), ("create", True), ("act", True), ("record", True),
])  # fmt: skip
def test_ap_was_closed_while_it_saved(ws, open_ws, folder, monkeypatch, step, after):
    where = {"create": (invoice_pdfs.InvoicePdfs, "create"), "act": (ws.activity, "add"),
             "record": (ws.desk.store, "add")}[step]  # fmt: skip
    mend = closed_in(monkeypatch, *where, after=after)
    with pytest.raises(Closed):
        save(ws)
    mend()
    again = open_ws()
    again.snapshot()
    written = step in ("act", "record")
    assert len(again.activity.load()) == written  # never an act without its file
    save(again)
    assert (folder / SAVED).read_bytes() == PAPER and len(item(again).saved) == 1
    assert item(again).state == "enter"
    if step != "create" or not after:
        undo(again)
        assert not (folder / SAVED).exists() and len(removed(again)) == 1
        assert item(again).saved == []


@pytest.mark.parametrize("step", ["move", "moved", "record", "mark"])
def test_ap_was_closed_during_undo(ws, open_ws, folder, monkeypatch, step):
    save(ws)
    where = {"move": (invoice_pdfs.InvoicePdfs, "take_out"), "record": (ws.desk.store, "remove"),
             "moved": (invoice_pdfs.InvoicePdfs, "take_out"), "mark": (ws.activity, "_mark")}
    mend = closed_in(monkeypatch, *where[step], after=step == "moved")
    with pytest.raises(Closed):
        undo(ws)
    mend()
    again = open_ws()
    (old,) = again.activity.load()
    assert old.undone is None and (folder / SAVED).exists() == (step == "move")
    if step == "mark":
        with pytest.raises(APError, match="undone already"):
            again.activity.undo(old.id)
    else:
        assert again.activity.undo(old.id).undone
    assert not (folder / SAVED).exists() and len(removed(again)) == 1
    assert again.desk.store.was_removed(item(again).id, old.undo["key"])


@pytest.mark.parametrize("step", ["moved", "mark"])
def test_a_later_save_is_not_taken_by_the_old_undo(ws, folder, monkeypatch, step):
    save(ws)
    where = (ws.activity, "_mark") if step == "mark" else (ws.desk.store, "remove")
    mend = closed_in(monkeypatch, *where)
    with pytest.raises(Closed):
        undo(ws)
    mend()
    (old,) = ws.activity.load()
    save(ws)
    if step == "mark":
        with pytest.raises(APError, match="undone already"):
            ws.desk.undo(old.undo)
    else:
        ws.desk.undo(old.undo)
    assert (folder / SAVED).read_bytes() == PAPER and item(ws).state == "enter"
    undo(ws)  # the newest: its own
    assert not (folder / SAVED).exists() and len(removed(ws)) == 2


def test_undo_of_a_copy_that_is_gone_is_no_success(ws, folder):
    save(ws)
    undo(ws)  # the same content is in Removed Copies, but from an earlier save
    save(ws)
    (folder / SAVED).unlink()
    with pytest.raises(APError, match="not where AP saved it"):
        undo(ws)
    assert ws.activity.load()[0].undone is None


def test_undo_with_an_older_record(ws, folder):
    """The history of another PC is here already, its ap-new-invoices.json not yet."""
    ws.desk.type(item(ws).id, "requestor", "Ann")
    path = ws.folders.data / NAME
    older = path.read_text("utf-8")
    save(ws)
    newer = path.read_text("utf-8")
    path.write_text(older, "utf-8")
    undo(ws)
    assert not (folder / SAVED).exists() and len(removed(ws)) == 1
    (path.with_name("ap-new-invoices-PC2.json")).write_text(newer, "utf-8")  # it comes later
    (folder / SAVED).write_bytes(PAPER)
    assert item(ws).saved == [] and item(ws).requestor.value == "Ann"


def test_undo_that_cannot_move(ws, folder, monkeypatch):
    save(ws)

    def held(self, *a):
        raise APError("file_busy", "It is open somewhere.")

    with monkeypatch.context() as m:
        m.setattr(invoice_pdfs.InvoicePdfs, "take_out", held)
        with pytest.raises(APError, match="open somewhere"):
            undo(ws)
    assert (folder / SAVED).exists() and len(item(ws).saved) == 1
    undo(ws)
    assert not (folder / SAVED).exists() and item(ws).saved == []


@pytest.mark.parametrize("how", ["locked", "odd", "gone"])
def test_undo_does_not_need_the_record(ws, folder, monkeypatch, how):
    save(ws)
    path = ws.folders.data / NAME

    def broken(change):
        raise APError("file_busy", "in use")

    if how == "locked":
        monkeypatch.setattr(ws.desk.store.doc, "update", broken)
    elif how == "odd":
        path.write_text(json.dumps({"version": 1, "items": {item(ws).id: 5}}), "utf-8")
    else:
        path.unlink()
    undo(ws)
    assert not (folder / SAVED).exists() and len(removed(ws)) == 1
    assert item(ws).saved == [] and item(ws).state == "to_save"


def test_a_record_without_the_size(ws, folder):
    save(ws)
    path = ws.folders.data / NAME
    raw = json.loads(path.read_text("utf-8"))
    del raw["items"][item(ws).id]["copies"][0]["size"]
    path.write_text(json.dumps(raw), "utf-8")
    assert len(item(ws).saved) == 1 and ws.desk.waiting([]) == {folder / SAVED}


@pytest.mark.parametrize("key", ["../../x", "", None])
def test_undo_with_an_odd_key(ws, folder, key):
    save(ws)
    (act,) = ws.activity.load()
    with pytest.raises(APError, match="cannot be undone"):
        ws.desk.undo({**act.undo, "key": key})
    assert (folder / SAVED).exists()


def test_stamping_and_saving_wait_for_each_other(ws, folder):
    save(ws)
    act = ws.activity.load()[0]
    done = threading.Thread(target=lambda: ws.activity.undo(act.id))
    with ws.stamper.pdfs.one:
        done.start()
        done.join(0.3)
        assert done.is_alive() and (folder / SAVED).exists()
        with pytest.raises(APError, match="AP is filing already"):
            ws.stamper.undo({"files": []})
    done.join(30)
    assert not done.is_alive() and not (folder / SAVED).exists()


# -- what is kept ----------------------------------------------------------------------------------
def test_typed_values_and_put_aside_are_there_at_the_next_start(ws, open_ws):
    one = item(ws)
    ws.desk.type(one.id, "vendor", " Halden\nFiber Two ")
    ws.desk.type(one.id, "invoice_date", "2026-12-02")
    ws.desk.put_aside(one.id)
    again = item(open_ws())
    assert again.state == "aside" and again.vendor.value == "Halden Fiber Two"
    assert again.vendor.origin == "typed" and "12-2-2026" in again.file_name
    ws.desk.type(one.id, "vendor", None)
    ws.desk.put_aside(one.id, False)
    assert item(ws).vendor.value == "Halden Fiber" and item(ws).state == "to_save"


@pytest.mark.parametrize("field, value", [
    ("nothing", "x"), ("amount", "12"), ("amount", float("nan")), ("amount", True),
    ("amount", 1e15), ("invoice_date", "12/1/2026"), ("vendor", 5), ("vendor", ["x"]),
])  # fmt: skip
def test_what_cannot_be_typed(ws, field, value):
    with pytest.raises(APError):
        ws.desk.type(item(ws).id, field, value)
    assert not (ws.folders.data / NAME).exists()


def test_only_a_pdf_ap_knows(ws):
    with pytest.raises(APError):
        ws.desk.type("x", "vendor", "y")
    with pytest.raises(APError):
        ws.save_new("x", "y", "1391")


def test_a_file_that_cannot_be_read_is_kept(ws):
    ws.desk.type(item(ws).id, "vendor", "Halden Fiber Two")
    path = ws.folders.data / NAME
    path.write_bytes(b"{broken")
    assert item(ws).vendor.value == "Halden Fiber Two"  # AP's own copy
    assert any("cannot be read" in w for w in ws.new_invoices().warnings)
    ws.desk.type(item(ws).id, "number", "HF-5")
    assert item(ws).vendor.value == "Halden Fiber Two" and item(ws).number.value == "HF-5"
    kept = [p for p in ws.folders.data.iterdir() if p.read_bytes() == b"{broken"]
    assert len(kept) == 1 and any("is kept as" in w for w in ws.snapshot().run.warnings)


def test_odd_content_in_the_file_does_no_harm(ws):
    one = item(ws)
    path = ws.folders.data / NAME
    path.parent.mkdir(exist_ok=True)
    odd = {"typed": {"amount": "x", "vendor": ["y"], "zz": 1}, "copies": [5, {"id": "a"}]}
    path.write_text(json.dumps({"version": 1, "items": {one.id: odd, "b": 7}}), "utf-8")
    assert item(ws).vendor.value == "Halden Fiber" and item(ws).state == "to_save"
    save(ws)
    undo(ws)
    assert item(ws).state == "to_save"


def other_pc(ws, **entry) -> str:
    """OneDrive's conflict copy: this PC's file, with ``entry`` changed for the one PDF."""
    one, path = item(ws).id, ws.folders.data / NAME
    raw = json.loads(path.read_text("utf-8"))
    raw["items"][one] |= entry
    (path.parent / "ap-new-invoices-OTHERPC.json").write_text(json.dumps(raw), "utf-8")
    return one


def test_what_onedrive_kept_from_another_pc(ws):
    save(ws)
    ws.desk.type(item(ws).id, "vendor", "Halden Fiber Two")
    later = (NOW + timedelta(hours=1)).isoformat()  # that PC's clock is ahead
    one = other_pc(ws, typed={"requestor": "Ann", "description": "Theirs"}, copies=[], aside=True,
                   times={"requestor": later, "description": later, "aside": later})  # fmt: skip
    now = item(ws)
    assert (now.vendor.value, now.requestor.value) == ("Halden Fiber Two", "Ann")
    assert len(now.saved) == 1 and ws.desk.store.load()[one]["aside"]
    ws.desk.type(one, "requestor", "Bob")  # typed now, by a clock that is behind
    ws.desk.type(one, "description", None)
    ws.desk.put_aside(one, False)
    now = item(ws)
    assert now.requestor.value == "Bob" and now.description.origin != "typed"
    assert now.vendor.value == "Halden Fiber Two" and not ws.desk.store.load()[one]["aside"]


@pytest.mark.parametrize("odd", [
    {"copies": 5}, {"removed": 7}, {"typed": ["x"]}, {"times": 3}, {"copies": {"a": 1}}, 4, None,
    {"typed": {"requestor": "Y"}, "times": {"requestor": 9, "aside": "no"}, "removed": [[1], {}]},
])  # fmt: skip
@pytest.mark.parametrize("theirs", [False, True])
def test_odd_entries_are_skipped_and_kept(ws, folder, odd, theirs):
    one, path = item(ws).id, ws.folders.data / NAME
    ws.desk.type(one, "requestor", "Ann")
    text = json.dumps({"version": 1, "items": {one: odd, "other": odd}})
    (path.with_name("ap-new-invoices-PC2.json") if theirs else path).write_text(text, "utf-8")
    ws.snapshot()
    item(ws)
    ws.desk.type(one, "number", "HF-1001")
    save(ws)
    assert item(ws).state == "enter" and item(ws).number.origin == "typed"
    if not theirs and (not isinstance(odd, dict) or "requestor" not in odd.get("typed", {})):
        raw = json.loads(path.read_text("utf-8"))
        assert raw["items"]["other"] == odd and raw["odd"] == [odd]
    undo(ws)
    assert not (folder / SAVED).exists()


# -- the tracker and File Issues -------------------------------------------------------------------
def test_done_once_the_tracker_has_it(ws, root):
    save(ws)
    line = [d(12, 3), "1391 - US", 900001, "Halden Fiber", "HF-1001", d(12, 1), "USD", 999,
            "Priya Nair", "No", "No", d(12, 3), None, None, None, SAVED[:-4]]  # fmt: skip
    save_tracker(root / "2026 Accounts Payable.xlsx", [*IN_USD, line])
    ws.refresh_now()
    assert item(ws).state == "enter"  # another amount: it stays, and says so
    line[7] = 1000
    save_tracker(root / "2026 Accounts Payable.xlsx", [*IN_USD, line])
    ws.refresh_now()
    assert item(ws).state == "done"


def test_late_after_three_days(open_ws):
    now = [NOW]
    ws = open_ws(now=lambda: now[0])
    save(ws)
    assert not item(ws).saved[0].late
    now[0] += timedelta(days=3, minutes=1)
    assert item(ws).saved[0].late


@pytest.fixture
def loose(real, emails, folder):  # noqa: F811
    """A world with the engine's own File Issues; gives what the PDFs without a row are."""
    halden = row("HF-88", "Halden Fiber Inv. HF-88 12-1-2026 $55.00")

    def world(*rows):
        ws = real(halden, *rows)
        ws.desk.emails = emails
        ws.inbox.read_now(emails)
        save(ws)
        ws.refresh_now()

        def found():
            return [SAVED in f.found for f in ws.snapshot().files if not f.invoice_id].count(True)

        return ws, found

    return world


def test_file_issues_do_not_report_it_while_it_waits(loose, emails, folder, monkeypatch):
    (folder / "Loose Paper.pdf").write_bytes(b"%PDF loose")
    ws, found = loose()
    assert found() == 0 and any(SAVED in p for p in ws._paths.values())
    assert any("Loose Paper" in f.found for f in ws.snapshot().files)
    real_open = saving.open_shared

    def no_pdf(path):
        assert path.suffix != ".pdf", "it was read already"
        return real_open(path)

    monkeypatch.setattr(saving, "open_shared", no_pdf)
    assert found() == 0
    (emails / "one.msg").unlink()  # New Invoices does not show it any more
    ws.inbox.read_now(emails)
    assert found() == 1


def test_file_issues_report_it_when_late(loose):
    ws, found = loose()
    ws.desk.now = lambda: NOW + saving.LATE
    assert found() == 0
    ws.desk.now = lambda: NOW + saving.LATE + timedelta(minutes=1)
    assert found() == 1


@pytest.mark.parametrize("other", [b"%PDF short", PAPER[:-1] + b"!"])
def test_file_issues_report_a_file_that_is_not_aps_copy(loose, folder, other):
    ws, found = loose()
    assert found() == 0
    (folder / SAVED).write_bytes(other)
    assert found() == 1


def test_file_issues_report_it_when_the_tracker_has_the_number(loose):
    ws, found = loose(row("00HF-1001", "Halden Fiber Inv. X 12-1-2026 $1,000.00", amount=1000))
    assert found() == 1


def test_file_issues_report_it_after_the_number_was_corrected(loose):
    ws, found = loose(row("HF-2002", "Halden Fiber Inv. HF-2002 12-1-2026 $9.00", amount=9))
    assert found() == 0
    ws.desk.type(item(ws).id, "number", "HF 2002")
    assert found() == 1
    ws.desk.type(item(ws).id, "number", None)
    assert found() == 0


def test_a_credit_memo_with_its_invoices_number_waits(loose):
    ws, found = loose(row("HF-1001", "Halden Fiber Cr. X 12-1-2026 $(9.00)", amount=-9))
    assert found() == 0


def test_two_windows_take_turns(ws, open_ws, folder, monkeypatch):
    """The second one finds nothing half done: not a PDF that the first is about to take out."""
    other = open_ws()
    monkeypatch.setattr("ap.io.safe.LOCK_WAIT", 0)
    with ws.desk._only_one():
        with pytest.raises(APError, match="Another AP window"):
            save(other)
    assert list(folder.glob("*HF-1001*")) == []
    save(other)
    with ws.desk._only_one():
        with pytest.raises(APError, match="Another AP window"):
            undo(other)
    assert (folder / SAVED).is_file()
    undo(other)
    assert len(removed(other)) == 1
