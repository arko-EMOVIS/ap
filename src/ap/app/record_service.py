"""Record in SAP (AP_Plan.md section 7, AP_Design.md 5.5): the Ready list, the copy boxes, edits,
GL lines, Confirm Recorded, Undo and the batch of SAP's posted list.

Plain functions over a ``Store`` and a ``Config`` that return JSON-safe dicts (money as exact
text, dates as ISO text). The bridge (``ap.app.api_record``) only validates and calls them.

The one thing that makes an invoice Recorded is a person's confirm with the SAP number they
typed (hard rule 8). Confirm does, in this order, and stops with a sentence at the first thing
that is not right, leaving everything as it was (or finishable by confirming again):

1. keep an untouched copy of the PDF in ``<automation>/AP App/Originals``;
2. stamp it with the engine (checked before and after);
3. move it to the company's ``2 Awaiting Payment`` (ledger before and after);
4. in ONE store transaction: SAP Doc #, Recorder, Date Recorded, the PDF's new path and sha,
   status Recorded, and the undo note.

A stop between steps 2 and 4 is safe: confirming again sees the stamp (or the PDF already in
Awaiting Payment) and carries on from there instead of doing it twice.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from ap.app import filing_ops, services
from ap.app.filing_ops import StepError
from ap.app.record_rules import Format, SapEntryRules, load_sap_entry
from ap.config import Config
from ap.io.run_lock import RunLockedError, run_lock
from ap.io.store import PROGRAM, NotFoundError, Store, StoreError
from ap.record import DocumentFields, FlagCode, FlagFields, Invoice, LineFields, Status
from ap.rules import load_companies, load_export_rules

log = logging.getLogger(__name__)

AREA = "record"
SAP_DOC_RE = re.compile(r"\d{10}")
CENT = Decimal("0.01")
EDIT_NOTE = "Edited on the Record Invoice page"
MATCHED, PENDING = "Matched", "Pending Match"
UNEXPECTED = ("AP stopped on this invoice because something unexpected happened. Check where its "
              "PDF is before trying again; nothing further was done.")
NO_EXPORT_HINT = ("No Vendor Items export is loaded, so every recorded invoice reads "
                  "Pending Match. Load one in SAP Data.")


class Refused(Exception):
    """A request AP will not carry out; the message is the sentence shown."""

    def __init__(self, message: str, code: str = "refused") -> None:
        super().__init__(message)
        self.code = code


# -- small helpers --------------------------------------------------------------------------

def money_text(value: Decimal | None) -> str | None:
    return None if value is None else format(value, "f")


def copy_money(value: Decimal | None) -> str:
    """As typed into SAP: ``1,234.56``, no currency sign (a credit memo is copied unsigned)."""
    return "" if value is None else f"{abs(value):,.2f}"


def copy_date(value: date | None) -> str:
    return "" if value is None else f"{value:%m/%d/%Y}"


def parse_money(text: Any, *, required: bool) -> Decimal | None:
    raw = "" if text is None else str(text).strip().replace(",", "").replace("$", "")
    if not raw:
        if required:
            raise Refused("An amount is needed.", "invalid_input")
        return None
    if raw.startswith("(") and raw.endswith(")"):
        raw = "-" + raw[1:-1]
    try:
        value = Decimal(raw)
    except InvalidOperation:
        raise Refused("That amount is not a number.", "invalid_input") from None
    if not value.is_finite() or value != value.quantize(CENT):
        raise Refused("An amount has at most two decimal places.", "invalid_input")
    return value


def parse_day(text: Any) -> date:
    """A date as ISO text or as typed, MM/DD/YYYY."""
    raw = str(text).strip()
    try:
        if re.fullmatch(r"\d{1,2}/\d{1,2}/\d{4}", raw):
            return datetime.strptime(raw, "%m/%d/%Y").date()
        return date.fromisoformat(raw)
    except ValueError:
        raise Refused("That date is not valid. Use MM/DD/YYYY.", "invalid_input") from None


def check_number(number: str, prefix: str, kind: str) -> str | None:
    """None when fine; a warning sentence when it is 10 digits but does not start ``prefix``.
    Raises ``Refused`` when it is not 10 digits at all."""
    if not SAP_DOC_RE.fullmatch(number):
        raise Refused(f"A SAP {kind} number is 10 digits, for example {prefix}000758.",
                      "invalid_number")
    if not number.startswith(prefix):
        return (f"This number does not start with {prefix}, which is how SAP {kind} numbers "
                "usually begin.")
    return None


def vendor_text(inv: Invoice, rules: SapEntryRules) -> str:
    return rules.text.template.format(vendor=inv.vendor_name or "Unknown Vendor",
                                      number=inv.invoice_number or "No Number")


def _invoice(store: Store, invoice_id: int) -> Invoice:
    try:
        return store.get_invoice(invoice_id)
    except NotFoundError:
        raise Refused("There is no invoice with that id.", "not_found") from None


# -- the Vendor Items export: Matched / Pending Match -------------------------------------

def vendor_items_state(config: Config | None) -> tuple[set[tuple[str, str]], bool]:
    """(the (company, SAP document number) pairs the Vendor Items export shows, whether any
    export file is loaded). Read only; a missing or unreadable export is simply "not loaded"."""
    if config is None:
        return set(), False
    try:
        from ap.io.export_files import load_vendor_items

        items = load_vendor_items(config.sap_exports_dir, load_export_rules(), load_companies())
    except Exception:
        log.exception("the Vendor Items export could not be read")
        return set(), False
    return {(i.company, i.document_number) for i in items.items}, bool(items.files)


def sap_status(inv: Invoice, posted: set[tuple[str, str]]) -> str | None:
    if not inv.sap_doc:
        return None
    return MATCHED if (inv.company or "", inv.sap_doc) in posted else PENDING


# -- the list -------------------------------------------------------------------------------

def waiting_since(inv: Invoice) -> date | None:
    return inv.date_received


def ready_list(store: Store, today: date, user: str = "") -> dict[str, Any]:
    labels = services.company_labels()
    rows = [services.invoice_row(i, today, labels)
            for i in sorted(store.list_invoices(statuses=[Status.READY]),
                            key=lambda i: (i.date_received or date.max, i.id))]
    return {"invoices": rows, "user": user, "today": today.isoformat()}


def next_label(store: Store, invoice_id: int | None) -> str | None:
    if invoice_id is None:
        return None
    inv = store.get_invoice(invoice_id)
    return f"{inv.vendor_name or 'Unknown Vendor'} Inv. {inv.invoice_number or 'No Number'}"


def next_ready_id(store: Store, after: int | None = None) -> int | None:
    """The next Ready invoice, oldest first, other than ``after``."""
    ready = sorted(store.list_invoices(statuses=[Status.READY]),
                   key=lambda i: (i.date_received or date.max, i.id))
    ids = [i.id for i in ready if i.id != after]
    if after is not None:
        order = [i.id for i in ready]
        if after in order:
            later = [i for i in order[order.index(after) + 1:]]
            if later:
                return later[0]
    return ids[0] if ids else None


# -- the entry: copy boxes, PO lines, GL lines --------------------------------------------

def _box_value(inv: Invoice, source: str, rules: SapEntryRules) -> Any:
    return vendor_text(inv, rules) if source == "text" else getattr(inv, source, None)


def _format(value: Any, fmt: Format) -> tuple[str | None, str]:
    """(the exact value as text for editing, what is copied)."""
    if value is None or value == "":
        return None, ""
    if fmt == "money":
        return money_text(value), copy_money(value)
    if fmt == "date":
        return value.isoformat(), copy_date(value)
    return str(value), str(value)


def po_lines(inv: Invoice) -> list[dict[str, Any]]:
    """The PO rows: the invoice's lines with a PO, or its one PO from the PR/PO cell. The PO
    item number is not in the record yet, so ``item`` is None (shown as not known)."""
    rows = []
    for ln in inv.lines:
        if ln.po:
            rows.append({"line_no": ln.line_no, "po": ln.po, "item": None,
                         "amount": money_text(ln.amount),
                         "copy_amount": copy_money(ln.amount) if ln.amount is not None else "",
                         "requestor": ln.requestor, "synthetic": False})
    if not rows and inv.pr_po and re.fullmatch(r"45\d{8}", inv.pr_po.strip()):
        rows.append({"line_no": 1, "po": inv.pr_po.strip(), "item": None,
                     "amount": money_text(inv.amount), "copy_amount": copy_money(inv.amount),
                     "requestor": inv.requestor, "synthetic": True})
    return rows


def default_gl_lines(inv: Invoice, rules: SapEntryRules) -> list[dict[str, Any]]:
    return [{"gl": inv.gl or "", "amount": money_text(inv.amount) or "",
             "text": vendor_text(inv, rules), "cost_center": inv.cost_center or "",
             "assignment": "", "tax": ""}]


def gl_lines(store: Store, inv: Invoice, rules: SapEntryRules) -> tuple[list[dict[str, Any]], bool]:
    """(the GL lines, whether a person has saved them). Kept as the screen's own records."""
    saved = store.records(AREA, "gl_lines", key=str(inv.id))
    if saved and saved[-1].data.get("lines"):
        return [dict(x) for x in saved[-1].data["lines"]], True
    return default_gl_lines(inv, rules), False


