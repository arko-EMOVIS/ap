"""One person's reminder email, complete: a person only presses Send in Outlook.

The wording and the look are the ones Arko approved for the reminder workbook, and layout A for
shared invoices (docs/STATUS.md, 62). A change is shown to Arko first. The HTML is for classic
Outlook, which draws it with Word: plain tables, every style inline, widths as attributes too.
Vendor and tracker text is data: ``_clean`` and ``escape`` are the only way into the message.
"""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass, field
from datetime import date
from html import escape
from urllib.parse import quote

from ap.errors import APError
from ap.model import (
    Attachment,
    Invoice,
    Message,
    PurchaseOrder,
    ReminderPerson,
    ReminderRow,
    ReminderSettings,
    Share,
    ShareLine,
    Snapshot,
)
from ap.reminders import clean_email

CENT = 0.005
SUBJECT = "Action Required: Invoices Missing {missing} ({summary})"
GREETING = "Hello {first},"
INTRO = (
    "The invoices below are pending in Accounts Payable and can't be recorded in SAP until the "
    "missing {missing} is in place."
)
SEE_ATTACHED = " Please see the attached invoices for reference."
PO_REQUEST = (
    "Please submit a PO for the invoices below as soon as possible. If a PR or PO has already "
    "been submitted, please reply with the PR or PO number."
)
PO_PARTLY = " Invoices with a current PO listed are only partly covered by that PO."
PO_MORE = "Please submit an additional PO for the remaining amount."
PA_REQUEST = (
    "The PRs and POs for the invoices below are pending approval. Please follow up with the "
    "approvers so they are approved as soon as possible."
)
GR_REQUEST = (
    "Please submit a goods receipt (GR) for the invoices below as soon as possible. If a GR has "
    "already been submitted, please provide the goods receipt."
)
GR_DEADLINE = "Please note that goods receipts need to be submitted by {deadline}."
CONTACT = "If you have any questions, please reply to this email."
CONTACT_PEOPLE = " Please feel free to also reach out to "
CLOSING = "Thank you,"

BODY = "font-family:Aptos,'Aptos Body',Calibri,sans-serif;font-size:11pt;color:#1F1F1F;"
TABLE = "font-family:'Aptos Narrow',Aptos,Calibri,sans-serif;font-size:11pt;"
INK, GREY, RED, LINK = "#1F1F1F", "#A6A6A6", "#C00000", "#0563C1"
HEAD, GREEN = "#F2F2F2", "#E2F0D9"
NOTE = "#7F7F7F"
# from this many days: background, text
DAYS = [(30, "#FBD5DC", "#A1122E"), (20, "#FDE1CC", "#8A3B12"), (10, "#FFF1BF", "#6B5300")]
DAYS_LOW = ("#DFF2E3", "#1E6B3A")
VENDOR_MAX, DESCRIPTION_MAX, DAYS_WIDTH, LABELS_MIN = 220, 260, 120, 250


# -- words and numbers ---------------------------------------------------------------------
def _clean(text: object) -> str:
    """One line of plain text: no line breaks, tabs or hidden characters."""
    return " ".join("".join(c if c.isprintable() else " " for c in str(text)).split())


def money(amount: float, currency: str) -> str:
    """$1.00, CAD$1.00, MXN 1.00; a credit is $(1.00)."""
    code = currency.strip().upper()
    known = {"": "$", "USD": "$", "CAD": "CAD$", "EUR": "\u20ac", "GBP": "\u00a3"}
    value = f"{abs(amount):,.2f}"
    return known.get(code, f"{_clean(code)} ") + (f"({value})" if amount <= -CENT else value)


def _day(d: date | None) -> str:
    return f"{d.month}/{d.day}/{d.year}" if d else ""


def deadline(day: int | None, today: date) -> str:
    """"December 23rd", or nothing when there is no day or it has passed this month."""
    if not day or day < 1:
        return ""
    day = min(day, calendar.monthrange(today.year, today.month)[1])
    if today.day > day:
        return ""
    end = "th" if day in (11, 12, 13) else {1: "st", 2: "nd", 3: "rd"}.get(day % 10, "th")
    return f"{calendar.month_name[today.month]} {day}{end}"


