"""Triage: what kind of email is this, and which attachments are invoices (plan §4.1 #2).

For every kept email record (``emails/<record_id>.json``, see ``keep``) the
program either settles the email by code (not mail at all) or asks Claude
through the question/answer file protocol and reads back the answer.

The question's data is built only from the record and the stored PDFs, so the
same email always gives byte-identical data, hence the same question id: a
rerun asks nothing twice. If a stored document is missing, locked or does not
match its name, no question is written for that email in this run: a question
with partial facts would be a different question later.

Nothing here deletes, overwrites or moves a file. Question files are written
through ``QuestionDesk`` (ledger, never overwriting).
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from apagent.answers import CTX_ATTACHMENT_NAMES, TriageAnswer
from apagent.collect import PdfFacts
from apagent.io.files import FileBusyError, FileStore
from apagent.keep import EMAILS, EmailRecord, document_path
from apagent.ledger import ActionBlockedError, ActionNotVerifiedError, Ledger
from apagent.questions import (
    MAX_COPIES,
    Attachment,
    Question,
    QuestionDesk,
    question_path,
)
from apagent.rules import IntakeRules

Outcome = Literal["not_mail", "asked", "waiting", "answered", "rejected", "unavailable"]


class TriageItem(BaseModel):
    """What became of one email record."""

    model_config = ConfigDict(extra="forbid", frozen=True, arbitrary_types_allowed=True)

    record_id: str
    outcome: Outcome
    sent: str | None = None
    subject: str = ""
    question_id: str | None = None
    question_file: str | None = None
    answer: TriageAnswer | None = None
    problems: tuple[str, ...] = ()
    retry_file: str | None = None
    reason: str = ""  # for "unavailable"


class TriageReport(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    items: tuple[TriageItem, ...]
    records: tuple[EmailRecord, ...]  # the records that could be read, in item order

    def with_outcome(self, outcome: Outcome) -> list[TriageItem]:
        return [i for i in self.items if i.outcome == outcome]

    @property
    def needs_answer(self) -> list[TriageItem]:
        return [i for i in self.items if i.outcome in ("asked", "waiting")]


@dataclass(frozen=True)
class Flag:
    """An invoice attachment that cannot go to the read step: a person must look."""

    record_id: str
    label: str
    reason: str


@dataclass(frozen=True)
class Carrier:
    record_id: str
    label: str
    sent: str | None


@dataclass(frozen=True)
class DistinctDocument:
    sha256: str
    carriers: tuple[Carrier, ...]  # ordered by the email's sent date, earliest first


# --- the records ------------------------------------------------------------


def load_records(store: FileStore) -> tuple[list[EmailRecord], list[TriageItem]]:
    """Every readable record, and an "unavailable" item for each one that is not."""
    records: list[EmailRecord] = []
    bad: list[TriageItem] = []
    for name in store.list_names(EMAILS, "*.json"):
        stem = name.removesuffix(".json")
        try:
            record = EmailRecord.model_validate_json(store.read_bytes(f"{EMAILS}/{name}"))
        except FileBusyError:
            bad.append(_bad(stem, "unreadable record: the file is locked"))
            continue
        except (ValidationError, ValueError) as exc:
            bad.append(_bad(stem, f"unreadable record: {str(exc).splitlines()[0][:100]}"))
            continue
        if record.record_id != stem:
            bad.append(_bad(stem, f"unreadable record: it says it is {record.record_id}"))
            continue
        records.append(record)
    return records, bad


def _bad(record_id: str, reason: str) -> TriageItem:
    return TriageItem(record_id=record_id, outcome="unavailable", reason=reason)


# --- the question -----------------------------------------------------------


class _NotAvailable(Exception):
    pass


def _page_one(facts: PdfFacts, limit: int) -> str:
    if not facts.page_texts:
        return ""
    return " ".join(facts.page_texts[0].split())[:limit]


def _blank_first_page(facts: PdfFacts) -> bool:
    return facts.state == "ok" and (not facts.page_texts or not facts.page_texts[0].strip())


def build_question(
    record: EmailRecord,
    store: FileStore,
    read_pdf: Callable[[bytes], PdfFacts],
    rules: IntakeRules,
    rules_text: str,
    cache: dict[str, PdfFacts] | None = None,
) -> Question:
    """The triage question for a record. Raises ``_NotAvailable`` with the reason."""
    cache = {} if cache is None else cache
    limit = rules.triage.first_page_chars
    email = record.email

    def facts_of(sha: str) -> PdfFacts:
        if sha not in cache:
            path = document_path(sha)
            if not store.exists(path):
                raise _NotAvailable(f"document not available: {path} is missing")
            try:
                data = store.read_bytes(path)
            except FileBusyError:
                raise _NotAvailable(f"document not available: {path} is locked") from None
            if hashlib.sha256(data).hexdigest() != sha:
                raise _NotAvailable(f"document not available: {path} does not match its name")
            cache[sha] = read_pdf(data)
        return cache[sha]

    attachments: list[dict[str, Any]] = []
    top_text: str | None = None
    to_look_at: list[Attachment] = []
    for att in email["attachments"]:
        entry: dict[str, Any] = {
            "label": att["label"],
            "kind": att["kind"],
            "size": att["size"],
            "embedded_in": att["embedded_in"],
        }
        if att["kind"] == "pdf":
            stored = att["pdf"] or {}
            entry["goods_receipt_form"] = att["goods_receipt_form"]
            if att["size"] == 0:
                entry |= {"pdf_state": "empty", "pages": 0, "pages_without_text": 0,
                          "first_page_text": ""}
            else:
                facts = facts_of(att["sha256"])
                text = _page_one(facts, limit)
                entry |= {
                    "pdf_state": stored.get("state"),
                    "pages": stored.get("pages", 0),
                    "pages_without_text": stored.get("pages_without_text", 0),
                    "first_page_text": text,
                }
                if top_text is None:
                    top_text = text
                if _blank_first_page(facts):
                    to_look_at.append(
                        Attachment(path=document_path(att["sha256"]), sha256=att["sha256"])
                    )
        attachments.append(entry)

    seen: set[str] = set()
    distinct: list[Attachment] = []
    for a in to_look_at:
        if a.sha256 not in seen:
            seen.add(a.sha256)
            distinct.append(a)

    names = [a["label"] for a in attachments]
    data = {
        "record_id": record.record_id,
        "sender": {
            "name": email["sender_name"],
            "address": email["sender_address"],
            "domain": email["sender_domain"],
            "internal": email["internal"],
        },
        "to": list(email["to"]),
        "cc": list(email["cc"]),
        "sent": email["sent"],
        "subject": email["subject"],
        "body": email["body"],
        "body_cut": email["body_cut"],
        "embedded": [
            {
                "sender_domain": e["sender_domain"],
                "subject": e["subject"],
                "sent": e["sent"],
                "body": e["body"],
            }
            for e in email["embedded"]
        ],
        "attachments": attachments,
        CTX_ATTACHMENT_NAMES: names,
        "first_page_text": top_text or "",
    }
    return Question(
        task="triage",
        rules=rules_text,
        data=data,
        attachments=tuple(distinct[: rules.triage.max_attached_pdfs]),
    )


# --- the run ----------------------------------------------------------------


def _question_file(store: FileStore, question: Question) -> str | None:
    """The path of the question's file as it is on disk now, if any."""
    wanted = question.file_bytes()
    first: str | None = None
    for copy in range(1, MAX_COPIES + 1):
        path = question_path(question.id, copy)
        if not store.exists(path):
            continue
        first = first or path
        try:
            if store.read_bytes(path) == wanted:
                return path
        except FileBusyError:
            continue
    return first