def gl_totals(lines: Iterable[dict[str, Any]], total: Decimal | None) -> dict[str, Any]:
    allocated = Decimal(0)
    for ln in lines:
        try:
            allocated += Decimal(str(ln.get("amount") or "0"))
        except InvalidOperation:
            pass
    left = (total or Decimal(0)) - allocated
    return {"total": money_text(total), "allocated": money_text(allocated),
            "left": money_text(left), "adds_up": total is not None and left == 0}


def entry(store: Store, config: Config | None, invoice_id: int, today: date,
          user: str) -> dict[str, Any]:
    rules = load_sap_entry()
    inv = _invoice(store, invoice_id)
    boxes = []
    for n, box in enumerate(rules.box, start=1):
        value, copy = _format(_box_value(inv, box.source, rules), box.format)
        boxes.append({"n": n, "key": box.key, "label": box.label, "value": value,
                      "copy": copy, "format": box.format, "field": box.edit,
                      "editable": box.edit is not None,
                      "makes_pending": box.edit in GR_FIELDS})
    po = po_lines(inv)
    mode = "po" if po else "gl"
    out: dict[str, Any] = {
        "invoice": services.invoice_row(inv, today, services.company_labels()),
        "documents": [{"doc_id": services.doc_id(inv.id, d), "name": d.path.rsplit("/", 1)[-1]}
                      for d in inv.documents],
        "boxes": boxes, "mode": mode, "po_lines": po, "credit": bool(inv.amount and inv.amount < 0),
        "can_record": inv.status == Status.READY and bool(inv.documents),
        "recorder": user, "date_recorded": today.isoformat(),
        "next_id": next_ready_id(store, inv.id),
        "next_label": next_label(store, next_ready_id(store, inv.id)),
        "gl_columns": [{"key": c.key, "label": c.label, "format": c.format}
                       for c in rules.gl_column],
        "po_copy": list(rules.po_lines.boxes),
    }
    if not inv.documents:
        out["problem"] = "This invoice has no PDF filed, so it cannot be recorded here."
    elif inv.status != Status.READY:
        out["problem"] = f"This invoice is {inv.status.value}, not Ready to Record."
    if mode == "gl":
        lines, saved = gl_lines(store, inv, rules)
        out["gl_lines"] = lines
        out["gl_saved"] = saved
        out["gl_totals"] = gl_totals(lines, inv.amount)
    if inv.sap_doc:
        posted, loaded = vendor_items_state(config)
        out["sap_status"] = sap_status(inv, posted)
        out["sap_doc"] = inv.sap_doc
        out["vendor_items_loaded"] = loaded
    return out


