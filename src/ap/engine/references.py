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
_CREDIT_WORD = r"CREDITS?|CRED|CR|CM|CN|C/M"
_CREDIT = re.compile(_CREDIT_WORD)
_CREDIT_BEFORE = re.compile(r"(?<![A-Z0-9])(?:CREDIT|CR|CM|CN)[\s\-#:]*$")
# words that say the number after them is not an invoice's; a line or item may have two of them
_OTHER_NUMBER = (
    r"(?:PO|PR|WBS|PROJECT|CONTRACT|ORDER|JOB|SO|DN|DELIVERY|SLIP|TICKET|BOL|POD|TRACKING|QTY)(?![A-Z])"
    r"[\s#:.\-]*[A-Z]*\d[\w\-/.]*"
    r"|(?:LINE|ITEM)(?![A-Z])[\s#:.\-]*\d[\w\-/.]*(?:\s+\d[\w\-/.]*)*"
)
# words that say that the GR is not, or no longer, for the number beside them
_NOT_FOR = re.compile(
    r"(?<![A-Z])(?:NOT|CANCEL\w*|CANCL\w*|REV|REVERS\w*|VOID\w*|WRONG|ERROR)(?![A-Z])"
)
_DATE = r"\d{1,2}/\d{1,2}(?:[/\s]\s*(?:20)?\d\d)?|\d{1,2}[.\-]\d{1,2}[.\-](?:20)?\d\d"
# what is no invoice number, wherever it stands: dates, amounts and percentages, other numbers
_NO_INVOICE = re.compile(
    rf"(?<![\w\-/.])(?:{_DATE}|\d+(?:\.\d+)?%|\$\s?[\d,]*\d(?:\.\d\d)?|[\d,]*\d?\.\d\d)(?![\w\-/.])"
    rf"|(?<![A-Z]){_OTHER_NUMBER}"
)
_NOT_A_NUMBER = re.compile(r"\d{1,2}[/.\-](\d{2}|20\d\d)|20\d\d[/.\-]\d{1,2}|(19|20)\d\d")
_SAP_NUMBER = re.compile(r"(45|20)\d{8}")  # a PO or PR


def _text(v) -> str:
    return re.sub("[\u00ad\u2010-\u2015\u2212]", "-", cell_text(v).upper())


def _blank(m: re.Match) -> str:
    before = m.string[: m.start()]  # "INV 480213.01" is a number, "1,250.75" an amount
    keep = re.fullmatch(r"\d+\.\d\d", m[0]) and re.search(rf"(?<![A-Z]){_NOISE}[\s#:.]*$", before)
    return m[0] if keep else " | "


@lru_cache(maxsize=50_000)
def _read(reference: str) -> str:
    """The part of a reference that may hold invoice numbers. Every question below is asked of
    this text, so that they agree."""
    ref = _text(reference)
    if _NOT_FOR.search(ref):
        return ""
    ref = re.sub(r"(?<=\d{4})/(?=\d{4})", ", ", _NO_INVOICE.sub(_blank, ref))  # two invoices
    return re.sub(rf"(?<=\d)[\s{_JOIN}(]*(?:{_CREDIT_WORD})(?![A-Z])\)?", "-CR ", ref)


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


def _is(reference: str, number: str) -> bool:
    """The whole reference is the invoice number: "SO-1234", also when it reads like another
    number or a date. "10/12/26" is not invoice 101226."""
    ref, mine = _text(reference).strip(), _text(number).strip()
    if re.fullmatch(_DATE, ref):
        return ref == mine
    ref, mine = (re.sub(r"(?<=\d)\s+(?=\d)", "|", x) for x in (ref, mine))  # "10 21" is not 1021
    return re.sub(r"[^A-Z0-9|]", "", ref) == re.sub(r"[^A-Z0-9|]", "", mine)


@lru_cache(maxsize=200_000)
def names(reference: str, number: str) -> bool:
    """The reference holds this invoice number as a whole."""
    want = plain(number)
    if len(norm_ref(number)) < 4 or len(want) < 3 or not re.search(r"\d", want):
        return False
    if _is(reference, number):
        return True
    ref = _read(reference)
    if re.fullmatch(r"20\d\d", want) and _MONTH_WORD.search(ref):
        return False  # "AUG 2026" is a month, not invoice 2026
    if want in numbers(reference):
        return True
    credit = re.fullmatch(r"(?:CR|CM|CN)?(\d.*|.*\d)(?:CR|CM|CN)", want) or re.fullmatch(
        r"(?:CR|CM|CN)(\d.*)", want
    )
    if credit and _found(ref, credit.group(1), credit=True):
        return True
    return _found(ref, want)


def _found(ref: str, want: str, credit: bool = False) -> bool:
    # signs may stand anywhere; a space only beside a letter, because "10 21" is not 1021
    spaced = re.compile(
        re.sub(
            r"(?<=\d)(?=\d)", rf"[{_JOIN}#]*", re.sub(r"(?<=[A-Z])|(?=[A-Z])", "~", want)
        ).replace("~", rf"[\s{_JOIN}#]*")
    )
    for m in re.finditer(rf"(?={spaced.pattern})", ref):
        before, after = ref[: m.start()], ref[spaced.match(ref, m.start()).end() :]
        is_credit = bool(_CREDIT_BEFORE.search(before) or _CREDIT.match(after.lstrip(f" ({_JOIN}")))
        # "48213-CR" and "CR 48213" are the credit memo, not the invoice
        if is_credit == credit and _starts_whole(before, want) and _ends_whole(after, credit):
            return True
    return False


