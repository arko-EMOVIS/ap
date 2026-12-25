"""The contract between the engine, the app's services and the page.

``Snapshot`` is everything the page draws. The engine makes ``Review`` (most of it); the service
adds the tracker's invoices, the marks, the metrics and the run facts. The page gets
``Snapshot.model_dump(mode="json")``: dates are ISO text, money is a number rounded to cents.
Money of different currencies is never added together.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator

Money = Annotated[float, AfterValidator(lambda v: round(v, 2) + 0.0)]
Stage = Literal[
    "vendor_setup", "no_po", "approval", "waiting_gr", "ready", "to_pay", "paid", "na"
]  # fmt: skip
MarkStatus = Literal["done", "wrong", "emailed"]


class M(BaseModel):
    model_config = ConfigDict(extra="forbid")


# -- marks: what the person said about an item ---------------------------------------------
def same_part(amount: float | None, billed: float, moved: bool) -> bool:
    """What was said about a person's part when ``amount`` was billed still counts."""
    return not moved if amount is None else round(amount, 2) == round(billed, 2)


class Mark(M):
    status: MarkStatus
    note: str = ""
    at: datetime
    label: str = ""  # the item in words, so the file can be read by a person and by Claude
    amount: Money | None = None  # what was billed, for a person's part of a shared invoice
    vendor: str = ""  # when the invoice had no Vendor ID
    since: datetime | None = None  # when it was first said, for one that an Undo brought back

    def is_about(self, billed: float, moved: bool) -> bool:
        """The mark is on this part as it is now. One that was made when another amount was billed
        is not; one from before marks had an amount is, unless a line was given away since."""
        return same_part(self.amount, billed, moved)


# -- evidence ------------------------------------------------------------------------------
class GrDoc(M):
    """One goods receipt document line, or a reversal (negative amount)."""

    doc: str
    date: date | None
    reference: str = ""
    amount: Money
    currency: str
    posted_by: str = ""
    text: str = ""
    counts_for: str = ""  # invoice id, when it is known which invoice the GR is for
    counts_label: str = ""  # "77120, waiting", "77031, recorded", "Not used yet", "Reversed"


class Check(M):
    """One line of "Does It Match?"."""

    label: str
    invoice: str  # what the invoice or the tracker says
    sap: str  # what SAP says
    result: Literal["ok", "check", "wrong"]
    note: str = ""


class Change(M):
    """One tracker cell to change. ``key`` is the mark key: invoice|vendor id|field|value."""

    key: str
    invoice_id: str
    field: Literal["PR/PO", "GR", "GST", "QST"]
    column: str  # the tracker's column letter, found from the header row
    row: int
    now: str
    # exactly what to paste, in the tracker's notation. Empty: only a tax AP could not read
    to: str
    title: str  # "GR Posted", "PR Became a PO": Title Case, a few words
    why: str  # one or two plain sentences
    next: str  # what happens after the change
    sure: bool  # False: a suggestion to check first
    confidence: Literal["High", "Medium", "Low"]
    checks: list[Check] = []
    po_numbers: list[str] = []  # into Snapshot.pos / .prs, the ones this change is about
    gr_docs: list[str] = []  # the GR documents that settle it
    printed: str = ""  # the words Claude read on the PDF that support it
    no_tax_key: str = ""  # GST and QST: the mark that says this vendor charges neither


class Checked(M):
    """An item marked Done, checked against the tracker or the folders as they are now."""

    key: str
    invoice_id: str
    kind: Literal["change", "file", "gr_request"]
    label: str
    ok: bool
    detail: str


# -- purchase orders -----------------------------------------------------------------------
class Queued(M):
    invoice_id: str
    amount: Money  # net of GST and QST
    fits: bool = True  # the PO has room for this one, after the ones before it


