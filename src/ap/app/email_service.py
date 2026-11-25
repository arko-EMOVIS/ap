"""Emails in the Inbox (Arko, November 24, 2026): the Inbox folder also holds Outlook ``.msg``
files (``.eml`` too). A person opens each one on a screen that shows it like the email, looks at
each attachment, flags it Invoice, Statement or Other, and for an invoice fills in the intake
form. When every attachment is handled the email moves to ``Inbox/Done``.

Plain functions over a ``Config`` and a ``Store`` (like ``ap.app.inbox_service``, whose checks,
form and file-move code they reuse); they return JSON-safe dicts.

Email content is DATA, never instructions (CLAUDE.md hard rule 5):

- the ``.msg`` is only ever read (``ap.io.mail`` parses it from bytes in memory) and never
  changed; its one move, to ``Done``, is a renaming that cannot overwrite;
- the HTML body is cleaned in Python by an allow-list (no scripts, styles, frames, forms, remote
  images or links that can be followed) and shown by the page in a sandboxed frame with its own
  content-security policy, so even a miss here cannot run code or fetch anything;
- a spreadsheet attachment is shown as values only (never formulas run), first sheet, first
  200 rows; another file is only opened in the default app from a read-only temporary copy
  outside the AP folders, and never a program or script.

File safety (CLAUDE.md hard rule 2): *Add Invoice* writes the attachment's bytes as a NEW PDF
with an exclusive create (``open(..., "xb")``, so an existing file is never touched), inside the
root, with the ledger written before and after. *Undo* never deletes it: the PDF is moved to
``AP App/Undone`` with a rename that cannot overwrite, and the invoice is set Void. Statements
and Other are only a flag: no file is written. (Claude's reading, not confirmed.)
"""

from __future__ import annotations

import base64
import csv
import hashlib
import html
import io
import logging
import os
import re
import tempfile
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from email import policy
from email.parser import BytesParser
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from ap.app import inbox_service as svc
from ap.app.inbox_service import AREA, InboxError
from ap.config import Config, OutsideSandboxError
from ap.io.files import FileBusyError, LocalFileStore
from ap.io.mail import (
    OLE_MARKER,
    SMALLEST_ITEM,
    MailUnreadableError,
    MsgFolderSource,
    mail_from_extract_msg,
)
from ap.io.store import NotFoundError, Store
from ap.ledger import (
    ABSENT,
    PRESENT,
    UNCLEAR,
    Ledger,
    LedgerCorruptError,
    LedgerUnavailableError,
    State,
)
from ap.record import Status
from ap.rules import CompanyRules

log = logging.getLogger(__name__)

EMAIL_SUFFIXES = (".msg", ".eml")
DONE = "Done"
UNDONE = "Undone"
EMAIL_MAX_BYTES = 100 * 1024 * 1024
PREVIEW_MAX_BYTES = 25 * 1024 * 1024
PREVIEW_ROWS = 200
PREVIEW_COLS = 40
CELL_MAX = 300
FLAG_TYPES = ("invoice", "statement", "other")
FLAG_WORDS = {"invoice": "Invoice", "statement": "Statement", "other": "Other"}
SHEET_SUFFIXES = (".xlsx", ".xlsm", ".csv", ".xls")
IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
               ".gif": "image/gif", ".webp": "image/webp", ".bmp": "image/bmp"}
# The only kinds of file AP hands to Windows, from a temporary copy (an allow-list: the sender
# chooses the name). No macro-enabled formats, no scripts, no web pages, archives or emails.
# The old binary Office formats (.xls, .doc) are left out too: they can carry macros, and the
# Mark of the Web that makes Office block them is only best effort.
OPEN_SUFFIXES = {".pdf", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".txt", ".csv",
                 ".xlsx", ".docx"}
NAME_MAX_CHARS = 100
_BIDI = "\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069\u200e\u200f\u061c"
_NAME_STRIP = re.compile(r'[\x00-\x1f\x7f:<>"|?*\\/' + _BIDI + "]")
_REFUSED_TYPE = ("AP does not open that type of file; save it from Outlook if you need it.")
ZIP_TOTAL_MAX = 200 * 1024 * 1024
ZIP_ENTRY_MAX = 100 * 1024 * 1024
ZIP_RATIO_MAX = 200
_BUSY = ("{name} is locked or still syncing from OneDrive. Nothing was changed; try again in "
         "a moment.")


# -- reading an email ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Attachment:
    index: int
    name: str
    data: bytes

    @property
    def suffix(self) -> str:
        return Path(self.name).suffix.casefold()

    @property
    def is_pdf(self) -> bool:
        return b"%PDF-" in self.data[:1024]

    @property
    def kind(self) -> str:
        if self.is_pdf:
            return "pdf"
        if self.suffix in SHEET_SUFFIXES:
            return "sheet"
        if self.suffix in IMAGE_TYPES:
            return "image"
        return "other"


@dataclass
class ParsedEmail:
    name: str
    sha256: str
    subject: str
    sender_name: str
    sender_address: str
    to: tuple[str, ...]
    cc: tuple[str, ...]
    sent: datetime | None
    body_text: str
    body_html: str | None
    attachments: list[Attachment] = field(default_factory=list)


def _clean(text: str | None) -> str:
    return (text or "").replace("\x00", "").strip()


def _decode(raw: Any) -> str | None:
    if raw is None:
        return None
    if isinstance(raw, str):
        return raw.replace("\x00", "")
    try:
        return bytes(raw).decode("utf-8").replace("\x00", "")
    except UnicodeDecodeError:
        return bytes(raw).decode("cp1252", errors="replace").replace("\x00", "")


def _safe_attachment_name(name: str, index: int) -> str:
    base = re.split(r"[\\/]", _clean(name))[-1]
    base = re.sub(r"[\x00-\x1f" + _BIDI + "]", "", base)  # no hidden direction marks on screen
    return base or f"attachment {index + 1}"


