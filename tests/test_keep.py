"""Keeping what was collected (everything here is made up)."""

import hashlib
import json
import struct
from datetime import UTC, datetime
from pathlib import Path

import pytest

from apagent.__main__ import main
from apagent.collect import PdfFacts, collect_email
from apagent.io.files import FileBusyError, LocalFileStore
from apagent.io.mail import MailUnreadableError, MsgFolderSource, RawAttachment, RawMail
from apagent.keep import (
    EmailRecord,
    document_path,
    keep_all,
    keep_email,
    record_id_of,
    record_path,
)
from apagent.ledger import Ledger
from apagent.rules import load_intake

RULES = load_intake()
PDF1 = b"%PDF-1.7 made-up one"
PDF2 = b"%PDF-1.7 made-up two"
PDF3 = b"%PDF-1.7 made-up three"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def fake_read_pdf(data: bytes) -> PdfFacts:
    return PdfFacts(state="ok", pages=1, pages_without_text=0, page_texts=("hello",))


def att(name="a.pdf", data=PDF1, hidden=False):
    return RawAttachment(name=name, data=data, hidden=hidden)


def mail(source_id="a.msg", **over) -> RawMail:
    base = dict(
        source_id=source_id,
        file_sha256=sha(source_id.encode()),
        message_id=f"<{source_id}@example.test>",
        message_class="IPM.Note",
        sender_name="Pat",
        sender_address="pat@vendor.test",
        to=("ap@us.test",),
        cc=(),
        sent=datetime(2026, 1, 5, tzinfo=UTC),
        subject="Invoice",
        body="body",
        attachments=(att(),),
        embedded=(),
    )
    base.update(over)
    return RawMail(**base)


class FakeSource:
    def __init__(self, items):
        self.items = dict(items)

    def list_ids(self):
        return list(self.items)

    def read(self, source_id):
        item = self.items[source_id]
        if isinstance(item, Exception):
            raise item
        return item


def source_of(*mails):
    return FakeSource({m.source_id: m for m in mails})


class Env:
    def __init__(self, root: Path):
        self.root = root
        self.store = LocalFileStore(root)

    def ledger(self) -> Ledger:
        return Ledger(self.store)

    def run(self, source, store=None):
        store = store or self.store
        return keep_all(source, RULES, fake_read_pdf, store, Ledger(store))

    def snapshot(self) -> dict[str, bytes]:
        return {
            p.relative_to(self.root).as_posix(): p.read_bytes()
            for p in sorted(self.root.rglob("*"))
            if p.is_file()
        }


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path / "_agent")


def only(report):
    assert len(report.kept) == 1
    return report.kept[0]


def test_first_run_keeps_every_email_and_each_pdf_once(env):
    m1 = mail("a.msg", attachments=(att("x.pdf", PDF1), att("y.pdf", PDF2)))
    m2 = mail("b.msg", attachments=(att("z.pdf", PDF2),))
    report = env.run(source_of(m1, m2))
    assert [k.status for k in report.kept] == ["kept", "kept"]
    assert report.documents_written == 2
    assert report.documents_already_there == 1  # PDF2 in the second email
    snap = env.snapshot()
    for pdf in (PDF1, PDF2):
        assert snap[f"documents/{sha(pdf)}.pdf"] == pdf
    docs = [n for n in snap if n.startswith("documents/")]
    assert len(docs) == 2
    e1 = collect_email(m1, RULES, fake_read_pdf)
    rid = record_id_of(e1)
    assert rid == f"{e1.key}-" + sha("\n".join(sorted([sha(PDF1), sha(PDF2)])).encode())[:8]
    raw = snap[f"emails/{rid}.json"]
    assert raw.endswith(b"\n")
    rec = json.loads(raw)
    assert rec["version"] == 1
    assert rec["record_id"] == rid
    assert rec["documents"] == sorted([sha(PDF1), sha(PDF2)])
    assert rec["email"]["status"] == "new"
    assert rec["email"]["duplicate_of"] is None
    assert "data" not in rec["email"]["attachments"][0]
    assert raw == EmailRecord.model_validate_json(raw).file_bytes()
    expected = json.dumps(rec, sort_keys=True, indent=2, ensure_ascii=False) + "\n"
    assert raw.decode("utf-8") == expected


def test_rerun_writes_nothing_and_every_email_is_known(env):
    src = source_of(mail("a.msg"), mail("b.msg", attachments=(att("q.pdf", PDF2),)))
    env.run(src)
    before = env.snapshot()
    report = env.run(src)
    assert [k.status for k in report.kept] == ["known", "known"]
    assert report.documents_written == 0
    after = env.snapshot()
    assert set(after) == set(before)
    for name, data in before.items():
        if name == "ledger.jsonl":
            assert after[name].startswith(data)
        else:
            assert after[name] == data


