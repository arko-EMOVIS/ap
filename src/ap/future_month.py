"""Is an invoice for a month that has not started? A rent for January that arrives in December: a GR
for it now would put January's cost in December, so Reminders leaves it out until January."""

from __future__ import annotations

import re
from datetime import date

from ap.model import Invoice

_NAMES = [
    "January", "February", "March", "April", "May", "June", "July", "August", "September",
    "October", "November", "December",
]  # fmt: skip
# "January", "Jan 2027", "Jan 1", "January 1, 2027", "Jan-27". Short ones only with a number: "Jan"
# and "Mar" are also names. A capital letter, for "may" and "march"
_MONTH = re.compile(
    r"\b(?:(?P<long>" + "|".join(f"{n}|{n.upper()}" for n in _NAMES) + r")"
    r"|(?P<short>" + "|".join(f"{n[:3]}|{n[:3].upper()}" for n in _NAMES) + r"|Sept|SEPT)\.?"
    r"(?=[\s'’-]*\d))"
    r"(?:[\s-]+\d{1,2}(?:st|nd|rd|th)?\b(?!\d))?"
    r"(?:,?[\s-]*(?P<year>20\d\d)\b|[\s-]*['’](?P<yy>\d\d)\b)?"
)
_DATE = re.compile(r"\b(\d{1,2})/(?:\d{1,2}/)?(20\d\d|\d\d(?=\b))\b")

Month = tuple[int, int]


def _of(day: date) -> Month:
    return day.year, day.month


def _named(text: str, billed: date) -> list[Month]:
    """The months the description names. One without a year takes the year another one gives, or is
    the one nearest to the invoice's own date: last January's rent is not next January's."""
    found: list[tuple[int, int | None]] = []
    for m in _MONTH.finditer(text):
        month = [n[:3].upper() for n in _NAMES].index((m["long"] or m["short"])[:3].upper()) + 1
        year = m["year"] or (f"20{m['yy']}" if m["yy"] else None)
        found.append((month, int(year) if year else None))
    for m in _DATE.finditer(text):
        whole = m[0].count("/") == 2 or len(m[2]) == 4  # not "order 4/12"
        if whole and 1 <= int(m[1]) <= 12:
            found.append((int(m[1]), int(m[2]) % 100 + 2000))
    out: list[Month] = []
    for n, (month, year) in enumerate(found):
        if year is None:
            after = next(((mm, y) for mm, y in found[n + 1 :] if y), None)
            if after:  # "December 1 - January 31, 2027"
                year = after[1] - (month > after[0])
            else:
                near = [(billed.year + k, month) for k in (-1, 0, 1)]
                year = min(near, key=lambda ym: abs(_apart(ym, _of(billed))))[0]
                # a month alone is next month's bill, or it is a name, a project, last year
                if _apart((year, month), _of(billed)) > 1:
                    continue
        out.append((year, month))
    return out


def _apart(a: Month, b: Month) -> int:
    return (a[0] - b[0]) * 12 + a[1] - b[1]


def future_month(invoice: Invoice, today: date) -> str:
    """"January 2027" when the invoice is dated in a later month, or its description names only
    later months. Empty otherwise: a bill from December to January has begun."""
    dated = _of(invoice.invoice_date) if invoice.invoice_date else None
    month = dated if dated and dated > _of(today) else None
    if month is None:
        said = _named(invoice.description, invoice.invoice_date or invoice.received or today)
        month = min(said) if said and min(said) > _of(today) else None
    return f"{_NAMES[month[1] - 1]} {month[0]}" if month else ""
