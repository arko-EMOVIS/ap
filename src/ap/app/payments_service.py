"""Payments (AP_Plan.md section 8, AP_Design.md 5.6): Recorded invoices awaiting payment, the
vendor folder question, Confirm Paid and Undo.

Confirm Paid does, in this order, and stops with a sentence at the first thing that is not right:

1. check there is a usable vendor folder (``ap.vendor_folders``: it never makes one);
2. keep an untouched copy of the PDF in ``AP App/Originals``;
3. put the payment number on the stamp's second line with the engine (checked before and after);
4. make the year and month folders (only those) and move the PDF into
   ``Vendors' Files (...)/<Vendor>/YYYY/MM YYYY`` (1280: ``YYYY/MM``), ledger before and after;
5. in ONE store transaction: Payment Date, Paid By, SAP Payment #, the PDF's new path and sha,
   status Paid and the undo note.

A vendor with no folder waits: nothing is changed, and the row offers the folders that exist so
a person can pick one (kept as a record, ``area="payments", kind="vendor_folder"``).
"""

from __future__ import annotations

import logging
from datetime import date
from pathlib import Path
from typing import Any

from ap.app import filing_ops, services
from ap.app.filing_ops import StepError
from ap.app.layout import MissingFolder, layout_of
from ap.app.record_service import (
    MATCHED,
    PENDING,
    Refused,
    _document,
    _invoice,
    check_number,
    money_text,
    move_back,
    parse_day,
    sap_status,
    vendor_items_state,
)
from ap.config import Config
from ap.filing import ExistingFile
from ap.io.files import FileBusyError, LocalFileStore
from ap.io.run_lock import RunLockedError, run_lock
from ap.io.store import PROGRAM, Store
from ap.io.tracker import TrackerRow
from ap.record import DocumentFields, Invoice, Status
from ap.rules import CompanyRules, load_companies, load_naming
from ap.vendor_folders import (
    Approval,
    FolderDirectory,
    FolderMatch,
    build_directory,
    is_close,
    list_vendor_folders,
    resolve_folder,
)

log = logging.getLogger(__name__)

AREA = "payments"
NO_PAYER = ("N/A",)  # Paid By N/A is what a Void shows in the spreadsheet; it is never typed here
AUTOPAY = "AUTOPAY"
RECENT_DAYS = 45
UNEXPECTED = ("AP stopped on this invoice because something unexpected happened. Check where its "
              "PDF is before trying again; nothing further was done.")


# -- the vendor folder directory over the record --------------------------------------------

def _vendor_key(inv: Invoice) -> str:
    return f"{inv.company}:{(inv.vendor_id or '').strip() or inv.vendor_name or ''}"


def _rows(invoices: list[Invoice]) -> list[TrackerRow]:
    out = []
    for i in invoices:
        name = i.documents[0].path.rsplit("/", 1)[-1] if i.documents else None
        out.append(TrackerRow(row=i.id, company=i.company, vendor_id=i.vendor_id,
                              vendor_name=i.vendor_name, file_name=name,
                              status=i.status.value))
    return out


def _approvals(store: Store) -> list[Approval]:
    out = []
    for r in store.records(AREA, "vendor_folder"):
        d = r.data
        try:
            out.append(Approval(company=d["company"], supplier_id=d.get("supplier_id"),
                                vendor_name=d["vendor_name"], folder=d["folder"],
                                approved_on=r.at.date()))
        except Exception:  # a record that cannot be read is skipped, never guessed from
            log.warning("a vendor folder record could not be read: %s", r.key)
    return out


def _vendor_files(config: Config, companies: CompanyRules) -> tuple[
        dict[str, tuple[str, ...]], list[ExistingFile]]:
    """The vendor folders on disk, and the PDFs filed in them (names only)."""
    store = LocalFileStore(config.sandbox_root, make_folders=False)
    try:
        folders = list_vendor_folders(store, companies)
    except (FileBusyError, OSError):
        folders = {}
    files = []
    for c in companies.company:
        base = f"{c.folder}/{companies.folders.ap}/{companies.folders.vendor_files}"
        try:
            for path in store.list_tree(base) if store.is_dir(base) else []:
                name = path.rsplit("/", 1)[-1]
                if name.lower().endswith(".pdf"):
                    files.append(ExistingFile(company=c.code, folder="vendor_files",
                                              path=path, name=name))
        except (FileBusyError, OSError):
            continue
    return folders, files


