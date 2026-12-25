"""Reminders: who is asked for what, and what AP remembers about it (docs/REMINDERS.md).

``build_list`` is pure: the snapshot and the saved file in, the screen's list out. ``ReminderStore``
keeps ``ap-reminders.json``:
``{"version", "people": {name key: …}, "ticks": {row id: …}, "settings": {…}, "log": [sent …]}``.
Everything in it carries ``at``, when it was last changed, so the newest wins when OneDrive keeps
a second copy. ``removed`` remembers the people taken out, so they do not return from such a copy.

AP never sends an email: ``log`` says what was opened in Outlook, and what a person then sent.
"""

from __future__ import annotations

import hashlib
import logging
import re
import secrets
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict, ValidationError

from ap.blank_id import carried, ids_now, key_now
from ap.duplicates import not_dismissed
from ap.engine.util import fmt, same_vendor_name, tolerance
from ap.errors import APError, NotSaved
from ap.future_month import future_month
from ap.io.jsondoc import JsonDoc
from ap.io.safe import WriteArea, open_shared
from ap.marks import LONG_AGO, _when
from ap.model import (
    Change,
    Invoice,
    Message,
    Missing,
    Person,
    ReminderList,
    ReminderPerson,
    ReminderRow,
    ReminderSettings,
    Share,
    Snapshot,
    same_part,
)

if TYPE_CHECKING:
    from ap.workspace import Workspace

log = logging.getLogger(__name__)

NAME = "ap-reminders.json"
WAITING = ("vendor_setup", "no_po", "approval", "waiting_gr")
ORDER = {"VENDOR": 0, "PO": 1, "PA": 2, "GR": 3}
NO_OWNER = "No receptor in SAP"  # the engine's words for a share nobody owns
WATCHED = timedelta(days=30)  # how long an opened message is looked for in Sent Items
KEEP_TICKS = timedelta(days=90)
TEXT_MAX = 200
SETTING_TEXT_MAX = 1000
EMAIL_TEXT_MAX = 2000
ONE_LINE = ("subject", "vendor_heading", "po_heading", "pa_heading", "gr_heading")
EMAIL_TEXT = (
    *ONE_LINE, "greeting", "intro", "attached", "vendor_request", "po_request", "po_partly",
    "po_more", "pa_request", "gr_request", "gr_deadline", "contact", "contact_people", "closing",
)  # fmt: skip
RECENT = timedelta(days=6)  # "already opened" counts today and the six days before


# -- what is missing ----------------------------------------------------------------------------
def missing_for(prpo: str, gr: str) -> tuple[Missing | None, bool]:
    """What the tracker's two cells say is missing, and whether a PO covers only part."""
    po, got = prpo.strip().upper(), gr.strip().upper()
    if po != "N/A" and not re.search(r"\d{6}", po):  # blank, "No", "TBD": no number, no PO
        return "PO", False
    if po.endswith("/"):
        return "PO", True
    if po == "N/A" or got in ("YES", "N/A", "PARTIAL"):
        return None, False
    if re.search(r"(?<![A-Z])PRS?(?![A-Z])|-\s*PA\b", po):  # not the PR in "Apr" or "approved"
        return "PA", False
    if re.search(r"\b20\d{8}\b", po) and not re.search(r"\b45\d{8}\b", po):
        return "PA", False  # a PR written without "PR"
    return "GR", False


def share_missing(share: Share, snapshot: Snapshot) -> tuple[Missing, bool]:
    """The same for one person's part: its own POs in SAP decide, not the tracker's cell. A PO
    without enough room stays "GR": the table in the email then says how much needs a new PO."""
    known = [p for p in snapshot.pos if p.number in share.pos]
    if not share.pos:
        return "PO", False
    if not any(po.startswith("45") for po in share.pos):
        return "PA", False
    if share.room <= 0 and any(p.lane == "approval" for p in known):
        return "PA", False
    return "GR", share.short > 0 and not _absent(share, snapshot)


def _absent(share: Share, snapshot: Snapshot) -> bool:
    """One of its POs is not in the SAP exports, and the others cannot take the whole part. Its
    room is not known then, so nobody is told to ask for a new PO."""
    known = {p.number for p in snapshot.pos}
    enough = share.room >= share.to_post and share.short <= 0
    return not enough and any(po not in known for po in share.pos)


def name_key(name: str) -> str:
    return " ".join(name.split()).casefold()


def _several(name: str) -> bool:
    """Several people in one cell. "Last, First" is one person."""
    if re.search(r"[;/&+\n]|\band\b", name, re.I):
        return True
    parts = [p.split() for p in name.split(",") if p.strip()]
    return len(parts) > 2 or (len(parts) == 2 and all(len(p) > 1 for p in parts))


def _numbers(cell: str) -> list[str]:
    return list(dict.fromkeys(re.findall(r"\d{6,}", cell)))


def _same_orders(a: str, b: str) -> bool:
    """The two cells name the same POs and PRs, whatever else is written beside them."""
    one, two = (set(re.findall(r"(?<!\d)(?:45|20)\d{8}(?!\d)", x)) for x in (a, b))
    return one == two


def _after(prpo: str, gr: str, changes: Iterable[Change]) -> Missing | None:
    for c in changes:
        if c.field == "PR/PO":
            prpo = c.to
        else:
            gr = c.to
    return missing_for(prpo, gr)[0]


def _today_says(invoice: Invoice, missing: Missing, changes: list[Change]) -> tuple[str, bool]:
    """The warning from Today's changes, and whether a sure one settles what is missing."""
    sure = [c for c in changes if c.sure]
    after = _after(invoice.prpo, invoice.gr, sure)
    if after != missing:
        if after == "PO":
            return "The PO is not enough. Update the tracker first, then ask.", True
        if after == "PA" and missing == "GR":
            return "The PO is not approved yet. Update the tracker first.", True
        what = {"PO": "The PO is in SAP.", "PA": "The PO is approved.", "GR": "The GR is in SAP."}
        return f"{what[missing]} Update the tracker first.", True
    other = [c for c in sure if c.field == "PR/PO" and not _same_orders(c.to, invoice.prpo)]
    if any(_numbers(c.to) for c in other):
        return "Today has another PO for this invoice. Update the tracker first.", False
    if _after(invoice.prpo, invoice.gr, changes) != missing:
        return "Today has a suggestion for this invoice. Check it first.", False
    return "", False


