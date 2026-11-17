"""Score a backtest run against the answer key (plan §4.1 #18, §6.5, §6.6). Pure: no I/O.

The answer key is the team's own tracker rows for the days the emails were sent. Each document
the program produced is paired one-to-one with a key row, and every field is judged: right,
flagged (wrong or missing, but the program held the invoice or flagged that field, so a person
was told), wrong, missing, or not scored (the key has no value to compare with).

The risk this module guards against is a scorecard that says "pass" wrongly. Everything that
was not measured is "not measured", never "pass"; a criterion with no scored item is "not
measured"; a flagged value never counts as right where the bar is a share of right values.
Percentages are Decimal and are shown rounded down, so 97.96% never reads as 98.0%.
"""

from __future__ import annotations

import re
import tomllib
from collections import Counter, defaultdict
from collections.abc import Callable, Hashable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict

from apagent.answers import ReadAnswer
from apagent.check import CheckedInvoice, _amount_digits, _consecutive, _digits, _runs
from apagent.invoice_number import compare, normalise
from apagent.io.tracker import TrackerRow
from apagent.review_sheet import Cell, Column, ReviewBook, Sheet
from apagent.rules import RULES_DIR
from apagent.vendors import _supplier_key

Field = Literal[
    "company", "vendor_id", "vendor_name", "invoice_number", "invoice_date", "currency",
    "amount", "sign", "tax", "gst", "qst", "pr_po", "gr", "file_name",
]
Verdict = Literal["right", "flagged", "wrong", "missing", "not_scored"]
Cause = Literal["program wrong", "Claude wrong", "answer key wrong", "rule unclear"]
FIELDS: tuple[str, ...] = get_args(Field)
# A pair that saw its own team row while being read is still scored on these (not read from
# the PDF): the company, the PR/PO and the GR.
UNAIDED_FIELDS = frozenset({"company", "pr_po", "gr"})
READ_FIELDS = frozenset(
    {"invoice_number", "invoice_date", "currency", "amount", "sign", "tax", "gst", "qst"})
TEXT_FIELDS = frozenset({"invoice_number", "amount", "tax", "gst", "qst"})
BLANK_IS_ZERO = frozenset({"tax", "gst", "qst"})
LABELS: dict[str, str] = {
    "company": "Company", "vendor_id": "Vendor ID", "vendor_name": "Vendor name",
    "invoice_number": "Invoice number", "invoice_date": "Invoice date", "currency": "Currency",
    "amount": "Amount", "sign": "Sign", "tax": "Tax", "gst": "GST", "qst": "QST",
    "pr_po": "PR/PO", "gr": "GR", "file_name": "File name",
}

CENT = Decimal("0.01")
TENTH = Decimal("0.1")
PASS, FAIL, NOT_MEASURED = "pass", "fail", "not measured"
OUTSIDE = "not measured by this scorecard"
ARKO = "Arko decides"
WHOLE_INVOICE = "whole_invoice"
_PO_NUMBER = re.compile(r"(?<![0-9])[0-9]{10}(?![0-9])")


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# --- the rules (rules/scorecard.toml) -----------------------------------------------------------


class ScorecardRules(_M):
    strict_fields: tuple[Field, ...]
    high_fields: tuple[Field, ...]
    high_percent: Decimal
    accounted_outcomes: tuple[str, ...]
    min_number_chars: int
    flag_codes: dict[str, tuple[str, ...]]


def parse_rules(data: Mapping) -> ScorecardRules:
    """The rules from the parsed toml; a field name that does not exist is refused."""
    criteria, hints = data["criteria"], data["hints"]
    codes = {k: tuple(v) for k, v in data.get("flag_codes", {}).items()}
    unknown = sorted(set(codes) - set(FIELDS) - {WHOLE_INVOICE})
    if unknown:
        raise ValueError(f"flag_codes names no such field: {unknown}")
    strict, high = list(criteria["strict_fields"]), list(criteria["high_fields"])
    percent = Decimal(str(criteria["high_percent"]))
    if not Decimal(0) <= percent <= Decimal(100):
        raise ValueError(f"high_percent must be between 0 and 100, not {percent}")
    listed = strict + high
    if sorted(listed) != sorted(FIELDS):
        bad = set(listed) ^ set(FIELDS) | {f for f in listed if listed.count(f) > 1}
        raise ValueError("every field must be in exactly one of strict_fields and "
                         f"high_fields; problem with: {sorted(bad)}")
    return ScorecardRules(
        strict_fields=tuple(criteria["strict_fields"]),
        high_fields=tuple(criteria["high_fields"]),
        high_percent=Decimal(str(criteria["high_percent"])),
        accounted_outcomes=tuple(criteria["accounted_outcomes"]),
        min_number_chars=int(hints["min_number_chars"]),
        flag_codes=codes,
    )


def load_scorecard_rules(path: Path | None = None) -> ScorecardRules:
    with (path or RULES_DIR / "scorecard.toml").open("rb") as fh:
        return parse_rules(tomllib.load(fh))


# --- what goes in --------------------------------------------------------------------------------


class NewRowOut(_M):
    """What the review workbook's New Rows says for one new invoice."""

    pr_po: str | None
    gr: str | None
    gr_flagged: bool  # the program wrote GR = No and told a person (For You)
    gr_checked: bool  # the GR was really computed (fresh exports), not left unchecked


class ProgramDoc(BaseModel):
    """One document as the program handled it."""

    model_config = ConfigDict(extra="forbid", frozen=True, arbitrary_types_allowed=True)

    item: CheckedInvoice
    read: ReadAnswer | None
    page_text: str | None  # all pages joined; None if unreadable
    example_numbers: tuple[str, ...]  # invoice numbers of the vendor examples it was shown
    planned_name: str | None
    new_row: NewRowOut | None


class EmailSeen(_M):
    record_id: str
    sent: date | None
    subject: str
    attachment_names: tuple[str, ...]
    outcome: str
    email_type: str | None


def email_range(emails: Sequence[EmailSeen]) -> tuple[date, date] | None:
    days = [e.sent for e in emails if e.sent is not None]
    return (min(days), max(days)) if days else None


def answer_key(rows: Sequence[TrackerRow], start: date, end: date) -> list[TrackerRow]:
    """The team's rows received from ``start`` to ``end`` inclusive."""
    return [r for r in rows if r.date_received is not None and start <= r.date_received <= end]


