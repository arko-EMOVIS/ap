"""Stamp and Move: from pasted SAP lines to what each PDF gets and where it goes (docs/PLAN.md).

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
from ap.sap_lines import PaidLine, RecordedLine, number_only, read_lines

# "Inv." is looked for first, and the last "Cr." counts: a vendor's own name may hold "Cr."
HOUSE, HOUSE_CREDIT = (
    re.compile(
        rf"^(?P<vendor>{vendor})\s+{word}(?:\s+no\.)?\s+(?P<number>.+)\s+"
        r"(?P<m>\d{1,2})-(?P<d>\d{1,2})-(?P<y>\d{4})(?:\s+(?P<rest>.*))?$",
        re.I,
    )
    for vendor, word in ((".+?", r"Inv(?:\.|oice)?"), (".+", r"Cr\."))
)
MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
FR_MONTHS = ["janvier", "f[ée]vrier", "mars", "avril", "mai", "juin", "juillet", "ao[ûu]t",
             "septembre", "octobre", "novembre", "d[ée]cembre"]  # fmt: skip
LEGAL = re.compile(
    r"\b(?:inc|incorporated|llc|llp|lp|ltd|ltee|ltée|limited|limitée|corp|corporation|co|company)\b",
    re.I,
)
PENDING, RECORDED, PAID = "pending", "recorded", "paid"
DAYS = 7  # the tracker's Payment Date and SAP's can be this far apart
MOST = 12  # invoices of which AP tries every sum
SUMS = 20_000  # sums AP keeps while it counts the ways among more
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
    plain = re.sub(r"\.pdf$", "", name.strip(), flags=re.I)
    m = HOUSE.match(plain) or HOUSE_CREDIT.match(plain)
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

    @property
    def id(self) -> str:
        """What a person selects it by."""
        return digest(str(self.path).encode("utf-8", "surrogatepass"))[:24]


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
    rename_to: str = ""  # the name it gets, in the folder it is in; empty: it keeps its own
    stop: str = ""  # blocked, and why
    checks: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    place: fillsign.Place | None = None  # where a person wants a new stamp
    placeable: bool = False  # only its spot can be in the way
    row: Invoice | None = None  # the invoice a number is for: never only by the PDF's name
    payment: PaidLine | None = None  # what is stamped now
    line: str = ""  # what a person selects another PDF for
    doubt: bool = False  # never ticked from the start, not even when selected by hand
    to_vendor: bool = False  # it goes to a vendor's folder, which a person can select

    @property
    def ends_at(self) -> Path:
        """Where the PDF is once this is done."""
        path = self.found.path
        return (self.target or path.parent) / (self.rename_to or path.name)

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
class Payment:
    """One pasted payment, with the invoices it can have paid."""

    line: PaidLine
    rows: list[Invoice] = field(default_factory=list)
    picked: list[Invoice] = field(default_factory=list)
    taken: dict[str, str] = field(default_factory=dict)  # by invoice id, the payment that has it
    jobs: dict[str, Job] = field(default_factory=dict)  # by invoice id, for the ticked ones
    hint: list[Invoice] = field(default_factory=list)  # offered, not ticked
    recorded: set[str] = field(default_factory=set)  # ids, by the tracker or by the PDF
    touched: bool = False  # the person chose
    note: str = ""
    problem: str = ""
    # with an invoice in common: this one and the others, so together they pay what they selected
    together: list[Payment] = field(default_factory=list)
    shares: list[str] = field(default_factory=list)  # numbers of the others, also when only offered

    @property
    def _all(self) -> list[Payment]:
        return self.together or [self]

    @property
    def _selected(self) -> list[Invoice]:
        return list({r.id: r for one in self._all for r in one.picked}.values())

    @property
    def paid(self) -> float:
        return sum(_c(one.line.amount) for one in self._all) / 100

    @property
    def total(self) -> float:
        return sum(_c(r.amount) for r in self._selected) / 100

    @property
    def rest(self) -> int:
        """In cents: what the ticked invoices leave."""
        return _c(self.paid) - _c(self.total)

    @property
    def state(self) -> str:
        if not self.picked:
            return "none"
        if len({(r.currency or "").upper() for r in self._selected}) > 1:
            return "mixed"
        if self.rest == 0:
            return "match"
        return "withheld" if withheld(self._selected, self.paid) else "off"

    def stage(self, row_id: str) -> str:
        """Which folder its PDF is in, for a ticked one."""
        job = self.jobs.get(row_id)
        return job.found.stage if job and job.found else ""

    @property
    def says(self) -> str:
        if self.state == "mixed":
            return "The selected invoices are in two currencies."
        many = len(self._all) > 1
        paid = f"the {'payments are' if many else 'payment is'} {self.paid:,.2f}"
        return f"The selected invoices total {self.total:,.2f}, {paid}."


@dataclass(frozen=True)
class Doubt:
    why: str
    done: frozenset[str]  # ids of the invoices that are stamped with it already


def doubts_in(plan: Plan) -> dict[str, Doubt]:
    """By payment number: AP's own suggestions with an invoice that cannot be done, or that a
    person should look at first."""
    out = {}
    for one in plan.payments:
        jobs = [one.jobs[r.id] for r in one.picked if r.id in one.jobs]
        why = [j.stop or j.checks[0] for j in jobs if j.stop or j.state == "check"]
        if why and not one.touched:
            done = frozenset(r.id for r in one.picked if one.jobs[r.id].state == "done")
            out[one.line.number] = Doubt(why[0], done)
    return out


@dataclass
class Plan:
    jobs: list[Job]
    unread: list[str]
    others: int = 0  # lines of the other kind: payments among recorded ones, or the reverse
    payments: list[Payment] = field(default_factory=list)


class Planner:
    def __init__(
        self,
        folders: Folders,
        invoices: Iterable[Invoice],
        setup: Setup,
        *,
        sleep: Callable[[float], None],
        chosen: dict[str, str] | None = None,
        into: dict[str, str] | None = None,
        used: dict[str, dict[str, Path]] | None = None,
    ) -> None:
        """``chosen``: by ``Job.line``, the PDF a person selected (``Found.id``). ``into``: by
        ``Job.key``, the name of the vendor folder they selected. ``used``: by number, where the
        PDFs are now that AP put it on, by the id each was selected with."""
        self.used = used or {}
        self.chosen, self.into = chosen or {}, into or {}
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
        self._pdfs: dict[str, tuple[Found | None, str]] = {}
        self._filed_at: dict[str, Found | None] = {}

    def _check(self) -> None:
        if self.problems:  # a PDF that was not seen would look as if it were not there
            raise APError(
                "folder", f"{self.problems[0]} could not be read in full. Is OneDrive running?"
            )

    # -- recorded invoices -----------------------------------------------------------------------
    def plan(self, text: str) -> Plan:
        """The lines of recorded invoices, any company."""
        self._check()
        lines, unread = read_lines(text)
        numbered = [x for line in unread if (x := number_only(line))]
        unread = [line for line in unread if number_only(line) is None]
        lines = list(dict.fromkeys(lines + numbered))  # the same line twice is one line
        recorded = [x for x in lines if isinstance(x, RecordedLine)]
        for line in recorded:
            self._recorded(line, recorded)
        self._finish_all()
        return Plan(self.order, unread, len(lines) - len(recorded))

    def _finish_all(self) -> None:
        for job in self.order:
            if not job.stop:
                try:
                    self._finish(job)
                except APError as exc:  # a folder that cannot be read
                    job.stop = exc.message

    def _blocked(self, line: RecordedLine | PaidLine, why: str) -> Job:
        job = Job(line.vendor, getattr(line, "invoice", ""), line.amount, given=[line.number])
        job.stop, job.line = why, line.number
        self.order.append(job)
        return job

    def _job(self, found: Found, use: bool = True) -> Job:
        """The one job of a PDF, with what is on it now. ``use``: it is in the plan."""
        # one in Pending or Recorded is read as that, also when only its stamp is asked for
        found = next((f for f in self.files if f.path == found.path), found)
        job = self.jobs.get(found.path) or self._read(found)
        if use and not any(j is job for j in self.order):
            self.order.append(job)
        return job

    def _read(self, found: Found) -> Job:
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
        try:
            job.data, _ = read_steady(
                found.path, "The PDF", waits=(0.3, 1.0), sleep=self.sleep,
                check=lambda b: b"%PDF" in b[:1024],
            )  # fmt: skip
        except APError as exc:
            job.stop = exc.message
            return job
        seen = _look(job.data)
        job.text = seen.text
        job.had = job.numbers = seen.stamp.numbers
        job.box = seen.stamp.box
        if found.stage == PAID:
            job.goes = f"{found.company} Paid"
            job.notes.append("Filed already.")
            return job
        if seen.problem:
            job.stop = seen.problem
        if seen.signed:
            job.checks.append("It is digitally signed. With a number added, it shows as changed.")
        if seen.others:
            job.checks.append(f"Page 1 has another number like SAP's: {', '.join(seen.others)}.")
        return job

    def _selected(self, number: str, key: str) -> Found | None:
        """The PDF a person selected, also where AP has filed it since."""
        want = self.chosen[key]
        if found := next((f for f in self.files if f.id == want), None):
            return found
        path = self.used.get(number, {}).get(want)
        if path is None or not path.is_file():
            return None
        if found := next((f for f in self.files if f.path == path), None):
            return found
        return self._in_a_vendors(path)

    def _in_a_vendors(self, path: Path) -> Found | None:
        company = next((c for c, ap in self.companies.items() if path.is_relative_to(ap)), "")
        return Found(path, company, PAID, named(path.name)) if company else None

    def _only_here(self, job: Job, number: str) -> None:
        """One SAP number is one invoice: said when AP put it on another PDF before."""
        if number in job.had:
            return
        for path in dict.fromkeys(self.used.get(number, {}).values()):
            if path == job.found.path:
                continue
            other = self._in_a_vendors(path) if path.is_file() else None
            there = self._job(other, use=False) if other else None
            if there and number in there.had:
                job.stop = f"This SAP number is already on {path.stem}. Remove that stamp first."
                return
            if there is None or not there.data:  # renamed, deleted or locked: it cannot be told
                job.doubt = True
                job.checks.append(f"AP put this number on {path.stem} before. Check that PDF.")

    def _row_of(self, found: Found) -> Invoice | None:
        """The tracker row that names this PDF, when there is exactly one."""
        want = alnum(found.path.stem)
        rows = [i for i in self.invoices if i.file_name and alnum(i.file_name) == want]
        rows = [i for i in rows if i.company == found.company] or rows
        return rows[0] if len(rows) == 1 else None

    def _recorded(self, line: RecordedLine, all_lines: list[RecordedLine]) -> None:
        same = [
            x for x in all_lines
            if not line.raw and not x.raw and alnum(x.invoice) == alnum(line.invoice)
        ]  # fmt: skip
        if any(x.number != line.number and same_vendor(x.vendor, line.vendor) for x in same):
            self._blocked(line, "This invoice is in the lines twice, with two SAP numbers.")
            return None
        if any(x.number == line.number and x != line for x in all_lines):
            self._blocked(line, "This SAP number is in the lines for two invoices.")
            return None
        by_hand = line.number in self.chosen
        if by_hand:
            one = self._selected(line.number, line.number)
            fits = [one] if one else []
        else:
            want = alnum(line.invoice)
            fits = [f for f in self.files if want and f.says and alnum(f.says.number) == want]
        if len(fits) > 1:  # house numbers such as RENT-12-2026 are used by several vendors
            for like in (equal_vendor, same_vendor):
                if some := [f for f in fits if like(f.says.vendor, line.vendor)]:
                    fits = some
                    break
        if not fits and by_hand:
            self._blocked(line, "The selected PDF is no longer in Pending or Recorded.")
            return None
        if not fits and line.raw:
            self._blocked(line, "The invoice number could not be read. Select the PDF.")
            return None
        if not fits:
            for row in self.invoices:  # filed already, when the same lines are pasted again
                if alnum(row.number) == alnum(line.invoice) and same_vendor(
                    row.vendor, line.vendor
                ):
                    if isinstance(self._filed(line.number, row), Job):
                        return None
            self._blocked(line, "No PDF in Pending or Recorded has this invoice number.")
            return None
        if len(fits) > 1:
            where = " and ".join(f"{f.company} {f.stage.title()}" for f in fits[:3])
            self._blocked(line, f"{len(fits)} PDFs have this invoice number: {where}.")
            return None
        found = fits[0]
        if (had := self.jobs.get(found.path)) and had.given and line.number not in had.given:
            self._blocked(line, f"Its PDF is already used for SAP {had.given[0]}.")
            return None
        job = self._job(found)
        job.line = line.number
        job.given.insert(0, line.number)
        if job.stop:
            return None
        if job.had[:1] and job.had[0] not in ("", line.number):
            job.stop = f"It is stamped with another SAP number already: {job.had[0]}."
            return None
        self._only_here(job, line.number)
        if job.stop:
            return None
        job.numbers = (line.number, *job.numbers[1:]) if job.numbers else (line.number, "")
        if line.raw:  # there is nothing else to compare
            job.row = next((r for r in self.invoices if r.id == job.invoice_id), None)
            return None
        self._credit(job, line, by_hand)
        says = found.says
        if by_hand and (says is None or alnum(says.number) != alnum(line.invoice)):
            job.checks.append(f"SAP says invoice {line.invoice}.")
        if line.currency and job.currency and line.currency != job.currency.upper():
            job.checks.append(f"SAP has it in {line.currency}, the tracker in {job.currency}.")
        ours = says.vendor if says else job.vendor
        if not same_vendor(ours, line.vendor) and alnum(line.vendor) not in alnum(job.text):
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
        if says and says.day != line.day:
            job.checks.append(f"SAP has the invoice date {_us(line.day)}, the PDF {_us(says.day)}.")
        if not job.text.strip():
            job.notes.append("A scan, so AP could not look for the number on it.")
        elif not on_the_pdf(line.invoice, job.text):
            job.checks.append("AP did not find the invoice number on the PDF.")
        if says and says.amount is not None:
            if job.text.strip() and not amount_on(says.amount, job.text):
                job.notes.append("The amount in its name is not on the PDF.")
            if line.amount is not None and abs(line.amount - says.amount) > 0.005:
                job.checks.append(f"SAP has {line.amount:,.2f}, its name {says.amount:,.2f}.")
        return None

    def _credit(self, job: Job, line: RecordedLine, by_hand: bool = False) -> None:
        """Whose number this is: the tracker row with the pasted invoice number and vendor. The row
        that names the PDF can be another one, when a File Name was copied down."""
        own = next((r for r in self.invoices if r.id == job.invoice_id), None)
        says = job.found.says
        odd = says is None or alnum(says.number) != alnum(line.invoice)
        if by_hand and own and odd:  # it is this PDF's invoice, whatever SAP's text says
            job.row = own
            return
        if own and alnum(own.number) != alnum(line.invoice):
            job.checks.append(
                f"The tracker has this PDF's name on another invoice: {own.vendor} {own.number}."
            )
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

    # -- payments: the person says which invoices each one paid ------------------------------------
    def pay(
        self,
        text: str,
        company: str,
        picks: dict[str, list[str]] | None = None,
        doubts: dict[str, Doubt] | None = None,
    ) -> Plan:
        """The payments of one company. ``picks``: by payment number, the invoices the person
        ticked, any in the tracker; one they did not touch gets AP's suggestion. ``doubts``:
        payments whose suggestion has something to look at first, from ``doubts_in`` of the plan
        before: it is offered, not ticked."""
        self._check()
        for job in self.order:
            if job.found:
                self.jobs.pop(job.found.path, None)
        self.order = []
        lines, unread = read_lines(text)
        lines = list(dict.fromkeys(lines))
        paid = [x for x in lines if isinstance(x, PaidLine)]
        picks = picks or {}
        out = [Payment(line) for line in paid]
        for one in out:
            if sum(x.number == one.line.number for x in paid) > 1:
                one.problem = "This payment number is in the lines twice."
        live = [one for one in out if not one.problem]
        for one in live:
            one.rows = self._open(one.line, company)
        taken: dict[str, str] = {}
        for one in live:  # what the person ticked comes first
            number = one.line.number
            if number in picks:
                one.touched = True
                ids = {r.id for r in one.rows}
                extra = [r for r in self.invoices if r.id in set(picks[number]) - ids]
                one.rows += extra
                one.picked = [r for r in one.rows if r.id in picks[number]]
            else:  # stamped with this payment already
                one.picked = [r for r in one.rows if number in self._stamp_of(r)]
        self._paid_once(live)
        for one in live:
            for row in one.picked:
                taken.setdefault(row.id, one.line.number)
        self._suggest([one for one in live if not one.touched], taken)
        for one in live:
            doubt = (doubts or {}).get(one.line.number)
            if doubt and not one.touched and one.picked:
                one.hint, one.note = one.picked, doubt.why
                one.picked = [r for r in one.picked if r.id in doubt.done]
                for row in one.hint:  # what is only offered is free for another payment
                    if row.id not in doubt.done:
                        taken.pop(row.id, None)
        _join(live)
        by_row: dict[str, Job] = {}
        whose: dict[str, list[str]] = {}
        for one in live:
            for row in one.picked:
                whose.setdefault(row.id, []).append(one.line.number)
        for one in live:
            one.recorded = {r.id for r in one.rows if self._is_recorded(r)}
            own = {r.id for r in one.picked}
            one.taken = {r.id: taken[r.id] for r in one.rows if r.id in taken and r.id not in own}
            for row in one.picked:
                first = by_row.get(row.id)
                if first:
                    job = self._pay_more(first, one.line)
                else:
                    job = self._pay(one.line, row, whose[row.id])
                by_row[row.id] = one.jobs[row.id] = job
        for one in live:  # after all numbers are on: only then is it known what is done
            for row in one.picked:
                job = one.jobs[row.id]
                why = []
                if not job.stop and job.state != "done":
                    why += self._unusual(one.line, row, company)
                if one.state in ("off", "mixed") and not job.stop:
                    why.append(one.says)
                job.checks += [w for w in why if w not in job.checks]
        self._finish_all()
        return Plan(self.order, unread, len(lines) - len(paid), out)

    def _paid_once(self, live: list[Payment]) -> None:
        """An invoice has one payment, or parts: payments that are for nothing else and together
        are no more than it. Else the first one in the lines keeps it."""
        had = [(one, list(one.picked)) for one in live]
        for one, mine in had:
            for row in mine if one.touched else ():
                same = [(x, rows) for x, rows in had if any(r.id == row.id for r in rows)]
                if len(same) == 1 or one.line.number in self._stamp_of(row):
                    continue
                parts = (
                    all(len(rows) == 1 for _, rows in same)
                    and sum(_c(x.line.amount) for x, _ in same) <= _c(row.amount)
                    and not any(withheld([row], x.line.amount) for x, _ in same)
                )
                first = all(x is not one for x, _ in same[1:]) and all(x.touched for x, _ in same)
                if not parts and not first:
                    one.picked = [r for r in one.picked if r.id != row.id]

    def _pdf_of(self, row: Invoice) -> tuple[Found | None, str]:
        """Its PDF in Pending or Recorded, else why there is not one."""
        if row.id in self._pdfs:
            return self._pdfs[row.id]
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
        if len(own) == 1:
            out = own[0], ""
        elif own:
            out = None, f"{len(own)} PDFs fit this invoice."
        elif fits:
            out = None, f"The tracker has it in {row.company}, its PDF is in {fits[0].company}."
        else:
            out = None, ""
        self._pdfs[row.id] = out
        return out

    def _stamp_of(self, row: Invoice) -> tuple[str, ...]:
        """The numbers on its PDF, wherever it is."""
        found, why = self._pdf_of(row)
        if found is None and not why:
            found = self._in_paid(row)
        return self._job(found, use=False).had if found else ()

    def _in_paid(self, row: Invoice) -> Found | None:
        if row.id not in self._filed_at:
            path = find_paid_pdf(
                self.folders, row.company, row.vendor, row.number, row.file_name, own_only=True
            )
            self._filed_at[row.id] = path and Found(path, row.company, PAID, named(path.name))
        return self._filed_at[row.id]

    def _is_recorded(self, row: Invoice) -> bool:
        """The tracker can be behind: its PDF in Recorded, or its SAP number on it, says so too."""
        found, _ = self._pdf_of(row)
        in_recorded = found is not None and found.stage == RECORDED
        return bool(row.date_recorded or in_recorded or "".join(self._stamp_of(row)[:1]))

    def _one_pdf_each(self, way: list[Invoice]) -> bool:
        """Two tracker rows of one PDF are one invoice, so they never add up."""
        paths = [found.path for r in way if (found := self._pdf_of(r)[0])]
        return len(paths) == len(set(paths))

    def _ways(self, one: Payment, taken: dict[str, str]) -> list[list[Invoice]]:
        rows = [r for r in one.rows if r.id not in taken and self._alike(one, r)]
        known = {r.id for r in rows if self._is_recorded(r)}
        return [w for w in fits(one.rest, rows, one.line.day, known) if self._one_pdf_each(w)]

    def _paid(self, row: Invoice, number: str = "") -> bool:
        """Paid by another payment than ``number``: every line of its stamp is filled."""
        had = self._stamp_of(row)
        return bool(had[1:]) and "" not in had[1:] and number not in had

    @staticmethod
    def _unusual(line: PaidLine, row: Invoice, company: str) -> list[str]:
        """Why AP would not have suggested an invoice that a person selected."""
        out = []
        if row.company != company:
            out.append(f"This invoice is in {row.company}, the payment in {company}.")
        if row.payment_date and abs((row.payment_date - line.day).days) > DAYS:
            out.append(f"The tracker has it paid on {_us(row.payment_date)}.")
        if line.currency and row.currency and line.currency != row.currency.upper():
            out.append(f"SAP has the payment in {line.currency}, the tracker in {row.currency}.")
        return out

    def _open(self, line: PaidLine, company: str) -> list[Invoice]:
        """What this payment can have paid: this vendor's invoices that are not paid yet, or for
        which the tracker has that date already."""

        def may(r: Invoice) -> bool:
            if r.company != company or r.stage == "na":
                return False
            if r.payment_date and abs((r.payment_date - line.day).days) > DAYS:
                return False
            if line.currency and r.currency and line.currency != r.currency.upper():
                return False
            return same_vendor(r.vendor, line.vendor)

        rows = [r for r in self.invoices if may(r) and not self._paid(r, line.number)]
        return sorted(
            rows,
            key=lambda r: (r.vendor.casefold(), r.invoice_date or date.max, r.number),
        )

    def _suggest(self, payments: list[Payment], taken: dict[str, str]) -> None:
        """Tick what surely fits. What one payment takes can leave a clear answer for the next;
        what could go two ways goes neither."""
        left = [one for one in payments if one.rest]
        while left:
            ways = {id(one): self._ways(one, taken) for one in left}
            sure = []
            for one in left:
                mine = ways[id(one)]
                ids = {r.id for way in mine for r in way}
                rivals = [
                    x for x in left
                    if x is not one and ids & {r.id for way in ways[id(x)] for r in way}
                ]  # fmt: skip
                if len(mine) == 1 and not rivals:
                    sure.append(one)
                elif mine:
                    one.note = (
                        "Another payment matches the same invoices. Select the correct invoices."
                        if rivals
                        else "More than one combination matches this amount. "
                        "Select the correct invoices."
                    )
                    alone = {w[0].id: w for w in mine if len(w) == 1}
                    one.hint = next(iter(alone.values())) if len(alone) == 1 and not rivals else []
            for one in sure:
                one.picked += ways[id(one)][0]
                one.note, one.hint = "", []
                taken.update({r.id: one.line.number for r in one.picked})
            if not sure:
                break
            left = [one for one in left if one not in sure]
        for one in left:
            if one.note or one.picked:
                continue
            rows = [r for r in one.rows if r.id not in taken and self._alike(one, r)]
            less = [way for way in _groups(rows, one.line.day) if withheld(way, one.line.amount)]
            less = [way for way in less if self._one_pdf_each(way)]
            if len(less) == 1:
                one.hint = less[0]
        self._parts([one for one in left if not (one.note or one.picked or one.hint)], taken)

    def _parts(self, left: list[Payment], taken: dict[str, str]) -> None:
        """Two payments that together come to one invoice: offered, never ticked. What could go
        two ways is not offered."""
        found = []
        for n, one in enumerate(left):
            for other in left[n + 1 :]:
                amount = _c(one.line.amount) + _c(other.line.amount)
                theirs = {r.id for r in other.rows if self._alike(other, r)}
                found += [
                    (one, other, r) for r in one.rows
                    if r.id not in taken and r.id in theirs and _c(r.amount) == amount
                    and self._alike(one, r)
                ]  # fmt: skip
        for one, other, row in found:
            rivals = [
                x for x in found
                if x[2].id == row.id or one in x[:2] or other in x[:2]
            ]  # fmt: skip
            if len(rivals) > 1:
                continue
            for x, y in ((one, other), (other, one)):
                x.hint, x.shares = [row], [y.line.number]
                x.note = f"Together with payment {y.line.number}, this equals one invoice."

    @staticmethod
    def _alike(one: Payment, row: Invoice) -> bool:
        """Only this vendor's are suggested. When one has the very name, not a similar one's."""
        very = any(equal_vendor(r.vendor, one.line.vendor) for r in one.rows)
        return (equal_vendor if very else same_vendor)(row.vendor, one.line.vendor)

    def _pay(self, line: PaidLine, row: Invoice, whose: list[str]) -> Job:
        """``whose``: the payments of this invoice in the lines, this one and any other part."""
        picks = [p for n in whose if (p := f"{n}|{row.id}") in self.chosen]
        pick = picks[0] if picks else f"{line.number}|{row.id}"
        if by_hand := bool(picks):
            found = self._selected(pick.split("|")[0], pick)
            why = "" if found else "The selected PDF is no longer in Pending or Recorded."
            if len({self.chosen[p] for p in picks}) > 1:
                found, why = None, "Its payments have different PDFs selected. Select one of them."
        else:
            found, why = self._pdf_of(row)
        if found is None and not why:
            filed = self._filed(line.number, row)
            if isinstance(filed, Job):
                return filed
            why = filed
        job = self._job(found) if found else None
        if job and job.given:  # two tracker rows, one PDF
            job, why = None, "Another selected invoice has the same PDF."
        if job is None:
            job = self._blocked(line, why)
            job.vendor, job.invoice, job.amount = row.vendor, row.number, row.amount
            job.currency, job.company, job.invoice_id = row.currency, row.company, row.id
            job.line = pick
            return job
        job.row, job.line = row, pick
        job.vendor, job.invoice, job.amount = row.vendor, row.number, row.amount
        job.currency, job.invoice_id = row.currency, row.id
        job.given.append(line.number)
        if job.stop:
            return job
        job.payment = line
        on_it = line.number in job.numbers[1:]  # put on in Acrobat: it still has to move
        if on_it and not by_hand:
            return job
        says = job.found.says
        if by_hand and (says is None or alnum(says.number) != alnum(row.number)):
            job.checks.append(f"The tracker says invoice {row.number}.")
        if by_hand and says and not same_vendor(says.vendor, row.vendor):
            job.checks.append(f"The tracker says {row.vendor}.")
        if by_hand and job.found.company != row.company:
            job.checks.append(
                f"The tracker has it in {row.company}, its PDF is in {job.found.company}."
            )
        if says and says.amount is not None and abs(abs(row.amount) - says.amount) > 0.005:
            job.checks.append(f"The tracker has {row.amount:,.2f}, its name {says.amount:,.2f}.")
        if on_it:
            return job
        paid = [n for n in job.numbers[1:] if n and n not in whose]
        if paid and "" not in job.numbers[1:]:
            job.stop = f"It has a payment number already: {', '.join(paid)}."
            return job
        lines = list(job.numbers) or [""]
        blank = next((k for k in range(1, len(lines)) if not lines[k]), None)
        if blank is None:
            lines.append(line.number)
        else:
            lines[blank] = line.number
        job.numbers = tuple(lines)
        return job

    @staticmethod
    def _pay_more(job: Job, line: PaidLine) -> Job:
        """Another payment of an invoice that a payment in these lines has already."""
        job.given.append(line.number)
        if job.stop:
            return job
        if job.found.stage == PAID:
            if line.number not in job.had:
                job.stop = f"Its PDF is in Paid already, without {line.number}."
            return job
        if job.payment is None or line.day >= job.payment.day:
            job.payment = line  # it is paid on the day of the last one
        if line.number not in job.numbers[1:]:
            lines = list(job.numbers)
            blank = next((k for k in range(1, len(lines)) if not lines[k]), None)
            if blank is None:
                lines.append(line.number)
            else:
                lines[blank] = line.number
            job.numbers = tuple(lines)
        job.notes[:] = [f"Paid by {len(job.given)} payments."]
        return job

    def _filed(self, number: str, row: Invoice) -> Job | str:
        """Its PDF in its vendor's folder with this number on it; else why not."""
        path = find_paid_pdf(self.folders, row.company, row.vendor, row.number, row.file_name)
        if path is None:
            return "Its PDF is not in Pending or Recorded."
        job = self._job(Found(path, row.company, PAID, named(path.name)), use=False)
        if job.stop:
            return job.stop
        if number not in job.had:
            return "Its PDF is in Paid already, without this number."
        job.vendor, job.invoice, job.amount = row.vendor, row.number, row.amount
        job.currency, job.invoice_id, job.row = row.currency, row.id, row
        job.given.append(number)
        return self._job(job.found)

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
                job.stop = "It has no SAP invoice number yet. Stamp that first, in Recorded."
                return
            job.goes = f"{found.company} Pending"
            job.notes.append(
                "Its SAP invoice number is not on it yet, so it stays."
                if job.row and job.row.date_recorded
                else "Paid but not recorded, so it stays."
            )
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
            job.stop = "The path would be too long for Windows. Move it manually."

    def vendor_folders(self, company: str) -> list[str]:
        """The names to select one from."""
        ap = self.companies.get(company)
        tops = [d for d in _list(ap) if VENDOR_FILES in d.name.lower()] if ap else []
        return [d.name for d in _list(tops[0])] if len(tops) == 1 else []

    def _recorded_folder(self, company: str) -> Path | None:
        fits = [d for d in _list(self.companies[company]) if STAGE_NAMES[1] in d.name.lower()]
        return fits[0] if len(fits) == 1 else None

    def _to_vendor(self, job: Job) -> None:
        company, says = job.found.company, job.found.says
        tops = [d for d in _list(self.companies[company]) if VENDOR_FILES in d.name.lower()]
        if len(tops) != 1:
            job.stop = f"The Paid folder of {company} was not found."
            return
        if says is None and job.row and job.row.invoice_date:
            says = Named(job.vendor, job.invoice, job.row.invoice_date, None)
            job.checks.append("Its name has no invoice date, so the month is from the tracker.")
        if says is None:
            job.stop = "Its name has no invoice date, so AP cannot tell its month."
            return
        job.to_vendor = True
        vendors = _list(tops[0])
        known = self.setup.vendor_folders.get(company, {})
        want = {says.vendor.casefold(), known.get(says.vendor, says.vendor).casefold()}
        own = [v for v in vendors if v.name.casefold() in want]
        if known.get(says.vendor):
            own = [v for v in own if v.name.casefold() == known[says.vendor].casefold()]
        if (picked := self.into.get(job.key)) is not None:
            own = [v for v in vendors if v.name == picked]
            if not own:
                job.stop = f"The folder “{picked}” is no longer in {company} Paid."
                return
        if not own:
            near = [v for v in vendors if same_vendor(v.name, says.vendor)]
            close = difflib.get_close_matches(says.vendor, [v.name for v in vendors], 3, 0.6)
            near += [v for v in vendors if v.name in close and v not in near]
            if len(near) != 1:
                job.stop = (
                    f"{len(near)} folders in {company} Paid could be this vendor’s."
                    if near
                    else f"{company} Paid has no folder for {says.vendor}."
                )
                return
            own = near
            job.checks.append(f"Folder matched by name: “{near[0].name}”.")
        job.target = self._month(own[0], company, says.day)
        inside = job.target.relative_to(tops[0]).as_posix().replace("/", "\\")
        job.goes = f"{company} Paid\\{inside}"
        if not job.target.is_dir():
            job.notes.append("A new month folder will be created.")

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