# -- what is saved -------------------------------------------------------------------------------
class Sent(BaseModel):
    """One message in the log: opened in Outlook by AP, or sent from the old workbook."""

    model_config = ConfigDict(extra="ignore")

    id: str
    name: str
    to: str = ""
    cc: str = ""
    subject: str = ""
    row_ids: list[str] = []
    invoice_ids: list[str] = []
    invoices: int = 0
    opened: datetime | None = None
    sent: datetime | None = None
    how: str = ""  # "outlook": AP's mark in Sent Items; "person": somebody said so; "copy":
    # pasted into an email by hand; "workbook"
    probably: datetime | None = None  # seen by address and subject only: not certain
    not_it: bool = False  # a person said that one is another email
    at: datetime


@dataclass
class Saved:
    people: list[Person] = field(default_factory=list)
    ticks: dict[str, bool] = field(default_factory=dict)
    # ticked although the row had a reason to stay out: only then the tick counts against one
    insisted: set[str] = field(default_factory=set)
    amounts: dict[str, float] = field(default_factory=dict)  # billed when a part was ticked
    assigned: dict[str, str] = field(default_factory=dict)  # by row, whom a person chose to ask
    agreed: dict[str, str] = field(default_factory=dict)  # by row, what it said when they chose
    settings: ReminderSettings = field(default_factory=ReminderSettings)
    log: list[Sent] = field(default_factory=list)


# -- the list ------------------------------------------------------------------------------------
def build_list(snapshot: Snapshot | None, saved: Saved, today: date, now: datetime) -> ReminderList:
    directory = {name_key(p.name): p for p in saved.people}
    # a wrong date in the future must not say "just reminded" for years
    sent = [e for e in saved.log if e.sent and _when(e.sent) <= now + timedelta(days=1)]
    sends: dict[str, datetime] = {}
    for e in sent:
        for row_id in e.row_ids:
            sends[row_id] = max(_when(e.sent), sends.get(row_id, LONG_AGO))
    groups: dict[str, list[ReminderRow]] = defaultdict(list)
    names: dict[str, str] = {}
    check: list[ReminderRow] = []
    left_out = 0
    to_update: dict[str, None] = {}
    shares = {x.key: x for s in snapshot.shared for x in s.shares} if snapshot else {}
    later = _for_later(snapshot) if snapshot else {}

    for who, credit, row in _rows(snapshot) if snapshot else ():
        row.last_sent = sends.get(row.id)
        agreed = False
        if given := saved.assigned.get(row.id):
            # their choice counts against what the row said then, not against a later warning
            who, credit, row.assigned = given, False, True
            agreed = saved.agreed.get(row.id) == _says(row)
            row.on = row.on or agreed
        if month := later.get(row.invoice_id):  # also when a person chose who is asked
            row.on = False
            row.warning = " ".join(filter(None, (f"For {month}, a future month.", row.warning)))
        row.held = not row.on
        if row.update:
            to_update[row.invoice_id] = None
        if who is None:
            row.on = False
            check.append(row)
            continue
        if row.missing == "PA" and not agreed and not saved.settings.pending_approval:
            left_out += 1
            continue
        key = name_key(who)
        reason = ""
        if credit:
            reason = "A credit memo."
        elif key in ("", "n/a", "no", name_key(NO_OWNER)):
            reason = "Nobody to ask: no requestor."
        elif key not in directory and not row.assigned and _several(who):
            reason = f"Several people: {' '.join(who.split())}."
        if reason:
            row.on, row.warning = False, " ".join(filter(None, (reason, row.warning)))
            check.append(row)
            continue
        ticked, part = saved.ticks.get(row.id), shares.get(row.id)
        if part and not same_part(saved.amounts.get(row.id), part.billed, part.moved):
            ticked = None  # another amount than when it was ticked: it starts as new
        if ticked is not None:
            row.on = ticked and (row.on or row.id in saved.insisted)
        if row.missing == "GR" and abs(row.amount) < 0.01:  # nobody can post a GR of 0.00
            row.on = False
        groups[key].append(row)
        names.setdefault(key, " ".join(who.split()))

    def oldest_first(row: ReminderRow):
        return ORDER[row.missing], -(row.days if row.days is not None else -1), row.id

    people = []
    for key, rows in groups.items():
        person = directory.get(key) or Person(name=names[key])
        last = max((_when(e.sent) for e in sent if name_key(e.name) == key), default=None)
        waiting = [e for e in saved.log if name_key(e.name) == key and e.opened and not e.sent]
        opened = max((_when(e.opened) for e in waiting), default=None)
        if opened and ((last and last >= opened) or now - opened > WATCHED):
            opened = None
        probably = [_when(e.probably) for e in waiting if e.probably and _when(e.opened) == opened]
        ago = (today - last.astimezone(now.tzinfo).date()).days if last else None
        # "sent" without "opened": the old workbook's entries, and copies sent by hand
        opens = [
            at
            for e in saved.log
            if name_key(e.name) == key and (at := _when(e.opened or e.sent)) != LONG_AGO
            if at <= now + timedelta(days=1)
            and at.astimezone(now.tzinfo).date() >= today - RECENT
        ]
        people.append(
            ReminderPerson(
                person=person,
                rows=sorted(rows, key=oldest_first),
                last_sent=last,
                recent=ago is not None and ago < saved.settings.days_between,
                opened=opened,
                probably_sent=max(probably, default=None),
                problem=_problem(person),
                opens=sorted(opens),
            )
        )

    def longest_wait(p: ReminderPerson):
        """Never by what is ticked: the list must stay where it is under a person's hand."""
        return -max((r.days or 0 for r in p.rows), default=0), name_key(p.person.name)

    return ReminderList(
        people=sorted(people, key=longest_wait),
        check=sorted(check, key=oldest_first),
        left_out=left_out,
        to_update=list(to_update),
        settings=saved.settings,
        directory=sorted(saved.people, key=lambda p: name_key(p.name)),
    )


