"""Triage: settle by code or ask Claude, and read the answers (everything here is made up)."""

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from apagent.__main__ import main
from apagent.answers import CTX_ATTACHMENT_NAMES
from apagent.collect import PdfFacts
from apagent.io.files import FileBusyError, LocalFileStore
from apagent.keep import document_path, keep_all
from apagent.ledger import Ledger
from apagent.questions import QuestionDesk, answer_path
from apagent.rules import TriageRules, load_intake, load_triage_rules_text
from apagent.triage import (
    distinct_documents,
    documents_to_read,
    invoice_flags,
    run_triage,
)
from test_keep import att, build_msg, mail, source_of, write_config

RULES = load_intake()
RULES_TEXT = load_triage_rules_text()


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def pdf(name: str) -> bytes:
    return b"%PDF-1.7 made-up " + name.encode()


class Env:
    def __init__(self, root: Path, texts: dict[bytes, str] | None = None):
        self.root = root
        self.store = LocalFileStore(root)
        self.ledger = Ledger(self.store)
        self.desk = QuestionDesk(self.store, self.ledger)
        self.texts = texts if texts is not None else {}

    def read_pdf(self, data: bytes) -> PdfFacts:
        text = self.texts.get(data, "Invoice text")
        return PdfFacts(
            state="ok",
            pages=1,
            pages_without_text=0 if text.strip() else 1,
            page_texts=(text,),
        )

    def keep(self, *mails):
        return keep_all(source_of(*mails), RULES, self.read_pdf, self.store, self.ledger)

    def triage(self, rules=RULES, rules_text=RULES_TEXT):
        return run_triage(self.store, self.ledger, self.desk, self.read_pdf, rules, rules_text)

    def question_files(self) -> list[str]:
        return self.store.list_names("questions", "*.json")

    def answer(self, item, body: dict, name: str | None = None):
        path = self.root / "answers" / (name or f"{item.question_id}.answer.json")
        path.parent.mkdir(exist_ok=True)
        path.write_text(
            json.dumps({"question_id": item.question_id, "answer": body}), encoding="utf-8"
        )

    def question_data(self, item) -> dict:
        raw = (self.root / item.question_file).read_bytes()
        return json.loads(raw)["data"]


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path / "_agent")


def by_subject(report, subject):
    found = [i for i in report.items if i.subject == subject]
    assert len(found) == 1, [i.subject for i in report.items]
    return found[0]


def invoice_answer(*labels, email_type="invoice", confidence="high"):
    return {
        "email_type": email_type,
        "confidence": confidence,
        "reason": "Made-up reason.",
        "invoice_attachments": list(labels),
    }


# --- the question -----------------------------------------------------------


def test_question_data_has_exactly_the_fields_and_validates_an_answer(env):
    m = mail(
        "a.msg",
        subject="Invoice 7",
        body="Please pay.",
        attachments=(att("Inv 7.pdf", pdf("one")), att("photo.png", b"\x89PNG made-up")),
    )
    env.keep(m)
    item = by_subject(env.triage(), "Invoice 7")
    assert item.outcome == "asked"
    data = env.question_data(item)
    assert set(data) == {
        "record_id", "sender", "to", "cc", "sent", "subject", "body", "body_cut", "embedded",
        "attachments", CTX_ATTACHMENT_NAMES, "first_page_text",
    }
    assert data["record_id"] == item.record_id
    assert data["sender"] == {
        "name": "Pat", "address": "pat@vendor.test", "domain": "vendor.test", "internal": False,
    }
    assert data["to"] == ["ap@us.test"] and data["cc"] == []
    assert data["sent"] == "2026-01-05T00:00:00Z" or data["sent"].startswith("2026-01-05")
    assert data["body"] == "Please pay." and data["body_cut"] is False
    assert data["embedded"] == []
    pdf_entry, png_entry = data["attachments"]
    assert set(pdf_entry) == {
        "label", "kind", "size", "embedded_in", "pdf_state", "pages", "pages_without_text",
        "goods_receipt_form", "first_page_text",
    }
    assert pdf_entry["label"] == "Inv 7.pdf" and pdf_entry["pdf_state"] == "ok"
    assert pdf_entry["first_page_text"] == "Invoice text"
    assert set(png_entry) == {"label", "kind", "size", "embedded_in"}
    assert data[CTX_ATTACHMENT_NAMES] == ["Inv 7.pdf", "photo.png"]
    assert data["first_page_text"] == "Invoice text"

    env.answer(item, invoice_answer("Inv 7.pdf"))
    result = env.triage()
    got = by_subject(result, "Invoice 7")
    assert got.outcome == "answered"
    assert got.answer.invoice_attachments == ("Inv 7.pdf",)


