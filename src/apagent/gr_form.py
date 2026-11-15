"""Read the SAP goods-receipt form ("Data for Invoicing") from its PDF text (M3, Decisions 17).

Pure logic, no file access: the input is the text of each PDF page as
PyMuPDF's ``page.get_text()`` gives it (``PdfFacts.page_texts``). The layout
of the form is fixed, so code reads it, not Claude. The form is evidence
only (which invoice a receipt is for, an early sign of a goods receipt); it
never sets GR = Yes.

Rules of this reader:

* Refuse, never guess. Every value must be found unambiguously, or the
  result is ``not_read`` with the reasons. A partial form is never returned.
* The lines must add up to the total, to the cent.
* Numbers have exactly two decimals and are written in one of the
  ``number_styles``: ``1,234.56`` (US) or ``3.482,83`` (Quebec forms): an
  optional minus, digits (grouped only as exact groups of three), the
  decimal mark, two digits. Such a text fits only one style. Anything else
  (``1.234``, ``1,234``, three decimals) could be read two ways and is
  refused, and so is a form that mixes the styles.
* A date written with dots is day first, with slashes month first (the
  ``date_styles`` rule); a date that is not a real calendar date in that
  reading is refused.
* The form's pages are found by their anchors, not by position; exactly one
  first page directly followed by exactly one second page, or nothing is read.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, model_validator

from apagent.rules import GoodsReceiptFormRules

_CENT = Decimal("0.01")
_DATE = re.compile(r"([0-9]{2})([^0-9a-zA-Z\s])([0-9]{2})\2([0-9]{4})")
_ITEM = r"[0-9]{1,6}"
_EMAIL = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]+")


class FormLine(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    po_number: str
    po_item: str  # the "Pos." as printed, e.g. "10"
    quantity: Decimal
    unit: str  # unit of measure as printed, e.g. "ST"
    description: str
    unit_price: Decimal
    amount: Decimal


class GoodsReceiptForm(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    receipt_number: str  # as printed
    receipt_date: date
    po_number: str
    supplier_id: str  # "Vendor code"
    company_name: str  # as printed, our side
    vendor_name: str  # as printed
    lines: tuple[FormLine, ...]
    total: Decimal
    currency: str  # as printed


class FormRead(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    state: Literal["read", "not_read"]
    form: GoodsReceiptForm | None = None
    problems: tuple[str, ...] = ()  # plain words: why not read
    notes: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _consistent(self) -> FormRead:
        if (self.state == "read") != (self.form is not None):
            raise ValueError("a read form has its form, a form not read has none")
        if self.state == "not_read" and not self.problems:
            raise ValueError("a form not read must say why")
        return self


def _not_read(problems: Sequence[str], notes: Sequence[str] = ()) -> FormRead:
    return FormRead(state="not_read", problems=tuple(problems), notes=tuple(notes))


def _norm(text: str) -> str:
    """For comparing labels: NFKC ("Nº" is "No", no-break space is a space), one space, no case."""
    return " ".join(unicodedata.normalize("NFKC", text).split()).casefold()


class _Line:
    __slots__ = ("norm", "raw")

    def __init__(self, text: str) -> None:
        # Values are kept as printed (only white space is tidied): NFKC would turn a
        # superscript, circled or full-width digit into an ordinary one. Only labels
        # are compared in normalised form.
        self.raw = " ".join(text.split())
        self.norm = _norm(self.raw)


def _lines(text: str) -> list[_Line]:
    found = (_Line(t) for t in text.splitlines())
    return [ln for ln in found if ln.raw]


class _Numbers:
    """Numbers as the form prints them: optional minus, digits grouped by threes
    with the style's thousands mark (or not grouped), the decimal mark and
    exactly two decimals. A text fits at most one style (the marks differ and
    the groups are exactly three digits), so it is read one way or refused.
    ``used`` collects the styles met; a form must use one."""

    def __init__(self, rules: GoodsReceiptFormRules) -> None:
        self._styles = rules.number_styles
        self._patterns = [
            re.compile(
                rf"-?(?:[0-9]{{1,3}}(?:{re.escape(s.thousands)}[0-9]{{3}})+|[0-9]+)"
                rf"{re.escape(s.decimal)}[0-9]{{2}}"
            )
            for s in self._styles
        ]
        self.src = "(?:" + "|".join(p.pattern for p in self._patterns) + ")"
        self.used: set[int] = set()

    def parse(self, text: str) -> Decimal | None:
        hits = [i for i, p in enumerate(self._patterns) if p.fullmatch(text)]
        if len(hits) != 1:
            return None
        style = self._styles[hits[0]]
        self.used.add(hits[0])
        value = Decimal(text.replace(style.thousands, "").replace(style.decimal, "."))
        return value.copy_abs() if value.is_zero() else value  # "-0.00" is 0.00


def _index_all(lines: list[_Line], norm_text: str) -> list[int]:
    return [i for i, ln in enumerate(lines) if ln.norm == norm_text]


def _sequence_at(lines: list[_Line], norms: Sequence[str]) -> list[int]:
    """Where the labels stand one directly after the other."""
    n = len(norms)
    return [
        i for i in range(len(lines) - n + 1) if all(lines[i + k].norm == norms[k] for k in range(n))
    ]


def _header_labels(rules: GoodsReceiptFormRules) -> list[str]:
    return [
        _norm(s)
        for s in (rules.receipt_label, rules.date_label, rules.po_label, rules.supplier_label)
    ]


def _page_kind(lines: list[_Line], rules: GoodsReceiptFormRules) -> str | None:
    """ "first" or "second" page of the form, by its anchors; None if neither."""
    if not _sequence_at(lines, _header_labels(rules)):
        return None
    if _index_all(lines, _norm(rules.delivery_label)):
        return "first"
    if _sequence_at(lines, [_norm(h) for h in rules.table_headers]):
        return "second"
    return None


def _parse_date(text: str, rules: GoodsReceiptFormRules) -> date | None:
    m = _DATE.fullmatch(text)
    if not m:
        return None
    order = rules.date_styles.get(m.group(2))
    if order is None:
        return None
    a, b, year = int(m.group(1)), int(m.group(3)), int(m.group(4))
    day, month = (a, b) if order == "dmy" else (b, a)
    try:
        return date(year, month, day)
    except ValueError:
        return None


class _Header:
    def __init__(self, receipt: str, day: date, po: str, supplier: str, end: int) -> None:
        self.receipt, self.day, self.po, self.supplier = receipt, day, po, supplier
        self.end = end  # index of the line after the four values

    def values(self) -> tuple[str, date, str, str]:
        return (self.receipt, self.day, self.po, self.supplier)


def _read_header(
    lines: list[_Line], rules: GoodsReceiptFormRules, where: str, problems: list[str]
) -> _Header | None:
    """The four labels, then their four values on the following lines."""
    starts = _sequence_at(lines, _header_labels(rules))
    if len(starts) != 1:
        problems.append(
            f"{where}: the receipt / date / order / vendor code block is not found once"
        )
        return None
    start = starts[0]
    values = lines[start + 4 : start + 8]
    names = ("receipt number", "date", "PO number", "vendor code (supplier ID)")
    if len(values) < 4:
        problems.append(f"{where}: the four values after the labels are missing")
        return None
    ok = True
    receipt, raw_date, po, supplier = (v.raw for v in values)
    if not re.fullmatch(rules.receipt_pattern, receipt):
        problems.append(f"{where}: {names[0]} {receipt!r} is not as expected")
        ok = False
    day = _parse_date(raw_date, rules)
    if day is None:
        problems.append(
            f"{where}: {names[1]} {raw_date!r} is not a date that can be read with certainty"
        )
        ok = False
    if not re.fullmatch(rules.po_pattern, po):
        problems.append(f"{where}: {names[2]} {po!r} is not a PO number")
        ok = False
    if not re.fullmatch(rules.supplier_pattern, supplier):
        problems.append(f"{where}: {names[3]} {supplier!r} is not as expected")
        ok = False
    if not ok or day is None:
        return None
    return _Header(receipt, day, po, supplier, start + 8)


def _read_names(
    lines: list[_Line], rules: GoodsReceiptFormRules, problems: list[str]
) -> tuple[str, str] | None:
    """Our company (first line) and the vendor (line after the first email after Telephone)."""
    labels = {_norm(s) for s in (rules.receipt_label, rules.delivery_label, rules.telephone_label)}
    company = lines[0].raw if lines else ""
    if not company or lines[0].norm in labels or "@" in company:
        problems.append("first page: the company name at the top is not found")
        return None
    tel = [i for i, ln in enumerate(lines) if ln.norm.startswith(_norm(rules.telephone_label))]
    delivery = _index_all(lines, _norm(rules.delivery_label))
    if not tel or not delivery:
        problems.append("first page: the vendor block is not found")
        return None
    # Strict anchor: the company's email address is the line right after
    # "Telephone:", and the vendor's name is the line after that.
    e = tel[0] + 1
    if e + 1 >= delivery[0] or not _EMAIL.fullmatch(lines[e].raw):
        problems.append(
            "first page: the vendor name is not found (no email line right after the telephone)"
        )
        return None
    vendor = lines[e + 1].raw
    if not any(c.isalpha() for c in vendor) or _EMAIL.fullmatch(vendor):
        problems.append("first page: the vendor name is not found (the line has no letters)")
        return None
    # Our company name is printed again under "Invoice delivery address": both
    # must agree, or the first line is not the company name.
    again = lines[delivery[0] + 1].raw if delivery[0] + 1 < len(lines) else ""
    if again != company:
        problems.append(
            "first page: the company name at the top is not the one in the delivery address"
        )
        return None
    return company, vendor


def _read_lines(
    lines: list[_Line],
    rules: GoodsReceiptFormRules,
    nums: _Numbers,
    problems: list[str],
) -> tuple[list[FormLine], Decimal, str] | None:
    """Table rows and the total, from the lines after the table headers."""
    headers = _sequence_at(lines, [_norm(h) for h in rules.table_headers])
    if len(headers) != 1:
        problems.append("second page: the line table is not found once")
        return None
    body_start = headers[0] + len(rules.table_headers)
    totals = [i for i in _index_all(lines, _norm(rules.total_label)) if i >= body_start]
    if len(totals) != 1:
        problems.append("second page: the total line is not found once")
        return None
    t = totals[0]
    tail = lines[t + 1 :]
    cur = rules.currency_pattern
    m = re.fullmatch(rf"({nums.src}) ({cur})", tail[0].raw) if tail else None
    total = nums.parse(m.group(1)) if m else None
    if m is None or total is None:
        problems.append(
            "second page: the total amount with its currency is not found after the total label"
        )
        return None
    if len(tail) > 1:
        problems.append("second page: there is text after the total that is not part of the form")
        return None
    currency = m.group(2)

    body = lines[body_start:t]
    row_start = re.compile(rf"({rules.po_pattern})/({_ITEM})")
    starts = [i for i, ln in enumerate(body) if row_start.fullmatch(ln.raw)]
    if not starts or starts[0] != 0:
        problems.append("second page: the table does not begin with a line (PO/item)")
        return None
    rows: list[FormLine] = []
    bounds = [*starts, len(body)]
    for n in range(len(starts)):
        chunk = body[bounds[n] : bounds[n + 1]]
        where = f"line {n + 1}"
        ref = row_start.fullmatch(chunk[0].raw)
        assert ref is not None
        if len(chunk) < 5:
            problems.append(f"{where}: needs quantity, description, unit price and amount")
            return None
        qty_m = re.fullmatch(rf"({nums.src}) ([A-Za-z]{{1,3}})", chunk[1].raw)
        quantity = nums.parse(qty_m.group(1)) if qty_m else None
        price = nums.parse(chunk[-2].raw)
        amt_m = re.fullmatch(rf"({nums.src}) ({cur})", chunk[-1].raw)
        amount = nums.parse(amt_m.group(1)) if amt_m else None
        if qty_m is None or quantity is None:
            problems.append(f"{where}: quantity {chunk[1].raw!r} is not read with certainty")
            return None
        if price is None:
            problems.append(f"{where}: unit price {chunk[-2].raw!r} is not read with certainty")
            return None
        if amt_m is None or amount is None:
            problems.append(f"{where}: amount {chunk[-1].raw!r} is not read with certainty")
            return None
        if amt_m.group(2) != currency:
            problems.append(
                f"{where}: currency {amt_m.group(2)} differs from the total's {currency}"
            )
            return None
        for d in chunk[2:-2]:
            if re.fullmatch(rf"{nums.src}( ({cur}|[A-Za-z]{{1,3}}))?", d.raw):
                problems.append(
                    f"{where}: the description line {d.raw!r} looks like a number, quantity or "
                    "amount (a line of the table may be missing)"
                )
                return None
        rows.append(
            FormLine(
                po_number=ref.group(1),
                po_item=ref.group(2),
                quantity=quantity,
                unit=qty_m.group(2),
                description=" ".join(c.raw for c in chunk[2:-2]),
                unit_price=price,
                amount=amount,
            )
        )
    return rows, total, currency


def read_form(page_texts: Sequence[str], rules: GoodsReceiptFormRules) -> FormRead:
    """Read the goods-receipt form out of a PDF's page texts, or say why not."""
    pages = [_lines(t) for t in page_texts]
    whole = _norm(" ".join(t for t in page_texts))
    missing = [p for p in rules.phrases if _norm(p) not in whole]
    if not page_texts or not whole:
        return _not_read(["the PDF has no text"])
    if missing:
        return _not_read([f"not a goods-receipt form: the text lacks {missing[0]!r}"])

    kinds = [_page_kind(p, rules) for p in pages]
    firsts = [i for i, k in enumerate(kinds) if k == "first"]
    seconds = [i for i, k in enumerate(kinds) if k == "second"]
    if len(firsts) > 1 or len(seconds) > 1:
        return _not_read(["more than one goods-receipt form in the PDF"])
    if not firsts:
        return _not_read(
            ["the first page of the form (company, vendor, receipt number) is not found"]
        )
    if not seconds:
        return _not_read(["the second page of the form (the line table) is not found"])
    if seconds[0] != firsts[0] + 1:
        return _not_read(["the two pages of the form do not follow one another"])

    notes: list[str] = []
    if len(pages) > 2:
        notes.append(f"the form is on pages {firsts[0] + 1}-{seconds[0] + 1} of {len(pages)}")
    problems: list[str] = []
    first, second = pages[firsts[0]], pages[seconds[0]]
    head1 = _read_header(first, rules, "first page", problems)
    head2 = _read_header(second, rules, "second page", problems)
    names = _read_names(first, rules, problems)
    nums = _Numbers(rules)
    table = _read_lines(second, rules, nums, problems)
    if len(nums.used) > 1:
        problems.append("the numbers are written in two different styles in one form")
    if head1 and head2 and head1.values() != head2.values():
        problems.append("the receipt number, date, PO or vendor code differ between the two pages")
    if problems or head1 is None or names is None or table is None:
        return _not_read(problems or ["the form could not be read"], notes)

    rows, total, currency = table
    for n, row in enumerate(rows, start=1):
        if row.po_number != head1.po:
            problems.append(
                f"line {n}: PO {row.po_number} differs from the PO {head1.po} in the header"
            )
    added = sum((r.amount for r in rows), Decimal(0))
    if added != total:
        problems.append(f"the lines add up to {added}, the total says {total}")
    if problems:
        return _not_read(problems, notes)

    for n, row in enumerate(rows, start=1):
        product = row.quantity * row.unit_price
        if abs(product - row.amount) > _CENT:
            notes.append(
                f"line {n}: quantity x unit price is {product.quantize(_CENT)}, "
                f"the amount is {row.amount} (a partial receipt of a whole-amount line?)"
            )
    form = GoodsReceiptForm(
        receipt_number=head1.receipt,
        receipt_date=head1.day,
        po_number=head1.po,
        supplier_id=head1.supplier,
        company_name=names[0],
        vendor_name=names[1],
        lines=tuple(rows),
        total=total,
        currency=currency,
    )
    return FormRead(state="read", form=form, notes=tuple(notes))