# -- edits ----------------------------------------------------------------------------------

_MONEY_FIELDS = {"amount", "tax"}
# What the GR calculation depends on: change one on a Ready invoice and it is Ready no more
# (hard rule 4: only the calculation sets Ready). The PO lines count too.
GR_FIELDS = ("amount", "company", "vendor_id", "currency")
PENDING_NOTE = "Changed after it was Ready; load today's exports to work out GR again"


def gr_snapshot(inv: Invoice) -> dict[str, Any]:
    """The values the GR depends on, as text, to compare later."""
    return {
        "fields": {f: (None if getattr(inv, f) is None else str(getattr(inv, f)))
                   for f in GR_FIELDS},
        "lines": [[ln.po, money_text(ln.amount)] for ln in inv.lines if ln.po],
        "pr_po": inv.pr_po,
    }


def make_pending(store: Store, invoice_id: int, user: str) -> None:
    """Pending, by the program, with a flag that says why. Call inside the caller's
    transaction so the change and its consequence are saved together."""
    inv = store.get_invoice(invoice_id)
    flags = [FlagFields(code=f.code, note=f.note, manual=f.manual) for f in inv.flags]
    flag = FlagFields(code=FlagCode.NO_GR, note=PENDING_NOTE)
    if flag not in flags:
        flags.append(flag)
    store.set_flags(invoice_id, flags, by=PROGRAM, note=PENDING_NOTE)
    store.set_status(invoice_id, Status.PENDING, by=PROGRAM, note=PENDING_NOTE)