def _triage_one(
    record: EmailRecord,
    store: FileStore,
    desk: QuestionDesk,
    read_pdf: Callable[[bytes], PdfFacts],
    rules: IntakeRules,
    rules_text: str,
    cache: dict[str, PdfFacts],
) -> TriageItem:
    email = record.email
    base = {"record_id": record.record_id, "sent": email.get("sent"),
            "subject": email.get("subject", "")}
    if email.get("status") == "not_mail":
        return TriageItem(**base, outcome="not_mail")
    try:
        question = build_question(record, store, read_pdf, rules, rules_text, cache)
    except _NotAvailable as exc:
        return TriageItem(**base, outcome="unavailable", reason=str(exc))
    except (KeyError, TypeError, AttributeError) as exc:
        return TriageItem(**base, outcome="unavailable",
                          reason=f"unreadable record: missing or odd field ({exc!r})"[:160])

    result = desk.collect(question)
    if result.status == "ok":
        assert isinstance(result.answer, TriageAnswer)
        return TriageItem(**base, outcome="answered", question_id=question.id,
                          question_file=_question_file(store, question), answer=result.answer)
    if result.status == "rejected":
        return TriageItem(**base, outcome="rejected", question_id=question.id,
                          question_file=_question_file(store, question),
                          problems=result.problems, retry_file=result.retry_file)
    existed = _question_file(store, question) is not None
    try:
        desk.ask(question)
    except (FileBusyError, ActionBlockedError, ActionNotVerifiedError, FileExistsError) as exc:
        reason = {
            FileBusyError: "the question file is locked",
            ActionBlockedError: "something else is at the question's file path (not touched)",
            ActionNotVerifiedError: "the question file was written but did not check out",
            FileExistsError: "the question file appeared while it was being written",
        }[type(exc)]
        return TriageItem(**base, outcome="unavailable", question_id=question.id, reason=reason)
    return TriageItem(**base, outcome="waiting" if existed else "asked", question_id=question.id,
                      question_file=_question_file(store, question))