def backtest_rows(rows: Sequence[TrackerRow], start: date) -> list[TrackerRow]:
    """The tracker as it was before the backtest: undated rows and rows received before it."""
    return [r for r in rows if r.date_received is None or r.date_received < start]


# --- pairing -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Pair:
    row: TrackerRow
    doc: ProgramDoc
    how: str


@dataclass(frozen=True)
class AmbiguousGroup:
    number: str
    rows: tuple[TrackerRow, ...]
    docs: tuple[ProgramDoc, ...]


@dataclass(frozen=True)
class Pairing:
    pairs: tuple[Pair, ...]
    ambiguous: tuple[AmbiguousGroup, ...]
    repeats: tuple[ProgramDoc, ...]
    unpaired_rows: tuple[TrackerRow, ...]
    unpaired_docs: tuple[ProgramDoc, ...]


def _key_of(vendor_id: str | None) -> str | None:
    return (_supplier_key(vendor_id) if vendor_id else "") or None


def _abs_amount(value: Decimal | None) -> Decimal | None:
    return None if value is None else abs(value).quantize(CENT, ROUND_HALF_UP)


def pair(key_rows: Sequence[TrackerRow], docs: Sequence[ProgramDoc]) -> Pairing:
    """Pair each key row with at most one document, and each document with at most one row.

    Tiers, each on what is still unpaired, and a pair is made only when the candidate relation
    is unique on both sides: (1) the same normalised invoice number (several rows or documents
    with it are narrowed by supplier, then amount, then invoice date; what stays many-to-many is
    an ambiguous group, reported and not scored); (2) a probable number and the same absolute
    amount; (3) no number agreement but the same supplier (the same company when a supplier is
    missing), the same absolute amount and the same invoice date. A document the checks call a
    repeat never pairs. A wrong company or vendor does not stop tier 1: it shows as a wrong
    field instead.
    """
    rows = list(key_rows)
    live = [i for i, d in enumerate(docs) if d.item.status != "repeat"]
    repeats = tuple(d for d in docs if d.item.status == "repeat")
    free_rows, free_docs = set(range(len(rows))), set(live)
    made: list[tuple[int, int, str]] = []
    ambiguous: list[AmbiguousGroup] = []

    def take(r: int, d: int, how: str) -> None:
        made.append((r, d, how))
        free_rows.discard(r)
        free_docs.discard(d)

    def vendor(r: int, d: int | None = None) -> str | None:
        return _key_of(rows[r].vendor_id) if d is None else _key_of(docs[d].item.supplier_id)

    steps: list[tuple[str, Callable[[int | None, int | None], Hashable]]] = [
        ("vendor", lambda r, d: _key_of(rows[r].vendor_id) if d is None
         else _key_of(docs[d].item.supplier_id)),
        ("amount", lambda r, d: _abs_amount(rows[r].amount) if d is None
         else _abs_amount(docs[d].item.amount)),
        ("date", lambda r, d: rows[r].invoice_date if d is None else docs[d].item.invoice_date),
    ]

    def resolve(number: str, rids: list[int], dids: list[int], depth: int, how: str) -> None:
        if len(rids) == 1 and len(dids) == 1:
            take(rids[0], dids[0], how)
            return
        if depth == len(steps):
            report_ambiguous(number, rids, dids)
            return
        name, key = steps[depth]
        by_r: dict[Hashable, list[int]] = defaultdict(list)
        by_d: dict[Hashable, list[int]] = defaultdict(list)
        for r in rids:
            k = key(r, None)
            if k is not None:
                by_r[k].append(r)
        for d in dids:
            k = key(None, d)
            if k is not None:
                by_d[k].append(d)
        for k in [k for k in by_r if k in by_d]:
            resolve(number, by_r[k], by_d[k], depth + 1, f"{how}+{name}")

    # tier 1: the same normalised number
    num_rows: dict[str, list[int]] = defaultdict(list)
    num_docs: dict[str, list[int]] = defaultdict(list)
    for r in sorted(free_rows):
        if normalise(rows[r].invoice_number):
            num_rows[normalise(rows[r].invoice_number)].append(r)
    for d in sorted(free_docs):
        if normalise(docs[d].item.invoice_number):
            num_docs[normalise(docs[d].item.invoice_number)].append(d)
    copies: set[int] = set()  # later copies of an invoice the team had already entered

    def report_ambiguous(number: str, rids: list[int], dids: list[int]) -> None:
        ambiguous.append(AmbiguousGroup(
            number, tuple(rows[r] for r in rids), tuple(docs[d] for d in dids)))
        free_rows.difference_update(rids)
        free_docs.difference_update(dids)

    for number in sorted(set(num_rows) & set(num_docs)):
        rids, dids = num_rows[number], num_docs[number]
        # A document the checks call "known" because its tracker row is one of these rows came
        # in after the team had entered the invoice (a reminder, a re-send). When another
        # document of the group is left, that one is the invoice's first arrival: pair it, and
        # list the later copy as unpaired ("already known").
        row_numbers = {rows[r].row for r in rids}
        later = [d for d in dids
                 if docs[d].item.status == "known" and docs[d].item.tracker_row in row_numbers]
        many_docs = len(dids) > 1
        if later and len(later) < len(dids):
            copies.update(later)
            free_docs.difference_update(later)
            dids = [d for d in dids if d not in later]
        if many_docs and len(rids) == 1 and len(dids) == 1:
            # one row and one document are left of a group that had several documents: they
            # must not disagree about the supplier
            a, b = vendor(rids[0]), vendor(rids[0], dids[0])
            if a and b and a != b:
                report_ambiguous(number, rids, dids)
                continue
        resolve(number, rids, dids, 0, "number")
        # what narrowing left on both sides is ambiguous; one side only stays unpaired
        left_r = [r for r in rids if r in free_rows]
        left_d = [d for d in dids if d in free_docs]
        if left_r and left_d:
            report_ambiguous(number, left_r, left_d)

    def unique_pairs(related: Callable[[int, int], bool], how: str) -> None:
        cand_d: dict[int, list[int]] = defaultdict(list)
        cand_r: dict[int, list[int]] = defaultdict(list)
        for r in sorted(free_rows):
            for d in sorted(free_docs):
                if related(r, d):
                    cand_d[d].append(r)
                    cand_r[r].append(d)
        for d, rs in cand_d.items():
            if len(rs) == 1 and cand_r[rs[0]] == [d]:
                take(rs[0], d, how)

    # tier 2: a probable number and the same absolute amount
    def probable(r: int, d: int) -> bool:
        amount = _abs_amount(rows[r].amount)
        return (amount is not None and amount == _abs_amount(docs[d].item.amount)
                and compare(rows[r].invoice_number, docs[d].item.invoice_number) == "probable")

    unique_pairs(probable, "probable number+amount")

    # tier 3: no number agreement; supplier (or company), amount and date
    def same_supplier(r: int, d: int) -> str | None:
        a, b = vendor(r), vendor(r, d)
        if a and b:
            return "vendor" if a == b else None
        c1, c2 = rows[r].company, docs[d].item.company
        return "company" if c1 and c2 and c1 == c2 else None

    def loose(r: int, d: int) -> bool:
        amount, day = _abs_amount(rows[r].amount), rows[r].invoice_date
        return (amount is not None and day is not None
                and amount == _abs_amount(docs[d].item.amount)
                and day == docs[d].item.invoice_date and same_supplier(r, d) is not None
                and not (normalise(rows[r].invoice_number)
                         and normalise(rows[r].invoice_number)
                         == normalise(docs[d].item.invoice_number)))

    before = len(made)
    unique_pairs(loose, "vendor+amount+date")
    for i in range(before, len(made)):  # say "company" where the supplier could not be used
        r, d, how = made[i]
        if same_supplier(r, d) == "company":
            made[i] = (r, d, "company+amount+date")

    made.sort()
    return Pairing(
        pairs=tuple(Pair(rows[r], docs[d], how) for r, d, how in made),
        ambiguous=tuple(ambiguous),
        repeats=repeats,
        unpaired_rows=tuple(rows[r] for r in sorted(free_rows)),
        unpaired_docs=tuple(docs[d] for d in sorted(free_docs | copies)),
    )