def _problem(person: Person) -> str:
    if not person.email:
        return "No email address."
    try:
        clean_email(person.email)
    except APError:
        return "The email address is not valid."
    return ""


def starts_unticked(snapshot: Snapshot | None) -> set[str]:
    """The rows with a reason to stay out of the email, whatever a person ticked."""
    if not snapshot:
        return set()
    later = _for_later(snapshot)
    return {row.id for _, _, row in _rows(snapshot) if not row.on or row.invoice_id in later}


def _for_later(snapshot: Snapshot) -> dict[str, str]:
    """The invoices that are for a later month, by id, and which one."""
    months = {i.id: future_month(i, snapshot.run.today) for i in snapshot.invoices}
    return {k: m for k, m in months.items() if m}


def for_later(snapshot: Snapshot | None) -> set[str]:
    """The rows of an invoice for a later month. Unticking one says nothing about that month."""
    later = _for_later(snapshot) if snapshot else {}
    return {row.id for _, _, row in _rows(snapshot) if row.invoice_id in later} if later else set()


def _says(row: ReminderRow) -> str:
    return f"{row.missing}|{row.warning}"


def said_now(snapshot: Snapshot | None) -> dict[str, str]:
    """By row, what it is missing and why it is held back, for a person who assigns it."""
    return {row.id: _says(row) for _, _, row in _rows(snapshot)} if snapshot else {}


def _entered_again(snapshot: Snapshot) -> set[str]:
    """The later rows of an invoice that is in the tracker twice. A credit memo with the same
    number is not the same invoice."""
    credit = {i.id: i.amount < 0 for i in snapshot.invoices}
    out: set[str] = set()
    for d in not_dismissed(snapshot.duplicates, snapshot.marks):
        for kind in (False, True):
            out |= set([x for x in d.invoice_ids if credit.get(x) is kind][1:])
    return out


def _check_row(i: Invoice, warning: str, missing: Missing | None = "GR", **kw) -> ReminderRow:
    has = {"id": i.id, "amount": i.amount, "pos": _numbers(i.prpo), **kw}
    return ReminderRow(**_same(i), missing=missing or "GR", on=False, warning=warning, **has)


def _nobody_asked(i: Invoice, shares: list[Share], wrong: set[str]) -> ReminderRow | None:
    """What a shared invoice has more, or less, than its parts together."""
    # a credit memo is taken off a part, not off the invoice
    billed = sum(s.billed for s in shares) - sum(
        x.amount for s in shares for x in s.lines if ", credit memo " in x.item
    )
    gap = round(i.net - billed, 2)
    if abs(gap) <= max(tolerance(i.net), 0.01):
        return None
    if gap < 0:
        warning = f"The parts add up to {fmt(-gap, i.currency)} more than the invoice."
        return _check_row(i, f"{warning} Check Shared Invoices.", id=f"{i.id}|CHECK", amount=-gap)
    here = {s.key for s in shares}
    start = f"{i.number}|{i.vendor_id}|GRREQ|"
    dropped = any(k.startswith(start) and k not in here for k in wrong)
    unknown = any(f.startswith("No PO is known") for f in i.findings)
    reasons = ["a part was dismissed"] * dropped + ["an account has no PO in AP"] * unknown
    why = " and ".join(reasons) or "a part was dismissed, or has no PO"
    why = f"{why[0].upper()}{why[1:]}."
    warning = f"Nobody is asked for {fmt(gap, i.currency)} of this invoice. {why}"
    return _check_row(i, f"{warning} Check Shared Invoices.", id=f"{i.id}|CHECK", amount=gap)


def _same_vendor(a: Invoice, b: Invoice) -> bool:
    """The same vendor ID, or the same name when one of them has no ID."""
    if a.vendor_id and b.vendor_id:
        return a.vendor_id == b.vendor_id
    return same_vendor_name(a.vendor, b.vendor)


def _recorded_with(memo: Invoice, number: str) -> bool:
    if memo.next_step == f"Record it with invoice {number}":
        return True
    # its next step can be its vendor
    says = f"This credit memo is recorded together with invoice {number}: "
    return memo.stage == "vendor_setup" and any(f.startswith(says) for f in memo.findings)


def _named_memos(i: Invoice, snapshot: Snapshot) -> list[Invoice]:
    """The credit memos that name this invoice and are recorded with it. The GR only has to cover
    what is left. Not one whose invoice is only AP's guess: that one takes nothing off."""
    return [
        m
        for m in snapshot.invoices
        if m.amount < 0
        and "Netted with Invoice" in m.flags
        and _recorded_with(m, i.number)
        and m.currency == i.currency
        and _same_vendor(m, i)
        and _numbers(m.prpo) == _numbers(i.prpo)
    ]


