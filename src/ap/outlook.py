"""Reminders in classic Outlook (docs/REMINDERS.md): open a finished message, and see later
whether a person sent it.

AP never sends an email: a person looks at the message and presses the button. Nothing here can
do it by accident either, because every Outlook object is wrapped in ``_Guarded``, which knows
only the few names this module uses. Looking through Sent Items uses a stricter wrapper that
cannot change anything.

The new Outlook has no such door for other programs. Only classic Outlook works.
"""

from __future__ import annotations

import logging
import os
import re
import time
import traceback
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from ap.errors import APError
from ap.model import Message

log = logging.getLogger(__name__)

TAG = "APReminder"  # a hidden field on the message, to know it again in Sent Items
PATIENCE = 5.0  # seconds to keep asking while Outlook is busy
MAX_ITEMS = 1000  # per mailbox
SLACK = timedelta(minutes=1)

# Outlook's own numbers
MAIL_ITEM, TEXT_FIELD, DISCARD, TO = 0, 1, 1, 1
SENT_ITEMS, INBOX, MAIL_CLASS = 5, 6, 43
SMTP_ADDRESS = "http://schemas.microsoft.com/mapi/proptag/0x39FE001E"

NOT_WINDOWS = "Opening an email works on Windows, with classic Outlook."
MISSING = "Classic Outlook is not installed on this PC, or not for this user."
ONLY_NEW = (
    "This PC has only the new Outlook, and AP cannot open an email in it. AP needs classic Outlook."
)
CLOSED = "Outlook is not open. Open classic Outlook, then try again."
NO_START = "Outlook did not start. Open it yourself, then try again."
BUSY = "Outlook is busy, or one of its dialogs is open. Close the dialog, then try again."
GONE = "Outlook was closed in the meantime. Open it, then try again."
LEFT_OPEN = " An unfinished email may still be open in Outlook: close it without sending it."

BUSY_CODES = {0x80010001, 0x8001010A}  # turned the call away: it did not happen, ask again
MISSING_CODES = {0x800401F3, 0x80040154}
NO_START_CODES = {0x80080005}
GONE_CODES = {0x80010108, 0x800706BA, 0x800706BE}


class Busy(Exception):
    """Outlook kept turning a call away."""


class Found(dict[str, datetime]):
    """Tag -> when it was sent, and how sure that is."""

    def __init__(self) -> None:
        super().__init__()
        # found by address and subject, not by AP's own mark: probably, not surely, that email
        self.by_address: set[str] = set()
        self.complete = True  # False: it stopped early, so "not found" does not say "not sent"
        self.problems: list[str] = []  # what could not be looked at, in words


# -- Outlook's objects, wrapped --------------------------------------------------------------------


def _codes(exc: BaseException) -> set[int]:
    codes = [getattr(exc, "hresult", None)]
    info = getattr(exc, "excepinfo", None)
    if isinstance(info, tuple) and len(info) >= 6:
        codes.append(info[5])
    return {c & 0xFFFFFFFF for c in codes if isinstance(c, int)}


def _said(exc: BaseException) -> str:
    """Outlook's own words for an error, if it gave any."""
    info = getattr(exc, "excepinfo", None)
    text = info[2] if isinstance(info, tuple) and len(info) > 2 else ""
    return " ".join(str(text or "").split())[:200]


def _ask(fn: Callable[[], Any], *, naming: bool = False) -> Any:
    """Do one thing with Outlook; while it is busy, try that one thing again. ``naming``: pywin32
    says "no such attribute" when Outlook turned away the question about a name."""
    end = time.monotonic() + PATIENCE
    while True:
        try:
            return fn()
        except Exception as exc:
            if not (_codes(exc) & BUSY_CODES or (naming and isinstance(exc, AttributeError))):
                raise
            if time.monotonic() >= end:
                raise Busy from exc
        time.sleep(0.2)