def test_new_email_adds_only_its_record_and_new_documents(env):
    env.run(source_of(mail("a.msg")))
    before = env.snapshot()
    report = env.run(source_of(mail("a.msg"), mail("b.msg", attachments=(att("n.pdf", PDF3),))))
    assert [k.status for k in report.kept] == ["known", "kept"]
    added = set(env.snapshot()) - set(before)
    assert len(added) == 2
    assert f"documents/{sha(PDF3)}.pdf" in added


def test_same_pdf_in_two_emails_is_one_document(env):
    report = env.run(source_of(mail("a.msg"), mail("b.msg")))
    assert [n for n in env.snapshot() if n.startswith("documents/")] == [
        f"documents/{sha(PDF1)}.pdf"
    ]
    assert [(k.documents_new, k.documents_known) for k in report.kept] == [(1, 0), (0, 1)]


def test_same_email_under_two_source_ids_is_one_record_and_a_repeat(env):
    one = mail("a.msg", message_id="<same@example.test>")
    two = mail("a copy.msg", message_id="<SAME@example.test>")
    report = env.run(source_of(one, two))
    assert [k.status for k in report.kept] == ["kept", "known"]
    assert report.repeats == 1
    assert len([n for n in env.snapshot() if n.startswith("emails/")]) == 1
    # And again on a later run: still one record, still counted.
    again = env.run(source_of(one, two))
    assert [k.status for k in again.kept] == ["known", "known"]
    assert again.repeats == 1


def test_same_message_id_other_attachments_are_two_records(env):
    one = mail("a.msg", message_id="<same@example.test>")
    two = mail("b.msg", message_id="<same@example.test>", attachments=(att("o.pdf", PDF2),))
    report = env.run(source_of(one, two))
    assert [k.status for k in report.kept] == ["kept", "kept"]
    assert report.repeats == 0
    assert len([n for n in env.snapshot() if n.startswith("emails/")]) == 2


def test_other_content_at_a_document_path_blocks_that_email_only(env):
    path = env.root / document_path(sha(PDF1))
    path.parent.mkdir(parents=True)
    path.write_bytes(b"something else")
    bad = mail("a.msg")
    good = mail("b.msg", attachments=(att("g.pdf", PDF2),))
    report = env.run(source_of(bad, good))
    assert [k.status for k in report.kept] == ["blocked", "kept"]
    assert document_path(sha(PDF1)) in report.kept[0].detail
    assert path.read_bytes() == b"something else"
    emails = [n for n in env.snapshot() if n.startswith("emails/")]
    assert len(emails) == 1
    assert env.ledger().status(f"doc-{sha(PDF1)}") == "blocked"
    assert env.ledger().status(f"email-{report.kept[0].record_id}") is None


def test_zero_byte_document_blocks_then_completes_once_replaced(env):
    path = env.root / document_path(sha(PDF1))
    path.parent.mkdir(parents=True)
    path.write_bytes(b"")
    src = source_of(mail("a.msg"))
    assert only(env.run(src)).status == "blocked"
    assert not [n for n in env.snapshot() if n.startswith("emails/")]
    path.write_bytes(PDF1)  # a person replaced it
    report = only(env.run(src))
    # The record is written now; the document was put in place by the person.
    assert (report.status, report.documents_new, report.documents_known) == ("kept", 0, 1)
    assert only(env.run(src)).status == "known"
    assert len([n for n in env.snapshot() if n.startswith("emails/")]) == 1


class BusyOnce:
    """A store whose write_new of documents is locked."""

    def __init__(self, inner, fail_prefix):
        self._inner = inner
        self._prefix = fail_prefix

    def write_new(self, path, data):
        if path.startswith(self._prefix):
            raise FileBusyError(path)
        self._inner.write_new(path, data)

    def __getattr__(self, name):
        return getattr(self._inner, name)


def test_busy_document_means_busy_email_then_completed_next_run(env):
    src = source_of(mail("a.msg"))
    report = env.run(src, store=BusyOnce(env.store, "documents/"))
    assert only(report).status == "busy"
    assert not [n for n in env.snapshot() if n.startswith("emails/")]
    assert only(env.run(src)).status == "kept"