def _starts_whole(before: str, want: str) -> bool:
    before = _CREDIT_BEFORE.sub("", before)
    if want[0].isdigit():
        before = re.sub(r"(?<!\d)0+$", "", before)
        if re.search(r"(?<![\w\-/.])\d{1,2}\s+$", before):
            return False  # "2 1001": which of them, or both, is not clear
    if not before or before[-1] in "#:":
        return True
    word = re.search(rf"([A-Z0-9]*)[{_JOIN}]*$", before).group(1)
    return not word or re.fullmatch(_NOISE, word) is not None


def _ends_whole(after: str, credit: bool) -> bool:
    if credit:
        return True
    if re.match(r"\s+\d{1,2}(?![\w\-/.])", after):
        return False  # "48213 2" may be 48213-2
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
    ref = _read(reference)
    says_invoice = bool(re.search(rf"(?<![A-Z]){_NOISE}(?![A-Z])", ref))
    ref = re.sub(r"(?<![A-Z])(CR|CM|CN|CREDIT)[\s#:]+(?=\d)", r"CR", ref)
    if re.search(r"(?<![\w\-/.])\d[\w\-/.]*\s+\d{1,2}(?![\w\-/.])", ref) or re.search(
        r"(?<![\w\-/.])\d{1,2}\s+\d", ref
    ):
        return ()  # "48213 2": one number or two is not clear
    out = []
    for word in re.split(r"[\s,;&+()#|]+", ref):
        text = re.sub(rf"(?<=\d)[{_JOIN}]+{_MONTH}$", "", _bare(word))
        code, digits = norm_ref(text), len(re.sub(r"\D", "", text))
        enough = digits >= 2 and len(code) >= 3 if says_invoice else digits >= 4
        mixed = len(code) >= 6 and digits >= 3 and re.search(r"\d[A-Z]+\d", code)
        if (
            (enough or mixed or re.fullmatch(r"[A-Z]+-\d{2,3}", text))
            and not _NOT_A_NUMBER.fullmatch(text)
            and not (_SAP_NUMBER.fullmatch(code) and not says_invoice)
            and not _MONTH_WORD.search(re.sub(r"\d", " ", text))
        ):
            out.append(_plain(text))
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
        if len(x) >= 4 and re.search(rf"(?!CR|CM|CN)[A-Z]0*{re.escape(x)}$", want):
            return False
    return True


@lru_cache(maxsize=200_000)
def unclear(reference: str, number: str) -> bool:
    """This number stands in the reference, but not clearly as the invoice's: "48213 2",
    "NOT 48213", "DN 48213". A match by amount is then not sure."""
    if names(reference, number) or numbers(reference):
        return False
    core = plain(number)
    return len(core) >= 3 and core in norm_ref(reference)


def is_credit_for(credit: str, number: str) -> bool:
    """The credit memo's number is the invoice's with something added: "48213-CR"."""
    mine = plain(number)
    return len(mine) >= 3 and (names(credit, number) or _found(_text(credit), mine, credit=True))


def credit_names(credit: str) -> bool:
    """The credit memo's number holds an invoice's number: "R-9000-CR", not "CM-1180"."""
    return bool(re.fullmatch(rf".*\d{{3,}}[\s{_JOIN}(]*(?:CR|CM|CN|CREDIT).*", _text(credit)))


# What people type where an invoice has no number of its own: the word alone, or with the month it
# is for ("LEASE-01-2020", "ELEC JUN 26"). A word with any other number is a real one ("INS-44210").
_WORDS = (
    r"(RENT|LEASE|ELEC|ELECTRIC|ELECTRICITY|EXPENSES?|UTIL|UTILITY|UTILITIES|WATER|INTERNET|INS"
    r"|INSURANCE)"
)
_YEAR = r"(20)?[1-3]\d"
_WHEN = (
    r"((0?[1-9]|1[0-2])(\W*(0?[1-9]|[12]\d|3[01]))?\W*"
    + _YEAR
    + r"|"
    + _YEAR
    + r"\W*(0?[1-9]|1[0-2])|"
    + _YEAR
    + r"|(0?[1-9]|1[0-2])"
    + r"|(JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)[A-Z]*(\W*(0?[1-9]|[12]\d|3[01]))?(\W*"
    + _YEAR
    + r")?)"
)
PLACEHOLDER = re.compile(
    rf"\W*(({_WORDS}\W*)+({_WHEN})?|{_WHEN}\W*({_WORDS}\W*)+)\W*(CR)?\W*", re.I | re.ASCII
)


def is_placeholder(number: str) -> bool:
    """Not a number of its own: blank, "N/A", "Expense", "LEASE-01-2020"."""
    return bool(PLACEHOLDER.fullmatch(number.replace("_", "-"))) or not re.search(r"[1-9]", number)
