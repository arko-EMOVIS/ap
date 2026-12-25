"""One Outlook email saved as a ``.msg`` file: subject, sender, date and its PDFs. Only read.

A ``.msg`` is a compound file (read with ``olefile``) that holds one stream for each property, by
its number in Microsoft's MS-OXPROPS. An email attached to the email is opened too, two levels
deep. Everything in it is data from outside: nothing is followed, opened or carried out, and a
broken file ends in ``MsgError`` with the reason in words, whatever is wrong with it.
"""

from __future__ import annotations

import codecs
import io
import logging
import re
import struct
import unicodedata
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from email.utils import parseaddr, parsedate_to_datetime
from pathlib import PurePath

import olefile

log = logging.getLogger(__name__)

MSG_MAX = 150 * 1024 * 1024  # Exchange itself takes no more
PDF_MAX = 80 * 1024 * 1024  # as in ap.tax_review
DEPTH = 2  # an email in an email in the email
MOST = 200  # attachments, all together
TEXT_MAX = 500  # characters of a subject or a name
PICTURES = (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tif", ".tiff", ".heic")
MARKER = olefile.MAGIC
SMALLEST = olefile.MINIMAL_OLEFILE_SIZE

_SUBJECT, _BODY, _HTML, _RTF = 0x0037, 0x1000, 0x1013, 0x1009
_HEADERS, _CLASS = 0x007D, 0x001A
_FROM, _FROM_TYPE, _FROM_ADDRESS, _FROM_SMTP = 0x0C1A, 0x0C1E, 0x0C1F, 0x5D01
_DELIVERED, _SENT = 0x0E06, 0x0039
_CODEPAGE, _ANSI = 0x3FFD, 0x3FDE
_DATA, _SHORT, _LONG, _METHOD, _SHOWN = 0x3701, 0x3704, 0x3707, 0x3705, 0x3001
_MIME, _HIDDEN, _IN_TEXT = 0x370E, 0x7FFE, 0x3712
_INSIDE = "__substg1.0_3701000d"  # an attachment that is an email itself
_LINK = re.compile(rb"h\x00?t\x00?t\x00?p\x00?s?\x00?:\x00?/", re.I)


class MsgError(Exception):
    """The email cannot be read. The message is a plain sentence for the person."""


@dataclass(frozen=True)
class Pdf:
    name: str
    data: bytes
    hidden: bool = False  # Outlook does not list it among the attachments
    sender: str = ""  # of the email it came with, which can be one inside the saved one
    address: str = ""
    problem: str = ""  # why it cannot be used, in words


@dataclass
class Email:
    subject: str = ""
    sender: str = ""
    address: str = ""
    date: datetime | None = None  # when it was received; when sent, if that is not kept
    pdfs: list[Pdf] = field(default_factory=list)
    others: list[str] = field(default_factory=list)  # names of what else a person sees in it
    pictures: int = 0  # shown in the text, as logos are
    link: bool = False  # its text has a link. AP never opens one
    protected: bool = False  # encrypted or signed: what it holds cannot be read
    problems: list[str] = field(default_factory=list)


def clean(text: str, most: int = TEXT_MAX) -> str:
    """Text from outside on one line, without what cannot be seen."""
    text = "".join(c if unicodedata.category(c)[0] not in "CZ" else
                   "" if unicodedata.category(c) == "Cf" else " " for c in text)  # fmt: skip
    return " ".join(text.split())[:most].strip()


def _time(value: bytes) -> datetime | None:
    """A Windows time: tenths of microseconds since 1601."""
    ticks = struct.unpack("<Q", value)[0]
    try:
        when = datetime(1601, 1, 1, tzinfo=UTC) + timedelta(microseconds=ticks // 10)
    except OverflowError:
        return None
    return when if 1980 <= when.year < 2200 else None


class _File:
    """The streams of a compound file. No size it states is believed before it is checked."""

    def __init__(self, data: bytes) -> None:
        self.size = len(data)
        self.ole = olefile.OleFileIO(io.BytesIO(data))
        mini = self.ole.num_mini_fat_sectors * self.ole.sector_size
        if self.ole.root.size > self.size or mini > self.size:
            raise ValueError("a size is larger than the file")
        self.names: dict[tuple[str, ...], list[str]] = {}
        self.under: dict[tuple[str, ...], list[tuple[str, ...]]] = {}
        for path in self.ole.listdir(streams=True, storages=True):
            low = tuple(p.lower() for p in path)
            self.names[low] = path
            self.under.setdefault(low[:-1], []).append(low)
        self.taken = 0

    def get(self, path: tuple[str, ...], most: int | None = None) -> bytes | None:
        """None: not there. An error: it is not whole."""
        name = self.names.get(path)
        if name is None or self.ole.get_type(name) != olefile.STGTY_STREAM:
            return None
        size = self.ole.get_size(name)
        if most is not None and size > most:
            return b""
        self.taken += size
        # many streams can point at the same place in a file made to fill the memory
        if size > self.size or self.taken > 2 * self.size + 1_000_000:
            raise ValueError("a size is larger than the file")
        data = self.ole.openstream(name).read()
        if len(data) != size:
            raise ValueError("a stream is not whole")
        return data


class _Part:
    """An email or an attachment in the file: a folder with one stream for each property."""

    def __init__(self, file: _File, path: tuple[str, ...], head: int, ansi: str = "cp1252"):
        self.file, self.path, self.ansi = file, path, ansi
        self.fixed: dict[int, bytes] = {}
        raw = file.get((*path, "__properties_version1.0")) or b""
        for at in range(head, len(raw) - 15, 16):
            tag, _, value = struct.unpack_from("<II8s", raw, at)
            self.fixed[tag >> 16] = value

    def number(self, prop: int) -> int:
        return struct.unpack("<I", self.fixed.get(prop, bytes(8))[:4])[0]

    def time(self, prop: int) -> datetime | None:
        return _time(self.fixed[prop]) if prop in self.fixed else None

    def raw(self, prop: int, kind: int = 0x0102, most: int | None = None) -> bytes | None:
        return self.file.get((*self.path, f"__substg1.0_{prop:04x}{kind:04x}"), most)

    def text(self, prop: int, most: int = 2_000_000) -> str:
        if (wide := self.raw(prop, 0x001F, most)) is not None:
            return wide.decode("utf-16-le", "replace").rstrip("\0")
        return (self.raw(prop, 0x001E, most) or b"").decode(self.ansi, "replace").rstrip("\0")


def _codepage(part: _Part) -> str:
    for prop in (_CODEPAGE, _ANSI):
        n = part.number(prop)
        name = {65001: "utf-8", 28591: "latin-1"}.get(n, f"cp{n}")
        try:
            codecs.lookup(name)
        except LookupError:
            continue
        return name
    return "cp1252"


def _who(part: _Part) -> tuple[str, str]:
    """The sender's name and address. Inside Exchange the address can be one of its own names."""
    header = re.search(r"^from:[ \t]*(.+(?:\r?\n[ \t].+)*)", part.text(_HEADERS), re.I | re.M)
    name, address = parseaddr(" ".join(header[1].split()) if header else "")
    typed = part.text(_FROM_ADDRESS) if part.text(_FROM_TYPE).upper() != "EX" else ""
    for found in (part.text(_FROM_SMTP), typed, address):
        if re.fullmatch(r"[^\s@<>]+@[^\s@<>]+", found.strip()):
            address = found
            break
    else:
        address = ""
    return clean(part.text(_FROM) or name), clean(address)


def _when(part: _Part) -> datetime | None:
    if when := part.time(_DELIVERED) or part.time(_SENT):
        return when
    header = re.search(r"^date:[ \t]*(.+)$", part.text(_HEADERS), re.I | re.M)
    try:
        when = parsedate_to_datetime(header[1].strip()) if header else None
    except (TypeError, ValueError):
        return None
    return when.replace(tzinfo=UTC) if when and when.tzinfo is None else when


def _is_pdf(name: str, mime: str, data: bytes) -> bool:
    return (
        b"%PDF" in data[:1024] or name.lower().endswith(".pdf") or mime.lower() == "application/pdf"
    )


class _Reader:
    def __init__(self, file: _File) -> None:
        self.file, self.out, self.count = file, Email(), 0

    def email(self, path: tuple[str, ...], depth: int, file: _File | None = None) -> Email:
        """Reads one email. Of one inside another only the attachments are kept."""
        file = file or self.file
        part = _Part(file, path, 24 if path else 32)
        part.ansi = _codepage(part)
        sender, address = _who(part)
        if depth == 0:
            self.out.subject = clean(part.text(_SUBJECT))
            self.out.sender, self.out.address = sender, address
            self.out.date = _when(part)
        if "smime" in part.text(_CLASS).lower():
            self.out.protected = True
        bodies = (part.raw(_BODY, 0x001F), part.raw(_BODY, 0x001E), part.raw(_HTML))
        self.out.link = self.out.link or any(_LINK.search(b or b"") for b in bodies)
        for at in sorted(file.under.get(path, [])):
            if not at[-1].startswith("__attach_version1.0_#"):
                continue
            self.count += 1
            if self.count > MOST:
                self.out.problems.append(f"Only the first {MOST} attachments were read.")
                break
            try:
                self.attachment(file, at, depth, part.ansi, sender, address)
            except (Exception, RecursionError):  # the others are still read
                log.info("an attachment could not be read", exc_info=True)
                self.out.problems.append("An attachment is damaged and could not be read.")
        return self.out

    def attachment(self, file, at, depth, ansi, sender, address) -> None:
        part = _Part(file, at, 8, ansi)
        shown = clean(part.text(_LONG) or part.text(_SHORT) or part.text(_SHOWN))
        name = clean(PurePath(shown.replace("\\", "/")).name)  # never a path
        if (*at, _INSIDE) in file.names:
            if file.ole.get_type(file.names[(*at, _INSIDE)]) == olefile.STGTY_STORAGE:
                if part.number(_METHOD) == 6:  # a picture or a table of another program
                    self.out.others.append(name or "An object")
                else:
                    self.inside((*at, _INSIDE), depth, file)
                return
        mime, hidden = part.text(_MIME), bool(part.number(_HIDDEN) & 1)
        size = file.ole.get_size(file.names[data]) if (
            data := (*at, f"__substg1.0_{_DATA:04x}0102")
        ) in file.names else 0  # fmt: skip
        if size > PDF_MAX:
            if _is_pdf(name, mime, b""):
                self.pdf(Pdf(name, b"", hidden, sender, address, "The PDF is too large to read."))
            else:
                self.out.others.append(name or "A large file")
            return
        try:
            content = part.raw(_DATA) or b""
        except ValueError:
            if not _is_pdf(name, mime, b""):
                raise
            self.pdf(Pdf(name, b"", hidden, sender, address, "The PDF is damaged."))
            return
        if _is_pdf(name, mime, content):
            why = "" if content else "The PDF is empty: it may be only a link to a file."
            self.pdf(Pdf(name, content, hidden, sender, address, why))
        elif name.lower().endswith(".msg") and content.startswith(MARKER):
            self.inside((), depth, _File(content))
        elif (hidden or part.text(_IN_TEXT)) and (
            mime.lower().startswith("image/") or name.lower().endswith(PICTURES)
        ):
            self.out.pictures += 1
        else:
            self.out.others.append(name or "A file without a name")

    def inside(self, path, depth, file) -> None:
        if depth >= DEPTH:
            self.out.problems.append("An email inside other emails was not opened: it is too deep.")
        else:
            self.email(path, depth + 1, file)

    def pdf(self, pdf: Pdf) -> None:
        self.out.pdfs.append(replace(pdf, name=pdf.name or "Attachment.pdf"))


def read(data: bytes) -> Email:
    if len(data) > MSG_MAX:
        raise MsgError("The email is too large to read.")
    if len(data) < SMALLEST or not data.startswith(MARKER):
        raise MsgError("The file is not an Outlook email, or it is damaged.")
    try:
        file = _File(data)
        if ("__properties_version1.0",) not in file.names:
            raise MsgError("The file is not an Outlook email, or it is damaged.")
        return _Reader(file).email((), 0)
    except MsgError:
        raise
    except (Exception, RecursionError) as exc:  # olefile and struct say it in many ways
        log.info("an email could not be read", exc_info=True)
        raise MsgError("The email is damaged and could not be read.") from exc
