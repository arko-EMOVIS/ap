"""Every write AP makes goes through ``WriteArea``.

CLAUDE.md rule 1: AP writes only in its data folder (``AP Matching Data``) and its own cache.
``WriteArea`` holds those folders and refuses any other path, also one that gets out through
``..`` or a link. Nothing here writes a file in place: a file is written whole under a temporary
name in the same folder, flushed to the disk, then swapped in.
"""

from __future__ import annotations

import contextlib
import json
import os
import secrets
import shutil
import sys
import time
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any, BinaryIO

from ap.errors import APError, FileBroken, FileBusy, FileChanged

# How long to wait between tries when OneDrive, Excel or a virus scanner holds a file.
WAITS = (0.05, 0.1, 0.2, 0.4, 0.8, 1.2)


class OutsideArea(APError):
    def __init__(self, path: Path) -> None:
        super().__init__("not_allowed", "AP may not write there.")
        self.path = path


def _norm(path: Path | str) -> str:
    return os.path.normcase(os.path.realpath(path))


def is_inside(path: Path | str, root: Path | str) -> bool:
    """``path`` is ``root`` or under it, after links and ``..`` are followed."""
    try:
        return Path(_norm(path)).is_relative_to(_norm(root))
    except (OSError, ValueError):
        return False


def retry_locked[T](
    action: Callable[[], T],
    message: str,
    *,
    waits: Iterable[float] = WAITS,
    sleep: Callable[[float], None] = time.sleep,
) -> T:
    """Run ``action``; when Windows says the file is in use, wait and try again."""
    for wait in (*waits, None):
        try:
            return action()
        except PermissionError as exc:
            if wait is None:
                raise FileBusy(message) from exc
            sleep(wait)
    raise AssertionError("unreachable")


class WriteArea:
    """The folders AP may write in, and the only functions that write there."""

    def __init__(
        self, cache: Path, data: Path | None = None, *, sleep: Callable[[float], None] = time.sleep
    ) -> None:
        self.cache = Path(cache)
        self.roots = (self.cache,) if data is None else (self.cache, Path(data))
        self.sleep = sleep

    def check(self, path: Path, roots: tuple[Path, ...] | None = None) -> Path:
        path = Path(path)
        for root in roots or self.roots:
            # The root itself must be where it says it is: a data folder that is a link to
            # somewhere else is not AP's folder.
            lexical = os.path.normcase(os.path.join(os.path.realpath(root.parent), root.name))
            if _norm(root) == lexical and _norm(path) != lexical and is_inside(path, root):
                return path
        raise OutsideArea(path)

    def make_folder(self, folder: Path) -> Path:
        """Make ``folder`` (one of the roots, or a folder inside one). The AP folder itself must
        be there: when OneDrive is signed out, a made-up copy of its path would swallow marks."""
        if not any(_norm(folder) == _norm(r) for r in self.roots):
            self.check(folder)
        for root in self.roots:
            if root != self.cache and is_inside(folder, root) and not root.parent.is_dir():
                raise APError(
                    "no_folder", "The AP folder is not there, so nothing was saved. Is OneDrive on?"
                )
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def write_bytes(
        self,
        path: Path,
        data: bytes,
        busy: str = "",
        *,
        unchanged: Callable[[], bool] | None = None,
    ) -> None:
        """Replace ``path`` with ``data`` in one step: the old file or the new one, never half.

        ``unchanged`` is asked right before every try: when another version arrived meanwhile,
        nothing is replaced and ``FileChanged`` says so."""
        self.check(path)
        self.make_folder(path.parent)
        # ".tmp" files are not synced by OneDrive
        temp = path.with_name(f"~{path.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp")
        busy = busy or f"{path.name} is in use. Try again in a moment."
        try:
            with temp.open("xb") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())

            def swap() -> None:
                if unchanged is not None and not unchanged():
                    raise FileChanged
                os.replace(temp, path)

            retry_locked(swap, busy, sleep=self.sleep)
        except BaseException:
            with contextlib.suppress(OSError):
                temp.unlink()
            raise

    def write_json(self, path: Path, value: Any, busy: str = "") -> None:
        text = json.dumps(value, ensure_ascii=False, indent=1, allow_nan=False)
        self.write_bytes(path, text.encode("utf-8"), busy)

    def write_new(self, path: Path, data: bytes) -> Path:
        """Create a file that does not exist yet. A taken name gets " (2)", " (3)" and so on:
        nothing is ever overwritten. Returns the path used."""
        self.check(path)
        self.make_folder(path.parent)
        for n in range(1, 1000):
            target = path if n == 1 else path.with_name(f"{path.stem} ({n}){path.suffix}")
            try:
                fh = target.open("xb")
            except FileExistsError:
                continue
            try:
                with fh:
                    fh.write(data)
                    fh.flush()
                    os.fsync(fh.fileno())
            except BaseException:
                with contextlib.suppress(OSError):
                    target.unlink()  # only the half file this call made
                raise
            return target
        raise FileBusy(f"Too many files are named {path.name}.")

    def set_aside(self, path: Path, stamp: str) -> Path:
        """Give a file that cannot be read a new name beside the old one. Its content is kept."""
        self.check(path)
        for n in range(1, 1000):
            extra = "" if n == 1 else f" ({n})"
            target = path.with_name(f"{path.stem} unreadable {stamp}{extra}{path.suffix}")
            if os.path.lexists(target):
                continue
            message = f"{path.name} cannot be read and is in use. Nothing was saved."
            retry_locked(lambda t=target: os.rename(path, t), message, sleep=self.sleep)
            return target
        raise FileBusy(f"{path.name} cannot be read.")

    def remove_tree(self, folder: Path) -> None:
        """Remove a folder of AP's own cache. Refuses the data folder."""
        self.check(folder, (self.cache,))
        shutil.rmtree(folder, ignore_errors=True)

    def remove_file(self, path: Path) -> None:
        """Remove one file of AP's own cache. Refuses the data folder."""
        self.check(path, (self.cache,))
        with contextlib.suppress(OSError):
            path.unlink()


