"""The tracker's PR/PO notation, and the keys marks are saved under.

4500123456             a PO
4500123456-PA          a PO pending approval
PR 2000123456          a PR ("Minor PR 20..." is seen too)
4500123456/            the PO is not enough: another PR or PO is needed
4500123456/PR 20...    a PO, plus a PR for the rest
a, b    a/b    a - b   several POs on one invoice
N/A                    no PO needed;  No, or blank: no PO yet
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .util import cell_text, is_po, is_pr, unique


@dataclass
class Cell:
    raw: str
    kind: str = "none"  # none, na, ref, other
    pos: list[str] = field(default_factory=list)
    prs: list[str] = field(default_factory=list)
    pa: set[str] = field(default_factory=set)
    needs_more: bool = False
    malformed: list[str] = field(default_factory=list)


_PR = re.compile(r"(?i)(?:minor\s+)?PR\s*#?\s*(\d{6,})")


def parse_prpo(raw) -> Cell:
    text = cell_text(raw)
    s = text.strip()
    out = Cell(raw=text)
    if s.upper() == "N/A":
        out.kind = "na"
        return out
    if s == "" or s.lower() in {"no", "none"}:
        return out
    out.needs_more = bool(re.search(r"/\s*$", s))
    out.prs = _PR.findall(s)
    for m in re.finditer(r"(\d{6,})(\s*-\s*PA)?", _PR.sub(" ", s)):
        num = m.group(1)
        if is_po(num):
            out.pos.append(num)
            if m.group(2):
                out.pa.add(num)
        elif is_pr(num):
            out.prs.append(num)
        else:
            out.malformed.append(num + ("-PA" if m.group(2) else ""))
    out.pos, out.prs = unique(out.pos), unique(out.prs)
    out.kind = "ref" if out.pos or out.prs or out.malformed else "other"
    return out


def candidate_notation(kind: str, ref: str, status: str) -> str:
    """A suggested PR or PO as the tracker writes it."""
    if kind == "PR":
        return f"PR {ref}"
    st = (status or "").lower()
    return ref + ("-PA" if "await" in st or "hold" in st else "")


def add_to_cell(current: str, extra: str) -> str:
    """'PO/ ' says the PO is not enough: the PR or PO for the rest is written after the slash,
    and the old PO stays for its part."""
    if re.fullmatch(r"45\d{8}(-PA)?/\s*", current):
        return current.strip().rstrip("/").strip() + "/" + extra
    return extra


def norm_cell(v) -> str:
    return re.sub(r"\s+", "", str(v or "")).replace(",", "/").upper()


def update_key(invoice, vendor_id, field_: str, value) -> str:
    return f"{invoice}|{vendor_id}|{field_}|{norm_cell(value)}"


def gr_request_key(invoice, vendor_id, group) -> str:
    return f"{invoice}|{vendor_id}|GRREQ|{group}"


def split_key(key: str) -> tuple[str, str, str, str] | None:
    parts = str(key).split("|", 3)
    return tuple(parts) if len(parts) == 4 else None  # type: ignore[return-value]


def one_digit_away(a: str, b: str) -> bool:
    """One wrong, missing or extra digit, or two neighbours swapped."""
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        d = [i for i in range(len(a)) if a[i] != b[i]]
        return len(d) == 1 or (
            len(d) == 2 and d[1] == d[0] + 1 and a[d[0]] == b[d[1]] and a[d[1]] == b[d[0]]
        )
    long_, short = (a, b) if len(a) > len(b) else (b, a)
    return any(long_[:i] + long_[i + 1 :] == short for i in range(len(long_)))
