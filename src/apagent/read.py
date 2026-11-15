"""Read: ask Claude for the fields of each invoice document (plan §4.1 #3-#4).

For every distinct invoice document that triage found (a PDF known by its
sha256) one question goes through the question/answer file protocol, and the
validated answers are read back. One question per DOCUMENT, not per email.

The question's data is built only from the stored record of the document's
EARLIEST carrier email, the stored PDF facts and (for the examples) the
tracker rows received before that email: a reminder that arrives later with
the same PDF must not change the question, or the document would be read
twice. If the document is missing, locked or does not match its name, no
question is written in this run (a question with partial facts would be a
different question later).

The vendor is recognised by code, not by Claude: the program looks for the
spellings of every known vendor name in the PDF's text. Exactly one supplier
ID matching means that vendor; otherwise it is not recognised and no examples
are shown (no guess). Claude only gets the vendor's earlier tracker rows as
context for the wording; a value must come from the document itself.

Nothing here deletes, overwrites or moves a file. Question files are written
through ``QuestionDesk`` (ledger, never overwriting).
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from apagent.answers import ReadAnswer
from apagent.collect import PdfFacts
from apagent.io.files import FileBusyError, FileStore
from apagent.io.tracker import TrackerRow
from apagent.keep import EmailRecord, document_path
from apagent.ledger import ActionBlockedError, ActionNotVerifiedError
from apagent.questions import Attachment, Question, QuestionDesk
from apagent.rules import IntakeRules
from apagent.triage import (
    Carrier,
    TriageReport,
    _question_file,
    distinct_documents,
)
from apagent.vendors import Vendor, _supplier_key, vendor_master

ReadOutcome = Literal["asked", "waiting", "answered", "rejected", "unavailable", "flagged"]


class ReadItem(BaseModel):
    """What became of one invoice document."""

    model_config = ConfigDict(extra="forbid", frozen=True, arbitrary_types_allowed=True)

    sha256: str
    outcome: ReadOutcome
    carriers: tuple[Carrier, ...] = ()  # the emails that brought it, earliest first
    supplier_id: str | None = None  # the vendor recognised in the PDF's text, if one
    question_id: str | None = None
    question_file: str | None = None
    answer: ReadAnswer | None = None
    problems: tuple[str, ...] = ()
    retry_file: str | None = None
    reason: str = ""  # for "unavailable" and "flagged"


class ReadReport(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    items: tuple[ReadItem, ...]  # one per distinct document, earliest first

    def with_outcome(self, outcome: ReadOutcome) -> list[ReadItem]:
        return [i for i in self.items if i.outcome == outcome]

    @property
    def needs_answer(self) -> list[ReadItem]:
        return [i for i in self.items if i.outcome in ("asked", "waiting")]

    @property
    def vendor_recognised(self) -> int:
        return sum(1 for i in self.items if i.supplier_id is not None)


# --- recognising the vendor -------------------------------------------------


def normalise(text: str) -> str:
    """Case folded, punctuation as spaces, runs of white space as one space."""
    return " ".join(re.sub(r"[\W_]+", " ", text.casefold()).split())


def name_index(vendors: dict[str, Vendor], min_chars: int) -> dict[str, frozenset[str]]:
    """Each usable normalised vendor name -> the supplier IDs that spell it so."""
    index: dict[str, set[str]] = {}
    for supplier_id, vendor in vendors.items():
        for name in vendor.names:
            key = normalise(name)
            if len(key) >= min_chars:
                index.setdefault(key, set()).add(supplier_id)
    return {k: frozenset(v) for k, v in index.items()}


def _recognise(page_texts: Sequence[str], index: dict[str, frozenset[str]]) -> str | None:
    padded = f" {normalise(' '.join(page_texts))} "
    found: set[str] = set()
    for name, ids in index.items():
        if f" {name} " in padded:
            found |= ids
    return next(iter(found)) if len(found) == 1 else None


def recognise_vendor(
    page_texts: Sequence[str], vendors: dict[str, Vendor], min_vendor_name_chars: int = 5
) -> str | None:
    """The one supplier ID whose name is written in the text; None for none or several."""
    return _recognise(page_texts, name_index(vendors, min_vendor_name_chars))


def _sent_date(sent: str | None) -> date | None:
    if not sent:
        return None
    try:
        return datetime.fromisoformat(sent).date()
    except ValueError:
        return None


def vendor_examples(
    supplier_id: str | None,
    rows: Sequence[TrackerRow],
    sent: str | None,
    max_examples: int,
) -> list[dict[str, Any]]:
    """The vendor's rows received strictly before the email was sent, newest first."""
    before = _sent_date(sent)
    if supplier_id is None or before is None or max_examples <= 0:
        return []
    found = [
        r
        for r in rows
        if r.vendor_id
        and _supplier_key(r.vendor_id) == supplier_id
        and r.description
        and r.date_received is not None
        and r.date_received < before
    ]
    found.sort(key=lambda r: (r.date_received, r.row), reverse=True)
    return [_example(r) for r in found[:max_examples]]


