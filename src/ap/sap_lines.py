"""The lines a person copies from SAP: invoice numbers and payment numbers, any company.

    5599000412<TAB>RE<TAB>12/21/2026<TAB>Harbor Telecom Inv. HT-90150<TAB>1,962.40-
    1599000077<TAB>12/18/2026<TAB>899.00-<TAB>Payment to Harbor Telecom

Same reading as the ``apply-sap-number`` skill. A line that fits neither is handed back as it is,
never half understood.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

DAY = r"(\d{1,2})/(\d{1,2})/(\d{4})"
RECORDED = re.compile(
    rf"^(?:\d{{1,2}}/\d{{1,2}}/\d{{4}}\s+)?(\d{{10}})\s+([A-Z]{{2}})\s+{DAY}\s+"
    r"(.+)\s+(?:Inv(?:\.\s*|\s+)|Cr\.\s*)(.+?)$",  # "Cr." is a credit memo
    re.I,
)
PAID = re.compile(
    rf"^(15\d{{8}})\s+(?:[A-Z]{{2}}\s+)?{DAY}\s+-?\$?([\d,]+\.\d{{2}})-?\s+(?:([A-Z]{{3}})\s+)?"
    r"Payment to\s+(.+?)$",
    re.I,
)
AMOUNT = re.compile(r"(?:\t\s*|\s{2,})-?\$?\s*([\d,]+\.\d{2})-?(?:\s+([A-Z]{3}))?\s*$")
NUMBER = re.compile(r"^(?:\d{1,2}/\d{1,2}/\d{4}\s+)?(55\d{8})\b")
HEADER = re.compile(
    r"document|doc\.?\s*no|docno|type|date|text|amount|reference|vendor|supplier|assignment", re.I
)


@dataclass(frozen=True)
class RecordedLine:
    number: str
    day: date | None
    vendor: str
    invoice: str
    amount: float | None = None
    currency: str = ""
    raw: str = ""  # only its SAP number could be read: a person says which PDF it is for


@dataclass(frozen=True)
class PaidLine:
    number: str
    day: date
    vendor: str
    amount: float
    currency: str = ""


def _day(month: str, day: str, year: str) -> date | None:
    try:
        return date(int(year), int(month), int(day))
    except ValueError:
        return None


def _money(text: str) -> float:
    return float(text.replace(",", ""))


def read_line(line: str) -> RecordedLine | PaidLine | None:
    text = line.replace("\u00a0", " ").strip()
    if m := PAID.match(text):
        when = _day(m[2], m[3], m[4])
        if when is None:
            return None
        return PaidLine(m[1], when, m[7].strip(), _money(m[5]), (m[6] or "").upper())
    amount, currency = None, ""
    if a := AMOUNT.search(text):
        currency = (a[2] or "").upper()
        amount, text = _money(a[1]), text[: a.start()].rstrip()
    m = RECORDED.match(text)
    # a payment's number (15…) is never an invoice's
    if not m or m[1].startswith("15"):
        return None
    when = _day(m[3], m[4], m[5])
    if when is None:
        return None
    return RecordedLine(m[1], when, m[6].strip(), m[7].strip(), amount, currency)


def number_only(line: str) -> RecordedLine | None:
    """A line with a SAP invoice number, whatever else it says."""
    m = NUMBER.match(line.strip())
    return RecordedLine(m[1], None, "", "", raw=line.strip()) if m else None


def read_lines(text: str) -> tuple[list[RecordedLine | PaidLine], list[str]]:
    """What could be read, in order, and the lines that could not."""
    found: list[RecordedLine | PaidLine] = []
    unread: list[str] = []
    for line in text.lstrip("\ufeff").splitlines():
        if not line.strip() or (not re.search(r"\d", line) and HEADER.search(line)):
            continue
        one = read_line(line)
        if one is None:
            unread.append(" ".join(line.split())[:200])
        else:
            found.append(one)
    return found, unread
