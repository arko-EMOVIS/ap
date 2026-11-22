"""File access for the program's own state (question/answer files, ledger).

``FileStore`` is the small interface; ``LocalFileStore`` is the Local Phase
version over a folder on disk. Production can supply one backed by Graph.

Safety (CLAUDE.md hard rules 1 and 2): a store works only inside its root
folder (links and junctions that lead out of it are refused), it has no
delete, move or rename, and the only ways to write are "create a file that
does not exist yet" and "add a line to a log" (``.jsonl`` and ``.log`` files
only, so no other existing file can be changed).
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

APPENDABLE = (".jsonl", ".log")


class OutsideRootError(Exception):
    """A path points outside the store's root folder."""


class NotALogError(Exception):
    """Only log files (.jsonl, .log) may be added to."""


class FileBusyError(Exception):
    """The file stayed locked (for example by OneDrive sync); try again next run."""


class FileStore(Protocol):
    def exists(self, path: str) -> bool: ...

    def is_dir(self, path: str) -> bool: ...

    def read_bytes(self, path: str) -> bytes: ...

    def write_new(self, path: str, data: bytes) -> None:
        """Create ``path`` with ``data``. Raises FileExistsError if it exists."""

    def append_text(self, path: str, text: str) -> None:
        """Add ``text`` to the end of a log file and make sure it is on disk."""

    def list_names(self, folder: str, pattern: str) -> list[str]: ...

    def list_dirs(self, folder: str) -> list[str]:
        """The names of the folders directly inside ``folder`` (sorted; [] if it is
        not a folder). Names only; links and junctions are left out."""

    def list_tree(self, folder: str) -> list[str]:
        """Every file under ``folder``, at any depth, as sorted paths relative to the
        store's root with "/" separators. Names only; no file is opened."""


class LocalFileStore:
    def __init__(
        self,
        root: Path,
        *,
        retries: int = 3,
        sleep: Callable[[float], None] = time.sleep,
        make_folders: bool = True,
    ) -> None:
        self.root = Path(os.path.realpath(root))
        # False: a write into a folder that is not there fails (FileNotFoundError)
        # instead of making the folder.
        self._make_folders = make_folders
        self._retries = max(retries, 1)
        self._sleep = sleep

    def _full(self, path: str) -> Path:
        # ":" would allow drive-relative paths and NTFS alternate data streams.
        if ":" in str(path):
            raise OutsideRootError(f"not a plain path inside {self.root}: {path}")
        # realpath follows links and junctions, so one that leads out is caught.
        full = Path(os.path.realpath(self.root / path))
        if not Path(os.path.normcase(full)).is_relative_to(os.path.normcase(self.root)):
            raise OutsideRootError(f"outside {self.root}: {path}")
        return full

    def _retry[T](self, full: Path, action: Callable[[], T]) -> T:
        """Retry while the file is locked (OneDrive sync, a virus scanner)."""
        for attempt in range(self._retries):
            try:
                return action()
            except FileExistsError:
                raise
            except PermissionError:
                if attempt + 1 < self._retries:
                    self._sleep(0.5 * (attempt + 1))
        raise FileBusyError(str(full))

    def exists(self, path: str) -> bool:
        return self._full(path).exists()

    def is_dir(self, path: str) -> bool:
        return self._full(path).is_dir()

    def read_bytes(self, path: str) -> bytes:
        full = self._full(path)
        return self._retry(full, full.read_bytes)

    def write_new(self, path: str, data: bytes) -> None:
        full = self._full(path)
        if self._make_folders:
            full.parent.mkdir(parents=True, exist_ok=True)

        def create() -> None:
            # "x" fails if the file exists, so nothing is ever overwritten.
            with full.open("xb") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())

        self._retry(full, create)

    def append_text(self, path: str, text: str) -> None:
        full = self._full(path)
        if full.suffix.lower() not in APPENDABLE:
            raise NotALogError(f"only {', '.join(APPENDABLE)} files can be added to: {path}")
        if self._make_folders:
            full.parent.mkdir(parents=True, exist_ok=True)

        def add() -> None:
            with full.open("ab") as fh:
                fh.write(text.encode("utf-8"))
                fh.flush()
                os.fsync(fh.fileno())

        self._retry(full, add)

    def list_names(self, folder: str, pattern: str) -> list[str]:
        if any(part in pattern for part in ("/", "\\", "..")):
            raise OutsideRootError(f"not a plain file-name pattern: {pattern}")
        full = self._full(folder)
        if not full.is_dir():
            return []
        return sorted(p.name for p in full.glob(pattern) if p.is_file())

    def list_dirs(self, folder: str) -> list[str]:
        full = self._full(folder)
        if not full.is_dir():
            return []
        found: list[str] = []
        try:
            for p in full.iterdir():
                if p.is_dir() and not os.path.islink(p) and not p.is_junction():
                    found.append(p.name)
        except PermissionError as exc:
            raise FileBusyError(str(exc.filename or full)) from exc
        return sorted(found)

    def list_tree(self, folder: str) -> list[str]:
        full = self._full(folder)
        if not full.is_dir():
            return []
        root = os.path.normcase(self.root)

        def inside(path: Path) -> bool:
            return Path(os.path.normcase(path)).is_relative_to(root)

        def locked(exc: OSError) -> None:
            # A folder that cannot be listed is not an empty folder.
            raise FileBusyError(str(exc.filename or full)) from exc

        found: list[str] = []
        for here, dirs, files in os.walk(full, onerror=locked, followlinks=False):
            # Skip links and junctions: they lead out of the root or back into it.
            dirs[:] = [
                d
                for d in dirs
                if os.path.normcase(os.path.realpath(os.path.join(here, d)))
                == os.path.normcase(os.path.join(here, d))
                and inside(Path(here, d))
            ]
            for name in files:
                path = Path(here, name)
                if not os.path.islink(path) and inside(path):
                    found.append(path.relative_to(self.root).as_posix())
        return sorted(found)
