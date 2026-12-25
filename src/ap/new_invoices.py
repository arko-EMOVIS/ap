"""New Invoices: from the emails and what their PDFs print (``ap.invoice_text``) to items with
fields, matches and duplicates. Nothing is read from a disk or written here.

A field says where its value comes from. Two values that are both possible leave it empty and are
offered. A PO or PR on the PDF that SAP knows gives the vendor, company, currency and requestor;
otherwise the vendor's name is looked for among the tracker's and SAP's vendors.
"""

from __future__ import annotations

import itertools
import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

from ap.duplicates import plain_number
from ap.engine.loading import Exports, Tracker
from ap.engine.notation import candidate_notation, parse_prpo
from ap.engine.util import (
    as_date,
    cell_text,
    fmt,
    money,
    norm_words,
    person,
    same_owner,
    tolerance,
    unique,
)
from ap.export import ILLEGAL_NAME
from ap.io.invoice_pdfs import LONGEST
from ap.model import Setup
from ap.new_invoice_model import (
    Box,
    Choice,
    Field,
    FromEmail,
    Hit,
    ItemMark,
    KeptEmail,
    KeptPdf,
    NewInvoice,
    NewInvoices,
    NotInvoice,
    OtherPdf,
    Printed,
    Value,
)
from ap.taxes import CENT2, Found, plain, settle

LATER = 45  # days after its email that an invoice's date can still be
TAIL = 4  # characters two numbers share at their end to be a possible duplicate
QUEBEC = "1320"  # the company with GST and QST
OWN = "emovis"  # our companies' names are on every invoice, and some of them are vendors too
FROM_PO, FROM_BEFORE = "Suggested from the {}", "Suggested from the vendor’s earlier invoices"
PICTURE = re.compile(r"\.(?:png|jpe?g|gif|bmp|tiff?|heic)$", re.I)
SHEET = re.compile(r"\.(?:xlsx?|xlsm|csv)$", re.I)
SAYS_INVOICE = re.compile(r"(?<![a-z])(?:inv(?:oice)?s?|facture|bill|credit)(?![a-z])")


# -- the file name ---------------------------------------------------------------------------------
def tracker_name(
    vendor: str, number: str, day: date, amount: float, currency: str, credit: str = "Inv."
) -> str:
    """The tracker's File Name formula. ``credit``: its word for an amount below zero."""
    known = currency if currency in ("CAD", "EUR", "GBP") else "USD"
    word = credit if amount < 0 else "Inv."
    return f"{vendor} {word} {number} {day.month}-{day.day}-{day.year} {fmt(amount, known)}"


def pdf_name(name: str, folder: Path | None = None) -> tuple[str, str]:
    """The name on the disk, and why Windows does not take it."""
    name = ILLEGAL_NAME.sub("-", name).strip() + ".pdf"
    long = len(str(folder / name)) if folder else 0
    if len(name) > 255 or long > LONGEST:
        over = max(long - LONGEST, len(name) - 255)
        many = "1 character" if over == 1 else f"{over} characters"
        return name, f"The name is {many} too long for Windows. Shorten the vendor name."
    return name, ""


# -- what the tracker and SAP know -----------------------------------------------------------------
@dataclass(frozen=True)
class Vendor:
    name: str
    id: str = ""


@dataclass(frozen=True)
class Seen:
    """A known vendor's name on a PDF. ``sure``: not one common word in the middle of a line."""

    vendor: Vendor
    box: Box
    sure: bool


@dataclass(frozen=True)
class Facts:
    """What SAP says about the PO or PR of an invoice."""

    kind: str  # "PO" or "PR"
    ref: str
    company: str
    vendor: Vendor
    currency: str
    people: tuple[str, ...]
    text: str
    left: float | None = None
    status: str = ""
    usable: bool = True


def name_words(name: str) -> tuple[str, ...]:
    return tuple(norm_words(plain(name)))


