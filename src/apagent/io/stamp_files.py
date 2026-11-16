"""The one place in the program that overwrites a file (CLAUDE.md hard rule 2).

Everything else in the program creates new files (``write_new``), adds lines to a
log, or moves files through a Moves.bat that a person runs. The only exception the
rules allow is adding a stamp to a PDF, "verified before and after" (plan §4.1 #12).
That is what ``replace_pdf`` does, and nothing else in the repo may replace a file.

``replace_pdf`` puts a finished, already verified PDF in place of the old one:

* the path must be inside the root folder (links and junctions that lead out of it
  are resolved and refused, exactly as ``LocalFileStore`` does);
* it must be an existing ``.pdf`` file;
* the file's bytes right now must be the ones the caller expects (sha256), so a
  file somebody changed in the meantime is never overwritten;
* the new bytes are first written to a temporary file in the program's own state
  folder (``stamp_tmp/``) and forced to disk, and then renamed over the PDF in one
  step (``os.replace``), so the PDF is either the old file or the new file and never
  half written. That needs both to be on the same drive; if not, it refuses;
* a locked file (OneDrive sync, a virus scanner) is tried a few times, then
  reported as busy.

It never deletes anything. A temporary file left behind by a run that was stopped is
harmless and is left alone.

Not atomic in one respect: between the last check of the file's bytes and the
rename there is a moment (milliseconds) in which another program could change the
file. The caller reads the file back afterwards and reports a difference.
"""

from __future__ import annotations

import hashlib
import os
import time
import uuid
from collections.abc import Callable
from pathlib import Path

from apagent.io.files import FileBusyError, LocalFileStore, OutsideRootError

TMP_FOLDER = "stamp_tmp"


class NotAPdfError(Exception):
    """The path is not an existing .pdf file."""


class ChangedError(Exception):
    """The file is not the one the caller expected (its bytes changed)."""


class DifferentDriveError(Exception):
    """The PDF and the state folder are not on the same drive; the file is not replaced."""


def _retry[T](path: str, action: Callable[[], T], retries: int, wait: float,
              sleep: Callable[[float], None]) -> T:
    for attempt in range(max(retries, 1)):
        try:
            return action()
        except PermissionError:
            if attempt + 1 < max(retries, 1):
                sleep(wait * (attempt + 1))
    raise FileBusyError(path)


def stamp_tmp_dir(agent_root: Path) -> Path:
    """The program's scratch folder ``<agent_root>/stamp_tmp``, made if needed. Refuses
    (OutsideRootError) when it resolves, through a link or junction, outside the state
    folder. Everything the program writes while stamping goes only there."""
    agent = Path(os.path.realpath(agent_root))
    tmp_dir = Path(os.path.realpath(agent / TMP_FOLDER))
    if not Path(os.path.normcase(tmp_dir)).is_relative_to(os.path.normcase(agent)):
        raise OutsideRootError(f"outside {agent}: {TMP_FOLDER}")
    tmp_dir.mkdir(parents=True, exist_ok=True)
    return tmp_dir


def _resolve(root: Path, rel_path: str) -> Path:
    full = LocalFileStore(root, make_folders=False)._full(rel_path)  # raises OutsideRootError
    if full.suffix.lower() != ".pdf" or not full.is_file():
        raise NotAPdfError(rel_path)
    return full


def read_pdf_file(
    root: Path,
    rel_path: str,
    *,
    retries: int = 3,
    wait: float = 0.5,
    sleep: Callable[[float], None] = time.sleep,
) -> bytes:
    """The bytes of an existing PDF inside ``root``. Read-only. Raises OutsideRootError,
    NotAPdfError or FileBusyError."""
    full = _resolve(root, rel_path)
    return _retry(rel_path, full.read_bytes, retries, wait, sleep)


def replace_pdf(
    root: Path,
    rel_path: str,
    expected_sha256: str,
    new_bytes: bytes,
    agent_root: Path,
    *,
    retries: int = 3,
    wait: float = 0.5,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """Replace the PDF at ``rel_path`` (inside ``root``) by ``new_bytes``, in one step.

    Raises OutsideRootError, NotAPdfError, ChangedError (the file's sha256 is not
    ``expected_sha256``), DifferentDriveError or FileBusyError. When it raises, the PDF
    is unchanged.
    """
    full = _resolve(root, rel_path)
    if not new_bytes:
        raise ValueError("refusing to replace a PDF by nothing")
    # The temporary file lives in the state folder, which has to be a real folder
    # of its own, on the same drive as the PDF.
    tmp_dir = stamp_tmp_dir(agent_root)
    if os.path.splitdrive(os.path.normcase(tmp_dir))[0] != os.path.splitdrive(
        os.path.normcase(full)
    )[0]:
        raise DifferentDriveError(f"{rel_path} and {tmp_dir} are on different drives")

    new_sha = hashlib.sha256(new_bytes).hexdigest()
    tmp = tmp_dir / f"{new_sha}.{uuid.uuid4().hex[:8]}.tmp"
    with tmp.open("xb") as fh:  # "x": never over an existing file
        fh.write(new_bytes)
        fh.flush()
        os.fsync(fh.fileno())

    current = _retry(rel_path, full.read_bytes, retries, wait, sleep)
    if hashlib.sha256(current).hexdigest() != expected_sha256:
        raise ChangedError(rel_path)
    _retry(rel_path, lambda: os.replace(tmp, full), retries, wait, sleep)