def temp_name(name: str) -> str | None:
    """The file name a temporary copy gets, or None when AP will not open that type. Anything
    that could change what Windows does with the name is removed first (``:`` for alternate data
    streams, characters Windows ignores, direction marks, trailing dots and spaces), and the
    type is judged on the cleaned name."""
    cleaned = _NAME_STRIP.sub("", name).strip(" .")
    cleaned = re.sub(r"\s+", " ", cleaned)
    stem, dot, ext = cleaned.rpartition(".")
    if not dot or not stem.strip(" .") or f".{ext.casefold()}" not in OPEN_SUFFIXES:
        return None
    stem = stem.strip(" .")[: NAME_MAX_CHARS - len(ext) - 1].rstrip(" .")
    return f"{stem}.{ext.casefold()}" if stem else None


def _parse_msg(data: bytes, name: str) -> ParsedEmail:
    if not data.startswith(OLE_MARKER) or len(data) < SMALLEST_ITEM:
        raise MailUnreadableError("not an Outlook item (.msg) file")
    import extract_msg

    sha = hashlib.sha256(data).hexdigest()
    msg = None
    try:
        msg = extract_msg.openMsg(data)
        mail = mail_from_extract_msg(msg, name, sha, 0, 2)
        try:
            html_body = _decode(getattr(msg, "htmlBody", None))
        except Exception:
            html_body = None
    except MailUnreadableError:
        raise
    except Exception as exc:
        raise MailUnreadableError(f"{type(exc).__name__}: {exc}") from exc
    finally:
        if msg is not None:
            try:
                msg.close()
            except Exception:
                pass
    atts = [a for a in mail.attachments if not a.hidden]
    return ParsedEmail(
        name=name, sha256=sha, subject=_clean(mail.subject), sender_name=_clean(mail.sender_name),
        sender_address=_clean(mail.sender_address), to=mail.to, cc=mail.cc, sent=mail.sent,
        body_text=(mail.body or "").replace("\x00", ""),
        body_html=html_body if html_body and html_body.strip() else None,
        attachments=[Attachment(i, _safe_attachment_name(a.name, i), a.data)
                     for i, a in enumerate(atts)])


def _parse_eml(data: bytes, name: str) -> ParsedEmail:
    try:
        msg = BytesParser(policy=policy.default).parsebytes(data)
    except Exception as exc:
        raise MailUnreadableError(f"{type(exc).__name__}: {exc}") from exc
    if not (msg.get("From") or msg.get("Subject") or msg.get("To")):
        raise MailUnreadableError("not an email file")

    def addresses(header: str) -> tuple[str, ...]:
        out: list[str] = []
        for v in msg.get_all(header, []):
            for a in getattr(v, "addresses", ()):
                if a.addr_spec and a.addr_spec not in out:
                    out.append(a.addr_spec)
        return tuple(out)

    sender = msg.get("From")
    first = sender.addresses[0] if sender is not None and sender.addresses else None
    sent = None
    try:
        raw = msg.get("Date")
        sent = raw.datetime if raw is not None else None
        if sent is not None and sent.tzinfo is None:
            sent = sent.replace(tzinfo=UTC)
    except Exception:
        sent = None
    text = html_body = None
    try:
        t = msg.get_body(preferencelist=("plain",))
        text = t.get_content() if t is not None else None
        h = msg.get_body(preferencelist=("html",))
        html_body = h.get_content() if h is not None else None
    except Exception:
        pass
    atts: list[Attachment] = []
    for part in msg.iter_attachments():
        try:
            payload = part.get_content()
        except Exception:
            continue
        if isinstance(payload, str):
            payload = payload.encode("utf-8", errors="replace")
        elif not isinstance(payload, bytes | bytearray):
            payload = part.as_bytes()
        atts.append(Attachment(len(atts), _safe_attachment_name(part.get_filename() or "",
                                                                len(atts)), bytes(payload)))
    return ParsedEmail(
        name=name, sha256=hashlib.sha256(data).hexdigest(), subject=_clean(str(msg.get("Subject")
                                                                              or "")),
        sender_name=_clean(first.display_name) if first else "",
        sender_address=_clean(first.addr_spec) if first else "", to=addresses("To"),
        cc=addresses("Cc"), sent=sent, body_text=text or "",
        body_html=html_body if html_body and html_body.strip() else None, attachments=atts)


def parse_email(data: bytes, name: str) -> ParsedEmail:
    """``MailUnreadableError`` when it is not an email AP can read."""
    if Path(name).suffix.casefold() == ".eml":
        return _parse_eml(data, name)
    return _parse_msg(data, name)


def _read_bytes(path: Path) -> bytes:
    """The file's bytes, read only; a locked file is retried, then a sentence."""
    try:
        with path.open("rb") as probe:
            size = os.fstat(probe.fileno()).st_size
        if size > EMAIL_MAX_BYTES:
            raise InboxError("That email file is too large for AP to open.", "too_large")
        data = MsgFolderSource(path.parent, sleep=lambda _s: None)._read_bytes(path)
    except FileBusyError:
        raise InboxError(_BUSY.format(name=path.name), "busy") from None
    except FileNotFoundError:
        raise InboxError("That email is not in the inbox any more.", "not_found") from None
    except OSError:
        raise InboxError(_BUSY.format(name=path.name), "busy") from None
    if not data:
        raise InboxError(f"{path.name} is empty (it may still be syncing from OneDrive). "
                         "Try again in a moment.", "busy")
    return data


def resolve_email(config: Config, value: str, companies: CompanyRules | None = None) -> Path:
    return svc.resolve_file(config, value, companies, EMAIL_SUFFIXES)


def load_email(config: Config, value: str,
               companies: CompanyRules | None = None) -> tuple[Path, ParsedEmail]:
    path = resolve_email(config, value, companies)
    data = _read_bytes(path)
    try:
        return path, parse_email(data, path.name)
    except MailUnreadableError:
        raise InboxError(f"AP cannot read {path.name} as an email. Open it in Outlook.",
                         "unreadable") from None


# -- the body, cleaned --------------------------------------------------------------------------

