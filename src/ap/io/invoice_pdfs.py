"""The one place where AP changes something in the AP folders, and only when a person clicks:
an invoice's PDF gets the SAP number they gave, moves to its next folder, or gets the name the
tracker has for it (CLAUDE.md, rule 1). And a new invoice's PDF is saved as a copy, which Undo
moves to AP's data folder.

What it can do is kept small on purpose. A PDF may only get longer (its old bytes stay, in place),
or get back to the length AP found it at. A move or a new name never lands on another file.
Nothing is deleted. Only PDFs in the invoice folders of the four companies: never the tracker,
the exports or AP's own data folder.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import secrets
import sys
import threading
import time
import unicodedata
from collections.abc import Callable
from pathlib import Path

from ap.errors import APError
from ap.folders import Folders
from ap.io.safe import is_inside, open_shared, retry_locked
from ap.listing import STAGE_NAMES, VENDOR_FILES

LONGEST = 259  # characters in a path that every Windows program can open


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def digest_of(path: Path) -> str | None:
    try:
        with open_shared(path) as fh:
            return digest(fh.read())
    except (FileNotFoundError, NotADirectoryError):
        return None
    except OSError as exc:
        raise APError("file_busy", f"{path.name} is open somewhere. Close it first.") from exc


def _plain(name: str) -> str:
    return unicodedata.normalize("NFC", name).casefold()


def taken(path: Path, name: str) -> bool:
    """Another file beside ``path`` has this name, or one that Windows and OneDrive take for the
    same: they do not tell upper from lower case."""
    return any(_plain(n) == _plain(name) for n in os.listdir(path.parent) if n != path.name)


def taken_by(path: Path) -> Path | None:
    """The file that has this name now, or one Windows takes for the same."""
    same = (n for n in os.listdir(path.parent) if _plain(n) == _plain(path.name))
    return next((path.with_name(n) for n in same), None)


class InvoicePdfs:
    def __init__(self, folders: Folders, *, sleep: Callable[[float], None] = time.sleep) -> None:
        self.folders = folders
        self.sleep = sleep
        self.one = threading.Lock()  # held while AP changes something: stamping, saving, Undo

    def check(self, path: Path) -> Path:
        """``path`` is a PDF in one of the invoice folders, and not by way of a link."""
        path = Path(path)
        if path.suffix.lower() == ".pdf" and ".." not in path.parts:
            for ap in self.folders.companies().values():
                if not is_inside(path, ap):
                    continue
                try:  # as it is written, and where links lead
                    tops = [
                        path.relative_to(ap).parts[0],
                        path.resolve().relative_to(ap.resolve()).parts[0],
                    ]
                except (ValueError, IndexError, OSError):
                    continue
                if all(any(n in t.lower() for n in (*STAGE_NAMES, VENDOR_FILES)) for t in tops):
                    return path
        raise APError("not_allowed", "That file is not a PDF in the invoice folders.")

    def _same(self, path: Path, sha: str) -> None:
        try:
            with open_shared(path) as fh:
                now = digest(fh.read())
        except FileNotFoundError:
            raise APError("changed", f"{path.name} is not where it was.") from None
        if now != sha:
            raise APError("changed", f"{path.name} changed in the meantime. Look again.")

    def _replace(self, path: Path, sha: str, data: bytes) -> None:
        temp = path.with_name(f"~{secrets.token_hex(6)}.tmp")  # OneDrive does not sync these
        try:
            with temp.open("xb") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())

            def swap() -> None:
                self._same(path, sha)
                os.replace(temp, path)

            retry_locked(swap, _busy(path), sleep=self.sleep)
        except BaseException:
            with contextlib.suppress(OSError):
                temp.unlink()
            raise

    def add_to(self, path: Path, old: bytes, new: bytes) -> None:
        """Make the PDF ``new``, which is ``old`` with something added at its end."""
        self.check(path)
        if len(new) <= len(old) or not new.startswith(old):
            raise ValueError("only adding to the end of a PDF is allowed")
        self._replace(path, digest(old), new)

    def take_off(self, path: Path, sha: str, size: int, original: str) -> None:
        """Cut what AP added off again. ``sha`` is the PDF with it; ``size`` and ``original`` are
        what it was before."""
        self.check(path)
        with open_shared(path) as fh:
            data = fh.read()
        if digest(data) != sha or digest(data[:size]) != original:
            raise APError("changed", f"{path.name} changed since. Its stamp stays.")
        self._replace(path, sha, data[:size])

    def move(self, source: Path, target: Path, sha: str = "") -> None:
        """Move the PDF under the same name, never onto a file that is there. ``sha``: only while
        it is still these bytes."""
        self.check(source)
        self.check(target)
        if source.name != target.name:
            raise ValueError("a move keeps the name")
        self._go(source, target, sha)

    def rename(self, path: Path, name: str, sha: str) -> None:
        """Give the PDF another name in the same folder, never one that is taken, and only while
        it is still these bytes."""
        target = path.with_name(name)
        self.check(path)
        self.check(target)
        if target.parent != path.parent or not sha:
            raise ValueError("a rename stays in the folder")
        self._go(path, target, sha)

    def create(self, path: Path, data: bytes) -> None:
        """A new PDF, whole or not at all: written beside its place, then given its name, which
        must be free."""
        self.check(path)
        busy = "The folder is in use. Try again in a moment."
        temp = path.with_name(f"~{secrets.token_hex(6)}.tmp")  # OneDrive does not sync these
        try:
            with retry_locked(lambda: temp.open("xb"), busy, sleep=self.sleep) as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
            self._go(temp, path, digest(data), busy)
        finally:
            with contextlib.suppress(OSError):  # after an error; otherwise it has its name
                temp.unlink()

    def take_out(self, path: Path, folder: Path, sha: str) -> Path:
        """Move a copy AP made to a folder in AP's data folder, only while it is still these
        bytes. A second one there gets " (2)"."""
        self.check(path)
        if not sha or not is_inside(folder, self.folders.data):
            raise ValueError("only to AP's own data folder")
        room = LONGEST - len(str(folder)) - len("/ (99).pdf")
        for n in range(1, 100):
            target = folder / f"{path.stem[:room]}{'' if n == 1 else f' ({n})'}.pdf"
            try:
                self._go(path, target, sha)
                return target
            except APError as exc:
                if exc.code != "taken":
                    raise
        raise APError("taken", f"Too many copies of {path.name} were removed before.")

    def _go(self, source: Path, target: Path, sha: str, busy: str = "") -> None:
        if len(str(target)) > LONGEST:
            raise APError("too_long", f"The path is too long for Windows: {target.name}")
        target.parent.mkdir(parents=True, exist_ok=True)

        def go() -> None:
            beside = source.parent == target.parent and taken(source, target.name)
            if beside or os.path.lexists(target):
                raise APError("taken", f"There is a file with this name already: {target.name}")
            if sha:
                self._same(source, sha)
            if sys.platform == "win32":
                os.rename(source, target)  # refuses a taken name by itself
            else:
                os.link(source, target)  # so does this; a rename would not
                os.unlink(source)

        try:
            retry_locked(go, busy or _busy(source), sleep=self.sleep)
        except FileExistsError:
            raise APError(
                "taken", f"There is a file with this name already: {target.name}"
            ) from None
        except FileNotFoundError:
            raise APError("changed", f"{source.name} is not where it was.") from None


def _busy(path: Path) -> str:
    return f"{path.name} is open somewhere. Close it, then try again."
