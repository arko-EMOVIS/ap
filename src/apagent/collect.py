"""Read new emails from 00 Inbox and pull out the PDFs (plan §4.1 #1).

Plain data in, plain data out: this module does no file access. The mail
comes from a ``MailSource`` and a PDF is read by a function passed in.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from apagent.io.files import FileBusyError
from apagent.io.mail import (
    UNOPENED_EMAIL,
    MailSource,
    MailUnreadableError,
    RawAttachment,
    RawMail,
)
from apagent.rules import IntakeRules


class PdfFacts(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    state: Literal["ok", "encrypted", "damaged"]
    pages: int  # 0 unless ok
    pages_without_text: int  # pages whose text is empty after strip
    # The text of each page, kept in memory only.
    page_texts: tuple[str, ...] = Field(default=(), exclude=True, repr=False)


AttachmentKind = Literal["pdf", "image", "spreadsheet", "other"]


class CollectedAttachment(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    label: str  # unique within the email; what triage will call it
    name: str  # as sent ("" if none)
    sha256: str
    size: int
    kind: AttachmentKind
    # 0 = attached to the email itself, 1 = inside an email attached to it, 2 = one deeper
    embedded_in: int
    pdf: PdfFacts | None  # for kind "pdf" only
    goods_receipt_form: bool
    data: bytes = Field(exclude=True, repr=False)


class EmbeddedMail(BaseModel):
    """What an attached email says, for triage."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    sender_domain: str
    subject: str
    sent: datetime | None
    body: str  # cut to rules.collect.body_limit


