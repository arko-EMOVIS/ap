"""SAP Numbers: from pasted SAP lines to what each PDF gets and where it goes (docs/PLAN.md).

``Planner.plan`` only reads. Each PDF is one ``Job``; whatever is not certain is a doubt:

- *blocked*: AP does nothing with it, and says why;
- *check*: AP can do it, but a person has to tick it first;
- *ready*: ticked from the start;
- *done*: it has the number and is in its folder already.

The rules are the ``apply-sap-number`` skill's: recorded goes to Recorded; recorded and paid goes to
its vendor's folder, by the invoice's month; paid but not recorded gets its payment number and stays
in Pending.
"""

from __future__ import annotations

import difflib
import math
import os
import re
import unicodedata
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from ap import fillsign
from ap.errors import APError
from ap.folders import Folders
from ap.io.invoice_pdfs import LONGEST, digest
from ap.io.safe import read_steady
from ap.listing import STAGE_NAMES, VENDOR_FILES, _walk, alnum, find_paid_pdf
from ap.model import Invoice, Setup
from ap.sap_lines import PaidLine, RecordedLine, read_lines

HOUSE = re.compile(
    r"^(?P<vendor>.+?)\s+Inv(?:\.|oice)?(?:\s+no\.)?\s+(?P<number>.+)\s+"
    r"(?P<m>\d{1,2})-(?P<d>\d{1,2})-(?P<y>\d{4})(?:\s+(?P<rest>.*))?$",
    re.I,
)
MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
FR_MONTHS = ["janvier", "f[ée]vrier", "mars", "avril", "mai", "juin", "juillet", "ao[ûu]t",
             "septembre", "octobre", "novembre", "d[ée]cembre"]  # fmt: skip
LEGAL = re.compile(
    r"\b(?:inc|incorporated|llc|llp|lp|ltd|ltee|ltée|limited|limitée|corp|corporation|co|company)\b",
    re.I,
)
PENDING, RECORDED = "pending", "recorded"
WITHHELD = {"1280": 0.10}  # some vendors there are paid this much less than their invoice
SHORT_MONTHS = ("1280",)  # files under "2026\12", the others under "2026\12 2026"


@dataclass(frozen=True)
class Named:
    """What an invoice PDF's name says."""

    vendor: str
    number: str
    day: date
    amount: float | None


def named(name: str) -> Named | None:
    m = HOUSE.match(re.sub(r"\.pdf$", "", name.strip(), flags=re.I))
    if not m:
        return None
    try:
        day = date(int(m["y"]), int(m["m"]), int(m["d"]))
    except ValueError:
        return None
    money = re.search(r"([\d,]+\.\d{2})\)?\s*$", m["rest"] or "")
    amount = float(money[1].replace(",", "")) if money else None
    return Named(m["vendor"], m["number"], day, amount)


def on_the_pdf(number: str, text: str) -> bool:
    """The invoice number is printed on it. Dashes and spaces are loose; a house number such as
    RENT-12-2026 counts when that month is printed."""
    text = re.sub("[\u00ad\u200b\u2060\ufeff]", "", text)
    parts = [re.escape(t) for t in re.split(r"[\s\-\u2013./_#]+", number) if t]
    loose = r"[\s\-\u2013./_#]*".join(parts)
    if parts and re.search(rf"(?<![0-9A-Za-z]){loose}(?![0-9A-Za-z])", text, re.I):
        return True
    m = re.fullmatch(r"(?=.*[A-Z])(?:[A-Z0-9]+-)+(\d{1,2})-(\d{4})", number.strip(), re.I)
    if not m or not 1 <= int(m[1]) <= 12:
        return False
    month, year = int(m[1]), m[2]
    return any(
        re.search(p, text, re.I)
        for p in (
            rf"{MONTHS[month - 1]}[a-z]*\.?\s+(?:\d{{1,2}},?\s+)?{year}",
            rf"{FR_MONTHS[month - 1]}\s+{year}",
            rf"(?<!\d)0?{month}\s*[/-]\s*{year}",
            rf"(?<!\d)0?{month}/\d{{1,2}}/(?:{year}|{year[2:]})(?!\d)",
        )
    )