def _numbers(prpo: str) -> list[str]:
    """The numbers of a PR/PO cell, split as the tracker writes them."""
    return [x for x in (_clean(p) for p in re.split(r"[,;/\r\n]| - ", prpo)) if x]


def _pending(prpo: str) -> Cell:
    """One number per line, without "Minor" and "-PA"; one already approved is grey."""
    lines, grey, parts = [], set(), _numbers(prpo)
    for part in parts:
        upper = part.upper()
        named = re.search(r"(?<![A-Z])PRS?(?![A-Z])", upper)
        if named or re.fullmatch(r"20\d{8}", part):
            part = f"PR {part[named.end() if named else 0 :].strip()}"
        elif "-PA" in upper:
            part = part[: upper.index("-PA")].strip()
        elif len(parts) > 1:
            grey.add(len(lines))
        lines.append(part)
    return Cell(lines, "right", grey=grey)


# -- blocks: written once, drawn as HTML and as plain text ------------------------------------
@dataclass
class Cell:
    lines: list[str]
    align: str = "left"
    note: str = ""  # small and grey, before the text
    color: str = INK
    fill: str = ""
    bold: bool = False
    span: int = 1
    wrap: bool = False
    grey: set[int] = field(default_factory=set)  # lines drawn in grey

    def html(self, width: int, pad: int = 3) -> str:
        parts = [
            f'<span style="color:{GREY};">{escape(x)}</span>' if n in self.grey else escape(x)
            for n, x in enumerate(self.lines)
        ]
        inner = "<br>".join(parts) or "&nbsp;"
        if self.note:
            inner = (
                f'<span style="font-size:9pt;font-weight:normal;color:{NOTE};">'
                f"{escape(self.note)}</span>&nbsp;&nbsp; {inner}"
            )
        style = (
            f"width:{width}px;{TABLE}border:1px solid #D0D0D0;padding:{pad}pt 8pt;"
            f"vertical-align:middle;text-align:{self.align};color:{self.color};"
            + (f"background:{self.fill};" if self.fill else "")
            + ("font-weight:bold;" if self.bold else "")
            + ("word-wrap:break-word;" if self.wrap else "white-space:nowrap;")
        )
        attrs = (
            f'width="{width}" align="{self.align}" valign="middle"'
            + (f' colspan="{self.span}"' if self.span > 1 else "")
            + (f' bgcolor="{self.fill}"' if self.fill else "")
            + ("" if self.wrap else " nowrap")
        )
        return f'<td {attrs} style="{style}">{inner}</td>'

    def text(self) -> str:
        words = ", ".join(self.lines)
        return (f"{words} ({self.note})" if self.note else words) + "\t" * (self.span - 1)

    def fit(self) -> int:
        """Pixels for the longest line, a little generous, as in the workbook."""
        longest = max((len(x) for x in self.lines), default=0)
        size = 8 if self.bold else 7.6
        return round(longest * size + (len(self.note) * 6 + 14 if self.note else 0)) + 26


def _amount(value: float, currency: str, **kw) -> Cell:
    color = RED if value <= -CENT else kw.pop("color", INK)
    return Cell([money(value, currency)], "right", color=color, **kw)


