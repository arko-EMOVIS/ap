"""Small helpers: money, dates, text and names. No rules about invoices here."""

from __future__ import annotations

import calendar
import datetime as dt
import difflib
import math
import re
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache

import pandas as pd

from ap.model import Setup

CENT = 0.005

_NAME_STOP = {
    "inc", "llc", "ltd", "the", "of", "and", "co", "corp", "group", "services",
    "service", "solutions", "a", "c", "dba", "lp", "na", "us", "usa", "canada",
}  # fmt: skip

# words too common to tie an invoice to a PO or PR
GENERIC = {
    "invoice", "monthly", "month", "services", "service", "support", "payment", "renewal",
    "annual", "year", "license", "subscription", "professional", "consulting", "rent", "fee",
    "fees", "for", "with", "from", "and", "the", "parts", "part", "order", "emovis", "supplies",
    "supply", "office", "hours", "hour", "development", "maintenance", "equipment", "shipping",
    "sales", "plus", "including", "through", "thru", "work", "works", "general", "matter",
    "other", "items", "item", "project", "january", "february", "march", "april", "june", "july",
    "august", "september", "october", "november", "december", "2024", "2025", "2026", "2027",
    "orlando", "doral", "tampa", "miami",
}  # fmt: skip

_SYMBOL = {"USD": "$", "CAD": "CAD$", "EUR": "€", "GBP": "£"}


class EngineError(Exception):
    """The files cannot be read or matched. The message is a plain sentence for the person."""


def blank(v) -> bool:
    return v is None or v is pd.NaT or (isinstance(v, float) and v != v)


def money(x) -> float:
    try:
        return 0.0 if blank(x) else round(float(x), 2)
    except (TypeError, ValueError):
        return 0.0


_NUMBER = re.compile(  # digits, with thousands in one style and at most two decimals
    r"[0-9]+([.,][0-9]{1,2})?"
    r"|[1-9][0-9]{0,2}((,[0-9]{3})+(\.[0-9]{1,2})?|(\.[0-9]{3})+,[0-9]{1,2}|(\.[0-9]{3}){2,}"
    r"|( [0-9]{3})+([.,][0-9]{1,2})?)"
)
_AROUND = re.compile(r"([^0-9.,]*)([0-9](?:.*[0-9])?)([^0-9.,]*)")
_NO_TAX = re.compile(r"|\$? ?[-\u2013\u2014]|N/A|NA|N\.A\.?|NONE|0+([.,]0+)? ?%")  # with the dashes


def read_money(v, cur: str = "") -> float | None:
    """A GST or QST cell: a number, or text that can only be one amount ("$1,234.56", "(50.00)").
    Blank, a dash, N/A and 0% are 0. None: it cannot be read for certain."""
    if blank(v):
        return 0.0
    if isinstance(v, bool):
        return None
    if not isinstance(v, str):
        try:
            return round(float(v), 2) if math.isfinite(v) else None
        except (TypeError, ValueError):
            return None
    text = re.sub(r"\s+", " ", v).strip().upper()
    return 0.0 if _NO_TAX.fullmatch(text) else typed_amount(v, cur)


def typed_amount(text: str, cur: str = "") -> float | None:
    """Text that can only be one amount, as a number: "1,234.50", "1.234,50", "1 234,50",
    "500.00-", "(500.00)", and "1,234.50 USD" when ``cur`` is USD. None for any other text, also
    for one that can be read two ways ("1.234")."""
    if re.search(r"\d\s*[\r\n]\s*\d", text):  # two amounts in one cell
        return None
    found = _AROUND.fullmatch(re.sub(r"\s+", " ", text).strip().replace("\u2212", "-").upper())
    if not found or not _NUMBER.fullmatch(found[2]):
        return None
    before, number, after = found.groups()
    if re.fullmatch("[A-Z]{3}", cur):  # the code of the line's own currency, once
        both = f"{before}|{after}".replace(cur, "", 1)
        before, after = both.split("|") if both.count("|") == 1 else ("?", "?")
    before, after = before.replace(" ", ""), after.replace(" ", "")
    signs = sorted((before + after).replace("$", "", 1))
    if signs not in ([], ["-"], ["(", ")"]) or ")" in before or "(" in after:
        return None
    decimals = re.search(r"[.,]([0-9]{1,2})$", number)
    whole = number[: decimals.start()] if decimals else number
    amount = float(f"{re.sub('[^0-9]', '', whole)}.{decimals[1] if decimals else 0}")
    return round(-amount if signs else amount, 2)