# --- field values --------------------------------------------------------------------------------

Val = tuple[Hashable, str] | None  # (what is compared, what is shown); None: blank


def _txt(text: str | None) -> Val:
    text = (text or "").strip()
    return (text, text) if text else None


def _name_val(text: str | None) -> Val:
    raw = (text or "").strip()
    cmp = " ".join(raw.casefold().split()).rstrip(".,").strip()
    return (cmp, raw) if cmp else None


def _vendor_id_val(text: str | None) -> Val:
    key = _key_of(text)
    return (key, key) if key else None


def _number_val(text: str | None) -> Val:
    raw = (text or "").strip()
    return (normalise(raw), raw) if normalise(raw) else None


def _date_val(day: date | None) -> Val:
    return (day, day.isoformat()) if day else None


def _currency_val(text: str | None) -> Val:
    code = (text or "").strip().upper()
    return (code, code) if code else None


def _money_val(value: Decimal | None) -> Val:
    q = _abs_amount(value)
    return None if q is None else (q, f"{q:.2f}")


def _sign_val(value: Decimal | None) -> Val:
    if value is None:
        return None
    return (-1, "negative") if value < 0 else (1, "positive")


def _tax_val(value: Decimal | None) -> Val:
    return _money_val(value)


def _file_val(text: str | None) -> Val:
    raw = (text or "").strip()
    cmp = " ".join(raw.replace("/", "-").casefold().split())
    if cmp.endswith(".pdf"):
        cmp = cmp[:-4].strip()
    return (cmp, raw) if cmp else None


def _po_set(text: str | None) -> frozenset[str]:
    return frozenset(_PO_NUMBER.findall(text or ""))


# field -> (value from the key row, value from the program's item, value from the read answer)
def _read_amount(read: ReadAnswer) -> Val:
    return _money_val(read.total.value)


def _read_tax(name: str) -> Callable[[ReadAnswer], Val]:
    def get(read: ReadAnswer) -> Val:
        value = getattr(read, name).value
        return _money_val(value) if value is not None else (Decimal("0.00"), "0.00")
    return get


SPECS: dict[str, tuple[
    Callable[[TrackerRow], Val], Callable[[CheckedInvoice], Val],
    Callable[[ReadAnswer], Val] | None,
]] = {
    "company": (lambda r: _txt(r.company), lambda i: _txt(i.company), None),
    "vendor_id": (lambda r: _vendor_id_val(r.vendor_id), lambda i: _vendor_id_val(i.supplier_id),
                  None),
    "vendor_name": (lambda r: _name_val(r.vendor_name), lambda i: _name_val(i.vendor_name), None),
    "invoice_number": (lambda r: _number_val(r.invoice_number),
                       lambda i: _number_val(i.invoice_number),
                       lambda a: _number_val(a.invoice_number.value)),
    "invoice_date": (lambda r: _date_val(r.invoice_date), lambda i: _date_val(i.invoice_date),
                     lambda a: _date_val(a.invoice_date.value)),
    "currency": (lambda r: _currency_val(r.currency), lambda i: _currency_val(i.currency),
                 lambda a: _currency_val(
                     None if a.currency.value is None else str(a.currency.value.value))),
    "amount": (lambda r: _money_val(r.amount), lambda i: _money_val(i.amount), _read_amount),
    "sign": (lambda r: _sign_val(r.amount), lambda i: _sign_val(i.amount),
             lambda a: (-1, "negative") if a.document_type == "credit_memo" else (1, "positive")),
    "tax": (lambda r: _tax_val(r.tax) or (Decimal("0.00"), "0.00"), lambda i: _tax_val(i.tax),
            _read_tax("tax")),
    "gst": (lambda r: _tax_val(r.gst) or (Decimal("0.00"), "0.00"), lambda i: _tax_val(i.gst),
            _read_tax("gst")),
    "qst": (lambda r: _tax_val(r.qst) or (Decimal("0.00"), "0.00"), lambda i: _tax_val(i.qst),
            _read_tax("qst")),
}