class PoMonth(M):
    """The invoices on a PO that are dated in one month."""

    month: str  # "2026-11"
    amount: Money | None  # None: on several POs, and nothing says how much is on this one
    state: Literal["recorded", "ready", "waiting", "none"]  # none: no invoice is dated in it
    invoice_ids: list[str] = []


class PoMonths(M):
    """``usual`` is None when the PO is not billed about every month for about the same, or when it
    is not clear what is left: then nothing is said about the months to come."""

    months: list[PoMonth]  # up to 12, oldest first, to the last one with an invoice
    usual: Money | None = None  # the median month, or the newest when that is more
    covers: int | None = None  # how many more fit after the waiting invoices; 0: less than one
    last: str = ""  # the last month it covers


class PurchaseOrder(M):
    number: str
    company: str
    vendor: str
    vendor_id: str
    status: str  # SAP's words, spelled properly
    usable: bool
    currency: str
    text: str
    owner: str  # who posts the GR
    coding: str = ""
    delivery_date: date | None = None
    value: Money
    received: Money
    invoiced: Money
    open_gr: Money  # received, not invoiced yet
    left: Money  # value not invoiced yet
    left_after: Money  # after every waiting invoice
    room: Money = 0  # what can still be received, without closed lines
    lane: Literal["short", "low", "approval", "closed_wbs", "ok"]
    note: str = ""  # "Room for about 1 more invoice"
    grs: list[GrDoc] = []  # newest first
    queue: list[Queued] = []  # the invoices waiting on it, oldest first
    by_month: PoMonths | None = None  # made by the service from the invoices


class PurchaseRequest(M):
    number: str
    company: str
    vendor: str
    status: str
    approved: bool
    to_convert: bool  # approved requisition with no PO yet: a person converts it
    currency: str
    text: str
    owner: str
    value: Money
    delivery_date: date | None = None
    po: str = ""
    note: str = ""
    invoice_ids: list[str] = []  # named in the tracker
    suggested_for: list[str] = []


# -- files ---------------------------------------------------------------------------------
class FileIssue(M):
    key: str
    invoice_id: str = ""  # empty: a PDF no tracker row explains
    kind: Literal["move", "missing", "rename", "other"]
    severity: Literal["high", "medium", "low"]
    title: str
    found: str
    correct: str
    what_to_do: str
    detail: str = ""
    file_id: str = ""  # opens in the viewer
    correct_name: str = ""  # copy box: the file name to use
    correct_folder: str = ""


# -- shared invoices -----------------------------------------------------------------------
class ShareLine(M):
    item: str
    account: str = ""
    page: int | None = None
    amount: Money
    rule: LineRule | None = None  # a person gave this line to who has it here
    from_po: str = ""  # the PO or PR it is on without a rule, for a new rule's ``from_po``


class Share(M):
    """One person's part of one shared invoice."""

    key: str  # the mark key (…|GRREQ|group)
    person: str
    group: str
    pos: list[str]
    coding: str = ""
    lines: list[ShareLine]
    billed: Money
    grs: list[GrDoc]  # amounts are what counts for this invoice
    existing_gr: Money
    to_post: Money
    over: Money = 0
    room: Money  # what the POs can still receive
    short: Money = 0  # how much the POs are missing
    moved: bool = False  # a rule put a line in or took one out
    post_on: dict[str, Money] = {}  # what to post on which PO, own POs first
    in_approval: dict[str, Money] = {}  # the same on POs that wait for approval
    needs_new: Money = 0  # what no PO has room for: only this needs a new PO
    doubt: str = ""  # why AP cannot tell how much of this is posted already; also in the notes
    notes: list[str] = []  # a new PR on the way, a GR to reverse


class SharedInvoice(M):
    invoice_id: str
    period: str = ""
    currency: str
    total: Money
    shares: list[Share]
    unassigned: list[ShareLine] = []  # cloud accounts that no PO is known for


