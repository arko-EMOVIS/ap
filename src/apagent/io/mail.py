"""Mail access (plan §4.1 #1): the interface production will swap for Graph.

``MailSource`` hands out ``RawMail`` objects. ``MsgFolderSource`` is the
Local Phase version over a folder of ``.msg`` files.

Safety (CLAUDE.md hard rules 1 and 2): read-only. Files are opened in
``"rb"`` only, the ``.msg`` is parsed from bytes in memory, attachments are
never saved to disk and no temporary file is made.

Attributes of an extract-msg message that this module relies on: ``subject``,
``sender``, ``to``, ``cc``, ``date``, ``body``, ``messageId``, ``classType``,
``attachments`` and ``close()``; of an attachment: ``longFilename``,
``shortFilename``, ``data``, ``hidden``, ``type``.
"""

from __future__ import annotations

import hashlib
import re
import time
from collections.abc import Callable
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict

from apagent.io.files import FileBusyError


class MailUnreadableError(Exception):
    """The item is there but cannot be parsed."""


class RawAttachment(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str  # long file name; "" when the item has none
    data: bytes
    hidden: bool  # Outlook's "hidden" flag: an inline image, not a real attachment


class RawMail(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    # Local: the .msg file name. Production: the Graph id. For an embedded
    # mail: "<parent source_id>#<n>" (n from 1).
    source_id: str
    file_sha256: str | None  # None for an embedded mail
    message_id: str | None
    message_class: str
    sender_name: str
    sender_address: str  # "" if none
    to: tuple[str, ...]  # addresses
    cc: tuple[str, ...]
    sent: datetime | None  # timezone-aware
    subject: str
    body: str  # plain text
    attachments: tuple[RawAttachment, ...]  # files only, in the email's order
    embedded: tuple[RawMail, ...]  # emails attached to this email, in order


class MailSource(Protocol):
    def list_ids(self) -> list[str]: ...

    def read(self, source_id: str) -> RawMail:
        """Raises FileBusyError or MailUnreadableError."""


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)


# The file marker of an Outlook item (an OLE compound file).
OLE_MARKER = bytes.fromhex("D0CF11E0A1B11AE1")
# No such file is smaller than this (and the parser's file library reads
# anything smaller as a file name, not as content).
SMALLEST_ITEM = 1536
# Stands in for an attached email that could not be opened, so it is seen.
UNOPENED_EMAIL = "(attached email, not opened)"

_IN_BRACKETS = re.compile(r"<\s*([^<>\s]+@[^<>\s]+)\s*>")
_BARE = re.compile(r"[^<>\s,;\"']+@[^<>\s,;\"']+")
_ANY_ADDRESS = re.compile(rf"{_IN_BRACKETS.pattern}|({_BARE.pattern})")


def _addresses(value: Any) -> tuple[str, ...]:
    """Addresses from "Name <a@b>; Name <c@d>" (or a list of such strings).

    Display names are not trusted to be quoted ("Doe, John <j@x>"), so the
    text is not split on commas: every address in angle brackets, and every
    bare address outside them, is taken in the order written.
    """
    if value is None:
        return ()
    parts = [value] if isinstance(value, str) else [_text(v) for v in value]
    out: list[str] = []
    for part in parts:
        for match in _ANY_ADDRESS.finditer(part):
            address = (match.group(1) or match.group(2)).strip()
            if address not in out:
                out.append(address)
    return tuple(out)


def _sender(value: Any) -> tuple[str, str]:
    """(name, address) of "Name <address>"; the address is "" when there is none."""
    text = _text(value).strip()
    found = _IN_BRACKETS.findall(text)
    if found:
        name = text[: text.rfind("<")].strip().strip('"').strip()
        return name, found[-1].strip()
    if _BARE.fullmatch(text):
        return "", text
    return text, ""


def _sent(value: Any) -> datetime | None:
    if isinstance(value, str):
        try:
            value = parsedate_to_datetime(value)
        except (TypeError, ValueError):
            return None
    if not isinstance(value, datetime):
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _is_embedded_mail(att: Any) -> bool:
    kind = getattr(att, "type", None)
    return getattr(kind, "name", str(kind)) == "MSG"


def mail_from_extract_msg(
    msg: Any,
    source_id: str,
    file_sha256: str | None,
    depth: int,
    max_depth: int,
) -> RawMail:
    """Turn an extract-msg message (or anything shaped like one) into a RawMail."""
    sender_name, sender_address = _sender(getattr(msg, "sender", None))
    attachments: list[RawAttachment] = []
    embedded: list[RawMail] = []
    for att in getattr(msg, "attachments", None) or ():
        if _is_embedded_mail(att):
            if depth >= max_depth:
                # Too deep: not opened, but kept as an empty attachment so that
                # it is seen and flagged, never silently dropped.
                attachments.append(RawAttachment(name=UNOPENED_EMAIL, data=b"", hidden=False))
                continue
            try:
                inner = att.data
                if inner is None or isinstance(inner, (bytes, bytearray, str)):
                    raise TypeError("the attached email has no readable content")
                embedded.append(
                    mail_from_extract_msg(
                        inner, f"{source_id}#{len(embedded) + 1}", None, depth + 1, max_depth
                    )
                )
            except Exception:
                attachments.append(RawAttachment(name=UNOPENED_EMAIL, data=b"", hidden=False))
            continue
        name = _text(getattr(att, "longFilename", None)) or _text(
            getattr(att, "shortFilename", None)
        )
        try:
            data = att.data
            data = bytes(data) if isinstance(data, (bytes, bytearray)) else b""
        except Exception:
            data = b""
        attachments.append(
            RawAttachment(name=name, data=data, hidden=bool(getattr(att, "hidden", False)))
        )
    message_id = _text(getattr(msg, "messageId", None)).strip().strip("<>").strip()
    return RawMail(
        source_id=source_id,
        file_sha256=file_sha256,
        message_id=message_id or None,
        message_class=_text(getattr(msg, "classType", None)),
        sender_name=sender_name,
        sender_address=sender_address,
        to=_addresses(getattr(msg, "to", None)),
        cc=_addresses(getattr(msg, "cc", None)),
        sent=_sent(getattr(msg, "date", None)),
        subject=_text(getattr(msg, "subject", None)),
        body=_text(getattr(msg, "body", None)),
        attachments=tuple(attachments),
        embedded=tuple(embedded),
    )


class MsgFolderSource:
    def __init__(
        self,
        folder: Path,
        *,
        max_embedded_depth: int = 2,
        retries: int = 3,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.folder = Path(folder)
        self._max_depth = max_embedded_depth
        self._retries = max(retries, 1)
        self._sleep = sleep

    def list_ids(self) -> list[str]:
        if not self.folder.is_dir():
            return []
        return sorted(
            p.name
            for p in self.folder.iterdir()
            if p.suffix.lower() == ".msg" and not p.name.startswith("~$") and p.is_file()
        )

    def other_entries(self) -> list[str]:
        """Names in the folder that are not emails: other files, and subfolders
        (with a trailing "/"). Listed by name only; nothing is opened."""
        if not self.folder.is_dir():
            return []
        out = []
        for p in self.folder.iterdir():
            if p.is_dir():
                out.append(p.name + "/")
            elif p.suffix.lower() != ".msg" or p.name.startswith("~$"):
                out.append(p.name)  # not an email (a "~$" lock file is not one)
        return sorted(out)

    def _read_bytes(self, full: Path) -> bytes:
        """Retry while the file is locked (OneDrive sync, a virus scanner)."""
        for attempt in range(self._retries):
            try:
                with full.open("rb") as fh:
                    return fh.read()
            except PermissionError:
                if attempt + 1 < self._retries:
                    self._sleep(0.5 * (attempt + 1))
            except OSError as exc:
                raise FileBusyError(f"{full}: {exc}") from exc
        raise FileBusyError(str(full))

    def read(self, source_id: str) -> RawMail:
        # A real name may hold ".." ("Invoice... attached.msg"); without a
        # separator it cannot leave the folder, so only "." and ".." are refused.
        if (
            not source_id
            or source_id in (".", "..")
            or any(bad in source_id for bad in ("/", "\\", ":"))
        ):
            raise ValueError(f"not a plain file name: {source_id!r}")
        full = self.folder / source_id
        data = self._read_bytes(full)
        if not data:
            raise FileBusyError(f"{full}: empty file (a cloud placeholder not yet downloaded?)")
        # Anything that is not an Outlook item stops here. (The parser's own
        # file library takes a short piece of text for a file NAME and would
        # open that file: it must never be handed such bytes.)
        if not data.startswith(OLE_MARKER) or len(data) < SMALLEST_ITEM:
            raise MailUnreadableError("not an Outlook item (.msg) file")
        import extract_msg

        msg = None
        try:
            msg = extract_msg.openMsg(data)
            return mail_from_extract_msg(
                msg, source_id, hashlib.sha256(data).hexdigest(), 0, self._max_depth
            )
        except Exception as exc:
            raise MailUnreadableError(f"{type(exc).__name__}: {exc}") from exc
        finally:
            if msg is not None:
                try:
                    msg.close()
                except Exception:
                    pass