def _read_shown(field: str, read: ReadAnswer | None) -> str:
    """What Claude read, in words, for the Misses sheet."""
    if read is None:
        return ""
    if field in SPECS and SPECS[field][2] is not None:
        val = SPECS[field][2](read)  # type: ignore[misc]
        return val[1] if val else ""
    if field == "vendor_name":
        return read.vendor_name.value or ""
    if field == "company":
        return read.billed_entity.value or ""
    if field == "pr_po":
        return ", ".join(po.value for po in read.po_numbers if po.value)
    return ""


def _held(item: CheckedInvoice, field: str, rules: ScorecardRules, verdict: str) -> bool:
    """A person was told about this field: the invoice is held and the value is missing (a
    held invoice with a wrong value present stays wrong), or it has a flag (severity flag or
    stop) whose code is on the field's list or on the whole-invoice list."""
    if item.status == "hold" and verdict == "missing":
        return True
    wanted = set(rules.flag_codes.get(field, ())) | set(rules.flag_codes.get(WHOLE_INVOICE, ()))
    return any(f.severity in ("flag", "stop") and f.code in wanted for f in item.flags)


@dataclass(frozen=True)
class _Outcome:
    field: str
    verdict: Verdict
    key_shown: str
    prog_shown: str
    cause: Cause | None = None
    note: str = ""
    wrong_gr_yes: bool = False


def _compare(k: Val, p: Val, blank_zero: bool) -> Verdict:
    if k is None:
        return "not_scored"
    if p is None:
        return "right" if blank_zero and k[0] == 0 else "missing"
    return "right" if k[0] == p[0] else "wrong"


def _in_text(field: str, shown: str, text: str) -> bool:
    if field == "invoice_number":
        return _consecutive(_runs(shown), _runs(text))
    return _digits(shown) in _amount_digits(text)


def _cause(field: str, k: Val, p: Val, r: Val, doc: ProgramDoc) -> Cause:
    """A first guess at who is wrong; a person edits it."""
    if field not in READ_FIELDS:
        return "program wrong"
    if r is not None and k is not None and r[0] == k[0]:
        return "program wrong"  # Claude read what the team typed; a check changed it
    if field in TEXT_FIELDS:
        text = doc.page_text
        if text is None:
            return "rule unclear"
        prog_in = p is not None and _in_text(field, p[1], text)
        key_in = k is not None and _in_text(field, k[1], text)
        if prog_in and not key_in:
            return "answer key wrong"
        if key_in and not prog_in:
            return "Claude wrong"
        return "rule unclear"
    return "Claude wrong"


def _gr_outcome(row: TrackerRow, doc: ProgramDoc, rules: ScorecardRules,
                gr_measurable: bool) -> _Outcome:
    nr = doc.new_row
    if ((row.status or "").strip().casefold() != "pending" or nr is None or not nr.gr_checked
            or not gr_measurable):
        return _Outcome("gr", "not_scored", (row.gr or "").strip(), nr.gr or "" if nr else "")
    # On a Pending row a blank GR is the ordinary "no goods receipt yet": it reads as No.
    shown_key = (row.gr or "").strip() or "No"
    prog = (nr.gr or "").strip()
    key_c, prog_c = shown_key.casefold(), prog.casefold()
    if prog_c == key_c:
        return _Outcome("gr", "right", shown_key, prog)
    if prog_c == "yes":  # never hidden by a flag
        return _Outcome("gr", "wrong", shown_key, prog, "program wrong",
                        "WRONG GR = YES: the program gave a goods receipt the team did not.",
                        wrong_gr_yes=True)
    verdict: Verdict = "missing" if not prog else "wrong"
    if (prog_c == "no" and nr.gr_flagged) or _held(doc.item, "gr", rules, verdict):
        verdict = "flagged"
    return _Outcome("gr", verdict, shown_key, prog, "program wrong")


def _pr_po_outcome(row: TrackerRow, doc: ProgramDoc, rules: ScorecardRules) -> _Outcome:
    key_text = (row.pr_po or "").strip()
    nr = doc.new_row
    if nr is None or not key_text:
        return _Outcome("pr_po", "not_scored", key_text, (nr.pr_po or "") if nr else "")
    prog_text = (nr.pr_po or "").strip()
    keys, progs = _po_set(key_text), _po_set(prog_text)
    prog_blank = prog_text.casefold() in ("", "no")
    if keys:
        verdict: Verdict = ("right" if progs == keys else "missing" if prog_blank and not progs
                            else "wrong")
    else:
        verdict = "right" if prog_blank and not progs else "wrong"
    if verdict in ("wrong", "missing") and _held(doc.item, "pr_po", rules, verdict):
        verdict = "flagged"
    return _Outcome("pr_po", verdict, key_text, prog_text,
                    None if verdict == "right" else "program wrong")


def _plain_outcome(field: str, row: TrackerRow, doc: ProgramDoc,
                   rules: ScorecardRules) -> _Outcome:
    if field == "file_name":
        k, p = _file_val(row.file_name), _file_val(doc.planned_name)
        if doc.item.status == "known":
            # The invoice was already in the tracker when its email came: the program rightly
            # names and files nothing, so there is no file name to score.
            return _Outcome(field, "not_scored", k[1] if k else "", "")
    else:
        key_fn, prog_fn, _ = SPECS[field]
        k, p = key_fn(row), prog_fn(doc.item)
    verdict = _compare(k, p, field in BLANK_IS_ZERO)
    if verdict in ("wrong", "missing") and _held(doc.item, field, rules, verdict):
        verdict = "flagged"
    cause = None
    if verdict in ("wrong", "missing", "flagged"):
        read_fn = SPECS[field][2] if field in SPECS else None
        r = read_fn(doc.read) if read_fn and doc.read is not None else None
        cause = _cause(field, k, p, r, doc)
    return _Outcome(field, verdict, k[1] if k else "", p[1] if p else "", cause)


# The fields the house file name is made of: a file name miss "follows" a miss of one of these.
NAME_PARTS = frozenset({"vendor_id", "vendor_name", "invoice_number", "invoice_date", "currency",
                        "amount", "sign"})