# -- invoices ------------------------------------------------------------------------------
class Coding(M):
    """The GL and WBS or cost center of one or more lines of a PO, as SAP's PO list has them."""

    po: str
    lines: list[int]  # 10, 20: the lines that have this coding
    gl: str = ""
    wbs: str = ""
    cost_center: str = ""


class TaxPart(M):
    """The GST or QST in an invoice, with the GL it is posted to ("" when AP was not told)."""

    kind: str
    gl: str = ""
    amount: Money


class TaxCells(M):
    """What the tracker has for tax on a CAD invoice of 1320, and in which columns."""

    gst: Money | None  # None: the cell cannot be read
    qst: Money | None
    other: Money = 0  # the Tax column
    gst_column: str
    qst_column: str


class TaxMissing(M):
    """A recorded invoice without its GST or QST in the tracker."""

    key: str
    invoice_id: str
    field: Literal["GST", "QST"]  # the cell to go to
    text: str
    no_tax_key: str = ""


class TaxReview(M):
    """Made by the service from the tracker and the PDFs (``ap.tax_review``)."""

    reading: bool = False  # PDFs are still being read
    recorded: list[TaxMissing] = []
    # by invoice id, of open invoices without tax in the tracker: what AP cannot tell from the PDF
    notes: dict[str, str] = {}


class Recording(M):
    """What a person types in SAP for an invoice that is not recorded yet: the parts the
    invoice's other fields do not have. All of it is the tracker's, but for ``coding``."""

    ready: bool = True  # the tracker says Ready to Record; any other one a person can add
    pos: list[str] = []  # the POs in the PR/PO cell
    gl: list[str] = []  # one that is N/A in a list is "", so the others keep their place
    cost: list[str] = []  # WBS or cost center, the same way
    taxes: list[tuple[str, Money]] = []  # what the amount includes: ("GST", 200.00)
    missing: list[str] = []  # "currency", "amount", "tax", "company": blank or unreadable
    filed: bool = False  # its PDF is past Pending already: somebody may have recorded it
    tax_parts: list[TaxPart] = []  # GST and QST to post by hand: CAD invoices of 1320
    coding: list[Coding] = []  # what its POs have in SAP, for a manual adjustment
    unlisted: list[str] = []  # its POs that are not in SAP's PO list


class Recorded(M):
    """An invoice a person recorded in SAP that the tracker still calls Ready to Record."""

    at: datetime
    act: str  # what Undo takes back
    sap: str = ""  # its SAP number, once AP stamped it on the PDF
    stamp: str = ""  # the act that did, to take only the stamp back


class Paid(M):
    """An invoice whose payment AP stamped, and the tracker has no Payment Date for it yet."""

    at: datetime
    act: str
    sap: str  # the payment's number
    day: date  # and date


class Invoice(M):
    id: str  # "<invoice #>|<vendor id>", with "|2" and so on when a pair repeats
    row: int
    company: str  # "1279"
    vendor_id: str
    vendor: str
    number: str
    invoice_date: date | None
    received: date | None
    currency: str
    amount: Money
    net: Money
    requestor: str
    description: str
    prpo: str
    gr: str
    stage: Stage
    next_step: str = ""
    waiting_on: str = ""  # a person, or "You"
    days: int | None = None  # since received (invoice date when blank), while open
    date_recorded: date | None = None
    payment_date: date | None = None
    paid_by: str = ""
    notes: str = ""
    file_name: str = ""
    file_id: str = ""  # empty: the PDF was not found
    flags: list[str] = []
    findings: list[str] = []
    po_numbers: list[str] = []
    shared: bool = False
    doubt: str = ""  # why AP cannot tell how much of its GR is posted already
    unread: str = ""  # what AP cannot use in its tracker row: nobody is asked for anything yet
    record: Recording | None = None  # until the tracker says it is recorded
    tax: TaxCells | None = None  # only for CAD invoices of 1320