def test_busy_record_means_busy_email(env):
    src = source_of(mail("a.msg"))
    assert only(env.run(src, store=BusyOnce(env.store, "emails/"))).status == "busy"
    assert only(env.run(src)).status == "kept"


def test_lost_ledger_with_files_in_place_recovers_without_rewriting(env):
    src = source_of(mail("a.msg"), mail("b.msg", attachments=(att("n.pdf", PDF2),)))
    env.run(src)
    before = env.snapshot()
    (env.root / "ledger.jsonl").unlink()
    report = env.run(src)
    assert [k.status for k in report.kept] == ["known", "known"]
    after = env.snapshot()
    assert {n: d for n, d in after.items() if n != "ledger.jsonl"} == {
        n: d for n, d in before.items() if n != "ledger.jsonl"
    }


@pytest.mark.parametrize("damage", ["not json", "other id"])
def test_damaged_email_record_is_blocked_and_untouched(env, damage):
    m = mail("a.msg")
    rid = record_id_of(collect_email(m, RULES, fake_read_pdf))
    path = env.root / record_path(rid)
    path.parent.mkdir(parents=True)
    if damage == "not json":
        content = b"{ broken"
    else:
        good = EmailRecord(record_id="em-x-00000000", email={}, documents=())
        content = good.file_bytes()
    path.write_bytes(content)
    report = env.run(source_of(m))
    assert only(report).status == "blocked"
    assert record_path(rid) in only(report).detail
    assert path.read_bytes() == content


def test_odd_attachments(env):
    plain = mail("a.msg", attachments=())
    not_mail = mail("b.msg", message_class=RULES.collect.skip_message_classes[0], attachments=())
    empty_pdf = mail("c.msg", attachments=(att("e.pdf", b""),))
    non_pdf = mail("d.msg", attachments=(att("n.txt", b"just text"),))
    report = env.run(source_of(plain, not_mail, empty_pdf, non_pdf))
    assert [k.status for k in report.kept] == ["kept"] * 4
    snap = env.snapshot()
    assert not [n for n in snap if n.startswith("documents/")]
    assert len([n for n in snap if n.startswith("emails/")]) == 4
    records = [json.loads(d) for n, d in snap.items() if n.startswith("emails/")]
    assert sorted(r["email"]["status"] for r in records) == ["new", "new", "new", "not_mail"]
    assert all(r["documents"] == [] for r in records)


def test_unread_source_has_no_record_and_is_picked_up_later(env):
    items = {
        "a.msg": mail("a.msg"),
        "b.msg": FileBusyError("locked"),
        "c.msg": MailUnreadableError("bad"),
    }
    src = FakeSource(items)
    report = env.run(src)
    assert [u.reason for u in report.unread] == ["busy", "unreadable"]
    assert report.emails_found == 3
    assert len([n for n in env.snapshot() if n.startswith("emails/")]) == 1
    src.items["b.msg"] = mail("b.msg", attachments=(att("n.pdf", PDF2),))
    again = env.run(src)
    assert [k.status for k in again.kept] == ["known", "kept"]
    assert report.emails_unread == 2 and again.emails_unread == 1


def test_store_root_holds_only_documents_emails_and_ledger(env):
    env.run(source_of(mail("a.msg")))
    assert sorted(p.name for p in env.root.iterdir()) == ["documents", "emails", "ledger.jsonl"]


def test_progress_is_called_for_every_item(env):
    seen = []
    src = FakeSource({"a.msg": mail("a.msg"), "b.msg": FileBusyError("x")})
    keep_all(src, RULES, fake_read_pdf, env.store, env.ledger(), progress=seen.append)
    assert len(seen) == 2


def test_keep_email_directly_reports_counts(env):
    e = collect_email(mail("a.msg", attachments=(att("x.pdf", PDF1), att("y.pdf", PDF1))),
                      RULES, fake_read_pdf)
    k = keep_email(e, env.store, env.ledger())
    assert (k.status, k.documents_new, k.documents_known) == ("kept", 1, 0)


# --- real .msg files, built with the mail library's own writer -------------