def edit_field(store: Store, invoice_id: int, field: str, value: Any, user: str) -> None:
    rules = load_sap_entry()
    if field not in {b.edit for b in rules.box if b.edit}:
        raise Refused("That value cannot be edited here.", "invalid_input")
    inv = _invoice(store, invoice_id)
    if inv.status != Status.READY:
        raise Refused("Only an invoice that is Ready to Record can be edited here. Use the "
                      "invoice page for the others.", "not_ready")
    text = "" if value is None else str(value).strip()
    new: Any
    if field in _MONEY_FIELDS:
        new = parse_money(text, required=field == "amount")
    elif field == "invoice_date":
        new = parse_day(text)
    elif field == "company":
        if text not in {c.code for c in load_companies().company}:
            raise Refused("That is not one of the company codes (1279, 1280, 1320, 1391).",
                          "invalid_input")
        new = text
    elif field in ("vendor_id", "invoice_number", "currency"):
        if not text:
            if field == "currency":
                raise Refused("A currency is needed.", "invalid_input")
            raise Refused("This value cannot be left empty.", "invalid_input")
        if len(text) > 40:
            raise Refused("That is too long.", "invalid_input")
        new = text.upper() if field == "currency" else text
    else:  # pragma: no cover - the rules only name the fields above
        raise Refused("That value cannot be edited here.", "invalid_input")
    try:
        with store.transaction():
            after = store.update_invoice(invoice_id, {field: new}, by=user, note=EDIT_NOTE)
            if field in GR_FIELDS and getattr(after, field) != getattr(inv, field):
                make_pending(store, invoice_id, user)
    except StoreError as exc:
        raise Refused(str(exc), "invalid_input") from None


def edit_po_line(store: Store, invoice_id: int, line_no: int, po: str, amount: Any,
                 user: str) -> None:
    inv = _invoice(store, invoice_id)
    if inv.status != Status.READY:
        raise Refused("Only an invoice that is Ready to Record can be edited here.", "not_ready")
    po = (po or "").strip()
    if not re.fullmatch(r"\d{10}", po):
        raise Refused("A PO number is 10 digits.", "invalid_input")
    new_amount = parse_money(amount, required=True)
    lines = [LineFields(**{k: v for k, v in ln.model_dump().items() if k not in ("id", "line_no")})
             for ln in inv.lines]
    if not lines:  # the invoice's one PO came from the PR/PO cell: make it a real line
        lines = [LineFields(po=po, amount=new_amount, requestor=inv.requestor, gl=inv.gl,
                            cost_center=inv.cost_center)]
    elif not 1 <= line_no <= len(inv.lines):
        raise Refused("There is no such PO line.", "invalid_input")
    else:
        lines[line_no - 1] = lines[line_no - 1].model_copy(update={"po": po, "amount": new_amount})
    before = [(r["po"], r["amount"]) for r in po_lines(inv)]
    try:
        with store.transaction():
            after = store.set_lines(invoice_id, lines, by=user, note=EDIT_NOTE)
            if [(r["po"], r["amount"]) for r in po_lines(after)] != before:
                make_pending(store, invoice_id, user)
    except StoreError as exc:
        raise Refused(str(exc), "invalid_input") from None


_GL_KEYS = ("gl", "amount", "text", "cost_center", "assignment", "tax")


def save_gl_lines(store: Store, invoice_id: int, lines: Any, user: str) -> None:
    """Keep the GL lines (the screen's own record; each save is a new entry, none is lost)."""
    inv = _invoice(store, invoice_id)
    if inv.status != Status.READY:
        raise Refused("Only an invoice that is Ready to Record can be edited here.", "not_ready")
    if not isinstance(lines, list) or not 1 <= len(lines) <= 50:
        raise Refused("An invoice needs between 1 and 50 GL lines.", "invalid_input")
    clean = []
    for ln in lines:
        if not isinstance(ln, dict):
            raise Refused("A GL line is not valid.", "invalid_input")
        item = {k: ("" if ln.get(k) is None else str(ln.get(k)).strip()) for k in _GL_KEYS}
        if any(len(v) > 80 for v in item.values()):
            raise Refused("A GL line value is too long.", "invalid_input")
        amount = parse_money(item["amount"], required=False)
        tax = parse_money(item["tax"], required=False)
        item["amount"] = money_text(amount) or ""
        item["tax"] = money_text(tax) or ""
        clean.append(item)
    store.add_record(AREA, "gl_lines", str(invoice_id), {"lines": clean}, by=user,
                     invoice_id=invoice_id, note="GL lines saved")