def run_triage(
    store: FileStore,
    ledger: Ledger,
    desk: QuestionDesk,
    read_pdf: Callable[[bytes], PdfFacts],
    rules: IntakeRules,
    rules_text: str,
) -> TriageReport:
    """One outcome per kept email. Writes only question files (through ``desk``)."""
    del ledger  # the desk already goes through it; kept in the signature for the caller's wiring
    records, bad = load_records(store)
    cache: dict[str, PdfFacts] = {}
    items = [_triage_one(r, store, desk, read_pdf, rules, rules_text, cache) for r in records]
    return TriageReport(items=tuple(items + bad), records=tuple(records))


# --- what goes on to the read step ------------------------------------------


def _answered(report: TriageReport, records: Sequence[EmailRecord]):
    by_id = {r.record_id: r for r in records}
    for item in report.items:
        if item.outcome == "answered" and item.answer is not None and item.record_id in by_id:
            yield by_id[item.record_id], item.answer


def documents_to_read(
    report: TriageReport, records: Sequence[EmailRecord]
) -> list[tuple[str, str, str]]:
    """``(record_id, label, sha256)`` for each invoice attachment that is a PDF with a document."""
    out = []
    for record, answer in _answered(report, records):
        by_label = {a["label"]: a for a in record.email["attachments"]}
        for label in answer.invoice_attachments:
            att = by_label.get(label)
            if att is not None and att["kind"] == "pdf" and att["size"] > 0:
                out.append((record.record_id, label, att["sha256"]))
    return out


def invoice_flags(report: TriageReport, records: Sequence[EmailRecord]) -> list[Flag]:
    """Invoice attachments that are not a readable PDF document: a person must look."""
    out = []
    for record, answer in _answered(report, records):
        by_label = {a["label"]: a for a in record.email["attachments"]}
        for label in answer.invoice_attachments:
            att = by_label.get(label)
            if att is None:
                out.append(Flag(record.record_id, label, "not an attachment of the email"))
            elif att["kind"] != "pdf":
                out.append(Flag(record.record_id, label,
                                f"named as an invoice but it is a {att['kind']}, not a PDF"))
            elif att["size"] == 0:
                out.append(Flag(record.record_id, label, "named as an invoice but it is empty"))
    return out


def _when(sent: str | None) -> datetime:
    if not sent:
        return datetime.max.replace(tzinfo=UTC)
    try:
        value = datetime.fromisoformat(sent)
    except ValueError:
        return datetime.max.replace(tzinfo=UTC)
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def distinct_documents(
    report: TriageReport, records: Sequence[EmailRecord]
) -> list[DistinctDocument]:
    """Each document once, with the emails that carry it; earliest ``sent`` first."""
    sent_of = {r.record_id: r.email.get("sent") for r in records}
    groups: dict[str, list[Carrier]] = {}
    for record_id, label, sha in documents_to_read(report, records):
        groups.setdefault(sha, []).append(Carrier(record_id, label, sent_of.get(record_id)))
    docs = []
    for sha, carriers in groups.items():
        ordered = sorted(carriers, key=lambda c: (_when(c.sent), c.record_id, c.label))
        docs.append(DistinctDocument(sha, tuple(ordered)))
    return sorted(docs, key=lambda d: (_when(d.carriers[0].sent), d.sha256))