class Known:
    """The tracker's rows and SAP's lists, made ready to look things up in."""

    def __init__(
        self,
        rows: list[dict],
        po: Mapping[str, dict],
        pr: Mapping[str, dict],
        *,
        billed_as: Mapping[str, str] | None = None,
        folders: Mapping[str, Path] | None = None,
        setup: Setup | None = None,
    ) -> None:
        """``billed_as``: a name our invoices are made out to -> its company code. ``folders``:
        company code -> where its new invoices are saved, for the length of the path."""
        self.rows = [r for r in rows if cell_text(r.get("Vendor Name")).strip()]
        self.po, self.pr, self.setup = po, pr, setup or Setup()
        self.folders = dict(folders or {})
        self.billed_as = {name_words(n): str(c) for n, c in (billed_as or {}).items()}
        self.companies = {
            str(r["_cc"]): cell_text(r["Company"]).strip() for r in self.rows if r.get("_ours")
        }
        self.people = unique(p for r in self.rows if (p := _text(r, "Requestor")))
        credits = [_text(r, "File Name") for r in self.rows if money(r.get("Amount")) < 0]
        named = [n for n in credits if re.search(r" (?:Cr|Inv)\. ", n)]
        self.credit = "Cr." if named and " Cr. " in named[-1] else "Inv."
        self._vendors()

    @classmethod
    def of(cls, tracker: Tracker, exports: Exports, **kw) -> Known:
        return cls(tracker.rows, exports.po, exports.pr, **kw)

    def _vendors(self) -> None:
        """One spelling for each ID, the tracker's newest, and every name that leads to it."""
        names: dict[str, str] = {}
        said: list[tuple[str, str]] = []
        sap = [(p["vendor"], p["supplier"]) for p in (*self.po.values(), *self.pr.values())]
        for name, vid in sap:
            if vid and name:
                names[str(vid)] = name
                said.append((name, str(vid)))
        for r in self.rows:
            name, vid = _text(r, "Vendor Name"), _text(r, "Vendor ID")
            if vid:
                names[vid] = name
            said.append((name, vid))
        with_id = {name_words(n) for n, vid in said if vid}
        self.by_id = {vid: Vendor(name, vid) for vid, name in names.items()}
        self.alias: dict[tuple[str, ...], list[Vendor]] = {}
        for name, vid in said:
            words = name_words(name)
            if words and (vid or words not in with_id):
                one = self.by_id[vid] if vid else Vendor(name)
                if one not in self.alias.setdefault(words, []):
                    self.alias[words].append(one)
        self.starts: dict[str, list[tuple[str, ...]]] = defaultdict(list)
        for words in (*self.alias, *self.billed_as):
            if len("".join(words)) >= 3 and re.search(r"[a-z]", "".join(words)):
                self.starts[words[0]].append(words)
        for some in self.starts.values():
            some.sort(key=len, reverse=True)
        self.before: dict[Vendor, list[dict]] = defaultdict(list)
        for r in self.rows:
            for one in self.named(_text(r, "Vendor Name"), _text(r, "Vendor ID")):
                self.before[one].append(r)

    def named(self, name: str, vid: str = "") -> list[Vendor]:
        """The vendors with this ID, or with this name when it has none."""
        if vid:
            return [self.by_id.get(vid) or Vendor(name, vid)]
        return self.alias.get(name_words(name), [])

    def _one(self, name: str, supplier: int | None) -> Vendor:
        some = self.named(name, str(supplier or ""))
        return some[0] if len(some) == 1 else Vendor(name)

    def spelled(self, name: str) -> str:
        """A SAP name as the tracker writes it."""
        clean = person(name)
        return next((n for n in self.people if clean and same_owner(n, clean)), clean)

    def held(self, ref: str) -> str:
        """Why AP does not suggest this PO or PR: a person's note on it, or a closed project."""
        kind, row = ("PR", self.pr[ref]) if ref in self.pr else ("PO", self.po.get(ref, {}))
        for n in self.setup.notes:
            if n.about == kind and n.ref == ref:
                return f"There is a note on {kind} {ref}: {n.text}"
        if any(str(row.get("wbs") or "").startswith(w) for w in self.setup.closed_wbs if w):
            return f"{kind} {ref} is on a closed project."
        return ""

    def facts(self, ref: str) -> Facts | None:
        """Of a PR that became one PO, the PO's."""
        if q := self.pr.get(ref):
            if len(q["pos"]) == 1 and q["pos"][0] in self.po:
                return self.facts(q["pos"][0])
            return Facts("PR", ref, str(q["company"]), self._one(q["vendor"], q["supplier"]),
                         q["currency"], (self.spelled(q["created_by"]),), q["text"])  # fmt: skip
        if p := self.po.get(ref):
            people = [self.spelled(x) for x in p["receptor"].split(",") if x.strip()]
            return Facts("PO", ref, str(p["company"]), self._one(p["vendor"], p["supplier"]),
                         p["currency"], tuple(unique(people)), p["texts"], p["left"], p["status"],
                         p["usable"])  # fmt: skip
        return None

    def on(self, printed: Printed) -> tuple[list[Seen], list[tuple[str, Box]]]:
        """The known vendors a PDF names, and our companies it is made out to."""
        vendors: dict[Vendor, Seen] = {}
        ours: dict[str, Box] = {}
        for line in printed.lines:
            ends = [at for at, _, _ in line.words[1:]] + [len(line.text) + 1]
            cell: list[tuple[str, int]] = []
            for n, ((at, _, _), end) in enumerate(zip(line.words, ends, strict=True)):
                cell += [(w, n) for w in name_words(line.text[at:end])]
                if n + 1 == len(line.words) or line.text[at:end].endswith("  "):
                    for words, first, last in self._names(cell):
                        box = Box(page=line.page, top=line.top, bottom=line.bottom,
                                  left=line.words[first][1], right=line.words[last][2])  # fmt: skip
                        if words in self.billed_as:
                            ours.setdefault(self.billed_as[words], box)
                        elif OWN not in words:
                            sure = len(words) > 1 or len(cell) == 1
                            for v in self.alias[words]:
                                if v not in vendors or (sure and not vendors[v].sure):
                                    vendors[v] = Seen(v, box, sure)
                    cell = []
        return list(vendors.values()), list(ours.items())

    def _names(self, cell: list[tuple[str, int]]):
        """The longest known name at each place: "Halden Fiber" is not "Halden" too."""
        at, words = 0, [w for w, _ in cell]
        while at < len(cell):
            for name in self.starts.get(words[at], ()):
                if tuple(words[at : at + len(name)]) == name:
                    yield name, cell[at][1], cell[at + len(name) - 1][1]
                    at += len(name) - 1
                    break
            at += 1

    def from_sender(self, name: str, address: str) -> list[Vendor]:
        """The vendor a sender writes for: its name in the sender's, or as the address's domain."""
        site = address.rpartition("@")[2].lower().split(".")
        site = re.sub(r"[^a-z0-9]", "", site[-2]) if len(site) > 1 else ""
        if OWN in address.lower():
            return []  # a colleague passed it on
        found = [v for words, some in self.alias.items() if len(site) >= 5 and OWN not in words
                 and "".join(words) == site for v in some]  # fmt: skip
        cell = [(w, 0) for w in name_words(name)]
        found += [v for words, _, _ in self._names(cell) if words in self.alias and OWN not in words
                  and (len(words) > 1 or len(cell) == 1) for v in self.alias[words]]  # fmt: skip
        return unique(found)


