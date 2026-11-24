"""Who is reminded about what (AP_Plan.md section 6, AP_Design.md 5.7). Plain functions: invoices,
the Directory and the reminders already recorded go in; plain data comes out. The only I/O is
``save_drafts`` (new ``.eml`` files) and ``add_sent_records`` (the store), kept apart.

Who gets which line (AP_Plan.md section 6):

- a line's own requestor (the invoice's when the line has none);
- Goods receipt (GR) flags go to the PO's receptor when it is known, else to the requestor;
- no PO, pending approval and vendor setup go to the requestor.

The spam guard: nobody is emailed twice within ``rules.days_between`` days. Managers are copied
from the Nth reminder, or after N days (``rules/remind.toml``, ``[app]``). A line nobody can be
named for (or a person with no email address) is "Check", never guessed.

Nothing here sends mail. ``Decimal`` for money, ``datetime.date`` for dates.
"""

from __future__ import annotations

import html
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from email.message import EmailMessage
from email.policy import SMTP
from pathlib import Path
from typing import Any, Literal

from ap.config import Config
from ap.money import exact_decimal
from ap.record import FLAG_LABELS, FlagCode, Invoice, InvoiceLine, Status
from ap.remind_rules import RemindRules

Kind = Literal["missing_po", "pending_approval", "missing_gr", "vendor_setup"]
KINDS: tuple[Kind, ...] = ("missing_po", "pending_approval", "missing_gr", "vendor_setup")
FLAG_KIND: dict[FlagCode, Kind] = {
    FlagCode.NO_PO: "missing_po",
    FlagCode.NEW_PO_NEEDED: "missing_po",
    FlagCode.PR_PENDING_APPROVAL: "pending_approval",
    FlagCode.PO_PENDING_APPROVAL: "pending_approval",
    FlagCode.NO_GR: "missing_gr",
    FlagCode.PARTIAL_GR: "missing_gr",
    FlagCode.VENDOR_NOT_SET_UP: "vendor_setup",
}
AREA = "reminders"
PDF_MAX_BYTES = 20 * 1024 * 1024
MODES = ("test", "draft", "send")
CHECK_NAME = "(Nobody Named)"
# the reminder tool's day bands (Decisions 42), for the colour of the days column in the email
DAY_BANDS = ((0, 9), (10, 19), (20, 29))


@dataclass(frozen=True)
class Person:
    name: str
    email: str | None
    manager: str | None = None
    department: str | None = None
    active: bool = True


@dataclass(frozen=True)
class Item:
    """One reminder line: an invoice line (or the whole invoice when it has no lines)."""

    key: str  # "<invoice id>:<line no>:<kind>"
    invoice_id: int
    line_no: int  # 0 when the invoice has no lines
    kind: Kind
    person: str  # who it goes to, "" when nobody can be named
    why_check: str  # the plain reason when person is ""
    company: str | None
    vendor: str
    invoice_number: str
    invoice_date: date | None
    po: str  # the PO (or PR) of the line
    amount: Decimal | None  # the line's amount
    invoice_amount: Decimal | None  # the whole invoice, for reference
    currency: str | None
    description: str
    date_received: date | None
    days_waiting: int | None
    pdfs: tuple[str, ...]  # invoice PDFs, relative to the AP root
    sent_count: int = 0
    last_sent: date | None = None


@dataclass(frozen=True)
class SentRecord:
    person: str
    item_key: str
    invoice_id: int | None
    sent_on: date
    mode: str  # "sent" or "drafted"


@dataclass
class Bundle:
    """Everything one person is to be emailed."""

    person: str
    email: str | None
    manager: str | None
    manager_email: str | None
    items: list[Item] = field(default_factory=list)
    status: str = "Ready"
    status_note: str = ""
    last_emailed: date | None = None
    warnings: list[str] = field(default_factory=list)


# -- reading the record ----------------------------------------------------------------------

def money_text(value: Decimal | None) -> str | None:
    return None if value is None else format(value, "f")


def clean_header(value: object) -> str:
    """A header value with every control character (CR, LF, tab...) taken out."""
    return _CONTROL.sub("", "" if value is None else str(value)).strip()


def directory(person_records: Iterable[Any]) -> dict[str, Person]:
    """The Directory (``area="settings", kind="person"``) by lower-case name."""
    out: dict[str, Person] = {}
    for rec in person_records:
        d = rec.data
        name = clean_header(d.get("name") or rec.key)
        if not name:
            continue
        out[name.casefold()] = Person(
            name=name, email=(clean_header(d.get("email")) or None),
            manager=(clean_header(d.get("manager")) or None),
            department=(d.get("department") or None), active=bool(d.get("active", True)))
    return out


