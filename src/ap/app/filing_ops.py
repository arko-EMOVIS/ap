"""The file steps of Confirm Recorded and Confirm Paid (AP_Plan.md sections 7 and 8), small and
shared by both so the safety rules are in one place (CLAUDE.md hard rule 2).

Every step either does its whole job or changes nothing and says why in a plain sentence
(``StepError``). The steps are:

* ``keep_original``: a new, never overwritten copy of the PDF as it was, in
  ``<automation>/AP App/Originals`` (Claude's reading, AP_Plan.md section 13 #8);
* ``stamp_pdf``: the engine's stamp (``ap.stamp``, ``ap.io.stamp_files``), checked before and
  after by the engine itself; a PDF that already carries exactly this stamp is left as it is;
* ``move_pdf``: a rename that cannot overwrite, inside the sandbox root, written to the ledger
  before and after (``ap.ledger``) and checked against the disk, so a stop halfway is finished
  or reported on the next start (``recover_moves``).

Nothing here deletes a file. The only overwrite in the program is the engine's stamp.
"""

from __future__ import annotations

import hashlib
import os
import time
import uuid
from collections.abc import Callable
from pathlib import Path

from ap.config import Config, OutsideSandboxError
from ap.io.files import FileBusyError, LocalFileStore, OutsideRootError
from ap.io.stamp_files import NotAPdfError, read_pdf_file
from ap.ledger import (
    ABSENT,
    PRESENT,
    UNCLEAR,
    ActionBlockedError,
    ActionNotVerifiedError,
    Ledger,
    LedgerConflictError,
    LedgerCorruptError,
    LedgerUnavailableError,
    State,
)
from ap.stamp import StampJob, StampPlan, read_stamp, stamp_files
from ap.stamp_rules import StampRules, default_stamp_rules

MOVE_KIND = "app_move"
ORIGINALS = "Originals"
APP_FOLDER = "AP App"
_LEDGER_PROBLEM = "The ledger could not be used just now, so nothing was changed. Try again."


class StepError(Exception):
    """A step that was not done (or not finished); the message is the sentence shown."""

    def __init__(self, message: str, code: str = "step_failed") -> None:
        super().__init__(message)
        self.code = code


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def full_path(config: Config, rel: str) -> Path:
    """The path under the sandbox root for a ``/`` path, refused when it leaves it."""
    parts = rel.replace("\\", "/").split("/")
    if parts[0] == "" or ":" in parts[0] or ".." in parts:
        raise StepError("That file is outside the AP folders, so AP will not touch it.", "refused")
    try:
        return config.guard(config.sandbox_root.joinpath(*parts))
    except OutsideSandboxError:
        raise StepError(
            "That file is outside the AP folders, so AP will not touch it.", "refused"
        ) from None


def rel_path(config: Config, full: Path) -> str:
    return config.guard(full).relative_to(config.sandbox_root).as_posix()


def agent_store(config: Config) -> LocalFileStore:
    return LocalFileStore(config.agent_state_dir)


def read_doc(config: Config, rel: str, retries: int = 3) -> bytes:
    """The PDF's bytes: a locked, cloud-only, missing or empty file is a sentence."""
    try:
        data = read_pdf_file(config.sandbox_root, rel, retries=retries)
    except FileBusyError:
        raise StepError("The PDF is locked just now (OneDrive syncing?). Try again in a moment.",
                        "busy") from None
    except (FileNotFoundError, NotAPdfError):
        raise StepError("The PDF is not where AP last saw it. Nothing was changed.",
                        "missing") from None
    except OutsideRootError:
        raise StepError("That file is outside the AP folders, so AP will not touch it.",
                        "refused") from None
    except OSError:
        raise StepError("The PDF could not be read just now. Try again in a moment.",
                        "busy") from None
    if not data:
        raise StepError("The PDF is empty, which usually means OneDrive has not downloaded it "
                        "yet. Try again in a moment.", "busy")
    return data