_DROP_WITH_CONTENT = {
    "script", "style", "iframe", "frame", "frameset", "object", "embed", "applet", "noscript",
    "template", "svg", "math", "head", "title", "textarea", "select", "option", "audio",
    "video", "canvas", "xml", "noembed", "noframes", "button"}
_TAGS = {
    "a", "abbr", "address", "b", "big", "blockquote", "br", "caption", "center", "cite", "code",
    "col", "colgroup", "dd", "del", "div", "dl", "dt", "em", "h1", "h2", "h3", "h4", "h5", "h6",
    "hr", "i", "img", "ins", "li", "ol", "p", "pre", "s", "small", "span", "strike", "strong",
    "sub", "sup", "table", "tbody", "td", "tfoot", "th", "thead", "tr", "tt", "u", "ul",
    "font"}
_VOID = {"br", "hr", "img", "col"}
_ATTRS = {"align", "valign", "colspan", "rowspan", "width", "height", "border", "cellpadding",
          "cellspacing", "bgcolor", "color", "size", "face", "title", "dir", "lang", "alt",
          "nowrap", "start", "type"}
_STYLES = {
    "color", "background-color", "font-weight", "font-style", "font-size", "font-family",
    "text-align", "text-decoration", "vertical-align", "line-height", "white-space", "width",
    "height", "max-width", "margin", "margin-top", "margin-bottom", "margin-left",
    "margin-right", "padding", "padding-top", "padding-bottom", "padding-left",
    "padding-right", "border", "border-top", "border-bottom", "border-left", "border-right",
    "border-collapse", "border-spacing", "text-indent", "list-style-type"}
_BAD_VALUE = re.compile(r"url\s*\(|expression|javascript|@|\\|<|>|behaviou?r|-moz-binding",
                        re.IGNORECASE)
_IMG_DATA = re.compile(r"^data:image/(?:png|jpeg|gif|webp|bmp);base64,[A-Za-z0-9+/=\s]+$",
                       re.IGNORECASE)
_LINK = re.compile(r"^(?:https?://|mailto:)", re.IGNORECASE)


def _style(value: str) -> str:
    keep = []
    for part in value.split(";"):
        prop, _, val = part.partition(":")
        prop, val = prop.strip().casefold(), val.strip()
        if prop in _STYLES and val and not _BAD_VALUE.search(val) and len(val) < 120:
            keep.append(f"{prop}: {val}")
    return "; ".join(keep)


