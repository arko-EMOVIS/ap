"""A small JSON file in the data folder that a person's work depends on (marks, history).

The folder is synced by OneDrive, so the file can be locked, half there, missing for a moment,
or changed by AP on another PC. The rules:

- read again before every write, change only what was asked, keep everything else in the file;
- write whole and swap in (``WriteArea.write_bytes``);
- a copy of the last good content, and one per day, stay in AP's own cache;
- two APs on one PC take turns (a lock in the cache);
- a file from a newer version of AP is shown and never written;
- a file that cannot be read is never replaced: it gets a new name beside the old one, AP goes
  on from its own last good copy, and says so.
"""

from __future__ import annotations

import errno
import json
import logging
import threading
from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path
from typing import Any

from ap.errors import APError, FileBroken, FileBusy, FileChanged, NotSaved
from ap.io.safe import WriteArea, process_lock, read_steady

log = logging.getLogger(__name__)

READ_WAITS = (0.05, 0.15, 0.4, 0.8)
KEEP_DAILY = 60
VERSION = 1  # of the file; one from a newer AP is read, never written


class JsonDoc:
    """``section`` is the key that must be there, ``kind`` its type (dict or list)."""

    def __init__(
        self,
        area: WriteArea,
        path: Path,
        backups: Path,
        *,
        section: str,
        kind: type,
        what: str,
        now: Callable[[], datetime] = lambda: datetime.now().astimezone(),
    ) -> None:
        self.area = area
        self.path = path
        self.backups = backups
        self.section = section
        self.kind = kind
        self.what = what  # "The marks file"
        self.now = now
        self.problem = ""  # about the last read; empty when all is well
        self.kept: list[str] = []  # unreadable files set aside while AP was open, in words
        self._lock = threading.RLock()
        self._last_good: bytes | None = None

    # -- reading -----------------------------------------------------------------------------
    def _parse(self, data: bytes) -> dict[str, Any] | None:
        try:
            raw = json.loads(data.decode("utf-8-sig"))
        except (ValueError, RecursionError):
            return None
        if not isinstance(raw, dict) or not isinstance(raw.get(self.section), self.kind):
            return None
        return raw

    @staticmethod
    def _newer(raw: dict[str, Any]) -> bool:
        version = raw.get("version")
        return isinstance(version, int | float) and version > VERSION

    def _empty(self) -> dict[str, Any]:
        return {"version": 1, self.section: self.kind()}

    @property
    def _good_copy(self) -> Path:
        return self.backups / f"{self.path.stem} last{self.path.suffix}"

    def _from_backup(self) -> dict[str, Any] | None:
        try:
            return self._parse(self._good_copy.read_bytes())
        except OSError:
            return None

    def _remember(self, data: bytes, own: bool = False) -> None:
        """Keep the last good content in the cache. A full disk there must not stop the work.
        ``own``: AP wrote it just now."""
        if data == self._last_good:
            return
        try:
            self.area.write_bytes(self._good_copy, data)
            self._last_good = data
        except (OSError, APError):
            log.warning("could not keep a copy of %s", self.path.name, exc_info=True)

    def _load(self) -> tuple[dict[str, Any], tuple[int, int] | None]:
        """The content and the file's (time, size), or None when there is no file. Raises
        ``FileBusy`` when it is locked and ``FileBroken`` when it cannot be understood."""
        if not self.path.exists() and self._from_backup() is None:
            self.problem = ""
            return self._empty(), None
        try:
            data, st = read_steady(
                self.path,
                self.what,
                check=lambda b: self._parse(b) is not None,
                waits=READ_WAITS,
                sleep=self.area.sleep,
            )
        except APError as exc:
            if exc.code != "file_missing":
                raise
            good = self._from_backup()
            if good is None:
                return self._empty(), None
            self.problem = f"{self.what} was missing. AP is using its own copy of it."
            return good, None
        raw = self._parse(data)
        assert raw is not None
        self.problem = ""
        if self._newer(raw):
            self.problem = (
                f"{self.what} is from a newer version of AP. This one shows it but does not "
                "change it: update AP."
            )
        self._remember(data)
        return raw, (st.st_mtime_ns, st.st_size)

    def read(self) -> dict[str, Any]:
        """The content now, or AP's last good copy when the file cannot be read. Never raises
        for a file problem; ``problem`` says what is wrong."""
        with self._lock:
            try:
                return self._load()[0]
            except (FileBusy, FileBroken) as exc:
                good = self._from_backup()
                state = "cannot be read" if isinstance(exc, FileBroken) else "is in use"
                shown = " AP is showing its own copy of it." if good is not None else ""
                then = ""
                if isinstance(exc, FileBroken):
                    then = " Nothing to do: at the next save AP keeps it beside a new one."
                self.problem = f"{self.what} {state}.{shown}{then}"
                return good if good is not None else self._empty()

    # -- writing -----------------------------------------------------------------------------
    def update(self, change: Callable[[dict[str, Any]], bool]) -> dict[str, Any]:
        """Read the file now, let ``change`` edit the content, and swap the result in.
        ``change`` returns False when there is nothing to save. It is called again, on the new
        content, when another version of the file arrives before the swap. Any ``APError`` raised
        here means nothing was saved, and its sentence says so."""
        busy = f"{self.what} is in use by another AP, so nothing was saved. Try again."
        try:
            with self._lock, process_lock(self.backups / f"{self.path.stem}.lock", busy):
                return self._update(change)
        except OSError as exc:
            log.exception("%s could not be written", self.path.name)
            why = "it could not be written"
            if exc.errno == errno.ENOSPC:
                why = "the disk is full"
            elif isinstance(exc, FileExistsError | NotADirectoryError):
                why = f"“{self.path.parent.name}” is a file, not a folder"
            raise NotSaved(f"{self.what} was not saved: {why}.") from exc

    def _update(self, change: Callable[[dict[str, Any]], bool]) -> dict[str, Any]:
        for _ in range(8):
            try:
                raw, seen = self._load()
            except FileBroken:
                raw, seen = self._start_again(), None
            if self._newer(raw):
                raise NotSaved(
                    f"{self.what} is from a newer version of AP, so nothing was saved. "
                    "Update AP on this PC."
                )
            if not change(raw):
                return raw
            self._daily_copy()
            raw["version"] = raw.get("version", VERSION)
            data = json.dumps(raw, ensure_ascii=False, indent=1)
            try:
                self.area.write_bytes(
                    self.path,
                    data.encode("utf-8"),
                    f"{self.what} is in use, so nothing was saved. Try again in a moment.",
                    unchanged=lambda seen=seen: self._stat() == seen,
                )
            except FileChanged:
                continue  # another PC's version arrived just now: start from that one
            self._remember(data.encode("utf-8"), own=True)
            return raw
        raise FileBusy(f"{self.what} keeps changing, so nothing was saved. Try again.")

    def _stat(self) -> tuple[int, int] | None:
        try:
            st = self.path.stat()
        except OSError:
            return None
        return st.st_mtime_ns, st.st_size

    def _start_again(self) -> dict[str, Any]:
        """Set the unreadable file aside and go on from the last good copy, if there is one."""
        good = self._from_backup()
        kept = self.area.set_aside(self.path, f"{self.now():%Y-%m-%d %H%M%S}")
        log.error("%s could not be read; kept as %s", self.path.name, kept.name)
        self.kept.append(
            f"{self.what} could not be read. It is kept as “{kept.name}”, and AP went on from "
            + ("its own last copy." if good is not None else "an empty one.")
        )
        self.problem = ""
        return good if good is not None else self._empty()

    def _daily_copy(self) -> None:
        """The content as it was before the first change of the day."""
        day: date = self.now().date()
        target = self.backups / f"{self.path.stem} {day.isoformat()}{self.path.suffix}"
        if target.exists() or self._last_good is None:
            return
        try:
            self.area.write_bytes(target, self._last_good)
            old = sorted(self.backups.glob(f"{self.path.stem} 20??-??-??{self.path.suffix}"))
            for path in old[:-KEEP_DAILY]:
                self.area.remove_file(path)
        except (OSError, APError):
            log.warning("could not keep the daily copy of %s", self.path.name, exc_info=True)