def _outcomes(row: TrackerRow, doc: ProgramDoc, rules: ScorecardRules,
              gr_measurable: bool) -> list[_Outcome]:
    out: list[_Outcome] = []
    for field in FIELDS:
        if field == "gr":
            o = _gr_outcome(row, doc, rules, gr_measurable)
        elif field == "pr_po":
            o = _pr_po_outcome(row, doc, rules)
        else:
            o = _plain_outcome(field, row, doc, rules)
        if field == "file_name" and o.verdict in ("wrong", "missing", "flagged"):
            earlier = [x.field for x in out if x.verdict in ("wrong", "missing", "flagged")
                       and x.field in NAME_PARTS]
            if earlier:
                o = _Outcome(o.field, o.verdict, o.key_shown, o.prog_shown, o.cause,
                             f"(follows {earlier[0]})")
        out.append(o)
    return out


# --- the scorecard -------------------------------------------------------------------------------


class Finding(_M):
    """One field verdict that is not right: a line of the Misses sheet."""

    tracker_row: int
    company: str | None
    vendor: str | None
    invoice_number: str | None
    field: str
    key_text: str
    prog_text: str
    read_text: str
    verdict: Verdict
    cause: str
    note: str
    sha12: str
    wrong_gr_yes: bool = False


class FieldStats(_M):
    field: str
    scored: int
    right: int
    flagged: int
    wrong: int
    missing: int
    not_scored: int
    pct_right: Decimal | None
    pct_right_or_flagged: Decimal | None


class Criterion(_M):
    name: str
    result: str  # pass, fail, not measured, not measured by this scorecard, Arko decides
    detail: str


class UnpairedRow(_M):
    tracker_row: int
    company: str | None
    vendor: str | None
    number: str | None
    invoice_date: date | None
    amount: Decimal | None
    hint: str
    not_in_sample: bool = False  # no email mentions its number


class UnpairedDoc(_M):
    sha12: str
    company: str | None
    vendor: str | None
    number: str | None
    invoice_date: date | None
    amount: Decimal | None
    why: str


class AmbiguousOut(_M):
    number: str
    rows: tuple[int, ...]
    docs: tuple[str, ...]  # sha12


class ExcludedPair(_M):
    tracker_row: int
    company: str | None
    vendor: str | None
    number: str | None
    sha12: str


class Scorecard(_M):
    start: date | None
    end: date | None
    emails: int
    key_rows: int
    documents: int
    repeats: int
    pairs: tuple[tuple[int, str, str], ...]  # (tracker row, sha12, how)
    pairs_by_how: dict[str, int]
    ambiguous: tuple[AmbiguousOut, ...]
    excluded: tuple[ExcludedPair, ...]
    unpaired_rows: tuple[UnpairedRow, ...]
    unpaired_docs: tuple[UnpairedDoc, ...]
    emails_unaccounted: tuple[EmailSeen, ...]
    gr_yes_unchecked: tuple[UnpairedDoc, ...] = ()
    gr_measurable: bool
    stats: tuple[FieldStats, ...]
    findings: tuple[Finding, ...]
    wrong_gr_yes: tuple[Finding, ...]
    criteria: tuple[Criterion, ...]
    ready: bool
    overall: str


def _pct(n: int, scored: int) -> Decimal | None:
    if scored == 0:
        return None
    return (Decimal(n) * 100 / Decimal(scored)).quantize(TENTH, ROUND_DOWN)


def shown_pct(value: Decimal | None) -> str:
    return "n/a" if value is None else f"{value}%"


def _stats(field: str, counts: Counter[str]) -> FieldStats:
    right, flagged = counts["right"], counts["flagged"]
    wrong, missing = counts["wrong"], counts["missing"]
    scored = right + flagged + wrong + missing
    return FieldStats(field=field, scored=scored, right=right, flagged=flagged, wrong=wrong,
                      missing=missing, not_scored=counts["not_scored"],
                      pct_right=_pct(right, scored),
                      pct_right_or_flagged=_pct(right + flagged, scored))


def _split(s: FieldStats) -> str:
    return (f"{s.scored} scored: {s.right} right, {s.flagged} flagged, {s.wrong} wrong, "
            f"{s.missing} missing")


def _criteria(stats: Mapping[str, FieldStats], wrong_yes: int, emails: Sequence[EmailSeen],
              unaccounted: Sequence[EmailSeen], rules: ScorecardRules, *, unchecked_yes: int,
              key_rows: int, paired: int, ambiguous: int, missed: int, not_in_sample: int,
              no_row_docs: int, unexplained_docs: int = 0) -> list[Criterion]:
    out: list[Criterion] = []
    for field in rules.strict_fields:
        s = stats[field]
        name = f"{LABELS[field]}: 100% right or flagged"
        if s.scored == 0:
            out.append(Criterion(name=name, result=NOT_MEASURED, detail="nothing was scored"))
        elif s.wrong + s.missing == 0:
            out.append(Criterion(name=name, result=PASS, detail=_split(s)))
        else:
            out.append(Criterion(name=name, result=FAIL, detail=_split(s)))
    bar = rules.high_percent
    for field in rules.high_fields:
        s = stats[field]
        name = f"{LABELS[field]}: at least {bar}% right (a flagged value does not count)"
        if s.scored == 0:
            out.append(Criterion(name=name, result=NOT_MEASURED, detail="nothing was scored"))
        elif Decimal(s.right) * 100 >= bar * s.scored:
            out.append(Criterion(name=name, result=PASS,
                                 detail=f"{shown_pct(s.pct_right)}; {_split(s)}"))
        else:
            out.append(Criterion(name=name, result=FAIL,
                                 detail=f"{shown_pct(s.pct_right)}; {_split(s)}"))
    gr = stats["gr"]
    name = "No wrong GR = Yes"
    if wrong_yes:
        out.append(Criterion(name=name, result=FAIL,
                             detail=f"{wrong_yes} invoice(s) got GR = Yes the team did not give"))
    elif unchecked_yes:
        out.append(Criterion(
            name=name, result=NOT_MEASURED,
            detail=f"{unchecked_yes} new document(s) with GR = Yes are unpaired, ambiguous or "
                   "a repeat, so their GR could not be checked (listed on Unpaired)"))
    elif gr.scored == 0:
        out.append(Criterion(name=name, result=NOT_MEASURED, detail="no GR was scored"))
    else:
        out.append(Criterion(name=name, result=PASS,
                             detail=f"none of the {gr.scored} scored GR values is a wrong Yes"))
    name = "Every invoice found and paired"
    counts = (f"{key_rows} team rows: {paired} paired, {ambiguous} ambiguous group(s), "
              f"{missed} unpaired that an email mentions (triage may have missed them), "
              f"{not_in_sample} unpaired that no email mentions (not in the sample); "
              f"{no_row_docs} document(s) with no tracker row at all, {unexplained_docs} of them "
              "put forward as ordinary new invoices (perhaps misread: a fail), the rest held "
              "or stopped for a person")
    if key_rows == 0:
        out.append(Criterion(name=name, result=NOT_MEASURED, detail="there are no team rows"))
    elif ambiguous or missed or unexplained_docs:
        out.append(Criterion(name=name, result=FAIL, detail=counts))
    else:
        out.append(Criterion(name=name, result=PASS, detail=counts))
    out.append(Criterion(
        name="Every PR -> PO replacement right; no wrong stamps, folders or Moves lines",
        result=OUTSIDE, detail="no SAP numbers are typed yet, so this cannot be checked here"))
    name = "Every email accounted for"
    if not emails:
        out.append(Criterion(name=name, result=NOT_MEASURED, detail="there are no emails"))
    elif unaccounted:
        out.append(Criterion(name=name, result=FAIL,
                             detail=f"{len(unaccounted)} of {len(emails)} emails not accounted "
                                    "for"))
    else:
        out.append(Criterion(name=name, result=PASS,
                             detail=f"all {len(emails)} emails answered or flagged"))
    out.append(Criterion(name="Arko comfortable", result=ARKO, detail="Arko's call"))
    return out


