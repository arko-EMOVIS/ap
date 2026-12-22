"""What a GR's reference says: which invoice it names.

People type it by hand in 16 characters: "INV# 48213", "2026-07-031", "4410, 4411", "LEASE-09-26",
"JUN 1 JUN 30 26", "Cancel GR". A number counts only as a whole, never as a part of another one.
"""

from __future__ import annotations

import re
from functools import lru_cache

from .util import cell_text, norm_ref

SAP_LENGTH = 16  # SAP cuts the reference here
_NOISE = r"(?:INVOICES?|INVS?|IMV|IN|NUMBER|NUM|NO|NR|REF|BILL)"
_JOIN = r"\-/._"
_MONTH = r"(?:JAN|FEB|MAR|APR|MAY|JUNE?|JULY?|AUG|SEPT?|OCT|NOV|DEC)[A-Z]*"
_MONTH_WORD = re.compile(rf"(?<![A-Z]){_MONTH}(?![A-Z])")
_CREDIT = re.compile(r"CR|CM|CN")
# words that say the number after them is not an invoice's
_OTHER_NUMBER = {
    "PO", "PR", "WBS", "PROJECT", "CONTRACT", "ORDER", "JOB", "SO", "LINE", "ITEM", "DN",
    "DELIVERY", "SLIP", "TICKET", "BOL", "POD", "TRACKING",
}  # fmt: skip
_NOT_A_NUMBER = re.compile(
    r"\d{1,2}[/.\-]\d{1,2}[/.\-](\d{2}|\d{4})"  # a date
    r"|\d{1,2}[/.\-](\d{2}|20\d\d)|20\d\d[/.\-]\d{1,2}"  # a month and year
    r"|(19|20)\d\d|\d+(\.\d+)?%|\$?\d*\.\d\d"  # a year, a percentage, an amount
)
_SAP_NUMBER = re.compile(r"(45|20)\d{8}")  # a PO or PR


def _text(v) -> str:
    return re.sub("[\u00ad\u2010-\u2015\u2212]", "-", cell_text(v).upper())


def _bare(text: str) -> str:
    """Without "INV#", "Invoice No." and the like in front."""
    text = text.strip(f" #:{_JOIN}")
    while m := re.match(rf"{_NOISE}(?=[^A-Z]|$)", text):
        text = text[m.end() :].strip(f" #:{_JOIN}")
    return text


def _plain(text: str) -> str:
    out = re.sub(r"^0+(?=\d)", "", norm_ref(text))
    # a month and year after a word: LEASE-09-26 is LEASE-09-2026
    return re.sub(r"(?<=[A-Z])(0[1-9]|1[0-2])([23]\d)$", r"\g<1>20\2", out)


@lru_cache(maxsize=50_000)
def plain(number: str) -> str:
    """An invoice number as it is compared: no "INV", signs or leading zeros."""
    return _plain(_bare(_text(number)) or _text(number))


@lru_cache(maxsize=200_000)
def names(reference: str, number: str) -> bool:
    """The reference holds this invoice number as a whole."""
    want = plain(number)
    if len(norm_ref(number)) < 4 or len(want) < 3 or not re.search(r"\d", want):
        return False
    ref = _text(reference)
    if re.fullmatch(r"20\d\d", want) and _MONTH_WORD.search(ref):
        return False  # "AUG 2026" is a month, not invoice 2026
    if want in numbers(reference):
        return True
    credit = re.fullmatch(r"(.*\d)(CR|CM|CN)", want)
    if credit and _found(ref, credit.group(1), credit=True):
        return True
    return _found(ref, want)


def _found(ref: str, want: str, credit: bool = False) -> bool:
    spaced = re.compile(r"[\s\-/._#]*".join(want))
    at = [m.start() for m in re.finditer(rf"(?={spaced.pattern})", ref)]
    return any(
        _starts_whole(ref[:i], want) and _ends_whole(ref[spaced.match(ref, i).end() :], credit)
        for i in at
    )


def _starts_whole(before: str, want: str) -> bool:
    if want[0].isdigit():
        before = re.sub(r"(?<!\d)0+$", "", before)
    if not before or before[-1] in "#:":
        return True
    word = re.search(rf"([A-Z0-9]*)[{_JOIN}]*$", before).group(1)
    return not word or re.fullmatch(_NOISE, word) is not None


def _ends_whole(after: str, credit: bool) -> bool:
    if _CREDIT.match(after.lstrip(f" ({_JOIN}")):
        return credit  # "48213-CR" is the credit memo, not the invoice
    if credit:
        return False
    joined = re.match(rf"([{_JOIN}]*)([A-Z0-9]+)", after)
    if not joined:
        return True
    if joined.group(2)[0].isdigit():
        return False  # "24-1001-2" is another number
    # right after the number, with no sign between, only a month is a word of its own
    return bool(joined.group(1)) or re.match(_MONTH, joined.group(2)) is not None


@lru_cache(maxsize=50_000)
def numbers(reference: str) -> tuple[str, ...]:
    """The invoice numbers a reference clearly holds, compared like ``plain``."""
    ref = _text(reference)
    says_invoice = bool(re.search(rf"(?<![A-Z]){_NOISE}(?![A-Z])", ref))
    out, before = [], ""
    for word in re.split(r"[\s,;&+()#]+", ref):
        text = re.sub(rf"(?<=\d)[{_JOIN}]+{_MONTH}$", "", _bare(word))
        code, digits = norm_ref(text), len(re.sub(r"\D", "", text))
        enough = digits >= 2 and len(code) >= 3 if says_invoice else digits >= 4
        mixed = len(code) >= 6 and digits >= 3 and re.search(r"\d[A-Z]+\d", code)
        if (
            (enough or mixed or re.fullmatch(r"[A-Z]+-\d{2,3}", text))
            and before not in _OTHER_NUMBER
            and not _NOT_A_NUMBER.fullmatch(text)
            and not (_SAP_NUMBER.fullmatch(code) and not says_invoice)
            and not _MONTH_WORD.search(re.sub(r"\d", " ", text))
        ):
            out.append(_plain(text))
        before = norm_ref(word) or before
    whole = _bare(ref)
    if len(out) == 1 and not says_invoice and re.fullmatch(r"[A-Z\-]+\s[A-Z\-]*[\d\-]+", whole):
        out = [_plain(whole)]  # "ORC-WK 26-014"
    return tuple(out)


@lru_cache(maxsize=200_000)
def names_another(reference: str, number: str) -> bool:
    """The reference clearly names an invoice, and it is not this one."""
    found = numbers(reference)
    if not found or names(reference, number):
        return False
    want = plain(number)
    parts = {_plain(x) for x in re.split(rf"[\s{_JOIN}#]+|(?<=[A-Z])(?=\d)", _text(number))}
    cut = len(_text(reference)) >= SAP_LENGTH
    for x in found:  # a part of this number, or one SAP cut off, may still be this one
        if x in parts or (len(x) >= 5 and cut and want.startswith(x)):
            return False
        if len(x) >= 4 and re.search(rf"[A-Z]0*{re.escape(x)}$", want):
            return False
    return True


def is_credit_for(credit: str, number: str) -> bool:
    """The credit memo's number is the invoice's with something added: "48213-CR"."""
    mine = plain(number)
    return len(mine) >= 3 and (names(credit, number) or _found(_text(credit), mine, credit=True))