def _example(row: TrackerRow) -> dict[str, Any]:
    return {
        "company": row.company,
        "vendor_name": row.vendor_name,
        "invoice_number": row.invoice_number,
        "invoice_date": row.invoice_date.isoformat() if row.invoice_date else None,
        "currency": row.currency,
        "amount": None if row.amount is None else f"{row.amount.quantize(Decimal('0.01')):.2f}",
        "description": row.description,
    }


# --- the question -----------------------------------------------------------


class _NotAvailable(Exception):
    pass


class _Flagged(Exception):
    pass


def _attachment(record: EmailRecord, label: str) -> dict[str, Any]:
    for att in record.email["attachments"]:
        if att["label"] == label:
            return att
    raise KeyError(label)


def _flag_reason(records: dict[str, EmailRecord], carriers: Sequence[Carrier]) -> str | None:
    """Why this document is not asked about: a goods-receipt form, or a PDF that cannot be read."""
    for c in carriers:
        att = _attachment(records[c.record_id], c.label)
        if att["goods_receipt_form"]:
            return "it is the SAP goods-receipt form, not an invoice"
        state = (att["pdf"] or {}).get("state")
        if state != "ok":
            return f"the PDF is {state or 'unreadable'}: a person must open it"
    return None


def _load_pages(
    store: FileStore, read_pdf: Callable[[bytes], PdfFacts], sha: str
) -> tuple[str, ...]:
    path = document_path(sha)
    if not store.exists(path):
        raise _NotAvailable(f"document not available: {path} is missing")
    try:
        data = store.read_bytes(path)
    except FileBusyError:
        raise _NotAvailable(f"document not available: {path} is locked") from None
    if hashlib.sha256(data).hexdigest() != sha:
        raise _NotAvailable(f"document not available: {path} does not match its name")
    return read_pdf(data).page_texts


def build_question(
    sha: str,
    carriers: Sequence[Carrier],
    records: dict[str, EmailRecord],
    email_type: str,
    page_texts: Sequence[str],
    rules: IntakeRules,
    rules_text: str,
    index: dict[str, frozenset[str]],
    tracker_rows: Sequence[TrackerRow],
) -> tuple[Question, str | None]:
    """The read question for a document and the recognised supplier ID (or None)."""
    first = carriers[0]
    record = records[first.record_id]
    email = record.email
    att = _attachment(record, first.label)
    stored = att["pdf"] or {}
    names: list[str] = []
    for a in email["attachments"]:
        if a["sha256"] == sha:
            name = a["name"] or a["label"]
            if name not in names:
                names.append(name)

    supplier_id = _recognise(page_texts, index)
    examples = vendor_examples(supplier_id, tracker_rows, email.get("sent"),
                               rules.read.max_examples)
    data = {
        "document": {
            "sha256": sha,
            "pages": stored.get("pages", 0),
            "pages_without_text": stored.get("pages_without_text", 0),
            "names": names,
        },
        "emails": [
            {
                "record_id": first.record_id,
                "email_type": email_type,
                "sender": {
                    "name": email["sender_name"],
                    "domain": email["sender_domain"],
                    "internal": email["internal"],
                },
                "sent": email["sent"],
                "subject": email["subject"],
                "body": email["body"][: rules.read.email_body_chars],
            }
        ],
        "vendor_examples": examples,
    }
    question = Question(
        task="read",
        rules=rules_text,
        data=data,
        attachments=(Attachment(path=document_path(sha), sha256=sha),),
    )
    return question, supplier_id


