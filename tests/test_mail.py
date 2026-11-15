"""Reading .msg emails: conversion from extract-msg objects, and the folder source."""

import os
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from apagent.io import mail as mail_module
from apagent.io.files import FileBusyError
from apagent.io.mail import (
    OLE_MARKER,
    UNOPENED_EMAIL,
    MailUnreadableError,
    MsgFolderSource,
    RawAttachment,
    mail_from_extract_msg,
)


def att(name="a.pdf", short=None, data=b"%PDF-1.4 x", hidden=False, kind="DATA"):
    return SimpleNamespace(
        longFilename=name,
        shortFilename=short,
        data=data,
        hidden=hidden,
        type=SimpleNamespace(name=kind),
    )


def fake_msg(**over):
    base = dict(
        subject="Hello",
        sender="Pat Example <pat@example.test>",
        to="A One <a@one.test>; b@two.test",
        cc=None,
        date=datetime(2026, 1, 5, 9, 0, tzinfo=UTC),
        body="text",
        messageId=" <id-1@example.test> ",
        classType="IPM.Note",
        attachments=[],
    )
    base.update(over)
    return SimpleNamespace(**base)


def convert(msg, depth=0, max_depth=2):
    return mail_from_extract_msg(msg, "m.msg", "abc", depth, max_depth)


def test_sender_name_and_address_are_split():
    m = convert(fake_msg())
    assert (m.sender_name, m.sender_address) == ("Pat Example", "pat@example.test")


def test_sender_without_address():
    m = convert(fake_msg(sender="Just A Name"))
    assert (m.sender_name, m.sender_address) == ("Just A Name", "")
    assert convert(fake_msg(sender=None)).sender_address == ""
    assert convert(fake_msg(sender="pat@example.test")).sender_address == "pat@example.test"


@pytest.mark.parametrize(
    ("sender", "name"),
    [
        ("Example, Pat <pat@example.test>", "Example, Pat"),
        ("Vendor, Inc. <pat@example.test>", "Vendor, Inc."),
        ("Vendor [billing] <pat@example.test>", "Vendor [billing]"),
        ("Billing @ Vendor <pat@example.test>", "Billing @ Vendor"),
        ("Vendor; Billing <pat@example.test>", "Vendor; Billing"),
        ('"other@elsewhere.test" <pat@example.test>', "other@elsewhere.test"),
    ],
)
def test_sender_with_an_unquoted_special_name_keeps_its_address(sender, name):
    # A display name with a comma is the usual shape of internal mail.
    m = convert(fake_msg(sender=sender))
    assert (m.sender_name, m.sender_address) == (name, "pat@example.test")


def test_recipient_names_with_commas_do_not_become_addresses():
    m = convert(fake_msg(to="Roe, Jane <jane@one.test>; Doe, John <john@two.test>"))
    assert m.to == ("jane@one.test", "john@two.test")


def test_to_and_cc_are_address_lists():
    m = convert(fake_msg(cc="C Three <c@three.test>, d@four.test"))
    assert m.to == ("a@one.test", "b@two.test")
    assert m.cc == ("c@three.test", "d@four.test")
    assert convert(fake_msg(to=None)).to == ()


def test_message_id_is_stripped_and_missing_is_none():
    # With or without its angle brackets it is the same id.
    assert convert(fake_msg()).message_id == "id-1@example.test"
    assert convert(fake_msg(messageId="id-1@example.test")).message_id == "id-1@example.test"
    assert convert(fake_msg(messageId=None)).message_id is None
    assert convert(fake_msg(messageId="  ")).message_id is None


def test_long_name_preferred_over_short():
    m = convert(fake_msg(attachments=[att("Long name.pdf", short="LONGNA~1.PD")]))
    assert m.attachments[0].name == "Long name.pdf"
    m = convert(fake_msg(attachments=[att("", short="SHORT.PDF"), att(None, short=None)]))
    assert [a.name for a in m.attachments] == ["SHORT.PDF", ""]