class _Guarded:
    """One of Outlook's objects, for looking only."""

    READS = frozenset(
        {
            "Address", "Class", "Count", "Explorers", "Items", "PropertyAccessor", "Recipients",
            "SentOn", "Subject", "Type", "UserProperties", "Value",
        }
    )  # fmt: skip
    CALLS = frozenset(
        {
            "CreateRecipient", "Find", "GetDefaultFolder", "GetFirst", "GetNamespace", "GetNext",
            "GetProperty", "GetSharedDefaultFolder", "Item", "Resolve", "Sort",
        }
    )  # fmt: skip
    SETS: frozenset[str] = frozenset()

    def __init__(self, obj: Any) -> None:
        object.__setattr__(self, "_obj", obj)

    def _wrap(self, value: Any) -> Any:
        plain = (type(None), bool, int, float, str, tuple, datetime)
        return value if isinstance(value, plain) else type(self)(value)

    def __setattr__(self, name: str, value: Any) -> None:
        if name not in self.SETS:
            raise PermissionError(f"AP never changes {name} in Outlook")
        _ask(lambda: setattr(self._obj, name, value), naming=True)

    def __getattr__(self, name: str) -> Any:
        if name not in self.READS and name not in self.CALLS:
            raise PermissionError(f"AP never uses {name} in Outlook")
        got = _ask(lambda: getattr(self._obj, name), naming=True)
        if name not in self.CALLS:
            return self._wrap(got)

        def call(*args: Any) -> Any:
            plain = [a._obj if isinstance(a, _Guarded) else a for a in args]
            return self._wrap(_ask(lambda: got(*plain)))

        return call


class _Writing(_Guarded):
    """The same, for writing one new message."""

    READS = _Guarded.READS | {"Attachments"}
    CALLS = _Guarded.CALLS | {"Add", "Close", "CreateItem", "Display"}
    SETS = frozenset({"SentOnBehalfOfName", "To", "CC", "Subject", "HTMLBody", "Value"})


# -- the door --------------------------------------------------------------------------------------


@contextmanager
def com() -> Iterator[None]:
    """COM for this thread, for as long as it is needed."""
    try:
        import pythoncom
    except ImportError:
        raise APError("not_available", NOT_WINDOWS) from None
    pythoncom.CoInitialize()
    try:
        yield
    finally:
        import gc

        gc.collect()  # let go of Outlook's objects before COM closes on this thread
        pythoncom.CoUninitialize()


def _outlook(*, start: bool) -> Any:
    """The running Outlook, or a new one when ``start``."""
    import pythoncom
    import pywintypes
    from win32com.client import dynamic

    program = pywintypes.IID("Outlook.Application")  # fails when it is not installed
    try:
        running = _ask(lambda: pythoncom.GetActiveObject(program))
        return dynamic.Dispatch(running.QueryInterface(pythoncom.IID_IDispatch))
    except Busy:
        raise
    except Exception:
        if not start:
            raise APError("outlook_closed", CLOSED) from None
    return _ask(lambda: dynamic.Dispatch("Outlook.Application"))


def _only_new_outlook() -> bool:
    place = os.environ.get("LOCALAPPDATA", "")
    return bool(place) and os.path.lexists(Path(place, "Microsoft", "WindowsApps", "olk.exe"))


def _explain(exc: Exception) -> tuple[str, str]:
    """An error as a code and a plain sentence."""
    if isinstance(exc, APError):
        return exc.code, exc.message
    codes, said = _codes(exc), _said(exc)
    if isinstance(exc, Busy) or codes & BUSY_CODES or re.search(r"dialog(ue)? box", said, re.I):
        return "outlook_busy", BUSY
    if codes & MISSING_CODES:
        return "outlook_missing", ONLY_NEW if _only_new_outlook() else MISSING
    if codes & NO_START_CODES:
        return "outlook_closed", NO_START
    if codes & GONE_CODES:
        return "outlook_closed", GONE
    more = f" Outlook says: “{said}”" if said else ""
    return "outlook_error", "Outlook did not do what AP asked. Try again." + more


def _in_outlook(work: Callable[[], Any]) -> Any:
    """Run ``work`` with COM on. Its error comes out as plain text: an error keeps every variable
    of the calls it went through, Outlook's objects too, and those must be gone before COM closes.
    """
    result = problem = None
    with com():
        try:
            result = work()
        except Exception as exc:
            if not isinstance(exc, APError):
                log.warning("Outlook answered with an error\n%s", traceback.format_exc())
            problem = _explain(exc)
    if problem:
        raise APError(*problem)
    return result


# -- open a message --------------------------------------------------------------------------------


