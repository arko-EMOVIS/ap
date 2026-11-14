"""File access for the program's own state (question/answer files, ledger).

``FileStore`` is the small interface; ``LocalFileStore`` is the Local Phase
version over a folder on disk. Production can supply one backed by Graph.

Safety (CLAUDE.md hard rules 1 and 2): a store works only inside its root
folder, it has no delete, move or rename, and the only ways to write are
"create a file that does not exist yet" and "add to the end of a file".
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from pathlib import Path
from typing import Protocol


class OutsideRootError(Exception):
    """A path points outside the store's root folder."""


class FileBusyError(Exception):
    """The file stayed locked (for example by OneDrive sync); try again next run."""


class FileStore(Protocol):
    def exists(self, path: str) -> bool: ...

    def read_bytes(self, path: str) -> bytes: ...

    def write_new(self, path: str, data: bytes) -> None:
        """Create ``path`` with ``data``. Raises FileExistsError if it exists."""

    def append_text(self, path: str, text: str) -> None:
        """Add ``text`` to the end of ``path`` and make sure it is on disk."""

    def list_names(self, folder: str, pattern: str) -> list[str]: ...


class LocalFileStore:
    def __init__(
        self,
        root: Path,
        *,
        retries: int = 3,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.root = Path(os.path.abspath(root))
        self._retries = retries
        self._sleep = sleep

    def _full(self, path: str) -> Path:
        full = Path(os.path.abspath(self.root / path))
        if not Path(os.path.normcase(full)).is_relative_to(os.path.normcase(self.root)):
            raise OutsideRootError(f"outside {self.root}: {path}")
        return full

    def exists(self, path: str) -> bool:
        return self._full(path).exists()

    def read_bytes(self, path: str) -> bytes:
        full = self._full(path)
        for attempt in range(self._retries):
            try:
                return full.read_bytes()
            except PermissionError:
                if attempt + 1 < self._retries:
                    self._sleep(0.5 * (attempt + 1))
        raise FileBusyError(str(full))

    def write_new(self, path: str, data: bytes) -> None:
        full = self._full(path)
        full.parent.mkdir(parents=True, exist_ok=True)
        # "x" fails if the file exists, so nothing is ever overwritten.
        with full.open("xb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())

    def append_text(self, path: str, text: str) -> None:
        full = self._full(path)
        full.parent.mkdir(parents=True, exist_ok=True)
        with full.open("ab") as fh:
            fh.write(text.encode("utf-8"))
            fh.flush()
            os.fsync(fh.fileno())

    def list_names(self, folder: str, pattern: str) -> list[str]:
        full = self._full(folder)
        if not full.is_dir():
            return []
        return sorted(p.name for p in full.glob(pattern) if p.is_file())
