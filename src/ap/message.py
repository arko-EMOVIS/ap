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

from ap.engine.notation import parse_prpo
from ap.engine.util import is_po, is_pr
from ap.errors import APError
from ap.model import (
    Attachment,
    Invoice,
    Message,
    ReminderPerson,
    ReminderRow,
    ReminderSettings,
    Share,
    ShareLine,
    Snapshot,
)
from ap.reminders import clean_email

CENT = 0.005
PLACEHOLDER = re.compile(r"\{(\w+)\}")

BODY = "font-family:Aptos,'Aptos Body',Calibri,sans-serif;font-size:11pt;color:#1F1F1F;"
TABLE = "font-family:'Aptos Narrow',Aptos,Calibri,sans-serif;font-size:11pt;"
INK, RED, LINK = "#1F1F1F", "#C00000", "#0563C1"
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


def fill(template: str, words: dict[str, str], marked: dict[str, str] | None = None):
    """The template with its placeholders filled in, as (plain text, HTML). One that AP does not
    know stays as typed. ``marked``: values that are HTML already, such as links."""
    template = "\n".join(_clean(x) for x in str(template).split("\n")).strip()
    safe = {k: escape(v) for k, v in words.items()} | (marked or {})
    text = PLACEHOLDER.sub(lambda m: words.get(m[1], m[0]), template)
    inner = PLACEHOLDER.sub(lambda m: safe.get(m[1], m[0]), escape(template))
    return text, inner.replace("\n", "<br>")


def _numbers(prpo: str) -> list[str]:
    """The numbers of a PR/PO cell, split as the tracker writes them."""
    return [x for x in (_clean(p) for p in re.split(r"[,;/\r\n]| - ", prpo)) if x]


def _named(number: str) -> str:
    return f"{'PR' if is_pr(number) else 'PO' if is_po(number) else ''} {number}".strip()


def _pending(prpo: str) -> list[str]:
    """The PRs and POs of a cell that wait for approval, read as the engine reads them. A PO that
    is approved already is left out."""
    cell = parse_prpo(prpo)
    pos = [po for po in cell.pos if po in cell.pa]
    odd = [x.removesuffix("-PA") for x in cell.malformed]
    found = [f"PR {x}" for x in cell.prs] + [f"PO {x}" for x in pos] + odd
    return found or [_named(x) for x in _numbers(prpo)] or [""]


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
    down: int = 1  # rows it covers; 0: covered by the cell above it, and only in the plain text

    def html(self, width: int, pad: int = 3) -> str:
        if not self.down:
            return ""
        inner = "<br>".join(escape(x) for x in self.lines) or "&nbsp;"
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
            + (f' rowspan="{self.down}"' if self.down > 1 else "")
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


def _paras(words: dict[str, str], *templates: str, margin: str = "0 0 10pt 0",
           style: str = "", marked: dict[str, str] | None = None) -> list[Para]:  # fmt: skip
    """One paragraph of these templates, or none when all of them are empty."""
    filled = [fill(t, words, marked) for t in templates]
    text = " ".join(t for t, _ in filled if t)
    if not text:
        return []
    return [Para(text, margin, style, " ".join(h for t, h in filled if t))]


def _heading(words: dict[str, str], template: str) -> list[Para]:
    return _paras(words, template, margin="16pt 0 2pt 0", style="font-size:12pt;font-weight:bold;")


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


def _days(days: int | None) -> Cell:
    if days is None:
        return Cell([], "center")
    fill, ink = next(((f, c) for n, f, c in DAYS if days >= n), DAYS_LOW)
    return Cell([str(days)], "center", fill=fill, color=ink, bold=True)