def _rows(snapshot: Snapshot) -> Iterable[tuple[str | None, bool, ReminderRow]]:
    """(who, is it a credit memo, row) of everything that waits. Who is None: check it first."""
    wrong = {k for k, m in snapshot.marks.items() if m.status == "wrong"}
    changes: dict[str, list[Change]] = defaultdict(list)
    for c in snapshot.changes:
        changes[c.invoice_id].append(c)
    shares = {s.invoice_id: s.shares for s in snapshot.shared}
    again = _entered_again(snapshot)
    for i in snapshot.invoices:
        # "ready" with a change: SAP has it, the tracker does not say so yet. It is listed too
        if i.stage not in WAITING and not (i.stage == "ready" and i.id in changes):
            continue
        missing, partly = missing_for(i.prpo, i.gr)
        theirs = [c for c in changes.get(i.id, ()) if c.key not in wrong]
        if i.id in again:
            yield None, False, _check_row(i, "This invoice is in the tracker twice.", missing)
            continue
        if i.stage == "vendor_setup" and i.amount < 0 and "Netted with Invoice" in i.flags:
            continue  # its invoice is what is asked about
        if i.stage == "vendor_setup":  # one thing to ask, whatever its PO and GR say
            zero = "The amount is 0.00 in the tracker. Check it first."
            why = i.unread or (zero if abs(i.amount) < 0.01 else "")
            row = ReminderRow(
                **_same(i), id=i.id, missing="VENDOR", amount=i.amount, pos=_numbers(i.prpo),
                on=not why, warning=why,
            )  # fmt: skip
            yield i.requestor, i.amount < 0, row
            continue
        # GR = Partial on a shared invoice: some of the people posted, the others are still asked
        if (i.shared or i.id in shares) and (missing or i.gr.strip().upper() == "PARTIAL"):
            mine = shares.get(i.id, [])
            parts = [
                (None if _became(s) else s.person, False, _share_row(i, s, snapshot, theirs))
                for s in mine
                if s.to_post > 0
            ]
            yield from parts
            nobody = _nobody_asked(i, mine, wrong)
            if nobody:
                yield None, False, nobody
            # the parts replace the whole invoice, except for a PO that none of them asks for
            if missing != "PO" or any(r.missing == "PO" or r.partly for _, _, r in parts):
                if not parts and not nobody:
                    row = _check_row(i, "Everyone has posted. Update the tracker first.")
                    row.update = any(c.sure for c in theirs)
                    yield None, False, row
                continue
        if missing is None:
            # its two cells ask for nothing, yet it waits: mostly a GR of Partial. Never left out
            if i.stage in WAITING:
                warning = f"The tracker's GR says {i.gr.strip() or 'nothing'}. Check it first."
                yield None, False, _check_row(i, warning)
            continue
        warning, settled = _today_says(i, missing, theirs)
        update = "Update the tracker first" in warning
        if i.doubt and missing == "GR" and not settled:
            warning, settled = i.doubt, True
        if not settled and (i.unread or abs(i.amount) < 0.01):
            why = i.unread or "The amount is 0.00 in the tracker. Check it first."
            warning, settled = " ".join(filter(None, (why, warning))), True
        memos = _named_memos(i, snapshot) if missing == "GR" and i.amount > 0 else []
        amount = round(i.amount + sum(m.amount for m in memos), 2)
        if memos:
            names = ", ".join(m.number for m in memos)
            less = f"The amount is less credit memo {names}."
            if amount <= 0:
                less = (
                    f"Credit memo {names} is as much as the invoice, so no GR is needed. Check it."
                )
                amount, settled = i.amount, True
            warning = " ".join(filter(None, (warning, less)))
        yield (
            i.requestor,
            i.amount < 0,
            ReminderRow(
                **_same(i),
                id=i.id,
                missing=missing,
                amount=amount,
                pos=_numbers(i.prpo),
                partly=partly,
                on=not settled,
                warning=warning,
                update=update,
            ),
        )


def _same(i: Invoice) -> dict[str, Any]:
    return {
        "invoice_id": i.id,
        "currency": i.currency,
        "days": i.days,
        "notes": i.notes,
        "file_id": i.file_id,
    }


def _became(share: Share) -> str:
    """The share's own note that its PR became other POs: a person has to choose one first."""
    return next((n for n in share.notes if re.match(r"PR \d+ became POs? ", n)), "")


def _in_approval(share: Share, snapshot: Snapshot) -> list[str]:
    waiting = {p.number for p in snapshot.pos if p.lane == "approval"}
    return [po for po in share.pos if po in waiting]


def _share_row(i: Invoice, share: Share, snapshot: Snapshot, changes: list[Change]) -> ReminderRow:
    missing, partly = share_missing(share, snapshot)
    mark = snapshot.marks.get(share.key)
    if mark and not mark.is_about(share.billed, share.moved):
        mark = None
    on, warning, update = True, "", False
    if became := _became(share):
        on, warning = False, became
    elif any(c.sure and c.field == "GR" and c.to.upper() in ("YES", "N/A") for c in changes):
        on, warning, update = False, "The GR is in SAP. Update the tracker first.", True
    elif mark and mark.status == "wrong":
        on, warning = False, "You dismissed this GR request."
    elif mark and mark.status == "done":
        on, warning = False, "You marked this GR request Done. SAP does not show the GR yet."
    elif missing == "GR" and _absent(share, snapshot):
        on, warning = False, "The PO is not in the SAP exports. Check it first."
    elif i.unread:
        on, warning = False, i.unread
    elif share.doubt and missing == "GR":
        on, warning = False, share.doubt
    elif partly:
        warning = "The PO does not have enough room. The email asks for a new PO."
    return ReminderRow(
        **_same(i),
        id=share.key,
        missing=missing,
        amount=share.to_post,
        pos=(_in_approval(share, snapshot) if missing == "PA" else []) or share.pos,
        partly=partly,
        on=on,
        warning=warning,
        update=update,
    )


# -- checking what a person typed ----------------------------------------------------------------
# One address. No spaces, line breaks, ";" or ",": they would add a line or a person to the email.
EMAIL = re.compile(r"[^\s@;,:<>()\[\]\\\"]+@[^\s@;,:<>()\[\]\\\"]+\.[^\s@;,:<>()\[\]\\\".]+")


def clean_line(value: str, what: str, longest: int = TEXT_MAX) -> str:
    if not value.isprintable() or len(value) > longest:
        raise APError("invalid_input", f"{what} has to be one short line of text.")
    return " ".join(value.split())


def clean_email(value: str, what: str = "The email address") -> str:
    value = clean_line(value, what)
    if value and not EMAIL.fullmatch(value):
        raise APError("invalid_input", f"{what} “{value}” is not valid.")
    return value


def clean_person(person: Person) -> Person:
    name = clean_line(person.name, "The name")
    if not name:
        raise APError("invalid_input", "Type the person's name.")
    return Person(
        name=name,
        email=clean_email(person.email),
        manager=clean_line(person.manager, "The manager's name"),
        manager_email=clean_email(person.manager_email, "The manager's email address"),
        cc_manager=person.cc_manager,
    )