def test_embedded_mails_are_in_the_data(env):
    from apagent.io.mail import RawMail

    inner = RawMail(
        source_id="inner", file_sha256="0" * 64, message_id=None, message_class="IPM.Note",
        sender_name="Sam", sender_address="sam@emovis.com", to=(), cc=(),
        sent=datetime(2026, 1, 2, tzinfo=UTC), subject="Original GR", body="goods in",
        attachments=(), embedded=(),
    )
    env.keep(mail("a.msg", subject="Fwd", attachments=(att(),), embedded=(inner,)))
    item = by_subject(env.triage(), "Fwd")
    (e,) = env.question_data(item)["embedded"]
    assert set(e) == {"sender_domain", "subject", "sent", "body"}
    assert e["sender_domain"] == "emovis.com" and e["subject"] == "Original GR"


def test_wrong_label_is_rejected_with_a_retry_file_then_corrected_answer_accepted(env):
    env.keep(mail("a.msg", subject="Inv", attachments=(att("Real.pdf", pdf("one")),)))
    item = by_subject(env.triage(), "Inv")
    env.answer(item, invoice_answer("Other.pdf"))
    bad = by_subject(env.triage(), "Inv")
    assert bad.outcome == "rejected"
    assert any("not an attachment" in p for p in bad.problems)
    assert bad.retry_file == answer_path(item.question_id, 2)
    assert bad.answer is None
    env.answer(item, invoice_answer("Real.pdf"), name=Path(bad.retry_file).name)
    good = by_subject(env.triage(), "Inv")
    assert good.outcome == "answered" and good.answer.invoice_attachments == ("Real.pdf",)


def test_rerun_asks_nothing_again_and_the_id_is_stable(env):
    env.keep(mail("a.msg", subject="One"), mail("b.msg", subject="Two",
             attachments=(att("b.pdf", pdf("two")),)))
    first = env.triage()
    assert [i.outcome for i in first.items] == ["asked", "asked"]
    files = env.question_files()
    assert len(files) == 2
    again = env.triage()
    assert [i.outcome for i in again.items] == ["waiting", "waiting"]
    assert [i.question_id for i in again.items] == [i.question_id for i in first.items]
    assert [i.question_file for i in again.items] == [i.question_file for i in first.items]
    assert env.question_files() == files
    assert len(first.needs_answer) == 2
    # A different rules text is a different question.
    changed = env.triage(rules_text=RULES_TEXT + "\nMore.")
    assert {i.question_id for i in changed.items}.isdisjoint({i.question_id for i in first.items})
    assert len(env.question_files()) == 4


def test_same_email_in_two_stores_gives_the_same_question_id(tmp_path):
    ids = []
    for n in (1, 2):
        e = Env(tmp_path / f"s{n}")
        e.keep(mail("a.msg", subject="One"))
        ids.append(e.triage().items[0].question_id)
    assert ids[0] == ids[1]


def test_not_mail_is_settled_by_code_with_no_question(env):
    env.keep(mail("w.msg", subject="Warm", message_class="IPM.Note.GroupMailbox.WarmupEmail"))
    report = env.triage()
    assert [i.outcome for i in report.items] == ["not_mail"]
    assert env.question_files() == []
    assert not (env.root / "questions").exists()


# --- documents that are not there -------------------------------------------


def _one_pdf_email(env):
    env.keep(mail("a.msg", subject="Inv", attachments=(att("a.pdf", pdf("one")),)))
    return env.root / document_path(sha(pdf("one")))


def test_missing_document_means_no_question_until_it_is_back(env):
    doc = _one_pdf_email(env)
    saved = doc.read_bytes()
    doc.unlink()  # the test removes its own temporary copy
    item = env.triage().items[0]
    assert item.outcome == "unavailable" and "document not available" in item.reason
    assert env.question_files() == []
    doc.write_bytes(saved)
    assert env.triage().items[0].outcome == "asked"


def test_document_with_the_wrong_hash_means_no_question(env):
    doc = _one_pdf_email(env)
    saved = doc.read_bytes()
    doc.write_bytes(b"something else")
    item = env.triage().items[0]
    assert item.outcome == "unavailable" and "does not match" in item.reason
    assert env.question_files() == []
    doc.write_bytes(saved)
    assert env.triage().items[0].outcome == "asked"