def gl_ready_to_copy(store: Store, inv: Invoice) -> bool:
    lines, _ = gl_lines(store, inv, load_sap_entry())
    return bool(gl_totals(lines, inv.amount)["adds_up"])


# -- Confirm Recorded -----------------------------------------------------------------------

def awaiting_folder(config: Config, company: str) -> Path:
    """The company's Awaiting Payment folder as it is on disk now (the new name, else the old
    one); never made here."""
    from ap.app.demo import layout

    rules = load_companies()
    ap = config.sandbox_root / rules.by_code(company).folder / rules.folders.ap
    for name in (layout.AWAITING_PAYMENT, rules.folders.awaiting_payment):
        if (ap / name).is_dir():
            return config.guard(ap / name)
    raise Refused("This company's Awaiting Payment folder is not there, and AP does not make "
                  "folders here.", "no_folder")


def _recorded_state(store: Store, invoice_id: int) -> dict[str, Any] | None:
    found = store.records(AREA, "recorded", key=str(invoice_id))
    return found[-1].data if found else None


def move_back(config: Config, state: dict[str, Any], why: str) -> None:
    """Move the PDF from ``to_path`` back to ``from_path``; when a stopped Undo already did,
    (the PDF is at ``from_path`` with the expected bytes and ``to_path`` is free) carry on."""
    to_full = filing_ops.full_path(config, state["to_path"])
    from_full = filing_ops.full_path(config, state["from_path"])
    if to_full.exists():
        data = filing_ops.read_doc(config, state["to_path"])
        if filing_ops.sha256(data) != state["after_sha"]:
            raise StepError("The PDF on disk is not the one AP filed, so it was left where it "
                            "is.", "changed_since")
        filing_ops.move_pdf(config, state["to_path"], state["from_path"], state["after_sha"], why)
    elif from_full.exists():
        data = filing_ops.read_doc(config, state["from_path"])
        if filing_ops.sha256(data) != state["after_sha"]:
            raise StepError("A different file is where the PDF was filed from. Nothing was "
                            "changed; check it by hand.", "name_taken")
    else:
        raise StepError("The PDF is not where AP last saw it. Nothing was changed.", "missing")


def _document(inv: Invoice) -> Any:
    if len(inv.documents) != 1:
        raise Refused("This invoice has no PDF, or more than one, so AP will not choose between "
                      "them. Fix it on the invoice page.", "no_document")
    return inv.documents[0]


def confirm_recorded(
    store: Store, config: Config, invoice_id: int, sap_doc: Any, recorder: Any,
    date_recorded: Any, user: str, accept_warning: bool = False,
) -> dict[str, Any]:
    """Record the invoice under the SAP number a person typed. Returns what was done."""
    number = str(sap_doc or "").strip()
    warning = check_number(number, "5500", "document")
    who = str(recorder or "").strip()
    if not who or len(who) > 80:
        raise Refused("Recorder is needed.", "invalid_input")
    recorded_on = parse_day(date_recorded)
    inv = _invoice(store, invoice_id)
    if inv.status != Status.READY:
        raise Refused(f"This invoice is {inv.status.value}, not Ready to Record.", "not_ready")
    if not inv.company:
        raise Refused("This invoice has no company, so AP cannot tell where its PDF goes.",
                      "invalid_input")
    # SAP numbers are unique per company code (Claude's reading), not across companies
    clash = [o for o in store.list_invoices()
             if o.id != inv.id and o.sap_doc == number and o.company == inv.company]
    if clash:
        raise Refused(f"SAP {number} is already on another invoice "
                      f"({clash[0].vendor_name or 'no vendor'} Inv. {clash[0].invoice_number}).",
                      "duplicate_number")
    if warning and not accept_warning:
        raise Refused(warning + " Check it, then confirm again to use it anyway.", "warning")
    doc = _document(inv)
    try:
        with run_lock(config.agent_state_dir):
            return _do_record(store, config, inv, doc, number, who, recorded_on, user, warning)
    except RunLockedError as exc:
        raise Refused(str(exc), "locked") from None
    except StepError as exc:
        raise Refused(str(exc), exc.code) from None


