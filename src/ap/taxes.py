"""GST and QST as an invoice's PDF prints them. Only text goes in here; nothing is read from a disk.

``find`` lists what is printed beside each label. ``settle`` says what the taxes are: certain only
when the arithmetic agrees with the invoice's total. Anything else is a suggestion ("likely"), or
not readable ("unclear"). An amount always has two decimals, so a registration number is never one,
and neither is a rate. Signs do not count: a credit memo prints them in many ways.

The daily run follows the same rules (docs/PLAN.md, "GST and QST").
"""

from __future__ import annotations

import itertools
import re
import unicodedata
from dataclasses import asdict, dataclass, field
from typing import Any, Literal

CENT2 = 0.0201  # "to within 2 cents"
GST, QST = 0.05, 0.09975
HST = (0.13, 0.14, 0.15)
KINDS = ("gst", "qst", "hst", "other")
MOST = 12  # amounts beside one label that are tried
SCAN = 25  # letters and digits; a page with fewer is a picture

State = Literal["certain", "likely", "unclear", "silent", "scan", "damaged"]


@dataclass
class Found:
    """What is printed: for each label, the amounts at every place it stands, the likeliest last."""

    amounts: dict[str, list[list[float]]] = field(default_factory=dict)
    named: list[str] = field(default_factory=list)  # the taxes the text names, amount or not
    joint: bool = False  # "GST/HST": one label for both
    together: bool = False  # "GST/QST" with one amount for both
    included: bool = False
    scan: bool = False
    damaged: bool = False

    def as_json(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class Reading:
    """The taxes of one invoice, all above 0. None: the PDF may have it, but AP did not read it."""

    state: State
    gst: float | None = None
    qst: float | None = None
    hst: float | None = None
    other: float | None = None
    total: float | None = None  # what they were checked against, or the total printed
    together: bool = False
    included: bool = False

    @property
    def taxed(self) -> bool:
        return any((self.gst, self.qst, self.hst))


# -- the text -------------------------------------------------------------------------------------
_SAME = r"(?:(?!  )[^\d\n$:])*"  # the rest of a label, not into the next column
_LABELS = (
    # "total before tax" is a net amount, "total including tax" a total: they come before "total"
    ("net", rf"(?:sub|sous)[ -]?totals?(?:\s?\(?(?:before|excl|avant|hors){_SAME})?"
            rf"|total\s?\(?(?:before|excl|avant|hors|sans|without|net of){_SAME}"
            r"|net amount|total net|amount before tax(?:es)?|taxable amount"
            r"|montant (?:net|taxable|avant (?:les )?taxes?|hors taxes?)"),
    ("total", r"(?:grand |invoice )?total\s?\(?"
              rf"(?:incl|with|avec|ttc|taxes? (?:incl|compris)){_SAME}"),
    ("gst", r"g\.?s\.?t\.?|t\.?p\.?s\.?|goods (?:and|&) services? tax"
            r"|taxe (?:federale )?sur les produits et (?:les )?services"),
    ("qst", r"q\.?s\.?t\.?|t\.?v\.?q\.?|quebec sales tax"
            r"|taxe de vente (?:du |provinciale du )?quebec"),
    ("hst", r"h\.?s\.?t\.?|t\.?v\.?h\.?|harmoni[sz]ed sales tax|taxe de vente harmonisee"),
    ("other", r"p\.?s\.?t\.?|t\.?v\.?p\.?|r\.?s\.?t\.?|provincial sales tax|sales tax"
              r"|taxe de vente(?: provinciale)?"),
    ("tax", r"(?:total )?(?:des |of )?tax(?:es)?"),
    ("total", r"(?:grand |invoice )?total(?: due| amount| de la facture| a payer)?|amount due"
              r"|balance due|montant (?:du|total|a payer)|solde(?: du)?|net a payer"),
)  # fmt: skip
_LABEL = re.compile(
    "|".join(f"(?P<k{n}>(?<![a-z])(?:{x})(?![a-z]))" for n, (_, x) in enumerate(_LABELS))
)
_AMOUNT = re.compile(
    r"(?<![\d.,])(?:\d{1,3}(?:,\d{3})+\.\d{2}|\d{1,3}(?:\.\d{3})+,\d{2}"
    r"|\d{1,3}(?: \d{3})+[.,]\d{2}|\d+[.,]\d{2})(?!\d|[.,]\d| ?%)"
)
_RATE = re.compile(r"\d+(?:[.,]\d+)? ?%")
_NUMBER = re.compile(r"\d{5,}|\d{3} \d{3} \d{3}|(?<![a-z])(?:no|nos|num|numero|number|reg"
                     r"|registration|inscription|enregistrement|rt|tq)(?![a-z])|[#n]°|#")
_INCLUDED = re.compile(
    r"(?:gst|tps|hst|tvh|qst|tvq|tax|taxes)(?![a-z])[^\d\n]{0,20}(?<![a-z])(?:incl|compris)"
    r"|(?<![a-z])(?:incl[a-z]*|compris[a-z]*)[^\d\n]{0,12}(?<![a-z])(?:gst|tps|hst|tvh|qst|tvq|tax)"
)


def plain(text: str) -> str:
    """Lower case, no accents, and every kind of space an ordinary one."""
    text = unicodedata.normalize("NFKD", str(text).replace("\t", "  "))
    return "".join(c for c in text if not unicodedata.combining(c)).lower().replace("\r", "\n")


def amounts_of(text: str) -> list[float]:
    """The ways one printed amount can be read: "2 150.00" can also be 2 pieces and 150.00."""
    out = []
    parts = text.split(" ")
    for n in range(len(parts)):
        digits = re.sub(r"\D", "", "".join(parts[n:]))
        if parts[n:] and (value := int(digits) / 100) not in out:
            out.append(value)
    return out[::-1]  # the whole of it last


def _labels(line: str) -> list[tuple[str, int, int]]:
    out = []
    for m in _LABEL.finditer(line):
        n = int(m.lastgroup[1:])  # type: ignore[index]
        out.append((_LABELS[n][0], m.start(), m.end()))
    return out


def _joined(line: str, labels: list, found: Found) -> list:
    """Two names of one tax are one label ("GST/TPS"); "GST/HST" is one that can be either."""
    out: list = []
    for kind, a, b in labels:
        if out:
            was, start, end = out[-1]
            gap = line[end:a]
            tight = re.fullmatch(r" ?[/&+(),\-|] ?\)?| (?:and|et|ou|or) ", gap)
            taxes = {"gst", "qst", "hst", "both"}
            if was == kind and kind in taxes and (tight or gap in ("", " ")):
                out[-1] = (kind, start, b)
                continue
            if tight and {was, kind} == {"gst", "hst"}:
                found.joint = True
                out[-1] = ("gst", start, b)
                continue
            if tight and was in taxes and kind in taxes:
                out[-1] = ("both", start, b)
                continue
        out.append((kind, a, b))
    return out


def _without_total(line: str, labels: list) -> list:
    """"Total GST 50.00" and "GST total 50.00" are the tax, not the invoice's total."""
    out: list = []
    for kind, a, b in labels:
        if out:
            was, start, end = out[-1]
            gap = line[end:a]
            if re.fullmatch(r" ?:? ?(?:(?:of|de|de la|des) )?", gap) and "  " not in gap:
                if was == "total" and kind != "net":
                    out[-1] = (kind, start, b)
                    continue
                if kind == "total" and was != "net":
                    out[-1] = (was, start, b)
                    continue
        out.append((kind, a, b))
    return out


def find(text: str) -> Found:
    """What a PDF's text prints beside the names of the taxes, the net amount and the total."""
    text = plain(text)
    found = Found(included=bool(_INCLUDED.search(text)))
    if len(re.findall(r"[a-z0-9]", re.sub(r"sap ?\d*", "", text))) < SCAN:
        return Found(scan=True)

    def put(kind: str, values: list[float]) -> None:
        if kind == "both":
            found.together = True
        elif values:
            found.amounts.setdefault(kind, []).append(values[-MOST:])

    def one_line(line: str, labels: list, amounts: list) -> None:
        between = any(labels[0][2] <= a.start() < labels[-1][1] for a in amounts)
        if not between and len(labels) > 1:
            for some in (labels, _without_total(line, labels)):
                if len(some) == len(amounts):
                    for (kind, _, _), m in zip(some, amounts, strict=True):
                        put(kind, amounts_of(m.group()))
                    return
        labels = _without_total(line, labels)
        first = amounts[0].start() < labels[0][1] and amounts[-1].start() < labels[-1][2]
        for n, (kind, a, b) in enumerate(labels):
            if first:  # "50.00 GST": the amount stands before its name
                low, high = labels[n - 1][2] if n else 0, a
            else:
                low, high = b, labels[n + 1][1] if n + 1 < len(labels) else len(line)
            mine = [v for m in amounts if low <= m.start() < high for v in amounts_of(m.group())]
            if mine or n + 1 == len(labels):
                put(kind, mine)

    waiting: list[tuple[str, list]] = []  # lines of labels alone: their amounts may come below
    alone: list[re.Match] = []

    def settle_waiting() -> None:
        """As many amounts as labels, in the same order, or none of them is used."""
        nonlocal waiting, alone
        raw = [x[0] for _, some in waiting for x in some]
        merged = [x[0] for line, some in waiting for x in _without_total(line, some)]
        for kinds in (raw, merged):
            if alone and len(kinds) == len(alone):
                for kind, m in zip(kinds, alone, strict=True):
                    put(kind, amounts_of(m.group()))
                break
        waiting, alone = [], []

    for line in text.split("\n"):
        if not line.strip():
            continue
        labels = _joined(line, _labels(line), found)
        amounts = list(_AMOUNT.finditer(line))
        for kind, _, _ in labels:
            for name in ("gst", "qst") if kind == "both" else (kind,):
                if name in KINDS or name == "tax":
                    if name not in found.named:
                        found.named.append(name)
        if labels and amounts:
            settle_waiting()
            one_line(line, labels, amounts)
        elif labels:
            if alone:
                settle_waiting()
            rest = _RATE.sub("", _LABEL.sub(" ", line))
            if _NUMBER.search(rest):  # its registration number
                continue
            waiting.append((line, labels))
        elif waiting:
            rest = _AMOUNT.sub("", line)
            if amounts and not re.search(r"[a-z\d]", re.sub(r"cad|cdn|ca|cr", "", rest)):
                alone += amounts
            elif amounts or re.search(r"[a-z\d]", re.sub(r"cad|cdn|ca", "", rest)):
                settle_waiting()
    settle_waiting()
    return found


# -- the arithmetic --------------------------------------------------------------------------------
def _near(a: float, b: float) -> bool:
    return abs(a - b) <= CENT2


def _choices(found: Found, kind: str) -> list[float]:
    """Each amount printed beside the label, and the sum when it stands on several lines."""
    places = found.amounts.get(kind, [])
    values = [v for p in places for v in p]
    if len(places) > 1:
        values.append(round(sum(p[-1] for p in places), 2))
    return list(dict.fromkeys(values))[:MOST] or [0.0]


def _is_hst(tax: float, net: float) -> bool:
    return tax > 0 and any(_near(tax, net * r) for r in HST)


def settle(found: Found, amount: float | None) -> Reading:
    """What the taxes are. ``amount`` is the tracker's, taxes in it; None when it has none."""
    if found.damaged or found.scan:
        return Reading("damaged" if found.damaged else "scan")
    nets, totals = (_choices(found, k) if found.amounts.get(k) else [] for k in ("net", "total"))
    known = abs(amount) if amount else max(totals, default=None)
    more = {"together": found.together, "included": found.included}

    def made(state: State, g, q, h, o) -> Reading:
        if found.joint and g and not q and not h and known and _is_hst(g, known - g - (o or 0)):
            g, h = 0.0 if state == "certain" else None, g
        return Reading(state, g, q, h, o, known, **more)

    # 1. net + taxes = the total, with the net printed or with every tax at its rate on it
    hits, best = {}, {}
    each = [_choices(found, k) for k in KINDS]
    each[3] = list(dict.fromkeys([*each[3], 0.0]))  # "PST" can be a time zone
    nameless = any(k in found.named and k not in found.amounts for k in KINDS[:3])
    for g, q, h, o in itertools.product(*each):
        if known is None:
            break
        tax = g + q + h + o
        if not tax and nameless:
            continue  # a tax is named and its amount was not read: "no tax" is not proved
        net = round(known - tax, 2)
        by_net = net > 0 and any(_near(n, net) for n in nets)
        by_rate = (
            tax > 0 and net > 0 and not o
            and (not g or _near(g, net * GST) or (found.joint and not q and _is_hst(g, net)))
            and (not q or _near(q, net * QST)) and (not h or _is_hst(h, net))
        )  # fmt: skip
        if by_net or by_rate:
            hits[g, q, h, o] = True
        if by_net and by_rate:
            best[g, q, h, o] = True
    for some in (best, hits):
        if len(some) == 1:
            return made("certain", *next(iter(some)))

    # 2. GST and QST at their rates on one net, which is only a part of the invoice: some of it has
    # no tax. Then the total printed has to be the tracker's
    pairs = {
        (g, q)
        for g in _choices(found, "gst") for q in _choices(found, "qst")
        if g > 0 and q > 0 and _near(q, g / GST * QST)
    }  # fmt: skip
    whole = known and any(_near(t, known) for t in totals)
    if len(pairs) == 1 and whole and not hits and not found.amounts.get("other"):
        ((g, q),) = pairs
        if g / GST + g + q <= known + 0.3 and not found.amounts.get("hst"):
            return made("certain", g, q, 0.0, 0.0)

    # 3. one amount beside each label, and nothing that proves it
    one: dict[str, float | None] = {}
    for kind in KINDS:
        values = {p[-1] for p in found.amounts.get(kind, [])}
        if len(values) > 1:
            return Reading("unclear", total=known, **more)
        one[kind] = values.pop() if values else None
    tax = sum(v or 0 for v in one.values())
    if any(one[k] for k in ("gst", "qst", "hst")) and not (known and tax > known * 0.2):
        return made("likely", *(one[k] for k in KINDS))
    if any(k in found.named for k in ("gst", "qst", "hst", "tax")):
        return Reading("unclear", total=known, **more)
    return Reading("silent", total=known, **more)


# -- the PDF ---------------------------------------------------------------------------------------
def lines_of(words: list[tuple]) -> str:
    """A page's words (x0, y0, x1, y1, text, ...) as lines, as a person sees them: a label and its
    amount are on one line, with two spaces or more between columns."""
    rows: list[list[tuple]] = []
    for w in sorted(words, key=lambda w: (w[3], w[0])):
        high = max(w[3] - w[1], 1)
        if rows and abs(rows[-1][-1][3] - w[3]) <= 0.4 * high:
            rows[-1].append(w)
        else:
            rows.append([w])
    out = []
    for row in rows:
        row.sort(key=lambda w: w[0])
        line = row[0][4]
        for a, b in itertools.pairwise(row):
            wide = b[0] - a[2] > 0.6 * max(b[3] - b[1], 1)
            line += ("  " if wide else " ") + b[4]
        out.append(line)
    return "\n".join(out)