def clean_settings(s: ReminderSettings) -> ReminderSettings:
    cc = clean_line(s.cc, "The CC", SETTING_TEXT_MAX)
    if not 0 <= s.days_between <= 60:
        raise APError("invalid_input", "The days between reminders go from 0 to 60.")
    if s.gr_deadline_day is not None and not 1 <= s.gr_deadline_day <= 31:
        raise APError("invalid_input", "The GR deadline is a day of the month, from 1 to 31.")
    if len(s.contacts) > 2:
        raise APError("invalid_input", "There is room for two contacts.")
    signature = s.signature.replace("\r\n", "\n").strip()
    if len(signature) > SETTING_TEXT_MAX or not signature.replace("\n", "").isprintable():
        raise APError("invalid_input", "The signature is too long, or has odd characters.")
    return s.model_copy(
        update={
            **{name: _clean_text(name, getattr(s, name)) for name in EMAIL_TEXT},
            "sender": clean_email(s.sender, "The sender"),
            "cc": "; ".join(clean_email(x, "The CC address") for x in cc.split(";") if x.strip()),
            "contacts": [clean_person(p) for p in s.contacts],
            "signature": signature,
        }
    )


def _clean_text(name: str, value: str) -> str:
    value = value.replace("\r\n", "\n").strip()
    lines = value if name in ONE_LINE else value.replace("\n", "")
    if len(value) > EMAIL_TEXT_MAX or not lines.replace("\t", "").isprintable():
        raise APError("invalid_input", "That email text is too long, or has odd characters.")
    return value


# -- the file ------------------------------------------------------------------------------------
SECTIONS = {
    "people": dict, "removed": dict, "ticks": dict, "assigned": dict, "settings": dict, "log": list,
}  # fmt: skip


class _Doc(JsonDoc):
    """All sections, each of the right type: a half-right file is set aside, not written over."""

    def _parse(self, data: bytes) -> dict[str, Any] | None:
        raw = super()._parse(data)
        if raw is None:
            return None
        for name, kind in SECTIONS.items():
            if name not in raw or (self._newer(raw) and not isinstance(raw[name], kind)):
                raw[name] = kind()
            elif not isinstance(raw[name], kind):
                return None
        return raw

    def _empty(self) -> dict[str, Any]:
        return {"version": 1, **{name: kind() for name, kind in SECTIONS.items()}}


def _at(value: Any) -> datetime:
    return _when(value.get("at")) if isinstance(value, dict) else LONG_AGO


def _since(given: Any) -> datetime:
    """When an invoice was given to its person. Undo goes back to an earlier one, saved later."""
    return _when(given.get("since") or given.get("at")) if isinstance(given, dict) else LONG_AGO


def _set_at(settings: dict[str, Any], name: str) -> datetime:
    """When a setting was changed. A file from before each had its own time has one for all."""
    if name not in settings:
        return LONG_AGO
    times = settings.get("times")
    own = times.get(name) if isinstance(times, dict) else None
    return _when(own or settings.get("at"))


