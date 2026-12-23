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
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from ap import fillsign
from ap.errors import APError
from ap.folders import Folders, _dirs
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
PENDING, RECORDED = "pending", "recorded"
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


def _names(vendor: str) -> set[str]:
    """A vendor's name with and without what stands in brackets, and that alone."""
    plain = re.sub(r"\(.*?\)", "", vendor)
    found = {alnum(vendor), alnum(plain), *map(alnum, re.findall(r"\((.*?)\)", vendor))}
    return {n for n in found if len(n) >= 3}


def same_vendor(a: str, b: str) -> bool:
    return any(x in y or y in x for x in _names(a) for y in _names(b))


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

    @property
    def stamps(self) -> bool:
        return self.numbers != self.had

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
        parts += [self.stop, *self.checks, self.vendor, self.invoice]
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
        for code, ap in self.companies.items():
            for sub in _dirs(ap):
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
                self._finish(job)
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
            fits = [f for f in fits if same_vendor(f.says.vendor, line.vendor)] or fits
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
        says = found.says
        if not same_vendor(says.vendor, line.vendor) and alnum(line.vendor) not in alnum(job.text):
            job.checks.append(f"SAP says {line.vendor}.")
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
                job.notes.append(f"SAP has {line.amount:,.2f}, its name {says.amount:,.2f}.")
        return None

    # -- payments: matched to the tracker's Payment Date, vendor and amount ----------------------
    def _payments(self, lines: list[PaidLine]) -> None:
        rows = [i for i in self.invoices if i.payment_date]
        used: set[str] = set()
        for n, line in enumerate(lines):
            if any(x.number == line.number for x in lines[:n] + lines[n + 1 :]):
                self._blocked(line, "This payment number is in the lines twice.")
                continue
            hits, note, why = self._paid_rows(line, [r for r in rows if r.id not in used], lines, n)
            if not hits:
                self._blocked(line, why)
                continue
            used.update(r.id for r in hits)
            for row in hits:
                self._pay(line, row, note)

    def _paid_rows(self, line, rows, lines, n) -> tuple[list[Invoice], str, str]:
        near = [
            r for r in rows
            if abs((r.payment_date - line.day).days) <= 3 and same_vendor(r.vendor, line.vendor)
        ]  # fmt: skip
        for exact in (True, False):
            some = [r for r in near if not exact or r.payment_date == line.day]
            note = "" if exact else "The tracker's Payment Date is a few days off."
            one = [r for r in some if abs(r.amount - line.amount) < 0.005]
            alike = [
                x for x in lines[n:]
                if (x.day, x.amount) == (line.day, line.amount)
                and same_vendor(x.vendor, line.vendor)
            ]  # fmt: skip
            if len(one) == 1:
                return one, note, ""
            if one and len(one) == len(alike):
                return one[:1], "Payments of the same amount: AP took them in your order.", ""
            if one:
                return [], "", f"{len(one)} invoices in the tracker fit this payment."
            together = [
                [r for r in some if r.company == c] for c in sorted({r.company for r in some})
            ]
            fits = [g for g in together if abs(sum(r.amount for r in g) - line.amount) < 0.005]
            if len(fits) == 1:
                return fits[0], note, ""
            if fits:
                return [], "", "Invoices in more than one company fit this payment."
        return (
            [],
            "",
            (
                "The tracker has no invoice with this vendor, amount and Payment Date. "
                "Enter the date in the tracker first."
            ),
        )

    def _pay(self, line: PaidLine, row: Invoice, note: str) -> None:
        want = alnum(row.file_name)
        fits = [f for f in self.files if want and alnum(f.path.stem) == want]
        fits = fits or [
            f for f in self.files
            if f.says and alnum(f.says.number) == alnum(row.number)
            and same_vendor(f.says.vendor, row.vendor)
        ]  # fmt: skip
        if len(fits) != 1:
            why = f"{len(fits)} PDFs fit this invoice." if fits else self._filed(line.number, row)
            if why:
                self._blocked(line, why)
                job = self.order[-1]
                job.vendor, job.invoice, job.amount = row.vendor, row.number, row.amount
                job.currency, job.company, job.invoice_id = row.currency, row.company, row.id
            return
        job = self._job(fits[0])
        job.given.append(line.number)
        if job.stop:
            return
        if note:
            job.checks.append(note)
        if line.number in job.numbers[1:]:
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
        fits = [d for d in _dirs(self.companies[company]) if STAGE_NAMES[1] in d.name.lower()]
        return fits[0] if len(fits) == 1 else None

    def _to_vendor(self, job: Job) -> None:
        company, says = job.found.company, job.found.says
        tops = [d for d in _dirs(self.companies[company]) if VENDOR_FILES in d.name.lower()]
        if says is None or len(tops) != 1:
            job.stop = (
                f"The Paid folder of {company} was not found."
                if says
                else "Its name has no invoice date, so AP cannot tell its month."
            )
            return
        vendors = _dirs(tops[0])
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
        subs = [d.name for d in _dirs(vendor)]
        long = f"{day:%m %Y}"
        if any(re.fullmatch(r"\d\d \d{4}", s) for s in subs):
            return vendor / long
        years = [d for d in _dirs(vendor) if re.fullmatch(r"\d{4}", d.name)]
        months = [m.name for y in years for m in _dirs(y)]
        short = any(re.fullmatch(r"\d\d", m) for m in months)
        full = any(re.fullmatch(r"\d\d \d{4}", m) for m in months)
        if short and not full or (company in SHORT_MONTHS and not full):
            return vendor / f"{day.year}" / f"{day:%m}"
        return vendor / f"{day.year}" / long


def _us(day: date) -> str:
    return f"{day.month}/{day.day}/{day.year}"