def _text(row: dict, name: str) -> str:
    return " ".join(cell_text(row.get(name)).split())


# -- fields ----------------------------------------------------------------------------------------
def _choice(value: str | float, note: str, box: Box | None = None, vid: str = "") -> Choice:
    return Choice(value=value, note=note, box=box, vendor_id=vid)


def _of(choices: Iterable[Choice], key: Callable = lambda v: v) -> Field:
    """One possible value is the field's; of two or more none is, and all are offered."""
    some: dict = {}
    for c in choices:
        some.setdefault(key(c.value), c)
    found = list(some.values())
    if len(found) != 1:
        return Field(options=found)
    c = found[0]
    return Field(value=c.value, origin="printed" if c.box else "suggested", note=c.note, box=c.box)


def _on_page(box: Box) -> str:
    return f"Printed on page {box.page}"


def _choices(hits: Iterable[Hit]) -> list[Choice]:
    return [_choice(v, _on_page(h.box), h.box) for h in hits for v in h.values]


def _printed(hits: list[Hit], key: Callable = lambda v: v) -> Field:
    """The value beside the best label there is. One that can be read in two ways is the one that
    also stands somewhere else."""
    best = [h for h in hits if h.rank == min(x.rank for x in hits)] if hits else []
    if not best or best[0].rank == 2:
        return Field(options=_of([*_choices(best), _choice("", "")], key).options[:-1])
    common = set.intersection(*({key(v) for v in h.values} for h in best))
    found = _choices(best)
    if len(common) == 1:
        found = [c for c in found if key(c.value) in common]
    return _of(found, key)


def _suggested(values: Iterable[str], note: str) -> Field:
    return _of(_choice(v, note) for v in values if v)


def _same_number(number: Value) -> str:
    return re.sub(r"[^0-9a-z]", "", str(number).casefold())


@dataclass
class _Source:
    """One PDF that is an item, and everything that came with it."""

    id: str
    printed: Printed
    mails: list[tuple[KeptEmail, KeptPdf]]
    others: dict[str, tuple[KeptPdf, Printed]] = field(default_factory=dict)