def open_message(message: Message, files: list[Path], tag: str) -> None:
    """Show the finished message in Outlook, with the PDFs attached. A person sends it, or not."""
    if not message.to.strip():
        raise APError("invalid_input", f"There is no email address for {message.name}.")
    if not tag.strip():
        raise APError("invalid_input", "The email has no mark to find it again.")
    paths = list(dict.fromkeys(Path(f).absolute() for f in files))
    for path in paths:
        if not path.is_file():
            raise APError(
                "file_missing",
                f"“{path.name}” was not found, so the email was not opened. Refresh, then try "
                "again.",
            )
    _in_outlook(lambda: _open(message, paths, tag))


def _open(message: Message, paths: Sequence[Path], tag: str) -> None:
    app = _Writing(_outlook(start=True))
    if not app.Explorers.Count:
        # without its main window, Outlook closes with the message, maybe before it has gone out
        app.GetNamespace("MAPI").GetDefaultFolder(INBOX).Display()
    mail = app.CreateItem(MAIL_ITEM)
    try:
        if message.sender.strip():
            mail.SentOnBehalfOfName = message.sender.strip()
        # Shown first, then written: what AP writes replaces the signature Outlook puts in
        mail.Display(False)
        mail.To = message.to
        if message.cc.strip():
            mail.CC = message.cc
        mail.Subject = message.subject
        mail.HTMLBody = _page(message.html)
        for path in paths:
            _attach(mail, path)
        mail.UserProperties.Add(TAG, TEXT_FIELD, False).Value = tag
    except Exception as exc:
        if not isinstance(exc, APError):
            log.warning("the email was not finished\n%s", traceback.format_exc())
        code, text = _explain(exc)
        try:
            mail.Close(DISCARD)
        except Exception:
            log.warning("the unfinished email could not be closed", exc_info=True)
            text += LEFT_OPEN
        raise APError(code, text) from None


def _page(html: str) -> str:
    if re.search(r"<html[\s>]", html, re.I):
        return html
    return f'<html><head><meta charset="utf-8"></head><body>{html}</body></html>'


def _attach(mail: Any, path: Path) -> None:
    try:
        mail.Attachments.Add(str(path))
    except Exception as exc:
        code, _ = _explain(exc)
        if code != "outlook_error":
            raise
        log.warning("an attachment was refused\n%s", traceback.format_exc())
        size = path.stat().st_size / 1_000_000 if path.is_file() else 0
        if re.search(r"\bsize\b|too (large|big)", _said(exc), re.I):
            why = f"“{path.name}” ({size:.1f} MB) makes the email too big for Outlook."
        else:
            why = (
                f"Outlook did not accept “{path.name}” ({size:.1f} MB). It may be too big, or in "
                "use."
            )
        raise APError("attachment", why + " The email was not opened.") from None


# -- was it sent? ----------------------------------------------------------------------------------


def find_sent(
    tags: dict[str, datetime],
    *,
    mailboxes: Sequence[str] = (),
    hints: dict[str, tuple[str, str]] | None = None,
    seconds: float = 8.0,
) -> Found:
    """When each message was sent, for those seen in Sent Items. ``tags`` says when each was
    opened. ``mailboxes`` are shared ones to look in too. ``hints`` give each tag's To and
    Subject, for a message that lost its mark on the way: see ``Found.by_address``.

    Only looks, and only in an Outlook that is already open."""
    if not tags:
        return Found()
    opened = {tag: at.astimezone() for tag, at in tags.items()}
    return _in_outlook(lambda: _Search(opened, hints or {}, seconds).run(mailboxes))


def _local(value: datetime) -> datetime:
    """Outlook gives this PC's time, but pywin32 labels it UTC."""
    return value.replace(tzinfo=None).astimezone()


def _plain(text: Any) -> str:
    return " ".join(str(text or "").split()).casefold()


def _addresses(text: str) -> set[str]:
    return {_plain(a) for a in text.split(";") if a.strip()}


def _sent_to(item: Any) -> set[str]:
    """The addresses in To. The field itself shows names."""
    out = set()
    people = item.Recipients
    for i in range(1, int(people.Count) + 1):
        person = people.Item(i)
        if person.Type != TO:
            continue
        try:
            address = person.PropertyAccessor.GetProperty(SMTP_ADDRESS)
        except Busy:
            raise
        except Exception:
            address = person.Address
        out.add(_plain(address))
    return out