def keep_original(config: Config, data: bytes) -> str:
    """Keep an untouched copy of ``data`` as ``Originals/<sha256>.pdf`` under the AP App folder
    (a name that holds other bytes is skipped, never replaced). Returns the path relative to
    the automation folder. Raises ``StepError`` when it cannot be written."""
    digest = sha256(data)
    root = config.automation_dir / APP_FOLDER
    store = LocalFileStore(root)
    for n in range(100):
        name = f"{ORIGINALS}/{digest}.pdf" if n == 0 else f"{ORIGINALS}/{digest}.{n}.pdf"
        try:
            if store.exists(name):
                if sha256(store.read_bytes(name)) == digest:
                    return f"{APP_FOLDER}/{name}"
                continue
            store.write_new(name, data)
            if sha256(store.read_bytes(name)) != digest:
                raise StepError("The kept copy of the original did not check out, so nothing "
                                "was changed.")
            return f"{APP_FOLDER}/{name}"
        except FileExistsError:
            continue
        except FileBusyError:
            raise StepError("The folder for kept originals is locked just now. Nothing was "
                            "changed; try again in a moment.", "busy") from None
        except OSError as exc:
            raise StepError("A copy of the original could not be kept "
                            f"({type(exc).__name__}), so nothing was changed.") from None
    raise StepError("No free name for the kept copy of the original; nothing was changed.")


def can_stamp(sap_doc: str, sap_payment: str | None, rules: StampRules | None = None) -> bool:
    """True when the engine's stamp accepts these numbers (5500xxxxxx, 1500xxxxxx)."""
    import re

    rules = rules or default_stamp_rules()
    if not re.fullmatch(rules.numbers.invoice, sap_doc):
        return False
    return sap_payment is None or bool(re.fullmatch(rules.numbers.payment, sap_payment))


def stamp_pdf(
    config: Config, rel: str, *, sap_doc: str, sap_payment: str | None, company: str,
    tracker_row: int, subject: str,
) -> tuple[str, str]:
    """Stamp the PDF at ``rel`` with the engine. Returns (sha256 now, what was done in words).

    A PDF that already carries exactly this stamp is left as it is (a stopped run, or an undone
    record). A different number on the PDF is never replaced: ``StepError``. The engine keeps
    the untouched original, checks the stamped copy before it replaces the file and reads it
    back after; nothing changes unless all of that passes."""
    rules = default_stamp_rules()
    data = read_doc(config, rel)
    before = sha256(data)
    info = read_stamp(data)
    if not info.readable:
        raise StepError("The PDF cannot be opened for stamping (damaged, protected or empty). "
                        "Nothing was changed.", "stamp_failed")
    if info.sap_doc is not None and info.sap_doc != sap_doc:
        raise StepError(f"The PDF already shows SAP {info.sap_doc}. A number on a PDF is never "
                        "replaced; stamp it by hand. Nothing was changed.", "stamp_failed")
    if sap_payment and info.sap_payment not in (None, sap_payment):
        raise StepError(f"The PDF already shows payment {info.sap_payment}. A number on a PDF is "
                        "never replaced; stamp it by hand. Nothing was changed.", "stamp_failed")
    if info.sap_doc == sap_doc and (sap_payment is None or info.sap_payment == sap_payment):
        return before, "already stamped"
    job = StampJob(kind="payment" if sap_payment else "invoice", path=rel, company=company,
                   tracker_row=tracker_row, subject=subject, sha256=before, sap_doc=sap_doc,
                   sap_payment=sap_payment)
    try:
        report = stamp_files(StampPlan(jobs=(job,)), config.sandbox_root, agent_store(config),
                             Ledger(agent_store(config)), rules, write=True)
    except (LedgerUnavailableError, LedgerCorruptError, LedgerConflictError):
        raise StepError(_LEDGER_PROBLEM, "ledger") from None
    if report.stopped:
        raise StepError(f"Stamping stopped: {report.stopped}.", "stamp_failed")
    result = report.results[0] if report.results else None
    if result is None or result.outcome not in ("stamped", "recovered"):
        why = result.detail if result else "no result"
        replaced = any(i.kind == "stamp_blocked" for i in report.items)
        tail = (" The PDF was replaced; a person needs to look at it (the engine keeps the "
                "untouched original)." if replaced else " Nothing was changed on the PDF.")
        raise StepError(f"The stamp was not added: {why}{'' if why.endswith('.') else '.'}{tail}",
                        "stamp_failed")
    after = sha256(read_doc(config, rel))
    return after, "stamped and read back"


