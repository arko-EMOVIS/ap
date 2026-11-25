"""Statuses set by hand (Arko's decision, Decisions 48): a person may put an invoice in any status
(Pending, Ready to Record, Recorded, Paid;
Void has its own Void Invoice, with a reason). The change is written through
``Store.set_status`` with ``by`` = that person and a history note starting "Set by hand", and it
can be undone.

With *Move the PDF too* (the default) the PDF moves to the folder the layout keeps for that
status (``ap.app.layout``): Pending and Ready to Record to the pending folder, Recorded to the
recorded folder, Paid to the paid folder when the layout has one folder for it (a demo folder).
Void, and Paid where paid PDFs go into a vendor's own folder, leave the PDF where it is.

A move is the same safe move Record and Payments use (``filing_ops.move_pdf``): inside the
sandbox root with no link on the way, a rename that cannot overwrite, the ledger written before
and after, under the run lock. The file is moved first and the record changed in one
transaction after; if the record then fails the file is moved back. Undo moves it back
(``record_service.move_back``) and puts the earlier status back.
"""

from __future__ import annotations

import logging
import os
from datetime import date
from pathlib import Path
from typing import Any

from ap.app import filing_ops
from ap.app.filing_ops import StepError
from ap.app.layout import FolderLayout, MissingFolder, layout_of
from ap.app.record_service import Refused, _document, _invoice, move_back
from ap.config import Config
from ap.io.run_lock import RunLockedError, run_lock
from ap.io.store import Store
from ap.record import DocumentFields, Invoice, Status

log = logging.getLogger(__name__)

AREA = "edit"
KIND = "status_by_hand"
HAND = "Set by hand"
UNDONE = "Set by hand undone"
NOTE_MAX = 500


def parse_status(value: Any) -> Status:
    text = str(value or "").strip()
    for s in Status:
        if text.casefold() == s.value.casefold():
            return s
    raise Refused("Choose Pending, Ready to Record, Recorded, Paid or Void.", "invalid_input")


