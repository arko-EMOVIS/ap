"""GST and QST missing in the tracker: CAD invoices of 1320 checked against their PDFs.

AP compares a PO with the invoice less GST and QST, so an invoice without them in the tracker looks
too large for its PO. ``check`` is the rule, from the tracker's rows, what the PDFs print
(``ap.taxes``) and the marks. ``TaxWatch`` reads the PDFs, in the background and for reading only:
every one not recorded yet and the newest few of each vendor. What it read is kept in AP's own cache
by path, size and time, so a PDF is opened once.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import threading
import time
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from ap.errors import APError
from ap.io.safe import WriteArea, read_steady
from ap.model import Change, Check, Checked, Invoice, Mark, TaxMissing, TaxReview
from ap.taxes import CENT2, GST, QST, Found, Reading, find, lines_of, settle

log = logging.getLogger(__name__)

RULES = 2  # raise it when ``ap.taxes.find`` reads something new: every PDF is read again
NEWEST = 3  # recorded invoices of each vendor that are read
KEEP = 5000  # PDFs in the cache
PAGES = 30
PDF_MAX = 80 * 1024 * 1024
DONE_DAYS = 7  # as the engine: how long a Done mark is still checked
FIELDS = ("GST", "QST")
RECORDED = ("to_pay", "paid")
NEXT = "AP compares the PO with the amount before GST and QST."


# -- the rule --------------------------------------------------------------------------------------
@dataclass
class Result:
    changes: list[Change] = field(default_factory=list)
    recorded: list[TaxMissing] = field(default_factory=list)
    notes: dict[str, str] = field(default_factory=dict)
    vendors: dict[str, str] = field(default_factory=dict)  # "No GST/QST" key -> the vendor


@dataclass
class Read:
    """What is known of the invoices' PDFs, by invoice id."""

    found: dict[str, Found] = field(default_factory=dict)
    busy: dict[str, str] = field(default_factory=dict)  # why one could not be read now
    absent: set[str] = field(default_factory=set)  # looked for, not there
    waiting: set[str] = field(default_factory=set)  # not looked at yet


def no_tax_key(i: Invoice) -> str:
    who = i.vendor_id.strip() or " ".join(i.vendor.upper().split())
    return f"|{who.replace('|', ' ')}|TAX|1320"


def _open(i: Invoice) -> bool:
    return i.stage not in (*RECORDED, "na")


def _cad(x: float) -> str:
    return f"CAD$({abs(x):,.2f})" if x < 0 else f"CAD${x:,.2f}"


def _near(a: float, b: float) -> bool:
    return abs(a - b) <= CENT2


def _and(parts: Iterable[str]) -> str:
    return " and ".join(p for p in parts if p)


def _charges(rows: list[Invoice], readings: dict[str, Reading]) -> tuple[bool | None, bool]:
    """Whether most of these invoices have tax (None: nothing to tell from), and whether most of
    those have QST too. A blank row counts as "no tax" only once it is recorded, or when its PDF
    says so."""
    yes = no = qst = 0
    for i in rows:
        r = readings.get(i.id)
        cells = i.tax
        if cells.gst or cells.qst:
            yes += 1
            qst += bool(cells.qst)
        elif cells.gst is None or cells.qst is None:
            continue
        elif r and r.taxed:
            yes += r.state == "certain"
            qst += r.state == "certain" and bool(r.qst)
        elif r and r.state in ("certain", "silent") or not _open(i):
            no += 1
    return (yes > no if yes or no else None), qst * 2 > yes


def _cannot(state: str, r: Reading | None, why: str) -> str:
    """Why the tax is not known from the PDF, in one sentence."""
    if state == "busy":
        return why
    if state == "absent":
        return "No PDF was found."
    if state == "scan":
        return "The PDF is a scan, so AP cannot read the tax."
    if state == "damaged":
        return "The PDF is protected or damaged, so AP cannot read the tax."
    if state == "silent":
        return "The PDF names no tax."
    if r and r.together:
        return "The PDF shows GST and QST as one amount."
    if r and r.included:
        return "The PDF says tax is included, but AP cannot read how much."
    return "The PDF names a tax, but AP cannot read the amounts."


