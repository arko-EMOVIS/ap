"""Tracker rows that look like the same invoice entered twice (Arko, December 22, 2026: "app
should warn me about those"): a risk of paying it twice.

The same vendor and the same invoice number, however it was written: capitals, spaces, dashes and
leading zeros do not count. Different amounts are still reported, and said. An invoice and its
credit memo share a number on purpose, so rows are compared with rows of the same sign.
"""

from __future__ import annotations

import re
from collections import defaultdict

from ap.metrics import OPEN_STAGES
from ap.model import Duplicate, Invoice, Mark

# What people type where an invoice has no number of its own: the word alone, or with the month it
# is for ("LEASE-01-2020", "ELEC JUN 26"). A word with any other number is a real one ("INS-44210").
_WORDS = (
    r"(RENT|ELEC|ELECTRIC|ELECTRICITY|EXPENSES?|UTIL|UTILITY|UTILITIES|WATER|INTERNET|INS"
    r"|INSURANCE)"
)
_MONTH = r"(JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)[A-Z]*"
_DAY = r"(0?[1-9]|[12]\d|3[01])"
_NUMBER = r"(0?[1-9]|1[0-2])"
_YEAR = r"(20)?[1-3]\d"
_DATE = (
    rf"({_NUMBER}(\W*{_DAY})?\W*{_YEAR}|{_YEAR}\W*{_NUMBER}|{_YEAR}|{_NUMBER}"
    rf"|{_MONTH}(\W*{_DAY})?(\W*{_YEAR})?)"
)
GENERIC = re.compile(
    rf"\W*(({_WORDS}\W*)+({_DATE})?|{_DATE}\W*({_WORDS}\W*)+)\W*(CR)?\W*", re.I | re.ASCII
)


def plain_number(number: str) -> str:
    """The number without what people write differently; empty when it is not a real number."""
    if GENERIC.fullmatch(number.replace("_", "-")) or not re.search(r"[1-9]", number):
        return ""  # also blanks, "N/A", "TBD", "Expense"
    return re.sub(r"[\s\-\u2010-\u2015\u2212_]", "", number).casefold().lstrip("0")


def _vendor(i: Invoice) -> str:
    return i.vendor_id.strip() or " ".join(i.vendor.split()).casefold()


def _money(amount: float, currency: str) -> str:
    sign = {"USD": "$", "CAD": "CAD$"}.get(currency, f"{currency} ")
    return f"{sign}({-amount:,.2f})" if amount < 0 else f"{sign}{amount:,.2f}"


def _list(items: list[str]) -> str:
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}"


def _sentence(rows: list[Invoice], paid: int, is_open: bool) -> str:
    n = len(rows)
    every = "both" if n == 2 else f"all {n}"
    what = f"Rows {_list([str(r.row) for r in rows])} have the same vendor and invoice number"
    spellings = list(dict.fromkeys(r.number for r in rows))
    if len(spellings) > 1:
        what += f" (written {_list(spellings)})"
    amounts = list(dict.fromkeys(_money(r.amount, r.currency) for r in rows))
    if len(amounts) == 1:
        what += f" and the same amount, {amounts[0]}"
    else:
        what += f" but different amounts, {_list(amounts)}"
    if paid >= 2:
        who = every if paid == n else f"{paid} of them"
        return f"{what}; {who} have a payment date, so it may have been paid twice."
    if paid and is_open:
        return f"{what}; one is paid already, so check before paying the other."
    if is_open:
        return f"{what}; check before paying {every}."
    return f"{what}."


def find_duplicates(invoices: list[Invoice]) -> list[Duplicate]:
    """Open ones first, then the ones that may have been paid twice, in tracker order."""
    groups: dict[tuple[str, str], list[Invoice]] = defaultdict(list)
    for i in invoices:
        number = plain_number(i.number)
        if number and _vendor(i):
            groups[_vendor(i), number].append(i)
    out = []
    for (vendor, _), found in groups.items():
        invoiced = [i for i in found if i.amount >= 0]
        credits = [i for i in found if i.amount < 0]
        rows = [r for side in (invoiced, credits) if len(side) > 1 for r in side]
        if not rows:
            continue
        rows.sort(key=lambda r: r.row)
        paid = sum(r.payment_date is not None for r in rows)
        is_open = any(r.stage in OPEN_STAGES for r in rows)
        # the same key however the tracker is sorted
        number = min(r.number for r in rows)
        out.append(
            Duplicate(
                key=f"{number}|{vendor.replace('|', '/')}|DUP|{len(rows)}",
                vendor=rows[0].vendor,
                number=number,
                invoice_ids=[r.id for r in rows],
                open=is_open,
                paid_twice=paid >= 2,
                same_amount=len({(r.amount, r.currency) for r in rows}) == 1,
                detail=_sentence(rows, paid, is_open),
            )
        )
    order = {i.id: n for n, i in enumerate(invoices)}
    return sorted(out, key=lambda d: (not d.open, not d.paid_twice, order[d.invoice_ids[0]]))


def not_dismissed(found: list[Duplicate], marks: dict[str, Mark]) -> list[Duplicate]:
    """Without the ones a person said are not duplicates. The number of rows is in the key, so
    another row brings the warning back."""
    return [d for d in found if d.key not in marks or marks[d.key].status != "wrong"]