def _join(payments: list[Payment]) -> None:
    """Payments with an invoice in common are looked at together."""
    groups: list[list[Payment]] = []
    for one in payments:
        ids = {r.id for r in one.picked}
        near = [g for g in groups if any(ids & {r.id for r in x.picked} for x in g)]
        groups = [g for g in groups if not any(g is x for x in near)]
        groups.append([x for g in near for x in g] + [one])
    for group in groups:
        if len(group) > 1:
            for one in group:
                one.together = group
                one.shares = [x.line.number for x in group if x is not one]


def _c(amount: float) -> int:
    """In cents, so sums are exact."""
    return int(round(_cents(amount) * 100))


def _groups(rows: list[Invoice], day: date) -> list[list[Invoice]]:
    """Each invoice, all with the payment's date in the tracker, and all: one currency at a time."""
    out = [[r] for r in rows]
    for money in sorted({(r.currency or "").upper() for r in rows}):
        same = [r for r in rows if (r.currency or "").upper() == money]
        for some in ([r for r in same if r.payment_date == day], same):
            if len(some) > 1 and some not in out:
                out.append(some)
    return out


def _sums(rows: list[Invoice], amount: int) -> list[list[Invoice]]:
    """Every set of these invoices that comes to the amount."""
    if len(rows) > MOST:  # among so many, some set would fit by accident
        some = [[r] for r in rows] + [rows]
        some = [way for way in some if sum(_c(r.amount) for r in way) == amount]
        # the same one twice: it is not the only way
        return [*some, some[0]] if len(some) == 1 and _more_ways(rows, amount) else some
    cents, out = [_c(r.amount) for r in rows], []
    for mask in range(1, 1 << len(rows)):
        if sum(c for n, c in enumerate(cents) if mask >> n & 1) == amount:
            out.append([r for n, r in enumerate(rows) if mask >> n & 1])
    return out