class _Item:
    """Fills one item's fields. A value a person typed takes the place of what was found, also for
    what follows from it."""

    def __init__(self, source: _Source, known: Known, typed: Mapping[str, Value]) -> None:
        self.source, self.known, self.typed = source, known, typed
        self.printed = p = source.printed
        self.found = Found(**p.taxes)
        self.out = NewInvoice(
            id=source.id, pdf_name=source.mails[0][1].name, pages=p.pages, problem=p.problem,
            pages_without_text=p.without_text,
        )  # fmt: skip

    def put(self, name: str, value: Field) -> Field:
        if name in self.typed:
            typed = self.typed[name]
            value = value.model_copy(update={"value": None if typed == "" else typed,
                                             "origin": "typed", "note": "", "box": None})
        setattr(self.out, name, value)
        return value

    def fill(self) -> NewInvoice:
        self.emails()
        seen, ours = self.known.on(self.printed)
        facts = self.prpo()
        self.company(facts, ours)
        self.vendor(facts, seen)
        self.before = [r for v in self.vendors() for r in self.known.before.get(v, [])]
        if not facts:
            self.company_from_before()
        self.put("number", _printed(self.printed.numbers, _same_number))
        self.date()
        self.amount()
        self.currency(facts)
        self.taxes()
        self.people(facts)
        self.check_po(facts)
        self.scan()
        return self.out

    def emails(self) -> None:
        rows = [
            FromEmail(file=m.file, subject=m.subject, sender=m.sender, address=m.address,
                      received=m.at.astimezone().date() if m.at else None, pdf_name=p.name)
            for m, p in self.source.mails
        ]  # fmt: skip
        self.out.emails = rows
        self.out.others = [
            OtherPdf(id=p.id, name=p.name, pages=x.pages, note=x.problem,
                     kind="goods_receipt" if x.kind == "goods_receipt" else
                     "scan" if x.scan else "other")
            for p, x in self.source.others.values()
        ]  # fmt: skip
        days = sorted(r.received for r in rows if r.received)
        self.day = days[0] if days else None
        self.put("received", _suggested([self.day.isoformat()] if days else [],
                                        "The day of the email"))  # fmt: skip

    # -- PO, company, vendor ------------------------------------------------------------------
    def _refs(self, printed: Printed) -> tuple[list[Hit], list[Hit]]:
        """The numbers SAP knows, and the ones labelled as a PO that it does not."""
        known = [h for h in printed.refs if self.known.facts(str(h.values[0]))]
        rest = [h for h in printed.refs if h.rank == 0 and h not in known]
        return known, rest

    def _written(self, f: Facts) -> str:
        return candidate_notation(f.kind, f.ref, f.status)

    def prpo(self) -> list[Facts]:
        known, rest = self._refs(self.printed)
        facts: dict[str, Facts] = {}
        found = []
        for h in known:
            f = self.known.facts(str(h.values[0]))
            was = "" if f.ref == h.values[0] else f", as PR {h.values[0]}"
            facts.setdefault(f.ref, f)
            found.append(_choice(self._written(f), _on_page(h.box) + was, h.box))
        if not found:
            found = [_choice(h.values[0] if str(h.values[0])[0] == "4" else f"PR {h.values[0]}",
                             _on_page(h.box), h.box) for h in rest]  # fmt: skip
        value = _of(found)
        on_it = [str(h.values[0]) for h in known]
        refs = unique([*on_it, *(self.known.facts(n).ref for n in on_it)])
        held = [why for r in refs if (why := self.known.held(r))]
        if held:  # printed or not, one that AP does not suggest is for the person to select
            value = Field(options=list({c.value: c for c in found}.values()),
                          warnings=held)  # fmt: skip
        if len(value.options) > 1:
            both = ", ".join(str(c.value) for c in value.options)
            value.options.append(_choice(both, "All of them"))
        if not found and not (self.printed.scan or self.printed.problem):
            value = Field(value="No", origin="suggested", note="No PO or PR is printed")
            for h in self.printed.other_pos[:1]:
                value.warnings.append(f"The PDF shows PO {h.values[0]}, which is not a SAP number.")
        if not found:
            for _, other in self.source.others.values():
                if other.kind == "goods_receipt":
                    value.options += [
                        _choice(self._written(self.known.facts(str(h.values[0]))),
                                "Suggested from the goods receipt form")
                        for h in self._refs(other)[0]
                        if not self.known.held(str(h.values[0]))
                        and not self.known.held(self.known.facts(str(h.values[0])).ref)
                    ]  # fmt: skip
            value.options = _of([*value.options, _choice("", "")]).options[:-1]
        if "prpo" in self.typed:
            cell = parse_prpo(self.typed["prpo"])
            facts = {r: f for r in (*cell.pos, *cell.prs) if (f := self.known.facts(r))}
        self.put("prpo", value)
        return list(facts.values())

    def company(self, facts: list[Facts], ours: list[tuple[str, Box]]) -> None:
        def text(code: str) -> str:
            return self.known.companies.get(code, code)

        found = [_choice(text(code), _on_page(box), box) for code, box in ours]
        found += [_choice(text(f.company), FROM_PO.format(f.kind)) for f in facts]
        self.put("company", _of(found))

    def code(self) -> str:
        return str(self.out.company.value or "")[:4]

    def vendor(self, facts: list[Facts], seen: list[Seen]) -> None:
        def choice(v: Vendor, note: str, box: Box | None = None) -> Choice:
            return _choice(v.name, note, box, v.id)

        boxes = {s.vendor: s.box for s in seen}
        by_po = {f.vendor: f for f in facts if f.vendor.name}
        sure = [s for s in seen if s.sure and s.vendor not in by_po]
        mail, pdf = self.source.mails[0]
        if any(v in boxes for v in by_po):
            sure = []  # it is printed too, whoever else the text names
        found = [
            choice(v, _on_page(boxes[v]) if v in boxes else FROM_PO.format(f.kind), boxes.get(v))
            for v, f in by_po.items()
        ] + [choice(s.vendor, _on_page(s.box), s.box) for s in sure]
        extra: list[Choice] = []
        if not found:
            sender = self.known.from_sender(pdf.sender or mail.sender, pdf.address or mail.address)
            found = [choice(v, "Suggested from the sender") for v in sender]
            extra = [choice(s.vendor, _on_page(s.box), s.box) for s in seen]
            names = [h for h in self.printed.payees if OWN not in plain(str(h.values[0]))]
            guess = [_choice(h.values[0], f"Suggested from page {h.box.page}") for h in names[:1]]
            if found or extra:
                extra += guess
            else:
                found = guess
        value = _of(found, name_words)
        if len(value.options) == 0 and extra:
            value.options = _of([*extra, _choice("", "")], name_words).options[:-1]
        one = self.put("vendor", value)
        ids = [c.vendor_id for c in found if c.vendor_id and one.value]
        note = next((c.note for c in found), "")
        if one.origin == "typed":
            ids = [v.id for v in self.known.named(str(one.value or "")) if v.id]
            note = "Suggested from the tracker and SAP"
        if len(set(ids)) > 1 and self.code():  # one name with an ID in each company
            here = [i for i in ids if any(
                str(r.get("_cc")) == self.code()
                for r in self.known.before.get(self.known.by_id[i], [])
            )]  # fmt: skip
            ids = here or ids
        self.put("vendor_id", _suggested(ids, note))
        if one.value and not self.known.named(str(one.value)):
            one.warnings.append("This vendor is not in the tracker or in SAP’s lists.")

    def vendors(self) -> list[Vendor]:
        """Who the vendor is, or can be."""
        name, vid = self.out.vendor, str(self.out.vendor_id.value or "")
        if name.value or vid:
            return self.known.named(str(name.value or ""), vid)
        return [v for c in name.options for v in self.known.named(str(c.value), c.vendor_id)]

    def company_from_before(self) -> None:
        if self.out.company.value or self.out.company.options:
            return
        found = [self.known.companies[str(r["_cc"])] for r in self.before if r.get("_ours")]
        self.put("company", _suggested(found, FROM_BEFORE))

    # -- date, amount, currency, taxes ----------------------------------------------------------
    def date(self) -> None:
        last = (self.day + timedelta(days=LATER)).isoformat() if self.day else "9999"
        hits = []
        for h in self.printed.dates:
            fits = [v for v in h.values if str(v) <= last]
            hits.append(h.model_copy(update={"values": fits or h.values}))
        value = self.put("invoice_date", _printed(hits))
        if value.value and str(value.value) > last:
            value.warnings.append("This date is long after the email.")

    def amount(self) -> None:
        p = self.printed
        self.credit = p.credit and not p.invoice
        hits = p.totals
        if self.credit:
            hits = [h.model_copy(update={"values": [-abs(float(v)) for v in h.values]})
                    for h in hits]  # fmt: skip
        value = _printed(hits)
        amounts = sorted({float(c.value) for c in value.options}, key=abs)
        if len(amounts) == 2 and hits and min(h.rank for h in hits) < 2 and self._is_tax(*amounts):
            best = [c for c in value.options if c.value == amounts[1]]
            value = _of(best)
        elif p.credit and p.invoice and value.value and float(value.value) > 0:
            value = Field(options=[
                _choice(sign * float(value.value), value.note, value.box) for sign in (1, -1)
            ])  # fmt: skip
        value = self.put("amount", value)
        self.credit = self.credit or bool(value.value and float(value.value) < 0)

    def _is_tax(self, less: float, more: float) -> bool:
        """The two totals differ by the taxes printed: the larger one is the invoice's."""
        taxes = {abs(v) for kind in ("gst", "qst", "hst", "other", "tax")
                 for place in self.found.amounts.get(kind, []) for v in place if v}  # fmt: skip
        gap = abs(more) - abs(less)
        sums = (sum(x) for n in (1, 2, 3) for x in itertools.combinations(sorted(taxes)[:8], n))
        return less * more > 0 and any(abs(s - gap) <= CENT2 for s in sums)

    def currency(self, facts: list[Facts]) -> None:
        value = _printed(self.printed.currencies)
        by_po = unique(f.currency for f in facts if f.currency)
        if value.value:
            if by_po and value.value not in by_po:
                value.warnings.append(f"The {facts[0].kind} is in {', '.join(by_po)}.")
            self.put("currency", value)
            return
        ours = [r for r in self.known.rows if str(r.get("_cc")) == self.code()]
        loose = value.options
        for values, note in (
            (by_po, FROM_PO.format(facts[0].kind) if facts else ""),
            ([_text(r, "Currency") for r in self.before], FROM_BEFORE),
            ([_text(r, "Currency") for r in ours], "Suggested from the company"),
        ):  # fmt: skip
            common = [v for v, _ in Counter(v for v in values if v).most_common()]
            if common and not loose:
                value = _suggested(common, note)
                break
        self.put("currency", value)

    def taxes(self) -> None:
        total = self.out.amount.value
        amount = float(total) if isinstance(total, float | int) else None
        r = settle(self.found, amount)
        sign = -1 if self.credit else 1

        def choice(kind: str, v: float) -> Choice:
            box = self.printed.spots.get(f"{kind}|{v:.2f}")
            return _choice(sign * v, _on_page(box) if box else "Printed on the PDF", box)

        ours = self.code() in ("", QUEBEC)
        for kind, v in (("gst", r.gst), ("qst", r.qst)):
            value = Field()
            if v and r.state == "certain" and ours and not r.joint:
                value = _of([choice(kind, v)])
            elif v:
                value = Field(options=[choice(kind, v)])
            elif kind in r.unread and ours:
                value.warnings.append(f"The PDF names {kind.upper()}, but no amount was read.")
            if kind == "gst" and r.hst:
                value.warnings.append(f"The PDF shows HST of {r.hst:,.2f}.")
            self.put(kind, value)
        value = Field()
        if not r.taxed:
            kind = "other" if self.found.amounts.get("other") else "tax"
            values = {p[-1] for p in self.found.amounts.get(kind, []) if p[-1]}
            nets = {v for p in self.found.amounts.get("net", []) for v in p}
            proved = amount is not None and len(values) == 1 and any(
                abs(net + next(iter(values)) - abs(amount)) <= CENT2 for net in nets
            )  # fmt: skip
            some = [choice(kind, v) for v in sorted(values)]
            value = _of(some) if proved else Field(options=some)
        self.put("tax", value)

    # -- the rest -------------------------------------------------------------------------------
    def people(self, facts: list[Facts]) -> None:
        hits = [h.model_copy(update={"values": [name]}) for h in self.printed.requestors
                for name in self.known.people if same_owner(name, h.values[0])]  # fmt: skip
        value = _printed(hits)
        if not value.value:
            kind = facts[0].kind if facts else ""
            by_po = [p for f in facts for p in f.people]
            before = [_text(r, "Requestor") for r in self.before]
            more = value.options
            value = _suggested(by_po, FROM_PO.format(kind)) if any(by_po) else _suggested(
                before, FROM_BEFORE)  # fmt: skip
            if not value.value:
                value.options = _of([*more, *value.options, _choice("", "")]).options[:-1]
        self.put("requestor", value)
        value = _printed(self.printed.descriptions)
        if not value.value and not value.options:
            texts = [f.text for f in facts]
            value = _suggested(texts, FROM_PO.format(facts[0].kind)) if any(texts) else _suggested(
                [_text(r, "Description") for r in self.before[-3:]], FROM_BEFORE)  # fmt: skip
        self.put("description", value)

    def check_po(self, facts: list[Facts]) -> None:
        out, amount = self.out.prpo, self.out.amount.value
        net = sum(v.value or 0 for v in (self.out.gst, self.out.qst)
                  if not isinstance(v.value, str))  # fmt: skip
        net = round(amount - net, 2) if isinstance(amount, float | int) else None
        cell = parse_prpo(out.value)
        for ref in (*cell.pos, *cell.prs):
            as_po = self.known.pr.get(ref, {}).get("pos", ())
            if not any(f.ref == ref or f.ref in as_po for f in facts):
                kind = "PO" if ref in cell.pos else "PR"
                out.warnings.append(f"{kind} {ref} is not in SAP’s list.")
        currency = str(self.out.currency.value or "")
        vendor, vid = self.out.vendor.value, self.out.vendor_id.value
        for f in facts:
            it = f"{f.kind} {f.ref}"
            if f.vendor.id and vid and f.vendor.id != vid or (
                f.vendor.name and vendor and not vid
                and name_words(f.vendor.name) != name_words(str(vendor))
            ):  # fmt: skip
                out.warnings.append(f"{it} is for another vendor, {f.vendor.name}.")
            if self.code() and f.company != self.code():
                out.warnings.append(f"{it} is for company {f.company}.")
            if not f.usable:
                out.warnings.append(f"{it} is not approved: SAP says {f.status}.")
        left = [f.left for f in facts if f.left is not None]
        same = {f.currency for f in facts} == {currency or None} or not currency
        if net and net > 0 and len(left) == len(facts) and left and same:
            if sum(left) < net - tolerance(net):
                it = f"PO {facts[0].ref} has" if len(left) == 1 else "These POs have"
                out.warnings.append(
                    f"{it} {fmt(sum(left), facts[0].currency)} left, less than this invoice."
                )
        if out.value == "No" and vid and net and net > 0:
            fits = [
                ref for ref, p in self.known.po.items()
                if str(p["supplier"]) == vid and str(p["company"]) == self.code() and p["usable"]
                and p["currency"] == currency and p["left"] >= net - tolerance(net)
                and not self.known.held(ref)
            ]  # fmt: skip
            if len(fits) == 1 and fits[0] not in [c.value for c in out.options]:
                out.options.append(_choice(fits[0], "The only PO of this vendor that fits"))

    def scan(self) -> None:
        if self.printed.scan:
            pages = self.printed.without_text
            what = "The PDF" if len(pages) >= self.printed.pages else (
                f"Page {', '.join(map(str, pages))}")  # fmt: skip
            self.out.marks.append(ItemMark(kind="Scan", detail=f"{what} has no text to read."))