def amount_on(amount: float, text: str) -> bool:
    whole, cents = f"{abs(amount):.2f}".split(".")
    groups = f"{int(whole):,}".split(",")
    us = ",?".join(groups) + (rf"(?:\.{cents})?" if cents == "00" else rf"\.{cents}")
    french = "[ \u00a0\u202f.]?".join(groups) + "," + cents
    return any(re.search(rf"(?<![\d,.]){p}(?![\d]|[.,]\d)", text) for p in (us, french))


def _plain(vendor: str) -> str:
    """Without accents: SAP often drops them."""
    return "".join(c for c in unicodedata.normalize("NFKD", vendor) if not unicodedata.combining(c))


def _names(vendor: str) -> set[str]:
    """A vendor's name with and without what stands in brackets."""
    vendor = _plain(vendor)
    return {n for n in (alnum(vendor), alnum(re.sub(r"\(.*?\)", "", vendor))) if len(n) >= 3}


def same_vendor(a: str, b: str) -> bool:
    """One name is in the other. Loose: fine to look for a PDF, never enough for a payment."""
    return any(x in y or y in x for x in _names(a) for y in _names(b))


def equal_vendor(a: str, b: str) -> bool:
    """The same name, but for Inc, LLC and the like."""
    x, y = (alnum(LEGAL.sub(" ", _plain(v).replace(".", ""))) for v in (a, b))
    return bool(x) and x == y


def _list(folder: Path) -> list[Path]:
    """The folders inside. One that cannot be listed is an error here, never empty."""
    try:
        with os.scandir(folder) as it:
            return sorted(Path(e.path) for e in it if e.is_dir())
    except OSError as exc:
        raise APError(
            "folder", f"The “{folder.name}” folder could not be read. Is OneDrive running?"
        ) from exc


@dataclass(frozen=True)
class Found:
    path: Path
    company: str
    stage: str  # PENDING or RECORDED
    says: Named | None


@dataclass
class Job:
    """One PDF, or a pasted line that has none."""

    vendor: str
    invoice: str
    amount: float | None = None
    currency: str = ""
    company: str = ""
    invoice_id: str = ""
    found: Found | None = None
    data: bytes = b""
    text: str = ""  # what is printed on it
    had: tuple[str, ...] = ()  # the stamp that is there
    numbers: tuple[str, ...] = ()  # the stamp as it will be
    given: list[str] = field(default_factory=list)  # the pasted numbers, for the list
    box: bool = False
    target: Path | None = None  # the folder it goes to; None: it stays
    goes: str = ""  # that folder in words
    stop: str = ""  # blocked, and why
    checks: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    place: fillsign.Place | None = None  # where a person wants a new stamp
    placeable: bool = False  # only its spot can be in the way
    row: Invoice | None = None  # the invoice a number is for: never only by the PDF's name

    @property
    def stamps(self) -> bool:
        return self.numbers != self.had

    @property
    def new_box(self) -> bool:
        """A stamp has to be made, not filled in, so it needs a spot."""
        return self.stamps and not self.had and self.found is not None

    @property
    def key(self) -> str:
        """This PDF as it is now, whatever is done with it."""
        where = str(self.found.path) if self.found else ""
        return digest(f"{where}\n{digest(self.data)}".encode("utf-8", "surrogatepass"))[:24]

    @property
    def state(self) -> str:
        if self.stop:
            return "blocked"
        if not self.stamps and self.target is None:
            return "done"
        return "check" if self.checks else "ready"

    @property
    def id(self) -> str:
        """The same only while everything about it is: what the person saw is what is done."""
        where = str(self.found.path) if self.found else ""
        parts = [where, digest(self.data), *self.given, "|", *self.numbers, str(self.target or "")]
        parts += [self.stop, *self.checks, self.vendor, self.invoice, repr(self.place)]
        return digest("\n".join(parts).encode("utf-8", "surrogatepass"))[:24]


@dataclass
class Plan:
    jobs: list[Job]
    unread: list[str]