@dataclass
class Table:
    heads: list[str]
    rows: list[list[Cell]]
    most: dict[str, int] = field(default_factory=dict)  # the widest a wrapping column may be
    least: dict[str, int] = field(default_factory=dict)

    def widths(self) -> list[int]:
        out = [Cell([h], bold=True).fit() for h in self.heads]
        for row in self.rows:
            at = 0
            for c in row:
                if c.span == 1:
                    out[at] = max(out[at], c.fit())
                at += c.span
        return [
            max(min(w, self.most.get(h, w)), self.least.get(h, 0))
            for w, h in zip(out, self.heads, strict=True)
        ]

    def html(self) -> str:
        widths = self.widths()
        head = [Cell([h], "center", fill=HEAD, bold=True, wrap=True) for h in self.heads]
        out = "".join(c.html(w, 4) for c, w in zip(head, widths, strict=True))
        out = f"<tr>{out}</tr>"
        for row in self.rows:
            at, cells = 0, ""
            for c in row:
                cells += c.html(sum(widths[at : at + c.span]))
                at += c.span
            out += f"<tr>{cells}</tr>"
        total = sum(widths)
        return (
            f'<table width="{total}" cellpadding="0" cellspacing="0" border="0" '
            f'style="width:{total}px;table-layout:fixed;border-collapse:collapse;">{out}</table>'
        )

    def text(self) -> str:
        rows = ["\t".join(self.heads)] + ["\t".join(c.text() for c in r) for r in self.rows]
        return "\n".join(rows)


@dataclass
class Para:
    text_: str
    margin: str = "0 0 10pt 0"
    style: str = ""
    inner: str = ""  # HTML already escaped, when it has links

    def html(self) -> str:
        style = f"margin:{self.margin};{BODY}{self.style}"
        return f'<p style="{style}">{self.inner or escape(self.text_)}</p>'

    def text(self) -> str:
        return self.text_


def _heading(text: str) -> Para:
    return Para(text, "16pt 0 2pt 0", "font-size:12pt;font-weight:bold;")


def _link(address: str, name: str) -> str:
    to = escape(quote(address, safe="@"))
    return (
        f'<a href="mailto:{to}" style="color:{LINK};text-decoration:underline;">'
        f"{escape(name)}</a>"
    )


# -- the invoice tables ----------------------------------------------------------------------
@dataclass
class Asked:
    """One invoice in a table. Two parts of one shared invoice are one line."""

    invoice: Invoice
    rows: list[ReminderRow]

    @property
    def days(self) -> int | None:
        return self.rows[0].days

    def pos(self) -> list[str]:
        named = dict.fromkeys(_clean(po) for r in self.rows for po in r.pos)
        return list(named) or _numbers(self.invoice.prpo)


def _asked(rows: list[ReminderRow], invoices: dict[str, Invoice], missing: str) -> list[Asked]:
    """The invoices of one table, oldest first."""
    found: dict[str, Asked] = {}
    for r in rows:
        if r.missing == missing:
            found.setdefault(r.invoice_id, Asked(invoices[r.invoice_id], [])).rows.append(r)
    return sorted(found.values(), key=lambda a: -1 if a.days is None else a.days, reverse=True)


def _invoice_table(asked: list[Asked], missing: str) -> Table:
    partly = any(r.partly for a in asked for r in a.rows)
    po_head = {"PO": "Current PO" if partly else "", "PA": "PR / PO", "GR": "PO"}[missing]
    described = any(_clean(a.invoice.description) for a in asked)
    heads = ["Company", "Vendor Name", "Invoice #", "Invoice Date", "Amount"]
    heads += ["Description"] * described + [po_head] * bool(po_head) + ["Days Since Received"]
    rows = []
    for a in asked:
        i = a.invoice
        row = [
            Cell([_clean(i.company)]),
            Cell([_clean(i.vendor)], wrap=True),
            Cell([_clean(i.number)], "right"),
            Cell([_day(i.invoice_date)], "right"),
            _amount(round(sum(r.amount for r in a.rows), 2), a.rows[0].currency),
        ]
        if described:
            row.append(Cell([_clean(i.description)], wrap=True))
        if missing == "PA":
            own = all(r.id == r.invoice_id for r in a.rows)  # a part names its own POs
            row.append(_pending(i.prpo) if own else Cell(a.pos(), "right"))
        elif po_head:
            named = missing == "GR" or any(r.partly for r in a.rows)
            row.append(Cell(a.pos() if named else [], "right"))
        if a.days is None:
            row.append(Cell([], "center"))
        else:
            fill, ink = next(((f, c) for n, f, c in DAYS if a.days >= n), DAYS_LOW)
            row.append(Cell([str(a.days)], "center", fill=fill, color=ink, bold=True))
        rows.append(row)
    most = {"Vendor Name": VENDOR_MAX, "Description": DESCRIPTION_MAX, heads[-1]: DAYS_WIDTH}
    return Table(heads, rows, most)