# -- marks -----------------------------------------------------------------------------------------
def _alike(a: str, b: str) -> bool:
    """One number that ends with the other: "INV-1001" and "1001"."""
    short, long = sorted((_same_number(a).lstrip("0"), _same_number(b).lstrip("0")), key=len)
    return len(short) >= TAIL and short != long and long.endswith(short)


def _numbers(item: NewInvoice) -> list[str]:
    n = item.number
    return [str(n.value)] if n.value else [str(c.value) for c in n.options]


def _who(item: NewInvoice) -> set[str]:
    """The vendor as an ID, or as words of its name."""
    some = [(item.vendor.value, item.vendor_id.value)] if item.vendor.value else [
        (c.value, c.vendor_id) for c in item.vendor.options
    ]  # fmt: skip
    return {str(vid or "") or " ".join(name_words(str(name or ""))) for name, vid in some} - {""}


def _other_sign(a: Value, b: float) -> bool:
    """An invoice and its credit memo share a number on purpose."""
    return isinstance(a, float | int) and a * b < 0


def mark(items: list[NewInvoice], known: Known) -> None:
    """No PO, Credit Memo, In Tracker and Duplicate, from the fields as they are now."""
    rows: dict[str, list[tuple[dict, set[str]]]] = defaultdict(list)
    for r in known.rows:
        name, vid = _text(r, "Vendor Name"), _text(r, "Vendor ID")
        ids = {vid} if vid else {v.id for v in known.named(name) if v.id}
        who = ids or {" ".join(name_words(name))}
        for one in who:
            rows[one].append((r, who))
    by_number: dict[str, list[dict]] = defaultdict(list)
    for r in known.rows:
        by_number[plain_number(_text(r, "Invoice #"))].append(r)
    for item in items:
        if item.prpo.value == "No":
            item.marks.append(ItemMark(kind="No PO", detail=item.prpo.note))
        amount = item.amount.value
        if isinstance(amount, float | int) and amount < 0:
            item.marks.append(ItemMark(kind="Credit Memo"))
        numbers, who = _numbers(item), _who(item)
        mine = {id(r): r for one in who for r, _ in rows[one]
                if not _other_sign(amount, money(r.get("Amount")))}  # fmt: skip
        plains = {plain_number(n) for n in numbers} - {""}
        same = [r for r in mine.values() if plain_number(_text(r, "Invoice #")) in plains]
        if same:
            item.marks.append(ItemMark(
                kind="In Tracker", detail=_in_tracker(same, amount), rows=[r["_row"] for r in same],
                same_amount=any(_is_amount(r, amount) for r in same),
            ))  # fmt: skip
        near = [r for r in mine.values() if r not in same
                and any(_alike(n, _text(r, "Invoice #")) for n in numbers)]  # fmt: skip
        if near:
            said = ", ".join(f"{_text(r, 'Invoice #')} in row {r['_row']}" for r in near[:3])
            item.marks.append(ItemMark(kind="Duplicate", rows=[r["_row"] for r in near],
                detail=f"It may be in the tracker under a similar number: {said}."))  # fmt: skip
        if who:
            others = [r for n in plains for r in by_number[n] if id(r) not in mine
                      and not _other_sign(amount, money(r.get("Amount")))]  # fmt: skip
            for r in others[:1]:
                item.number.warnings.append(
                    f"{_text(r, 'Vendor Name')} has the same number in row {r['_row']}."
                )
    _among(items)