def open_shared(path: Path) -> BinaryIO:
    """Open a file for reading without getting in anyone's way.

    Python's own ``open`` keeps other programs from renaming or replacing the file on Windows
    while it is being read, and Excel and OneDrive save exactly that way.
    """
    if sys.platform != "win32":
        return open(path, "rb")
    import ctypes  # pragma: no cover - needs Windows
    import msvcrt
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateFileW
    create.restype = wintypes.HANDLE
    create.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD,
        wintypes.DWORD, wintypes.HANDLE,
    ]  # fmt: skip
    read, share_all, existing, normal = 0x80000000, 0x1 | 0x2 | 0x4, 3, 0x80
    handle = create(str(path), read, share_all, None, existing, normal, None)
    if handle is None or handle == wintypes.HANDLE(-1).value:
        code = ctypes.get_last_error()
        raise OSError(None, ctypes.FormatError(code), str(path), code)
    try:
        number = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
    except OSError:
        kernel.CloseHandle(wintypes.HANDLE(handle))
        raise
    return os.fdopen(number, "rb")


def read_steady(
    path: Path,
    what: str,
    *,
    check: Callable[[bytes], bool] | None = None,
    waits: Iterable[float] = (0.2, 0.5, 1.0, 2.0, 3.0),
    sleep: Callable[[float], None] = time.sleep,
) -> tuple[bytes, os.stat_result]:
    """The whole content of a file someone else may be saving or syncing right now.

    Opened for reading only. The read counts only if the file is not empty, did not change
    meanwhile, has the size Windows says, and passes ``check``. Otherwise wait and try again.
    """
    problem = "is in use"
    for wait in (*waits, None):
        try:
            before = os.stat(path)
            with open_shared(path) as fh:
                data = fh.read()
            after = os.stat(path)
            if not data:
                problem = "is empty"
            elif (before.st_mtime_ns, before.st_size) != (after.st_mtime_ns, after.st_size) or len(
                data
            ) != after.st_size:
                problem = "is still being saved"
            elif check is not None and not check(data):
                problem = "is not complete yet"
            else:
                return data, after
        except FileNotFoundError:
            # Excel saves by swapping files: for an instant there may be none
            problem = "was not found"
        except PermissionError:
            problem = "is in use"
        except OSError:
            problem = "could not be downloaded from OneDrive"
        if wait is None:
            break
        sleep(wait)
    if problem == "was not found":
        raise APError("file_missing", f"{what} was not found.")
    if problem in ("is empty", "is not complete yet"):
        what_now = {
            "is empty": "Check the file, then refresh.",
            "is not complete yet": "It may still be saving: wait a minute, then refresh.",
        }[problem]
        raise FileBroken(f"{what} {problem}. {what_now}")
    raise FileBusy(f"{what} {problem}. Try again in a moment.")


LOCK_WAIT = 10.0


@contextlib.contextmanager
def process_lock(path: Path, message: str, *, wait: float | None = None):
    """Only one AP on this PC at a time does what is inside. The lock is on an empty file in the
    cache and goes away with the program that holds it, however that ends."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as fh:
        end = time.monotonic() + (LOCK_WAIT if wait is None else wait)
        while True:
            try:
                _lock(fh)
                break
            except OSError as exc:
                if time.monotonic() >= end:
                    raise FileBusy(message) from exc
                time.sleep(0.05)
        try:
            yield
        finally:
            _unlock(fh)


if sys.platform == "win32":  # pragma: no cover - needs Windows
    import msvcrt

    def _lock(fh: BinaryIO) -> None:
        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)

    def _unlock(fh: BinaryIO) -> None:
        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def _lock(fh: BinaryIO) -> None:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _unlock(fh: BinaryIO) -> None:
        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
