"""New Invoices: what the page gets, and what is kept of each PDF that was read.

Dates are ISO text, amounts are numbers rounded to cents. All text from an email or a PDF is plain
text: the page escapes it like everything else.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from ap.model import M

Value = str | float | None
Origin = Literal["printed", "suggested", "typed", "empty"]
MarkKind = Literal["No PO", "Credit Memo", "In Tracker", "Duplicate", "Scan"]


class Box(M):
    """A place on a page as it is seen, in parts of its width and height (0 to 1)."""

    page: int  # from 1
    left: float
    top: float
    right: float
    bottom: float


class Choice(M):
    """One possible value of a field, and where it comes from."""

    value: str | float
    note: str = ""  # "Printed on page 1", "Suggested from the PO"
    box: Box | None = None
    vendor_id: str = ""  # of a vendor


class Field(M):
    """``value`` is empty when nothing is known, or when ``options`` has two that are possible."""

    value: Value = None
    origin: Origin = "empty"
    note: str = ""
    box: Box | None = None
    options: list[Choice] = []
    warnings: list[str] = []  # said under the field; none of them stops a save


class ItemMark(M):
    kind: MarkKind
    detail: str = ""
    rows: list[int] = []  # the tracker's
    items: list[str] = []  # other new invoices, by id
    same_amount: bool = False  # In Tracker: with this amount


class FromEmail(M):
    """An email that has the PDF. ``file`` is its name in the email folder."""

    file: str
    subject: str = ""
    sender: str = ""
    address: str = ""
    received: date | None = None
    pdf_name: str = ""


FIELDS = (
    "company", "vendor", "vendor_id", "number", "invoice_date", "received", "currency", "amount",
    "tax", "gst", "qst", "prpo", "requestor", "description",
)  # fmt: skip


class SavedCopy(M):
    """A copy of the PDF that AP saved, still where it was put. It waits for its tracker row."""

    id: str
    name: str
    company: str
    at: datetime
    act: str = ""  # its Undo; empty for a file that was there already
    late: bool = False  # days have passed, and the tracker still does not show it


class OtherPdf(M):
    id: str
    name: str
    pages: int = 0
    kind: Literal["goods_receipt", "scan", "other"] = "other"
    note: str = ""


class NewInvoice(M):
    id: str  # of the PDF's content, so the same PDF in two emails is one item
    pdf_name: str
    pages: int = 0
    problem: str = ""  # why the PDF could not be read; its fields are empty then
    pages_without_text: list[int] = []
    emails: list[FromEmail] = []
    marks: list[ItemMark] = []
    company: Field = Field()  # as the tracker writes it: "1391 - US"
    vendor: Field = Field()
    vendor_id: Field = Field()
    number: Field = Field()
    invoice_date: Field = Field()
    received: Field = Field()
    currency: Field = Field()
    amount: Field = Field()
    tax: Field = Field()
    gst: Field = Field()
    qst: Field = Field()
    prpo: Field = Field()
    requestor: Field = Field()
    description: Field = Field()
    others: list[OtherPdf] = []  # the other PDFs of its emails
    file_name: str = ""  # with .pdf; empty while something it needs is missing
    file_name_problem: str = ""
    # "enter": saved, and the tracker does not have it yet, or has it with another amount
    state: Literal["to_save", "enter", "done", "aside"] = "to_save"
    saved: list[SavedCopy] = []


class NotInvoice(M):
    """An email without a PDF."""

    file: str
    subject: str = ""
    sender: str = ""
    received: date | None = None
    reason: str = ""


class Unread(M):
    """An email that could not be read now. It stays in the list and is tried again."""

    file: str
    reason: str


class NewInvoices(M):
    items: list[NewInvoice] = []  # the newest first
    not_invoices: list[NotInvoice] = []
    unread: list[Unread] = []
    warnings: list[str] = []  # about an email of which only a part was read
    reading: bool = False
    read: int = 0  # emails read so far, of ``total``
    total: int = 0


# -- what is kept of an email and a PDF ------------------------------------------------------------
class KeptPdf(M):
    id: str
    name: str
    sender: str = ""  # of the email it came with, which can be one inside the saved one
    address: str = ""
    problem: str = ""


class KeptEmail(M):
    file: str
    subject: str = ""
    sender: str = ""
    address: str = ""
    at: datetime | None = None
    pdfs: list[KeptPdf] = []
    others: list[str] = []  # names of its other files
    link: bool = False
    protected: bool = False
    problems: list[str] = []


class Hit(M):
    """One labelled value. ``rank``: 0 its own label says it; 1 a plainer label, used when there is
    no 0; 2 only ever offered. ``values``: the ways it can be read, the likeliest first."""

    values: list[str | float]
    rank: int = 0
    box: Box


class Line(M):
    """A printed line, with where each of its words starts and stands."""

    text: str
    page: int
    top: float
    bottom: float
    words: list[tuple[int, float, float]]  # start in ``text``, left, right


class Printed(M):
    """What a PDF prints, before anything is known of the tracker or SAP."""

    problem: str = ""
    pages: int = 0
    without_text: list[int] = []
    kind: Literal["invoice", "goods_receipt", "other", "unknown"] = "unknown"
    credit: bool = False  # it says so in a heading
    invoice: bool = False  # and so does "Invoice"
    numbers: list[Hit] = []
    dates: list[Hit] = []
    totals: list[Hit] = []
    currencies: list[Hit] = []
    refs: list[Hit] = []  # ten digits like a PO or PR; rank 0 beside a label, 2 without
    other_pos: list[Hit] = []  # labelled as a PO, and not one of SAP
    requestors: list[Hit] = []
    descriptions: list[Hit] = []
    payees: list[Hit] = []  # names that may be the vendor's, the likeliest first
    taxes: dict[str, Any] = {}  # ap.taxes.Found
    spots: dict[str, Box] = {}  # "gst|50.00" -> where that amount is
    lines: list[Line] = []  # of the first and the last page, to find a vendor's name in

    @property
    def scan(self) -> bool:
        nothing = not (self.numbers or self.totals)
        return bool(self.without_text) and (1 in self.without_text or nothing)
