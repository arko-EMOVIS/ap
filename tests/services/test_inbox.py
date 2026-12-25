"""The email folder: read in the background, kept on the PC, never changed."""

from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path

import pytest

from ap import inbox as inbox_module
from ap.errors import APError
from ap.inbox import PLACE, Inbox, read_pdf_of
from ap.io.safe import WriteArea
from ap.new_invoices import Known
from tests.msg_file import File, Mail

from .conftest import tree
from .paper import pdf

A = pdf("Halden Fiber LLC\nInvoice No. A-1\nTotal 5.00")
B = pdf("Halden Fiber LLC\nInvoice No. B-2\nTotal 6.00")
KNOWN = Known([], {}, {})


@pytest.fixture
def folder(tmp_path):
    out = tmp_path / "Emails"
    out.mkdir()
    return out


@pytest.fixture
def opened(monkeypatch):
    """The names of the emails that were opened, in order."""
    names = []
    real = inbox_module.read_steady

    def read(path, *a, **kw):
        names.append(path.name)
        return real(path, *a, **kw)

    monkeypatch.setattr(inbox_module, "read_steady", read)
    return names


def make(tmp_path: Path, **kw) -> Inbox:
    cache = tmp_path / "cache"
    return Inbox(WriteArea(cache), cache / "emails.json", sleep=lambda s: None, **kw)


def save(folder: Path, name: str, mail: Mail | bytes, day: int = 1) -> Path:
    path = folder / name
    path.write_bytes(mail if isinstance(mail, bytes) else mail.bytes())
    at = datetime(2026, 12, day, tzinfo=UTC).timestamp()
    os.utime(path, (at, at))
    return path


def numbers(box: Inbox) -> list:
    return [i.number.value for i in box.review(KNOWN).items]


def test_the_newest_is_read_first_and_no_byte_of_the_folder_changes(folder, tmp_path, opened):
    save(folder, "old.msg", Mail("Old", attached=[File("a.pdf", A)]), day=1)
    save(folder, "new.msg", Mail("New", attached=[File("b.pdf", B)]), day=9)
    save(folder, "link.msg", Mail(body="https://x.example"), day=5)
    save(folder, "~$new.msg", b"lock")
    save(folder, "notes.txt", b"x")
    before = tree(folder), {p.name: p.read_bytes() for p in folder.iterdir()}
    said = []
    box = make(tmp_path, emit=lambda name, what: said.append((name, what)))
    assert box.start(folder) and box.wait(20)
    assert opened == ["new.msg", "link.msg", "old.msg"]
    assert said[0] == ("new_invoices", {"done": False, "read": 0, "of": 3})
    assert said[-1] == ("new_invoices", {"done": True, "changed": True})
    out = box.review(KNOWN)
    assert sorted(i.number.value for i in out.items) == ["A-1", "B-2"]
    assert [n.file for n in out.not_invoices] == ["link.msg"]
    assert (out.reading, out.read, out.total) == (False, 3, 3)
    assert (tree(folder), {p.name: p.read_bytes() for p in folder.iterdir()}) == before


def test_only_what_changed_is_read_again(folder, tmp_path, opened, monkeypatch):
    save(folder, "a.msg", Mail(attached=[File("a.pdf", A)]))
    save(folder, "b.msg", Mail(attached=[File("b.pdf", B)]))
    make(tmp_path).read_now(folder)
    del opened[:]
    box = make(tmp_path)  # the next start
    assert not box.read_now(folder) and opened == []
    assert sorted(numbers(box)) == ["A-1", "B-2"]
    pdfs = []
    monkeypatch.setattr(inbox_module, "read_pdf", lambda d: pdfs.append(d))
    os.rename(folder / "a.msg", folder / "renamed.msg")
    save(folder, "b.msg", Mail("Again", attached=[File("b.pdf", B)]), day=3)
    assert box.read_now(folder)
    assert opened == ["b.msg", "renamed.msg"] and pdfs == []  # their PDFs are known
    (folder / "b.msg").unlink()
    assert box.read_now(folder) and numbers(box) == ["A-1"]


def test_a_cache_that_cannot_be_used_is_made_again(folder, tmp_path):
    save(folder, "a.msg", Mail(attached=[File("a.pdf", A)]))
    make(tmp_path).read_now(folder)
    for text in ("{", "[]", '{"rules": 0}'):
        (tmp_path / "cache" / "emails.json").write_text(text)
        box = make(tmp_path)
        assert box.read_now(folder) and numbers(box) == ["A-1"]


def test_locked_and_damaged_emails_do_not_stop_the_others(folder, tmp_path, monkeypatch):
    save(folder, "a.msg", Mail(attached=[File("a.pdf", A)]))
    save(folder, "bad.msg", b"not an email" * 500)
    save(folder, "empty.msg", b"")
    save(folder, "locked.msg", Mail(attached=[File("b.pdf", B)]))
    real = inbox_module.read_steady

    def locked(path, *a, **kw):
        if path.name == "locked.msg":
            raise APError("busy", "The email is in use. Try again in a moment.")
        return real(path, *a, **kw)

    monkeypatch.setattr(inbox_module, "read_steady", locked)
    box = make(tmp_path)
    box.read_now(folder)
    out = box.review(KNOWN)
    assert [i.number.value for i in out.items] == ["A-1"]
    assert [(u.file, u.reason) for u in out.unread] == [
        ("bad.msg", "The file is not an Outlook email, or it is damaged."),
        ("empty.msg", "The email is empty. Check the file, then refresh."),
        ("locked.msg", "The email is in use. Try again in a moment."),
    ]
    monkeypatch.setattr(inbox_module, "read_steady", real)
    assert box.read_now(folder)
    assert sorted(numbers(box)) == ["A-1", "B-2"]


def test_a_folder_that_is_away_keeps_what_was_read(folder, tmp_path):
    save(folder, "a.msg", Mail(attached=[File("a.pdf", A)]))
    box = make(tmp_path)
    box.read_now(folder)
    os.rename(folder, tmp_path / "away")
    assert box.read_now(folder)
    out = box.review(KNOWN)
    assert out.warnings == [PLACE] and len(out.items) == 1


def test_the_pdf_of_an_email_for_showing_it(folder, tmp_path):
    save(folder, "a.msg", Mail(attached=[Mail("in", attached=[File("a.pdf", A)])]))
    box = make(tmp_path)
    box.read_now(folder)
    (item,) = box.review(KNOWN).items
    assert read_pdf_of(folder, "a.msg", item.id) == A
    for file, wanted in (("a.msg", "0" * 64), ("b.msg", item.id), ("../a.msg", item.id)):
        with pytest.raises(APError):
            read_pdf_of(folder, file, wanted, lambda s: None)
