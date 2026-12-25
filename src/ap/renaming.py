"""File Issues, Rename: a misnamed PDF gets the File Name the tracker has, when a person clicks.

``plan`` only reads. Each misnamed PDF is one ``Rename``, with the old and the new name to show
before the click. When it is not certain that the name is this PDF's, it is blocked and says why.
AP never changes the tracker's name to make it fit. The renaming, the history and Undo are the
stamper's (``ap.stamping``).
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from ap.errors import APError
from ap.export import ILLEGAL_NAME, RESERVED
from ap.folders import Folders
from ap.io import invoice_pdfs
from ap.io.invoice_pdfs import InvoicePdfs, digest
from ap.io.safe import read_steady
from ap.listing import HOUSE_NAME, PaidRow, alnum, list_pdfs, stem, words
from ap.model import FileIssue, Invoice, RenameRow
from ap.moving import number_checks
from ap.sap_numbers import PAID, PENDING, RECORDED, Found, Job, _look, named

# many vendors can have one of these, however long (as in ap/engine/audit.py)
MADE_UP = re.compile(r"(RENT|ELEC|EXPENSE|UTIL|WATER|INTERNET|INS)-", re.I)
FIX = "Correct it in the tracker first."


@dataclass(frozen=True)
class Row:
    """What a name needs of a tracker row."""

    company: str
    vendor: str
    vendor_id: str
    number: str
    file_name: str
    stage: str
    day: date | None  # its Invoice Date
    amount: float

    @classmethod
    def of(cls, i: Invoice) -> Row:
        stage = _stage(i.date_recorded, i.payment_date)
        return cls(i.company, i.vendor, i.vendor_id.strip(), i.number, i.file_name, stage,
                   i.invoice_date, i.amount)  # fmt: skip

    @classmethod
    def read(cls, r: dict) -> Row:
        """A row as ``Copies.rows_now`` gives it."""
        return cls(
            r["Company"], r["Vendor Name"], r["Vendor ID"], r["Invoice #"], r["File Name"],
            _stage(r["Date Recorded"], r["Payment Date"]), r["Invoice Date"], r["Amount"],
        )  # fmt: skip


def _stage(recorded: object, paid: object) -> str:
    return PENDING if not recorded else PAID if paid else RECORDED


@dataclass
class Rename:
    issue: FileIssue
    job: Job
    checks: list[str] = field(default_factory=list)

    @property
    def id(self) -> str:
        """The same only while everything about it is: what the person saw is what is done."""
        job = self.job
        parts = [self.issue.key, str(job.found and job.found.path), digest(job.data)]
        parts += [job.rename_to, job.stop, *self.checks]
        return digest("\n".join(parts).encode("utf-8", "surrogatepass"))[:24]

    def row(self) -> RenameRow:
        return RenameRow(
            key=self.issue.key,
            id=self.id,
            state="blocked" if self.job.stop else "check" if self.checks else "ready",
            was=self.job.found.path.name if self.job.found else "",
            name=self.job.rename_to,
            why=[self.job.stop] if self.job.stop else self.checks,
        )


def new_name(file_name: str) -> str:
    """The PDF's name from the tracker's File Name. It is used exactly as it is, or not at all."""
    text = re.sub(r"\.pdf$", "", file_name.strip(), flags=re.I)
    if not text.strip():
        raise APError("no_name", "The tracker’s File Name is blank. Enter it first.")
    if any(unicodedata.category(c)[0] in "CZ" and c != " " for c in text):
        raise APError(
            "bad_name", f"The tracker’s File Name has a hidden character or a line break. {FIX}"
        )
    if bad := ILLEGAL_NAME.search(text):
        raise APError(
            "bad_name",
            f"The tracker’s File Name has a character Windows does not allow: {bad[0]} {FIX}",
        )
    if text[-1] in " .":
        raise APError("bad_name", f"The tracker’s File Name ends with a space or a period. {FIX}")
    if RESERVED.match(text.split(".")[0].rstrip()) or text.startswith("~$"):
        raise APError(
            "bad_name", f"Windows does not allow the tracker’s File Name “{text}”. {FIX}"
        )
    return text + ".pdf"


def plan(
    folders: Folders,
    issues: Iterable[FileIssue],
    paths: dict[str, str],
    invoices: Iterable[Invoice],
    rows: list[Row],
    *,
    sleep: Callable[[float], None],
) -> list[Rename]:
    """``paths``: by file id, where each PDF is. ``rows``: the tracker's, as it is now."""
    by_id = {i.id: i for i in invoices}
    some = [
        (i, by_id[i.invoice_id], Path(paths[i.file_id]))
        for i in issues
        if i.kind == "rename" and i.invoice_id in by_id and i.file_id in paths
    ]
    if not some:
        return []
    paid = [PaidRow(i.company, i.vendor) for _, i, _ in some if i.date_recorded and i.payment_date]
    listing = list_pdfs(folders, dict.fromkeys(paid))
    pdfs = [Path(f.folder) / f.rel for f in listing.files]
    times = Counter(issue.key for issue, _, _ in some)
    out = []
    for issue, invoice, path in some:
        job = Job(invoice.vendor, invoice.number, invoice.amount, invoice.currency,
                  invoice.company, invoice.id, row=invoice)  # fmt: skip
        one = Rename(issue, job)
        try:
            row = _row_of(invoice, rows)
            if times[issue.key] > 1:  # the page knows an issue only by its key
                raise APError("unsure", "Several PDFs fit this invoice. Rename the right one "
                              "manually.")  # fmt: skip
            job.rename_to = new_name(row.file_name)
            job.found = Found(InvoicePdfs(folders).check(path), row.company, row.stage,
                              named(path.name))  # fmt: skip
            _only_one(row, path, rows, pdfs, folders.companies().get(row.company))
            if listing.warnings:  # a PDF that was not seen could fit too
                raise APError("folder", f"{listing.warnings[0]} Is OneDrive running?")
            _free(path, job.rename_to)
            job.data, _ = read_steady(
                path, "The PDF", waits=(0.3, 1.0), sleep=sleep, check=lambda b: b"%PDF" in b[:1024]
            )
            job.had = job.numbers = _look(job.data).stamp.numbers
        except APError as exc:
            job.stop = exc.message
        except OSError:
            job.stop = "The PDF’s folder could not be read. Is OneDrive running?"
        else:
            one.checks = _checks(row, job)
        out.append(one)
    return out