def _signature(i: Invoice, state: str, r: Reading | None, nth: int) -> str:
    """A dismissed item comes back only when this is another one: the row's amounts, or what the
    PDF says. ``nth``: rows that are alike (an invoice entered twice) have a mark each."""
    t = i.tax
    read = (r.gst, r.qst, r.hst, r.other) if r else ()
    text = repr((i.amount, t.gst, t.qst, t.other, "" if state == "busy" else state, read))
    text += f" row {nth}" if nth > 1 else ""
    return hashlib.sha256(text.encode()).hexdigest()[:6].upper()


def _table(i: Invoice, r: Reading, sign: int) -> list[Check]:
    """What the PDF shows, and what the tracker has, side by side."""
    t, out = i.tax, []

    def line(label: str, pdf: float | None, have: float | None) -> None:
        if pdf is None and not have:
            return
        said = "Not read" if pdf is None else _cad(pdf * sign) if pdf else "None"
        fits = pdf is not None and _near(pdf * sign, have or 0)
        out.append(
            Check(label=label, invoice=said, sap=_cad(have) if have else "Empty",
                  result="ok" if fits else "check" if r.state != "certain" else "wrong")
        )  # fmt: skip

    line("GST", r.gst, t.gst)
    line("QST", r.qst, t.qst)
    if r.hst:
        line("HST", r.hst, t.other)
    if r.other:
        line("Other Tax", r.other, t.other)
    if r.total:
        line("Total", r.total, i.amount)
    return out


def _findings(
    i: Invoice, state: str, r: Reading | None, why: str, charges: bool | None, has_qst: bool,
    none: bool, nth: int,
) -> list[Change]:  # fmt: skip
    t = i.tax
    sign = -1 if i.amount < 0 else 1
    have = {"GST": t.gst, "QST": t.qst}
    column = {"GST": t.gst_column, "QST": t.qst_column}
    sig = _signature(i, state, r, nth)
    out: list[Change] = []

    def add(name: str, value: float | None, title: str, text: str, sure: bool) -> None:
        to = "" if value is None else f"{value * sign:.2f}" if value else "0.00"
        out.append(
            Change(
                key=f"{i.number}|{i.vendor_id}|{name}|{to or 'CHECK'}({sig})",
                invoice_id=i.id, field=name, column=column[name], row=i.row,
                now=f"{have[name]:.2f}" if have[name] else "", to=to, title=title, why=text,
                next=NEXT, sure=sure, confidence="High" if sure else "Medium" if to else "Low",
                checks=_table(i, r, sign) if r and r.taxed else [], no_tax_key=no_tax_key(i),
            )  # fmt: skip
        )

    if r and (r.taxed or r.state == "certain"):
        sure = r.state == "certain"
        proof = "" if sure else " Check it: the amounts on the PDF do not prove it."
        if r.hst:  # the tracker has no column for it, so the person says where it goes
            entered = (abs(t.gst), abs(t.qst), abs(t.other), abs(t.gst + t.qst))
            if none or any(_near(r.hst, x) for x in entered):
                return []
            shown = _cad(r.hst * sign)
            text = (
                f"The PDF shows {shown} beside GST/HST, and it is not 5% of an amount on it. "
                if r.joint else f"The PDF shows HST of {shown}, not GST and QST. "
            ) + (
                "The tracker has no "
                "column for HST: enter it where you record it, or dismiss this."
            )
            add("GST", r.hst, "HST on the Invoice", text, False)
            return out
        shown = _and(f"{k} of {_cad(v * sign)}" for k, v in (("GST", r.gst), ("QST", r.qst)) if v)
        off = []
        for name, value in (("GST", r.gst), ("QST", r.qst)):
            if value is None or _near(value * sign, have[name]):
                continue
            if not have[name]:
                if not none:
                    off.append((name, value, "Missing", sure))
            elif value and sure:
                off.append((name, value, "Differs", True))
            elif sure:
                off.append((name, 0.0, "Differs", False))
        # a tax that is not on the PDF, or not surely: the tracker's own taxes may still be right
        if not sure and _fits(i):
            return []
        for name, value, what, certain in off:
            has = _and(f"{k} of {_cad(v)}" for k, v in have.items() if v)
            other = f"The tracker has {has}." if has else "The tracker has neither."
            text = f"The PDF shows {shown or 'no GST or QST'}. {other}{proof}"
            add(name, value, f"{name} {what}", text, certain)
        # one tax was read, and the other is only named
        for name, value in (("GST", r.gst), ("QST", r.qst)):
            usual = has_qst or charges is None or name == "GST"
            if value is None and name.lower() in r.unread and not have[name] and usual and not none:
                text = f"The PDF names {name}, but AP cannot read the amount."
                more = " This vendor's other invoices have it." if charges and has_qst else ""
                add(name, None, f"{name} Missing", text + more, False)
        return out

    if none or (have["GST"] and have["QST"]):
        return []
    blank = not have["GST"] and not have["QST"]
    if blank:
        # the PDF names a tax, or this vendor's invoices usually have it
        if not (charges or (state == "unclear" and charges is None)):
            return []
        name, title = "GST", "GST and QST Missing"
    elif have["QST"]:
        name, title = "GST", "GST Missing"
    elif has_qst:
        name, title = "QST", "QST Missing"
    else:
        return []
    usual = " This vendor's other invoices have it." if charges and (blank or has_qst) else ""
    add(name, None, title, _cannot(state, r, why) + usual, False)
    return out