# -- shared invoices ---------------------------------------------------------------------------
@dataclass
class Part:
    """One person's share of one invoice, and which PO its GR goes on."""

    invoice: Invoice
    share: Share
    period: str
    currency: str
    on: dict[str, float] = field(default_factory=dict)  # PO: amount to post on it
    approval: dict[str, float] = field(default_factory=dict)  # it waits for that PO's approval
    new: float = 0.0  # no PO has room for it
    unknown: list[str] = field(default_factory=list)  # not in the exports: their room is not known


def _room(parts: list[Part], pos: dict[str, PurchaseOrder]) -> tuple[dict[str, float], dict]:
    """What each PO can still receive, from the engine's own number for each group: value less
    received is wrong when a PO has closed lines. Where a group's number cannot be split between
    its POs, they share one: "A or B". Returns the room, and the shared name of a PO."""
    room = {n: max(round(p.value - p.received, 2), 0) for n, p in pos.items() if not p.usable}
    groups: dict[tuple[str, ...], float] = {}
    for p in parts:
        usable = tuple(po for po in p.share.pos if po in pos and pos[po].usable)
        groups.setdefault(usable, p.share.room)
    plain = {n: max(round(p.value - p.received, 2), 0) for n, p in pos.items() if p.usable}
    todo = {g: total for g, total in groups.items() if g}
    for g, total in list(todo.items()):
        if abs(sum(plain[po] for po in g) - total) <= 2 * CENT:
            room |= {po: plain[po] for po in g}
            del todo[g]
    names: dict[str, str] = {}
    for g, total in sorted(todo.items(), key=lambda kv: len(kv[0])):
        left = [po for po in g if po not in room and po not in names]
        known = sum(room[x] for x in dict.fromkeys(names.get(po, po) for po in g if po not in left))
        if left:
            name = " or ".join(left)
            names |= {po: name for po in left}
            room[name] = max(round(total - known, 2), 0)
    return room, names


def split_by_po(snapshot: Snapshot) -> dict[str, Part]:
    """Every GR to post, set against the room on its POs: the oldest invoice first, its main PO
    first. The room is used up across all of them, ticked or not, as the engine counts it."""
    invoices = {i.id: i for i in snapshot.invoices}
    pos = {p.number: p for p in snapshot.pos}
    parts = [
        Part(invoices[s.invoice_id], share, s.period, s.currency)
        for s in snapshot.shared
        for share in s.shares
        if s.invoice_id in invoices
    ]
    parts.sort(key=lambda p: (p.invoice.invoice_date or date.max, p.invoice.number))
    room, names = _room(parts, pos)
    group_room: dict[tuple[str, str], float] = {}
    for p in parts:
        group, need = (p.invoice.vendor_id, p.share.group), p.share.to_post
        group_room.setdefault(group, p.share.room)
        for po in dict.fromkeys(names.get(x, x) for x in p.share.pos if x in pos and pos[x].usable):
            take = round(min(need, room[po], group_room[group]), 2)
            if take > CENT:
                p.on[po], need = take, round(need - take, 2)
                room[po] = round(room[po] - take, 2)
                group_room[group] = round(group_room[group] - take, 2)
        for po in p.share.pos:
            if po in pos and not pos[po].usable and pos[po].lane == "approval":
                take = round(min(need, room[po]), 2)
                if take > CENT:
                    p.approval[po], need = take, round(need - take, 2)
                    room[po] = round(room[po] - take, 2)
        if need > CENT:
            absent = [po for po in p.share.pos if po not in pos]
            if absent:
                p.unknown = absent
            else:
                p.new = need
    return {p.share.key: p for p in parts}


Columns = dict[str, list[Part]]  # invoice id: this person's parts of it