def _row_of(invoice: Invoice, rows: list[Row]) -> Row:
    """The invoice's row in the tracker as it is now."""
    number = alnum(invoice.number)
    if not number:
        raise APError("no_number", "The tracker has no invoice number for it. Enter it first.")
    same = [r for r in rows if alnum(r.number) == number and _same_vendor(r, invoice)]
    if not same:
        raise APError("changed", "This invoice is not in the tracker any more. Refresh.")
    if len(same) > 1:
        raise APError(
            "unsure", "This invoice is in the tracker more than once, so its name is not certain."
        )
    return same[0]


def _same_vendor(row: Row, invoice: Invoice) -> bool:
    if row.vendor_id and row.vendor_id == invoice.vendor_id.strip():
        return True
    return alnum(row.vendor) == alnum(invoice.vendor) or bool(
        words(row.vendor) & words(invoice.vendor)
    )


def _says(path: Path) -> list[tuple[str, str]]:
    """The vendor and the invoice number in a PDF's name, in each way it can be read."""
    out = []
    if m := HOUSE_NAME.match(path.stem):
        out.append((m["vendor"], alnum(m["inv"])))
    if says := named(path.name):
        out.append((says.vendor, alnum(says.number)))
    return out


def _fits(path: Path, row: Row) -> bool:
    if row.file_name and stem(path.name) == stem(row.file_name):
        return True
    number = alnum(row.number)
    long = len(number) >= 6 and not MADE_UP.search(row.number)
    return bool(number) and any(
        n == number and (long or words(vendor) & words(row.vendor))
        for vendor, n in _says(path)
    )


def _loose(number: str) -> re.Pattern:
    """The number as a word of its own, with any dashes and spaces in it. 88 alone is not the 88
    of HF-88; HF-88 can stand after a word and a dash."""
    letters, plain = re.search(r"[^\W\d_]", number), alnum(number)
    if letters or len(plain) >= 4:
        body = r"[-–\s./_#]*".join(plain)
    else:  # a short one is easily something else
        body = r"[\W_]+".join(t for t in re.split(r"[\W_]+", number) if t)
    before = r"\d" if letters else r"[^\W_]"
    return re.compile(rf"(?<![^\W_])(?<!{before}[-–.,/#]){body}(?![^\W_])(?![-–.,/#]\d)", re.I)