def odd_tax(r: dict) -> bool:
    """The GST or QST cell cannot be read, so the amount before tax is not known."""
    return any(read_money(r.get(t), currency(r.get("Currency"))) is None for t in ("GST", "QST"))


def odd_amount(r: dict) -> bool:
    """The Amount cell is blank or holds text."""
    v = r.get("Amount")
    return isinstance(v, bool | str) or blank(v)


def no_amount(r: dict) -> bool:
    """What the GR has to cover is not zero, but not known."""
    return odd_amount(r) or odd_tax(r)


def may_be_credit(r: dict) -> bool:
    """A row whose amount is not known may be a credit memo, unless its amount says otherwise."""
    v = r.get("Amount")
    if isinstance(v, str):
        amount = typed_amount(v, currency(r.get("Currency")))
    else:
        amount = None if odd_amount(r) else v
    return amount is None or amount < 0


def total(values) -> float:
    return round(sum(values), 2)


def fmt(x: float, cur: str = "USD") -> str:
    """The tracker's style: $1,234.56, CAD$1,234.56, $(1,234.56)."""
    sym = _SYMBOL.get(cur or "USD", f"{cur} ")
    return f"{sym}({abs(x):,.2f})" if x < 0 else f"{sym}{x + 0.0:,.2f}"


def fmt_date(d: dt.date | None) -> str:
    return f"{d:%m/%d/%Y}" if d else ""


_TOLERANCE: ContextVar[tuple[float, float]] = ContextVar(
    "tolerance", default=(Setup().tolerance_percent / 100, Setup().tolerance_cap)
)


@contextmanager
def using(setup: Setup) -> Iterator[None]:
    """``tolerance`` is the one of these settings inside, on this thread."""
    token = _TOLERANCE.set((setup.tolerance_percent / 100, setup.tolerance_cap))
    try:
        yield
    finally:
        _TOLERANCE.reset(token)


def tolerance(net: float) -> float:
    """How much an amount may miss ``net`` and still count as the same."""
    part, cap = _TOLERANCE.get()
    return round(min(abs(net) * part, cap), 2)


def cell_text(v) -> str:
    if blank(v):
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def as_date(v) -> dt.date | None:
    if blank(v):
        return None
    if isinstance(v, dt.datetime):  # pandas timestamps too
        return v.date()
    if isinstance(v, dt.date):
        return v
    if isinstance(v, int | float):  # a date cell formatted as a number
        return dt.date(1899, 12, 30) + dt.timedelta(days=int(v)) if 30000 < v < 80000 else None
    try:
        got = pd.Timestamp(v)
        return None if got is pd.NaT else got.date()
    except (ValueError, TypeError, OverflowError):
        return None


def currency(v) -> str:
    """A currency code: "usd " is USD. Read once, where the tracker and the exports are loaded."""
    return cell_text(v).strip().upper()


def company_code(val) -> int | None:
    m = re.match(r"\s*(\d{4})", cell_text(val))
    return int(m.group(1)) if m else None


def odd_company(r: dict) -> str:
    """What is wrong with the Company cell of a row that is none of our companies'."""
    typed = cell_text(r.get("Company")).strip()
    says = f"says {typed}, which AP cannot use" if typed else "is blank"
    return f"The tracker's Company {says}."


STATUSES = ("Vendor Setup", "Pending", "Ready to Record", "Recorded", "N/A")


def odd_status(r: dict) -> str:
    """What is wrong with the Status cell, when it is none that the tracker's formula gives."""
    typed = r["_status"]
    return "" if typed in STATUSES else f"The tracker's Status says {typed}, which AP cannot use."


_NO_ANSWER = {  # what Excel shows for a formula that failed
    "#N/A", "#REF!", "#VALUE!", "#NAME?", "#DIV/0!", "#NUM!", "#NULL!", "#SPILL!", "#CALC!",
}  # fmt: skip


def is_nameless(r: dict) -> bool:
    """A total or a prefilled row: with no number and no vendor it is no invoice."""
    names = (cell_text(r.get(c)).strip() for c in ("Invoice #", "Vendor ID", "Vendor Name"))
    return not any(n and n not in _NO_ANSWER for n in names)


def dup_key_parts(key: str) -> tuple[str, str, int] | None:
    """(number, vendor, rows) of a duplicate's mark."""
    parts = key.split("|")
    if len(parts) == 4 and parts[2] == "DUP" and parts[3].isdigit():
        return parts[0], parts[1], int(parts[3])
    return None