class Planner:
    def __init__(
        self,
        folders: Folders,
        invoices: Iterable[Invoice],
        setup: Setup,
        *,
        sleep: Callable[[float], None],
    ) -> None:
        self.folders = folders
        self.invoices = list(invoices)
        self.setup = setup
        self.sleep = sleep
        self.companies = folders.companies()
        self.files: list[Found] = []
        self.problems: list[str] = []
        _list(folders.root.parent.parent)
        for code, ap in self.companies.items():
            subs = _list(ap)
            for sub in subs:
                stage = next((s for s in STAGE_NAMES if s in sub.name.lower()), "")
                if stage:
                    kind = PENDING if stage == STAGE_NAMES[0] else RECORDED
                    failed: list[str] = []
                    for path in _walk(sub, failed):
                        self.files.append(Found(path, code, kind, named(path.name)))
                    if failed:
                        self.problems.append(f"The {code} “{sub.name}” folder")
        self.jobs: dict[Path, Job] = {}
        self.order: list[Job] = []

    # -- the pasted lines ----------------------------------------------------------------------
    def plan(self, text: str) -> Plan:
        if self.problems:  # a PDF that was not seen would look as if it were not there
            raise APError(
                "folder", f"{self.problems[0]} could not be read in full. Is OneDrive running?"
            )
        lines, unread = read_lines(text)
        lines = list(dict.fromkeys(lines))  # the same line twice is one line
        recorded = [x for x in lines if isinstance(x, RecordedLine)]
        paid = [x for x in lines if isinstance(x, PaidLine)]
        for line in recorded:
            self._recorded(line, recorded)
        self._payments(paid)
        for job in self.order:
            if not job.stop:
                try:
                    self._finish(job)
                except APError as exc:  # a folder that cannot be read
                    job.stop = exc.message
        return Plan(self.order, unread)

    def _blocked(self, line: RecordedLine | PaidLine, why: str) -> None:
        job = Job(line.vendor, getattr(line, "invoice", ""), line.amount, given=[line.number])
        job.stop = why
        self.order.append(job)

    def _job(self, found: Found) -> Job:
        """The one job of a PDF, with what is on it now."""
        if found.path in self.jobs:
            return self.jobs[found.path]
        row = self._row_of(found)
        says = found.says
        job = Job(
            row.vendor if row else says.vendor if says else found.path.stem,
            row.number if row else says.number if says else "",
            row.amount if row else says.amount if says else None,
            row.currency if row else "",
            found.company,
            row.id if row else "",
            found,
        )
        self.jobs[found.path] = job
        self.order.append(job)
        try:
            job.data, _ = read_steady(
                found.path, "The PDF", waits=(0.3, 1.0), sleep=self.sleep,
                check=lambda b: b"%PDF" in b[:1024],
            )  # fmt: skip
        except APError as exc:
            job.stop = exc.message
            return job
        seen = fillsign.look(job.data)
        job.text = seen.text
        job.had = job.numbers = seen.stamp.numbers
        job.box = seen.stamp.box
        if seen.problem:
            job.stop = seen.problem
        if seen.signed:
            job.checks.append("It is digitally signed. With a number added, it shows as changed.")
        if seen.others:
            job.checks.append(f"Page 1 has another number like SAP's: {', '.join(seen.others)}.")
        return job

    def _row_of(self, found: Found) -> Invoice | None:
        """The tracker row that names this PDF, when there is exactly one."""
        want = alnum(found.path.stem)
        rows = [i for i in self.invoices if i.file_name and alnum(i.file_name) == want]
        rows = [i for i in rows if i.company == found.company] or rows
        return rows[0] if len(rows) == 1 else None

    def _recorded(self, line: RecordedLine, all_lines: list[RecordedLine]) -> None:
        same = [x for x in all_lines if alnum(x.invoice) == alnum(line.invoice)]
        if any(x.number != line.number and same_vendor(x.vendor, line.vendor) for x in same):
            return self._blocked(line, "This invoice is in the lines twice, with two SAP numbers.")
        if any(x.number == line.number and x != line for x in all_lines):
            return self._blocked(line, "This SAP number is in the lines for two invoices.")
        fits = [f for f in self.files if f.says and alnum(f.says.number) == alnum(line.invoice)]
        if len(fits) > 1:  # house numbers such as RENT-12-2026 are used by several vendors
            for like in (equal_vendor, same_vendor):
                if some := [f for f in fits if like(f.says.vendor, line.vendor)]:
                    fits = some
                    break
        if not fits:
            for row in self.invoices:  # filed already, when the same lines are pasted again
                if alnum(row.number) == alnum(line.invoice) and same_vendor(
                    row.vendor, line.vendor
                ):
                    if row.payment_date and self._filed(line.number, row) is None:
                        return None
            return self._blocked(line, "No PDF in Pending or Recorded has this invoice number.")
        if len(fits) > 1:
            where = " and ".join(f"{f.company} {f.stage.title()}" for f in fits[:3])
            return self._blocked(line, f"{len(fits)} PDFs have this invoice number: {where}.")
        found = fits[0]
        job = self._job(found)
        job.given.insert(0, line.number)
        if job.stop:
            return None
        if job.had[:1] and job.had[0] not in ("", line.number):
            job.stop = f"It is stamped with another SAP number already: {job.had[0]}."
            return None
        job.numbers = (line.number, *job.numbers[1:]) if job.numbers else (line.number, "")
        self._credit(job, line)
        says = found.says
        if line.currency and job.currency and line.currency != job.currency.upper():
            job.checks.append(f"SAP has it in {line.currency}, the tracker in {job.currency}.")
        if not same_vendor(says.vendor, line.vendor) and alnum(line.vendor) not in alnum(job.text):
            job.checks.append(f"SAP says {line.vendor}.")
        rows = [
            r for r in self.invoices
            if alnum(r.number) == alnum(line.invoice) and same_vendor(r.vendor, line.vendor)
        ]  # fmt: skip
        others = sorted({r.company for r in rows if r.company != found.company})
        if others and (line.amount is None or len(others) == len({r.company for r in rows})):
            job.checks.append(
                f"The tracker has this number in {' and '.join(others)}, the PDF is in "
                f"{found.company}."
            )
        if says.day != line.day:
            job.checks.append(f"SAP has the invoice date {_us(line.day)}, the PDF {_us(says.day)}.")
        if not job.text.strip():
            job.notes.append("A scan, so AP could not look for the number on it.")
        elif not on_the_pdf(line.invoice, job.text):
            job.checks.append("AP did not find the invoice number on the PDF.")
        if says.amount is not None:
            if job.text.strip() and not amount_on(says.amount, job.text):
                job.notes.append("The amount in its name is not on the PDF.")
            if line.amount is not None and abs(line.amount - says.amount) > 0.005:
                job.checks.append(f"SAP has {line.amount:,.2f}, its name {says.amount:,.2f}.")
        return None

    def _credit(self, job: Job, line: RecordedLine) -> None:
        """Whose number this is: the tracker row with the pasted invoice number and vendor. The row
        that names the PDF can be another one, when a File Name was copied down."""
        own = next((r for r in self.invoices if r.id == job.invoice_id), None)
        if own and alnum(own.number) != alnum(line.invoice):
            job.checks.append(
                f"The tracker has this PDF's name on another invoice: {own.vendor} {own.number}."
            )
            says = job.found.says
            job.vendor, job.invoice, job.amount = says.vendor, says.number, says.amount
            job.currency, job.invoice_id, own = "", "", None
        rows = [
            r for r in self.invoices
            if alnum(r.number) == alnum(line.invoice) and same_vendor(r.vendor, line.vendor)
        ]  # fmt: skip
        for keep in (
            lambda r: r.company == job.company,
            lambda r: line.amount is None or abs(abs(r.amount) - abs(line.amount)) < 0.005,
            lambda r: r is own,
        ):
            if len(rows) > 1:
                rows = [r for r in rows if keep(r)] or rows
        job.row = rows[0] if len(rows) == 1 else own if not rows else None
        if job.row and job.row is not own:
            row = job.row
            job.vendor, job.invoice, job.amount = row.vendor, row.number, row.amount
            job.currency, job.invoice_id = row.currency, row.id

    # -- payments: matched to the tracker's Payment Date, vendor and amount ----------------------
    def _payments(self, lines: list[PaidLine]) -> None:
        """The surest matches first, for all lines together: the exact date before one a few days
        off, the same name before a similar one. What could go two ways goes neither."""
        rows = [i for i in self.invoices if i.payment_date]
        taken: dict[int, tuple[list[Invoice], list[str]]] = {}
        stopped: dict[int, str] = {}
        contested: dict[str, Invoice] = {}  # what stopped payments could have paid: for nobody
        guessed: list[Invoice] = []  # given in the pasted order
        for n, line in enumerate(lines):
            if any(x.number == line.number for x in lines[:n] + lines[n + 1 :]):
                stopped[n] = "This payment number is in the lines twice."
        ways = ((True, True), (True, False), (False, True), (False, False))
        for exact, equal, less in [(*w, False) for w in ways] + [(*w, True) for w in ways]:
            while True:  # what one payment takes can leave a clear answer for the next
                used = {r.id for hits, _ in taken.values() for r in hits}
                free = [r for r in rows if r.id not in used and r.id not in contested]
                before = list(guessed)
                open_ = [n for n in range(len(lines)) if n not in taken and n not in stopped]
                options = {n: _options(lines[n], free, exact, equal, less) for n in open_}
                options = {n: o for n, o in options.items() if o}
                if not options:
                    break
                for n, found in options.items():
                    ids = {r.id for o in found for r in o}
                    rivals = [m for m, o in options.items() if ids & {r.id for x in o for r in x}]
                    notes = []
                    if len(found) == len(rivals) == 1:
                        hits = found[0]
                    elif (
                        all(options[m] == found for m in rivals)
                        and len(found) == len(rivals)
                        and all(len(o) == 1 for o in found)
                    ):
                        hits = found[rivals.index(n)]
                        notes.append("Payments of the same amount: AP took them in your order.")
                        guessed += hits
                    else:
                        contested.update({r.id: r for o in found for r in o})
                        stopped[n] = (
                            f"{len(rivals)} payments fit {len(found)} "
                            f"{'invoice' if len(found) == 1 else 'invoices or sums'} in the "
                            "tracker, so AP cannot tell which is which. Enter the other "
                            "Payment Dates first."
                            if len(rivals) > 1
                            else f"{len(found)} invoices, or sums of them, fit this payment."
                        )
                        continue
                    if any(
                        g.company == r.company and same_vendor(g.vendor, r.vendor)
                        for g in before for r in hits
                    ):  # fmt: skip
                        notes.append("It fits after AP took equal payments in your order.")
                    if not exact:
                        notes.append("The tracker's Payment Date is a few days off.")
                    if less:
                        full = sum(r.amount for r in hits)
                        notes.append(
                            f"Paid {lines[n].amount:,.2f} of {full:,.2f}: 10% less, so it looks "
                            "withheld."
                        )
                    if any(not equal_vendor(r.vendor, lines[n].vendor) for r in hits):
                        notes.append(f"SAP says it was paid to {lines[n].vendor}.")
                    taken[n] = (hits, notes)
        used = {r.id for hits, _ in taken.values() for r in hits}
        for n, (_, notes) in taken.items():
            other = _options(lines[n], [r for r in rows if r.id not in used], True, False, True)
            if other and not any("withheld" in x for x in notes):
                r = other[0][0]
                notes.append(f"With 10% withheld it would fit {r.vendor} {r.number} too.")
        for n, line in enumerate(lines):
            if n in taken:
                for row in taken[n][0]:
                    self._pay(line, row, taken[n][1])
            else:
                why = stopped.get(n, "")
                rest = list(contested.values())
                if not why and any(_options(line, rest, False, False, x) for x in (False, True)):
                    why = "Other payments in these lines fit the same invoice."
                self._blocked(
                    line,
                    why
                    or "The tracker has no invoice with this vendor, amount and Payment Date. "
                    "Enter the date in the tracker first.",
                )

    def _pay(self, line: PaidLine, row: Invoice, notes: list[str]) -> None:
        want = alnum(row.file_name)
        fits = [
            f for f in self.files
            if want and alnum(f.path.stem) == want
            or f.says and alnum(f.says.number) == alnum(row.number)
            and same_vendor(f.says.vendor, row.vendor)
        ]  # fmt: skip
        own = [f for f in fits if f.company == row.company]
        exact = [f for f in own if want and alnum(f.path.stem) == want]
        if len(exact) == 1:  # a similar vendor can use the same house number; a copy still counts
            own = [
                f for f in own
                if f in exact or not f.says or equal_vendor(f.says.vendor, row.vendor)
            ]  # fmt: skip
        if len(own) != 1:
            other = fits[0].company if fits and not own else ""
            fits = own
            why = f"{len(fits)} PDFs fit this invoice." if fits else self._filed(line.number, row)
            if why and other:
                why = f"The tracker has it in {row.company}, its PDF is in {other}."
            if why:
                self._blocked(line, why)
                job = self.order[-1]
                job.vendor, job.invoice, job.amount = row.vendor, row.number, row.amount
                job.currency, job.company, job.invoice_id = row.currency, row.company, row.id
            return
        job = self._job(own[0])
        job.row = job.row or row
        job.given.append(line.number)
        if job.stop or line.number in job.numbers[1:]:
            return
        job.checks += [n for n in notes if n not in job.checks]
        says = job.found.says
        if says and says.amount is not None and abs(abs(row.amount) - says.amount) > 0.005:
            job.checks.append(f"The tracker has {row.amount:,.2f}, its name {says.amount:,.2f}.")
        paid = [n for n in job.numbers[1:] if n]
        if paid and "" not in job.numbers[1:]:
            job.stop = f"It has a payment number already: {', '.join(paid)}."
            return
        lines = list(job.numbers) or [""]
        blank = next((k for k in range(1, len(lines)) if not lines[k]), None)
        if blank is None:
            lines.append(line.number)
        else:
            lines[blank] = line.number
        job.numbers = tuple(lines)

    def _filed(self, number: str, row: Invoice) -> str | None:
        """None when the invoice's PDF is in its vendor's folder with this number; else why not."""
        path = find_paid_pdf(self.folders, row.company, row.vendor, row.number, row.file_name)
        if path is None:
            return "Its PDF is not in Pending or Recorded."
        job = self.jobs.get(path)
        if job is None:
            try:
                data, _ = read_steady(path, "The PDF", waits=(0.3,), sleep=self.sleep)
            except APError as exc:
                return exc.message
            job = Job(row.vendor, row.number, row.amount, row.currency, row.company, row.id)
            job.found = Found(path, row.company, RECORDED, named(path.name))
            job.data = data
            job.had = job.numbers = fillsign.look(data).stamp.numbers
            job.goes = f"{row.company} Paid"
            job.notes.append("Stamped and filed already.")
        if number not in job.numbers:
            return "Its PDF is in Paid already, without this number."
        if path not in self.jobs:
            self.jobs[path] = job
            self.order.append(job)
        job.given.append(number)
        return None

    # -- where it goes ---------------------------------------------------------------------------
    def _finish(self, job: Job) -> None:
        found = job.found
        if job.goes:
            return
        if job.stamps and job.had and not job.box:
            job.stop = "Its stamp is not a Fill & Sign box, so AP cannot fill it in. Use Acrobat."
            return
        paid = [n for n in job.numbers[1:] if n]
        if not job.numbers[0]:
            if found.stage == RECORDED:
                job.stop = "It has no SAP invoice number yet. Paste that line too."
                return
            job.goes = f"{found.company} Pending"
            job.notes.append("Paid but not recorded, so it stays.")
            return
        if paid and "" not in job.numbers[1:]:
            self._to_vendor(job)
        else:
            if paid:
                job.checks.append("A blank SAP line is left, so it looks partly paid.")
            job.goes = f"{found.company} Recorded"
            if found.stage != RECORDED:
                job.target = self._recorded_folder(found.company)
                if job.target is None:
                    job.stop = f"The Recorded folder of {found.company} was not found."
        if job.target is None or job.stop:
            return
        if job.target / found.path.name == found.path:
            job.target = None
        elif (job.target / found.path.name).exists():
            job.stop = f"A PDF with this name is in {job.goes} already."
        elif len(str(job.target / found.path.name)) > LONGEST:
            job.stop = "The path would be too long for Windows. Move it by hand."

    def _recorded_folder(self, company: str) -> Path | None:
        fits = [d for d in _list(self.companies[company]) if STAGE_NAMES[1] in d.name.lower()]
        return fits[0] if len(fits) == 1 else None

    def _to_vendor(self, job: Job) -> None:
        company, says = job.found.company, job.found.says
        tops = [d for d in _list(self.companies[company]) if VENDOR_FILES in d.name.lower()]
        if says is None or len(tops) != 1:
            job.stop = (
                f"The Paid folder of {company} was not found."
                if says
                else "Its name has no invoice date, so AP cannot tell its month."
            )
            return
        vendors = _list(tops[0])
        known = self.setup.vendor_folders.get(company, {})
        want = {says.vendor.casefold(), known.get(says.vendor, says.vendor).casefold()}
        own = [v for v in vendors if v.name.casefold() in want]
        if known.get(says.vendor):
            own = [v for v in own if v.name.casefold() == known[says.vendor].casefold()]
        if not own:
            near = [v for v in vendors if same_vendor(v.name, says.vendor)]
            close = difflib.get_close_matches(says.vendor, [v.name for v in vendors], 3, 0.6)
            near += [v for v in vendors if v.name in close and v not in near]
            if len(near) != 1:
                job.stop = (
                    f"{len(near)} folders in {company} Paid could be this vendor’s."
                    if near
                    else f"{company} Paid has no folder for {says.vendor}. Make it first."
                )
                return
            own = near
            job.checks.append(f"AP guessed the folder “{near[0].name}”.")
        job.target = self._month(own[0], company, says.day)
        inside = job.target.relative_to(tops[0]).as_posix().replace("/", "\\")
        job.goes = f"{company} Paid\\{inside}"
        if not job.target.is_dir():
            job.notes.append("AP makes its month folder.")

    @staticmethod
    def _month(vendor: Path, company: str, day: date) -> Path:
        """The folder of the invoice's month, the way this vendor's folders are made."""
        inside = _list(vendor)
        subs = [d.name for d in inside]
        long = f"{day:%m %Y}"
        if any(re.fullmatch(r"\d\d \d{4}", s) for s in subs):
            return vendor / long
        years = [d for d in inside if re.fullmatch(r"\d{4}", d.name)]
        months = [m.name for y in years for m in _list(y)]
        short = any(re.fullmatch(r"\d\d", m) for m in months)
        full = any(re.fullmatch(r"\d\d \d{4}", m) for m in months)
        if short and not full or (company in SHORT_MONTHS and not full):
            return vendor / f"{day.year}" / f"{day:%m}"
        return vendor / f"{day.year}" / long