def parse_note(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or len(value) > NOTE_MAX:
        raise Refused(f"The note can be up to {NOTE_MAX} characters.", "invalid_input")
    return " ".join(value.split()) or None


def history_note(note: str | None) -> str:
    return f"{HAND}: {note}" if note else HAND


def target_dir(layout: FolderLayout, inv: Invoice, status: Status, today: date) -> Path | None:
    """The folder the layout keeps for ``status``, or None when the PDF stays where it is."""
    if status in (Status.PENDING, Status.READY):
        return layout.pending_dir(inv.company)
    if status == Status.RECORDED:
        return layout.recorded_dir(inv.company)
    if status == Status.PAID and not layout.needs_vendor_folder:
        return layout.paid_dir(inv.company, None, today)
    return None


def _same(a: Path, b: Path) -> bool:
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def _latest(store: Store, invoice_id: int) -> dict[str, Any] | None:
    found = store.records(AREA, KIND, key=str(invoice_id))
    return found[-1].data if found else None


def set_status_by_hand(
    store: Store, config: Config | None, invoice_id: int, status: Any, note: Any, move: Any,
    by: str, today: date,
) -> dict[str, Any]:
    """Set the status a person chose; move the PDF too when asked and the layout has a folder
    for it. Returns ``{status, moved_to}`` (``moved_to`` is the folder name, or None)."""
    new = parse_status(status)
    if new == Status.VOID:
        raise Refused("To void an invoice use Void Invoice on its page: it asks for a reason "
                      "and, for a recorded or paid invoice, that you know SAP is not changed.",
                      "use_void")
    text = parse_note(note)
    if not isinstance(move, bool):
        raise Refused("That move value is not valid.", "invalid_input")
    inv = _invoice(store, invoice_id)
    if inv.status == new:
        raise Refused(f"This invoice is already {new.value}.", "already")
    hist = history_note(text)
    data: dict[str, Any] = {"state": "set", "from_status": inv.status.value,
                            "to_status": new.value, "note": text, "moved": False}
    target = None
    if move and config is not None:
        try:
            target = target_dir(layout_of(config), inv, new, today)
        except MissingFolder as exc:
            raise Refused(f"{exc} Untick Move the PDF Too to change only the status.",
                          "no_folder") from None
    if target is not None:
        doc = _document(inv)
        if not _same(filing_ops.full_path(config, doc.path).parent, target):
            try:
                with run_lock(config.agent_state_dir):
                    return _set_and_move(store, config, inv, doc, new, hist, data, target, by)
            except RunLockedError as exc:
                raise Refused(str(exc), "locked") from None
            except StepError as exc:
                raise Refused(str(exc), exc.code) from None
    with store.transaction():
        store.set_status(inv.id, new, by=by, note=hist)
        store.add_record(AREA, KIND, str(inv.id), data, by=by, invoice_id=inv.id, note=hist)
    return {"status": new.value, "moved_to": None}


def _set_and_move(store: Store, config: Config, inv: Invoice, doc: Any, new: Status, hist: str,
                  data: dict[str, Any], target: Path, by: str) -> dict[str, Any]:
    filing_ops.recover_moves(config)
    name = doc.path.rsplit("/", 1)[-1]
    dst_rel = filing_ops.rel_path(config, target / name)
    filing_ops.require_free(config, dst_rel)  # the folder is there and the name free
    raw = filing_ops.read_doc(config, doc.path)
    sha = filing_ops.sha256(raw)
    if doc.sha256 and sha != doc.sha256:
        raise StepError("The PDF has changed since AP last saw it, so it was not moved. Open it "
                        "from the invoice page and check it; nothing was changed.", "changed")
    filing_ops.move_pdf(config, doc.path, dst_rel, sha, f"status set by hand: {new.value}")
    moved = {**data, "moved": True, "from_path": doc.path, "to_path": dst_rel,
             "after_sha": sha}
    note = f"{hist}; the PDF was moved to {target.name}"
    try:
        with store.transaction():
            store.replace_document(inv.id, DocumentFields(path=dst_rel, sha256=sha,
                                                          size=len(raw)), by=by, note=note)
            store.set_status(inv.id, new, by=by, note=hist)
            store.add_record(AREA, KIND, str(inv.id), moved, by=by, invoice_id=inv.id, note=note)
    except Exception:
        log.exception("status by hand for invoice %s: the record was not saved", inv.id)
        try:
            filing_ops.move_pdf(config, dst_rel, doc.path, sha, "status by hand not saved")
        except StepError as back:
            raise StepError("The status could not be saved, and the PDF could not be put back: "
                            f"it is now at {dst_rel}. {back}", "unfinished") from None
        raise StepError("The status could not be saved, so the PDF was put back. Nothing was "
                        "changed.", "failed") from None
    return {"status": new.value, "moved_to": target.name}


def undo_status_by_hand(store: Store, config: Config | None, invoice_id: int,
                        by: str) -> dict[str, Any]:
    """Put back the status (and the PDF) the last status-by-hand changed. Refused when the
    invoice or its PDF has moved on since."""
    inv = _invoice(store, invoice_id)
    state = _latest(store, invoice_id)
    if not state or state.get("state") != "set":
        raise Refused("There is no status set by hand to undo for this invoice.",
                      "nothing_to_undo")
    if inv.status.value != state["to_status"]:
        raise Refused(f"This invoice is {inv.status.value} now, so the status set by hand can "
                      "no longer be undone here.", "moved_on")
    back_to = Status(state["from_status"])
    if not state.get("moved"):
        with store.transaction():
            store.set_status(inv.id, back_to, by=by, note=UNDONE)
            store.add_record(AREA, KIND, str(inv.id), {**state, "state": "undone"}, by=by,
                             invoice_id=inv.id, note=UNDONE)
        return {"status": back_to.value, "moved_to": None}
    if config is None:
        raise Refused("There are no folders set up, so the PDF cannot be moved back.",
                      "no_config")
    doc = _document(inv)
    if doc.path != state["to_path"] or doc.sha256 != state["after_sha"]:
        raise Refused("The PDF was changed or moved after the status was set, so AP will not "
                      "move it back by itself.", "changed_since")
    try:
        with run_lock(config.agent_state_dir):
            filing_ops.recover_moves(config)
            move_back(config, state, f"undo status set by hand: {state['to_status']}")
            full = filing_ops.full_path(config, state["from_path"])
            note = f"{UNDONE}; the PDF is back in {full.parent.name}"
            try:
                with store.transaction():
                    store.replace_document(inv.id, DocumentFields(
                        path=state["from_path"], sha256=state["after_sha"],
                        size=full.stat().st_size), by=by, note=note)
                    store.set_status(inv.id, back_to, by=by, note=UNDONE)
                    store.add_record(AREA, KIND, str(inv.id), {**state, "state": "undone"},
                                     by=by, invoice_id=inv.id, note=note)
            except Exception:
                log.exception("undoing a status by hand for invoice %s: the PDF is back but the "
                              "record was not saved", inv.id)
                raise StepError("The PDF is back, but saving the record failed. Nothing is "
                                "lost: press Undo again to finish.", "unfinished") from None
    except RunLockedError as exc:
        raise Refused(str(exc), "locked") from None
    except StepError as exc:
        raise Refused(str(exc), exc.code) from None
    return {"status": back_to.value, "moved_to": full.parent.name}