# --- the run ----------------------------------------------------------------


def _read_one(
    sha: str,
    carriers: tuple[Carrier, ...],
    records: dict[str, EmailRecord],
    email_types: dict[str, str],
    store: FileStore,
    desk: QuestionDesk,
    read_pdf: Callable[[bytes], PdfFacts],
    rules: IntakeRules,
    rules_text: str,
    index: dict[str, frozenset[str]],
    tracker_rows: Sequence[TrackerRow],
) -> ReadItem:
    base: dict[str, Any] = {"sha256": sha, "carriers": carriers}
    try:
        flag = _flag_reason(records, carriers)
        if flag is not None:
            return ReadItem(**base, outcome="flagged", reason=flag)
        pages = _load_pages(store, read_pdf, sha)
        question, supplier_id = build_question(
            sha, carriers, records, email_types[carriers[0].record_id], pages, rules,
            rules_text, index, tracker_rows,
        )
    except _NotAvailable as exc:
        return ReadItem(**base, outcome="unavailable", reason=str(exc))
    except (KeyError, TypeError, AttributeError) as exc:
        return ReadItem(**base, outcome="unavailable",
                        reason=f"unreadable record: missing or odd field ({exc!r})"[:160])

    base["supplier_id"] = supplier_id
    result = desk.collect(question)
    if result.status == "ok":
        assert isinstance(result.answer, ReadAnswer)
        return ReadItem(**base, outcome="answered", question_id=question.id,
                        question_file=_question_file(store, question), answer=result.answer)
    if result.status == "rejected":
        return ReadItem(**base, outcome="rejected", question_id=question.id,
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
        return ReadItem(**base, outcome="unavailable", question_id=question.id, reason=reason)
    return ReadItem(**base, outcome="waiting" if existed else "asked", question_id=question.id,
                    question_file=_question_file(store, question))


def run_read(
    store: FileStore,
    desk: QuestionDesk,
    read_pdf: Callable[[bytes], PdfFacts],
    rules: IntakeRules,
    rules_text: str,
    triage_report: TriageReport,
    tracker_rows: Sequence[TrackerRow] = (),
) -> ReadReport:
    """One outcome per distinct invoice document. Writes only question files (via ``desk``)."""
    records = {r.record_id: r for r in triage_report.records}
    email_types = {
        i.record_id: i.answer.email_type.value
        for i in triage_report.items
        if i.outcome == "answered" and i.answer is not None
    }
    index = name_index(vendor_master(tracker_rows), rules.read.min_vendor_name_chars)
    items = [
        _read_one(d.sha256, d.carriers, records, email_types, store, desk, read_pdf, rules,
                  rules_text, index, tracker_rows)
        for d in distinct_documents(triage_report, triage_report.records)
    ]
    return ReadReport(items=tuple(items))


@dataclass(frozen=True)
class AnswerLine:
    """One line of ``apagent read --list`` for an answered document."""

    sha256: str
    document_type: str
    vendor_name: str
    invoice_number: str
    invoice_date: str
    total: str
    currency: str
    lowest_confidence: str


_ORDER = {"low": 0, "medium": 1, "high": 2}


def answer_line(item: ReadItem) -> AnswerLine:
    a = item.answer
    assert a is not None
    fields = (a.vendor_name, a.invoice_number, a.invoice_date, a.currency, a.total)
    lowest = min((f.confidence.value for f in fields), key=lambda c: _ORDER[c])

    def show(value: object) -> str:
        if value is None:
            return "(not shown)"
        return str(getattr(value, "value", value))

    return AnswerLine(
        sha256=item.sha256,
        document_type=a.document_type,
        vendor_name=show(a.vendor_name.value),
        invoice_number=show(a.invoice_number.value),
        invoice_date=show(a.invoice_date.value),
        total=show(a.total.value),
        currency=show(a.currency.value),
        lowest_confidence=lowest,
    )
