"""Keep what was collected in the program's state folder (M3 piece 2a).

``keep_all`` reads the inbox through a ``MailSource`` (read-only) and writes,
through a ``FileStore`` and the ``Ledger`` only:

    documents/<sha256>.pdf   each distinct PDF once, created and never overwritten
    emails/<record_id>.json  what was collected for one email, without file contents

An email's record is written last, after all its documents are in place: the
record is the sign that the email is completely kept. A rerun therefore adds
only what is new, and anything unexpected on disk is left alone and reported
("blocked"), never overwritten.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from apagent.collect import CollectedEmail, PdfFacts, Unread, iter_collected
from apagent.io.files import FileBusyError, FileStore
from apagent.io.mail import MailSource
from apagent.ledger import (
    ABSENT,
    PRESENT,
    UNCLEAR,
    ActionBlockedError,
    ActionNotVerifiedError,
    Ledger,
    LedgerConflictError,
    LedgerCorruptError,
    LedgerUnavailableError,
    State,
)
from apagent.rules import IntakeRules

DOCUMENTS = "documents"
EMAILS = "emails"


class EmailRecord(BaseModel):
    """The file ``emails/<record_id>.json``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    version: Literal[1] = 1
    record_id: str
    # CollectedEmail as pydantic dumps it (no file contents, no page texts).
    email: dict[str, Any]
    documents: tuple[str, ...]  # sha256 of every PDF kept as a document, sorted

    def file_bytes(self) -> bytes:
        text = json.dumps(
            self.model_dump(mode="json"), sort_keys=True, indent=2, ensure_ascii=False
        )
        return (text + "\n").encode("utf-8")


KeptStatus = Literal["kept", "known", "blocked", "busy"]