def _is_amount(row: dict, amount: Value) -> bool:
    return isinstance(amount, float | int) and abs(money(row.get("Amount")) - amount) < 0.005


def _in_tracker(rows: list[dict], amount: Value) -> str:
    r = rows[0]
    there = money(r.get("Amount"))
    where = f"Row {r['_row']} of the tracker has this invoice"
    if len(rows) > 1:
        where = f"Rows {', '.join(str(x['_row']) for x in rows)} of the tracker have this invoice"
    if not isinstance(amount, float | int):
        return f"{where}."
    if any(_is_amount(x, amount) for x in rows):
        return f"{where}, with the same amount."
    return f"{where}, with another amount: {fmt(there, _text(r, 'Currency') or 'USD')}."


def _among(items: list[NewInvoice]) -> None:
    """The same vendor and number on two PDFs."""
    found: dict[str, list[tuple[NewInvoice, bool]]] = defaultdict(list)
    groups: dict[str, list[NewInvoice]] = defaultdict(list)
    for item in items:
        for one in _who(item):
            groups[one].append(item)
    for some in groups.values():
        for a, b in itertools.combinations(some, 2):
            y = b.amount.value
            if isinstance(y, float | int) and _other_sign(a.amount.value, y):
                continue
            pairs = list(itertools.product(_numbers(a), _numbers(b)))
            same = any(plain_number(x) and plain_number(x) == plain_number(z) for x, z in pairs)
            if same or any(_alike(x, z) for x, z in pairs):
                for one, two in ((a, b), (b, a)):
                    if all(x is not two for x, _ in found[one.id]):
                        found[one.id].append((two, same))
    for item in items:
        if others := found.get(item.id):
            what = "the same number" if others[0][1] else "a similar number"
            names = ", ".join(o.pdf_name for o, _ in others[:3])
            item.marks.append(ItemMark(kind="Duplicate", items=[o.id for o, _ in others],
                detail=f"Another PDF has {what}: {names}."))  # fmt: skip