def _fits(i: Invoice) -> bool:
    """The tracker's own GST and QST are at their rates on one net amount."""
    net = i.amount - (i.tax.gst or 0) - (i.tax.qst or 0)
    return _near(i.tax.gst or 0, net * GST) and _near(i.tax.qst or 0, net * QST)


def _settled(found: Found, i: Invoice) -> Reading:
    try:
        return settle(found, i.amount)
    except Exception:  # one PDF must not stop the others
        log.exception("the taxes of a PDF could not be worked out")
        return Reading("damaged")


def check(invoices: list[Invoice], read: Read, marks: dict[str, Mark]) -> Result:
    """What to correct in the tracker, and the recorded invoices without their tax."""
    out = Result()
    rows = [i for i in invoices if i.tax and i.stage != "na" and i.amount]
    readings = {i.id: _settled(read.found[i.id], i) for i in rows if i.id in read.found}
    alike: dict[tuple, int] = defaultdict(int)
    nth = {}
    for i in rows:
        same = (i.number, i.vendor_id, i.amount)
        alike[same] += 1
        nth[i.id] = alike[same]
    vendors: dict[str, list[Invoice]] = defaultdict(list)
    for i in rows:
        vendors[no_tax_key(i)].append(i)
    for key, mine in vendors.items():
        out.vendors[key] = mine[-1].vendor
        mark = marks.get(key)
        none = mark is not None and mark.status == "wrong"
        for i in mine:
            if i.tax.gst is None or i.tax.qst is None or i.id in read.waiting:
                continue
            r = readings.get(i.id)
            state = (
                "busy" if i.id in read.busy else r.state if r
                else "absent" if i.id in read.absent or not i.file_id else "unread"
            )  # fmt: skip
            if state == "unread" and _open(i):
                continue
            charges, has_qst = _charges([x for x in mine if x is not i], readings)
            why = read.busy.get(i.id, "")
            found = _findings(i, state, r, why, charges, has_qst, none, nth[i.id])
            if _open(i):
                out.changes += found
                blank = not i.tax.gst and not i.tax.qst
                if blank and not none and charges is not False and not (r and r.taxed) and (
                    state not in ("silent", "certain", "absent")
                ):
                    out.notes[i.id] = _cannot(state, r, why)
                continue
            found = [c for c in found if not c.now]
            if found:
                amounts = _and(f"{c.field} {_cad(float(c.to))}" for c in found if c.to)
                usual = "This vendor's other invoices have GST" + (" and QST" if has_qst else "")
                out.recorded.append(
                    TaxMissing(key=found[0].key, invoice_id=i.id, field=found[0].field,
                               text=f"{amounts} on the PDF" if amounts else usual, no_tax_key=key)
                )  # fmt: skip
    out.changes.sort(key=lambda c: c.row)
    by_id = {i.id: i for i in rows}
    out.recorded.sort(key=lambda m: (by_id[m.invoice_id].invoice_date or date.min), reverse=True)
    return out