class Folders:
    """What is known about vendor folders, worked out once per request."""

    def __init__(self, store: Store, config: Config, today: date | None = None) -> None:
        self.today = today or date.today()
        self.companies = load_companies()
        self.layout = layout_of(config, self.companies)
        if self.layout.needs_vendor_folder:
            self.on_disk, files = _vendor_files(config, self.companies)
        else:  # a demo folder: every paid PDF goes to one folder, so nobody waits for one
            self.on_disk, files = {}, []
        self.directory: FolderDirectory = build_directory(
            _rows(store.list_invoices()), files, self.on_disk, _approvals(store),
            naming=load_naming(), companies=self.companies)

    def match(self, inv: Invoice) -> FolderMatch | None:
        return self.directory.lookup(inv.company or "", inv.vendor_id, inv.vendor_name)

    def candidates(self, inv: Invoice) -> list[str]:
        """The folders of this company: the proposed one, then close names, then the rest."""
        from ap.folders_rules import load_folder_rules

        rules = load_folder_rules()
        every = list(self.on_disk.get(inv.company or "", ()))
        m = self.match(inv)
        first = [m.folder] if m and m.folder else []
        close = [f for f in every if f not in first
                 and is_close(inv.vendor_name or "", f, rules)]
        rest = [f for f in every if f not in first and f not in close]
        return first + close + rest

    def state(self, inv: Invoice) -> dict[str, Any]:
        if not self.layout.needs_vendor_folder:
            paid = self.layout.paid_dir(inv.company, None, self.today)
            return {"state": "ready", "folder": paid.name,
                    "detail": f"Paid PDFs go to the {paid.name} folder.", "candidates": []}
        m = self.match(inv)
        if m is not None and m.usable:
            return {"state": "ready", "folder": m.folder, "detail": m.detail, "candidates": []}
        if m is not None and m.how == "confirm" and m.folder:
            return {"state": "confirm", "folder": m.folder, "detail": m.detail,
                    "candidates": self.candidates(inv)}
        return {"state": "needed", "folder": None,
                "detail": (m.detail if m else "No folder was found for this vendor."),
                "candidates": self.candidates(inv)}


# -- the list -------------------------------------------------------------------------------

def _row(inv: Invoice, today: date, labels: dict[str, str], posted: set[tuple[str, str]],
         folders: Folders | None) -> dict[str, Any]:
    row = services.invoice_row(inv, today, labels)
    row["sap_status"] = sap_status(inv, posted)
    row["waiting_days"] = ((today - inv.date_recorded).days if inv.date_recorded else None)
    if folders is not None:
        row["folder"] = folders.state(inv)
    return row


def payments_list(store: Store, config: Config, today: date, user: str) -> dict[str, Any]:
    posted, loaded = vendor_items_state(config)
    labels = services.company_labels()
    folders = Folders(store, config, today)
    waiting = sorted(store.list_invoices(statuses=[Status.RECORDED]),
                     key=lambda i: (i.date_recorded or i.date_received or date.max, i.id))
    recent = [i for i in store.list_invoices(statuses=[Status.PAID])
              if i.payment_date and (today - i.payment_date).days <= RECENT_DAYS]
    recent.sort(key=lambda i: (i.payment_date or date.min, i.id), reverse=True)
    return {
        "invoices": [_row(i, today, labels, posted, folders) for i in waiting],
        "paid": [_row(i, today, labels, posted, None) for i in recent],
        "vendor_items_loaded": loaded,
        "hint": None if loaded else
        "No Vendor Items export is loaded, so every recorded invoice reads Pending Match. "
        "Load one in SAP Data.",
        "payment_date": today.isoformat(), "paid_by": user,
        "paid_by_choices": [user, AUTOPAY],
        "counts": {"matched": sum(1 for i in waiting if sap_status(i, posted) == MATCHED),
                   "pending": sum(1 for i in waiting if sap_status(i, posted) == PENDING)},
    }


def folder_info(store: Store, config: Config, invoice_id: int,
                today: date | None = None) -> dict[str, Any]:
    inv = _invoice(store, invoice_id)
    info = Folders(store, config, today).state(inv)
    return {"invoice_id": inv.id, "vendor": inv.vendor_name, "company": inv.company, **info}