def receptors(records: Iterable[Any]) -> dict[str, str]:
    """PO -> the receptor named in the PO list (``area="reminders", kind="receptor"``)."""
    return {str(r.key): str(r.data["name"]) for r in records if r.data.get("name")}


def counts_as_sent(s: SentRecord, count_drafts: bool) -> bool:
    """A real send always counts; a saved draft only while ``drafts_count_as_sent`` is on."""
    return s.mode == "sent" or (count_drafts and s.mode == "drafted")


def sent_records(records: Iterable[Any]) -> list[SentRecord]:
    out = []
    for r in records:
        try:
            on = date.fromisoformat(str(r.data["sent_on"]))
        except (KeyError, ValueError):
            continue
        out.append(SentRecord(
            person=str(r.data.get("person") or ""), item_key=str(r.data.get("item_key") or ""),
            invoice_id=r.invoice_id, sent_on=on, mode=str(r.data.get("mode") or "sent")))
    return out


# -- who gets which line -----------------------------------------------------------------------

_PO_NUMBER = re.compile(r"(?<!\d)\d{10}(?!\d)")


def gr_named_pos(inv: Invoice) -> set[str]:
    """The PO numbers named in the notes of the invoice's GR flags (per-line GR flags carry
    their PO in the note). Empty when no GR flag names one."""
    named: set[str] = set()
    for f in inv.flags:
        if FLAG_KIND.get(f.code) == "missing_gr" and f.note:
            named.update(_PO_NUMBER.findall(f.note))
    return named


def _line_applies(kind: Kind, line: InvoiceLine, lines: Sequence[InvoiceLine],
                  named: set[str] = frozenset()) -> bool:  # type: ignore[assignment]
    if kind == "missing_gr":
        if named:  # a GR flag names its PO: only the lines on that PO, not ones already received
            return (line.po or "").strip() in named
        with_po = [ln for ln in lines if ln.po]
        return bool(line.po) or not with_po
    if kind == "missing_po":
        without = [ln for ln in lines if not ln.po]
        return not line.po or not without
    return True


def build_items(
    invoices: Iterable[Invoice],
    receptor_of: Mapping[str, str],
    sent: Sequence[SentRecord],
    today: date,
    *,
    count_drafts: bool = False,
) -> list[Item]:
    """The reminder lines of every Pending invoice, in invoice order. Void, Paid and the rest
    are never chased; neither is a line the invoice's flags do not concern. With ``count_drafts``
    a saved draft counts like a send for the reminder number and date."""
    counts: dict[str, int] = {}
    last: dict[str, date] = {}
    for s in sent:
        if not counts_as_sent(s, count_drafts):
            continue
        counts[s.item_key] = counts.get(s.item_key, 0) + 1
        if s.item_key not in last or s.sent_on > last[s.item_key]:
            last[s.item_key] = s.sent_on
    items: list[Item] = []
    for inv in invoices:
        if inv.status != Status.PENDING:
            continue
        kinds: list[Kind] = []
        for f in inv.flags:
            k = FLAG_KIND.get(f.code)
            if k and k not in kinds:
                kinds.append(k)
        if not kinds:
            continue
        lines: Sequence[InvoiceLine | None] = inv.lines or (None,)
        named = gr_named_pos(inv)
        for kind in kinds:
            for ln in lines:
                if ln is not None and not _line_applies(kind, ln, inv.lines, named):
                    continue
                items.append(_item(inv, ln, kind, receptor_of, counts, last, today))
    return items


def _item(inv: Invoice, ln: InvoiceLine | None, kind: Kind, receptor_of: Mapping[str, str],
          counts: Mapping[str, int], last: Mapping[str, date], today: date) -> Item:
    line_no = ln.line_no if ln else 0
    requestor = ((ln.requestor if ln else None) or inv.requestor or "").strip()
    po = ((ln.po or ln.pr) if ln else None) or ""
    if not po and ln is None and inv.pr_po:
        po = inv.pr_po
    person, why = requestor, ""
    if kind == "missing_gr":
        receptor = receptor_of.get(po.strip()) if po else None
        if receptor:
            person = receptor
    if not person:
        why = "The invoice has no requestor, so AP does not know who to ask."
    key = f"{inv.id}:{line_no}:{kind}"
    amount = (ln.amount if ln and ln.amount is not None else inv.amount)
    return Item(
        key=key, invoice_id=inv.id, line_no=line_no, kind=kind, person=person, why_check=why,
        company=inv.company, vendor=inv.vendor_name or "Unknown Vendor",
        invoice_number=inv.invoice_number or "No Number", invoice_date=inv.invoice_date, po=po,
        amount=amount, invoice_amount=inv.amount, currency=inv.currency,
        description=(inv.description or ""),
        date_received=inv.date_received,
        days_waiting=(today - inv.date_received).days if inv.date_received else None,
        pdfs=tuple(d.path for d in inv.documents), sent_count=counts.get(key, 0),
        last_sent=last.get(key))