def _more_ways(rows: list[Invoice], amount: int) -> bool:
    """More than one set comes to the amount, or there are too many sums to be sure."""
    cents = [_c(r.amount) for r in rows if _c(r.amount)]
    low, high = sum(c for c in cents if c < 0), sum(c for c in cents if c > 0)
    ways = {0: 1}  # by sum, how many sets give it: 1, or 2 for more
    for c in cents:
        low, high = low - min(c, 0), high - max(c, 0)
        new = dict(ways)
        for total, n in ways.items():
            new[total + c] = min(2, new.get(total + c, 0) + n)
        ways = {t: n for t, n in new.items() if low <= amount - t <= high}
        if len(ways) > SUMS:
            return True
    return ways.get(amount, 0) > 1


def fits(
    amount: int, rows: list[Invoice], day: date, recorded: Iterable[str] = ()
) -> list[list[Invoice]]:
    """The sets of invoices a payment of ``amount`` cents can have paid, from the surest kind there
    is: those with its date in the tracker, then the recorded ones, then any. One set: that is it.
    ``recorded``: ids of those the tracker does not have as recorded yet."""
    recorded = set(recorded)
    kinds = [
        [r for r in rows if r.payment_date == day],
        [r for r in rows if r.date_recorded or r.payment_date or r.id in recorded],
        rows,
    ]
    dated = kinds[0]
    if len({(r.currency or "").upper() for r in dated}) == 1:
        if sum(_c(r.amount) for r in dated) == amount:
            return [dated]
    for kind in kinds:
        found: list[list[Invoice]] = []
        for money in sorted({(r.currency or "").upper() for r in kind}):
            found += _sums([r for r in kind if (r.currency or "").upper() == money], amount)
        if found:
            return found
    return []


def withheld(some: list[Invoice], amount: float) -> bool:
    """What is paid when tax is withheld, in a company where that happens."""
    if not some or some[0].company not in WITHHELD:
        return False
    rate = WITHHELD[some[0].company]  # the tax or what is left can be the one that is rounded
    sums = [sum(r.amount for r in some)], [r.amount for r in some]
    nets = [sum(_cents(x * (1 - rate)) for x in xs) for xs in sums]
    nets += [sum(x - _cents(x * rate) for x in xs) for xs in sums]
    return any(abs(x - amount) < 0.005 for x in nets)


_looks: dict[str, fillsign.Look] = {}


def _look(data: bytes) -> fillsign.Look:
    """What is on a PDF, read once for as long as it stays the same: every tick looks again."""
    key = digest(data)
    if key not in _looks:
        if len(_looks) > 500:
            _looks.clear()
        _looks[key] = fillsign.look(data)
    return _looks[key]


def _cents(amount: float) -> float:
    """Rounded to cents, half away from zero, as SAP does: 0.125 is 0.13."""
    return math.copysign(math.floor(abs(amount) * 100 + 0.5 + 1e-6) / 100, amount)


def _us(day: date) -> str:
    return f"{day.month}/{day.day}/{day.year}"