class _Search:
    def __init__(self, opened: dict, hints: dict, seconds: float) -> None:
        self.opened = opened
        self.oldest = min(opened.values()) - SLACK
        self.hints = {
            t: (_addresses(to), _plain(subject))
            for t, (to, subject) in hints.items()
            if t in opened and _addresses(to)
        }
        self.end = time.monotonic() + seconds
        self.found = Found()
        # emails with a subject we look for, with AP's mark and without: when, subject, To
        self.marked: list[tuple[datetime, str, set[str]]] = []
        self.alike: list[tuple[datetime, str, set[str]]] = []

    def run(self, mailboxes: Sequence[str]) -> Found:
        space = _Guarded(_outlook(start=False)).GetNamespace("MAPI")
        try:
            self.scan_all(space, mailboxes)
        except Busy:
            if not self.found and not self.alike:
                raise
            self.found.complete = False
            self.found.problems.append(BUSY)
        self.match_hints()
        return self.found

    def scan_all(self, space: Any, mailboxes: Sequence[str]) -> None:
        self.scan(space.GetDefaultFolder(SENT_ITEMS))
        for mailbox in dict.fromkeys(m.strip() for m in mailboxes if m.strip()):
            if self.done():
                break
            try:
                who = space.CreateRecipient(mailbox)
                if not who.Resolve():
                    raise APError("outlook_error", "Outlook does not know this mailbox.")
                self.scan(space.GetSharedDefaultFolder(who, SENT_ITEMS))
            except Busy:
                raise
            except Exception as exc:
                log.warning("a shared mailbox could not be read\n%s", traceback.format_exc())
                self.found.complete = False
                self.found.problems.append(
                    f"The Sent Items of {mailbox} could not be read. {_explain(exc)[1]}"
                )

    def done(self) -> bool:
        return len(self.found) == len(self.opened)

    def scan(self, folder: Any) -> None:
        """Newest first, until everything is found or the emails are older than what we opened.
        (Outlook's own date filter reads dates by the PC's region, so it is not used.)"""
        items = folder.Items
        items.Sort("[SentOn]", True)
        item = items.GetFirst()
        for _ in range(MAX_ITEMS):
            if item is None or self.done():
                return
            if time.monotonic() >= self.end:
                break
            try:
                if self.too_old(item):
                    return
            except Busy:
                raise
            except Exception:  # an encrypted or damaged email
                log.debug("skipped an email", exc_info=True)
            item = items.GetNext()
        else:
            if item is None:
                return
        self.found.complete = False

    def too_old(self, item: Any) -> bool:
        """Look at one email. True: this one and all after it are too old."""
        if int(item.Class) != MAIL_CLASS:
            return False
        when = item.SentOn
        if when.year > 4000:  # Outlook's "no date"
            return False
        sent = _local(when)
        if sent < self.oldest:
            return True
        mark = item.UserProperties.Find(TAG)
        if self.hints:
            subject = _plain(item.Subject)
            if any(subject == s for _, s in self.hints.values()):
                emails = self.alike if mark is None else self.marked
                emails.append((sent, subject, _sent_to(item)))
        if mark is not None:
            tag = str(mark.Value)
            at = self.opened.get(tag)
            if at and tag not in self.found and sent >= at - SLACK:
                self.found[tag] = sent
        return False

    def match_hints(self) -> None:
        """One email counts for one tag: the one opened last before it was sent. The copy of an
        email in a second mailbox is the same email."""
        used = list(self.marked)
        for sent, subject, to in sorted(self.alike, key=lambda a: a[0], reverse=True):
            if any((subject, to) == (s, t) and abs(sent - at) <= SLACK for at, s, t in used):
                continue
            fits = [
                tag
                for tag, (address, text) in self.hints.items()
                if tag not in self.found
                and text == subject
                and address <= to
                and sent >= self.opened[tag] - SLACK
            ]
            if fits:
                tag = max(fits, key=lambda t: self.opened[t])
                self.found[tag] = sent
                self.found.by_address.add(tag)
                used.append((sent, subject, to))