def _sha12(doc: ProgramDoc) -> str:
    return doc.item.sha256[:12]


def _alnum(text: str) -> str:
    return "".join(ch for ch in text.upper() if ch.isalnum())


def _hint(row: TrackerRow, emails: Sequence[EmailSeen],
          rules: ScorecardRules) -> tuple[str, bool]:
    """(the hint, True when no email mentions the number). A number that cannot be searched
    for is not "not in the sample": it may be there."""
    number = normalise(row.invoice_number)
    if len(number) < rules.min_number_chars:
        return (("the invoice number is too short to look for in the emails"
                 if number else "the team's row has no invoice number to look for"), False)
    found = [e for e in emails
             if number in _alnum(" ".join([e.subject, *e.attachment_names]))]
    if not found:
        return "no email mentions it (perhaps not in the sample)", True
    shown = "; ".join(f"{e.subject[:50]!r} (triage: {e.email_type or e.outcome})"
                      for e in found[:3])
    more = f" and {len(found) - 3} more" if len(found) > 3 else ""
    return f"triage may have missed it: {shown}{more}", False


def _why_unpaired(doc: ProgramDoc, all_rows: Sequence[TrackerRow], key_rows: set[int],
                  paired_rows: set[int]) -> str:
    item = doc.item
    by_row = {r.row: r for r in all_rows}
    if item.status == "known" and item.tracker_row in by_row:
        r = by_row[item.tracker_row]
        return (f"already known: tracker row {r.row} was received {r.date_received} "
                "(before the email)")
    number = normalise(item.invoice_number)
    same = [r for r in all_rows if number and normalise(r.invoice_number) == number]
    outside = [r for r in same if r.row not in key_rows]
    if outside:
        r = outside[0]
        return f"the number is in the tracker outside the email dates: row {r.row}, " \
               f"received {r.date_received}"
    if same:
        return (f"a team row with this number (row {same[0].row}) was paired with another "
                "document or is ambiguous")
    return "no tracker row at all"


