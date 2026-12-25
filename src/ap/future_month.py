"""Is an invoice for a month that has not started? A rent for January that arrives in December: a GR
for it now would put January's cost in December, so Reminders leaves it out until January."""

from __future__ import annotations

import re
from datetime import date

from ap.model import Invoice

Month = tuple[int, int]

_NAMES = [
    "January", "February", "March", "April", "May", "June", "July", "August", "September",
    "October", "November", "December",
]  # fmt: skip
_SHORT = [n[:3].lower() for n in _NAMES]
_NAME = r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?"
_NAME += r"|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b\.?"
_TO = r"\s*(?:-|–|to|through|thru)\s*"
_DAY = r"\s+\d{1,2}(?:st|nd|rd|th)?"
# "January 1 - January 31, 2027", "1/1/2027 - 1/31/2027", "January 2027", "Jan '27", "January"
_PERIOD = re.compile(rf"\b{_NAME}{_DAY}(?:,?\s*20\d\d)?{_TO}{_NAME}{_DAY},?\s*(20\d\d)\b", re.I)
_DAYS = re.compile(rf"\b(\d\d?)/\d\d?/(\d{{4}}|\d\d){_TO}(\d\d?)/\d\d?/(\d{{4}}|\d\d)\b", re.I)
_YEAR = re.compile(rf"\b{_NAME}[\s,-]*(?:(20\d\d)|['’](\d\d))\b", re.I)
_ALONE = re.compile(rf"\b{_NAME}", re.I)
# anything else that is, or may be, a date, or says that the month is an end or a day to pay
_MORE = re.compile(
    rf"\b{_NAME}|\d\s*/\s*\d|\d-\d\d?-\d|\d\.\d\d?\.\d|\b(?:due|net|by|before|until|till?|thru"
    r"|through|to|ends?|ending|expir\w*|renew\w*|since|start\w*|q[1-4]|20\d\d)\b",
    re.I,
)
_BILLED = re.compile(
    r"\b(?:rent(?:al)?|leases?|services?|fees?|hosting|monthly|month|subscription|licen[cs]es?"
    r"|maintenance|support|cleaning|parking|retainer|usage|insurance|premium|utilities|storage)\b",
    re.I,
)


def _of(day: date) -> Month:
    return day.year, day.month


def _number(name: str) -> int:
    return _SHORT.index(name[:3].lower()) + 1


def _month_said(text: str, billed: date) -> Month | None:
    """The one month a description is about. None unless that is clear, so that an invoice for
    this month is never held back: a second date, or a word like "due", is enough for None."""
    if m := _PERIOD.search(text):
        months = {_number(m[1]), _number(m[2])}
        found = (int(m[3]), _number(m[2])) if len(months) == 1 else None
    elif m := _DAYS.search(text):
        first, last = ((int(y) % 100 + 2000, int(n)) for n, y in ((m[1], m[2]), (m[3], m[4])))
        found = first if first == last and 1 <= first[1] <= 12 else None
    elif m := _YEAR.search(text):
        found = (int(m[2] or f"20{m[3]}"), _number(m[1]))
    elif m := _ALONE.search(text):
        # without a year: next month's bill, and never a word or a name ("may", "April Jones")
        month = (billed.year + billed.month // 12, billed.month % 12 + 1)
        name, rest = m[1], text[: m.start()] + text[m.end() :]
        whole = name.lower() in (n.lower() for n in _NAMES)
        clear = whole and (name[0].isupper() or name.lower() not in ("may", "march", "august"))
        numbered = re.match(r"[\s,-]*\d", text[m.end() :])
        clear = clear and not numbered and (_BILLED.search(rest) or not rest.strip())
        found = month if clear and _number(name) == month[1] else None
    else:
        return None
    return None if _MORE.search(f"{text[: m.start()]} | {text[m.end() :]}") else found


def future_month(invoice: Invoice, today: date) -> str:
    """ "January 2027" when the invoice is dated in a later month, or its description is clearly
    about a later month. Empty otherwise: a bill from December to January has begun."""
    dated = _of(invoice.invoice_date) if invoice.invoice_date else None
    month = dated if dated and dated > _of(today) else None
    if month is None:
        said = _month_said(invoice.description, invoice.invoice_date or invoice.received or today)
        month = said if said and said > _of(today) else None
    return f"{_NAMES[month[1] - 1]} {month[0]}" if month else ""