# INV-4471 is 4471 to some
PREFIX = re.compile(r"(?<![^\W_])(?:inv(?:oice)?|cr|no)[-–\s._#]*(?=\d)", re.I)
# what stands in a name and is no invoice number: a date, an amount, "(1)" of a second copy
NO_NUMBER = re.compile(
    r"(?<![^\W_])(?<![^\W_][-./])\d{1,2}([-./_])\d{1,2}\1\d{2,4}(?!\d)"
    r"|[$€£]\s?\(?\d[\d,]*(?:\.\d+)?|(?<![\w.,-])\d[\d,]*\.\d{2}(?![\w-])|\(\d\)\s*$"
)


def _holds(name: str, number: str) -> str | None:
    """The rest of a name in which the number stands, however it is written."""
    text = NO_NUMBER.sub(" | ", name)
    for n, t in ((number, text), (PREFIX.sub("", number), PREFIX.sub(" ", text))):
        pattern = _loose(n)
        if pattern.search(t):
            return pattern.sub(" ", t).replace("_", " ")
    return None


def _may_fit(path: Path, row: Row, rows: list[Row]) -> bool:
    """The number stands in its name in some way, and it is not clearly another vendor's or
    invoice's."""
    rest = _holds(path.stem, row.number)
    if rest is None or any(_fits(path, r) for r in rows if r is not row):
        return False
    if words(rest) & words(row.vendor):
        return True
    says = [w for v, _ in _says(path) if (w := words(v))]
    others = [w for r in rows if (w := words(r.vendor))]
    return not any(o <= words(rest) or any(w <= o for w in says) for o in others)


def _only_one(
    row: Row, path: Path, rows: list[Row], pdfs: list[Path], company: Path | None
) -> None:
    """One invoice, one PDF and one name, or none of it is certain."""
    for other in rows:
        if other is row:
            continue
        if _fits(path, other):
            raise APError("unsure", f"{other.vendor} {other.number} fits this PDF too.")
        if other.file_name and stem(other.file_name) == stem(row.file_name):
            raise APError("unsure", f"{other.vendor} {other.number} has the same File Name in the "
                          "tracker.")  # fmt: skip
    if any(
        p != path
        and (_fits(p, row) or company and p.is_relative_to(company) and _may_fit(p, row, rows))
        for p in pdfs
    ):
        raise APError(
            "unsure", "Another PDF fits this invoice too. Compare them and rename the right one "
            "manually.",
        )  # fmt: skip
    name = Path(new_name(row.file_name))
    says = {n for _, n in _says(name)}
    if alnum(row.number) in says:
        return
    if not says or _holds(name.stem, row.number) is not None:
        raise APError(
            "unsure", "The format of the tracker’s File Name could not be read, so its number "
            "is not certain. Rename the PDF manually.",
        )  # fmt: skip
    raise APError(
        "unsure", f"The tracker’s File Name does not show the invoice number {row.number}. "
        "Check the tracker first.",
    )  # fmt: skip


def _free(path: Path, name: str) -> None:
    if name == path.name:
        raise APError("done", "The PDF has this name already.")
    if len(str(path.with_name(name))) > invoice_pdfs.LONGEST or len(name) > 255:
        raise APError("too_long", "The path would be too long for Windows. Rename it manually.")
    if len(str(path)) > invoice_pdfs.LONGEST:
        raise APError("too_long", "The current path is too long for Windows, so Undo could not "
                      "restore it. Rename it manually.")  # fmt: skip
    if path.is_file() and invoice_pdfs.taken(path, name):
        raise APError("taken", "A file with this name is in the folder already.")


def _checks(row: Row, job: Job) -> list[str]:
    out = []
    says = _says(job.found.path)
    if says and not any(words(v) & words(row.vendor) for v, _ in says):
        out.append(f"The PDF’s name says vendor {says[-1][0]}. Check that it is this invoice.")
    name, row_day, amount = named(job.rename_to), row.day, row.amount
    off = []
    if name and row_day and name.day != row_day:
        off.append("Invoice Date")
    if name and name.amount is not None and abs(name.amount - abs(amount)) > 0.005:
        off.append("Amount")
    if off:
        out.append(f"The tracker’s File Name differs from its {' and '.join(off)}. Check them "
                   "first.")  # fmt: skip
    return out + number_checks(row.stage, job.had)


def said(one: Rename) -> str:
    return f"Renamed {one.job.vendor} {one.job.invoice}, previously “{one.job.found.path.name}”"