def score(
    pairing: Pairing,
    docs: Sequence[ProgramDoc],
    key_rows: Sequence[TrackerRow],
    all_tracker_rows: Sequence[TrackerRow],
    emails: Sequence[EmailSeen],
    rules: ScorecardRules,
    gr_measurable: bool,
) -> Scorecard:
    counts: dict[str, Counter[str]] = {f: Counter() for f in FIELDS}
    findings: list[Finding] = []
    excluded: list[ExcludedPair] = []
    for p in pairing.pairs:
        row, doc = p.row, p.doc
        wanted = normalise(row.invoice_number)
        if wanted and any(normalise(n) == wanted for n in doc.example_numbers):
            excluded.append(ExcludedPair(tracker_row=row.row, company=row.company,
                                         vendor=row.vendor_name, number=row.invoice_number,
                                         sha12=_sha12(doc)))
            unaided = True
        else:
            unaided = False
        for o in _outcomes(row, doc, rules, gr_measurable):
            if unaided and o.field not in UNAIDED_FIELDS:
                continue  # read from a PDF that came with the team's own row as an example
            counts[o.field][o.verdict] += 1
            if o.verdict in ("wrong", "missing", "flagged"):
                findings.append(Finding(
                    tracker_row=row.row, company=row.company, vendor=row.vendor_name,
                    invoice_number=row.invoice_number, field=o.field, key_text=o.key_shown,
                    prog_text=o.prog_shown, read_text=_read_shown(o.field, doc.read),
                    verdict=o.verdict, cause=o.cause or "program wrong", note=o.note,
                    sha12=_sha12(doc), wrong_gr_yes=o.wrong_gr_yes))
    findings.sort(key=lambda f: not f.wrong_gr_yes)  # stable: wrong GR = Yes first
    wrong_yes = tuple(f for f in findings if f.wrong_gr_yes)
    stats = {f: _stats(f, counts[f]) for f in FIELDS}

    unaccounted = tuple(e for e in emails if e.outcome not in rules.accounted_outcomes)
    unpaired_rows = tuple(
        UnpairedRow(tracker_row=r.row, company=r.company, vendor=r.vendor_name,
                    number=r.invoice_number, invoice_date=r.invoice_date, amount=r.amount,
                    hint=(h := _hint(r, emails, rules))[0], not_in_sample=h[1])
        for r in pairing.unpaired_rows)
    unpaired_docs = tuple(
        UnpairedDoc(sha12=_sha12(d), company=d.item.company, vendor=d.item.vendor_name,
                    number=d.item.invoice_number, invoice_date=d.item.invoice_date,
                    amount=d.item.amount,
                    why=_why_unpaired(d, all_tracker_rows, {r.row for r in key_rows},
                                      {p.row.row for p in pairing.pairs}))
        for d in pairing.unpaired_docs)
    unchecked = [d for d in (*pairing.unpaired_docs, *(x for a in pairing.ambiguous
                                                       for x in a.docs), *pairing.repeats)
                 if d.item.status == "new" and d.new_row is not None
                 and (d.new_row.gr or "").strip().casefold() == "yes"]
    criteria = _criteria(
        stats, len(wrong_yes), emails, unaccounted, rules, unchecked_yes=len(unchecked),
        key_rows=len(key_rows), paired=len(pairing.pairs), ambiguous=len(pairing.ambiguous),
        missed=sum(not u.not_in_sample for u in unpaired_rows),
        not_in_sample=sum(u.not_in_sample for u in unpaired_rows),
        no_row_docs=sum(u.why.startswith("no tracker row") for u in unpaired_docs),
        # A document with no team row at all that the program would put forward as an ordinary
        # new invoice (not held, no stop for a person) may be a misread one: it fails the
        # criterion. One held or stopped was put before a person: it only explains.
        unexplained_docs=sum(
            u.why.startswith("no tracker row") and d.item.status == "new"
            and not any(f.severity == "stop" for f in d.item.flags)
            for u, d in zip(unpaired_docs, pairing.unpaired_docs, strict=True)))
    measured = [c for c in criteria if c.result in (PASS, FAIL, NOT_MEASURED)]
    fails = sum(c.result == FAIL for c in measured)
    unmeasured = sum(c.result == NOT_MEASURED for c in measured)
    ready = fails == 0 and unmeasured == 0
    if ready:
        overall = ("Every criterion this scorecard measures passes. NOT yet ready for Stage B: "
                   "the PR -> PO / stamps / Moves criterion and Arko's own call are still open")
    else:
        overall = f"Not yet: {fails} fail, {unmeasured} not measured"

    start_end = email_range(emails)
    how: Counter[str] = Counter(p.how for p in pairing.pairs)
    return Scorecard(
        start=start_end[0] if start_end else None, end=start_end[1] if start_end else None,
        emails=len(emails), key_rows=len(key_rows), documents=len(docs),
        repeats=len(pairing.repeats),
        pairs=tuple((p.row.row, _sha12(p.doc), p.how) for p in pairing.pairs),
        pairs_by_how=dict(how),
        ambiguous=tuple(AmbiguousOut(number=a.number, rows=tuple(r.row for r in a.rows),
                                     docs=tuple(_sha12(d) for d in a.docs))
                        for a in pairing.ambiguous),
        excluded=tuple(excluded),
        unpaired_rows=unpaired_rows, unpaired_docs=unpaired_docs,
        gr_yes_unchecked=tuple(
            UnpairedDoc(sha12=_sha12(d), company=d.item.company, vendor=d.item.vendor_name,
                        number=d.item.invoice_number, invoice_date=d.item.invoice_date,
                        amount=d.item.amount, why="GR = Yes could not be checked")
            for d in unchecked),
        emails_unaccounted=unaccounted, gr_measurable=gr_measurable,
        stats=tuple(stats[f] for f in FIELDS), findings=tuple(findings),
        wrong_gr_yes=wrong_yes, criteria=tuple(criteria), ready=ready, overall=overall,
    )


# --- words and the workbook ----------------------------------------------------------------------


def _mark(result: str) -> str:
    return {PASS: "PASS", FAIL: "FAIL", NOT_MEASURED: "NOT MEASURED"}.get(result, result)


def _finding_line(f: Finding) -> str:
    return (f"  row {f.tracker_row} {f.vendor or '(no vendor)'} Inv. "
            f"{f.invoice_number or '(none)'}: {LABELS.get(f.field, f.field)} {f.verdict}; team "
            f"{f.key_text or '(blank)'}, program {f.prog_text or '(blank)'}"
            + (f", Claude read {f.read_text}" if f.read_text else "")
            + f" [{f.cause}] {f.note}".rstrip())


def summary_lines(card: Scorecard, show_list: bool) -> list[str]:
    """The scorecard in plain words."""
    span = f"{card.start} to {card.end}" if card.start and card.end else "no dates"
    lines = [
        f"Scorecard for the emails sent {span}: {card.emails} emails, {card.key_rows} team rows "
        f"in those days (the answer key), {card.documents} documents read.",
    ]
    how = ", ".join(f"{n} by {h}" for h, n in sorted(card.pairs_by_how.items())) or "none"
    lines.append(f"Paired with a team row: {len(card.pairs)} ({how}).")
    lines.append(
        f"{len(card.excluded)} pair(s) saw their own team row: read fields not scored; "
        f"{len(card.ambiguous)} ambiguous group(s) not scored; {card.repeats} repeat(s).")
    lines.append(
        f"Unpaired: {len(card.unpaired_rows)} team row(s) with no document (the email may not "
        f"have been taken as an invoice); {len(card.unpaired_docs)} document(s) with no team "
        "row.")
    lines.append(
        "GR was measured (the SAP exports are from the day asked for)." if card.gr_measurable
        else "GR was not measured: the SAP exports are not from the day asked for.")
    lines.append("")
    lines.append("Criteria (plan section 6.6):")
    for c in card.criteria:
        lines.append(f"  [{_mark(c.result)}] {c.name}: {c.detail}")
    lines.append("")
    lines.append("By field (scored / right / flagged / wrong / missing / not scored, % right, "
                 "% right or flagged):")
    for s in card.stats:
        lines.append(
            f"  {LABELS[s.field]}: {s.scored} / {s.right} / {s.flagged} / {s.wrong} / "
            f"{s.missing} / {s.not_scored}, {shown_pct(s.pct_right)}, "
            f"{shown_pct(s.pct_right_or_flagged)}")
    lines.append("")
    if card.wrong_gr_yes:
        lines.append(f"WRONG GR = YES: {len(card.wrong_gr_yes)}")
        lines += [_finding_line(f) for f in card.wrong_gr_yes]
    else:
        lines.append("No wrong GR = Yes found.")
    if card.emails_unaccounted:
        lines.append(f"Emails not accounted for: {len(card.emails_unaccounted)}")
        if show_list:
            lines += [f"  {e.record_id} {e.sent} {e.subject[:60]!r}: {e.outcome}"
                      for e in card.emails_unaccounted]
    lines.append(f"OVERALL: {card.overall}")
    if show_list:
        lines.append("")
        lines.append(f"Misses ({len(card.findings)}):")
        lines += [_finding_line(f) for f in card.findings]
        lines.append(f"Team rows with no document ({len(card.unpaired_rows)}):")
        lines += [f"  row {u.tracker_row} {u.vendor or '(no vendor)'} Inv. "
                  f"{u.number or '(none)'}: {u.hint}" for u in card.unpaired_rows]
        lines.append(f"Documents with no team row ({len(card.unpaired_docs)}):")
        lines += [f"  {u.sha12} {u.vendor or '(no vendor)'} Inv. {u.number or '(none)'}: "
                  f"{u.why}" for u in card.unpaired_docs]
        lines.append(f"Ambiguous groups ({len(card.ambiguous)}):")
        lines += [f"  number {a.number}: team rows {list(a.rows)}, documents {list(a.docs)}"
                  for a in card.ambiguous]
        lines.append(f"GR = Yes that could not be checked ({len(card.gr_yes_unchecked)}):")
        lines += [f"  {u.sha12} {u.vendor or '(no vendor)'} Inv. {u.number or '(none)'}"
                  for u in card.gr_yes_unchecked]
        lines.append(f"Saw their own team row, read fields not scored ({len(card.excluded)}):")
        lines += [f"  row {x.tracker_row} {x.vendor or '(no vendor)'} Inv. {x.number}"
                  for x in card.excluded]
    return lines