class Duplicate(M):
    """Tracker rows that look like the same invoice entered twice: a risk of paying it twice.

    ``key`` is ``invoice|vendor id|DUP|<how many rows>``. Marked "wrong" means a person said they
    are not duplicates; the warning comes back when another row is added."""

    key: str
    vendor: str
    number: str
    invoice_ids: list[str]  # two or more, in tracker order
    open: bool  # at least one is not paid yet
    paid_twice: bool  # two or more have a payment date
    same_amount: bool
    detail: str  # one plain sentence


# -- reminders: who is asked for what (docs/REMINDERS.md) --------------------------------------
Missing = Literal["VENDOR", "PO", "PA", "GR"]  # no vendor in SAP, no PO, pending approval, no GR


class Person(M):
    """One line of the directory."""

    name: str  # as the tracker's Requestor column writes it
    email: str = ""
    manager: str = ""
    manager_email: str = ""
    cc_manager: bool = False  # copy the manager unless a person says otherwise


class ReminderRow(M):
    """One invoice, or one person's part of a shared one, in a person's reminder."""

    id: str  # the invoice id; with "|GRREQ|<group>" for a part of a shared invoice (its Share.key)
    invoice_id: str
    missing: Missing
    amount: Money  # what this person is asked about: their GR to post on a shared invoice
    currency: str
    pos: list[str] = []
    partly: bool = False  # the PO covers only part ("4500…/ "): another PO is needed
    days: int | None = None  # since received
    last_sent: datetime | None = None
    notes: str = ""  # the tracker's Notes
    on: bool = True  # ticked
    warning: str = ""  # why to leave it out: "The GR is in SAP. Update the tracker first."
    update: bool = False  # Today has a sure change to make in the tracker first
    file_id: str = ""  # empty: no PDF found
    assigned: bool = False  # a person chose who is asked
    held: bool = False  # the rules start it unticked; ticking a person or everyone leaves it


class ReminderPerson(M):
    person: Person
    rows: list[ReminderRow]
    last_sent: datetime | None = None
    recent: bool = False  # sent within the "days between reminders": a warning, never a block
    opened: datetime | None = None  # opened in Outlook, not seen as sent yet
    # an email like it is in Sent Items, without AP's mark: a person says whether it is the one
    probably_sent: datetime | None = None
    problem: str = ""  # nothing can be sent before this is solved: "No email address."
    opens: list[datetime] = []  # when a reminder was opened, today and the 6 days before


class ReminderSettings(M):
    sender: str = ""  # the shared mailbox to send from; empty: the person's own
    cc: str = ""  # always copied, separated by ;
    days_between: int = 2
    gr_deadline_day: int | None = None  # a day of this month; hidden once it has passed
    pending_approval: bool = False  # also remind about POs waiting for approval
    contacts: list[Person] = []  # up to two names in "feel free to also reach out to"
    signature: str = "Accounts Payable"  # lines, separated by a line break
    # The email's words. {Name}-style placeholders are filled in by ``ap.message``; an empty box
    # leaves its line out, an empty subject is the original one.
    subject: str = "Action Required: Invoices Missing {Missing} ({Summary})"
    greeting: str = "Hello {FirstName},"
    intro: str = (
        "The invoices below are pending in Accounts Payable and can't be recorded in SAP until "
        "the missing {Missing} is in place."
    )
    attached: str = "Please see the attached invoices for reference."
    vendor_heading: str = "Vendor Setup ({VendorCount})"
    vendor_request: str = (
        "Please complete the vendor setup for the invoices below as soon as possible, so they can "
        "be recorded in SAP."
    )
    po_heading: str = "Missing PO ({POCount})"
    po_request: str = (
        "Please submit a PO for the invoices below as soon as possible. If a PR or PO has already "
        "been submitted, please reply with the PR or PO number."
    )
    po_partly: str = "Invoices with a current PO listed are only partly covered by that PO."
    po_more: str = "Please submit an additional PO for the remaining amount."
    pa_heading: str = "Pending Approval ({PACount})"
    pa_request: str = (
        "The PRs and POs for the invoices below are pending approval. Please follow up with the "
        "approvers so they are approved as soon as possible."
    )
    gr_heading: str = "Goods Receipts ({GRCount})"
    gr_request: str = (
        "Please submit a goods receipt (GR) for the invoices below as soon as possible. If a GR "
        "has already been submitted, please provide the goods receipt."
    )
    gr_deadline: str = "Please note that goods receipts need to be submitted by {GRDeadline}."
    contact: str = "If you have any questions, please reply to this email."
    contact_people: str = "Please feel free to also reach out to {Contacts}."
    closing: str = "Thank you,"