def _do_record(store, config, inv, doc, number, who, recorded_on, user, warning) -> dict[str, Any]:
    filing_ops.recover_moves(config)
    target_dir = awaiting_folder(config, inv.company)
    name = doc.path.rsplit("/", 1)[-1]
    dst_rel = filing_ops.rel_path(config, target_dir / name)
    src_full = filing_ops.full_path(config, doc.path)
    prior = {"sap_doc": inv.sap_doc, "recorder": inv.recorder,
             "date_recorded": inv.date_recorded.isoformat() if inv.date_recorded else None}
    notes = []
    original_kept = None
    if src_full.exists():
        filing_ops.require_free(config, dst_rel)  # before anything is changed
        data = filing_ops.read_doc(config, doc.path)
        before = filing_ops.sha256(data)
        filing_ops.refuse_other_number(data, number, None)  # whatever the number looks like
        stamp_info = _stamp_of(data)
        if doc.sha256 and before != doc.sha256 and stamp_info != number:
            raise StepError("The PDF has changed since it was filed. Open it from the invoice "
                            "page and check it first; nothing was changed.", "changed")
        original_kept = filing_ops.keep_original(config, data)
        if filing_ops.can_stamp(number, None):
            after, what = filing_ops.stamp_pdf(
                config, doc.path, sap_doc=number, sap_payment=None, company=inv.company,
                tracker_row=inv.source_row or inv.id, subject=name)
            stamped = True
            notes.append(f"PDF {what}")
        else:
            after, stamped = before, False
            notes.append("PDF not stamped: the stamp only takes 5500 numbers; stamp it by hand")
        filing_ops.move_pdf(config, doc.path, dst_rel, after, f"recorded {number}")
        moved_from = doc.path
    elif filing_ops.full_path(config, dst_rel).exists():
        # a stopped confirm: the PDF is already in Awaiting Payment; carry on from there
        data = filing_ops.read_doc(config, dst_rel)
        after = filing_ops.sha256(data)
        filing_ops.refuse_other_number(data, number, None)
        stamped = _stamp_of(data) == number
        # only this invoice's own file is adopted: the stamp shows this number, or (a number
        # the engine does not stamp) the bytes are the ones stored for this invoice
        if not (stamped if filing_ops.can_stamp(number, None) else after == doc.sha256):
            raise StepError("A file with this name is already in Awaiting Payment but it is not "
                            "this invoice's PDF. Nothing was changed; check it by hand.",
                            "name_taken")
        moved_from = doc.path
        notes.append("finished a confirm that had stopped halfway")
    else:
        raise StepError("The PDF is not where AP last saw it. Nothing was changed.", "missing")

    note = "Recorded on confirm; " + "; ".join(notes)
    new_doc = DocumentFields(path=dst_rel, sha256=after,
                             size=filing_ops.full_path(config, dst_rel).stat().st_size)
    try:
        with store.transaction():
            store.update_invoice(inv.id, {"sap_doc": number, "recorder": who,
                                          "date_recorded": recorded_on}, by=user, note=note)
            store.replace_document(inv.id, new_doc, by=user, note=note)
            store.set_status(inv.id, Status.RECORDED, by=user,
                             note="Confirmed by a person with the SAP number they typed")
            store.add_record(AREA, "recorded", str(inv.id), {
                "state": "recorded", "from_path": moved_from, "to_path": dst_rel,
                "before_sha": inv.documents[0].sha256, "after_sha": after,
                "original": original_kept, "stamped": stamped, "prior": prior,
                "gr": gr_snapshot(inv),
                "set": {"sap_doc": number, "recorder": who,
                        "date_recorded": recorded_on.isoformat()},
            }, by=user, invoice_id=inv.id, note=note)
    except Exception:
        log.exception("recording invoice %s: the PDF is in Awaiting Payment but the record was "
                      "not saved", inv.id)
        raise StepError(
            "The PDF was stamped and moved, but saving the record failed. Nothing is lost: "
            "confirm again to finish.", "unfinished") from None
    nxt = next_ready_id(store, inv.id)
    return {"sap_doc": number, "stamped": stamped, "moved_to": target_dir.name,
            "warning": warning, "next_id": nxt, "next_label": next_label(store, nxt)}


def _stamp_of(data: bytes) -> str | None:
    from ap.stamp import read_stamp

    info = read_stamp(data)
    return info.sap_doc if info.readable else None


# -- Undo -----------------------------------------------------------------------------------

