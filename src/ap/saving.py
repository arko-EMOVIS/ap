"""New Invoices: what a person typed, put aside and saved (``ap-new-invoices.json``), and Save.

Save puts a copy of an invoice's PDF from the email folder in its company's "Not Recorded" folder,
under the tracker's File Name, when a person clicks (CLAUDE.md, rule 1). It never replaces a file.
Undo moves that copy to ``Removed Copies`` in the data folder, only while it is still the file AP
made. The email is only read.

``{"version": 1, "items": {<id of the PDF>: {"at", "typed": {field: value}, "aside": bool,
"copies": [Copy], "removed": [id of a copy]}}}``. A copy counts as saved while its file is there.
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
import secrets
import threading
import time
from collections.abc import Callable
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import ValidationError

from ap.activity import Activity
from ap.errors import APError
from ap.folders import Folders, _dirs
from ap.inbox import Inbox, read_pdf_of
from ap.io.invoice_pdfs import InvoicePdfs, digest, taken_by
from ap.io.jsondoc import JsonDoc
from ap.io.safe import WriteArea, open_shared
from ap.listing import STAGE_NAMES
from ap.model import FileIssue, M
from ap.msg import clean
from ap.new_invoice_model import FIELDS, NewInvoice, NewInvoices, SavedCopy, Value

if TYPE_CHECKING:
    from ap.new_invoices import Known

log = logging.getLogger(__name__)

NAME = "ap-new-invoices.json"
REMOVED = "Removed Copies"
KIND = "save"
LATE = timedelta(days=3)
MONEY = ("amount", "tax", "gst", "qst")
DATES = ("invoice_date", "received")


class Copy(M):
    """One copy AP saved. ``pages`` and ``added`` are for Split PDF and other PDFs, later."""

    id: str
    at: datetime
    path: str  # from the folder that holds the companies
    company: str
    sha: str  # of the copy as AP made it
    source: str  # the PDF in the email
    email: str
    pages: list[int] = []  # empty: all of them
    added: list[str] = []  # other PDFs after them
    values: dict[str, Value] = {}  # the fields at that moment, for the tracker's row
    act: str = ""  # empty: the file was there already, so AP does not take it out


def typed_value(name: str, value: Any) -> Value:
    """What a person entered, checked. Empty text empties the field."""
    if name not in FIELDS:
        raise APError("invalid_input", "AP does not know that field.")
    if value == "":
        return ""
    if name in MONEY:
        if isinstance(value, bool) or not isinstance(value, float | int) or not (
            math.isfinite(value) and abs(value) < 1e12
        ):  # fmt: skip
            raise APError("invalid_input", "Enter an amount, such as 1,234.50.")
        return round(float(value), 2)
    if not isinstance(value, str) or not (text := clean(value, 300)):
        raise APError("invalid_input", "Enter a text of at most 300 characters.")
    if name in DATES:
        try:
            return date.fromisoformat(text).isoformat()
        except ValueError:
            raise APError("invalid_input", "Enter a date.") from None
    return text


def _typed(entry: dict[str, Any]) -> dict[str, Value]:
    """What was typed, as far as it can be used: the file is synced, so it is checked again."""
    out = {}
    typed = entry.get("typed")
    for name, value in typed.items() if isinstance(typed, dict) else ():
        try:
            out[name] = typed_value(name, value)
        except APError:
            log.warning("a typed value could not be used: %s", name)
    return out


class SavedStore:
    def __init__(
        self, area: WriteArea, folder: Path, backups: Path, *, now: Callable[[], datetime]
    ) -> None:
        self.folder, self.now = folder, now
        self.doc = JsonDoc(area, folder / NAME, backups, section="items", kind=dict,
                           what="The file with your new invoices", now=now)  # fmt: skip

    @staticmethod
    def _copies(entry: dict[str, Any]) -> list[Copy]:
        out = []
        for raw in entry.get("copies") or []:
            try:
                out.append(Copy.model_validate(raw))
            except ValidationError:
                log.warning("a saved copy could not be understood")
        return [c for c in out if c.id not in (entry.get("removed") or [])]

    def _merge_conflicts(self, raw: dict[str, Any]) -> None:
        """What OneDrive's conflict copies have: of what was typed the newer, of copies all."""
        for path in sorted(self.folder.glob("ap-new-invoices-*.json")):
            try:
                with open_shared(path) as fh:
                    theirs = json.loads(fh.read().decode("utf-8-sig"))["items"].items()
                for key, other in theirs:
                    mine = raw["items"].setdefault(key, other)
                    if mine is other:
                        continue
                    newer = max(mine, other, key=lambda x: datetime.fromisoformat(x["at"]))
                    have = {c["id"] for c in mine["copies"]}
                    copies = mine["copies"] + [c for c in other["copies"] if c["id"] not in have]
                    removed = sorted({*mine["removed"], *other["removed"]})
                    raw["items"][key] = {**newer, "copies": copies, "removed": removed}
            except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
                log.warning("could not read the conflict copy %s", path.name)

    def load(self) -> dict[str, dict[str, Any]]:
        raw = self.doc.read()
        self._merge_conflicts(raw)
        return {k: v for k, v in raw["items"].items() if isinstance(v, dict)}

    def copies(self) -> dict[str, list[Copy]]:
        return {k: self._copies(v) for k, v in self.load().items()}

    def change(self, key: str, edit: Callable[[dict[str, Any]], None]) -> None:
        def one(raw: dict[str, Any]) -> bool:
            self._merge_conflicts(raw)
            entry = raw["items"].setdefault(key, {})
            if not isinstance(entry, dict):
                entry = raw["items"][key] = {}
            for name, empty in (("typed", {}), ("aside", False), ("copies", []), ("removed", [])):
                entry.setdefault(name, empty)
            edit(entry)
            entry["at"] = self.now().isoformat()
            return True

        self.doc.update(one)

    def add(self, key: str, copy: Copy) -> None:
        self.change(key, lambda e: e["copies"].append(copy.model_dump(mode="json")))

    def remove(self, key: str, copy_id: str) -> None:
        def edit(entry: dict[str, Any]) -> None:
            entry["copies"] = [
                c for c in entry["copies"] if not isinstance(c, dict) or c.get("id") != copy_id
            ]
            entry["removed"] = [*entry["removed"], copy_id]

        self.change(key, edit)


