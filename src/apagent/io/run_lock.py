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


class RunLockedError(Exception):
    """Someone else holds the lock."""

    def __init__(self) -> None:
        super().__init__(LOCKED_MESSAGE)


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


@contextlib.contextmanager
def run_lock(agent_dir: Path) -> Iterator[None]:
    """Hold the exclusive lock for the ``with`` block; ``RunLockedError`` if it is taken."""
    agent_dir = Path(agent_dir)
    agent_dir.mkdir(parents=True, exist_ok=True)
    path = agent_dir / LOCK_NAME
    with contextlib.suppress(FileExistsError):
        with path.open("xb") as fh:  # create-new: never touches an existing file
            fh.write(b"\0")
    fd = os.open(path, os.O_RDWR | getattr(os, "O_BINARY", 0))
    try:
        if not _try_lock(fd):
            raise RunLockedError
        try:
            yield
        finally:
            _unlock(fd)
    finally:
        os.close(fd)