class Kept(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    record_id: str
    key: str
    source_id: str
    status: KeptStatus
    documents_new: int = 0
    documents_known: int = 0
    detail: str = ""
    # What collect noted about the email (an attached email that could not be
    # opened, an empty attachment): kept, but a person may want to look.
    notes: tuple[str, ...] = ()


class KeepReport(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    kept: tuple[Kept, ...]
    unread: tuple[Unread, ...]
    # Emails already known whose record id was also seen under another file
    # name earlier in this run: the same email saved twice.
    repeats: int = 0
    # Set when the ledger could not be used and the run stopped early: the
    # emails after that point were not looked at.
    stopped: str = ""

    def _count(self, status: KeptStatus) -> int:
        return sum(1 for k in self.kept if k.status == status)

    @property
    def emails_found(self) -> int:
        return len(self.kept) + len(self.unread)

    @property
    def emails_kept(self) -> int:
        return self._count("kept")

    @property
    def emails_known(self) -> int:
        return self._count("known")

    @property
    def emails_blocked(self) -> int:
        return self._count("blocked")

    @property
    def emails_busy(self) -> int:
        return self._count("busy")

    @property
    def emails_unread(self) -> int:
        return len(self.unread)

    @property
    def documents_written(self) -> int:
        return sum(k.documents_new for k in self.kept)

    @property
    def documents_already_there(self) -> int:
        return sum(k.documents_known for k in self.kept)


def document_path(sha256: str) -> str:
    return f"{DOCUMENTS}/{sha256}.pdf"


def record_id_of(email: CollectedEmail) -> str:
    digest = hashlib.sha256("\n".join(sorted(a.sha256 for a in email.attachments)).encode("utf-8"))
    return f"{email.key}-{digest.hexdigest()[:8]}"


def record_path(record_id: str) -> str:
    return f"{EMAILS}/{record_id}.json"


def make_record(email: CollectedEmail) -> EmailRecord:
    documents = sorted({a.sha256 for a in email.attachments if a.kind == "pdf" and a.size > 0})
    return EmailRecord(
        record_id=record_id_of(email),
        email=email.model_dump(mode="json"),
        documents=tuple(documents),
    )


def _document_state(store: FileStore, path: str, sha256: str) -> State:
    if not store.exists(path):
        return ABSENT
    try:
        data = store.read_bytes(path)
    except FileBusyError:
        return UNCLEAR
    return PRESENT if hashlib.sha256(data).hexdigest() == sha256 else UNCLEAR


def _record_state(store: FileStore, path: str, record_id: str) -> State:
    if not store.exists(path):
        return ABSENT
    try:
        data = store.read_bytes(path)
        record = EmailRecord.model_validate_json(data)
    except (FileBusyError, ValidationError, ValueError):
        return UNCLEAR
    return PRESENT if record.record_id == record_id else UNCLEAR


def _locked(store: FileStore, path: str) -> bool:
    if not store.exists(path):
        return False
    try:
        store.read_bytes(path)
    except FileBusyError:
        return True
    return False


_GONE = (
    "the ledger says {path} was kept, but it is not there or not right. If it has not "
    "synced yet, the next run will find it; if it was removed or damaged, a person has "
    "to put it back"
)


def keep_email(email: CollectedEmail, store: FileStore, ledger: Ledger) -> Kept:
    record = make_record(email)
    record_id = record.record_id
    base = {"record_id": record_id, "key": email.key, "source_id": email.source_id}

    data_by_sha = {a.sha256: a.data for a in email.attachments if a.kind == "pdf" and a.size > 0}
    new = known = 0
    blocked: list[str] = []
    busy: list[str] = []

    for sha in record.documents:
        path = document_path(sha)
        data = data_by_sha[sha]

        def write_document(path: str = path, data: bytes = data) -> dict[str, Any]:
            store.write_new(path, data)
            return {"path": path}

        try:
            outcome = ledger.run(
                f"doc-{sha}",
                "keep_document",
                {"sha256": sha, "size": len(data)},
                write_document,
                lambda path=path, sha=sha: _document_state(store, path, sha),
            )
        except ActionBlockedError:
            blocked.append(f"{path} holds something else (not touched)")
        except ActionNotVerifiedError:
            blocked.append(f"{path} was written but did not check out afterwards")
        except FileExistsError:
            blocked.append(f"{path} appeared while it was being written (not touched)")
        except FileBusyError:
            busy.append(f"{path} is locked")
        except OSError as exc:
            blocked.append(f"{path} could not be written ({exc!r})")
        else:
            # The ledger skips a finished action without looking. The folder is
            # synced, so the ledger can be there without the file: look anyway.
            if outcome.status == "skipped" and _document_state(store, path, sha) != PRESENT:
                if _locked(store, path):
                    busy.append(f"{path} is locked")
                else:
                    blocked.append(_GONE.format(path=path))
            elif outcome.status == "done":
                new += 1
            else:
                known += 1

    def result(status: KeptStatus, detail: str = "") -> Kept:
        return Kept(
            **base,
            status=status,
            documents_new=new,
            documents_known=known,
            detail=detail,
            notes=email.notes,
        )

    if blocked:
        return result("blocked", "; ".join(blocked + busy))
    if busy:
        return result("busy", "; ".join(busy))

    path = record_path(record_id)
    contents = record.file_bytes()

    def write_record() -> dict[str, Any]:
        store.write_new(path, contents)
        return {"path": path}

    try:
        outcome = ledger.run(
            f"email-{record_id}",
            "keep_email",
            # Only what the id is made of: the same id must always give the same
            # params, or the ledger refuses the action.
            {"record_id": record_id, "key": email.key},
            write_record,
            lambda: _record_state(store, path, record_id),
        )
    except ActionBlockedError:
        return result("blocked", f"{path} holds something else (not touched)")
    except ActionNotVerifiedError:
        return result("blocked", f"{path} was written but did not check out afterwards")
    except FileExistsError:
        return result("blocked", f"{path} appeared while it was being written (not touched)")
    except FileBusyError:
        return result("busy", f"{path} is locked")
    except OSError as exc:
        return result("blocked", f"{path} could not be written ({exc!r})")
    if outcome.status == "skipped" and _record_state(store, path, record_id) != PRESENT:
        if _locked(store, path):
            return result("busy", f"{path} is locked")
        return result("blocked", _GONE.format(path=path))
    return result("kept" if outcome.status == "done" else "known")


def keep_all(
    source: MailSource,
    rules: IntakeRules,
    read_pdf: Callable[[bytes], PdfFacts],
    store: FileStore,
    ledger: Ledger,
    progress: Callable[[Kept | Unread], None] | None = None,
) -> KeepReport:
    kept: list[Kept] = []
    unread: list[Unread] = []
    seen: dict[str, str] = {}  # record_id -> source_id of the first email with it
    repeats = 0
    reported: Kept | Unread
    stopped = ""
    for item in iter_collected(source, rules, read_pdf):
        if isinstance(item, Unread):
            unread.append(item)
            reported = item
        else:
            try:
                outcome = keep_email(item, store, ledger)
            except (LedgerUnavailableError, LedgerCorruptError, LedgerConflictError) as exc:
                # Without the ledger nothing more may be done. Say what was
                # done so far instead of losing it.
                stopped = f"{type(exc).__name__}: {exc} (at {item.source_id})"
                break
            except Exception as exc:  # one odd email must not stop the others
                outcome = Kept(
                    record_id="",
                    key=item.key,
                    source_id=item.source_id,
                    status="blocked",
                    detail=f"unexpected error, this email is not recorded as kept: {exc!r}",
                )
            first = seen.setdefault(outcome.record_id or outcome.source_id, outcome.source_id)
            if outcome.status == "known" and first != outcome.source_id:
                repeats += 1
            kept.append(outcome)
            reported = outcome
        if progress is not None:
            progress(reported)
    return KeepReport(kept=tuple(kept), unread=tuple(unread), repeats=repeats, stopped=stopped)