def _line_rows(columns: Columns, currency: str) -> list[list[Cell]]:
    """One row per account or item, the months side by side; credit memos last."""
    found: dict[tuple, dict[str, tuple[ShareLine, str]]] = {}
    for month, parts in columns.items():
        for p in parts:
            for x in p.share.lines:
                item, credit, memo = x.item.partition(", credit memo ")
                if credit:
                    item = "Credit memos" if x.account else f"Credit memos, {item}"
                pos = tuple(p.share.pos)
                same = (bool(credit), _clean(x.account) or _clean(item), _clean(item), pos)
                n = 0  # the same line twice on one invoice stays two rows
                while month in found.get((*same, n), {}):
                    n += 1
                found.setdefault((*same, n), {})[month] = (x, _clean(memo))
    ids = any(key[1] != key[2] for key in found)
    rows = []
    for key, by_month in sorted(found.items(), key=lambda kv: kv[0][0]):
        credit, account, item, pos, _ = key
        row = [Cell([item], wrap=True)]
        if ids:
            row.append(Cell([account] if account != item else []))
        row.append(Cell([_clean(po) for po in pos]))
        for month in columns:
            x, memo = by_month.get(month, (None, ""))
            if x is None:
                row.append(Cell([], "right"))
                continue
            page = f"page {x.page}" if x.page else ""
            note = ", ".join(t for t in (memo, page) if t)
            row.append(_amount(x.amount, currency, note=note))
        if len(columns) > 1:
            row.append(_amount(round(sum(x.amount for x, _ in by_month.values()), 2), currency))
        rows.append(row)
    return rows


def _shared_table(columns: Columns, currency: str) -> Table:
    lines = _line_rows(columns, currency)
    months = [parts[0] for parts in columns.values()]
    many = len(months) > 1
    labels = len(lines[0]) - len(months) - many if lines else 2
    heads = ["Account", "Account ID", "PO"] if labels == 3 else ["Item", "PO"]
    periods = [_clean(p.period) or _day(p.invoice.invoice_date) for p in months]

    def total(label: str, of, blank: str = "", **kw) -> list[Cell]:
        values = [round(sum(of(p) for p in parts), 2) for parts in columns.values()]
        values += [round(sum(values), 2)] * many
        cells = [
            _amount(v, currency, **kw) if abs(v) > CENT else Cell([blank], "right", **kw)
            for v in values
        ]
        return [Cell([label], span=labels, **kw), *cells]

    numbers = [Cell([_clean(p.invoice.number)], "right", fill=HEAD, bold=True) for p in months]
    if many:
        numbers.append(Cell([], fill=HEAD))
    zero = money(0, currency)
    rows = [[Cell(["Invoice #"], span=labels, fill=HEAD, bold=True), *numbers], *lines]
    rows.append(total("Your Part", lambda p: p.share.billed, zero, fill=HEAD, bold=True))
    rows.append(total("GR Already in SAP", lambda p: -p.share.existing_gr, "None"))
    rows.append(total("GR to Post", lambda p: p.share.to_post, zero, fill=GREEN, bold=True))
    parts = [p for some in columns.values() for p in some]
    for po in dict.fromkeys(po for p in parts for po in p.on):
        rows.append(total(f"Post on PO {_clean(po)}", lambda p, po=po: p.on.get(po, 0)))
    for po in dict.fromkeys(po for p in parts for po in p.approval):
        label = f"Pending Approval on PO {_clean(po)}"
        rows.append(total(label, lambda p, po=po: p.approval.get(po, 0)))
    if any(p.new for p in parts):
        rows.append(total("Needs a new PO", lambda p: p.new, color=RED, bold=True))
    least = {heads[0]: 140, "PO": LABELS_MIN - 140}
    return Table(heads + periods + ["Total"] * many, rows, {heads[0]: DESCRIPTION_MAX}, least)