def _approval_table(asked: list[Asked]) -> Table:
    """Each PR or PO that waits for approval, once, with the invoices that depend on it. An invoice
    that depends on two is under both."""
    waiting: dict[str, dict[str, tuple[Asked, float]]] = {}
    for a in asked:
        for r in a.rows:
            # a part of a shared invoice names its own POs
            part = [_named(_clean(po)) for po in r.pos] if r.id != r.invoice_id else []
            for number in dict.fromkeys(part or _pending(a.invoice.prpo)):
                under = waiting.setdefault(number, {})
                before = under[r.invoice_id][1] if r.invoice_id in under else 0
                under[r.invoice_id] = (a, round(before + r.amount, 2))
    described = any(_clean(a.invoice.description) for a in asked)
    heads = ["PR / PO", "Company", "Vendor Name", "Invoice #", "Invoice Date", "Amount"]
    heads += ["Description"] * described + ["Days Since Received"]
    rows = []
    for number, under in waiting.items():
        block = []
        for a, amount in under.values():
            i = a.invoice
            block.append([
                Cell([number], bold=True),
                Cell([_clean(i.company)]),
                Cell([_clean(i.vendor)], wrap=True),
                Cell([_clean(i.number)], "right"),
                Cell([_day(i.invoice_date)], "right"),
                _amount(amount, a.rows[0].currency),
                *[Cell([_clean(i.description)], wrap=True)] * described,
                _days(a.days),
            ])  # fmt: skip
        for at in range(3):  # one cell for all of its invoices, when they say the same
            if len(block) > 1 and all(r[at].lines == block[0][at].lines for r in block):
                block[0][at].down = len(block)
                for r in block[1:]:
                    r[at].down = 0
        rows += block
    most = {"Vendor Name": VENDOR_MAX, "Description": DESCRIPTION_MAX, heads[-1]: DAYS_WIDTH}
    return Table(heads, rows, most)


def _vendor_table(asked: list[Asked]) -> Table:
    """The invoices of vendors that are not in SAP yet: what is on the invoice, nothing else."""
    described = any(_clean(a.invoice.description) for a in asked)
    heads = ["Vendor Name", "Invoice #", "Invoice Date", "Amount"] + ["Description"] * described
    rows = [
        [
            Cell([_clean(i.vendor)], wrap=True),
            Cell([_clean(i.number)], "right"),
            Cell([_day(i.invoice_date)], "right"),
            _amount(i.amount, i.currency),
            *[Cell([_clean(i.description)], wrap=True)] * described,
        ]
        for i in (a.invoice for a in asked)
    ]
    return Table(heads, rows, {"Vendor Name": VENDOR_MAX, "Description": DESCRIPTION_MAX})


def _invoice_table(asked: list[Asked], missing: str) -> Table:
    partly = any(r.partly for a in asked for r in a.rows)
    po_head = {"PO": "Current PO" if partly else "", "GR": "PO"}[missing]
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
        if po_head:
            named = missing == "GR" or any(r.partly for r in a.rows)
            row.append(Cell(a.pos() if named else [], "right"))
        row.append(_days(a.days))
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


def split_by_po(snapshot: Snapshot) -> dict[str, Part]:
    """Every GR to post with its POs, as the engine worked it out; the oldest invoice first."""
    invoices = {i.id: i for i in snapshot.invoices}
    known = {p.number for p in snapshot.pos}
    parts = [
        Part(
            invoices[s.invoice_id], share, s.period, s.currency,
            on=share.post_on, approval=share.in_approval, new=share.needs_new,
        )
        for s in snapshot.shared
        for share in s.shares
        if s.invoice_id in invoices
    ]  # fmt: skip
    parts.sort(key=lambda p: (p.invoice.invoice_date or date.max, p.invoice.number))
    for p in parts:
        placed = sum(p.on.values()) + sum(p.approval.values()) + p.new
        if round(p.share.to_post - placed, 2) > CENT:
            p.unknown = [po for po in p.share.pos if po not in known and po.startswith("45")]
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


def _shared_blocks(
    parts: list[Part], words: dict[str, str], more: str
) -> list[Para | Table]:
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
            blocks += _paras(words, more, margin="6pt 0 0 0")
    return blocks


# -- the message ---------------------------------------------------------------------------------
def _first(name: str) -> str:
    """The first name, also of "Nair, Priya"."""
    last, _, first = name.partition(",")
    return (first.split() or last.split() or [""])[0]