class _Cleaner(HTMLParser):
    """Keeps an allow-list of tags and attributes and nothing else."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.skip = 0           # inside a tag whose content is dropped
        self.skip_tag = ""
        self.open: list[str] = []
        self.removed_images = 0
        self.removed_links = 0

    def _attrs(self, tag: str, attrs: list[tuple[str, str | None]]) -> str:
        parts: list[str] = []
        for key, value in attrs:
            key, value = key.casefold(), value or ""
            if key in _ATTRS and len(value) < 300:
                parts.append(f'{key}="{html.escape(value, quote=True)}"')
            elif key == "style":
                if cleaned := _style(value):
                    parts.append(f'style="{html.escape(cleaned, quote=True)}"')
            elif tag == "a" and key == "href" and _LINK.match(value.strip()):
                # a link is shown but never followed: the address is its tooltip
                parts.append(f'title="{html.escape(value.strip()[:300], quote=True)}"')
                self.removed_links += 1
            elif tag == "img" and key == "src" and _IMG_DATA.match(value.strip()):
                parts.append(f'src="{html.escape(value.strip(), quote=True)}"')
        return (" " + " ".join(parts)) if parts else ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.casefold()
        if self.skip:
            if tag == self.skip_tag:
                self.skip += 1
            return
        if tag in _DROP_WITH_CONTENT:
            self.skip, self.skip_tag = 1, tag
            return
        if tag not in _TAGS:
            return
        if tag == "img":
            rendered = self._attrs(tag, attrs)
            if " src=" not in rendered:
                self.removed_images += 1
                alt = next((v for k, v in attrs if k.casefold() == "alt" and v), "image")
                self.out.append(f"<span>[{html.escape(alt[:80])} not shown]</span>")
                return
            self.out.append(f"<img{rendered}>")
            return
        self.out.append(f"<{tag}{self._attrs(tag, attrs)}>")
        if tag not in _VOID:
            self.open.append(tag)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        if tag.casefold() not in _VOID and tag.casefold() in _TAGS and not self.skip:
            self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.casefold()
        if self.skip:
            if tag == self.skip_tag:
                self.skip -= 1
            return
        if tag in _TAGS and tag not in _VOID and tag in self.open:
            while self.open:
                top = self.open.pop()
                self.out.append(f"</{top}>")
                if top == tag:
                    break

    def handle_data(self, data: str) -> None:
        if not self.skip:
            self.out.append(html.escape(data, quote=False))

    def result(self) -> str:
        while self.open:
            self.out.append(f"</{self.open.pop()}>")
        return "".join(self.out)


def sanitize_html(markup: str) -> str:
    """The email's HTML reduced to a safe subset: see the module's docstring."""
    cleaner = _Cleaner()
    try:
        cleaner.feed(markup)
        cleaner.close()
    except Exception:
        log.exception("could not clean an email's HTML")
        return "<p>This email's formatting could not be shown. Open it in Outlook.</p>"
    return cleaner.result()


# What the frame may do: nothing but show. The meta tag is a second wall behind the frame's
# ``sandbox`` attribute (no scripts, no forms, no navigation, no popups).
_FRAME_HEAD = (
    '<meta charset="utf-8">'
    '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
    "img-src data:; style-src 'unsafe-inline'\">"
    '<meta name="color-scheme" content="light">'
    "<style>body{font:caption;margin:1em;overflow-wrap:anywhere}"
    "img{max-width:100%;height:auto}table{max-width:100%}pre{white-space:pre-wrap}"
    "a[title]{text-decoration:underline}</style>")


def body_document(parsed: ParsedEmail) -> dict[str, Any]:
    """The body as one page for the sandboxed frame (``srcdoc``): the cleaned HTML, or the plain
    text. ``removed`` says how many remote images and links were not kept."""
    removed_images = removed_links = 0
    if parsed.body_html:
        cleaner = _Cleaner()
        try:
            cleaner.feed(parsed.body_html)
            cleaner.close()
            inner = cleaner.result()
        except Exception:
            log.exception("could not clean an email's HTML")
            inner = "<p>This email's formatting could not be shown. Open it in Outlook.</p>"
        removed_images, removed_links = cleaner.removed_images, cleaner.removed_links
        kind = "html"
    else:
        inner = f"<pre>{html.escape(parsed.body_text.strip())}</pre>"
        kind = "text"
    return {"doc": f"<!doctype html><html><head>{_FRAME_HEAD}</head><body>{inner}</body></html>",
            "kind": kind, "removed_images": removed_images, "removed_links": removed_links}


# -- attachment previews ------------------------------------------------------------------------

def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.date().isoformat() if value.time() == datetime.min.time() \
            else value.isoformat(sep=" ", timespec="minutes")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float):
        return (f"{value:.10f}").rstrip("0").rstrip(".") or "0"
    return str(value)[:CELL_MAX]


def _trim(rows: list[list[str]]) -> list[list[str]]:
    while rows and not any(rows[-1]):
        rows.pop()
    width = max((max((i + 1 for i, c in enumerate(r) if c), default=0) for r in rows), default=0)
    return [r[:width] + [""] * (width - len(r[:width])) for r in rows]


def _zip_problem(data: bytes) -> str | None:
    """A sentence when the workbook (a zip) would unpack to something huge, else None."""
    import zipfile

    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            infos = z.infolist()
    except Exception:
        return "AP could not read this spreadsheet. Open it in the default app."
    total = sum(i.file_size for i in infos)
    if (total > ZIP_TOTAL_MAX or any(i.file_size > ZIP_ENTRY_MAX for i in infos)
            or (total > 10 * 1024 * 1024 and total > ZIP_RATIO_MAX * max(len(data), 1))):
        return ("This spreadsheet unpacks to something very large, so AP will not preview it. "
                "Open it in the default app only if you trust it.")
    return None


def sheet_preview(att: Attachment) -> dict[str, Any]:
    """Values only (formulas are not run), the first sheet, the first 200 rows."""
    out: dict[str, Any] = {"kind": "sheet", "name": att.name, "size": len(att.data),
                           "sheet": None, "sheets": [], "rows": [], "truncated": False}
    if att.suffix == ".xls":
        return {**out, "kind": "other",
                "note": "AP cannot show old .xls spreadsheets here. Open it in the default app."}
    if len(att.data) > PREVIEW_MAX_BYTES:
        return {**out, "kind": "other",
                "note": "This file is too large to preview here. Open it in the default app."}
    if att.suffix != ".csv":
        problem = _zip_problem(att.data)
        if problem:
            return {**out, "kind": "other", "note": problem}
    rows: list[list[str]] = []
    try:
        if att.suffix == ".csv":
            try:
                text = att.data.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = att.data.decode("cp1252", errors="replace")
            for i, row in enumerate(csv.reader(io.StringIO(text))):
                if i >= PREVIEW_ROWS + 1:
                    break
                rows.append([c[:CELL_MAX] for c in row[:PREVIEW_COLS]])
        else:
            import openpyxl

            wb = openpyxl.load_workbook(io.BytesIO(att.data), read_only=True, data_only=True)
            try:
                out["sheets"] = list(wb.sheetnames)
                ws = wb.worksheets[0]
                out["sheet"] = ws.title
                for i, row in enumerate(ws.iter_rows(max_col=PREVIEW_COLS, values_only=True)):
                    if i >= PREVIEW_ROWS + 1:
                        break
                    rows.append([_cell(c) for c in row])
            finally:
                wb.close()
    except Exception as exc:
        log.info("spreadsheet preview failed: %s", type(exc).__name__)
        return {**out, "kind": "other",
                "note": "AP could not read this spreadsheet. Open it in the default app."}
    out["truncated"] = len(rows) > PREVIEW_ROWS
    out["rows"] = _trim(rows[:PREVIEW_ROWS])
    return out


def attachment_view(att: Attachment) -> dict[str, Any]:
    base = {"name": att.name, "size": len(att.data), "index": att.index}
    kind = att.kind
    if kind == "pdf":
        return {**base, "kind": "pdf", "data_base64": base64.b64encode(att.data).decode("ascii")}
    if kind == "sheet":
        return {**base, **sheet_preview(att)}
    if kind == "image":
        return {**base, "kind": "image", "mime": IMAGE_TYPES[att.suffix],
                "data_base64": base64.b64encode(att.data).decode("ascii")}
    return {**base, "kind": "other"}


def open_attachment(config: Config, att: Attachment, startfile) -> str:
    """A read-only copy in a new temporary folder outside the AP folders, opened in the default
    app. Only allow-listed types are opened, under a cleaned name; on Windows the copy is marked
    as from the internet so Office opens it in Protected View. Returns the name."""
    from ap.app import services

    name = temp_name(att.name)
    if name is None:
        raise InboxError(_REFUSED_TYPE, "refused")
    try:
        folder = Path(tempfile.mkdtemp(prefix="ap-attachment-"))
    except OSError:
        raise InboxError("AP could not make a temporary folder for the file.", "failed") from None
    try:
        config.guard(folder)
    except OutsideSandboxError:
        pass
    else:  # pragma: no cover - a temp folder is never inside the AP folders
        raise InboxError("The temporary folder is inside the AP folders, so AP will not use it.")
    target = folder / name
    try:
        with target.open("xb") as fh:
            fh.write(att.data)
        if os.name == "nt":  # Mark of the Web, best effort
            try:
                with open(f"{target}:Zone.Identifier", "w", encoding="ascii") as zone:
                    zone.write("[ZoneTransfer]\r\nZoneId=3\r\n")
            except OSError:
                pass
        os.chmod(target, 0o400)
    except OSError:
        raise InboxError("AP could not write a temporary copy of that file (its name may be "
                         "too long or not valid). Save it from Outlook instead.",
                         "failed") from None
    try:
        services.open_in_default_app(target, startfile)
    except services.DocumentProblem as exc:
        raise InboxError(str(exc), exc.code) from None
    return name


# -- flags ----------------------------------------------------------------------------------

def _key(sha: str, index: int) -> str:
    return f"{sha}:{index}"


def flag_state(store: Store | None, sha: str, index: int) -> dict[str, Any]:
    """The newest flag of one attachment: ``{type, invoice_id, token}`` (type None: not flagged)."""
    if store is None:
        return {"type": None, "invoice_id": None, "token": None}
    recs = store.records(AREA, "attachment", key=_key(sha, index))
    data = recs[-1].data if recs else {}
    return {"type": data.get("type") if data.get("type") in FLAG_TYPES else None,
            "invoice_id": data.get("invoice_id"), "token": data.get("token")}


def _live(store: Store, state: dict[str, Any]) -> bool:
    """The flag holds an invoice that is in the record and not void."""
    if not state["invoice_id"]:
        return False
    try:
        return store.get_invoice(int(state["invoice_id"])).status != Status.VOID
    except NotFoundError:
        return False


def _handled(store: Store, parsed: ParsedEmail) -> tuple[int, int]:
    """(attachments handled, attachments in all)."""
    done = 0
    for att in parsed.attachments:
        st = flag_state(store, parsed.sha256, att.index)
        if st["type"] and (st["type"] != "invoice" or _live(store, st)):
            done += 1
    return done, len(parsed.attachments)


def _attachment(parsed: ParsedEmail, index: int) -> Attachment:
    if not isinstance(index, int) or isinstance(index, bool) \
            or not 0 <= index < len(parsed.attachments):
        raise InboxError("There is no such attachment in this email.", "not_found")
    return parsed.attachments[index]


# -- listing --------------------------------------------------------------------------------

_SUMMARIES: dict[tuple[str, int, int], dict[str, Any]] = {}


def _summary(path: Path, st: os.stat_result) -> dict[str, Any]:
    """What the list needs from one email, cached until the file changes (it is parsed once,
    not every five seconds)."""
    key = (str(path), st.st_size, st.st_mtime_ns)
    if key in _SUMMARIES:
        return _SUMMARIES[key]
    try:
        parsed = parse_email(_read_bytes(path), path.name)
        found = {"ok": True, "sha": parsed.sha256, "subject": parsed.subject or "(No Subject)",
                 "sender": parsed.sender_name or parsed.sender_address,
                 "sent": parsed.sent.isoformat() if parsed.sent else None,
                 "attachments": len(parsed.attachments)}
    except (InboxError, MailUnreadableError) as exc:
        found = {"ok": False, "sha": None, "subject": path.name, "sender": "", "sent": None,
                 "attachments": 0, "problem": str(exc) if isinstance(exc, InboxError) else
                 "AP cannot read this email. Open it in Outlook."}
        if isinstance(exc, InboxError) and exc.code == "busy":
            return found  # not cached: tried again at the next listing
    if len(_SUMMARIES) > 2000:
        _SUMMARIES.clear()
    _SUMMARIES[key] = found
    return found


def list_emails(config: Config, store: Store | None,
                companies: CompanyRules | None = None) -> list[dict[str, Any]]:
    """The emails waiting in each inbox folder, as list entries beside the PDFs (``kind`` is
    ``email``). Each says how many attachments there are and how many are still to do. An email
    AP cannot read is listed with ``problem`` and is never an error."""
    found: list[dict[str, Any]] = []
    for box in svc._inbox_dirs(config, companies):
        try:
            entries = sorted(os.scandir(box.path), key=lambda e: e.name.casefold())
        except OSError:
            continue
        for entry in entries:
            if Path(entry.name).suffix.casefold() not in EMAIL_SUFFIXES \
                    or entry.name.startswith("~$"):
                continue
            try:
                if entry.is_symlink() or not entry.is_file():
                    continue
                st = entry.stat()
            except OSError:
                continue
            path = box.path / entry.name
            if st.st_size == 0:
                info: dict[str, Any] = {"ok": False, "sha": None, "subject": entry.name,
                                        "sender": "", "sent": None, "attachments": 0,
                                        "problem": "Still syncing from OneDrive."}
                busy = True
            else:
                info = _summary(path, st)
                busy = bool(not info["ok"] and "locked" in info.get("problem", ""))
            todo = info["attachments"]
            if info["ok"] and store is not None and info["attachments"]:
                handled = 0
                for i in range(info["attachments"]):
                    s = flag_state(store, info["sha"], i)
                    if s["type"] and (s["type"] != "invoice" or _live(store, s)):
                        handled += 1
                todo = info["attachments"] - handled
            added = (info["sent"] or "")[:10] or date.fromtimestamp(st.st_mtime).isoformat()
            found.append({
                "id": svc.file_id(box.key, entry.name), "name": entry.name, "kind": "email",
                "company": box.company, "size": st.st_size, "added": added, "busy": busy,
                "subject": info["subject"], "sender": info["sender"], "sent": info["sent"],
                "attachments": info["attachments"], "todo": todo,
                "problem": info.get("problem")})
    return found


# -- the email on screen --------------------------------------------------------------------

def _addr(name: str, address: str) -> str:
    if name and address and name != address:
        return f"{name} <{address}>"
    return name or address


def show_email(config: Config, store: Store | None, value: str,
               companies: CompanyRules | None = None) -> dict[str, Any]:
    """The email as the screen shows it: header, the body as a page for the sandboxed frame, and
    each attachment with its flag."""
    _, parsed = load_email(config, value, companies)
    body = body_document(parsed)
    atts = []
    for att in parsed.attachments:
        st = flag_state(store, parsed.sha256, att.index)
        label = None
        if st["invoice_id"] and store is not None and _live(store, st):
            inv = store.get_invoice(int(st["invoice_id"]))
            label = f"{inv.vendor_name or 'Invoice'} Inv. {inv.invoice_number or ''}".strip()
        atts.append({"index": att.index, "name": att.name, "size": len(att.data),
                     "kind": att.kind, "flag": st["type"],
                     "added": ({"invoice_id": st["invoice_id"], "token": st["token"],
                                "label": label} if label else None)})
    done, total = _handled(store, parsed) if store is not None else (0, len(atts))
    return {"id": value, "name": parsed.name, "subject": parsed.subject or "(No Subject)",
            "from": _addr(parsed.sender_name, parsed.sender_address),
            "to": list(parsed.to), "cc": list(parsed.cc),
            "sent": parsed.sent.isoformat() if parsed.sent else None,
            "body": body, "attachments": atts, "handled": done, "total": total,
            "complete": done == total}


def attachment_of(config: Config, value: str, index: int,
                  companies: CompanyRules | None = None) -> tuple[ParsedEmail, Attachment]:
    _, parsed = load_email(config, value, companies)
    return parsed, _attachment(parsed, index)


def suggest_attachment(config: Config, store: Store | None, value: str,
                       index: int) -> dict[str, Any]:
    _, att = attachment_of(config, value, index)
    key, _ = svc.parse_file_id(value, None, svc._keys(config), EMAIL_SUFFIXES)
    code = svc._inbox_dir(config, key).company
    if not att.is_pdf:
        out = svc.suggest_from_bytes(store, code, b"")
        out["note"] = "Only a PDF can be read for suggestions."
        return out
    return svc.suggest_from_bytes(store, code, att.data)


def set_flag(config: Config, store: Store, value: str, index: int, flag: str) -> dict[str, Any]:
    """Flag one attachment Invoice, Statement or Other (kept in the record; nothing is written
    to disk). Changeable until an invoice has been added from it. When this was the last
    attachment to handle, the email moves to ``Done`` (its Undo is in the answer)."""
    if flag not in FLAG_TYPES:
        raise InboxError("Choose Invoice, Statement or Other.", "invalid_input")
    path, parsed = load_email(config, value)
    att = _attachment(parsed, index)
    if flag == "invoice" and not att.is_pdf:
        raise InboxError(f'"{att.name}" is not a PDF. Only a PDF can be added as an invoice: '
                         "flag it Other, or ask the sender for the invoice as a PDF.",
                         "not_a_pdf")
    now = flag_state(store, parsed.sha256, index)
    if now["type"] == "invoice" and _live(store, now):
        raise InboxError("An invoice has been added from this attachment. Use Undo on it "
                         "before changing the flag.", "already_added")
    if now["type"] != flag:
        store.add_record(AREA, "attachment", _key(parsed.sha256, index),
                         {"type": flag, "file_name": att.name}, by=svc._stamp(config))
    done = finish_if_complete(config, store, value, path, parsed)
    return {"index": index, "flag": flag, "done": done}


# -- Add Invoice from an attachment --------------------------------------------------------------

def _create_pdf(config: Config, dst: Path, data: bytes, sha: str, action_id: str,
                source: str) -> bool:
    """Write ``data`` as the NEW file ``dst`` through the ledger (before and after). The create
    is exclusive: an existing name is a refusal, never an overwrite. True when the file and its
    ledger line are both done; False when the file is in place and intact but the ledger's
    last line could not be written. ``InboxError`` otherwise, saying what is on disk."""
    dst = config.guard(dst)
    root = config.sandbox_root
    svc._safe_folder(config, dst.parent)
    if len(str(dst)) > svc.MAX_PATH:
        raise InboxError("The file's new path is too long for Windows. Nothing was written; "
                         "shorten the vendor name or the invoice number.", "name_too_long")
    if dst.exists():
        raise svc._clash(dst)
    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
        ledger = Ledger(LocalFileStore(config.agent_state_dir))
    except (LedgerUnavailableError, LedgerCorruptError, FileBusyError, OSError) as exc:
        if isinstance(exc, OSError) and svc._too_long(exc):
            raise InboxError("The file's new name or folder path is too long for Windows. "
                             "Nothing was written.", "name_too_long") from None
        raise InboxError("AP's move log could not be opened, so nothing was written. "
                         f"Try again in a moment. ({type(exc).__name__})", "busy") from None

    def check() -> State:
        try:
            if not dst.exists():
                return ABSENT
            return PRESENT if hashlib.sha256(dst.read_bytes()).hexdigest() == sha else UNCLEAR
        except OSError:
            return UNCLEAR

    def do() -> dict[str, Any]:
        with dst.open("xb") as fh:  # exclusive: raises FileExistsError, never overwrites
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        return {"to": svc._rel(config, dst)}

    params = {"from": source, "to": dst.relative_to(root).as_posix(), "sha256": sha,
              "why": "invoice PDF from an email attachment"}
    try:
        ledger.run(action_id, svc._CREATE_KIND, params, do, check)
    except Exception as exc:
        state = check()
        if state == PRESENT:
            return False
        if state == ABSENT:
            if isinstance(exc, FileExistsError):
                raise svc._clash(dst) from None
            if isinstance(exc, PermissionError):
                raise InboxError("The folder is locked or still syncing from OneDrive. "
                                 "Nothing was written; try again in a moment.", "busy") from None
            raise InboxError(f"The PDF could not be written ({type(exc).__name__}). "
                             "Nothing was written.", "failed") from None
        if isinstance(exc, FileExistsError):
            raise svc._clash(dst) from None
        raise InboxError(
            f'A file is at "{svc._rel(config, dst)}" but it is not complete or not what AP '
            "wrote. AP did not touch it. Look at it yourself (do not add the invoice again "
            "until it is sorted out).", "unclear") from None
    return True


def add_invoice_from_attachment(config: Config, store: Store, today: date, value: str,
                                index: int, form: svc.FormIn,
                                companies: CompanyRules | None = None) -> dict[str, Any]:
    """Validate, name, write the PDF as a new file in the pending folder, record the invoice.
    ``InboxError`` (a sentence) when it cannot; the sentence says if a file was written."""
    companies = svc._companies(companies)
    r = svc.read_form(form, today, companies)
    if r.problems:
        raise InboxError(next(iter(r.problems.values())), "invalid_input")
    if r.missing:
        raise InboxError(next(iter(r.missing.values())), "invalid_input")
    assert r.company and r.vendor_name and r.invoice_number and r.invoice_date
    assert r.amount is not None
    path, parsed = load_email(config, value, companies)
    att = _attachment(parsed, index)
    if not att.is_pdf:
        raise InboxError(f'"{att.name}" is not a PDF. Only a PDF can be added as an invoice.',
                         "not_a_pdf")
    state = flag_state(store, parsed.sha256, index)
    if state["type"] != "invoice":
        raise InboxError("Flag this attachment as an Invoice first.", "not_flagged")
    if _live(store, state):
        raise InboxError("An invoice was already added from this attachment.", "already_added")
    if _email_done(store, parsed.sha256):
        raise InboxError("This email is already in Done. Undo that first.", "moved_on")
    folder = svc.to_record_folder(config, r.company, companies)
    name = svc.house_name(r, folder)
    data = att.data
    sha = hashlib.sha256(data).hexdigest()
    dst = folder / name
    warnings = svc.check_form(store, today, r)
    token = svc._new_token()
    accepted = [svc._SUGGESTED_LABELS[k] for k in form.suggested if k in svc._SUGGESTED_LABELS]
    note = f'Added from the email "{parsed.subject[:80] or path.name}"'
    if accepted:
        note += ". Accepted suggestions on Add: " + ", ".join(accepted)
    source = f"{svc._rel(config, path)}#{index}"
    ledger_ok = _create_pdf(config, dst, data, sha, svc._action("emailadd", token), source)
    by = svc._stamp(config)
    key = _key(parsed.sha256, index)
    try:
        with store.transaction():
            inv = store.add_invoice(
                svc._new_invoice(r, warnings, svc._rel(config, dst), sha, len(data)),
                by=by, note=note)
            store.add_record(AREA, "move", token, {
                "state": "email_added", "invoice_id": inv.id, "from": source,
                "to": svc._rel(config, dst), "sha256": sha, "name": name,
                "email_key": parsed.sha256, "email": path.name, "index": index,
                "ledger_written": ledger_ok}, by=by, invoice_id=inv.id)
            store.add_record(AREA, "attachment", key, {
                "type": "invoice", "file_name": att.name, "invoice_id": inv.id,
                "token": token}, by=by, invoice_id=inv.id)
    except Exception as exc:
        # the record failed: the new PDF is moved out of the filing folder (never deleted)
        try:
            away = _undone_path(config, dst.name, sha)
            svc._move(config, dst, away, sha, svc._action("undone", "rollback-" + token),
                      "rollback of a failed add")
        except InboxError as back:
            raise InboxError(
                "The invoice could not be saved, and the new PDF could not be moved out of the "
                f'way: it is at "{svc._rel(config, dst)}". {back}', "failed") from exc
        raise InboxError(
            "Nothing was saved: the invoice could not be recorded. The PDF AP had written is in "
            f'"{svc._rel(config, away)}" (AP App/Undone); nothing was deleted.',
            "failed") from exc
    label = f"{r.vendor_name} Inv. {r.invoice_number}"
    done = finish_if_complete(config, store, value, path, parsed)
    return {"token": token, "invoice_id": inv.id, "label": label, "file_name": name,
            "warnings": warnings, "message": f"{label} added", "done": done,
            "notice": None if ledger_ok else svc._LEDGER_NOTE}


def _undone_path(config: Config, name: str, sha: str) -> Path:
    folder = svc._layout(config).app_dir() / UNDONE
    candidate, n = folder / name, 2
    while candidate.exists():
        candidate = folder / f"{Path(name).stem} ({n}){Path(name).suffix}"
        n += 1
    return candidate


def _to_undone(config: Config, src: Path, sha: str, token: str, why: str) -> bool:
    dst = _undone_path(config, src.name, sha)
    return svc._move(config, src, dst, sha, svc._action("undone", token), why)


def undo_add(config: Config, store: Store, token: str) -> dict[str, Any]:
    """Take back an Add Invoice made from an attachment: the new PDF moves to ``AP App/Undone``
    (never deleted), the invoice becomes Void with a note, and the attachment can be flagged
    again. Refused, nothing changed, when the PDF is not where AP put it or has changed, or the
    invoice has moved on from Pending, or the email is already in Done."""
    data = svc._move_record(store, token)
    if data.get("state") != "email_added":
        raise InboxError("That was already undone.", "already")
    inv_id = int(data["invoice_id"])
    try:
        inv = store.get_invoice(inv_id)
    except NotFoundError:
        raise InboxError("That invoice is not in the record any more.", "not_found") from None
    if inv.status != Status.PENDING:
        raise InboxError(f"This invoice is now {inv.status.value}, so it can't be undone here. "
                         "Use Void on the invoice page.", "moved_on")
    if _email_done(store, data["email_key"]):
        raise InboxError("The email is already in Done. Undo that first, then this.",
                         "moved_on")
    root = config.sandbox_root
    try:
        src = config.guard(root / data["to"])
    except OutsideSandboxError:
        raise InboxError("That path is outside the AP folders, so AP will not move it.") from None
    if not src.is_file() or src.is_symlink():
        raise InboxError("The PDF is no longer where AP put it (it may have been moved or "
                         "renamed). Nothing was changed.", "gone")
    try:
        same = svc._sha(src) == data["sha256"]
    except OSError:
        raise InboxError(_BUSY.format(name=src.name), "busy") from None
    if not same:
        raise InboxError(f'The PDF at "{svc._rel(config, src)}" is not the file AP put there '
                         "(its content has changed), so AP will not move it. Nothing was "
                         "changed.", "changed")
    by = svc._stamp(config)
    key = _key(data["email_key"], int(data["index"]))
    with store.transaction():
        store.set_status(inv_id, Status.VOID, by=by,
                         note="Add undone in the Inbox; the new PDF was moved to AP App/Undone.")
        store.add_record(AREA, "move", token, {**data, "state": "email_undone"}, by=by,
                         invoice_id=inv_id)
        store.add_record(AREA, "attachment", key,
                         {"type": "invoice", "file_name": data.get("name"), "invoice_id": None,
                          "token": None}, by=by, invoice_id=inv_id)
    try:
        ledger_ok = _to_undone(config, src, data["sha256"], token + "-" + svc._new_token()[:6],
                               "undo add from an email")
    except InboxError as exc:
        try:
            with store.transaction():
                store.set_status(inv_id, Status.PENDING, by=by,
                                 note="Undo did not move the PDF; the invoice is Pending again.")
                store.add_record(AREA, "move", token, data, by=by, invoice_id=inv_id)
                store.add_record(AREA, "attachment", key, {
                    "type": "invoice", "file_name": data.get("name"), "invoice_id": inv_id,
                    "token": token}, by=by, invoice_id=inv_id)
        except Exception:
            raise InboxError(
                f"{exc} The invoice is marked Void but the PDF may still be at "
                f'"{svc._rel(config, src)}". Tell Arko.', "failed") from None
        raise InboxError(f"{exc} The invoice is Pending again; the PDF is at or near "
                         f'"{svc._rel(config, src)}".', exc.code) from None
    return {"invoice_id": inv_id,
            "message": "Undone. The new PDF is in AP App/Undone and the invoice is void.",
            "notice": None if ledger_ok else svc._LEDGER_NOTE}


# -- Done -----------------------------------------------------------------------------------

def _email_done(store: Store, sha: str) -> bool:
    """The email with this content is in ``Done`` now (moved, not undone)."""
    for rec in store.records(AREA, "move"):
        d = rec.data
        if d.get("state") == "email_done" and d.get("email_key") == sha:
            return True
    return False


def _done_path(config: Config, inbox: Path, name: str) -> Path:
    folder = inbox / DONE
    candidate, n = folder / name, 2
    while candidate.exists():
        candidate = folder / f"{Path(name).stem} ({n}){Path(name).suffix}"
        n += 1
    return candidate


def finish_if_complete(config: Config, store: Store, value: str, path: Path,
                       parsed: ParsedEmail) -> dict[str, Any] | None:
    """Move the email to ``Done`` when every attachment is handled and it has at least one (an
    email with none is only marked Done by a person). A failure is not raised: the flag or
    invoice just saved stands, and the email stays where it is with the sentence."""
    if not parsed.attachments:
        return None
    done, total = _handled(store, parsed)
    if done != total:
        return None
    try:
        return mark_done(config, store, value, path, parsed)
    except InboxError as exc:
        return {"token": None, "undo_available": False, "failed": True,
                "message": f"Everything is handled, but the email could not be moved to Done. "
                           f"{exc}"}


def mark_done(config: Config, store: Store, value: str, path: Path | None = None,
              parsed: ParsedEmail | None = None) -> dict[str, Any]:
    """The email moves to ``<inbox>/Done`` (a rename that cannot overwrite, logged, with Undo)."""
    if path is None or parsed is None:
        path, parsed = load_email(config, value)
    done, total = _handled(store, parsed)
    if done != total:
        raise InboxError(f"{total - done} attachment{'s' if total - done != 1 else ''} still "
                         "to do: flag each one, and add the invoices.", "not_finished")
    inbox = path.parent
    dst = _done_path(config, inbox, path.name)
    sha = parsed.sha256
    token = svc._new_token()
    ledger_ok = svc._move(config, path, dst, sha, svc._action("emaildone", token),
                          "email handled")
    by = svc._stamp(config)
    try:
        store.add_record(AREA, "move", token, {
            "state": "email_done", "from": svc._rel(config, path), "to": svc._rel(config, dst),
            "sha256": sha, "name": path.name, "email_key": sha, "ledger_written": ledger_ok},
            by=by)
    except Exception:
        log.exception("could not record an email moved to Done")
        return {"token": None, "undo_available": False,
                "message": f'{path.name} was moved to Done, but AP could not save that, so Undo '
                           f'is not available. It is at "{svc._rel(config, dst)}".',
                "notice": None if ledger_ok else svc._LEDGER_NOTE}
    return {"token": token, "undo_available": True,
            "message": f"{parsed.subject[:60] or path.name} is done and moved to Done",
            "notice": None if ledger_ok else svc._LEDGER_NOTE}


def undo_done(config: Config, store: Store, token: str) -> dict[str, Any]:
    """The email moves back into the inbox. Refused if its name is taken there again."""
    data = svc._move_record(store, token)
    if data.get("state") != "email_done":
        raise InboxError("That was already undone.", "already")
    root = config.sandbox_root
    try:
        src = config.guard(root / data["to"])
        dst = config.guard(root / data["from"])
    except OutsideSandboxError:
        raise InboxError("That path is outside the AP folders, so AP will not move it.") from None
    if not src.is_file():
        raise InboxError("The email is no longer in Done (it may have been moved or renamed). "
                         "Nothing was changed.", "gone")
    by = svc._stamp(config)
    store.add_record(AREA, "move", token, {**data, "state": "email_undone"}, by=by)
    try:
        ledger_ok = svc._move(config, src, dst, data["sha256"],
                              svc._action("undo", token + "-" + svc._new_token()[:6]),
                              "undo email done")
    except InboxError as exc:
        try:
            store.add_record(AREA, "move", token, data, by=by)
        except Exception:
            log.exception("could not restore the record of a Done move")
            raise InboxError(f'{exc} The email is probably still at "{svc._rel(config, src)}" '
                             "but AP's record says it is back. Tell Arko.", "failed") from None
        raise InboxError(f'{exc} The email stays in Done, at "{svc._rel(config, src)}".',
                         exc.code) from None
    return {"id": svc.file_id(svc._code_of(config, dst, None), dst.name),
            "message": "Undone. The email is back in the inbox.",
            "notice": None if ledger_ok else svc._LEDGER_NOTE}