def undo_recorded(store: Store, config: Config, invoice_id: int, user: str) -> dict[str, Any]:
    """Put the record back as it was (status, fields) and move the PDF back. The stamp itself
    cannot be removed without overwriting the file, so it stays on the PDF, the untouched
    original stays in ``AP App/Originals``, and the history says so."""
    inv = _invoice(store, invoice_id)
    state = _recorded_state(store, invoice_id)
    if not state or state.get("state") != "recorded":
        raise Refused("There is nothing to undo for this invoice.", "nothing_to_undo")
    if inv.status != Status.RECORDED:
        raise Refused(f"This invoice is {inv.status.value} now, so recording can no longer be "
                      "undone here.", "moved_on")
    set_ = state["set"]
    if (inv.sap_doc, inv.recorder, inv.date_recorded.isoformat() if inv.date_recorded else None
            ) != (set_["sap_doc"], set_["recorder"], set_["date_recorded"]):
        raise Refused("The SAP number, recorder or date was changed after recording, so AP will "
                      "not undo it by itself. Correct it on the invoice page.", "changed_since")
    doc = _document(inv)
    if doc.path != state["to_path"] or doc.sha256 != state["after_sha"]:
        raise Refused("The PDF was changed or moved after recording, so AP will not move it "
                      "back by itself.", "changed_since")
    changed = False
    try:
        with run_lock(config.agent_state_dir):
            filing_ops.recover_moves(config)
            move_back(config, state, f"undo recording {set_['sap_doc']}")
            back = DocumentFields(
                path=state["from_path"], sha256=state["after_sha"],
                size=filing_ops.full_path(config, state["from_path"]).stat().st_size)
            changed = state.get("gr") is not None and gr_snapshot(inv) != state["gr"]
            note = ("Recording undone; the PDF is back in To Record. The stamp stays on the PDF "
                    "(it cannot be removed without overwriting the file); the untouched original "
                    "is kept in AP App/Originals.")
            try:
                with store.transaction():
                    store.update_invoice(inv.id, state["prior"], by=user, note=note)
                    store.replace_document(inv.id, back, by=user, note=note)
                    if changed:  # something the GR depends on changed while it was Recorded
                        make_pending(store, inv.id, user)
                    else:
                        store.set_status(inv.id, Status.READY, by=PROGRAM, note=note)
                    store.add_record(AREA, "recorded", str(inv.id),
                                     {**state, "state": "undone"}, by=user, invoice_id=inv.id,
                                     note=note)
            except Exception:
                log.exception("undoing the recording of invoice %s: the PDF is back but the "
                              "record was not saved", inv.id)
                raise StepError("The PDF is back in To Record, but saving the record failed. "
                                "Nothing is lost: press Undo again to finish.",
                                "unfinished") from None
    except RunLockedError as exc:
        raise Refused(str(exc), "locked") from None
    except StepError as exc:
        raise Refused(str(exc), exc.code) from None
    return {"undone": True, "stamp_stays": bool(state.get("stamped")), "pending": changed}


# -- the batch ------------------------------------------------------------------------------

_LINE = re.compile(
    r"^\s*(?P<doc>\d{10})\s+(?P<type>[A-Za-z]{2})\s+(?P<date>\d{1,2}/\d{1,2}/\d{4})\s+"
    r"(?P<vendor>.+?)\s+Inv\.?\s+(?P<number>\S.*?)\s*$", re.IGNORECASE)


def _vendor_key(name: str | None) -> str:
    return re.sub(r"[\W_]+", "", (name or "").casefold())