class ReminderList(M):
    """Everything the Reminders screen draws. Made fresh from the snapshot and the saved file."""

    people: list[ReminderPerson] = []
    check: list[ReminderRow] = []  # nobody, or several people, in Requestor; credit memos
    left_out: int = 0  # waiting for approval while that switch is off
    # invoices whose tracker cell is behind SAP, by id: change it first. Also of ones left out
    to_update: list[str] = []
    settings: ReminderSettings = Field(default_factory=ReminderSettings)
    directory: list[Person] = []
    warnings: list[str] = []
    defaults: ReminderSettings = Field(default_factory=ReminderSettings)  # the original text


class Attachment(M):
    file_id: str
    name: str
    invoice_id: str


class Message(M):
    """One complete email. A person presses Send in Outlook; AP never does."""

    name: str  # who it is for
    to: str
    cc: str = ""
    sender: str = ""
    subject: str
    html: str
    text: str
    attachments: list[Attachment] = []
    row_ids: list[str] = []
    warnings: list[str] = []  # "No PDF was found for CT-7343."


# -- lines of shared invoices given to someone else --------------------------------------------
class LineRule(M):
    """``ap-lines.json``: a person said who a line of a shared invoice belongs to."""

    vendor_id: str
    item: str  # the line as the invoice names it: a cloud account, a consultant
    account: str = ""  # its account number, when it has one; then that decides, not the name
    person: str
    po: str
    invoice: str = ""  # only this invoice number; empty: every invoice from now on
    since: date | None = None  # "from now on": invoices dated on or after this one
    from_po: str = ""  # the PO or PR the line was on, for an invoice with the name on several
    at: datetime


# -- what was done in AP ----------------------------------------------------------------------
ActKind = Literal[
    "done", "wrong", "mark", "reminder", "line", "assign", "export", "stamp", "move", "rename",
    "recorded", "setting", "save", "accrual",
]  # fmt: skip


class Act(M):
    """One thing a person did, for the History page (``ap-activity.json``)."""

    id: str
    at: datetime
    kind: ActKind
    text: str  # "Marked done: Harbor Telecom HT-90211, GR Yes"
    undo: dict[str, Any] | None = None  # what taking it back needs; None: it cannot be
    undone: datetime | None = None
    batch: str = ""  # the same for what one press did


# -- since last time, metrics ----------------------------------------------------------------
class News(M):
    kind: Literal["new_invoice", "sap", "tracker", "ready", "gone", "flag"]
    invoice_id: str = ""
    text: str


class Money2(M):
    currency: str
    amount: Money


class StageTotal(M):
    stage: Stage
    count: int
    amounts: list[Money2]
    ages: list[int] = []  # how many in each of ``Metrics.aging``'s first four
    oldest_days: int | None = None


class MonthPoint(M):
    month: str  # "2026-11"
    received: int
    recorded: int
    paid: int
    days_to_record: float | None  # median, from received to recorded, for those recorded that month
    days_to_pay: float | None


class NamedCount(M):
    name: str
    count: int
    amounts: list[Money2] = []
    oldest_days: int | None = None


class DayPoint(M):
    day: date
    open: int
    by_stage: dict[str, int]


class Typical(M):
    """A median, with how many invoices it stands on: a few prove nothing."""

    days: float | None = None  # None: nothing to work it out from yet
    of: int = 0