def pick_folder(store: Store, config: Config, invoice_id: int, folder: Any, user: str) -> None:
    """Keep a person's pick of the folder for this vendor. Only an existing folder of the
    company can be picked: AP never makes a vendor folder."""
    inv = _invoice(store, invoice_id)
    if not inv.company or not inv.vendor_name:
        raise Refused("This invoice has no company or vendor to keep a folder for.",
                      "invalid_input")
    folders = Folders(store, config)
    if not folders.layout.needs_vendor_folder:
        raise Refused("A demo folder has no vendor folders: every paid PDF goes to its paid "
                      "folder.", "no_folder")
    chosen = resolve_folder(str(folder or "").strip(), folders.on_disk.get(inv.company, ()))
    if chosen is None:
        raise Refused("That folder is not in this company's Vendors' Files. AP does not make "
                      "vendor folders; make it in the folder first, or pick one that exists.",
                      "no_folder")
    store.add_record(AREA, "vendor_folder", _vendor_key(inv), {
        "company": inv.company, "supplier_id": (inv.vendor_id or "").strip() or None,
        "vendor_name": inv.vendor_name, "folder": chosen},
        by=user, invoice_id=inv.id, note=f"Folder picked: {chosen}")


# -- Confirm Paid ---------------------------------------------------------------------------

def _make_period_folders(month: Path) -> None:
    """Make only the year and month folders; never parents, so never the vendor folder."""
    for folder in (month.parent, month):
        try:
            folder.mkdir(exist_ok=True)
        except OSError:
            raise StepError(f"The folder {folder.name} could not be made (a file or a locked "
                            "folder is in the way, or OneDrive is busy). Nothing was changed "
                            "on the PDF.", "no_folder") from None


def _paid_state(store: Store, invoice_id: int) -> dict[str, Any] | None:
    found = store.records(AREA, "paid", key=str(invoice_id))
    return found[-1].data if found else None


def confirm_paid(
    store: Store, config: Config, invoice_id: int, payment_date: Any, paid_by: Any,
    sap_payment: Any, user: str, accept_warning: bool = False,
    folders: Folders | None = None,
) -> dict[str, Any]:
    number = str(sap_payment or "").strip()
    warning = check_number(number, "1500", "payment")
    payer = str(paid_by or "").strip()
    if not payer or len(payer) > 80:
        raise Refused("Paid By is needed.", "invalid_input")
    if payer.upper() in NO_PAYER:
        raise Refused("N/A is what a voided invoice shows. To void an invoice use Void on its "
                      "page.", "invalid_input")
    paid_on = parse_day(payment_date)
    inv = _invoice(store, invoice_id)
    if inv.status != Status.RECORDED:
        raise Refused(f"This invoice is {inv.status.value}, not Recorded.", "not_recorded")
    if not inv.sap_doc or not inv.company:
        raise Refused("This invoice has no SAP document number or company.", "invalid_input")
    if warning and not accept_warning:
        raise Refused(warning + " Check it, then confirm again to use it anyway.", "warning")
    doc = _document(inv)
    folders = folders or Folders(store, config)
    state = folders.state(inv)
    if state["state"] != "ready":
        raise Refused("This vendor has no confirmed folder yet, so the invoice waits. Pick the "
                      "folder first.", "folder_needed")
    lay = folders.layout
    try:
        return _pay_into(store, config, lay, state, inv, doc, number, payer, paid_on, user,
                         warning)
    except MissingFolder as exc:
        raise Refused(f"{exc} Nothing was changed.", "no_folder") from None


def _pay_into(store, config, lay, state, inv, doc, number, payer, paid_on, user,
              warning) -> dict[str, Any]:
    if lay.needs_vendor_folder:
        # Vendors' Files/<Vendor>/YYYY/MM YYYY: the vendor folder must exist (AP never makes
        # one); the year and month below it are made on confirm
        month_dir = lay.paid_dir(inv.company, state["folder"], paid_on)
        vendor_dir = month_dir.parent.parent
        if not vendor_dir.is_dir():
            raise Refused(f"The vendor folder {state['folder']} is not there. AP does not make "
                          "vendor folders.", "folder_needed")
        filed_in = f"{vendor_dir.name}/{month_dir.parent.name}/{month_dir.name}"
    else:  # one paid folder, which must be there: nothing is made
        month_dir = lay.paid_dir(inv.company, None, paid_on)
        if not month_dir.is_dir():
            raise Refused(f"The {month_dir.name} folder is not there, and AP does not make "
                          "folders here. Use Create Missing Folders in Settings.", "no_folder")
        filed_in = month_dir.name
    try:
        with run_lock(config.agent_state_dir):
            return _do_pay(store, config, inv, doc, number, payer, paid_on, user,
                           month_dir, lay.needs_vendor_folder, filed_in, warning)
    except RunLockedError as exc:
        raise Refused(str(exc), "locked") from None
    except StepError as exc:
        raise Refused(str(exc), exc.code) from None