def test_hidden_flag_is_carried():
    m = convert(fake_msg(attachments=[att("x.png", hidden=True), att("y.pdf")]))
    assert [a.hidden for a in m.attachments] == [True, False]


def test_unreadable_attachment_is_kept_empty():
    class Broken:
        longFilename = "bad.pdf"
        shortFilename = None
        hidden = False
        type = SimpleNamespace(name="DATA")

        @property
        def data(self):
            raise RuntimeError("cannot read")

    m = convert(fake_msg(attachments=[Broken(), att("none.pdf", data=None)]))
    assert [(a.name, a.data) for a in m.attachments] == [("bad.pdf", b""), ("none.pdf", b"")]


def test_embedded_mail_is_converted_with_parent_id():
    inner = fake_msg(subject="inner", attachments=[att("in.pdf")])
    outer = fake_msg(attachments=[att("own.pdf"), att("", data=inner, kind="MSG")])
    m = convert(outer)
    assert [a.name for a in m.attachments] == ["own.pdf"]
    assert len(m.embedded) == 1
    assert m.embedded[0].source_id == "m.msg#1"
    assert m.embedded[0].file_sha256 is None
    assert m.embedded[0].attachments[0].name == "in.pdf"


def test_depth_limit_is_honoured():
    level2 = fake_msg(subject="two")
    level1 = fake_msg(subject="one", attachments=[att("", data=level2, kind="MSG")])
    top = fake_msg(attachments=[att("", data=level1, kind="MSG")])
    m = convert(top, max_depth=1)
    assert m.embedded[0].subject == "one"
    assert m.embedded[0].embedded == ()
    # The email that was too deep to open is still seen, as an empty attachment.
    unopened = RawAttachment(name=UNOPENED_EMAIL, data=b"", hidden=False)
    assert m.embedded[0].attachments == (unopened,)
    # So is one that has no content to open.
    broken = convert(fake_msg(attachments=[att("", data=None, kind="MSG")]))
    assert (broken.embedded, broken.attachments) == ((), (unopened,))
    m = convert(top, max_depth=2)
    assert m.embedded[0].embedded[0].source_id == "m.msg#1#1"
    assert m.embedded[0].attachments == ()
    shut = convert(top, max_depth=0)
    assert shut.embedded == ()
    assert len(shut.attachments) == 1


def test_naive_date_gets_utc_and_aware_date_is_kept():
    naive = convert(fake_msg(date=datetime(2026, 2, 3, 4, 5)))
    assert naive.sent == datetime(2026, 2, 3, 4, 5, tzinfo=UTC)
    zone = timezone(timedelta(hours=-5))
    aware = datetime(2026, 2, 3, 4, 5, tzinfo=zone)
    assert convert(fake_msg(date=aware)).sent == aware
    assert convert(fake_msg(date=None)).sent is None


# --- MsgFolderSource ---------------------------------------------------------


def snapshot(folder: Path):
    return sorted(
        (str(p.relative_to(folder)), p.stat().st_size, p.stat().st_mtime_ns)
        for p in folder.rglob("*")
    )


def test_list_ids_only_msg_files(tmp_path):
    for name in ("b.msg", "a.MSG", "~$c.msg", "d.pdf", "e.txt"):
        (tmp_path / name).write_bytes(b"x")
    (tmp_path / "sub.msg").mkdir()
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "f.msg").write_bytes(b"x")
    assert MsgFolderSource(tmp_path).list_ids() == ["a.MSG", "b.msg"]


def test_missing_folder_lists_nothing(tmp_path):
    assert MsgFolderSource(tmp_path / "nope").list_ids() == []


def test_zero_byte_file_is_busy(tmp_path):
    (tmp_path / "a.msg").write_bytes(b"")
    with pytest.raises(FileBusyError):
        MsgFolderSource(tmp_path).read("a.msg")