def _shared_blocks(parts: list[Part]) -> list[Para | Table]:
    """One table per vendor; amounts in different currencies are never added together."""
    vendors: dict[tuple[str, str], Columns] = {}
    for p in parts:
        columns = vendors.setdefault((p.invoice.vendor_id, p.currency), {})
        columns.setdefault(p.invoice.id, []).append(p)
    blocks: list[Para | Table] = []
    for (_, currency), columns in vendors.items():
        some = [p for ps in columns.values() for p in ps]
        blocks.append(Para(_clean(some[0].invoice.vendor), "14pt 0 4pt 0", "font-weight:bold;"))
        blocks.append(_shared_table(columns, currency))
        if any(p.new for p in some):
            blocks.append(Para(PO_MORE, "6pt 0 0 0"))
    return blocks


# -- the message ---------------------------------------------------------------------------------
def _first(name: str) -> str:
    """The first name, also of "Nair, Priya"."""
    last, _, first = name.partition(",")
    return (first.split() or last.split() or [""])[0]


def _contact(settings: ReminderSettings) -> Para:
    people = [(_clean(c.name or c.email), _clean(c.email)) for c in settings.contacts[:2]]
    people = [(name, email) for name, email in people if name]
    if not people:
        return Para(CONTACT, "16pt 0 0 0")
    names = " or ".join(name for name, _ in people)
    links = " or ".join(_link(e, n) if e else escape(n) for n, e in people)
    before = CONTACT + CONTACT_PEOPLE
    return Para(f"{before}{names}.", "16pt 0 0 0", inner=f"{escape(before)}{links}.")


def _signature(settings: ReminderSettings) -> list[Para]:
    lines = [x for x in map(_clean, settings.signature.splitlines()) if x]
    sender = _clean(settings.sender)
    if sender and sender.casefold() not in (x.casefold() for x in lines):
        lines.append(sender)
    if not lines:
        return []
    html = [f"<b>{escape(lines[0])}</b>"]
    for x in lines[1:]:
        address = re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", x)
        html.append(_link(x, x) if address else escape(x))
    return [Para("\n".join(lines), "10pt 0 0 0", inner="<br>".join(html))]


def _manager(person: ReminderPerson) -> str:
    try:
        return clean_email(person.person.manager_email)
    except APError:
        return ""


def _copies(person: ReminderPerson, settings: ReminderSettings, manager: bool) -> str:
    found = re.split(r"[;,\r\n]", settings.cc)
    if manager:
        found.append(_manager(person))
    seen, out = {_clean(person.person.email).casefold(), ""}, []
    for address in map(_clean, found):
        if address.casefold() not in seen:
            seen.add(address.casefold())
            out.append(address)
    return "; ".join(out)


def _pdf(i: Invoice, file_id: str) -> Attachment:
    name = re.sub(r'[\\/:*?"<>|]', "-", _clean(i.file_name or i.number))
    name += "" if name.lower().endswith(".pdf") else ".pdf"
    return Attachment(file_id=file_id, name=name, invoice_id=i.id)


def _credit_memos(parts: list[Part], invoices: dict[str, Invoice]) -> list[Invoice]:
    """The credit memos deducted from these parts: the lines name them by number."""
    numbers = {
        (p.invoice.vendor_id, _clean(x.item.partition(", credit memo ")[2]))
        for p in parts
        for x in p.share.lines
    }
    return [i for i in invoices.values() if i.number and (i.vendor_id, _clean(i.number)) in numbers]


def _attachments(rows: list[ReminderRow], invoices: dict[str, Invoice], parts: list[Part]):
    files: dict[str, Attachment] = {}
    missing: dict[str, str] = {}
    for r in rows:
        if r.missing == "PA":  # nobody needs the PDF to approve a PO
            continue
        i = invoices[r.invoice_id]
        if not r.file_id:
            missing[i.id] = f"No PDF was found for {_clean(i.number)}."
            continue
        files.setdefault(i.id, _pdf(i, r.file_id))
    for i in _credit_memos(parts, invoices):
        if i.file_id:
            files.setdefault(i.id, _pdf(i, i.file_id))
        else:
            missing[i.id] = f"No PDF was found for credit memo {_clean(i.number)}."
    return list(files.values()), [w for k, w in missing.items() if k not in files]