def _log_ids(raw: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {str(e.get("id")): e for e in raw["log"] if isinstance(e, dict) and e.get("id")}


def new_tag() -> str:
    return f"ap-{secrets.token_hex(8)}"


class ReminderStore:
    def __init__(
        self,
        area: WriteArea,
        folder: Path,
        backups: Path,
        *,
        now: Callable[[], datetime] = lambda: datetime.now().astimezone(),
    ) -> None:
        self.folder, self.now = folder, now
        self.doc = _Doc(
            area, folder / NAME, backups,
            section="people", kind=dict, what="The reminders file", now=now,
        )  # fmt: skip
        self.about([])
        self._odd = 0
        self._copies: list[str] = []  # conflict copies that could not be read

    # -- reading -----------------------------------------------------------------------------
    def _merge_conflicts(self, raw: dict[str, Any]) -> bool:
        """Bring in what OneDrive's conflict copies have that is newer. True if anything did."""
        changed = False
        self._copies = []
        for path in sorted(self.folder.glob("ap-reminders-*.json")):
            try:
                with open_shared(path) as fh:
                    other = self.doc._parse(fh.read())
            except OSError:
                other = None
            if other is None or JsonDoc._newer(other):
                log.warning("could not read the conflict copy %s", path.name)
                self._copies.append(path.name)
                continue
            for key, value in other["people"].items():
                if _at(value) > max(_at(raw["people"].get(key)), _when(raw["removed"].get(key))):
                    raw["people"][key] = value
                    raw["removed"].pop(key, None)
                    changed = True
            for key, at in other["removed"].items():
                if _when(at) > max(_at(raw["people"].get(key)), _when(raw["removed"].get(key))):
                    raw["people"].pop(key, None)
                    raw["removed"][key] = at
                    changed = True
            for part in ("ticks", "assigned"):
                for key, value in other[part].items():
                    if _at(value) > _at(raw[part].get(key)):
                        raw[part][key] = value
                        changed = True
            for name in ReminderSettings.model_fields:
                at = _set_at(other["settings"], name)
                if at > _set_at(raw["settings"], name):
                    self._put_setting(raw, name, other["settings"][name], at.isoformat())
                    changed = True
            ours = _log_ids(raw)
            for key, value in _log_ids(other).items():
                if key not in ours:
                    raw["log"].append(value)
                    changed = True
                elif _at(value) > _at(ours[key]):
                    ours[key].update(value)
                    changed = True
        return changed

    def _understood(self, raw: dict[str, Any]) -> Saved:
        """What the file says. An entry that cannot be understood stays in the file as it is."""
        self._odd = 0
        out = Saved()
        for value in raw["people"].values():
            try:
                known = {k: v for k, v in value.items() if k in Person.model_fields}
                out.people.append(Person.model_validate(known))
            except (ValidationError, AttributeError):
                self._odd += 1
        for key, value in raw["ticks"].items():
            given = raw["assigned"].get(key)
            if isinstance(given, dict) and given.get("name") and _since(given) > _at(value):
                continue  # ticked before it was given to somebody else
            if isinstance(value, dict) and value.get("on") is False and value.get("later") is True:
                continue  # it was off for its month; when that comes it starts as new
            if isinstance(value, dict) and isinstance(value.get("on"), bool):
                out.ticks[key] = value["on"]
                if value.get("insisted") is True:
                    out.insisted.add(key)
                if isinstance(value.get("amount"), int | float):
                    out.amounts[key] = value["amount"]
            else:
                self._odd += 1
        for key, value in raw["assigned"].items():
            if isinstance(value, dict) and isinstance(value.get("name"), str):
                if value["name"].strip():
                    out.assigned[key] = value["name"]
                    out.agreed[key] = str(value.get("says") or "")
            else:
                self._odd += 1
        out.settings, odd = self._settings(raw)
        self._odd += odd
        for value in raw["log"]:
            try:
                out.log.append(Sent.model_validate(value))
            except ValidationError:
                self._odd += 1
        return out

    @staticmethod
    def _settings(raw: dict[str, Any]) -> tuple[ReminderSettings, int]:
        """Each setting on its own, so one bad value does not lose the others."""
        out, odd = ReminderSettings(), 0
        for name in ReminderSettings.model_fields:
            if name in raw["settings"]:
                try:
                    new = {**out.model_dump(), name: raw["settings"][name]}
                    out = clean_settings(ReminderSettings.model_validate(new))
                except (ValidationError, APError):
                    odd += 1
        return out, odd

    def about(self, invoices: list[Invoice]) -> None:
        """The tracker's rows now. A choice for one with no Vendor ID is kept with its vendor."""
        self._ids = ids_now((i.number, i.vendor_id) for i in invoices)
        self._blank = {i.id: name_key(i.vendor) for i in invoices if not i.vendor_id.strip()}
        self._with_id = {i.number.strip() for i in invoices if i.vendor_id.strip()}
        self._rows = Counter(i.number.strip() for i in invoices)

    def _carry(self, raw: dict[str, Any]) -> None:
        for part in ("ticks", "assigned"):
            raw[part] = carried(raw[part], self._ids)

    def _others(self, key: str, value: Any) -> bool:
        """Said about another vendor's invoice: two had this number and no Vendor ID, and the one
        it was about has an ID now. When the choice does not name its vendor, nobody can tell."""
        row = key.split("|GRREQ|")[0]
        number = row.split("|")[0].strip()
        if row not in self._blank or self._rows[number] < 2:
            return False
        said = value.get("vendor") if isinstance(value, dict) else None
        if said is None:
            return number in self._with_id
        return said != self._blank[row]

    def _whose(self, key: str) -> dict[str, str]:
        row = key.split("|GRREQ|")[0]
        return {"vendor": self._blank[row]} if row in self._blank else {}

    def load(self) -> Saved:
        raw = self.doc.read()
        self._merge_conflicts(raw)
        self._carry(raw)
        for part in ("ticks", "assigned"):
            raw[part] = {k: v for k, v in raw[part].items() if not self._others(k, v)}
        return self._understood(raw)

    @property
    def warnings(self) -> list[str]:
        out = list(self.doc.kept)
        if self.doc.problem:
            out.append(self.doc.problem)
        if self._odd:
            out.append(
                f"{self._odd} {'entry' if self._odd == 1 else 'entries'} in {NAME} could not be "
                "understood. AP left them as they are."
            )
        for name in self._copies:
            out.append(f"OneDrive kept a second reminders file, “{name}”, that AP could not read.")
        return out

    # -- writing -----------------------------------------------------------------------------
    def _update(self, change: Callable[[dict[str, Any]], bool]) -> None:
        def whole(raw: dict[str, Any]) -> bool:
            merged = self._merge_conflicts(raw)
            return change(raw) or merged

        self.doc.update(whole)

    def absorb(self) -> None:
        """Save what OneDrive's conflict copies have that is newer. Done at every refresh."""
        if not any(self.folder.glob("ap-reminders-*.json")):
            return
        try:
            self._update(lambda raw: False)
        except APError as exc:
            log.warning("the conflict copies were not merged yet: %s", exc.message)

    def _stamp(self, *before: datetime) -> str:
        """Now, or just after the last word on it: another PC's clock may run ahead."""
        later = [b + timedelta(milliseconds=1) for b in before]
        return max([self.now(), *later]).isoformat()

    def _put_person(self, raw: dict[str, Any], person: Person) -> None:
        key = name_key(person.name)
        before = raw["people"].get(key)
        at = self._stamp(_at(before), _when(raw["removed"].pop(key, None)))
        extra = before if isinstance(before, dict) else {}
        raw["people"][key] = {**extra, **person.model_dump(mode="json"), "at": at}

    def _take_person(self, raw: dict[str, Any], key: str) -> bool:
        gone = raw["people"].pop(key, None)
        if gone is not None:
            raw["removed"][key] = self._stamp(_at(gone))
        return gone is not None

    def save_person(self, person: Person, old_name: str = "") -> Person:
        """Add a person, or change one: ``old_name`` is the name they had until now."""
        person = clean_person(person)
        key, old = name_key(person.name), name_key(old_name)

        def change(raw: dict[str, Any]) -> bool:
            if key != old and key in raw["people"]:
                raise APError("exists", f"{person.name} is in the directory already.")
            if old and old != key:
                self._take_person(raw, old)
                for entry in raw["log"]:  # what was sent to them stays theirs
                    if isinstance(entry, dict) and name_key(str(entry.get("name") or "")) == old:
                        entry.update(name=person.name, at=self._stamp(_at(entry)))
            self._put_person(raw, person)
            return True

        self._update(change)
        return person

    def remove_person(self, name: str) -> None:
        self._update(lambda raw: self._take_person(raw, name_key(name)))

    def set_ticks(
        self, ids: list[str], on: bool, finished: Iterable[str] = (), unticked: Iterable[str] = (),
        billed: dict[str, float] | None = None, later: Iterable[str] = (),
    ) -> None:  # fmt: skip
        """``finished``: invoices recorded or paid; their old ticks are forgotten. ``unticked``:
        the rows that start unticked now, so a tick on one is a person who insists. ``billed``: by
        row, for a person's part of a shared invoice. ``later``: the rows for a later month."""
        ids = [key_now(k, self._ids) for k in ids]
        done, out, amounts, ahead = set(finished), set(unticked), billed or {}, set(later)

        def change(raw: dict[str, Any]) -> bool:
            self._carry(raw)
            ticks = raw["ticks"]
            for key in ids:
                at = self._stamp(_at(ticks.get(key)), _since(raw["assigned"].get(key)))
                ticks[key] = {"on": on, "insisted": on and key in out, "at": at} | self._whose(key)
                if not on and key in ahead:
                    ticks[key]["later"] = True
                if key in amounts:
                    ticks[key]["amount"] = amounts[key]
            for part in (ticks, raw["assigned"]):
                for key in [k for k in part if k.split("|GRREQ|")[0] in done]:
                    if _at(part[key]) < self.now() - KEEP_TICKS:
                        del part[key]
            return bool(ids)

        self._update(change)

    def assign(
        self, row_id: str, name: str, says: str = "", since: str = ""
    ) -> dict[str, str]:
        """Whom to ask about an invoice, instead of the tracker's requestor. ``says``: what the
        row said then (``said_now``). ``since``: for Undo. Gives all three as they were."""
        row_id = key_now(row_id, self._ids)
        name, before = clean_line(name, "The name"), {"name": "", "says": "", "since": ""}

        def change(raw: dict[str, Any]) -> bool:
            self._carry(raw)
            had = raw["assigned"].get(row_id)
            if had is not None and self._others(row_id, had):
                had = None
            if isinstance(had, dict):
                before.update({k: str(had.get(k) or "") for k in before})
                before["since"] = before["since"] or str(had.get("at") or "")
            if before["name"] == name:
                return False
            at = self._stamp(_at(had), _at(raw["ticks"].get(row_id)))
            raw["assigned"][row_id] = {
                "name": name, "says": says, "since": since or at, "at": at, **self._whose(row_id),
            }  # fmt: skip
            return True

        self._update(change)
        return before

    @staticmethod
    def _put_setting(raw: dict[str, Any], name: str, value: Any, at: str) -> None:
        settings = raw["settings"]
        if not isinstance(settings.get("times"), dict):
            settings["times"] = {n: settings.get("at") for n in settings if n != "at"}
            settings["times"].pop("times", None)
        settings[name] = value
        settings["times"][name] = at
        settings["at"] = max(_when(at), _at(settings)).isoformat()

    def set_settings(self, settings: dict[str, Any]) -> ReminderSettings:
        """Change the settings given; the others stay. Only what differs from before is saved, so
        an import can still fill in what nobody chose."""
        made: list[ReminderSettings] = []

        def change(raw: dict[str, Any]) -> bool:
            now, _ = self._settings(raw)
            new = clean_settings(ReminderSettings.model_validate({**now.model_dump(), **settings}))
            made[:] = [new]
            old, wanted = now.model_dump(mode="json"), new.model_dump(mode="json")
            differ = {k: v for k, v in wanted.items() if v != old[k]}
            for name, value in differ.items():
                self._put_setting(raw, name, value, self._stamp(_set_at(raw["settings"], name)))
            return bool(differ)

        self._update(change)
        return made[0]

    # -- the log -----------------------------------------------------------------------------
    def log_opened(
        self,
        name: str,
        to: str,
        cc: str,
        row_ids: list[str],
        invoice_ids: list[str],
        at: datetime,
        *,
        subject: str = "",
        entry_id: str = "",
    ) -> str:
        entry = Sent(
            id=entry_id or new_tag(), name=name, to=to, cc=cc, subject=subject, row_ids=row_ids,
            invoice_ids=invoice_ids, invoices=len(invoice_ids), opened=at, at=self.now(),
        )  # fmt: skip

        def change(raw: dict[str, Any]) -> bool:
            raw["log"].append(entry.model_dump(mode="json"))
            return True

        self._update(change)
        return entry.id

    def log_copied(self, message: Message, name: str, rows: list[ReminderRow]) -> None:
        """A person copied the message, pasted it into an email of their own and sent that."""
        now, ids = self.now(), list(dict.fromkeys(r.invoice_id for r in rows))
        entry = Sent(
            id=new_tag(), name=name, to=message.to, cc=message.cc, subject=message.subject,
            row_ids=[r.id for r in rows], invoice_ids=ids, invoices=len(ids), sent=now, how="copy",
            at=now,
        )  # fmt: skip

        def change(raw: dict[str, Any]) -> bool:
            raw["log"].append(entry.model_dump(mode="json"))
            return True

        self._update(change)

    def _set(self, entry_id: str, **new: Any) -> None:
        def change(raw: dict[str, Any]) -> bool:
            entry = _log_ids(raw).get(entry_id)
            if entry is None:
                raise NotSaved("AP does not know that message, so nothing was saved.")
            if all(entry.get(k) == v for k, v in new.items()):
                return False
            entry.update(new, at=self._stamp(_at(entry)))
            return True

        self._update(change)

    def log_sent(self, entry_id: str, at: datetime, how: str = "outlook") -> None:
        self._set(entry_id, sent=at.isoformat(), how=how, probably=None)

    def log_probably(self, entry_id: str, at: datetime) -> None:
        """An email like it went out. It counts as sent once a person says it is the one."""
        self._set(entry_id, probably=at.isoformat())

    def undo_sent(self, entry_id: str) -> None:
        self._set(entry_id, sent=None, how="", probably=None, not_it=True)

    def waiting(self) -> list[Sent]:
        """The messages opened lately and not seen as sent."""
        now = self.now()
        return [
            e
            for e in self.load().log
            if e.opened and not e.sent and now - _when(e.opened) <= WATCHED
        ]

    def mark_sent(self, name: str, sent: bool) -> None:
        """The person says the last message for ``name`` was sent, or was not. Only that one is
        meant, never an older one: saying the same twice changes nothing."""
        now = self.now()
        mine = [
            e
            for e in self.load().log
            if name_key(e.name) == name_key(name)
            and (at := e.opened or (e.sent if e.how == "copy" else None))
            and now - _when(at) <= WATCHED
        ]
        if not mine:
            raise APError("not_found", "AP opened no message for this person lately.")
        last = max(mine, key=lambda e: _when(e.opened or e.sent))
        if sent and not last.sent:
            self.log_sent(last.id, last.probably or now, "person")
        elif not sent and (last.sent or last.probably):
            self.undo_sent(last.id)

    # -- the old workbook --------------------------------------------------------------------
    def merge_import(
        self,
        people: list[Person],
        sent: list[dict[str, Any]],
        settings: ReminderSettings | None = None,
    ) -> dict[str, Any]:
        """Add what is missing: new people, empty fields, settings nobody chose, sends not in the
        log. What a person typed stays, and the same workbook can be read twice."""
        counts: dict[str, Any] = {}

        def change(raw: dict[str, Any]) -> bool:
            counts.update(people=0, filled=0, sent=0, settings=0, warnings=[])
            for person in people:
                self._import_person(raw, person, counts)
            known = _log_ids(raw)
            for item in sent:
                entry = self._imported(item)
                if entry and entry.id not in known:
                    known[entry.id] = entry.model_dump(mode="json")
                    raw["log"].append(known[entry.id])
                    counts["sent"] += 1
            if settings:
                self._import_settings(raw, settings, counts)
            return any(counts[k] for k in ("people", "filled", "sent", "settings"))

        self._update(change)
        return counts

    def _import_person(self, raw: dict[str, Any], person: Person, counts: dict[str, Any]) -> None:
        fields = person.model_dump()
        for name in ("email", "manager_email"):
            try:
                clean_email(fields[name])
            except APError:
                fields[name] = ""
                counts["warnings"].append(f"{person.name}: an email address is not valid.")
        try:
            person = clean_person(Person(**fields))
        except APError:
            counts["warnings"].append("A person without a usable name was left out.")
            return
        there = raw["people"].get(name_key(person.name))
        if there is None and name_key(person.name) in raw["removed"]:
            counts["warnings"].append(f"{person.name} was removed in AP and stays out.")
            return
        if there is None:
            self._put_person(raw, person)
            counts["people"] += 1
            return
        if not isinstance(there, dict):
            return
        new = person.model_dump()
        empty = {k: new[k] for k in ("email", "manager", "manager_email") if not there.get(k)}
        if there.get("manager") and name_key(str(there["manager"])) != name_key(person.manager):
            empty.pop("manager_email", None)  # another manager's address
        if there.get("manager_email") and there["manager_email"] != person.manager_email:
            empty.pop("manager", None)
        empty = {k: v for k, v in empty.items() if v}
        if empty:
            there.update(empty, at=self._stamp(_at(there)))
            counts["filled"] += 1

    @staticmethod
    def _imported(item: dict[str, Any]) -> Sent | None:
        at, name = _when(item.get("at")), str(item.get("name") or "")
        if at == LONG_AGO or not name.strip():
            return None
        to = str(item.get("to") or "")
        # the time as the workbook writes it: the same on every PC
        digest = hashlib.sha256(f"{item['at']}|{name_key(name)}|{to}".encode()).hexdigest()
        return Sent(
            id=f"workbook-{digest[:16]}", name=" ".join(name.split()), to=to,
            invoices=int(item.get("invoices") or 0), sent=at, how="workbook", at=at,
        )  # fmt: skip

    def _import_settings(
        self, raw: dict[str, Any], settings: ReminderSettings, counts: dict[str, Any]
    ) -> None:
        usual = ReminderSettings().model_dump()
        for name, value in settings.model_dump().items():
            if name in raw["settings"] or value == usual[name]:
                continue
            try:
                clean = clean_settings(ReminderSettings.model_validate({name: value}))
            except (ValidationError, APError):
                what = name.replace("_", " ")
                counts["warnings"].append(f"The workbook's “{what}” could not be used.")
                continue
            self._put_setting(raw, name, clean.model_dump(mode="json")[name], self._stamp())
            counts["settings"] += 1


# -- one message ---------------------------------------------------------------------------------
@dataclass
class Ready:
    message: Message
    person: ReminderPerson
    files: list[Path]  # one for each attachment, in the same order


def make_message(ws: Workspace, name: str, cc_manager: bool | None) -> Ready:
    """The finished message for a person and the PDFs that go with it. A PDF that is not there is
    a warning in the message, not a failure."""
    from ap.message import compose

    snap, found = ws.snapshot(), ws.reminders()
    person = next((p for p in found.people if name_key(p.person.name) == name_key(name)), None)
    if snap is None or person is None:
        raise APError("not_found", "There is nothing to remind this person about. Refresh first.")
    cc = person.person.cc_manager if cc_manager is None else cc_manager
    message = compose(person, snap, found.settings, cc_manager=cc, today=ws.today())
    kept, files, names, warnings = [], [], set(), list(message.warnings)
    for a in message.attachments:
        try:
            path = ws.pdf_path(a.file_id)
        except (APError, OSError) as exc:
            log.warning("a PDF was not attached: %s", exc)
            warnings.append(f"The PDF “{a.name}” was not found, so it is not attached.")
            continue
        if path in files:
            continue
        files.append(path)
        stem, n, name = Path(a.name).stem, 1, a.name
        while name.casefold() in names:
            n += 1
            name = f"{stem} ({n}).pdf"
        names.add(name.casefold())
        kept.append(a.model_copy(update={"name": name}))
    message = message.model_copy(update={"attachments": kept, "warnings": warnings})
    return Ready(message, person, files)


def named_files(ws: Workspace, ready: Ready, place: Path) -> list[Path]:
    """The PDFs under the names the message gives them. Outlook takes the name from the file, so
    one with another name is copied into ``place``, in AP's cache. The original stays as it is."""
    out = []
    for a, path in zip(ready.message.attachments, ready.files, strict=True):
        if path.name != a.name:
            _, data = ws.pdf(a.file_id)
            path = place / a.name
            ws.area.write_bytes(path, data)
        out.append(path)
    return out