def test_locked_document_means_no_question_until_it_opens(env, monkeypatch):
    _one_pdf_email(env)
    real = LocalFileStore.read_bytes

    def locked(self, path):
        if path.startswith("documents/"):
            raise FileBusyError(path)
        return real(self, path)

    monkeypatch.setattr(LocalFileStore, "read_bytes", locked)
    item = env.triage().items[0]
    assert item.outcome == "unavailable" and "locked" in item.reason
    assert env.question_files() == []
    monkeypatch.setattr(LocalFileStore, "read_bytes", real)
    assert env.triage().items[0].outcome == "asked"


def test_one_bad_document_does_not_stop_the_other_emails(env):
    env.keep(
        mail("a.msg", subject="A", attachments=(att("a.pdf", pdf("one")),)),
        mail("b.msg", subject="B", attachments=(att("b.pdf", pdf("two")),)),
    )
    (env.root / document_path(sha(pdf("one")))).write_bytes(b"x")
    report = env.triage()
    assert by_subject(report, "A").outcome == "unavailable"
    assert by_subject(report, "B").outcome == "asked"


# --- the text of the first page ---------------------------------------------


def test_first_page_text_is_collapsed_and_cut(env):
    data = pdf("one")
    env.texts[data] = "Invoice\n\n  No.\t42   total\n" + "x" * 5000
    env.keep(mail("a.msg", subject="Inv", attachments=(att("a.pdf", data),)))
    short = RULES.model_copy(
        update={"triage": TriageRules(first_page_chars=20, max_attached_pdfs=6)}
    )
    item = by_subject(env.triage(rules=short), "Inv")
    d = env.question_data(item)
    assert d["attachments"][0]["first_page_text"] == "Invoice No. 42 total "[:20]
    assert d["first_page_text"] == "Invoice No. 42 total x"[:20]
    assert len(d["first_page_text"]) == 20


def test_default_cut_is_the_rules_setting(env):
    data = pdf("one")
    env.texts[data] = "y" * 5000
    env.keep(mail("a.msg", subject="Inv", attachments=(att("a.pdf", data),)))
    d = env.question_data(by_subject(env.triage(), "Inv"))
    assert len(d["attachments"][0]["first_page_text"]) == RULES.triage.first_page_chars == 1500


def test_scans_are_attached_and_text_pdfs_are_not(env):
    scan, text = pdf("scan"), pdf("text")
    env.texts[scan] = "  \n"
    env.texts[text] = "real words"
    env.keep(mail("a.msg", subject="Mixed", attachments=(att("s.pdf", scan), att("t.pdf", text))))
    item = by_subject(env.triage(), "Mixed")
    raw = json.loads((env.root / item.question_file).read_bytes())
    assert raw["attachments"] == [{"path": document_path(sha(scan)), "sha256": sha(scan)}]
    assert env.question_data(item)["attachments"][0]["first_page_text"] == ""


def test_attached_scans_are_capped_and_a_repeated_document_counts_once(env):
    scans = [pdf(f"scan{i}") for i in range(4)]
    for s in scans:
        env.texts[s] = ""
    attachments = (
        att("a.pdf", scans[0]), att("b.pdf", scans[0]), att("c.pdf", scans[1]),
        att("d.pdf", scans[2]), att("e.pdf", scans[3]),
    )
    env.keep(mail("a.msg", subject="Scans", attachments=attachments))
    capped = RULES.model_copy(
        update={"triage": TriageRules(first_page_chars=1500, max_attached_pdfs=3)}
    )
    item = by_subject(env.triage(rules=capped), "Scans")
    raw = json.loads((env.root / item.question_file).read_bytes())
    assert [a["sha256"] for a in raw["attachments"]] == [sha(s) for s in scans[:3]]
    assert len(env.question_data(item)["attachments"]) == 5  # all still listed in the data


def test_same_file_name_twice_gets_two_labels_and_either_can_be_named(env):
    env.keep(mail("a.msg", subject="Twins",
                  attachments=(att("inv.pdf", pdf("one")), att("inv.pdf", pdf("two")))))
    item = by_subject(env.triage(), "Twins")
    labels = env.question_data(item)[CTX_ATTACHMENT_NAMES]
    assert len(set(labels)) == 2 and labels[0] == "inv.pdf"
    env.answer(item, invoice_answer(labels[1]))
    got = by_subject(env.triage(), "Twins")
    assert got.outcome == "answered" and got.answer.invoice_attachments == (labels[1],)


