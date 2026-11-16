"""One writer at a time: an operating-system lock on ``_agent\\run.lock``.

The lock file is created once (create-new; already there is fine) and never deleted or
changed. The lock itself belongs to the process: Windows (and Linux) release it when the
process ends or is interrupted, so a crashed run can never lock anyone out.
"""

from __future__ import annotations

import contextlib
import os
import sys
from collections.abc import Iterator
from pathlib import Path

LOCK_NAME = "run.lock"

LOCKED_MESSAGE = ("Another AP Agent run (or a stamp/moves/file --write) is working right now; "
                  "try again when it has finished.")

UNUSABLE_MESSAGE = ("The AP Agent lock file could not be used just now (the folder may be "
                    "syncing or locked); try again in a minute.")


class RunLockedError(Exception):
    """Someone else holds the lock."""

    def __init__(self, message: str = LOCKED_MESSAGE) -> None:
        super().__init__(message)


def _try_lock(fd: int) -> bool:
    if sys.platform == "win32":
        import msvcrt

        os.lseek(fd, 0, os.SEEK_SET)
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except OSError:
            return False
        return True
    import fcntl

    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def _unlock(fd: int) -> None:
    if sys.platform == "win32":
        import msvcrt

        os.lseek(fd, 0, os.SEEK_SET)
        with contextlib.suppress(OSError):
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        with contextlib.suppress(OSError):
            fcntl.flock(fd, fcntl.LOCK_UN)


_HELD: dict[str, int] = {}  # resolved lock path -> how many times this process holds it


def _open(agent_dir: Path) -> tuple[str, int | None]:
    """The lock key and an open handle on the lock file (None when this process already
    holds it). An OSError becomes ``RunLockedError``."""
    try:
        agent_dir = Path(agent_dir)
        agent_dir.mkdir(parents=True, exist_ok=True)
        path = agent_dir / LOCK_NAME
        key = os.path.normcase(os.path.realpath(path))
        if _HELD.get(key, 0) > 0:
            return key, None
        with contextlib.suppress(FileExistsError):
            with path.open("xb") as fh:  # create-new: never touches an existing file
                fh.write(b"\0")
        return key, os.open(path, os.O_RDWR | getattr(os, "O_BINARY", 0))
    except OSError as exc:
        raise RunLockedError(UNUSABLE_MESSAGE) from exc


@contextlib.contextmanager
def run_lock(agent_dir: Path) -> Iterator[None]:
    """Hold the exclusive lock for the ``with`` block; ``RunLockedError`` if it is taken or
    the lock file cannot be used just now (OneDrive, antivirus, read-only). Re-entrant within
    one process: a nested call on the same folder just yields."""
    key, fd = _open(agent_dir)
    if fd is None:  # nested
        _HELD[key] += 1
        try:
            yield
        finally:
            _HELD[key] -= 1
        return
    try:
        if not _try_lock(fd):
            raise RunLockedError
        _HELD[key] = 1
        try:
            yield
        finally:
            _HELD.pop(key, None)
            _unlock(fd)
    finally:
        os.close(fd)