def compose(
    person: ReminderPerson,
    snapshot: Snapshot,
    settings: ReminderSettings,
    *,
    cc_manager: bool,
    today: date,
) -> Message:
    """The email for one person, with every ticked invoice of theirs."""
    invoices = {i.id: i for i in snapshot.invoices}
    ticked = [r for r in person.rows if r.on]
    rows = [r for r in ticked if r.invoice_id in invoices]
    warnings = [
        f"{_clean(r.invoice_id.split('|')[0])} is no longer in the tracker, so it was left out."
        for r in ticked
        if r.invoice_id not in invoices
    ]
    po, pa, gr = (_asked(rows, invoices, m) for m in ("PO", "PA", "GR"))
    split = split_by_po(snapshot)
    ids = {r.id for r in rows if r.missing == "GR"}
    parts = [p for key, p in split.items() if key in ids]  # oldest first
    files, no_file = _attachments(rows, invoices, parts)
    warnings += no_file
    for p in parts:
        if p.new or p.approval:
            warnings += [f"{_clean(p.invoice.number)}: {_clean(n)}" for n in p.share.notes]
        if p.unknown:
            warnings.append(
                f"{_clean(p.invoice.number)}: PO {_clean(', '.join(p.unknown))} is not in the SAP "
                "exports."
            )
    if not rows:
        return Message(
            name=_clean(person.person.name),
            to=_clean(person.person.email),
            subject="",
            html="",
            text="",
            warnings=[*warnings, "No invoice is ticked."],
        )
    if cc_manager and not _clean(person.person.manager_email):
        warnings.append("The manager has no email address in the directory.")
    elif cc_manager and not _manager(person):
        warnings.append("The manager's email address is not valid, so they are not copied.")

    asks_po = bool(po or pa or any(p.new or p.approval for p in parts))
    missing = " / ".join(["PO"] * asks_po + ["GR"] * bool(gr))
    counts = [(len(po), "missing PO"), (len(pa), "pending approval"), (len(gr), "missing GR")]
    summary = ", ".join(f"{n} {words}" for n, words in counts if n)

    name = _clean(person.person.name)
    blocks: list[Para | Table] = [
        Para(GREETING.format(first=_first(name))),
        Para(INTRO.format(missing=missing) + (SEE_ATTACHED if files else "")),
    ]
    if po:
        partly = any(r.partly for a in po for r in a.rows)
        request = f"{PO_REQUEST}{PO_PARTLY} {PO_MORE}" if partly else PO_REQUEST
        blocks += [_heading(f"Missing PO ({len(po)})"), Para(request, "0 0 6pt 0")]
        blocks.append(_invoice_table(po, "PO"))
    if pa:
        blocks += [_heading(f"Pending Approval ({len(pa)})"), Para(PA_REQUEST, "0 0 6pt 0")]
        blocks.append(_invoice_table(pa, "PA"))
    if gr:
        blocks += [_heading(f"Missing GR ({len(gr)})"), Para(GR_REQUEST, "0 0 6pt 0")]
        by = deadline(settings.gr_deadline_day, today)
        if by:
            line = GR_DEADLINE.format(deadline=by)
            blocks.append(Para(line, "0 0 6pt 0", "font-weight:bold;"))
        blocks.append(_invoice_table(gr, "GR"))
        blocks += _shared_blocks(parts)
    blocks += [_contact(settings), Para(CLOSING, "10pt 0 0 0"), *_signature(settings)]

    return Message(
        name=name,
        to=_clean(person.person.email),
        cc=_copies(person, settings, cc_manager),
        sender=_clean(settings.sender),
        subject=SUBJECT.format(missing=missing, summary=summary),
        html='<html><head><meta charset="utf-8"></head><body>'
        f'<div style="{BODY}">{"".join(b.html() for b in blocks)}</div></body></html>',
        text="\n\n".join(b.text() for b in blocks) + "\n",
        attachments=files,
        row_ids=[r.id for r in rows],
        warnings=warnings,
    )


__all__ = ["compose", "deadline", "money", "split_by_po"]