class PoFirst(M):
    """How often a PR or PO was there when the invoice came. Only invoices received since AP began
    to watch count: nothing says what was there before that."""

    yes: int = 0
    of: int = 0


class Waiting(M):
    """What an invoice waits for from one person now."""

    invoice_id: str
    # check: it cannot be said yet that a PO or a GR is missing; ``why`` says what to look at
    missing: Literal["VENDOR", "PO", "PA", "GR", "check"]
    why: str = ""
    amount: Money  # their part, of a shared invoice
    currency: str
    days: int | None = None


class EarlyInvoice(M):
    """An invoice without a PR or PO when AP first saw it."""

    invoice_id: str
    days: int | None = None  # until the PO; None: no PO yet, or AP was closed when it came


class PersonMetrics(M):
    name: str
    invoices: int = 0  # received in the period
    po_first: PoFirst = Field(default_factory=PoFirst)
    to_po: Typical = Field(default_factory=Typical)  # of those that came without one
    to_gr: Typical = Field(default_factory=Typical)
    to_record: Typical = Field(default_factory=Typical)
    no_po: int = 0  # now, whatever the period; so are the rest
    no_po_amounts: list[Money2] = []
    no_gr: int = 0
    no_gr_amounts: list[Money2] = []
    oldest_days: int | None = None  # not of one that is still to check
    waiting: list[Waiting] = []  # oldest first
    early: list[EarlyInvoice] = []  # they have one by now; the newest first


class VendorMetrics(M):
    name: str
    invoices: int = 0  # received in the period
    early: int = 0  # of those, without a PR or PO when AP first saw them
    open: int = 0  # now
    open_amounts: list[Money2] = []
    no_po: int = 0  # now
    oldest_days: int | None = None


class DayStep(M):
    key: Literal["po", "gr", "gr_record", "record", "pay"]
    typical: Typical


class Period(M):
    """The same numbers over another stretch of time."""

    key: Literal["12", "year", "3"]
    label: str
    since: date  # invoices received on or after it
    people: list[PersonMetrics] = []  # who needs attention first
    everyone: PersonMetrics
    vendors: list[VendorMetrics] = []
    steps: list[DayStep] = []


class Metrics(M):
    watched_since: date | None = None  # the first day of ``ap-progress.json``
    periods: list[Period] = []
    unnamed: int = 0  # open invoices that name nobody, or several people and no parts
    stages: list[StageTotal] = []
    months: list[MonthPoint] = []  # the last 12, oldest first
    aging: list[NamedCount] = []  # "0 to 30 Days"… of open invoices
    people: list[NamedCount] = []  # who open invoices wait on
    vendors: list[NamedCount] = []  # most open
    history: list[DayPoint] = []  # one a day, saved by the app


class RefNote(M):
    """What a person noted about one PO, PR or vendor. A PO or PR with a note is never suggested
    for an invoice, and the note is the reason; a note about a vendor is only shown."""

    about: Literal["PO", "PR", "vendor"]
    ref: str = Field(min_length=1)  # the number, or the vendor ID (its name when it has no ID)
    text: str = Field(min_length=1)
    name: str = ""  # the vendor's, to show


# -- the whole ---------------------------------------------------------------------------------
class RunInfo(M):
    today: date
    refreshed_at: datetime
    tracker_saved_at: datetime | None = None
    exports_date: date | None = None
    exports_fresh: bool = True
    claude_run_at: datetime | None = None  # None: no results from Claude's daily run found
    # ok; kept: the newest file cannot be read, so earlier ones are used (``claude_run_at`` says
    # from when); unreadable: there is a file but nothing to fall back on; none: never ran
    claude_results: Literal["ok", "kept", "unreadable", "none"] = "ok"
    held_suggestions: int = 0  # new ones only the rules found: they wait for Claude's next run
    warnings: list[str] = []  # plain sentences
    demo: bool = False