def build_msg(path: Path, subject: str, message_id: str, attachments: list[tuple[str, bytes]]):
    from extract_msg.ole_writer import OleWriter

    def prop(tag, flags, value8):
        return struct.pack("<IIQ", tag, flags, value8)

    w = OleWriter()
    w.addEntry("__nameid_version1.0", storage=True)
    for sid in ("00020102", "00030102", "00040102"):
        w.addEntry(f"__nameid_version1.0/__substg1.0_{sid}", b"")
    entries = []
    for pid, text in (
        (0x001A, "IPM.Note"),
        (0x0037, subject),
        (0x1000, "made-up body"),
        (0x0C1A, "Pat <pat@vendor.test>"),
        (0x1035, message_id),
    ):
        data = text.encode("utf-16-le")
        w.addEntry(f"__substg1.0_{pid:04X}001F", data)
        entries.append(prop((pid << 16) | 0x1F, 6, len(data) + 2))
    n = len(attachments)
    w.addEntry(
        "__properties_version1.0", struct.pack("<8xIIII8x", 0, n, 0, n) + b"".join(entries)
    )
    for i, (name, data) in enumerate(attachments):
        base = f"__attach_version1.0_#{i:08X}"
        w.addEntry(base, storage=True)
        enc = name.encode("utf-16-le")
        w.addEntry(f"{base}/__substg1.0_3707001F", enc)
        w.addEntry(f"{base}/__substg1.0_37010102", data)
        props = [
            prop(0x3707001F, 6, len(enc) + 2),
            prop(0x37010102, 6, len(data)),
            prop(0x37050003, 6, 1),
        ]
        w.addEntry(f"{base}/__properties_version1.0", b"\x00" * 8 + b"".join(props))
    w.write(str(path))


def test_real_msg_files_end_to_end(tmp_path):
    inbox = tmp_path / "00 Inbox"
    inbox.mkdir()
    build_msg(inbox / "one.msg", "Invoice 1", "<one@x.test>", [("a.pdf", PDF1)])
    build_msg(inbox / "two.msg", "Invoice 2", "<two@x.test>",
              [("a again.pdf", PDF1), ("b.pdf", PDF2)])
    build_msg(inbox / "three.msg", "Hello", "<three@x.test>", [])
    (inbox / "loose.pdf").write_bytes(PDF3)
    (inbox / "sub").mkdir()
    inbox_before = {p.name: p.read_bytes() for p in inbox.iterdir() if p.is_file()}

    env = Env(tmp_path / "_agent")
    source = MsgFolderSource(inbox)
    report = env.run(source)
    assert [k.status for k in report.kept] == ["kept"] * 3
    assert report.documents_written == 2
    assert report.documents_already_there == 1
    assert sorted(n for n in env.snapshot() if n.startswith("documents/")) == sorted(
        f"documents/{sha(p)}.pdf" for p in (PDF1, PDF2)
    )
    again = env.run(source)
    assert [k.status for k in again.kept] == ["known"] * 3
    assert source.other_entries() == ["loose.pdf", "sub/"]
    assert {p.name: p.read_bytes() for p in inbox.iterdir() if p.is_file()} == inbox_before


# --- the command ------------------------------------------------------------


def write_config(tmp_path: Path) -> Path:
    cfg = tmp_path / "local.toml"
    root = (tmp_path / "AP").as_posix()
    cfg.write_text(
        f'[paths]\nsandbox_root = "{root}"\nautomation = "Co/Auto"\ntracker = "Co/T.xlsx"\n',
        encoding="utf-8",
    )
    return cfg


def test_collect_keep_command(tmp_path, capsys):
    cfg = write_config(tmp_path)
    inbox = tmp_path / "AP" / "Co" / "Auto" / "00 Inbox"
    inbox.mkdir(parents=True)
    build_msg(inbox / "one.msg", "Invoice 1", "<one@x.test>", [("a.pdf", PDF1)])
    (inbox / "loose.pdf").write_bytes(PDF3)
    assert main(["--config", str(cfg), "collect", "--keep"]) == 0
    out = capsys.readouterr().out
    assert "kept now: 1" in out
    assert "Documents written now: 1" in out
    assert "loose.pdf" in out
    state = tmp_path / "AP" / "Co" / "Auto" / "_agent"
    assert (state / "documents" / f"{sha(PDF1)}.pdf").read_bytes() == PDF1
    assert main(["--config", str(cfg), "collect", "--keep"]) == 0
    assert "already kept: 1" in capsys.readouterr().out


def test_collect_without_keep_writes_nothing(tmp_path, capsys, monkeypatch):
    cfg = write_config(tmp_path)
    inbox = tmp_path / "AP" / "Co" / "Auto" / "00 Inbox"
    inbox.mkdir(parents=True)
    build_msg(inbox / "one.msg", "Invoice 1", "<one@x.test>", [("a.pdf", PDF1)])
    monkeypatch.setattr("apagent.io.pdf.read_pdf", fake_read_pdf)
    assert main(["--config", str(cfg), "collect"]) == 0
    assert not (tmp_path / "AP" / "Co" / "Auto" / "_agent").exists()