def test_empty_pdf_has_no_document_and_is_flagged_when_named_an_invoice(env):
    env.keep(mail("a.msg", subject="Empty", attachments=(att("e.pdf", b""),)))
    item = by_subject(env.triage(), "Empty")
    assert item.outcome == "asked"  # no document needed for an empty file
    entry = env.question_data(item)["attachments"][0]
    assert entry["pdf_state"] == "empty" and entry["first_page_text"] == ""
    assert entry["size"] == 0
    env.answer(item, invoice_answer("e.pdf"))
    report = env.triage()
    assert documents_to_read(report, report.records) == []
    (flag,) = invoice_flags(report, report.records)
    assert flag.label == "e.pdf" and "empty" in flag.reason


# --- what goes on to the read step ------------------------------------------


def test_non_pdf_invoice_is_a_flag_and_pdfs_go_to_read(env):
    m = mail("a.msg", subject="Photo", attachments=(
        att("scan.png", b"\x89PNG made-up"), att("inv.pdf", pdf("one")),
        att("t.xlsx", b"PK made-up"),
    ))
    env.keep(m)
    item = by_subject(env.triage(), "Photo")
    env.answer(item, invoice_answer("scan.png", "inv.pdf", "t.xlsx"))
    report = env.triage()
    assert documents_to_read(report, report.records) == [
        (item.record_id, "inv.pdf", sha(pdf("one")))
    ]
    flags = invoice_flags(report, report.records)
    assert [(f.label, "image" in f.reason or "spreadsheet" in f.reason) for f in flags] == [
        ("scan.png", True), ("t.xlsx", True),
    ]


def test_unanswered_and_non_billable_emails_give_nothing_to_read(env):
    env.keep(mail("a.msg", subject="Stmt"), mail("b.msg", subject="Open",
             attachments=(att("o.pdf", pdf("two")),)))
    item = by_subject(env.triage(), "Stmt")
    env.answer(item, invoice_answer(email_type="other"))
    report = env.triage()
    assert by_subject(report, "Stmt").outcome == "answered"
    assert documents_to_read(report, report.records) == []
    assert invoice_flags(report, report.records) == []


def test_distinct_documents_group_by_document_and_order_by_earliest_sent(env):
    shared, only_late, only_early = pdf("shared"), pdf("late"), pdf("early")
    env.keep(
        mail("a.msg", subject="Late", sent=datetime(2026, 3, 1, tzinfo=UTC),
             attachments=(att("l.pdf", only_late), att("s1.pdf", shared))),
        mail("b.msg", subject="Mid", sent=datetime(2026, 2, 1, tzinfo=UTC),
             attachments=(att("s2.pdf", shared),)),
        mail("c.msg", subject="Early", sent=datetime(2026, 1, 1, tzinfo=UTC),
             attachments=(att("e.pdf", only_early),)),
    )
    first = env.triage()
    for item in first.items:
        labels = {"Late": ("l.pdf", "s1.pdf"), "Mid": ("s2.pdf",), "Early": ("e.pdf",)}
        env.answer(item, invoice_answer(*labels[item.subject]))
    report = env.triage()
    assert len(documents_to_read(report, report.records)) == 4
    docs = distinct_documents(report, report.records)
    assert [d.sha256 for d in docs] == [sha(only_early), sha(shared), sha(only_late)]
    shared_doc = docs[1]
    assert [c.label for c in shared_doc.carriers] == ["s2.pdf", "s1.pdf"]
    assert [c.sent[:10] for c in shared_doc.carriers] == ["2026-02-01", "2026-03-01"]


# --- damaged records and blocked questions ----------------------------------


def test_damaged_record_is_reported_and_the_rest_still_run(env):
    env.keep(mail("a.msg", subject="Good"))
    (env.root / "emails" / "broken-1234.json").write_text("{ not json", encoding="utf-8")
    (env.root / "emails" / "odd-5678.json").write_text('{"version": 1}', encoding="utf-8")
    report = env.triage()
    assert by_subject(report, "Good").outcome == "asked"
    bad = [i for i in report.items if i.outcome == "unavailable"]
    assert sorted(i.record_id for i in bad) == ["broken-1234", "odd-5678"]
    assert all("unreadable record" in i.reason for i in bad)
    assert len(report.records) == 1