class Review(M):
    """What the engine works out."""

    changes: list[Change] = []
    checked: list[Checked] = []
    pos: list[PurchaseOrder] = []
    prs: list[PurchaseRequest] = []
    split_prs: dict[str, list[str]] = {}  # PRs that became several POs
    files: list[FileIssue] = []
    shared: list[SharedInvoice] = []
    invoices: list[Invoice] = []  # every tracker row, paid ones too
    news: list[News] = []
    held: list[str] = []  # keys of suggestions not in Claude's run
    warnings: list[str] = []


class Snapshot(M):
    run: RunInfo
    changes: list[Change] = []
    checked: list[Checked] = []
    pos: list[PurchaseOrder] = []
    prs: list[PurchaseRequest] = []
    split_prs: dict[str, list[str]] = {}  # PRs that became several POs
    files: list[FileIssue] = []
    shared: list[SharedInvoice] = []
    invoices: list[Invoice] = []
    news: list[News] = []
    duplicates: list[Duplicate] = []  # made by the service from the invoices
    metrics: Metrics = Field(default_factory=Metrics)
    marks: dict[str, Mark] = {}
    recorded: dict[str, Recorded] = {}  # by invoice id, made by the service from the history
    paid: dict[str, Paid] = {}  # the same
    notes: list[RefNote] = []  # from the settings, to show where the number or vendor is
    tax: TaxReview = Field(default_factory=TaxReview)


# -- what the engine reads ------------------------------------------------------------------------
class PdfFile(M):
    id: str
    folder: str  # full folder path
    rel: str  # path under that folder, "/" between parts


class SharedGroup(M):
    """One person's part of a vendor's shared invoice. Real ones live in the data folder only."""

    key: str
    owner: str
    po: str
    coding: str = ""
    accounts: list[str]


class StampRow(M):
    """One PDF of the pasted SAP lines, or a line that has none."""

    id: str
    state: Literal["ready", "check", "blocked", "done"]  # check: only once a person ticks it
    given: list[str]  # the pasted SAP numbers
    doubt: bool = False  # never ticked from the start, not even when selected by hand
    lines: list[str] = []  # the stamp as it will read
    vendor: str
    invoice: str
    amount: Money | None = None
    currency: str = ""
    invoice_id: str = ""
    name: str = ""  # the PDF's
    file_id: str = ""  # shows the PDF with its stamp
    goes: str = ""  # "1391 Recorded"
    moves: bool = False
    why: list[str] = []  # what is in the way, or to check, first; then what is good to know
    key: str = ""  # this PDF as it is now, whatever is done with it: what a chosen spot is for
    can_place: bool = False  # a new stamp goes on it, so a person can choose its spot and color
    placed: bool = False  # they did
    white: bool = False
    size: tuple[float, float] | None = None  # of the stamp, in points
    line: str = ""  # what another PDF can be selected for
    company: str = ""  # where its PDF is
    vendor_key: str = ""  # it goes to a vendor's folder: what another one can be selected for


class MoveRow(M):
    """What AP would do with one misplaced PDF."""

    key: str  # the issue's
    id: str  # what a person agrees to: another one once anything about it changed
    state: Literal["ready", "check", "blocked"]  # check: only by itself, never with all of them
    company: str
    goes: str = ""  # "1391 Recorded"
    why: list[str] = []
    folders: bool = False  # it goes to a vendor's folder: another one can be selected


class RenameRow(M):
    """What AP would do with one misnamed PDF."""

    key: str  # the issue's
    id: str  # what a person agrees to: another one once anything about it changed
    state: Literal["ready", "check", "blocked"]
    was: str = ""
    name: str = ""  # exactly what it will be called
    why: list[str] = []


class PdfChoice(M):
    """A PDF in Pending or Recorded, to select one by hand."""

    id: str
    name: str
    folder: str