def group_by_person(
    items: Sequence[Item],
    people: Mapping[str, Person],
    sent: Sequence[SentRecord],
    today: date,
    rules: RemindRules,
    mode: str = "draft",
) -> list[Bundle]:
    """One bundle per person (the Check bundle, for lines nobody can be named for, last).

    Status words: Check (no name or no email), Sent / Drafted (already today), Held (the spam
    guard: emailed fewer than ``days_between`` days ago) and Ready. In Test mode nothing is
    held back, since the emails go to the user and are not recorded."""
    by_person: dict[str, list[Item]] = {}
    check: list[Item] = []
    for it in items:
        if it.person:
            by_person.setdefault(it.person.casefold(), []).append(it)
        else:
            check.append(it)
    last_sent: dict[str, date] = {}
    today_marks: dict[str, set[str]] = {}
    drafts = rules.app.drafts_count_as_sent
    for s in sent:
        who = s.person.casefold()
        if counts_as_sent(s, drafts) and (who not in last_sent or s.sent_on > last_sent[who]):
            last_sent[who] = s.sent_on
        if s.sent_on == today:
            today_marks.setdefault(who, set()).add(s.mode)
    gap = rules.rules.days_between
    out: list[Bundle] = []
    for who, group in sorted(by_person.items(), key=lambda kv: kv[1][0].person.casefold()):
        name = group[0].person
        p = people.get(who)
        manager = people.get((p.manager or "").casefold()) if p and p.manager else None
        b = Bundle(person=name, email=p.email if p else None,
                   manager=(p.manager if p else None),
                   manager_email=manager.email if manager else None, items=group,
                   last_emailed=last_sent.get(who))
        if p and p.manager:
            if manager is None:
                b.warnings.append(f"Manager {p.manager} is not in the Directory: nobody is copied.")
            elif not manager.active:
                b.manager_email = None
                b.warnings.append(
                    f"Manager {p.manager} is inactive in the Directory: nobody is copied.")
            elif not manager.email:
                b.warnings.append(f"Manager {p.manager} has no email address: nobody is copied.")
        if p and not p.active:
            b.status = "Check"
            b.status_note = "This person is inactive in the Directory: no email is drafted."
        elif not p or not p.email:
            b.status = "Check"
            b.status_note = "There is no email address for this person in the Directory."
        elif mode != "test" and "sent" in today_marks.get(who, set()):
            b.status, b.status_note = "Sent", "Emailed today."
        elif mode != "test" and drafts and "drafted" in today_marks.get(who, set()):
            b.status, b.status_note = "Drafted", "A draft was saved today."
        elif mode != "test" and who in last_sent and (today - last_sent[who]).days < gap:
            b.status = "Held"
            b.status_note = (f"Emailed {last_sent[who]:%m/%d}; the spam guard waits "
                             f"{gap} days between emails.")
        elif mode != "test" and "drafted" in today_marks.get(who, set()):
            b.status, b.status_note = "Drafted", "A draft was saved today."
        out.append(b)
    if check:
        out.append(Bundle(person=CHECK_NAME, email=None, manager=None, manager_email=None,
                          items=check, status="Check",
                          status_note=check[0].why_check))
    return out


def counts_by_kind(items: Iterable[Item]) -> dict[str, int]:
    out = {k: 0 for k in KINDS}
    for it in items:
        out[it.kind] += 1
    return out


# -- managers and the deadline -----------------------------------------------------------------

def manager_copy(items: Sequence[Item], rules: RemindRules) -> str | None:
    """Why the manager is copied on this email, or None. The email being written is reminder
    number ``sent_count + 1`` for its line."""
    app = rules.app
    for it in items:
        if it.sent_count + 1 >= app.manager_copy_from_reminder:
            return f"Reminder {it.sent_count + 1} for {it.vendor} Inv. {it.invoice_number}"
        if it.days_waiting is not None and it.days_waiting >= app.manager_copy_from_days:
            return (f"{it.vendor} Inv. {it.invoice_number} has waited {it.days_waiting} days "
                    f"(copy from {app.manager_copy_from_days})")
    return None


