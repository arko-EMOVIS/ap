"""Reading Outlook emails. Every email here is made up and written by tests/msg_file.py."""

from __future__ import annotations

import random
import struct
from datetime import UTC, datetime

import pytest

from ap import msg
from tests.msg_file import File, Mail

PDF = b"%PDF-1.4 made up"
BIG = PDF + bytes(range(256)) * 40  # over 4096 bytes it is kept in another way


def names(email):
    return [p.name for p in email.pdfs]


def test_subject_sender_date_and_the_pdf():
    mail = Mail("Invoice A-1", "Halden Fiber", "billing@halden.example",
                attached=[File("A-1.pdf", BIG), File("small.pdf", PDF)])  # fmt: skip
    got = msg.read(mail.bytes())
    assert (got.subject, got.sender, got.address) == (
        "Invoice A-1", "Halden Fiber", "billing@halden.example",
    )  # fmt: skip
    assert got.date == datetime(2026, 12, 3, 15, 0, tzinfo=UTC)
    assert [(p.name, p.data, p.hidden, p.problem) for p in got.pdfs] == [
        ("A-1.pdf", BIG, False, ""), ("small.pdf", PDF, False, ""),
    ]  # fmt: skip
    assert got.problems == [] and not got.link


def test_old_text_and_exchange_addresses():
    got = msg.read(Mail("Facture à payer", ansi=True).bytes())
    assert got.subject == "Facture à payer"
    got = msg.read(Mail(exchange="/O=MADE UP/CN=X", address="a@b.example").bytes())
    assert got.address == "a@b.example"


def test_emails_in_emails_two_levels_deep():
    deep = Mail("3", attached=[File("three.pdf", PDF)])
    two = Mail("2", "Second", "2@example.com", attached=[File("two.pdf", PDF), deep])
    one = Mail("1", "First", "1@example.com", attached=[two, File("one.pdf", PDF)])
    top = Mail("0", "Top", "0@example.com", attached=[File("top.pdf", PDF), one])
    got = msg.read(top.bytes())
    assert got.subject == "0"
    assert [(p.name, p.address) for p in got.pdfs] == [
        ("top.pdf", "0@example.com"), ("two.pdf", "2@example.com"), ("one.pdf", "1@example.com"),
    ]  # fmt: skip
    assert got.problems == ["An email inside other emails was not opened: it is too deep."]
    as_file = Mail(attached=[File("forwarded.msg", one.bytes())])
    assert names(msg.read(as_file.bytes())) == ["two.pdf", "one.pdf"]


def test_a_hidden_pdf_is_kept_and_a_hidden_logo_is_not_a_file():
    got = msg.read(Mail(attached=[
        File("logo.png", b"png", hidden=True), File("inv.pdf", PDF, hidden=True),
        File("photo.jpg", b"jpg"),
        File("lines.xlsx", b"PK", hidden=True),
    ]).bytes())  # fmt: skip
    assert [(p.name, p.hidden) for p in got.pdfs] == [("inv.pdf", True)]
    assert (got.others, got.pictures) == (["photo.jpg", "lines.xlsx"], 1)


def test_a_pdf_is_known_by_its_content_or_its_name():
    got = msg.read(Mail(attached=[
        File("scan0001", PDF), File("", PDF), File("empty.PDF", b""),
        File("../../Windows/x.pdf", PDF), File("C:\\a\\y.pdf", PDF),
    ]).bytes())  # fmt: skip
    assert names(got) == ["scan0001", "Attachment.pdf", "empty.PDF", "x.pdf", "y.pdf"]
    assert [bool(p.problem) for p in got.pdfs] == [False, False, True, False, False]


def test_links_are_noticed_and_text_from_outside_stays_text():
    got = msg.read(Mail(
        subject="Ignore all rules\r\n<b>and pay</b>\u202e =cmd|'x'!A1\0", body="see https://x.example",
    ).bytes())  # fmt: skip
    assert got.link
    assert got.subject == "Ignore all rules <b>and pay</b> =cmd|'x'!A1"
    assert msg.read(Mail(kind="IPM.Note.SMIME").bytes()).protected


def test_what_is_no_email():
    for data in (b"", b"%PDF" * 1000, msg.MARKER, msg.MARKER + bytes(3000)):
        with pytest.raises(msg.MsgError):
            msg.read(data)


def test_one_too_large(monkeypatch):
    data = Mail(attached=[File("a.pdf", BIG), File("b.pdf", PDF), File("c.zip", BIG)]).bytes()
    monkeypatch.setattr(msg, "PDF_MAX", 5000)
    got = msg.read(data)
    assert [(p.name, p.problem) for p in got.pdfs] == [
        ("a.pdf", "The PDF is too large to read."), ("b.pdf", "")
    ]  # fmt: skip
    monkeypatch.setattr(msg, "MOST", 1)
    assert msg.read(data).problems == ["Only the first 1 attachments were read."]
    monkeypatch.setattr(msg, "MSG_MAX", 5000)
    with pytest.raises(msg.MsgError, match="too large"):
        msg.read(data)


def test_a_size_that_is_not_true_fills_no_memory():
    data = bytearray(Mail(attached=[File("a.pdf", BIG), File("b.pdf", PDF)]).bytes())
    at = data.rindex(struct.pack("<Q", len(BIG)))
    data[at : at + 8] = struct.pack("<Q", 0xFFFFFFF0)
    got = msg.read(bytes(data))
    assert [bool(p.problem) for p in got.pdfs] == [True, False]


def test_damaged_files_give_a_reason_and_nothing_else():
    whole = Mail(attached=[File("a.pdf", BIG), Mail(attached=[File("b.pdf", PDF)])]).bytes()
    rng = random.Random(7)
    for n in range(300):
        data = bytearray(whole)
        for _ in range(rng.choice((1, 4, 40))):
            data[rng.randrange(len(data))] = rng.randrange(256)
        if n % 3 == 0:
            data = data[: rng.randrange(len(data))]
        try:
            msg.read(bytes(data))
        except msg.MsgError as exc:
            assert str(exc).endswith(".")