def _cell_reads(i: Invoice, name: str, value: str) -> bool:
    if i.tax is None:
        return False
    cell = i.tax.gst if name == "GST" else i.tax.qst
    if value == "CHECK":
        return bool(cell)
    try:
        return cell is not None and _near(cell, float(value))
    except ValueError:
        return False


def check_done(
    invoices: list[Invoice], changes: list[Change], marks: dict[str, Mark], today: date
) -> list[Checked]:
    """The items marked Done, against the tracker as it is now. One that is asked for in other words
    by now (its row or its PDF changed) is not repeated here."""
    asked = {c.key: c for c in changes}
    by_id = {i.id: i for i in invoices}
    out = []
    for key, mark in marks.items():
        parts = key.split("|", 3)
        if mark.status != "done" or len(parts) != 4 or parts[2] not in FIELDS:
            continue
        value = parts[3].split("(")[0]
        # of rows with one number, the one that has the value
        mine = [by_id.get(asked[key].invoice_id)] if key in asked else [
            i for i in invoices if (i.number, i.vendor_id) == (parts[0], parts[1])
        ]  # fmt: skip
        has = [x for x in mine if x and _cell_reads(x, parts[2], value)]
        i = (has or mine or [None])[0]
        ok = i is not None and _cell_reads(i, parts[2], value)
        if key not in asked and (not ok or (today - mark.at.date()).days > DONE_DAYS):
            continue
        cell = (i.tax.gst if parts[2] == "GST" else i.tax.qst) if i and i.tax else None
        said = f"The tracker's {parts[2]} is {f'{cell:.2f}' if cell else 'blank'}."
        out.append(
            Checked(key=key, invoice_id=i.id if i else "", kind="change",
                    label=mark.label or f"{parts[0]}, {parts[2]}", ok=ok, detail=said)
        )  # fmt: skip
    return out


# -- the PDFs --------------------------------------------------------------------------------------
def pdf_text(data: bytes) -> str | None:
    """The words of a PDF, line by line. None when it cannot be opened."""
    import pymupdf

    from ap.fillsign import PDFS

    with PDFS:
        try:
            with pymupdf.open(stream=data, filetype="pdf") as doc:
                if doc.needs_pass or not len(doc):
                    return None
                n = len(doc)
                pages = range(n) if n <= PAGES else [*range(PAGES - 5), *range(n - 5, n)]
                return "\n\n".join(lines_of(doc[p].get_text("words")) for p in pages)
        except Exception:  # whatever is wrong with a file must not stop the others
            log.info("a PDF could not be opened", exc_info=True)
            return None


def targets(invoices: list[Invoice]) -> list[Invoice]:
    """The invoices whose PDFs are read: not recorded yet, then the newest few of each vendor."""
    rows = [i for i in invoices if i.tax and i.stage != "na" and i.file_id]
    out = [i for i in rows if _open(i)]
    count: dict[str, int] = defaultdict(int)
    later = [i for i in rows if not _open(i)]
    for i in sorted(later, key=lambda i: i.invoice_date or date.min, reverse=True):
        if count[no_tax_key(i)] < NEWEST:
            count[no_tax_key(i)] += 1
            out.append(i)
    return out