def gr_deadline(today: date, day: int) -> date | None:
    """The next date whose day of the month is ``day`` (today counts); None when day is 0."""
    if not 1 <= day <= 28:
        return None
    if today.day <= day:
        return today.replace(day=day)
    first = today.replace(day=1) + timedelta(days=32)
    return first.replace(day=day)


# -- the email --------------------------------------------------------------------------------

_MONEY_PREFIX = {"USD": "$", "CAD": "CAD$", "EUR": "EUR ", "GBP": "GBP "}


def money_display(amount: Decimal | None, currency: str | None) -> str:
    if amount is None:
        return ""
    cur = (currency or "USD").upper()
    body = f"{abs(amount):,.2f}"
    text = f"{_MONEY_PREFIX.get(cur, cur + ' ')}{body}"
    return f"({text})" if amount < 0 else text


def _e(value: object) -> str:
    return html.escape("" if value is None else str(value), quote=True)


@dataclass(frozen=True)
class Email:
    subject: str
    to: str
    cc: tuple[str, ...]
    html: str
    text: str
    attachments: tuple[str, ...]  # relative paths of the PDFs
    attachment_names: tuple[str, ...]
    lines: tuple[str, ...]  # item keys included
    manager_reason: str | None
    placeholder_wording: bool


def _count(n: int) -> str:
    return f"{n} Invoice" + ("" if n == 1 else "s")


def _heading(rules: RemindRules, kind: Kind) -> str:
    return getattr(rules.app.email, f"heading_{kind}")


def _short(rules: RemindRules, kind: Kind) -> str:
    return getattr(rules.app.email, f"short_{kind}")


def _action(rules: RemindRules, kind: Kind) -> str:
    return getattr(rules.app.email, f"action_{kind}")


def render_email(
    bundle: Bundle,
    skipped: Iterable[str],
    rules: RemindRules,
    today: date,
    *,
    mode: str,
    user_email: str | None,
    user_name: str,
) -> Email | None:
    """The email for one person from the lines not skipped, or None if none are left.

    Test mode addresses the user only (and never copies the manager); Draft and Send address
    the person, with the manager copied when the rule says so. Every value is escaped: invoice
    text is data, never markup."""
    skip = set(skipped)
    items = [i for i in bundle.items if i.key not in skip]
    if not items:
        return None
    e = rules.app.email
    kinds = [k for k in KINDS if any(i.kind == k for i in items)]
    reason = manager_copy(items, rules) if bundle.manager_email else None
    cc: list[str] = []
    to = bundle.email or ""
    if mode == "test":
        to, reason = user_email or "", None
    elif reason and bundle.manager_email:
        cc.append(bundle.manager_email)
    subject = e.subject.format(
        missing=" / ".join(_short(rules, k) for k in kinds),
        count=_count(len({i.invoice_id for i in items})))
    if mode == "test":
        subject = f"[TEST for {bundle.person}] {subject}"
    deadline = gr_deadline(today, rules.app.gr_deadline_day)
    parts = [f"<p>{_e(e.greeting.format(name=bundle.person))}</p>", f"<p>{_e(e.intro)}</p>"]
    text = [e.greeting.format(name=bundle.person), "", e.intro, ""]
    pdfs: list[str] = []
    for kind in kinds:
        rows = [i for i in items if i.kind == kind]
        parts.append(f"<h3>{_e(_heading(rules, kind))}</h3>")
        parts.append(f"<p>{_e(_action(rules, kind))}</p>")
        parts.append('<table border="1" cellpadding="6" cellspacing="0" '
                     'style="border-collapse:collapse;font-size:13px">')
        parts.append("<tr>" + "".join(f"<th align=\"left\">{h}</th>" for h in (
            "Vendor", "Invoice #", "Invoice Date", "PO / PR", "Line Amount", "Invoice Total",
            "Days", "Reminder")) + "</tr>")
        text.append(_heading(rules, kind).upper())
        text.append(_action(rules, kind))
        for i in rows:
            line_amt = money_display(i.amount, i.currency)
            total = money_display(i.invoice_amount, i.currency)
            parts.append("<tr>" + "".join(f"<td>{_e(v)}</td>" for v in (
                i.vendor, i.invoice_number,
                i.invoice_date.strftime("%m/%d/%Y") if i.invoice_date else "",
                i.po, line_amt, total, "" if i.days_waiting is None else i.days_waiting,
                i.sent_count + 1)) + "</tr>")
            text.append(f"- {i.vendor} Inv. {i.invoice_number}, PO {i.po or '-'}, "
                        f"line {line_amt}, invoice {total}, {i.days_waiting} days")
            if kind != "pending_approval":
                for p in i.pdfs:
                    if p not in pdfs:
                        pdfs.append(p)
        parts.append("</table>")
        text.append("")
    if "missing_gr" in kinds and deadline:
        line = e.deadline.format(deadline=f"{deadline:%m/%d/%Y}")
        parts.append(f"<p>{_e(line)}</p>")
        text += [line, ""]
    if pdfs:
        parts.append(f"<p>{_e(e.attachments)}</p>")
        text += [e.attachments, ""]
    if cc:
        parts.append(f"<p>{_e(e.manager_note)}</p>")
        text += [e.manager_note, ""]
    parts.append(f"<p>{_e(e.closing)}<br>{_e(e.signature)}</p>")
    text += [e.closing, e.signature]
    names = tuple(Path(p).name for p in pdfs)
    return Email(
        subject=subject, to=to, cc=tuple(cc), html="\n".join(parts), text="\n".join(text),
        attachments=tuple(pdfs), attachment_names=names,
        lines=tuple(i.key for i in items), manager_reason=reason,
        placeholder_wording=not rules.app.wording_approved)