def test_a_blocked_question_does_not_stop_the_others(env, monkeypatch):
    env.keep(mail("a.msg", subject="A"), mail("b.msg", subject="B",
             attachments=(att("b.pdf", pdf("two")),)))
    real = LocalFileStore.write_new

    def busy(self, path, data):
        if path.startswith("questions/") and b'"subject": "A"' in data:
            raise FileBusyError(path)
        return real(self, path, data)

    monkeypatch.setattr(LocalFileStore, "write_new", busy)
    report = env.triage()
    a = by_subject(report, "A")
    assert a.outcome == "unavailable" and "locked" in a.reason
    assert by_subject(report, "B").outcome == "asked"
    assert len(env.question_files()) == 1
    monkeypatch.setattr(LocalFileStore, "write_new", real)
    assert by_subject(env.triage(), "A").outcome == "asked"


def test_triage_changes_only_questions_and_the_ledger(env):
    env.keep(mail("a.msg", subject="A"))
    snapshot = {
        p.relative_to(env.root).as_posix(): p.read_bytes()
        for p in env.root.rglob("*") if p.is_file() and "ledger" not in p.name
    }
    env.triage()
    env.triage()
    after = {
        p.relative_to(env.root).as_posix(): p.read_bytes()
        for p in env.root.rglob("*") if p.is_file() and "ledger" not in p.name
    }
    assert {k: v for k, v in after.items() if not k.startswith("questions/")} == snapshot
    assert len([k for k in after if k.startswith("questions/")]) == 1


# --- the setting ------------------------------------------------------------


def test_settings_must_be_positive():
    with pytest.raises(ValueError):
        TriageRules(first_page_chars=0, max_attached_pdfs=1)
    with pytest.raises(ValueError):
        TriageRules(first_page_chars=1, max_attached_pdfs=0)
    assert RULES.triage.max_attached_pdfs == 6


# --- the command ------------------------------------------------------------


def test_triage_command_end_to_end(tmp_path, capsys, monkeypatch):
    cfg = write_config(tmp_path)
    inbox = tmp_path / "AP" / "Co" / "Auto" / "00 Inbox"
    inbox.mkdir(parents=True)
    build_msg(inbox / "one.msg", "Invoice 1", "<one@x.test>", [("a.pdf", pdf("one"))])
    build_msg(inbox / "two.msg", "Hello there", "<two@x.test>", [])
    env = Env(tmp_path / "unused")
    monkeypatch.setattr("apagent.io.pdf.read_pdf", env.read_pdf)
    assert main(["--config", str(cfg), "collect", "--keep"]) == 0
    capsys.readouterr()

    state = tmp_path / "AP" / "Co" / "Auto" / "_agent"
    assert main(["--config", str(cfg), "triage", "--list"]) == 0
    out = capsys.readouterr().out
    assert "Emails kept: 2" in out
    assert "waiting for an answer: 2 (2 questions written now)" in out
    assert "questions" in out and "answers" in out
    assert "Invoice 1" in out
    questions = sorted((state / "questions").iterdir())
    assert len(questions) == 2

    ids = {}
    for q in questions:
        body = json.loads(q.read_bytes())
        ids[body["data"]["subject"]] = body
    one = ids["Invoice 1"]
    label = one["data"][CTX_ATTACHMENT_NAMES][0]
    answers = state / "answers"
    answers.mkdir()
    (answers / f"{one['id']}.answer.json").write_text(
        json.dumps({"question_id": one["id"], "answer": invoice_answer(label)}), encoding="utf-8"
    )
    hello = ids["Hello there"]
    (answers / f"{hello['id']}.answer.json").write_text(
        json.dumps({"question_id": hello["id"], "answer": invoice_answer("nope.pdf")}),
        encoding="utf-8",
    )

    assert main(["--config", str(cfg), "triage", "--list"]) == 0
    out = capsys.readouterr().out
    assert "answered: 1" in out
    assert "by type invoice: 1" in out and "by confidence high: 1" in out
    assert "waiting for an answer: 0" in out
    assert "rejected answers: 1" in out
    assert f"write a corrected answer as answers/{hello['id']}.answer.2.json" in out
    assert "Invoice attachments to read: 1 (1 distinct documents)" in out
    assert "invoices 1" in out
    assert len(list((state / "questions").iterdir())) == 2


def test_triage_command_with_nothing_kept(tmp_path, capsys):
    cfg = write_config(tmp_path)
    (tmp_path / "AP" / "Co" / "Auto").mkdir(parents=True)
    assert main(["--config", str(cfg), "triage"]) == 0
    assert "Emails kept: 0" in capsys.readouterr().out