def pair_batch(store: Store, text: Any) -> dict[str, Any]:
    """Pair each line of SAP's posted list with a Ready invoice by vendor and invoice number
    (vendor tolerant to case, spacing and punctuation; the number exact). Nothing is guessed:
    a line with no single clear invoice is listed with the reason."""
    raw = str(text or "")
    if len(raw) > 200_000:
        raise Refused("That list is too long to paste in one go.", "invalid_input")
    ready = store.list_invoices(statuses=[Status.READY])
    others = store.list_invoices(statuses=[Status.RECORDED, Status.PAID])
    in_use = {(i.company, i.sap_doc): i for i in others if i.sap_doc}  # unique per company
    rows: list[dict[str, Any]] = []
    for n, line in enumerate((x for x in raw.splitlines() if x.strip()), start=1):
        m = _LINE.match(line)
        row: dict[str, Any] = {"n": n, "line": line.strip()[:300], "sap_doc": None, "date": None,
                               "text": None, "invoice_id": None, "company": None,
                               "status": "not_read",
                               "detail": "This line does not look like SAP's list "
                               "(number, type, date, vendor, Inv., invoice number).",
                               "warning": None}
        if m:
            vendor, number = m["vendor"].strip(), m["number"].strip()
            row.update(sap_doc=m["doc"], date=m["date"], text=f"{vendor} Inv. {number}")
            if not m["doc"].startswith("5500"):
                row["warning"] = "The number does not start with 5500."
            hits = [i for i in ready if _vendor_key(i.vendor_name) == _vendor_key(vendor)
                    and (i.invoice_number or "").strip() == number]
            if len(hits) == 1 and (hits[0].company, m["doc"]) in in_use:
                o = in_use[(hits[0].company, m["doc"])]
                row.update(status="already_recorded", invoice_id=o.id,
                           detail=f"SAP {m['doc']} is already on {o.vendor_name} "
                                  f"Inv. {o.invoice_number} ({o.status.value}).")
            elif len(hits) == 1:
                row.update(status="matched", invoice_id=hits[0].id, company=hits[0].company,
                           detail=f"{hits[0].vendor_name} Inv. {hits[0].invoice_number}, "
                                  f"{money_text(hits[0].amount)} {hits[0].currency or ''}".strip())
            elif len(hits) > 1:
                row.update(status="ambiguous",
                           detail="More than one Ready invoice has this vendor and number.")
            else:
                done = [i for i in others if _vendor_key(i.vendor_name) == _vendor_key(vendor)
                        and (i.invoice_number or "").strip() == number]
                row.update(status="already_recorded" if done else "not_found",
                           invoice_id=done[0].id if done else None,
                           detail="That invoice is already " + done[0].status.value
                           if done else "No Ready invoice has this vendor and invoice number.")
        rows.append(row)
    # one SAP number, or one invoice, on two lines is not paired (never guessed)
    for key in ("sap_doc", "invoice_id"):
        seen: dict[Any, list[dict[str, Any]]] = {}
        for r in rows:
            if r["status"] == "matched":  # a SAP number is unique per company, not overall
                seen.setdefault((r.get("company"), r[key]) if key == "sap_doc" else r[key],
                                []).append(r)
        for group in seen.values():
            if len(group) > 1:
                for r in group:
                    r.update(status="ambiguous", detail="Two lines point at the same "
                             + ("SAP number." if key == "sap_doc" else "invoice."))
    return {"pairs": rows, "matched": sum(1 for r in rows if r["status"] == "matched"),
            "not_paired": sum(1 for r in rows if r["status"] != "matched")}


def confirm_batch(store: Store, config: Config, text: Any, recorder: Any, date_recorded: Any,
                  user: str) -> dict[str, Any]:
    """Record every pair ``pair_batch`` found, one by one as Confirm Recorded does. A failure
    on one is reported and the others go on (each is complete or untouched), except when the
    ledger or the lock fails, which stops the batch."""
    if not str(recorder or "").strip():
        raise Refused("Recorder is needed.", "invalid_input")
    parse_day(date_recorded)
    paired = pair_batch(store, text)
    results = []
    for row in paired["pairs"]:
        if row["status"] != "matched":
            continue
        ident = {"n": row["n"], "invoice_id": row["invoice_id"], "sap_doc": row["sap_doc"]}
        try:
            done = confirm_recorded(store, config, row["invoice_id"], row["sap_doc"], recorder,
                                    date_recorded, user, accept_warning=True)
            said = ("Recorded, stamped and moved." if done["stamped"]
                    else "Recorded and moved; not stamped (see history).")
            results.append({**ident, "ok": True, "stamped": done["stamped"], "message": said})
        except Refused as exc:
            results.append({**ident, "ok": False, "message": str(exc)})
            if exc.code in ("ledger", "locked", "unfinished"):
                break  # the same would happen again, or a person must look first
        except Exception:
            log.exception("recording invoice %s failed", row["invoice_id"])
            results.append({**ident, "ok": False, "message": UNEXPECTED})
            break  # something unexpected: stop, so a person looks before more is changed
    return {"results": results, "recorded": sum(1 for r in results if r["ok"]),
            "failed": sum(1 for r in results if not r["ok"]),
            "not_stamped": sum(1 for r in results if r["ok"] and not r.get("stamped", True)),
            "pairs": paired["pairs"]}