# -- drafts: new .eml files, never overwritten ---------------------------------------------------

_CONTROL = re.compile(r"[\x00-\x1f\x7f\u2028\u2029]")
_BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def drafts_folder(config: Config, today: date) -> Path:
    """``<automation>/AP App/Reminder Drafts/<YYYY-MM-DD>`` (inside the sandbox, guarded)."""
    return config.guard(config.automation_dir / "AP App" / "Reminder Drafts" / f"{today:%Y-%m-%d}")


def eml_bytes(email: Email, sender: str, config: Config) -> bytes:
    """The draft as an ``.eml`` that Outlook opens as an unsent message (X-Unsent)."""
    msg = EmailMessage(policy=SMTP)
    msg["From"], msg["To"] = clean_header(sender), clean_header(email.to)
    msg["Subject"] = clean_header(email.subject)
    if email.cc:
        msg["Cc"] = ", ".join(clean_header(c) for c in email.cc)
    msg["X-Unsent"] = "1"
    msg.set_content(email.text)
    msg.add_alternative(email.html, subtype="html")
    used: set[str] = set()
    for rel in email.attachments:
        path = config.guard(config.sandbox_root / rel)
        try:
            if not path.is_file() or path.stat().st_size > PDF_MAX_BYTES:
                continue
            data = path.read_bytes()
        except OSError:  # a file still syncing: left off, the preview already lists it
            continue
        name = clean_header(path.name)
        if name in used:
            continue
        used.add(name)
        msg.add_attachment(data, maintype="application", subtype="pdf", filename=name)
    return msg.as_bytes()


def save_draft(config: Config, folder: Path, name: str, data: bytes, prefix: str = "") -> Path:
    """Write a NEW file in ``folder``; a taken name gets ``(2)``, ``(3)``... Never overwrites."""
    config.guard(folder)
    folder.mkdir(parents=True, exist_ok=True)
    stem = _BAD.sub("", f"{prefix}{name}").strip(" .") or "Reminder"
    for n in range(1, 1000):
        path = folder / (f"{stem}.eml" if n == 1 else f"{stem} ({n}).eml")
        try:
            with path.open("xb") as fh:
                fh.write(data)
        except FileExistsError:
            continue
        return path
    raise FileExistsError(f"no free name for {stem} in {folder}")


def history_row(rec: Any) -> dict[str, Any]:
    d = rec.data
    return {
        "mode": d.get("mode") or "sent", "person": d.get("person"), "to": d.get("to"),
        "cc": d.get("cc") or [], "kind": d.get("kind"), "line_no": d.get("line_no"),
        "reminder_no": d.get("reminder_no"), "sent_on": d.get("sent_on"),
        "amount": d.get("amount"), "currency": d.get("currency"), "file": d.get("file"),
        "by": rec.by, "at": rec.at.isoformat(),
    }


def clean_amount(value: Any) -> Decimal | None:
    return None if value in (None, "") else exact_decimal(value)


__all__ = [
    "AREA", "Bundle", "CHECK_NAME", "Email", "FLAG_LABELS", "Item", "KINDS", "MODES", "Person",
    "SentRecord", "build_items", "counts_by_kind", "directory", "drafts_folder", "eml_bytes",
    "gr_deadline", "group_by_person", "history_row", "manager_copy", "money_display",
    "money_text", "receptors", "render_email", "save_draft", "sent_records",
]