class Stamping(M):
    """What the Invoice Filing screen shows for the pasted lines."""

    rows: list[StampRow]
    unread: list[str] = []
    others: int = 0  # lines for the other tab: payments among recorded invoices, or the reverse
    payments: list[PayRow] = []


class PayChoice(M):
    """An invoice a payment can have paid."""

    id: str
    vendor: str
    number: str
    day: date | None = None
    amount: Money
    currency: str = ""
    recorded: bool = False
    taken: str = ""  # the other payment that has it
    row: str = ""  # its ``StampRow``, when it is ticked


class PayRow(M):
    """One pasted payment."""

    number: str
    day: date
    vendor: str  # as SAP has it
    amount: Money
    currency: str = ""
    choices: list[PayChoice] = []
    picked: list[str] = []
    touched: bool = False  # the person chose; else the ticks are AP's suggestion
    total: Money = 0.0  # of the ticked ones
    state: Literal["none", "match", "withheld", "off", "mixed"] = "none"
    hint: list[str] = []  # these fit with tax withheld, or with ``shares``
    shares: list[str] = []  # the other payments of the same invoice
    note: str = ""
    problem: str = ""


class Setup(M):
    """What the daily run and the app both need to know and that must never be in the code (names,
    PO numbers, closed projects): the ``settings`` of ``ap-settings.json`` in the data folder
    (docs/SETTINGS.md), which AP first makes from ``ap-setup.json`` and the numbers here."""

    version: int = 1
    closed_wbs: list[str] = []
    current_wbs: list[str] = []
    cloud_vendor_ids: list[str] = []  # vendors billed by linked account
    cloud_groups: list[SharedGroup] = []
    # company -> the vendor as PDFs are named -> its folder in Vendors' Files
    vendor_folders: dict[str, dict[str, str]] = {}
    tax_gl: dict[str, str] = {}  # "GST" and "QST" -> the GL of 1320 it is posted to

    @field_validator("tax_gl", mode="before")
    @classmethod
    def _typed_as_numbers(cls, v: object) -> object:
        if not isinstance(v, dict):
            return v
        return {k: str(x) if type(x) is int else x for k, x in v.items()}

    # a difference up to this percent of an invoice's net amount still counts as covered, but never
    # more than the cap, in the invoice's currency
    tolerance_percent: float = Field(0.5, ge=0, le=5, allow_inf_nan=False)
    tolerance_cap: float = Field(25.0, ge=0, le=500, allow_inf_nan=False)
    po_age_days: int = Field(180, ge=30, le=1095)  # a PO not used for longer is not suggested
    notes: list[RefNote] = []


class UsedSettings(BaseModel):
    """The optional ``settings`` of ``ap-results.json``: what Claude's run worked with, copied from
    the ``settings`` of ``ap-settings.json``. None: the run did not write that one down."""

    cloud_vendor_ids: list[str] | None = None
    cloud_groups: list[SharedGroup] | None = None
    closed_wbs: list[str] | None = None
    current_wbs: list[str] | None = None
    tolerance_percent: float | None = None
    tolerance_cap: float | None = None
    po_age_days: int | None = None
    notes: list[RefNote] | None = None


class EngineInput(M):
    tracker: str  # a private copy; never the live file
    exports: str  # the "SAP Exports" folder, a dated folder, or a folder with the four files
    today: date
    # what earlier runs learned: refs and keywords read on PDFs, feedback, last rows
    state: dict = {}
    # the keys Claude's run offered; None: no run to compare with
    claude_suggestions: list[str] | None = None
    setup: Setup = Field(default_factory=Setup)
    marks: dict[str, Mark] = {}
    put_back: dict[str, datetime] = {}  # marks that a person took back, and when
    line_rules: list[LineRule] = []
    undone_rules: list[LineRule] = []  # only for what a recorded invoice may have used
    pdfs: list[PdfFile] = []
    pdf_folders: list[str] = []  # every folder listed, also the empty ones