def name_file(item: NewInvoice, known: Known) -> None:
    vendor, number, day, amount = (
        item.vendor.value, item.number.value, as_date(item.invoice_date.value), item.amount.value
    )  # fmt: skip
    item.file_name = item.file_name_problem = ""
    missing = [name for name, v in (("vendor", vendor), ("invoice number", number),
                                    ("invoice date", day), ("currency", item.currency.value))
               if not v]  # fmt: skip
    if not isinstance(amount, float | int):
        missing.append("amount")
    if missing:
        item.file_name_problem = f"Enter the {', '.join(missing)} first."
        return
    name = tracker_name(str(vendor), str(number), day, amount, str(item.currency.value or ""),
                        known.credit)  # fmt: skip
    folder = known.folders.get(str(item.company.value or "")[:4])
    item.file_name, item.file_name_problem = pdf_name(name, folder)


# -- emails to items -------------------------------------------------------------------------------
def why_not(mail: KeptEmail) -> str:
    """Why an email without a PDF is not an invoice."""
    if mail.protected:
        return "The email is signed or encrypted, so AP cannot see its attachments."
    if any(SHEET.search(n) for n in mail.others):
        what = "It has a spreadsheet and no PDF."
    elif mail.others and all(PICTURE.search(n) for n in mail.others):
        what = "It has a picture and no PDF."
    elif mail.others:
        what = f"It has no PDF, only {mail.others[0]}."
    elif mail.link:
        return "It has a link and no PDF. AP does not open links."
    else:
        return "It has no attachment."
    return what + (" It also has a link." if mail.link else "")