class CollectedEmail(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    key: str
    source_id: str
    message_id: str | None
    sender_name: str
    sender_address: str
    sender_domain: str
    internal: bool
    to: tuple[str, ...]
    cc: tuple[str, ...]
    sent: datetime | None
    subject: str
    body: str
    body_cut: bool
    # Real attachments only: the email's own first, then each embedded mail's.
    attachments: tuple[CollectedAttachment, ...]
    inline_images: int  # hidden attachments dropped, over the email and its embedded mails
    embedded: tuple[EmbeddedMail, ...]  # flattened, in order
    status: Literal["new", "duplicate", "not_mail"]
    duplicate_of: str | None
    notes: tuple[str, ...]


class Unread(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    source_id: str
    reason: Literal["busy", "unreadable"]
    detail: str


class Collection(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    emails: tuple[CollectedEmail, ...]
    unread: tuple[Unread, ...]


_FAR_FUTURE = datetime(9999, 12, 31, tzinfo=UTC)
NO_NAME = "(no name)"


def _domain(address: str) -> str:
    return address.rsplit("@", 1)[1].strip().rstrip(".").lower() if "@" in address else ""


def _is_internal(domain: str, internal_domains: tuple[str, ...]) -> bool:
    return any(
        domain == d.lower() or domain.endswith("." + d.lower()) for d in internal_domains if d
    )


def _email_key(raw: RawMail) -> str:
    # With or without its angle brackets, in any letter case: the same id.
    message_id = (raw.message_id or "").strip().strip("<>").strip().lower()
    if message_id:
        basis = "mid:" + message_id
    elif raw.file_sha256:
        basis = "file:" + raw.file_sha256
    else:
        basis = "src:" + raw.source_id
    return "em-" + hashlib.sha256(basis.encode("utf-8")).hexdigest()[:16]


def _normal(text: str) -> str:
    return " ".join(text.lower().split())


def _kind(att: RawAttachment, rules: IntakeRules) -> AttachmentKind:
    if att.data[:1024].lstrip(b"\xef\xbb\xbf \t\r\n\x00").startswith(b"%PDF-"):
        return "pdf"
    name = att.name.strip().lower()
    for kind, extensions in rules.collect.kinds.items():
        if any(name.endswith(ext) for ext in extensions):
            return kind  # type: ignore[return-value]
    return "other"


def _is_form(facts: PdfFacts, rules: IntakeRules) -> bool:
    if facts.state != "ok":
        return False
    text = _normal(" ".join(facts.page_texts))
    return all(_normal(p) in text for p in rules.goods_receipt_form.phrases)


def collect_email(
    raw: RawMail, rules: IntakeRules, read_pdf: Callable[[bytes], PdfFacts]
) -> CollectedEmail:
    limit = rules.collect.body_limit
    attachments: list[CollectedAttachment] = []
    embedded: list[EmbeddedMail] = []
    notes: list[str] = []
    used: set[str] = set()
    inline = 0

    def label_for(name: str) -> str:
        # Stripped, because an answer's text is stripped before it is compared.
        base = name.strip() or NO_NAME
        label, n = base, 1
        while label.lower() in used:
            n += 1
            label = f"{base} ({n})"
        used.add(label.lower())
        return label

    def walk(mail: RawMail, depth: int) -> None:
        nonlocal inline
        for att in mail.attachments:
            kind = _kind(att, rules)
            # Outlook hides inline signature images. A hidden PDF or
            # spreadsheet is kept: an invoice must never vanish into that count.
            if att.hidden and kind in ("image", "other"):
                inline += 1
                continue
            label = label_for(att.name)
            if att.hidden:
                notes.append(f"attachment '{label}' was marked hidden by Outlook; kept")
            if att.name == UNOPENED_EMAIL:
                notes.append("an attached email could not be opened; its content is not listed")
            elif not att.data:
                notes.append(f"attachment '{label}' is empty")
            facts = read_pdf(att.data) if kind == "pdf" else None
            attachments.append(
                CollectedAttachment(
                    label=label,
                    name=att.name,
                    sha256=hashlib.sha256(att.data).hexdigest(),
                    size=len(att.data),
                    kind=kind,
                    embedded_in=depth,
                    pdf=facts,
                    goods_receipt_form=facts is not None and _is_form(facts, rules),
                    data=att.data,
                )
            )
        for child in mail.embedded:
            embedded.append(
                EmbeddedMail(
                    sender_domain=_domain(child.sender_address),
                    subject=child.subject,
                    sent=child.sent,
                    body=child.body[:limit],
                )
            )
            walk(child, depth + 1)

    walk(raw, 0)
    domain = _domain(raw.sender_address)
    skip = {c.lower() for c in rules.collect.skip_message_classes}
    return CollectedEmail(
        key=_email_key(raw),
        source_id=raw.source_id,
        message_id=raw.message_id,
        sender_name=raw.sender_name,
        sender_address=raw.sender_address,
        sender_domain=domain,
        internal=_is_internal(domain, rules.collect.internal_domains),
        to=raw.to,
        cc=raw.cc,
        sent=raw.sent,
        subject=raw.subject,
        body=raw.body[:limit],
        body_cut=len(raw.body) > limit,
        attachments=tuple(attachments),
        inline_images=inline,
        embedded=tuple(embedded),
        status="not_mail" if raw.message_class.strip(" \x00").lower() in skip else "new",
        duplicate_of=None,
        notes=tuple(notes),
    )


def _files(email: CollectedEmail) -> list[str]:
    return sorted(a.sha256 for a in email.attachments)


def iter_collected(
    source: MailSource, rules: IntakeRules, read_pdf: Callable[[bytes], PdfFacts]
) -> Iterator[CollectedEmail | Unread]:
    """One result per source id, in ``list_ids()`` order, one email at a time.

    No sorting and no duplicate marking, so a caller that keeps each email
    as it goes never holds all the PDFs in memory. (Only the page facts of
    each distinct PDF are cached, not its bytes.)
    """
    cache: dict[str, PdfFacts] = {}

    def read_once(data: bytes) -> PdfFacts:
        sha = hashlib.sha256(data).hexdigest()
        if sha not in cache:
            cache[sha] = read_pdf(data)
        return cache[sha]

    for source_id in source.list_ids():
        try:
            raw = source.read(source_id)
        except FileBusyError as exc:
            yield Unread(source_id=source_id, reason="busy", detail=str(exc))
            continue
        except MailUnreadableError as exc:
            yield Unread(source_id=source_id, reason="unreadable", detail=str(exc))
            continue
        try:
            email = collect_email(raw, rules, read_once)
        except Exception as exc:  # one odd email must not stop the others
            yield Unread(source_id=source_id, reason="unreadable", detail=repr(exc))
            continue
        yield email


def collect_all(
    source: MailSource, rules: IntakeRules, read_pdf: Callable[[bytes], PdfFacts]
) -> Collection:
    found: list[CollectedEmail] = []
    unread: list[Unread] = []
    for item in iter_collected(source, rules, read_pdf):
        if isinstance(item, Unread):
            unread.append(item)
        else:
            found.append(item)

    found.sort(key=lambda e: (e.sent or _FAR_FUTURE, e.source_id))
    # The same email saved twice has the same Message-ID AND the same files.
    # The same Message-ID with other attachments (a copy that lost or gained
    # a file) stays new, with a note, so that no PDF is lost.
    first_by_key: dict[str, CollectedEmail] = {}
    emails: list[CollectedEmail] = []
    for email in found:
        if email.status == "new":
            first = first_by_key.setdefault(email.key, email)
            if first is not email:
                if _files(first) == _files(email):
                    email = email.model_copy(
                        update={"status": "duplicate", "duplicate_of": first.source_id}
                    )
                else:
                    note = (
                        f"same Message-ID as '{first.source_id}' but other attachments; "
                        "kept as its own email"
                    )
                    email = email.model_copy(update={"notes": (*email.notes, note)})
        emails.append(email)
    return Collection(emails=tuple(emails), unread=tuple(unread))