def _contact(words: dict[str, str], settings: ReminderSettings) -> list[Para]:
    people = [(_clean(c.name or c.email), _clean(c.email)) for c in settings.contacts[:2]]
    people = [(name, email) for name, email in people if name]
    templates, marked = [settings.contact], {}
    if people:
        templates.append(settings.contact_people)
        links = " or ".join(_link(e, n) if e else escape(n) for n, e in people)
        words = words | {"Contacts": " or ".join(name for name, _ in people)}
        marked = {"Contacts": links}
    return _paras(words, *templates, margin="16pt 0 0 0", marked=marked)


def _signature(words: dict[str, str], settings: ReminderSettings) -> list[Para]:
    filled = (fill(x, words)[0] for x in settings.signature.splitlines())
    lines = [x for x in filled if x]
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
    vendor, po, pa, gr = (_asked(rows, invoices, m) for m in ("VENDOR", "PO", "PA", "GR"))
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
    missing = " / ".join(
        ["Vendor Setup"] * bool(vendor) + ["PO"] * asks_po + ["GR"] * bool(gr)
    )
    counts = [
        (len(vendor), "missing vendor setup"), (len(po), "missing PO"),
        (len(pa), "pending approval"), (len(gr), "missing GR"),
    ]  # fmt: skip
    summary = ", ".join(f"{n} {words}" for n, words in counts if n)

    name = _clean(person.person.name)
    by = deadline(settings.gr_deadline_day, today)
    contacts = [_clean(c.name or c.email) for c in settings.contacts[:2]]
    words = {
        "FirstName": _first(name),
        "Name": name,
        "VendorCount": str(len(vendor)),
        "POCount": str(len(po)),
        "PACount": str(len(pa)),
        "GRCount": str(len(gr)),
        "InvoiceCount": str(len({r.invoice_id for r in rows})),
        "Summary": summary,
        "Missing": missing,
        "GRDeadline": by,
        "Contacts": " or ".join(x for x in contacts if x),
    }
    t = settings
    blocks: list[Para | Table] = [
        *_paras(words, t.greeting),
        *_paras(words, t.intro, t.attached if files else ""),
    ]
    if vendor:  # first: without a vendor nothing else on it can go on
        blocks += _heading(words, t.vendor_heading)
        blocks += _paras(words, t.vendor_request, margin="0 0 6pt 0")
        blocks.append(_vendor_table(vendor))
    if po:
        partly = any(r.partly for a in po for r in a.rows)
        request = (t.po_request, t.po_partly, t.po_more) if partly else (t.po_request,)
        blocks += [*_heading(words, t.po_heading), *_paras(words, *request, margin="0 0 6pt 0")]
        blocks.append(_invoice_table(po, "PO"))
    if pa:
        blocks += _heading(words, t.pa_heading)
        blocks += _paras(words, t.pa_request, margin="0 0 6pt 0")
        blocks.append(_approval_table(pa))
    if gr:
        blocks += _heading(words, t.gr_heading)
        blocks += _paras(words, t.gr_request, margin="0 0 6pt 0")
        if by:
            bold = "font-weight:bold;"
            blocks += _paras(words, t.gr_deadline, margin="0 0 6pt 0", style=bold)
        blocks.append(_invoice_table(gr, "GR"))
        blocks += _shared_blocks(parts, words, t.po_more)
    blocks += _contact(words, t)
    blocks += _paras(words, t.closing, margin="10pt 0 0 0")
    blocks += _signature(words, t)
    subject = fill(t.subject or ReminderSettings().subject, words)[0]

    return Message(
        name=name,
        to=_clean(person.person.email),
        cc=_copies(person, settings, cc_manager),
        sender=_clean(settings.sender),
        subject=_clean(subject),
        html='<html><head><meta charset="utf-8"></head><body>'
        f'<div style="{BODY}">{"".join(b.html() for b in blocks)}</div></body></html>',
        text="\n\n".join(b.text() for b in blocks) + "\n",
        attachments=files,
        row_ids=[r.id for r in rows],
        warnings=warnings,
    )


__all__ = ["compose", "deadline", "fill", "money", "split_by_po"]