def _likely(mail: KeptEmail, printed: Mapping[str, Printed]) -> list[KeptPdf]:
    """The PDFs of an email that are items. No email with a PDF ends up without one."""

    def kind(p: KeptPdf) -> str:
        return printed[p.id].kind

    def by_name(p: KeptPdf) -> bool:  # nothing to read, but it is called an invoice
        x = printed[p.id]
        return (x.scan or bool(x.problem)) and bool(SAYS_INVOICE.search(plain(p.name)))

    pdfs = [p for p in mail.pdfs if p.id in printed]
    for test in (
        lambda p: kind(p) == "invoice" or by_name(p),
        lambda p: kind(p) == "unknown",
        lambda p: kind(p) == "other",
    ):
        if some := [p for p in pdfs if test(p)]:
            return some
    return pdfs


def build(
    mails: Iterable[KeptEmail],
    printed: Mapping[str, Printed],
    known: Known,
    typed: Mapping[str, Mapping[str, Value]] | None = None,
) -> NewInvoices:
    """``printed``: by the id of the PDF. ``typed``: what a person entered, by item and field."""
    out = NewInvoices()
    mails = sorted(mails, key=lambda m: (m.at.timestamp() if m.at else 0.0, m.file), reverse=True)
    sources: dict[str, _Source] = {}
    for mail in mails:
        out.warnings += [f"{mail.file}: {p}" for p in unique(mail.problems)]
        if not mail.pdfs:
            out.not_invoices.append(
                NotInvoice(file=mail.file, subject=mail.subject, sender=mail.sender or mail.address,
                           received=mail.at.astimezone().date() if mail.at else None,
                           reason=why_not(mail))
            )  # fmt: skip
        for pdf in _likely(mail, printed):
            one = sources.setdefault(pdf.id, _Source(pdf.id, printed[pdf.id], []))
            if all(m is not mail for m, _ in one.mails):
                one.mails.append((mail, pdf))
    for source in sources.values():
        for mail, _ in source.mails:
            for pdf in mail.pdfs:
                if pdf.id in printed and pdf.id not in sources:
                    source.others[pdf.id] = pdf, printed[pdf.id]
        out.items.append(_Item(source, known, (typed or {}).get(source.id, {})).fill())
    mark(out.items, known)
    for item in out.items:
        name_file(item, known)
    return out