def _do_pay(store, config, inv, doc, number, payer, paid_on, user, month_dir, make_period,
            filed_in, warning) -> dict[str, Any]:
    filing_ops.recover_moves(config)
    name = doc.path.rsplit("/", 1)[-1]
    dst_rel = filing_ops.rel_path(config, month_dir / name)
    filing_ops.full_path(config, dst_rel)  # refuses a link anywhere on the way, before any change
    stampable = filing_ops.can_stamp(inv.sap_doc, number)
    stamped = False
    prior = {"payment_date": inv.payment_date.isoformat() if inv.payment_date else None,
             "paid_by": inv.paid_by, "sap_payment": inv.sap_payment}
    notes = []
    original_kept = None
    src_full = filing_ops.full_path(config, doc.path)
    if src_full.exists():
        if month_dir.is_dir() and filing_ops.full_path(config, dst_rel).exists():
            filing_ops.require_free(config, dst_rel)  # name taken: before anything is changed
        if make_period:
            _make_period_folders(month_dir)  # only the year and month, before the PDF is touched
        data = filing_ops.read_doc(config, doc.path)
        before = filing_ops.sha256(data)
        filing_ops.refuse_other_number(data, inv.sap_doc, number)  # whatever it looks like
        if doc.sha256 and before != doc.sha256 and \
                filing_ops.stamp_numbers(data)[0] != inv.sap_doc:
            raise StepError("The PDF has changed since it was recorded. Open it from the invoice "
                            "page and check it first; nothing was changed.", "changed")
        original_kept = filing_ops.keep_original(config, data)
        if stampable:
            after, what = filing_ops.stamp_pdf(
                config, doc.path, sap_doc=inv.sap_doc, sap_payment=number, company=inv.company,
                tracker_row=inv.source_row or inv.id, subject=name)
            stamped = True
            notes.append(f"payment number {what}")
        else:
            after = before
            notes.append("PDF not stamped: the stamp only takes 5500 and 1500 numbers; stamp it "
                         "by hand")
        filing_ops.move_pdf(config, doc.path, dst_rel, after, f"paid {number}")
    elif filing_ops.full_path(config, dst_rel).exists():
        data = filing_ops.read_doc(config, dst_rel)
        after = filing_ops.sha256(data)
        filing_ops.refuse_other_number(data, inv.sap_doc, number)
        shown = filing_ops.stamp_numbers(data)
        stamped = shown == (inv.sap_doc, number)
        # only this invoice's own file is adopted: its stamp shows both numbers, or (numbers
        # the engine does not stamp) the bytes are the ones stored for this invoice
        if not (stamped if stampable else after == doc.sha256):
            raise StepError("A file with this name is already in the month folder but it is "
                            "not this invoice's PDF. Nothing was changed; check it by hand.",
                            "name_taken")
        notes.append("finished a confirm that had stopped halfway")
    else:
        raise StepError("The PDF is not where AP last saw it. Nothing was changed.", "missing")
    note = "Paid on confirm; " + "; ".join(notes)
    new_doc = DocumentFields(path=dst_rel, sha256=after,
                             size=filing_ops.full_path(config, dst_rel).stat().st_size)
    try:
        with store.transaction():
            store.update_invoice(inv.id, {"payment_date": paid_on, "paid_by": payer,
                                          "sap_payment": number}, by=user, note=note)
            store.replace_document(inv.id, new_doc, by=user, note=note)
            store.set_status(inv.id, Status.PAID, by=user,
                             note="Confirmed by a person with the payment number they typed")
            store.add_record(AREA, "paid", str(inv.id), {
                "state": "paid", "from_path": doc.path, "to_path": dst_rel,
                "after_sha": after, "original": original_kept, "stamped": stamped,
                "prior": prior, "set": {"payment_date": paid_on.isoformat(), "paid_by": payer,
                                        "sap_payment": number},
            }, by=user, invoice_id=inv.id, note=note)
    except Exception:
        log.exception("paying invoice %s: the PDF is filed but the record was not saved", inv.id)
        raise StepError("The PDF was stamped and filed, but saving the record failed. Nothing "
                        "is lost: confirm again to finish.", "unfinished") from None
    return {"sap_payment": number, "filed_in": filed_in, "stamped": stamped, "warning": warning}