class TaxWatch:
    def __init__(
        self,
        area: WriteArea,
        path: Path,
        pdf_path: Callable[[str], Path],
        *,
        emit: Callable[[str, Any], None],
        today: Callable[[], date],
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.area, self.path, self.pdf_path = area, path, pdf_path
        self.emit, self.today, self.sleep = emit, today, sleep
        self._lock = threading.RLock()
        self._thread: threading.Thread | None = None
        self._again: list[Invoice] | None = None
        self._pdfs: dict[str, dict[str, Any]] = {}  # path -> size, time, what is printed
        self._places: dict[str, str] = {}  # invoice id -> path
        self._absent: dict[str, str] = {}  # invoice id -> the day it was looked for
        self._busy: dict[str, str] = {}
        self._load()

    # -- what is kept --------------------------------------------------------------------------
    def _load(self) -> None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if raw["rules"] != RULES:
                return
            pdfs = {str(k): {"size": int(v["size"]), "time": int(v["time"]),
                             "found": Found(**v["found"])} for k, v in raw["pdfs"].items()}
            places = {str(k): str(v) for k, v in raw["places"].items()}
            absent = {str(k): str(v) for k, v in raw["absent"].items()}
        except FileNotFoundError:
            return
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            log.info("the tax cache could not be used; the PDFs are read again", exc_info=True)
            return
        self._pdfs, self._places, self._absent = pdfs, places, absent

    def _save(self) -> None:
        with self._lock:
            used = set(self._places.values())
            if len(self._pdfs) > KEEP:
                self._pdfs = {k: v for k, v in self._pdfs.items() if k in used}
            value = {
                "rules": RULES,
                "pdfs": {k: {**v, "found": v["found"].as_json()} for k, v in self._pdfs.items()},
                "places": dict(self._places),
                "absent": dict(self._absent),
            }
        try:
            self.area.write_json(self.path, value)
        except (OSError, ValueError, APError):
            log.warning("what the PDFs say was not kept for the next start", exc_info=True)

    # -- reading -------------------------------------------------------------------------------
    @property
    def reading(self) -> bool:
        with self._lock:
            return self._thread is not None

    def known(self, invoices: list[Invoice]) -> Read:
        """What the PDFs of these invoices say, as far as they have been read."""
        out = Read()
        with self._lock:
            for i in targets(invoices):
                entry = self._pdfs.get(self._places.get(i.id, ""))
                if i.id in self._busy:
                    out.busy[i.id] = self._busy[i.id]
                elif entry:
                    out.found[i.id] = entry["found"]
                elif i.id in self._absent:
                    out.absent.add(i.id)
                else:
                    out.waiting.add(i.id)
        return out

    def start(self, invoices: list[Invoice]) -> bool:
        """Read what is new, on a thread of its own. After the one that runs, if one does."""
        todo = targets(invoices)
        with self._lock:
            if not todo:
                self._again = None
                return False
            if self._thread is not None:
                self._again = todo
                return False
            self._thread = threading.Thread(
                target=self._run, args=(todo,), name="taxes", daemon=True
            )
            self._thread.start()  # in the lock: wait() may not see one that has not started
        return True

    def wait(self, timeout: float | None = None) -> bool:
        with self._lock:
            thread = self._thread
        if thread is not None:
            thread.join(timeout)
            return not thread.is_alive()
        return True

    def _run(self, todo: list[Invoice]) -> None:
        while True:
            changed = False
            try:
                changed = self.read_now(todo)
            except Exception:
                log.exception("reading the PDFs for GST and QST failed")
            with self._lock:
                todo, self._again = self._again or [], None
                if not todo:
                    self._thread = None
            self.emit("taxes", {"done": True, "changed": changed})
            if not todo:
                return

    def read_now(self, todo: list[Invoice]) -> bool:
        """The whole pass, on this thread. True when anything is known now that was not before."""
        before = self._said()
        ids = {i.id for i in todo}
        with self._lock:
            self._busy = {k: v for k, v in self._busy.items() if k in ids}
            self._absent = {k: v for k, v in self._absent.items() if k in ids}
        unread = []
        for i in todo:
            path = self._place(i)
            if path is None:
                continue
            if self._fresh(path):
                self._known(i, path)
            else:
                unread.append((i, path))
        late = []
        for n, (i, path) in enumerate(unread):
            if n % 5 == 0:
                self.emit("taxes", {"done": False, "read": n, "of": len(unread)})
            if not self._read(i, path):
                late.append((i, path))
            if n % 50 == 49:
                self._save()
        if late:  # OneDrive may have finished meanwhile
            self.sleep(math.log2(len(late) + 1) * 2)
            for i, path in late:
                self._read(i, path)
        after = self._said()
        if unread or before != after:
            self._save()
        return before != after

    def _said(self) -> tuple:
        with self._lock:
            found = {k: self._pdfs[p]["found"].as_json() for k, p in self._places.items()
                     if p in self._pdfs}
            return found, dict(self._busy), set(self._absent)

    def _place(self, i: Invoice) -> Path | None:
        """Where the invoice's PDF is. A paid one is looked for in the vendor folders once a day."""
        day = self.today().isoformat()
        with self._lock:
            known, absent = self._places.get(i.id), self._absent.get(i.id)
        if not _open(i):
            if known and Path(known).is_file():
                return Path(known)
            if absent == day:
                return None
        try:
            path = self.pdf_path(i.file_id)
        except (APError, OSError, ValueError):
            with self._lock:
                self._absent[i.id] = day
                self._places.pop(i.id, None)
                self._busy.pop(i.id, None)
            return None
        return path

    def _known(self, i: Invoice, path: Path) -> None:
        with self._lock:
            self._places[i.id] = str(path)
            self._absent.pop(i.id, None)
            self._busy.pop(i.id, None)

    def _fresh(self, path: Path) -> bool:
        """This very file was read before, here or in the folder it was moved from."""
        try:
            st = path.stat()
        except OSError:
            return False
        is_it = (path.name, st.st_size, st.st_mtime_ns)
        with self._lock:
            entry = self._pdfs.get(str(path))
            if entry is not None:
                return (path.name, entry["size"], entry["time"]) == is_it
            for old, entry in self._pdfs.items():
                if (Path(old).name, entry["size"], entry["time"]) == is_it:
                    self._pdfs[str(path)] = entry
                    return True
        return False

    def _read(self, i: Invoice, path: Path) -> bool:
        try:
            if path.stat().st_size > PDF_MAX:
                raise APError("too_large", "The PDF is too large for AP to read.")
            data, st = read_steady(path, "The PDF", waits=(0.3, 1.0, 2.0), sleep=self.sleep)
        except (APError, OSError, ValueError) as exc:
            said = exc.message if isinstance(exc, APError) else "The PDF could not be read."
            with self._lock:
                self._absent.pop(i.id, None)
                if self._places.get(i.id) not in self._pdfs:  # else what it said still counts
                    self._busy[i.id] = said
            return False
        try:
            text = pdf_text(data)
            found = Found(damaged=True) if text is None else find(text)
        except Exception:  # whatever a PDF prints, the ones after it are still read
            log.exception("a PDF could not be read for GST and QST")
            found = Found(damaged=True)
        with self._lock:
            self._pdfs[str(path)] = {"size": st.st_size, "time": st.st_mtime_ns, "found": found}
        self._known(i, path)
        return True

    # -- for the page ----------------------------------------------------------------------------
    def review(self, invoices: list[Invoice], marks: dict[str, Mark]) -> tuple[Result, TaxReview]:
        out = check(invoices, self.known(invoices), marks)
        return out, TaxReview(reading=self.reading, recorded=out.recorded, notes=out.notes)

    def warnings(self, invoices: list[Invoice]) -> list[str]:
        """The PDFs that are needed for this and could not be read, by name."""
        with self._lock:
            busy = dict(self._busy)
        names = [
            f"{i.vendor} {i.number}" for i in invoices
            if i.id in busy and i.tax and _open(i) and not (i.tax.gst and i.tax.qst)
        ]  # fmt: skip
        if not names:
            return []
        more = f" and {len(names) - 3} more" if len(names) > 3 else ""
        one = len(names) == 1
        return [
            f"AP could not open {'the PDF' if one else f'{len(names)} PDFs'} to check GST and QST: "
            f"{', '.join(names[:3])}{more}. {'It' if one else 'They'} may be open somewhere or "
            "only in OneDrive. AP tries again at the next refresh."
        ]