def digits10(prefix: str, text: str) -> bool:
    return bool(re.fullmatch(prefix + r"\d{8}", str(text)))


def is_po(ref) -> bool:
    return digits10("45", ref)


def is_pr(ref) -> bool:
    return digits10("20", ref)


def unique(items) -> list:
    return list(dict.fromkeys(items))


# -- names --------------------
def norm_words(name) -> list[str]:
    s = re.sub(r"[^a-z0-9 ]", " ", cell_text(name).lower())
    return [w for w in s.split() if w not in _NAME_STOP]


@lru_cache(maxsize=50_000)
def same_vendor_name(a, b) -> bool:
    wa, wb = norm_words(a), norm_words(b)
    if not wa or not wb:
        return False
    if wa[0] in wb or wb[0] in wa:
        return True
    return difflib.SequenceMatcher(None, " ".join(wa), " ".join(wb)).ratio() >= 0.8


def same_person(a, b) -> bool:
    """The tracker's requestor against SAP's "Created By": the last names are alike."""
    if not a or not b:
        return False
    la, lb = str(a).split(",")[0].strip().split(), str(b).strip().split()
    if not la or not lb:
        return False
    return difflib.SequenceMatcher(None, la[-1].lower(), lb[-1].lower()).ratio() >= 0.75


def same_owner(a, b) -> bool:
    """The same last name, when one of the two is written with more or fewer first names."""
    wa = [w.lower() for w in str(a or "").split()]
    wb = [w.lower() for w in str(b or "").split()]
    return bool(wa and wb and (wa[-1] == wb[-1] or wa[-1] in wb or wb[-1] in wa))


def person(name: str) -> str:
    """'PRIYA NAIR' becomes 'Priya Nair'; names that already have lower case are kept."""
    words = (name or "").strip().split()
    return " ".join(w.title() if w.isupper() and len(w) > 1 else w for w in words)


def sap_user(v) -> str:
    """SAP writes 'NAME (USERID)'."""
    return cell_text(v).split("(")[0].strip()


# -- words in common --------------------
def desc_words(text) -> set[str]:
    return {w for w in re.findall(r"[a-z][a-z0-9]{3,}", str(text or "").lower())} - GENERIC


def desc_overlap(a, b) -> set[str]:
    return desc_words(a) & desc_words(b)


# -- references --------------------
def norm_ref(v) -> str:
    return re.sub(r"[^A-Z0-9]", "", cell_text(v).upper())


_LONG = [
    "January", "February", "March", "April", "May", "June", "July", "August", "September",
    "October", "November", "December",
]  # fmt: skip
MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]


def usage_month(text) -> int | None:
    """The month a period is about: 'November 1 - November 30', 'JUN 1 JUN 30 26', '10/23/2026'."""
    s = str(text or "").upper()
    for i, m in enumerate(MONTHS):
        if re.search(rf"(?<![A-Z]){m}", s):
            return i + 1
    hit = re.search(r"\b(\d{1,2})/\d{1,2}/\d{2,4}", s)
    return int(hit.group(1)) if hit else None


def month_words(period: str, around: dt.date | None) -> str:
    """'November 1 - November 30' of an invoice from December 2026 is 'November 2026'. A period
    that is not one whole month stays as it is written."""
    text = " ".join(str(period or "").split())
    one = r"([A-Za-z]{3,9})\.?\s+(\d{1,2})(?:,?\s+(\d{4}|\d{2}))?"
    m = re.fullmatch(rf"{one}\s*(?:-|–|to|through)?\s*{one}", text, re.I)
    day = r"(\d{1,2})/(\d{1,2})/(\d{2,4})"
    d = re.fullmatch(rf"{day}\s*(?:-|–|to)\s*{day}", text)
    if m:
        first, last = usage_month(m.group(1)), usage_month(m.group(4))
        days, year = (int(m.group(2)), int(m.group(5))), m.group(6) or m.group(3)
    elif d:
        first, last = int(d.group(1)), int(d.group(4))
        days, year = (int(d.group(2)), int(d.group(5))), d.group(6)
    else:
        return text
    if not first or first != last or not 1 <= first <= 12 or not (year or around):
        return text
    y = int(year) % 100 + 2000 if year else around.year - (first > around.month)
    if days != (1, calendar.monthrange(y, first)[1]):
        return text
    return f"{_LONG[first - 1]} {y}"