def pay_many(store: Store, config: Config, invoice_ids: list[int], payment_date: Any,
             paid_by: Any, sap_payment: Any, user: str, accept_warning: bool,
             today: date | None = None) -> dict[str, Any]:
    """Pay each selected invoice with the same payment number (one SAP payment can cover
    several invoices). Each is complete or untouched; one failing does not stop the others,
    except a ledger or lock failure."""
    folders = Folders(store, config, today)
    results = []
    for invoice_id in invoice_ids:
        ident = {"invoice_id": invoice_id}
        try:
            done = confirm_paid(store, config, invoice_id, payment_date, paid_by, sap_payment,
                                user, accept_warning, folders)
            results.append({**ident, "ok": True, **done})
        except Refused as exc:
            results.append({**ident, "ok": False, "message": str(exc), "code": exc.code})
            if exc.code in ("ledger", "locked", "warning", "invalid_number", "invalid_input",
                            "unfinished"):
                break  # the same answer would come for every invoice
        except Exception:
            log.exception("paying invoice %s failed", invoice_id)
            results.append({**ident, "ok": False, "code": "failed", "message": UNEXPECTED})
            break  # something unexpected: stop, so a person looks before more is changed
    return {"results": results, "paid": sum(1 for r in results if r["ok"]),
            "failed": sum(1 for r in results if not r["ok"]),
            "not_stamped": sum(1 for r in results if r["ok"] and not r.get("stamped", True))}


def undo_paid(store: Store, config: Config, invoice_id: int, user: str) -> dict[str, Any]:
    """Put the invoice back to Recorded and the PDF back in Awaiting Payment. The payment
    number stays printed on the PDF (it cannot be removed without overwriting the file); the
    year and month folders that were made stay (nothing is ever deleted)."""
    inv = _invoice(store, invoice_id)
    state = _paid_state(store, invoice_id)
    if not state or state.get("state") != "paid":
        raise Refused("There is nothing to undo for this invoice.", "nothing_to_undo")
    if inv.status != Status.PAID:
        raise Refused(f"This invoice is {inv.status.value} now, so paying can no longer be "
                      "undone here.", "moved_on")
    set_ = state["set"]
    if (inv.payment_date.isoformat() if inv.payment_date else None, inv.paid_by,
            inv.sap_payment) != (set_["payment_date"], set_["paid_by"], set_["sap_payment"]):
        raise Refused("The payment date, payer or number was changed after paying, so AP will "
                      "not undo it by itself. Correct it on the invoice page.", "changed_since")
    doc = _document(inv)
    if doc.path != state["to_path"] or doc.sha256 != state["after_sha"]:
        raise Refused("The PDF was changed or moved after paying, so AP will not move it back "
                      "by itself.", "changed_since")
    try:
        with run_lock(config.agent_state_dir):
            filing_ops.recover_moves(config)
            move_back(config, state, f"undo payment {set_['sap_payment']}")
            note = ("Payment undone; the PDF is back in Awaiting Payment. The payment number "
                    "stays printed on the PDF (it cannot be removed without overwriting the "
                    "file); the untouched original is kept in AP App/Originals.")
            back = DocumentFields(
                path=state["from_path"], sha256=state["after_sha"],
                size=filing_ops.full_path(config, state["from_path"]).stat().st_size)
            try:
                with store.transaction():
                    store.update_invoice(inv.id, state["prior"], by=user, note=note)
                    store.replace_document(inv.id, back, by=user, note=note)
                    store.set_status(inv.id, Status.RECORDED, by=PROGRAM, note=note)
                    store.add_record(AREA, "paid", str(inv.id), {**state, "state": "undone"},
                                     by=user, invoice_id=inv.id, note=note)
            except Exception:
                log.exception("undoing the payment of invoice %s: the PDF is back but the "
                              "record was not saved", inv.id)
                raise StepError("The PDF is back in Awaiting Payment, but saving the record "
                                "failed. Nothing is lost: press Undo again to finish.",
                                "unfinished") from None
    except RunLockedError as exc:
        raise Refused(str(exc), "locked") from None
    except StepError as exc:
        raise Refused(str(exc), exc.code) from None
    return {"undone": True, "stamp_stays": bool(state.get("stamped")),
            "amount": money_text(inv.amount)}
