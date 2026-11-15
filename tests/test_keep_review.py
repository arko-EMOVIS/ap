"""Keeping what was collected: cases found by the independent review (all made up)."""

from pathlib import Path

import pytest
from tests.test_keep import PDF1, PDF2, RULES, att, fake_read_pdf, mail, sha, source_of

from apagent.collect import collect_email
from apagent.io.files import FileBusyError, LocalFileStore
from apagent.keep import document_path, keep_all, record_id_of, record_path
from apagent.ledger import Ledger


class Env:
    def __init__(self, root: Path):
        self.root = root
        self.store = LocalFileStore(root)

    def run(self, source, store=None):
        store = store or self.store
        return keep_all(source, RULES, fake_read_pdf, store, Ledger(store))


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path / "_agent")


def test_ledger_says_done_but_the_document_is_gone_blocks_instead_of_kept(env):
    env.run(source_of(mail("a.msg")))
    (env.root / document_path(sha(PDF1))).unlink()  # a sync that brought the ledger only
    report = env.run(source_of(mail("a.msg"), mail("b.msg")))
    assert [k.status for k in report.kept] == ["blocked", "blocked"]
    assert "not there" in report.kept[1].detail
    b = collect_email(mail("b.msg"), RULES, fake_read_pdf)
    assert not (env.root / record_path(record_id_of(b))).exists()
    assert not (env.root / document_path(sha(PDF1))).exists()


def test_ledger_says_done_but_the_record_is_gone_is_not_known(env):
    env.run(source_of(mail("a.msg")))
    a = collect_email(mail("a.msg"), RULES, fake_read_pdf)
    (env.root / record_path(record_id_of(a))).unlink()
    report = env.run(source_of(mail("a.msg")))
    assert [k.status for k in report.kept] == ["blocked"]


def test_same_email_with_the_attachment_under_another_name_does_not_stop_the_run(env):
    one = mail("a.msg", message_id="<same@example.test>", attachments=(att("scan.pdf", b"zzz"),))
    two = mail("b.msg", message_id="<same@example.test>", attachments=(att("scan.dat", b"zzz"),))
    report = env.run(source_of(one, two, mail("c.msg")))
    assert [k.status for k in report.kept] == ["kept", "known", "kept"]
    assert report.stopped == ""
    assert [k.status for k in env.run(source_of(two, one)).kept] == ["known", "known"]


class FailsOn:
    """A store whose write_new fails with ``error`` for one path."""

    def __init__(self, inner, path, error):
        self._inner, self._path, self._error = inner, path, error

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def write_new(self, path, data):
        if path == self._path:
            raise self._error
        self._inner.write_new(path, data)


def test_an_unexpected_error_on_one_email_does_not_stop_the_others(env):
    store = FailsOn(env.store, document_path(sha(PDF2)), OSError(28, "No space left on device"))
    m1 = mail("a.msg", attachments=(att("x.pdf", PDF2),))
    report = env.run(source_of(m1, mail("b.msg")), store=store)
    assert [k.status for k in report.kept] == ["blocked", "kept"]
    assert "could not be written" in report.kept[0].detail
    assert [k.status for k in env.run(source_of(m1, mail("b.msg"))).kept] == ["kept", "known"]


class LedgerLocksAfter:
    """A store whose ledger cannot be added to after ``n`` lines."""

    def __init__(self, inner, n):
        self._inner, self._left = inner, n

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def append_text(self, path, text):
        if self._left <= 0:
            raise FileBusyError(path)
        self._left -= 1
        self._inner.append_text(path, text)


def test_ledger_failure_stops_the_run_but_reports_what_was_done(env):
    mails = [mail(f"{n}.msg", attachments=()) for n in "abc"]
    report = env.run(source_of(*mails), store=LedgerLocksAfter(env.store, 2))
    assert report.kept[0].status == "kept"
    assert "Ledger" in report.stopped
    assert len(report.kept) < 3
    # the next run, with the ledger usable again, finishes the rest
    statuses = [k.status for k in env.run(source_of(*mails)).kept]
    assert statuses[0] == "known" and set(statuses[1:]) <= {"kept", "known"}
    for m in mails:
        record = record_path(record_id_of(collect_email(m, RULES, fake_read_pdf)))
        assert (env.root / record).exists()


def test_notes_from_collect_are_carried_on_the_result(env):
    report = env.run(source_of(mail("a.msg", attachments=(att("empty.pdf", b""),))))
    (kept,) = report.kept
    assert kept.status == "kept" and any("empty" in n for n in kept.notes)


def test_an_email_that_cannot_be_collected_is_unread_not_a_crash(env):
    odd = mail("odd.msg", message_id="<" + chr(0xD800) + "@example.test>")
    report = env.run(source_of(odd, mail("b.msg")))
    assert [u.source_id for u in report.unread] == ["odd.msg"]
    assert [k.status for k in report.kept] == ["kept"]


class LockedRead:
    """A store in which one existing file cannot be read just now."""

    def __init__(self, inner, path):
        self._inner, self._path = inner, path

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def read_bytes(self, path):
        if path == self._path:
            raise FileBusyError(path)
        return self._inner.read_bytes(path)


def test_a_locked_document_on_a_rerun_is_busy_not_blocked(env):
    env.run(source_of(mail("a.msg")))
    locked = LockedRead(env.store, document_path(sha(PDF1)))
    report = env.run(source_of(mail("a.msg")), store=locked)
    assert [k.status for k in report.kept] == ["busy"]
    assert [k.status for k in env.run(source_of(mail("a.msg"))).kept] == ["known"]