def test_locked_file_is_busy_after_retries(tmp_path, monkeypatch):
    (tmp_path / "a.msg").write_bytes(b"x")
    real_open = Path.open

    def locked(self, *args, **kwargs):
        if self.name == "a.msg":
            raise PermissionError("locked")
        return real_open(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", locked)
    sleeps = []
    source = MsgFolderSource(tmp_path, retries=3, sleep=sleeps.append)
    with pytest.raises(FileBusyError):
        source.read("a.msg")
    assert len(sleeps) == 2


def test_other_os_error_is_busy(tmp_path):
    with pytest.raises(FileBusyError):
        MsgFolderSource(tmp_path).read("missing.msg")


def test_junk_bytes_are_unreadable(tmp_path):
    (tmp_path / "a.msg").write_bytes(b"this is not an outlook item")
    with pytest.raises(MailUnreadableError):
        MsgFolderSource(tmp_path).read("a.msg")


@pytest.mark.parametrize("bad", ["..\\x.msg", "sub/x.msg", "C:x.msg", "../x.msg", "", "..", "."])
def test_source_id_must_be_a_plain_name(tmp_path, bad):
    with pytest.raises(ValueError):
        MsgFolderSource(tmp_path).read(bad)


def test_a_name_with_dots_in_it_is_a_plain_name(tmp_path):
    # Subjects such as "Invoice... attached" give file names with ".." in them.
    (tmp_path / "Invoice... attached.msg").write_bytes(b"junk, but found and read")
    with pytest.raises(MailUnreadableError):
        MsgFolderSource(tmp_path).read("Invoice... attached.msg")


def test_reading_changes_nothing(tmp_path):
    (tmp_path / "junk.msg").write_bytes(b"junk bytes")
    (tmp_path / "empty.msg").write_bytes(b"")
    (tmp_path / "other.txt").write_bytes(b"hello")
    old = 1_700_000_000
    for p in tmp_path.iterdir():
        os.utime(p, (old, old))
    before = snapshot(tmp_path)
    source = MsgFolderSource(tmp_path)
    for source_id in source.list_ids():
        with pytest.raises((FileBusyError, MailUnreadableError)):
            source.read(source_id)
    assert snapshot(tmp_path) == before


def test_parser_is_called_with_bytes_and_closed(tmp_path, monkeypatch):
    payload = OLE_MARKER + b"payload" * 300
    (tmp_path / "a.msg").write_bytes(payload)
    closed = []
    seen = []
    msg = fake_msg()
    msg.close = lambda: closed.append(True)

    import extract_msg

    def fake_open(data, **kwargs):
        seen.append(data)
        return msg

    monkeypatch.setattr(extract_msg, "openMsg", fake_open)
    m = MsgFolderSource(tmp_path).read("a.msg")
    assert seen == [payload]
    assert closed == [True]
    assert m.source_id == "a.msg"
    assert m.file_sha256 == mail_module.hashlib.sha256(payload).hexdigest()


def test_a_file_that_is_not_an_outlook_item_never_reaches_the_parser(tmp_path, monkeypatch):
    # The parser's file library would take short text for a file name and
    # open that file: a pointer to a file outside the inbox must not be followed.
    outside = tmp_path / "outside.msg"
    outside.write_bytes(OLE_MARKER + b"another email")
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    (inbox / "pointer.msg").write_bytes(str(outside).encode())

    import extract_msg

    def never(*args, **kwargs):
        raise AssertionError("the parser was called")

    monkeypatch.setattr(extract_msg, "openMsg", never)
    (inbox / "short.msg").write_bytes(OLE_MARKER + b"too short to be an email")
    for name in ("pointer.msg", "short.msg"):
        with pytest.raises(MailUnreadableError, match="not an Outlook item"):
            MsgFolderSource(inbox).read(name)


def test_other_entries_lists_non_emails_and_subfolders_only(tmp_path):
    for name in ("a.msg", "B.MSG", "loose.pdf", "notes.txt"):
        (tmp_path / name).write_bytes(b"x")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "inner.msg").write_bytes(b"x")
    assert MsgFolderSource(tmp_path).other_entries() == ["loose.pdf", "notes.txt", "sub/"]
    assert MsgFolderSource(tmp_path / "missing").other_entries() == []