def _options(
    line: PaidLine, rows: list[Invoice], exact: bool, equal: bool, less: bool = False
) -> list[list[Invoice]]:
    """What this payment could have paid: one invoice, or every open one of a company that day.
    ``less``: with tax withheld, in a company where that happens."""

    def pays(some: list[Invoice]) -> bool:
        full = sum(r.amount for r in some)
        if not less:
            return abs(full - line.amount) < 0.005
        rate = WITHHELD[some[0].company]  # the tax or what is left can be the one that is rounded
        sums = [full], [r.amount for r in some]
        nets = [sum(_cents(x * (1 - rate)) for x in xs) for xs in sums]
        nets += [sum(x - _cents(x * rate) for x in xs) for xs in sums]
        return any(abs(x - line.amount) < 0.005 for x in nets)

    vendor = equal_vendor if equal else same_vendor
    near = [
        r for r in rows
        if (r.payment_date == line.day if exact else abs((r.payment_date - line.day).days) <= 3)
        and vendor(r.vendor, line.vendor)
        and (not line.currency or line.currency == (r.currency or "").upper())
        and (not less or r.company in WITHHELD)
    ]  # fmt: skip
    found = [[r] for r in near if pays([r])]
    single = {r.id for one in found for r in one}
    for key in sorted({(r.company, r.currency or "") for r in near}):
        group = [r for r in near if (r.company, r.currency or "") == key]
        for some in (group, [r for r in group if r.id not in single]):
            if len(some) > 1 and pays(some):
                if some not in found:
                    found.append(some)
    return found


def _cents(amount: float) -> float:
    """Rounded to cents, half away from zero, as SAP does: 0.125 is 0.13."""
    return math.copysign(math.floor(abs(amount) * 100 + 0.5 + 1e-6) / 100, amount)


def _us(day: date) -> str:
    return f"{day.month}/{day.day}/{day.year}"