def scorecard_book(card: Scorecard) -> ReviewBook:
    """Summary, Misses and Unpaired sheets, ready for ``io.review_book.render``."""
    blank: tuple[Cell, ...] = (None,) * 11
    head = ("Criterion / field / count", "Result", "Scored", "Right", "Flagged", "Wrong",
            "Missing", "Not scored", "% right", "% right or flagged", "Detail")
    kinds = ("text", "text", "int", "int", "int", "int", "int", "int", "text", "text", "text")
    summary_cols = tuple(Column(header=h, kind=k, wide=h == "Detail")  # type: ignore[arg-type]
                         for h, k in zip(head, kinds, strict=True))
    rows: list[tuple[Cell, ...]] = [("Overall", card.overall, *blank[2:]), blank,
                                    ("CRITERIA (plan 6.6)", *blank[1:])]
    rows += [(c.name, _mark(c.result), *blank[2:10], c.detail) for c in card.criteria]
    rows += [blank, ("BY FIELD", *blank[1:])]
    rows += [(LABELS[s.field], None, s.scored, s.right, s.flagged, s.wrong, s.missing,
              s.not_scored, shown_pct(s.pct_right), shown_pct(s.pct_right_or_flagged), None)
             for s in card.stats]
    span = f"{card.start} to {card.end}" if card.start and card.end else "no dates"
    counts = [
        ("Email dates", span), ("Emails", str(card.emails)),
        ("Key rows (team rows in those days)", str(card.key_rows)),
        ("Documents read", str(card.documents)),
        ("Pairs", str(len(card.pairs))),
        *((f"  paired by {h}", str(n)) for h, n in sorted(card.pairs_by_how.items())),
        ("Ambiguous groups (not scored)", str(len(card.ambiguous))),
        ("Pairs that saw their own team row: read fields not scored", str(len(card.excluded))),
        ("Repeats", str(card.repeats)),
        ("Team rows with no document", str(len(card.unpaired_rows))),
        ("Documents with no team row", str(len(card.unpaired_docs))),
        ("Wrong GR = Yes", str(len(card.wrong_gr_yes))),
        ("Emails not accounted for", str(len(card.emails_unaccounted))),
        ("GR measurable (exports from the day asked for)", "yes" if card.gr_measurable else "no"),
    ]
    rows += [blank, ("COUNTS", *blank[1:])]
    rows += [(label, value, *blank[2:]) for label, value in counts]
    summary = Sheet(name="Summary", columns=summary_cols, rows=tuple(rows))

    misses = Sheet(
        name="Misses",
        columns=(Column(header="Tracker row", kind="int"), Column(header="Company"),
                 Column(header="Vendor"), Column(header="Invoice #"), Column(header="Field"),
                 Column(header="Team's value"), Column(header="Program's value"),
                 Column(header="What Claude read"), Column(header="Verdict"),
                 Column(header="Cause (first guess)"), Column(header="Note", wide=True),
                 Column(header="PDF sha")),
        rows=tuple((f.tracker_row, f.company, f.vendor, f.invoice_number, f.field, f.key_text,
                    f.prog_text, f.read_text, f.verdict, f.cause, f.note or None, f.sha12)
                   for f in card.findings),
    )

    def blank_row(kind: str, row: int | None, company, vendor, number, day, amount, sha,
                  detail: str) -> tuple[Cell, ...]:
        return (kind, row, company, vendor, number, day, amount, sha, detail)

    un: list[tuple[Cell, ...]] = []
    un += [blank_row("Team row, no document", u.tracker_row, u.company, u.vendor, u.number,
                     u.invoice_date, u.amount, None, u.hint) for u in card.unpaired_rows]
    un += [blank_row("Document, no team row", None, u.company, u.vendor, u.number,
                     u.invoice_date, u.amount, u.sha12, u.why) for u in card.unpaired_docs]
    un += [blank_row("Ambiguous group (not scored)", None, None, None, a.number, None, None,
                     ", ".join(a.docs), f"team rows {list(a.rows)}; {len(a.docs)} documents "
                     "share the number, vendor, amount and date") for a in card.ambiguous]
    un += [blank_row("GR = Yes that could not be checked", None, u.company, u.vendor, u.number,
                     u.invoice_date, u.amount, u.sha12, u.why) for u in card.gr_yes_unchecked]
    un += [blank_row("Saw its own team row (read fields not scored)", x.tracker_row,
                     x.company, x.vendor, x.number, None, None, x.sha12,
                     "the invoice number was among the vendor examples shown while reading")
           for x in card.excluded]
    unpaired = Sheet(
        name="Unpaired",
        columns=(Column(header="Kind"), Column(header="Tracker row", kind="int"),
                 Column(header="Company"), Column(header="Vendor"), Column(header="Invoice #"),
                 Column(header="Invoice date", kind="date"),
                 Column(header="Amount", kind="money"), Column(header="PDF sha"),
                 Column(header="Detail", wide=True)),
        rows=tuple(un),
    )
    return ReviewBook(sheets=(summary, misses, unpaired))