class Desk:
    """What a person does with a new invoice."""

    def __init__(
        self,
        folders: Folders,
        area: WriteArea,
        backups: Path,
        activity: Activity,
        inbox: Inbox,
        *,
        now: Callable[[], datetime],
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.folders, self.area, self.activity, self.inbox = folders, area, activity, inbox
        self.now, self.sleep = now, sleep
        self.store = SavedStore(area, folders.data, backups, now=now)
        self.pdfs = InvoicePdfs(folders, sleep=sleep)
        self.emails: Path | None = None  # the email folder, once it is chosen
        self._base = folders.root.parent.parent
        self._one = threading.Lock()  # one save or Undo after the other

    # -- the list --------------------------------------------------------------------------------
    def folders_to_save(self) -> dict[str, Path]:
        """Each company's "Not Recorded" folder, when there is exactly one."""
        out = {}
        for code, ap in self.folders.companies().items():
            found = [d for d in _dirs(ap) if STAGE_NAMES[0] in d.name.lower()]
            if len(found) == 1:
                out[code] = found[0]
        return out

    def _there(self, copies: list[Copy]) -> list[Copy]:
        return [c for c in copies if os.path.isfile(self._base / c.path)]

    def review(self, known: Known) -> NewInvoices:
        kept = self.store.load()
        out = self.inbox.review(known, {k: _typed(v) for k, v in kept.items()})
        for item in out.items:
            entry = kept.get(item.id, {})
            copies = self.store._copies(entry)
            entered = any(m.kind == "In Tracker" and m.same_amount for m in item.marks)
            there = self._there(copies)
            if copies and entered:
                item.state = "done"
            elif there:
                item.state = "enter"
            elif entry.get("aside"):
                item.state = "aside"
            item.saved = [
                SavedCopy(id=c.id, name=Path(c.path).name, company=c.company, at=c.at, act=c.act,
                          late=item.state == "enter" and self.now() - c.at > LATE)
                for c in there
            ]  # fmt: skip
        out.warnings = [*self.warnings, *out.warnings]
        return out

    @property
    def warnings(self) -> list[str]:
        return [*self.store.doc.kept, *([self.store.doc.problem] if self.store.doc.problem else [])]

    def waiting(self) -> set[Path]:
        """The copies that wait for their tracker row, for File Issues. Not one whose email is
        gone: New Invoices does not show that one any more, so File Issues has to."""
        here = self.inbox.ids()
        return {self._base / c.path for k, some in self.store.copies().items() if k in here
                for c in some}  # fmt: skip

    # -- typing and putting aside ----------------------------------------------------------------
    def type(self, item: str, field: str, value: Any) -> None:
        """``value``: what the person entered, or None for what AP found."""
        value = None if value is None else typed_value(field, value)

        def edit(entry: dict[str, Any]) -> None:
            entry["typed"].pop(field, None)
            if value is not None:
                entry["typed"][field] = value

        self._known(item)
        self.store.change(item, edit)

    def put_aside(self, item: str, yes: bool = True) -> None:
        """Not an invoice, or Put Back."""
        self._known(item)
        self.store.change(item, lambda entry: entry.update(aside=bool(yes)))

    def _known(self, item: str) -> None:
        if item not in self.inbox.ids():
            raise APError("not_found", "AP does not know that PDF. Refresh, then try again.")

    # -- Save ------------------------------------------------------------------------------------
    def save(self, item: NewInvoice, name: str, company: str) -> SavedCopy:
        """Saves the copy, or finds that it is saved. ``name`` and ``company``: what the person
        saw; of the company its code is enough."""
        if item.file_name_problem or not item.file_name:
            raise APError("no_name", item.file_name_problem or "The file has no name yet.")
        if item.file_name != name:
            raise APError("changed", f"The file name is now “{item.file_name}”. Look at it again.")
        code = str(item.company.value or "")[:4]
        if not re.fullmatch(r"\d{4}", code):
            raise APError("no_company", "Select the company first.")
        if str(company or "")[:4] != code:
            raise APError("changed", f"The company is now {code}. Look at it again.")
        folder = self.folders_to_save().get(code)
        if folder is None:
            raise APError("no_folder", f"The folder for new invoices of {code} was not found. "
                          "Is OneDrive running?")  # fmt: skip
        with self._one:
            return self._save(item, code, folder / item.file_name)

    def _save(self, item: NewInvoice, code: str, target: Path) -> SavedCopy:
        for old in self._there(self.store.copies().get(item.id, [])):
            if self._base / old.path != target:
                raise APError("saved", f"This invoice is saved already as “{Path(old.path).name}”. "
                              "Undo that first.")  # fmt: skip
            return self._said(old)
        data = self._pdf(item)
        copy = Copy(
            id=secrets.token_hex(8), at=self.now(), path=target.relative_to(self._base).as_posix(),
            company=code, sha=digest(data), source=item.id, email=item.emails[0].file,
            values={name: getattr(item, name).value for name in FIELDS},
        )  # fmt: skip
        if self._is_there(target, copy.sha):
            self.store.add(item.id, copy)
            return self._said(copy)
        text = f"Saved {item.vendor.value} {item.number.value} to {code}, Not Recorded"
        undo = {"do": KIND, "key": copy.id, "item": item.id, "path": copy.path, "sha": copy.sha}
        # the Undo is written down first: without one, nothing is saved
        act = self.activity.add(KIND, f"Not finished: {text}", {**undo, "open": True}, must=True)
        copy.act = act.id
        try:
            self.store.add(item.id, copy)
            self.pdfs.create(target, data)
        except (APError, OSError) as exc:
            log.warning("a copy was not saved", exc_info=True)
            self.activity.amend(act, f"Not done: {text}", None)
            self._forget(item.id, copy.id)
            if isinstance(exc, APError):
                raise
            raise APError("not_saved", "The copy could not be saved. Is there room on the disk, "
                          "and is OneDrive running?") from exc  # fmt: skip
        self.activity.amend(act, text, undo)
        return self._said(copy)

    def _pdf(self, item: NewInvoice) -> bytes:
        """Its bytes from one of its emails, exactly those that were read."""
        if self.emails is None:
            raise APError("no_emails", "Choose the email folder first.")
        for n, email in enumerate(item.emails, 1):
            try:
                data = read_pdf_of(self.emails, email.file, item.id, self.sleep)
                break
            except APError:
                if n == len(item.emails):
                    raise
        else:
            raise APError("no_pdf", "AP does not know the email of this PDF.")
        if b"%PDF" not in data[:1024]:
            raise APError("not_a_pdf", "This file is damaged, so it was not saved.")
        return data

    def _is_there(self, target: Path, sha: str) -> bool:
        """A file with this name and the same content is there. With other content: refused."""
        try:
            there = taken_by(target)
            if there is None:
                return False
            with open_shared(there) as fh:
                same = digest(fh.read()) == sha
        except OSError as exc:
            raise APError("file_busy", f"The folder or the file “{target.name}” could not be read. "
                          "Try again in a moment.") from exc  # fmt: skip
        if not same:
            raise APError("taken", f"Another file is there with the name “{target.name}”. "
                          "Nothing was saved.")  # fmt: skip
        return True

    @staticmethod
    def _said(copy: Copy) -> SavedCopy:
        return SavedCopy(id=copy.id, name=Path(copy.path).name, company=copy.company, at=copy.at,
                         act=copy.act)  # fmt: skip

    def _forget(self, item: str, copy: str) -> None:
        """The record of a copy that is not there. Without it nothing is lost: only a copy whose
        file is there counts."""
        try:
            self.store.remove(item, copy)
        except (APError, OSError):
            log.warning("a copy that is gone is still written down", exc_info=True)

    # -- Undo ------------------------------------------------------------------------------------
    def undo(self, saved: dict[str, Any]) -> None:
        """Moves the copy to the data folder, only while it is where AP put it and as AP made it."""
        path = self.pdfs.check(self._base / str(saved["path"]))
        with self._one:
            if not os.path.isfile(path):
                # AP can have been closed before the copy was there: then there is none to move
                if not (saved.get("open") and path.parent.is_dir()):
                    raise APError("changed", f"{path.name} is not where AP saved it, so nothing "
                                  "was undone.")  # fmt: skip
            else:
                folder = self.area.make_folder(self.folders.data / REMOVED)
                try:
                    self.pdfs.take_out(path, folder, str(saved["sha"]))
                except OSError as exc:
                    raise APError("file_busy", f"{path.name} could not be moved. Try again in a "
                                  "moment.") from exc  # fmt: skip
            self._forget(str(saved["item"]), str(saved["key"]))


def without_waiting(
    files: list[FileIssue], paths: dict[str, str], waiting: set[Path]
) -> list[FileIssue]:
    """File Issues without the saved PDFs that only wait for their tracker row."""
    return [f for f in files if f.invoice_id or Path(paths.get(f.file_id, "")) not in waiting]
