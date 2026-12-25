"""The email folder: reads its ``.msg`` files and their PDFs in the background, newest first.

The folder is only read. What was found is kept in AP's own cache on this PC: an email by its
content, so a renamed or copied file is not read again, and a PDF by its content, so one that came
in two emails is read once. An email that is locked or still in OneDrive is tried again at the next
refresh, and the reason is said meanwhile.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ap import msg
from ap.errors import APError
from ap.invoice_text import read_pdf
from ap.io.safe import WriteArea, read_steady
from ap.new_invoice_model import KeptEmail, KeptPdf, NewInvoices, Printed, Unread, Value

if TYPE_CHECKING:
    from ap.new_invoices import Known

log = logging.getLogger(__name__)

RULES = 1  # raise it when ``ap.msg`` or ``ap.invoice_text`` reads something new
PLACE = "The email folder could not be read. Is OneDrive running?"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def pdf_id(pdf: msg.Pdf, email: str) -> str:
    """Its content. One that has none is known by its email and name."""
    return _sha(pdf.data) if pdf.data else "-" + _sha(f"{email}|{pdf.name}".encode())


def _open(path: Path, sleep: Callable[[float], None]) -> tuple[bytes, os.stat_result]:
    if path.stat().st_size > msg.MSG_MAX:
        raise APError("too_large", "The email is too large to read.")
    return read_steady(path, "The email", waits=(0.2, 0.5), sleep=sleep)


def read_pdf_of(folder: Path, file: str, wanted: str, sleep=time.sleep) -> bytes:
    """One PDF of an email, as it is in the folder now. For showing and for saving it."""
    if not file or Path(file).name != file or "\\" in file or ":" in file:
        raise APError("not_allowed", "This is not an email in the folder.")
    try:
        data, _ = _open(folder / file, sleep)
        email = msg.read(data)
    except msg.MsgError as exc:
        raise APError("bad_email", str(exc)) from exc
    except OSError as exc:
        raise APError("no_email", "The email is not in the folder any more.") from exc
    for pdf in email.pdfs:
        if pdf.data and _sha(pdf.data) == wanted:
            return pdf.data
    raise APError("no_pdf", "The email does not have this PDF any more. Refresh.")


class Inbox:
    def __init__(
        self,
        area: WriteArea,
        path: Path,
        *,
        emit: Callable[[str, Any], None] = lambda *_: None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        """``path``: the file in AP's cache."""
        self.area, self.path, self.emit, self.sleep = area, path, emit, sleep
        self._lock = threading.RLock()
        self._thread: threading.Thread | None = None
        self._again: Path | None = None
        self._folder = ""
        self._files: dict[str, dict[str, Any]] = {}  # name -> size, time, email, reason
        self._emails: dict[str, KeptEmail] = {}  # by content
        self._pdfs: dict[str, Printed] = {}  # by content
        self._busy: dict[str, str] = {}
        self._problem = ""
        self._count = (0, 0)
        self._load()

    # -- what is kept --------------------------------------------------------------------------
    def _load(self) -> None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if raw["rules"] != RULES:
                return
            files = {str(k): {"size": int(v["size"]), "time": int(v["time"]),
                              "email": str(v["email"]), "reason": str(v["reason"])}
                     for k, v in raw["files"].items()}  # fmt: skip
            emails = {k: KeptEmail.model_validate(v) for k, v in raw["emails"].items()}
            pdfs = {k: Printed.model_validate(v) for k, v in raw["pdfs"].items()}
            folder = str(raw["folder"])
        except FileNotFoundError:
            return
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            log.info("the email cache could not be used; the emails are read again", exc_info=True)
            return
        self._folder, self._files, self._emails, self._pdfs = folder, files, emails, pdfs

    def _save(self) -> None:
        with self._lock:
            value = {
                "rules": RULES,
                "folder": self._folder,
                "files": self._files,
                "emails": {k: v.model_dump(mode="json") for k, v in self._emails.items()},
                "pdfs": {k: v.model_dump(mode="json") for k, v in self._pdfs.items()},
            }
            try:
                self.area.write_json(self.path, value)
            except (OSError, ValueError, APError):
                log.warning("what the emails say was not kept for the next start", exc_info=True)

    # -- reading -------------------------------------------------------------------------------
    @property
    def reading(self) -> bool:
        with self._lock:
            return self._thread is not None

    def start(self, folder: Path) -> bool:
        """Read what is new, on a thread of its own. After the one that runs, if one does."""
        with self._lock:
            if self._thread is not None:
                self._again = folder
                return False
            self._thread = threading.Thread(
                target=self._run, args=(folder,), name="emails", daemon=True
            )
            thread = self._thread
        thread.start()
        return True

    def wait(self, timeout: float | None = None) -> bool:
        with self._lock:
            thread = self._thread
        if thread is not None:
            thread.join(timeout)
            return not thread.is_alive()
        return True

    def _run(self, folder: Path | None) -> None:
        while folder is not None:
            changed = False
            try:
                changed = self.read_now(folder)
            except Exception:
                log.exception("reading the emails failed")
            with self._lock:
                folder, self._again = self._again, None
                if folder is None:
                    self._thread = None
            self.emit("new_invoices", {"done": True, "changed": changed})

    def read_now(self, folder: Path) -> bool:
        """The whole pass, on this thread. True when anything is known now that was not before."""
        try:
            with os.scandir(folder) as it:
                found = {
                    e.name: e.stat() for e in it
                    if e.name.lower().endswith(".msg") and not e.name.startswith("~$")
                    and e.is_file(follow_symlinks=False)
                }  # fmt: skip
        except OSError:
            with self._lock:
                changed, self._problem = self._problem != PLACE, PLACE
            return changed
        with self._lock:
            if self._folder != str(folder):
                self._folder, self._files, self._busy = str(folder), {}, {}
            gone = [n for n in self._files if n not in found]
            for name in gone:
                del self._files[name]
            before = dict(self._busy), self._problem
            self._busy = {n: why for n, why in self._busy.items() if n in found}
            self._problem = ""
            todo = [
                n for n, st in found.items()
                if not (x := self._files.get(n)) or (x["size"], x["time"])
                != (st.st_size, st.st_mtime_ns)
            ]  # fmt: skip
            self._count = (0, len(todo))
        todo.sort(key=lambda n: (found[n].st_mtime_ns, n), reverse=True)
        late = []
        for n, name in enumerate(todo):
            if n % 5 == 0:
                self.emit("new_invoices", {"done": False, "read": n, "of": len(todo)})
            if not self._read(folder / name):
                late.append(name)
            with self._lock:
                self._count = (n + 1, len(todo))
            if n % 50 == 49:
                self._save()
        if late:  # OneDrive may have finished meanwhile
            self.sleep(2.0)
            for name in late:
                self._read(folder / name)
        with self._lock:
            used = {x["email"] for x in self._files.values()}
            self._emails = {k: v for k, v in self._emails.items() if k in used}
            pdfs = {p.id for m in self._emails.values() for p in m.pdfs}
            self._pdfs = {k: v for k, v in self._pdfs.items() if k in pdfs}
            changed = bool(gone) or before != (self._busy, self._problem) or len(todo) > len(late)
        if todo or gone:
            self._save()
        return changed

    def _read(self, path: Path) -> bool:
        """False: it could not be opened now."""
        try:
            data, st = _open(path, self.sleep)
        except (APError, OSError) as exc:
            why = exc.message if isinstance(exc, APError) else "The email could not be read."
            with self._lock:
                self._files.pop(path.name, None)
                self._busy[path.name] = why
            return False
        sha, reason = _sha(data), ""
        with self._lock:
            known = sha in self._emails
        if not known:
            try:
                self._keep(sha, msg.read(data))
            except msg.MsgError as exc:
                reason = str(exc)
        with self._lock:
            self._busy.pop(path.name, None)
            self._files[path.name] = {
                "size": st.st_size, "time": st.st_mtime_ns, "email": sha, "reason": reason
            }  # fmt: skip
        return True

    def _keep(self, sha: str, email: msg.Email) -> None:
        pdfs: dict[str, KeptPdf] = {}
        for pdf in email.pdfs:
            one = pdf_id(pdf, sha)
            pdfs.setdefault(one, KeptPdf(id=one, name=pdf.name, sender=pdf.sender,
                                         address=pdf.address, problem=pdf.problem))  # fmt: skip
            with self._lock:
                known = one in self._pdfs
            if not known:
                printed = Printed(problem=pdf.problem) if pdf.problem else read_pdf(pdf.data)
                with self._lock:
                    self._pdfs[one] = printed
        with self._lock:
            self._emails[sha] = KeptEmail(
                file="", subject=email.subject, sender=email.sender, address=email.address,
                at=email.date, pdfs=list(pdfs.values()), others=email.others, link=email.link,
                protected=email.protected, problems=email.problems,
            )  # fmt: skip

    def ids(self) -> set[str]:
        """The PDFs of the emails that are in the folder."""
        with self._lock:
            here = [self._emails[x["email"]] for x in self._files.values()
                    if x["email"] in self._emails]  # fmt: skip
        return {p.id for m in here for p in m.pdfs}

    def files_with(self, pdf: str) -> list[str]:
        """The emails in the folder that have this PDF, by name."""
        with self._lock:
            return [n for n, x in self._files.items()
                    if (m := self._emails.get(x["email"])) and any(p.id == pdf for p in m.pdfs)]

    def has(self, file: str) -> bool:
        """An email that was found in the folder."""
        with self._lock:
            return file in self._files or file in self._busy

    def pdf_name(self, pdf: str) -> str:
        with self._lock:
            return next((p.name for m in self._emails.values() for p in m.pdfs if p.id == pdf), "")

    # -- for the page ----------------------------------------------------------------------------
    def review(
        self, known: Known, typed: Mapping[str, Mapping[str, Value]] | None = None
    ) -> NewInvoices:
        """Everything read so far, against the tracker and SAP as they are now."""
        from ap.new_invoices import build  # pandas comes with it, so only when needed

        with self._lock:
            mails = [self._emails[x["email"]].model_copy(update={"file": n})
                     for n, x in self._files.items() if x["email"] in self._emails]  # fmt: skip
            unread = [Unread(file=n, reason=x["reason"]) for n, x in self._files.items()
                      if x["reason"]]  # fmt: skip
            unread += [Unread(file=n, reason=why) for n, why in self._busy.items()]
            pdfs, problem = dict(self._pdfs), self._problem
            reading, (read, total) = self._thread is not None, self._count
        out = build(mails, pdfs, known, typed)
        out.unread = sorted(unread, key=lambda u: u.file)
        out.warnings = [*([problem] if problem else []), *out.warnings]
        out.reading, out.read, out.total = reading, read, total
        return out
