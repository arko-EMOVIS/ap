"""Read: one question per invoice document, vendor examples by code (everything is made up)."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from apagent.__main__ import main
from apagent.collect import PdfFacts
from apagent.io.files import FileBusyError, LocalFileStore
from apagent.io.tracker import TrackerRow
from apagent.keep import document_path
from apagent.questions import answer_path
from apagent.read import (
    ReadReport,
    answer_line,
    recognise_vendor,
    run_read,
    vendor_examples,
)
from apagent.rules import ReadRules, load_intake, load_read_rules_text
from apagent.vendors import vendor_master
from test_keep import att, build_msg, mail, write_config
from test_tracker import FULL_HEADER, make
from test_triage import Env as TriageEnv
from test_triage import by_subject, invoice_answer, pdf, sha

RULES = load_intake()
RULES_TEXT = load_read_rules_text()


class Env(TriageEnv):
    def __init__(self, root: Path):
        super().__init__(root)
        self.states: dict[bytes, str] = {}

    def read_pdf(self, data: bytes) -> PdfFacts:
        state = self.states.get(data)
        if state:
            return PdfFacts(state=state, pages=0, pages_without_text=0)
        return super().read_pdf(data)

    def prep(self, *pairs):
        """Keep the mails, answer triage (invoice, with these attachments); the triage report."""
        self.keep(*[m for m, _ in pairs])
        report = self.triage()
        for m, labels in pairs:
            item = by_subject(report, m.subject)
            if item.outcome != "answered":
                self.answer(item, invoice_answer(*labels))
        return self.triage()

    def read(self, report, rows=(), rules=RULES, rules_text=RULES_TEXT) -> ReadReport:
        return run_read(self.store, self.desk, self.read_pdf, rules, rules_text, report, rows)


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path / "_agent")


def only(report: ReadReport):
    assert len(report.items) == 1, report.items
    return report.items[0]


def field(value, page=1, confidence="high"):
    return {"value": value, "confidence": confidence, "page": page}


NULL = {"value": None, "confidence": "high", "page": None}


def read_answer(**over):
    body = {
        "document_type": "invoice",
        "vendor_name": field("Acme Widgets Ltd"),
        "invoice_number": field("INV-77"),
        "invoice_date": field("2026-01-02"),
        "currency": field("USD"),
        "total": field("120.00"),
        "tax": NULL,
        "gst": NULL,
        "qst": NULL,
        "billed_entity": field("Made-up Co"),
        "account_number": NULL,
        "service_period": NULL,
        "remit_to": NULL,
        "suggested_description": "Widgets, January 2026",
    }
    body.update(over)
    return body


def row(n, received, **over):
    base = dict(
        row=n, date_received=received, company="1391", vendor_id="100200",
        vendor_name="Acme Widgets Ltd", invoice_number=f"A{n}", invoice_date=received,
        currency="USD", amount=Decimal("100.5"), description=f"Widgets {n}",
    )
    base.update(over)
    return TrackerRow(**base)


ACME_TEXT = "Acme Widgets Ltd\nInvoice INV-77\nTotal 120.00"


def acme_pdf(env, name="one"):
    data = pdf(name)
    env.texts[data] = ACME_TEXT
    return data


# --- one question per document ----------------------------------------------


def test_one_question_per_document_even_when_three_emails_carry_it(env):
    data = acme_pdf(env)
    report = env.prep(
        (mail("a.msg", subject="First", sent=datetime(2026, 1, 1, tzinfo=UTC),
              attachments=(att("a.pdf", data),)), ["a.pdf"]),
        (mail("b.msg", subject="Again", sent=datetime(2026, 1, 3, tzinfo=UTC),
              attachments=(att("b.pdf", data),)), ["b.pdf"]),
        (mail("c.msg", subject="Reminder", sent=datetime(2026, 1, 2, tzinfo=UTC),
              attachments=(att("c.pdf", data),)), ["c.pdf"]),
    )
    item = only(env.read(report))
    assert item.outcome == "asked" and item.sha256 == sha(data)
    assert [c.label for c in item.carriers] == ["a.pdf", "c.pdf", "b.pdf"]
    assert len([n for n in env.question_files() if n.startswith("read-")]) == 1


def test_question_data_has_exactly_the_fields_and_the_document_is_attached(env):
    data = acme_pdf(env)
    m = mail("a.msg", subject="Inv 77", body="Please pay " + "x" * 50,
             attachments=(att("Inv 77.pdf", data), att("copy.pdf", data), att("o.png", b"\x89PNG")))
    report = env.prep((m, ["Inv 77.pdf", "copy.pdf"]))
    short = RULES.model_copy(update={"read": ReadRules(email_body_chars=15)})
    item = only(env.read(report, rules=short))
    raw = json.loads((env.root / item.question_file).read_bytes())
    assert raw["task"] == "read"
    assert raw["rules"] == RULES_TEXT
    assert raw["attachments"] == [{"path": document_path(sha(data)), "sha256": sha(data)}]
    d = raw["data"]
    assert set(d) == {"document", "emails", "vendor_examples"}
    assert d["document"] == {
        "sha256": sha(data), "pages": 1, "pages_without_text": 0,
        "names": ["Inv 77.pdf", "copy.pdf"],
    }
    (e,) = d["emails"]
    assert set(e) == {"record_id", "email_type", "sender", "sent", "subject", "body"}
    assert e["record_id"] == report.records[0].record_id
    assert e["email_type"] == "invoice"
    assert e["sender"] == {"name": "Pat", "domain": "vendor.test", "internal": False}
    assert e["sent"].startswith("2026-01-05") and e["subject"] == "Inv 77"
    assert e["body"] == ("Please pay " + "x" * 50)[:15]
    assert d["vendor_examples"] == []


def test_a_later_email_with_the_same_pdf_does_not_change_the_question(env):
    data = acme_pdf(env)
    first_mail = mail("a.msg", subject="Inv", attachments=(att("a.pdf", data),))
    first = only(env.read(env.prep((first_mail, ["a.pdf"]))))
    assert first.outcome == "asked"
    env.answer(first, read_answer())

    later = mail("b.msg", subject="Reminder", body="Second notice!",
                 sent=datetime(2026, 3, 1, tzinfo=UTC), attachments=(att("again.pdf", data),))
    report = env.prep((first_mail, ["a.pdf"]), (later, ["again.pdf"]))
    again = only(env.read(report))
    assert again.question_id == first.question_id
    assert again.outcome == "answered" and again.answer.invoice_number.value == "INV-77"
    assert [c.label for c in again.carriers] == ["a.pdf", "again.pdf"]
    assert len([n for n in env.question_files() if n.startswith("read-")]) == 1


# --- answers ----------------------------------------------------------------


def test_valid_answer_is_accepted_and_invalid_one_rejected_then_corrected(env):
    data = acme_pdf(env)
    report = env.prep((mail("a.msg", subject="Inv", attachments=(att("a.pdf", data),)), ["a.pdf"]))
    item = only(env.read(report))
    no_page = {"value": "X1", "confidence": "high", "page": None}
    env.answer(item, read_answer(invoice_number=no_page))
    bad = only(env.read(report))
    assert bad.outcome == "rejected" and bad.answer is None
    assert any("page" in p for p in bad.problems)
    assert bad.retry_file == answer_path(item.question_id, 2)
    env.answer(item, read_answer(), name=Path(bad.retry_file).name)
    good = only(env.read(report))
    assert good.outcome == "answered"
    assert good.answer.vendor_name.value == "Acme Widgets Ltd"
    assert good.answer.total.value == Decimal("120.00")
    line = answer_line(good)
    assert (line.document_type, line.invoice_number, line.invoice_date, line.total) == (
        "invoice", "INV-77", "2026-01-02", "120.00")
    assert line.currency == "USD" and line.lowest_confidence == "high"


def test_lowest_confidence_among_the_listed_fields(env):
    data = acme_pdf(env)
    report = env.prep((mail("a.msg", subject="Inv", attachments=(att("a.pdf", data),)), ["a.pdf"]))
    item = only(env.read(report))
    env.answer(item, read_answer(currency=field("USD", confidence="medium")))
    assert answer_line(only(env.read(report))).lowest_confidence == "medium"


# --- recognising the vendor -------------------------------------------------


def vendors(*names_by_id):
    rows = [
        row(n, date(2025, 1, 1), vendor_id=sid, vendor_name=name)
        for n, (sid, name) in enumerate(names_by_id, start=1)
    ]
    return vendor_master(rows)


def test_vendor_is_recognised_by_a_spelling_in_the_text():
    v = vendors(("100200", "ACME Widgets, Ltd."), ("300", "Other Supplies Inc"))
    assert recognise_vendor(["Header\nacme   widgets ltd\nInvoice"], v) == "100200"
    assert recognise_vendor(["Acme Widgets", "page two: LTD"], v) is None  # name not whole
    assert recognise_vendor(["Billed by ACME-WIDGETS (LTD)"], v) == "100200"
    assert recognise_vendor(["Billed by Acme\nWidgets\nLtd"], v) == "100200"  # line breaks
    assert recognise_vendor(["page one", "Other Supplies Inc, 5 Main St"], v) == "300"


def test_not_recognised_when_two_vendors_appear_or_none():
    v = vendors(("100200", "Acme Widgets Ltd"), ("300", "Other Supplies Inc"))
    assert recognise_vendor(["Acme Widgets Ltd and Other Supplies Inc"], v) is None
    assert recognise_vendor(["nothing here"], v) is None
    assert recognise_vendor([], v) is None


def test_two_spellings_of_one_vendor_is_still_one_vendor():
    v = vendors(("100200", "Acme Widgets Ltd"), ("0100200", "Acme Widgets Limited"))
    assert recognise_vendor(["Acme Widgets Ltd, formerly Acme Widgets Limited"], v) == "100200"


def test_short_names_and_parts_of_longer_words_do_not_count():
    v = vendors(("100200", "ACME"), ("300", "Widgets Ltd"))
    assert recognise_vendor(["ACME invoice"], v) is None  # 4 characters: not used
    assert recognise_vendor(["ACME invoice"], v, min_vendor_name_chars=4) == "100200"
    assert recognise_vendor(["Mega Widgets Ltdx"], v) is None  # not a whole word
    assert recognise_vendor(["SuperWidgets Ltd"], v) is None
    assert recognise_vendor(["Mega Widgets Ltd"], v) == "300"


# --- the examples -----------------------------------------------------------


def question_data(env, item):
    return env.question_data(item)


def test_examples_only_from_rows_before_the_emails_date_newest_first_and_capped(env):
    data = acme_pdf(env)
    report = env.prep((mail("a.msg", subject="Inv", sent=datetime(2026, 1, 5, tzinfo=UTC),
                            attachments=(att("a.pdf", data),)), ["a.pdf"]))
    rows = [
        row(1, date(2025, 10, 1), description="Oct widgets"),
        row(2, date(2025, 12, 1), description="Dec widgets", amount=Decimal("7")),
        row(3, date(2025, 11, 1), description="Nov widgets"),
        row(4, date(2025, 9, 1), description="Sep widgets"),
        row(5, date(2026, 1, 5), description="Same day: not before"),
        row(6, date(2026, 2, 1), description="The invoice's own row, later"),
        row(7, date(2025, 12, 15), description=None),  # no description: skipped
        row(8, date(2025, 12, 20), vendor_id="999", vendor_name="Someone Else Ltd",
            description="Other vendor"),
    ]
    item = only(env.read(report, rows))
    assert item.supplier_id == "100200"
    examples = question_data(env, item)["vendor_examples"]
    assert [e["description"] for e in examples] == ["Dec widgets", "Nov widgets", "Oct widgets"]
    assert examples[0] == {
        "company": "1391", "vendor_name": "Acme Widgets Ltd", "invoice_number": "A2",
        "invoice_date": "2025-12-01", "currency": "USD", "amount": "7.00",
        "description": "Dec widgets",
    }
    assert examples[1]["amount"] == "100.50"


def test_cap_is_the_rules_setting(env):
    data = acme_pdf(env)
    report = env.prep((mail("a.msg", subject="Inv", attachments=(att("a.pdf", data),)), ["a.pdf"]))
    rows = [row(n, date(2025, 12, n)) for n in range(1, 6)]
    one = RULES.model_copy(update={"read": ReadRules(max_examples=1)})
    item = only(env.read(report, rows, rules=one))
    assert [e["invoice_number"] for e in question_data(env, item)["vendor_examples"]] == ["A5"]


def test_no_examples_when_the_email_has_no_date(env):
    data = acme_pdf(env)
    report = env.prep((mail("a.msg", subject="Inv", sent=None,
                            attachments=(att("a.pdf", data),)), ["a.pdf"]))
    item = only(env.read(report, [row(1, date(2025, 12, 1))]))
    assert item.supplier_id == "100200"  # recognised, but nothing to show
    assert question_data(env, item)["vendor_examples"] == []


def test_vendor_examples_function_directly():
    rows = [row(1, date(2025, 12, 1)), row(2, date(2025, 12, 1), description="Later row")]
    sent = "2026-01-05T00:00:00Z"
    assert [e["invoice_number"] for e in vendor_examples("100200", rows, sent, 5)] == ["A2", "A1"]
    assert vendor_examples(None, rows, sent, 5) == []
    assert vendor_examples("100200", rows, None, 5) == []
    assert vendor_examples("100200", rows, "not a date", 5) == []
    assert vendor_examples("100200", rows, sent, 0) == []


def test_no_tracker_rows_means_no_examples_and_it_still_runs(env):
    data = acme_pdf(env)
    report = env.prep((mail("a.msg", subject="Inv", attachments=(att("a.pdf", data),)), ["a.pdf"]))
    item = only(env.read(report))
    assert item.outcome == "asked" and item.supplier_id is None
    assert question_data(env, item)["vendor_examples"] == []


def test_unrecognised_vendor_gets_no_examples_even_with_rows(env):
    data = pdf("plain")  # text "Invoice text": no vendor name in it
    report = env.prep((mail("a.msg", subject="Inv", attachments=(att("a.pdf", data),)), ["a.pdf"]))
    item = only(env.read(report, [row(1, date(2025, 12, 1))]))
    assert item.supplier_id is None
    assert question_data(env, item)["vendor_examples"] == []


# --- documents that are not asked -------------------------------------------


def test_goods_receipt_forms_encrypted_and_damaged_documents_are_flagged_not_asked(env):
    form, locked, broken, fine = pdf("form"), pdf("locked"), pdf("broken"), pdf("fine")
    env.texts[form] = "Goods receipt 5000\nTotal amount to be invoiced 10.00"
    env.states[locked] = "encrypted"
    env.states[broken] = "damaged"
    report = env.prep(
        (mail("a.msg", subject="A", sent=datetime(2026, 1, 1, tzinfo=UTC),
              attachments=(att("form.pdf", form),)), ["form.pdf"]),
        (mail("b.msg", subject="B", sent=datetime(2026, 1, 2, tzinfo=UTC),
              attachments=(att("locked.pdf", locked),)), ["locked.pdf"]),
        (mail("c.msg", subject="C", sent=datetime(2026, 1, 3, tzinfo=UTC),
              attachments=(att("broken.pdf", broken),)), ["broken.pdf"]),
        (mail("d.msg", subject="D", sent=datetime(2026, 1, 4, tzinfo=UTC),
              attachments=(att("fine.pdf", fine),)), ["fine.pdf"]),
    )
    result = env.read(report)
    assert [i.outcome for i in result.items] == ["flagged", "flagged", "flagged", "asked"]
    reasons = [i.reason for i in result.items[:3]]
    assert "goods-receipt form" in reasons[0]
    assert "encrypted" in reasons[1] and "damaged" in reasons[2]
    assert all(i.question_id is None for i in result.items[:3])
    assert len([n for n in env.question_files() if n.startswith("read-")]) == 1


def _one_doc(env):
    data = acme_pdf(env)
    report = env.prep((mail("a.msg", subject="Inv", attachments=(att("a.pdf", data),)), ["a.pdf"]))
    return report, env.root / document_path(sha(data))


def test_missing_document_is_unavailable_and_asked_once_it_is_back(env):
    report, doc = _one_doc(env)
    saved = doc.read_bytes()
    doc.unlink()  # the test removes its own temporary copy
    item = only(env.read(report))
    assert item.outcome == "unavailable" and "missing" in item.reason
    assert not [n for n in env.question_files() if n.startswith("read-")]
    doc.write_bytes(saved)
    assert only(env.read(report)).outcome == "asked"


def test_document_with_the_wrong_hash_is_unavailable_until_fixed(env):
    report, doc = _one_doc(env)
    saved = doc.read_bytes()
    doc.write_bytes(b"something else")
    item = only(env.read(report))
    assert item.outcome == "unavailable" and "does not match" in item.reason
    assert not [n for n in env.question_files() if n.startswith("read-")]
    doc.write_bytes(saved)
    assert only(env.read(report)).outcome == "asked"


def test_locked_document_is_unavailable_until_it_opens(env, monkeypatch):
    report, _ = _one_doc(env)
    real = LocalFileStore.read_bytes

    def locked(self, path):
        if path.startswith("documents/"):
            raise FileBusyError(path)
        return real(self, path)

    monkeypatch.setattr(LocalFileStore, "read_bytes", locked)
    item = only(env.read(report))
    assert item.outcome == "unavailable" and "locked" in item.reason
    monkeypatch.setattr(LocalFileStore, "read_bytes", real)
    assert only(env.read(report)).outcome == "asked"


def test_one_bad_document_does_not_stop_the_others(env):
    one, two = acme_pdf(env, "one"), acme_pdf(env, "two")
    report = env.prep(
        (mail("a.msg", subject="A", sent=datetime(2026, 1, 1, tzinfo=UTC),
              attachments=(att("a.pdf", one),)), ["a.pdf"]),
        (mail("b.msg", subject="B", sent=datetime(2026, 1, 2, tzinfo=UTC),
              attachments=(att("b.pdf", two),)), ["b.pdf"]),
    )
    (env.root / document_path(sha(one))).write_bytes(b"x")
    result = env.read(report)
    assert [i.outcome for i in result.items] == ["unavailable", "asked"]


def test_a_blocked_question_file_does_not_stop_the_others(env, monkeypatch):
    one, two = acme_pdf(env, "one"), acme_pdf(env, "two")
    report = env.prep(
        (mail("a.msg", subject="A", sent=datetime(2026, 1, 1, tzinfo=UTC),
              attachments=(att("a.pdf", one),)), ["a.pdf"]),
        (mail("b.msg", subject="B", sent=datetime(2026, 1, 2, tzinfo=UTC),
              attachments=(att("b.pdf", two),)), ["b.pdf"]),
    )
    real = LocalFileStore.write_new

    def busy(self, path, data):
        if path.startswith("questions/read-") and sha(one).encode() in data:
            raise FileBusyError(path)
        return real(self, path, data)

    monkeypatch.setattr(LocalFileStore, "write_new", busy)
    result = env.read(report)
    assert result.items[0].outcome == "unavailable" and "locked" in result.items[0].reason
    assert result.items[1].outcome == "asked"
    monkeypatch.setattr(LocalFileStore, "write_new", real)
    assert only_ids(env.read(report)) == ["asked", "waiting"]


def only_ids(report):
    return [i.outcome for i in report.items]


def test_documents_of_emails_not_yet_triaged_are_not_read(env):
    data = acme_pdf(env)
    env.keep(mail("a.msg", subject="Inv", attachments=(att("a.pdf", data),)))
    assert env.read(env.triage()).items == ()


# --- reruns -----------------------------------------------------------------


def test_rerun_writes_nothing_new_and_changed_rules_text_is_a_new_question(env):
    data = acme_pdf(env)
    report = env.prep((mail("a.msg", subject="Inv", attachments=(att("a.pdf", data),)), ["a.pdf"]))
    first = only(env.read(report))
    snapshot = {
        p.relative_to(env.root).as_posix(): p.read_bytes()
        for p in env.root.rglob("*") if p.is_file() and "ledger" not in p.name
    }
    again = only(env.read(report))
    assert again.outcome == "waiting" and again.question_id == first.question_id
    assert again.question_file == first.question_file
    after = {
        p.relative_to(env.root).as_posix(): p.read_bytes()
        for p in env.root.rglob("*") if p.is_file() and "ledger" not in p.name
    }
    assert after == snapshot
    changed = only(env.read(report, rules_text=RULES_TEXT + "\nMore."))
    assert changed.question_id != first.question_id and changed.outcome == "asked"
    assert len([n for n in env.question_files() if n.startswith("read-")]) == 2


def test_read_changes_only_questions_and_the_ledger(env):
    data = acme_pdf(env)
    report = env.prep((mail("a.msg", subject="Inv", attachments=(att("a.pdf", data),)), ["a.pdf"]))
    before = {
        p.relative_to(env.root).as_posix(): p.read_bytes()
        for p in env.root.rglob("*") if p.is_file() and "ledger" not in p.name
    }
    env.read(report)
    after = {
        p.relative_to(env.root).as_posix(): p.read_bytes()
        for p in env.root.rglob("*") if p.is_file() and "ledger" not in p.name
    }
    new = set(after) - set(before)
    assert len(new) == 1 and next(iter(new)).startswith("questions/read-")
    assert all(after[k] == v for k, v in before.items())


# --- the setting ------------------------------------------------------------


def test_settings_defaults_and_limits():
    assert RULES.read == ReadRules(email_body_chars=2000, max_examples=3, min_vendor_name_chars=5)
    with pytest.raises(ValueError):
        ReadRules(email_body_chars=0)
    with pytest.raises(ValueError):
        ReadRules(min_vendor_name_chars=0)
    with pytest.raises(ValueError):
        ReadRules(max_examples=-1)
    # An intake file without [read] keeps the defaults.
    assert ReadRules() == RULES.read


# --- the command ------------------------------------------------------------


def _kept_inbox(tmp_path, monkeypatch):
    cfg = write_config(tmp_path)
    inbox = tmp_path / "AP" / "Co" / "Auto" / "00 Inbox"
    inbox.mkdir(parents=True)
    data = pdf("one")
    build_msg(inbox / "one.msg", "Invoice 1", "<one@x.test>", [("a.pdf", data)])
    env = Env(tmp_path / "unused")
    env.texts[data] = ACME_TEXT
    monkeypatch.setattr("apagent.io.pdf.read_pdf", env.read_pdf)
    assert main(["--config", str(cfg), "collect", "--keep"]) == 0
    return cfg, tmp_path / "AP" / "Co" / "Auto" / "_agent"


def _answer_triage(state, label_for_subject="Invoice 1"):
    for q in sorted((state / "questions").iterdir()):
        body = json.loads(q.read_bytes())
        if body["task"] == "triage" and body["data"]["subject"] == label_for_subject:
            label = body["data"]["attachment_names"][0]
            (state / "answers").mkdir(exist_ok=True)
            (state / "answers" / f"{body['id']}.answer.json").write_text(
                json.dumps({"question_id": body["id"], "answer": invoice_answer(label)}),
                encoding="utf-8",
            )


def _read_questions(state):
    return [
        json.loads(q.read_bytes()) for q in sorted((state / "questions").iterdir())
        if q.name.startswith("read-")
    ]


def test_read_command_end_to_end_with_a_tracker(tmp_path, capsys, monkeypatch):
    cfg, state = _kept_inbox(tmp_path, monkeypatch)
    tracker_rows = [
        {"Date Received": datetime(2020, 1, 2), "Company": "1391", "Vendor ID": "100200",
         "Vendor Name": "Acme Widgets Ltd", "Invoice #": "OLD-1",
         "Invoice Date": datetime(2020, 1, 1), "Currency": "USD", "Amount": 55,
         "Description": "Widgets, a year ago"},
    ]
    make(tmp_path / "AP" / "Co" / "T.xlsx", FULL_HEADER, tracker_rows)

    assert main(["--config", str(cfg), "read"]) == 0
    out = capsys.readouterr().out
    assert "Distinct invoice documents: 0" in out  # triage not answered yet
    assert "1 still waiting for a triage answer" in out

    _answer_triage(state)
    assert main(["--config", str(cfg), "read"]) == 0
    out = capsys.readouterr().out
    assert "Distinct invoice documents: 1" in out
    assert "waiting for an answer: 1 (1 questions written now)" in out
    assert "_agent/questions, answers go in _agent/answers" in out
    assert "Vendor recognised in the PDF's text: 1 of 1" in out
    (question,) = _read_questions(state)
    # The made-up .msg has no sent date, so there is nothing "before" it to show.
    assert question["data"]["emails"][0]["sent"] is None
    assert question["data"]["vendor_examples"] == []

    (state / "answers" / f"{question['id']}.answer.json").write_text(
        json.dumps({"question_id": question["id"], "answer": read_answer()}), encoding="utf-8"
    )
    assert main(["--config", str(cfg), "read", "--list"]) == 0
    out = capsys.readouterr().out
    assert "answered: 1" in out and "waiting for an answer: 0" in out
    assert "invoice     Acme Widgets Ltd  INV-77  2026-01-02  120.00 USD  confidence high" in out
    assert len(_read_questions(state)) == 1


def test_read_command_without_a_tracker_still_works(tmp_path, capsys, monkeypatch):
    cfg, state = _kept_inbox(tmp_path, monkeypatch)
    assert not (tmp_path / "AP" / "Co" / "T.xlsx").exists()
    assert main(["--config", str(cfg), "read"]) == 0  # writes the triage question
    capsys.readouterr()
    _answer_triage(state)
    assert main(["--config", str(cfg), "read"]) == 0
    out = capsys.readouterr().out
    assert "tracker could not be read" in out
    assert "waiting for an answer: 1 (1 questions written now)" in out
    (question,) = _read_questions(state)
    assert question["data"]["vendor_examples"] == []


def test_read_command_with_nothing_kept(tmp_path, capsys):
    cfg = write_config(tmp_path)
    (tmp_path / "AP" / "Co" / "Auto").mkdir(parents=True)
    assert main(["--config", str(cfg), "read"]) == 0
    assert "Distinct invoice documents: 0" in capsys.readouterr().out