def _rename_new(src: Path, dst: Path, retries: int = 3,
                sleep: Callable[[float], None] = time.sleep) -> None:
    """Move ``src`` to ``dst`` without ever replacing something at ``dst``. On Windows a plain
    rename already refuses an existing target; elsewhere the file is linked at the new name
    (which fails if the name is taken) and the old name is then dropped."""
    for attempt in range(retries):
        try:
            if os.name == "nt":
                os.rename(src, dst)
            else:
                os.link(src, dst)
                os.unlink(src)
            return
        except FileExistsError:
            raise
        except PermissionError:
            if attempt + 1 < retries:
                sleep(0.5 * (attempt + 1))
    raise FileBusyError(str(src))


def require_free(config: Config, dst_rel: str) -> None:
    """Refuse before anything is changed when the target folder is missing or the name taken."""
    dst = full_path(config, dst_rel)
    if not dst.parent.is_dir():
        raise StepError(f"The folder {dst.parent.name} is not there, and AP does not make "
                        "folders here. Nothing was changed.", "no_folder")
    if dst.exists():
        raise StepError(f"A file named {dst.name} is already in {dst.parent.name}. Nothing was "
                        "changed; it is never replaced.", "name_taken")


def _file_state(src: Path, dst: Path, digest: str) -> State:
    try:
        if dst.exists():
            if not src.exists() and sha256(dst.read_bytes()) == digest:
                return PRESENT
            return UNCLEAR
        if src.exists() and sha256(src.read_bytes()) == digest:
            return ABSENT
        return UNCLEAR
    except OSError:
        return UNCLEAR


def move_pdf(config: Config, src_rel: str, dst_rel: str, digest: str, why: str) -> None:
    """Move the PDF, through the ledger. ``digest`` is its sha256 now. The target folder must
    already exist and the name must be free; otherwise ``StepError`` and nothing moved."""
    src, dst = full_path(config, src_rel), full_path(config, dst_rel)
    if not dst.parent.is_dir():
        raise StepError(f"The folder {dst.parent.name} is not there, and AP does not make "
                        "folders here. Nothing was changed.", "no_folder")
    if dst.exists():
        raise StepError(f"A file named {dst.name} is already in {dst.parent.name}. Nothing was "
                        "changed; it is never replaced.", "name_taken")
    ledger = Ledger(agent_store(config))
    action_id = f"app-move-{uuid.uuid4().hex}"
    params = {"src": src_rel, "dst": dst_rel, "sha256": digest, "why": why}

    def do() -> dict[str, str]:
        _rename_new(src, dst)
        return {"to": dst_rel}

    try:
        ledger.run(action_id, MOVE_KIND, params, do, lambda: _file_state(src, dst, digest))
    except (LedgerUnavailableError, LedgerCorruptError, LedgerConflictError):
        raise StepError(_LEDGER_PROBLEM, "ledger") from None
    except ActionBlockedError:
        raise StepError("What is on disk is not what AP expected, so the PDF was left where it "
                        "is. A person needs to look at it.", "blocked") from None
    except ActionNotVerifiedError:
        raise StepError("The PDF was moved but does not check out afterwards. A person needs to "
                        "look at it.", "blocked") from None
    except FileExistsError:
        raise StepError(f"A file named {dst.name} appeared in {dst.parent.name} just now. "
                        "Nothing was changed.", "name_taken") from None
    except FileBusyError:
        raise StepError("The PDF is locked just now (OneDrive syncing?). Nothing was moved; try "
                        "again in a moment.", "busy") from None
    except OSError as exc:
        raise StepError(f"The PDF could not be moved ({type(exc).__name__}). Check where it is "
                        "before trying again.", "blocked") from None


def recover_moves(config: Config) -> int:
    """Finish what a stopped run left in the ledger: a move whose PDF is already at its target is
    closed as done; one whose PDF is still where it started is left (the person confirms again).
    Returns how many were closed. Never moves a file."""
    ledger = Ledger(agent_store(config))
    closed = 0
    for action in ledger.unfinished():
        if action.kind != MOVE_KIND:
            continue
        p = action.params
        try:
            src, dst = full_path(config, p["src"]), full_path(config, p["dst"])
        except StepError:
            continue
        state = _file_state(src, dst, p["sha256"])
        if state != PRESENT:
            continue

        def never() -> dict[str, str]:  # pragma: no cover - the state is PRESENT
            raise AssertionError("recovery must not move")

        ledger.run(action.action_id, MOVE_KIND, p, never, lambda: PRESENT)
        closed += 1
    return closed
