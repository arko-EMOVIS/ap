"""What an invoice's PDF prints: numbers, dates, totals and names beside their labels, with their
place on the page. Nothing here knows the tracker or SAP, so it is read once and kept.

A labelled value counts and a loose number never does. The value stands after its label on the same
line, or right under it. Where one can be read in two ways, both are kept.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import date

from ap.new_invoice_model import Box, Hit, Line, Printed
from ap.taxes import AMOUNT, SCAN, amounts_of, find, gap, labels_in, plain, rows_of

log = logging.getLogger(__name__)

PAGES = 30  # as in ap.tax_review: of a longer PDF the first 25 and the last 5
LINES = 150  # of a page, kept to find a vendor's name in

# -- values ----------------------------------------------------------------------------------------
_MONTHS = (
    r"jan(?:uary|vier|v)?", r"feb(?:ruary)?|fev(?:rier|r)?", r"mar(?:ch|s)?",
    r"apr(?:il)?|avr(?:il)?", r"may|mai", r"june?|juin", r"july?|juil(?:let)?",
    r"aug(?:ust)?|aout", r"sept?(?:ember|embre)?", r"oct(?:ober|obre)?", r"nov(?:ember|embre)?",
    r"dec(?:ember|embre)?",
)  # fmt: skip
_MONTH = "|".join(_MONTHS)
_NTH, _YEAR = r"(?:st|nd|rd|th|er)?", r"(?:20\d\d|\d\d)(?!\d)"
DATE = re.compile(
    rf"(?<![\w/.\-])(?:(?:mon|tues?|wed(?:nes)?|thu(?:rs)?|fri|sat(?:ur)?|sun)(?:day)?,? )?(?:"
    rf"(?P<m1>{_MONTH})\.?[ \-]?(?P<d1>\d\d?){_NTH},?[ \-]+(?P<y1>{_YEAR})"
    rf"|(?P<d2>\d\d?){_NTH}[ \-]?(?:de )?(?P<m2>{_MONTH})\.?,?[ \-]?(?P<y2>{_YEAR})"
    r"|(?P<y3>20\d\d)(?P<s3>[\-/.])(?P<m3>\d\d?)(?P=s3)(?P<d3>\d\d?)"
    r"|(?P<a>\d\d?)(?P<s>[\-/.])(?P<b>\d\d?)(?P=s)(?P<y>20\d\d|\d\d)"
    r")(?![\w/\-])"
)
_CODES = (
    ("USD", r"usd|us ?\$|\$ ?us|u\.?s\.? (?:dollars|funds|currency)"),
    ("CAD", r"cad|cdn|(?:cad?|cdn|c) ?\$|\$ ?(?:cad?|cdn)|canadian (?:dollars|funds|currency)"
            r"|dollars canadiens"),
    ("EUR", r"eur|euros?|€"),
    ("GBP", r"gbp|£"),
)  # fmt: skip
_CODE = re.compile("|".join(f"(?P<{c}>(?<![a-z])(?:{x})(?![a-z]))" for c, x in _CODES))
_MONEY = rf"(?:(?:{'|'.join(x for _, x in _CODES)}) ?\$?|\$)"
_TOKEN = r"(?:inv[ \-]?)?#?[a-z0-9][a-z0-9\-/._]*"
_LETTERS = r"(?!(?:po|pr|no|of|page|date|net|due|usd|cad)(?![a-z]))[a-z]{1,4}"  # "HF 0990"
_SAP = re.compile(r"(?<![\w\-/.])((?:45|20)\d{8})(?!\w|[\-/.]\d{3})")

# -- labels ----------------------------------------------------------------------------------------
_NO = r"(?:number|no\.?(?![a-z])|num(?:ero)?\.?(?![a-z])|nbr\.?|#|n°|id(?![a-z]))"
_CREDIT = r"(?:credit (?:memo(?:randum)?|note)|note de credit|avoir)"
_INVOICE = r"(?:inv(?:oice)?\.?|facture|bill)"
_CREDIT_NO = re.compile(rf"(?<![a-z]){_CREDIT} ?{_NO}")
_NUMBER = re.compile(
    rf"(?<![a-z]){_INVOICE} ?{_NO}|(?<![a-z])(?:numero|no\.?|n°|#) ?(?:de )?(?:la )?facture"
)
_HEADED = re.compile(rf"(?:{_INVOICE}|{_CREDIT}) ?[:#\-]? ?(?={_TOKEN}$)")
_IN_TEXT = re.compile(rf"(?<![a-z])(?:{_INVOICE}|{_CREDIT}) ?[:#]? ?(?=[a-z]*[#\-]?\d)")
# before the number of another invoice than this one
_ANOTHER = re.compile(
    r"(?:orig(?:inal|\.)?|ref(?:erence|\.)?|related|appl(?:ies|ied) to|against|previous|prior|last"
    r"|corrected|credited) ?[:#]? ?$"
)
_DATED = re.compile(
    rf"(?<![a-z])(?:(?:{_INVOICE}|billing|issued?|facturation|{_CREDIT}) ?dated?"
    r"|date (?:of )?(?:the )?(?:invoice|issued?)|date de (?:la )?(?:facture|facturation)"
    r"|date d'emission|issued on)(?![a-z])"
)
_DATE_ONLY = re.compile(r"(?:^|(?<=  ))date(?![a-z])")
_OWN = (  # what this invoice alone comes to, whatever was open before it
    r"(?:invoice|credit(?: memo| note)?) (?:total|amount)"
    r"|total (?:for this |de la |de cette )?(?:invoice|facture)|(?:total )?(?:current|new) charges"
)
_BALANCE = (
    r"(?:new |account |outstanding |remaining )?balance(?: due| owing)?|(?:nouveau )?solde(?: du)?"
)
_DUE = (
    r"(?:total |amount )(?:amount )?(?:now )?(?:due|payable|owed|owing)|payment due"
    r"|total (?:a payer|du)|montant (?:du|a payer)|net a payer|(?:please )?pay this amount"
)
_ALL = (
    r"grand total|total (?:amount|general)|montant total"
    r"|total ?\(?(?:incl|with|avec|ttc|tax(?:es)? (?:incl|compris))[^\d\n$:]{0,25}"
)
_TOTALS = tuple(
    (kind, re.compile(rf"(?<![a-z])(?:{x})(?![a-z])"))
    for kind, x in (("own", _OWN), ("balance", _BALANCE), ("due", _DUE), ("all", _ALL),
                    ("total", "total"))
)  # fmt: skip
_BEFORE = re.compile(  # with one of these, what is due is not only this invoice
    r"(?<![a-z])(?:previous|prior|opening|past due|balance forward|brought forward|overdue"
    r"|solde (?:anterieur|precedent))"
)
_PAID = re.compile(
    r"(?<![a-z])(?:payments?(?! ?(?:due|terms|amount))|amount paid|paid to date|deposit(?! ?slip)"
    r"|less (?:retainer|paid)|credits? applied|paiements?|acompte)(?![a-z])"
)
_PO = re.compile(
    r"(?<![a-z])(?:p\.? ?o\.?(?![a-z])(?! ?box)|purchase order|(?:customer|your|client) ref"
    r"|order|commande|p\.?r\.?(?![a-z])|requisition)"
)
_PO_NO = re.compile(
    r"(?<![a-z])(?:p\.? ?o\.?(?![a-z])(?! ?box)|purchase order|bon de commande)"
    r"(?: ?(?:number|no\.?|num\.?|#|n°))?(?= ?:? {0,9}#?[a-z\-]*\d)"
)
_ASKED = re.compile(
    r"(?<![a-z])(?:requested by|requestor|requester|requisitioner|ordered by|buyer"
    r"|(?P<attn>attn|attention))(?![a-z]) ?[:.]? *"
)
_ABOUT = re.compile(r"(?:^|(?<=  ))(?:re|subject|objet|regarding|description|project|projet) ?: *")
_PAYEE = re.compile(
    r"(?<![a-z])(?:remit(?:tance)?(?: payments?)? to|(?:checks? |cheques? )?payable to"
    r"|pay to(?: the order of)?|payer a l'ordre de|beneficiary(?: name)?|vendor(?: name)?"
    r"|supplier(?: name)?|fournisseur)(?![a-z]) ?:? *"
)
_LEGAL = re.compile(
    r"(?<![a-z])(?:inc|llc|llp|ltd|ltee|limited|corp|corporation|gmbh)\.?(?= *$|,| -)"
)
_NOT_A_NAME = re.compile(
    rf"(?<![a-z])(?:{_INVOICE}|{_CREDIT}|statement|page|date|total|amount|sold to|ship to"
    r"|attn|attention|tel|phone|fax|www|terms|due|description|quantity|qty|purchase order)(?![a-z])"
    r"|@|\d{5}"
)
_IS_INVOICE = re.compile(
    r"(?:tax |sales |commercial |original )?(?:invoice|facture|bill)(?: / .*)?"
)
_IS_CREDIT = re.compile(rf"(?:\w+ )?{_CREDIT}(?: ?[:#\-]? ?{_TOKEN}| ?{_NO}.*)?")
_IS_OTHER = re.compile(
    r"(?:account |monthly )?statement(?: of (?:account|work))?|packing (?:slip|list)|remittance"
    r"(?: advice)?|delivery (?:note|slip|receipt)|(?:sales )?(?:quote|quotation|estimate)|receipt"
    r"|purchase order|time ?sheets?|pro[ \-]?forma(?: invoice)?|(?:form )?w-?9|certificate of .*"
    r"|releve de compte|etat de compte|soumission|bon de (?:commande|livraison)|recu"
)


# -- a page's lines --------------------------------------------------------------------------------
def _find_text(text: str) -> str:
    return plain(text).replace("’", "'").replace("\n", " ")


class _Row:
    """One line: ``plain`` for finding, the words for what is really printed and where."""

    def __init__(self, words: list[tuple], page: int, wide: float, high: float) -> None:
        self.words, self.page, self.wide, self.high = words, page, wide, high
        self.at: list[tuple[int, str]] = []
        self.text = self.plain = ""
        for n, w in enumerate(words):
            between = gap(words[n - 1], w) if n else ""
            self.text += between + w[4]
            self.plain += between
            self.at.append((len(self.plain), found := _find_text(w[4])))
            self.plain += found
        self.top = min(w[1] for w in words)
        self.bottom = max(w[3] for w in words)

    def _parts(self, a: int, b: int) -> list[tuple]:
        """The words, or the parts of them, from ``a`` to ``b``: left, right, word, text."""
        out = []
        for w, (at, text) in zip(self.words, self.at, strict=True):
            size = len(text)
            low, high = max(a - at, 0), min(b - at, size)
            if low < high:
                one = (w[2] - w[0]) / size
                printed = w[4][low:high] if size == len(w[4]) else w[4]
                out.append((w[0] + one * low, w[0] + one * high, w, printed))
        return out

    def span(self, a: int, b: int) -> tuple[float, float]:
        parts = self._parts(a, b)
        return min(p[0] for p in parts), max(p[1] for p in parts)

    def raw(self, a: int, b: int) -> str:
        return " ".join(p[3] for p in self._parts(a, b))

    def box(self, a: int, b: int) -> Box:
        parts = self._parts(a, b)

        def part(x: float, of: float) -> float:
            return round(min(max(x / of, 0.0), 1.0), 4)

        return Box(
            page=self.page,
            left=part(min(p[0] for p in parts), self.wide),
            top=part(min(p[2][1] for p in parts), self.high),
            right=part(max(p[1] for p in parts), self.wide),
            bottom=part(max(p[2][3] for p in parts), self.high),
        )

    def cells(self) -> list[tuple[int, int]]:
        """Where each column starts and ends."""
        out, a = [], 0
        for m in re.finditer(r" {2,}", self.plain):
            out.append((a, m.start()))
            a = m.end()
        return [*out, (a, len(self.plain))]

    def cell_end(self, at: int) -> int:
        return next((b for a, b in self.cells() if at <= b), len(self.plain))

    def kept(self) -> Line:
        words, at = [], 0
        for n, w in enumerate(self.words):
            at += len(gap(self.words[n - 1], w)) if n else 0
            words.append((at, round(w[0] / self.wide, 4), round(w[2] / self.wide, 4)))
            at += len(w[4])
        return Line(text=self.text, page=self.page, top=round(self.top / self.high, 4),
                    bottom=round(self.bottom / self.high, 4), words=words)  # fmt: skip


@dataclass
class _Place:
    row: _Row
    a: int
    b: int

    @property
    def plain(self) -> str:
        return self.row.plain[self.a : self.b]

    @property
    def printed(self) -> str:
        return " ".join(self.row.raw(self.a, self.b).split()).strip(" :,;-")

    def part(self, m: re.Match, group: int = 0) -> _Place:
        return _Place(self.row, self.a + m.start(group), self.a + m.end(group))

    def hit(self, values: list, rank: int = 0) -> Hit:
        return Hit(values=values, rank=rank, box=self.row.box(self.a, self.b))


def _under(rows: list[_Row], n: int, a: int, b: int) -> _Place | None:
    """The cell right under a label that has nothing after it in its own column."""
    row = rows[n]
    if row.plain[b : row.cell_end(b)].strip(" :.#"):
        return None
    left, right = row.span(a, b)
    for below in rows[n + 1 : n + 4]:
        if below.page != row.page or below.top - row.bottom > 1.8 * (row.bottom - row.top):
            return None
        best, most = None, 0.0
        for start, stop in below.cells():
            low, high = below.span(start, stop)
            shared = min(right, high) - max(left, low)
            if shared > most:
                best, most = _Place(below, start, stop), shared
        if best:
            return best
    return None


# -- one kind of value each ------------------------------------------------------------------------
def dates_in(m: re.Match) -> list[date]:
    """The days one printed date can be: "12/1/2026" is two, with the month first and second."""

    def made(y: str, month: str | int, d: str) -> list[date]:
        try:
            out = date(int(y) % 100 + 2000, int(month), int(d))
        except ValueError:
            return []
        return [out] if out.year >= 2010 else []

    def month(text: str) -> int:
        return next(n for n, x in enumerate(_MONTHS, 1) if re.fullmatch(x, text))

    if m["m1"]:
        return made(m["y1"], month(m["m1"]), m["d1"])
    if m["m2"]:
        return made(m["y2"], month(m["m2"]), m["d2"])
    if m["y3"]:
        return made(m["y3"], m["m3"], m["d3"])
    out = made(m["y"], m["b"], m["a"])
    if m["s"] != ".":  # with dots the day comes first
        out = made(m["y"], m["a"], m["b"]) + out
    if len(m["y"]) == 2 and int(m["a"]) > 20:
        out += made(m["a"], m["b"], m["y"])
    return list(dict.fromkeys(out))


def _month_first(rows: list[_Row]) -> bool | None:
    """How this PDF writes its dates, when one of them can be read in one way only."""
    first = second = False
    for row in rows:
        for m in DATE.finditer(row.plain):
            if m["a"] and m["s"] != "." and len(m["y"]) == 4:
                first = first or int(m["a"]) <= 12 < int(m["b"]) <= 31
                second = second or int(m["b"]) <= 12 < int(m["a"]) <= 31
    return first if first != second else None


def _date(place: _Place, whole: bool, month_first: bool | None) -> Hit | None:
    lead = re.match(r"[ :.#\-]*", place.plain).end()
    m = DATE.match(place.plain, lead)
    if not m or (whole and place.plain[m.end() :].strip()):
        return None
    days = dates_in(m)
    if len(days) == 2 and month_first is not None and len(m["y"] or "") == 4:
        days = days[:1] if month_first else days[1:]
    return place.part(m).hit([d.isoformat() for d in days]) if days else None


def _number(place: _Place, whole: bool) -> Hit | None:
    """An invoice number, as printed. It has a digit, and is no date and no amount."""
    text = place.plain
    lead = re.match(r"[ :.#\-]*", text).end()
    m = re.compile(rf"(?:{_LETTERS} (?=\d))?{_TOKEN}").match(text, lead)
    if m and " " in m[0] and not place.row.raw(place.a + lead, place.a + m.end()).isupper():
        m = re.compile(_TOKEN).match(text, lead)
    if not m or not re.search(r"\d", m[0]) or DATE.match(text, lead) or AMOUNT.match(text, lead):
        return None
    row, a = place.row, place.a + lead
    end = lead + len(m[0].rstrip("-/._"))
    values = [row.raw(a, place.a + end)]
    b = place.a + end
    more = re.match(r" ([a-z\-/]*\d[a-z0-9\-/]*)(?= |$)", text[end:])
    if more and not DATE.match(text, end + 1) and not AMOUNT.match(text, end + 1):
        end += more.end()
        values.append(row.raw(a, place.a + end))  # "2026 0045": one number, or two
    if whole and text[end:].strip(" .,;:"):
        return None
    return Hit(values=values, box=row.box(a, b))


def _amounts(place: _Place, words: bool, whole: bool) -> list[tuple[_Place, list[float]]]:
    """The amounts after a label, with the ways each can be read. ``words``: a few words may stand
    between, as in "due by June 1"."""
    out, end, text = [], 0, place.plain
    sign = rf"{_MONEY}|[\s:.=()\-\u2212]|cr(?![a-z])"
    for m in AMOUNT.finditer(text):
        between = text[end : m.start()]
        if not out and words:
            if re.search(r"\d", DATE.sub("", between)) or len(between) > 45:
                break
        elif re.sub(sign, "", between):
            break
        minus = re.search(rf"[\-\u2212(]{_MONEY}?$|\$[\-\u2212(]$", text[: m.start()]) or re.match(
            r"[\-\u2212]| ?cr(?![a-z])", text[m.end() :]
        )
        ways = amounts_of(m[0])[::-1]
        if m[0][-3] == ",":  # then a space can only be for the thousands
            ways = ways[:1]
        out.append((place.part(m), [-v if minus else v for v in ways]))
        end = m.end()
    if whole and (len(out) != 1 or re.sub(sign, "", text[end:])):
        return []
    return out


# -- the whole text --------------------------------------------------------------------------------
class _Reading:
    def __init__(self, rows: list[_Row]) -> None:
        self.rows, self.out = rows, Printed()
        self.month_first = _month_first(rows)

        def says(label: re.Pattern) -> bool:
            lines = [r.plain for r in rows if label.search(r.plain)]
            return any(any(amounts_of(m[0])) for x in lines for m in AMOUNT.finditer(x))

        self.before, self.paid = says(_BEFORE), says(_PAID)

    def read(self) -> Printed:
        for n, row in enumerate(self.rows):
            self.number(n, row)
            self.date(n, row)
            self.total(n, row)
            self.currency(row)
            self.refs(n, row)
            self.words(n, row)
        self.kind()
        self.names()
        return self.out

    def _after(self, n: int, row: _Row, m: re.Match) -> tuple[_Place, _Place | None]:
        return _Place(row, m.end(), len(row.plain)), _under(self.rows, n, m.start(), m.end())

    def number(self, n: int, row: _Row) -> None:
        found = False
        for label, rank in ((_CREDIT_NO, -1), (_NUMBER, 0)):
            for m in label.finditer(row.plain):
                if _ANOTHER.search(row.plain[: m.start()]):
                    found = True
                    continue
                beside, under = self._after(n, row, m)
                hit = _number(beside, False) or (under and _number(under, True))
                if hit:
                    found, hit.rank = True, rank
                    self.out.numbers.append(hit)
        for a, b in () if found else row.cells():
            text = row.plain[a:b]
            m = _HEADED.match(text)
            hit = _number(_Place(row, a + m.end(), b), True) if m else None
            rank = 1
            if not hit and (m := _IN_TEXT.search(text)) and not _ANOTHER.search(text[: m.start()]):
                hit, rank = _number(_Place(row, a + m.end(), b), False), 2
            said = str(hit.values[0]) if hit else ""
            if len(re.sub(r"\D", "", said)) >= 3 and not re.fullmatch(r"20\d\d", said):
                hit.rank = rank
                self.out.numbers.append(hit)

    def date(self, n: int, row: _Row) -> None:
        for label, rank in ((_DATED, 0), (_DATE_ONLY, 1)):
            for m in label.finditer(row.plain):
                beside, under = self._after(n, row, m)
                hit = _date(beside, False, self.month_first)
                # under "Date" alone can be the first line of a table of services
                if not hit and under and (rank == 0 or _NUMBER.search(row.plain)):
                    hit = _date(under, True, self.month_first)
                if hit:
                    hit.rank = rank
                    self.out.dates.append(hit)

    def total(self, n: int, row: _Row) -> None:
        taken: list[tuple[int, int]] = []
        for kind, label in _TOTALS:
            for m in label.finditer(row.plain):
                a, b = m.span()
                if any(a < y and x < b for x, y in taken):
                    continue
                if re.search(r"(?:sub|sous)[ \-]?$", row.plain[:a]):
                    continue
                if _BEFORE.search(row.plain) and kind != "own":
                    continue
                beside, under = self._after(n, row, m)
                found = _amounts(beside, kind != "total", False)
                if not found and under and kind != "total":  # "Total" can head a column
                    found = _amounts(under, False, True)
                if not found:
                    continue
                taken.append((a, b))
                unsure = (
                    kind == "balance" or (self.before and kind != "own")
                    or (self.paid and kind == "due")
                )  # fmt: skip
                self.out.totals += [p.hit(ways, 2 if unsure else 0) for p, ways in found]

    def currency(self, row: _Row) -> None:
        if re.search(r"exchange|taux|conversion| = ", row.plain):
            return
        said = re.search(r"currency|devise|amounts|funds|montants|total", row.plain)
        rank = 0 if said or AMOUNT.search(row.plain) else 2
        for m in _CODE.finditer(row.plain):
            self.out.currencies.append(
                _Place(row, m.start(), m.end()).hit([str(m.lastgroup)], rank)
            )

    def refs(self, n: int, row: _Row) -> None:
        for m in _PO.finditer(row.plain):
            under = _under(self.rows, n, m.start(), row.cell_end(m.end()))
            for x in _SAP.finditer(under.plain) if under else ():
                self.out.refs.append(under.part(x).hit([x[1]]))
        for m in _SAP.finditer(row.plain):
            labelled = _PO.search(row.plain[max(0, m.start() - 60) : m.start()])
            place = _Place(row, m.start(), m.end())
            self.out.refs.append(place.hit([m[1]], 0 if labelled else 2))
        for m in _PO_NO.finditer(row.plain):
            hit = _number(_Place(row, m.end(), len(row.plain)), False)
            if hit and not _SAP.fullmatch(str(hit.values[0])):
                self.out.other_pos.append(hit)

    def words(self, n: int, row: _Row) -> None:
        def text(m: re.Match) -> _Place | None:
            """The words after a label, or under it."""
            place = _Place(row, m.end(), row.cell_end(m.end()))
            if place.a >= place.b:
                place = _under(self.rows, n, m.start(), m.start() + len(m[0].rstrip()))
            return place if place and len(re.findall(r"[a-z]", place.plain)) > 2 else None

        for m in _ASKED.finditer(row.plain):
            if place := text(m):
                hit = place.hit([place.printed[:100]], 2 if m["attn"] else 0)
                self.out.requestors.append(hit)
        if (m := _ABOUT.search(row.plain)) and m.end() < row.cell_end(m.end()):
            place = text(m)
            if place:
                self.out.descriptions.append(place.hit([place.printed[:200]]))
        for m in _PAYEE.finditer(row.plain):
            place = text(m)
            if place and len(place.plain) <= 80 and not _NOT_A_NAME.search(place.plain):
                self.out.payees.append(place.hit([place.printed]))

    def kind(self) -> None:
        out = self.out
        cells = [r.plain[a:b].strip(" :*") for r in self.rows if r.page == 1 for a, b in r.cells()]
        if any(x.rank < 0 for x in out.numbers):  # the credit memo's own number, not the invoice's
            out.credit, out.numbers = True, [x for x in out.numbers if x.rank < 0]
            for x in out.numbers:
                x.rank = 0
        out.credit = out.credit or any(_IS_CREDIT.fullmatch(c) for c in cells)
        out.invoice = any(_IS_INVOICE.fullmatch(c) for c in cells)
        titled = out.invoice or out.credit
        text = "\n".join(r.plain for r in self.rows)
        if "goods receipt" in text and "total amount to be invoiced" in text:
            out.kind = "goods_receipt"
        elif any(_IS_OTHER.fullmatch(c) for c in cells) and not titled:
            out.kind = "other"
        elif out.totals and (titled or any(x.rank < 2 for x in out.numbers)):
            out.kind = "invoice"

    def names(self) -> None:
        """After the labelled ones: a line with "Inc." or the like, then the largest at the top."""
        cells = [_Place(r, a, b) for r in self.rows if r.page == 1 for a, b in r.cells()]
        cells = [c for c in cells if 2 < len(c.plain) <= 60 and re.search(r"[a-z]{2}", c.plain)
                 and not _NOT_A_NAME.search(c.plain)]  # fmt: skip
        found = [c for c in cells if _LEGAL.search(c.plain)][:5]
        if top := [c for c in cells if c.row.top < c.row.high / 3]:
            found.append(max(top, key=lambda c: c.row.bottom - c.row.top))
        self.out.payees += [c.hit([c.printed], 1) for c in found]


def _spots(rows: list[_Row], amounts: dict[str, list[list[float]]]) -> dict[str, Box]:
    """Where the amount of each tax is, the ones beside its own label first."""
    beside: dict[str, Box] = {}
    anywhere: dict[float, Box] = {}
    for row in rows:
        kinds = {kind for kind, _, _ in labels_in(row.plain)}
        for m in AMOUNT.finditer(row.plain):
            box = row.box(m.start(), m.end())
            for value in amounts_of(m[0]):
                anywhere.setdefault(value, box)
                for kind in kinds:
                    beside.setdefault(f"{kind}|{value:.2f}", box)
    out = {}
    for kind, places in amounts.items():
        for value in sorted({v for p in places for v in p}):
            key = f"{kind}|{value:.2f}"
            if box := beside.get(key) or anywhere.get(value):
                out[key] = box
    return out


def read_pages(pages: list[tuple[int, list[tuple], float, float]], count: int) -> Printed:
    """``pages``: number, words (x0, y0, x1, y1, text) as they are seen, width and height."""
    rows, empty = [], []
    for number, words, wide, high in pages:
        words = [w for w in words if w[4].strip()]
        if sum(c.isalnum() for w in words for c in w[4]) < SCAN:
            empty.append(number)
        rows += [_Row(r, number, wide, high) for r in rows_of(words)]
    out = _Reading(rows).read()
    found = find("\n".join(r.text for r in rows))
    out.pages, out.without_text = count, empty
    out.taxes, out.spots = found.as_json(), _spots(rows, found.amounts)
    for page in sorted({1, count}):
        out.lines += [r.kept() for r in rows if r.page == page][:LINES]
    return out


def read_pdf(data: bytes) -> Printed:
    """What a PDF prints, or in ``problem`` why it cannot be read."""
    import pymupdf

    from ap.fillsign import PDFS

    with PDFS:
        try:
            with pymupdf.open(stream=data, filetype="pdf") as doc:
                if doc.needs_pass:
                    return Printed(problem="The PDF needs a password.")
                if not (n := len(doc)):
                    return Printed(problem="The PDF has no pages.")
                pages = []
                for p in range(n) if n <= PAGES else [*range(PAGES - 5), *range(n - 5, n)]:
                    page = doc[p]
                    turn = page.rotation_matrix
                    words = [(*(pymupdf.Rect(w[:4]) * turn), w[4]) for w in page.get_text("words")]
                    pages.append((p + 1, words, page.rect.width, page.rect.height))
        except Exception:  # whatever is wrong with a file must not stop the others
            log.info("a PDF could not be opened", exc_info=True)
            return Printed(problem="The PDF is damaged and could not be opened.")
    try:
        return read_pages(pages, n)
    except Exception:
        log.exception("a PDF's text could not be read")
        return Printed(problem="The PDF’s text could not be read.", pages=n)
