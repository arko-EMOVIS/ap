"""New Invoices: what a person typed, put aside and saved (``ap-new-invoices.json``), and Save.

Save puts a copy of an invoice's PDF from the email folder in its company's "Not Recorded" folder,
under the tracker's File Name, when a person clicks (CLAUDE.md, rule 1). It never replaces a file.
Undo moves that copy to ``Removed Copies`` in the data folder, only while it is still the file AP
made. The email is only read.

``{"version": 1, "items": {<id of the PDF>: {"typed": {field: value}, "aside": bool, "times": {field
or "aside": when it was typed or emptied}, "copies": [Copy], "removed": [id of a copy]}}}``. A copy
counts as saved while its file is there. An entry AP does not understand is skipped; when its PDF is
changed, that entry moves to a list ``odd`` in the same file.
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
import secrets
import time
from collections.abc import Callable, Iterable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import ValidationError

from ap.activity import Activity
from ap.duplicates import plain_number
from ap.errors import APError
from ap.folders import Folders, _dirs
from ap.inbox import Inbox, read_pdf_of
from ap.io.invoice_pdfs import LONGEST, InvoicePdfs, digest, digest_of, taken_by
from ap.io.jsondoc import JsonDoc
from ap.io.safe import WriteArea, open_shared, process_lock
from ap.listing import STAGE_NAMES, words
from ap.model import Act, FileIssue, Invoice, M
from ap.msg import clean
from ap.new_invoice_model import FIELDS, NewInvoice, NewInvoices, SavedCopy, Value

if TYPE_CHECKING:
    from ap.new_invoices import Known

log = logging.getLogger(__name__)

NAME = "ap-new-invoices.json"
REMOVED = "Removed Copies"
KIND = "save"
FIRST = datetime(1970, 1, 1, tzinfo=UTC)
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
    size: int | None = None  # None: from before AP wrote it down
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


def _understood(entry: Any) -> bool:
    """The file is synced and can hold anything: an entry with another shape is not used."""
    shape = {"typed": dict, "times": dict, "copies": list, "removed": list}
    return isinstance(entry, dict) and all(
        isinstance(entry.get(name, kind()), kind) for name, kind in shape.items()
    )


def _time(value: Any) -> datetime:
    try:
        when = datetime.fromisoformat(value).astimezone(UTC)
        return max(when, FIRST) if when.year < 9000 else FIRST
    except (TypeError, ValueError, OverflowError):
        return FIRST


def _typed(entry: dict[str, Any]) -> dict[str, Value]:
    """What was typed, as far as it can be used: the file is synced, so it is checked again."""
    out = {}
    for name, value in entry.get("typed", {}).items():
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
        for raw in entry.get("copies", []):
            try:
                copy = Copy.model_validate(raw)
                out.append(copy.model_copy(update={"at": copy.at.astimezone()}))
            except (ValidationError, ValueError, OverflowError):
                log.warning("a saved copy could not be understood")
        return [c for c in out if c.id not in entry.get("removed", [])]

    def _merge_conflicts(self, raw: dict[str, Any]) -> None:
        """What OneDrive's conflict copies have: of each typed field the newer, of copies all."""
        for path in sorted(self.folder.glob("ap-new-invoices-*.json")):
            try:
                with open_shared(path) as fh:
                    theirs = json.loads(fh.read().decode("utf-8-sig"))["items"].items()
            except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
                log.warning("could not read the conflict copy %s", path.name)
                continue
            for key, other in theirs:
                if not _understood(other):
                    log.warning("an entry of %s could not be understood", path.name)
                elif _understood(mine := raw["items"].setdefault(key, {})):
                    self._merge(mine, other)

    @staticmethod
    def _merge(mine: dict[str, Any], other: dict[str, Any]) -> None:
        for name in ("typed", "times", "copies", "removed"):
            mine.setdefault(name, {} if name in ("typed", "times") else [])
        times = other.get("times", {})
        for name in {*other.get("typed", {}), *times}:
            has = name in mine["typed"] or name in mine["times"]
            if has and _time(times.get(name)) <= _time(mine["times"].get(name)):
                continue
            if name == "aside":
                mine["aside"] = other.get("aside") is True
            elif name in other.get("typed", {}):
                mine["typed"][name] = other["typed"][name]
            else:
                mine["typed"].pop(name, None)
            mine["times"][name] = times.get(name)
        for name in ("copies", "removed"):
            mine[name] += [x for x in other.get(name, []) if x not in mine[name]]

    def load(self) -> dict[str, dict[str, Any]]:
        raw = self.doc.read()
        self._merge_conflicts(raw)
        out = {k: v for k, v in raw["items"].items() if _understood(v)}
        if len(out) < len(raw["items"]):
            log.warning("%d new invoices could not be understood", len(raw["items"]) - len(out))
        return out

    def copies(self) -> dict[str, list[Copy]]:
        return {k: self._copies(v) for k, v in self.load().items()}

    def was_removed(self, key: str, copy_id: str) -> bool:
        return copy_id in self.load().get(key, {}).get("removed", [])

    def change(self, key: str, edit: Callable[[dict[str, Any]], None]) -> None:
        def one(raw: dict[str, Any]) -> bool:
            if not _understood(raw["items"].get(key, {})):
                odd = raw.get("odd", [])
                raw["odd"] = [*(odd if isinstance(odd, list) else [odd]), raw["items"].pop(key)]
            self._merge_conflicts(raw)
            entry = raw["items"].setdefault(key, {})
            self._merge(entry, {})
            edit(entry)
            return True

        self.doc.update(one)

    def put(self, key: str, name: str, value: Any) -> None:
        """A typed field, or "aside". None: what AP found counts again."""

        def edit(entry: dict[str, Any]) -> None:
            if name == "aside":
                entry["aside"] = value
            elif value is None:
                entry["typed"].pop(name, None)
            else:
                entry["typed"][name] = value
            # later than what it replaces, also when that came from a PC whose clock is ahead
            after = _time(entry["times"].get(name)) + timedelta(microseconds=1)
            entry["times"][name] = max(self.now().astimezone(UTC), after).isoformat()

        self.change(key, edit)

    def add(self, key: str, copy: Copy) -> None:
        def edit(entry: dict[str, Any]) -> None:
            entry["copies"].append(copy.model_dump(mode="json"))

        self.change(key, edit)

    def remove(self, key: str, copy_id: str) -> None:
        """Also for a copy this file does not have yet: its record can still sync."""

        def edit(entry: dict[str, Any]) -> None:
            entry["copies"] = [
                c for c in entry["copies"] if not isinstance(c, dict) or c.get("id") != copy_id
            ]
            if copy_id not in entry["removed"]:
                entry["removed"].append(copy_id)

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
        pdfs: InvoicePdfs,
        *,
        now: Callable[[], datetime],
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        """``pdfs``: the one the stamper has, so that they take turns."""
        self.folders, self.area, self.activity, self.inbox = folders, area, activity, inbox
        self.now, self.sleep = now, sleep
        self.store = SavedStore(area, folders.data, backups, now=now)
        self.pdfs = pdfs
        self._lock_file = backups / "saving.lock"
        self.emails: Path | None = None  # the email folder, once it is chosen
        self._base = folders.root.parent.parent
        self._values: dict[str, dict[str, Value]] = {}  # the fields as last shown, by item
        self._digests: dict[Path, tuple[int, int, str]] = {}  # size, time, content

    def _only_one(self) -> Any:
        """One AP window on this PC at a time saves or undoes."""
        return process_lock(self._lock_file, "Another AP window is saving. Try again in a moment.")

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
        """One for each file, the latest."""
        by_path = {c.path: c for c in copies}
        return [c for c in by_path.values() if os.path.isfile(self._base / c.path)]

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
        self._values = {i.id: _values(i) for i in out.items}
        out.warnings = [*self.warnings, *out.warnings]
        return out

    @property
    def warnings(self) -> list[str]:
        return [*self.store.doc.kept, *([self.store.doc.problem] if self.store.doc.problem else [])]

    def waiting(self, invoices: Iterable[Invoice]) -> set[Path]:
        """The copies that only wait for their tracker row, for File Issues: AP saved them within
        the last days, they are as AP made them, and no invoice of the tracker is theirs. Not one
        whose email is gone: New Invoices does not show that one any more."""
        here, out = self.inbox.ids(), set()
        by_number: dict[str, list[Invoice]] = {}
        for key, entry in self.store.load().items():
            for c in self.store._copies(entry) if key in here else ():
                path = self._base / c.path
                if not c.act or abs(self.now() - c.at) > LATE or not self._as_made(path, c):
                    continue
                if not by_number:
                    for i in invoices:
                        by_number.setdefault(plain_number(i.number), []).append(i)
                now = self._values.get(key) or {**c.values, **_typed(entry)}
                if not any(_is_row(v, by_number) for v in (c.values, now)):
                    out.add(path)
        return out

    def _as_made(self, path: Path, copy: Copy) -> bool:
        try:
            st = path.stat()
            if copy.size not in (None, st.st_size):
                return False
            known = self._digests.get(path)
            if known is None or known[:2] != (st.st_size, st.st_mtime_ns):
                with open_shared(path) as fh:
                    known = st.st_size, st.st_mtime_ns, digest(fh.read())
                self._digests[path] = known
            return known[2] == copy.sha
        except (OSError, ValueError):
            return False

    # -- typing and putting aside ----------------------------------------------------------------
    def type(self, item: str, field: str, value: Any) -> None:
        """``value``: what the person entered, or None for what AP found."""
        if field not in FIELDS:
            raise APError("invalid_input", "AP does not know that field.")
        self._known(item)
        self.store.put(item, field, None if value is None else typed_value(field, value))
        self._values.pop(item, None)

    def put_aside(self, item: str, yes: bool = True) -> None:
        """Not an invoice, or Put Back."""
        self._known(item)
        self.store.put(item, "aside", bool(yes))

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
        with self.pdfs.one, self._only_one():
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
            company=code, sha=digest(data), size=len(data), source=item.id,
            email=item.emails[0].file, values=_values(item),
        )  # fmt: skip
        if self._is_there(target, copy.sha):
            self.store.add(item.id, copy)
            return self._said(copy)
        text = f"Saved {item.vendor.value} {item.number.value} to {code}, Not Recorded"
        undo = {"do": KIND, "key": copy.id, "item": item.id, "path": copy.path, "sha": copy.sha,
                "size": copy.size}  # fmt: skip
        try:
            self.pdfs.create(target, data)
        except OSError as exc:
            log.warning("a copy was not saved", exc_info=True)
            raise APError("not_saved", "The copy could not be saved. Is there room on the disk, "
                          "and is OneDrive running?") from exc  # fmt: skip
        # nothing is written down before the file is there: AP closed here leaves only a PDF that
        # the next Save finds
        act = None
        try:
            act = self.activity.add(KIND, text, undo, must=True)
            copy.act = act.id
            self.store.add(item.id, copy)
        except (APError, OSError) as exc:
            log.warning("a copy was saved but not written down", exc_info=True)
            self._back_out(item.id, copy, target, act)
            why = exc.message if isinstance(exc, APError) else "AP could not write it down."
            raise APError("not_saved", f"The copy was not saved. {why}") from exc
        return self._said(copy)

    def _back_out(self, item: str, copy: Copy, target: Path, act: Act | None) -> None:
        """Takes the copy just made out again, because AP could not write it down."""
        try:
            self._take_out(target, copy.id, copy.sha)
        except (APError, OSError) as exc:
            log.exception("a copy that was not written down could not be taken out")
            how = "Undo it in History." if act else "It has no Undo: move it by hand if needed."
            raise APError("half_saved", f"{target.name} is in the folder, but AP could not write "
                          f"that down. {how}") from exc  # fmt: skip
        if act is not None:
            self.activity.amend(act, f"Not done: {act.text}", None)
        self._forget(item, copy.id)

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
        """The record of a copy that was taken out. When it stays, nothing is lost: only a copy
        whose file is there counts."""
        try:
            self.store.remove(item, copy)
        except (APError, OSError):
            log.warning("a copy that is gone is still written down", exc_info=True)

    # -- Undo ------------------------------------------------------------------------------------
    def _removed(self, path: Path, key: str) -> Path:
        """Where Undo puts this copy. Its key is in the name, so that AP knows it again."""
        folder, end = self.folders.data / REMOVED, f" ({key}).pdf"
        room = max(LONGEST - len(str(folder)) - 1 - len(end), 0)
        return folder / (path.stem[:room] + end)

    def _take_out(self, path: Path, key: str, sha: str) -> None:
        self.area.make_folder(self.folders.data / REMOVED)
        self.pdfs.take_out(path, self._removed(path, key), sha)

    def undo(self, saved: dict[str, Any]) -> None:
        """Moves the copy to the data folder, only while it is where AP put it and as AP made it.
        What the history holds is enough for it: the record can be older, or not there yet."""
        path = self.pdfs.check(self._base / str(saved.get("path")))
        item, key, sha = (str(saved.get(name)) for name in ("item", "key", "sha"))
        if not re.fullmatch(r"[0-9a-f]{16}", key):
            raise APError("not_possible", "That cannot be undone.")
        with self.pdfs.one, self._only_one():
            if self.store.was_removed(item, key):  # what is there now is from a later save
                raise APError("changed", "This was undone already.")
            if digest_of(self._removed(path, key)) != sha:
                there = digest_of(path)
                if there is None:
                    raise APError("changed", f"{path.name} is not where AP saved it, so nothing "
                                  "was undone. It was moved, or OneDrive is still "
                                  "syncing.")  # fmt: skip
                if there != sha:
                    raise APError("changed", f"{path.name} changed in the meantime, so nothing "
                                  "was undone.")  # fmt: skip
                try:
                    self._take_out(path, key, sha)
                except OSError as exc:
                    raise APError("file_busy", f"{path.name} could not be moved, so nothing was "
                                  "undone.") from exc  # fmt: skip
            # else AP was closed right after it moved this copy: only the record is left to do
            self._forget(item, key)


def _values(item: NewInvoice) -> dict[str, Value]:
    return {name: getattr(item, name).value for name in FIELDS}


def _is_row(values: dict[str, Value], by_number: dict[str, list[Invoice]]) -> bool:
    """The tracker has this number of this vendor. An invoice and its credit memo can share one."""
    number, vendor = plain_number(str(values.get("number") or "")), values.get("vendor")
    vid, amount = str(values.get("vendor_id") or ""), values.get("amount")

    def same_vendor(i: Invoice) -> bool:  # when the names cannot tell, it may be
        mine, theirs = words(vendor), words(i.vendor)
        return bool((vid and vid == i.vendor_id) or not mine or not theirs or mine & theirs)

    return any(
        same_vendor(i)
        and not (isinstance(amount, float | int) and amount * i.amount < 0)
        for i in (by_number.get(number, ()) if number else ())
    )


def without_waiting(
    files: list[FileIssue], paths: dict[str, str], waiting: set[Path]
) -> list[FileIssue]:
    """File Issues without the saved PDFs that only wait for their tracker row."""
    return [f for f in files if f.invoice_id or Path(paths.get(f.file_id, "")) not in waiting]
