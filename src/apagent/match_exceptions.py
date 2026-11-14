"""Shortlist and question files for what the rules leave open (plan §4.1 #8).

Advice only: nothing here decides GR or fills in a PO. The shortlist is the
only set of POs Claude may suggest from.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from apagent.answers import CTX_CANDIDATE_POS, CTX_NET_AMOUNT
from apagent.exports import PoSummary
from apagent.match_rules import Invoice, MatchResult
from apagent.questions import Question
from apagent.rules import ShortlistRules

# Problems the rules cannot settle and a PO suggestion could help with.
QUESTION_PROBLEMS = frozenset({
    "no_po", "po_not_in_exports", "other_company", "other_supplier", "currency_mismatch",
    "split_unknown", "split_does_not_add_up", "credit_memo", "new_po_needed",
})


class PastUse(BaseModel):
    """A PO this vendor's earlier invoices used (from tracker history)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    po: str
    times: int = Field(ge=1)
    last_used: date | None = None


class Candidate(BaseModel):
    """One PO on the shortlist, with the facts a reviewer needs."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    po: str
    open_gr: Decimal
    to_invoice: Decimal | None
    covers_invoice: bool
    short_texts: tuple[str, ...]
    first_delivery: date | None
    last_delivery: date | None
    receptors: tuple[str, ...]
    cost_centers: tuple[str, ...]
    gl_accounts: tuple[str, ...]
    wbs: tuple[str, ...]
    times_used_before: int
    last_used: date | None
    named_on_row: bool


def _id(value: str | None) -> str:
    return (value or "").strip().lstrip("0")


def _distinct(values: Sequence[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(v for v in values if v))


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]{3,}", text.lower()))


def shortlist(
    invoice: Invoice,
    net_amount: Decimal,
    pos: Mapping[str, PoSummary],
    history: Sequence[PastUse],
    rules: ShortlistRules,
    *,
    description: str = "",
    named: Sequence[str] = (),
) -> tuple[Candidate, ...]:
    """Open POs of the invoice's company and supplier, best guess first."""
    vendor = _id(invoice.vendor_id)
    if not vendor:
        return ()
    used = {h.po: h for h in history}
    wanted = _words(description)
    ranked = []
    for number, summary in pos.items():
        if summary.company != invoice.company or _id(summary.supplier_id) != vendor:
            continue
        if summary.to_invoice is not None and summary.to_invoice <= 0:
            continue
        lines = summary.lines
        dates = [d.delivery_date for d in lines if d.delivery_date is not None]
        past = used.get(number)
        cand = Candidate(
            po=number,
            open_gr=summary.open_gr,
            to_invoice=summary.to_invoice,
            covers_invoice=summary.to_invoice is not None and summary.to_invoice >= net_amount,
            short_texts=_distinct([ln.short_text for ln in lines]),
            first_delivery=min(dates, default=None),
            last_delivery=max(dates, default=None),
            receptors=_distinct([ln.receptor for ln in lines]),
            cost_centers=_distinct([ln.cost_center for ln in lines]),
            gl_accounts=_distinct([ln.gl_account for ln in lines]),
            wbs=_distinct([ln.wbs for ln in lines]),
            times_used_before=past.times if past else 0,
            last_used=past.last_used if past else None,
            named_on_row=number in named,
        )
        if invoice.invoice_date is None or not dates:
            distance = None
        else:
            distance = min(abs((d - invoice.invoice_date).days) for d in dates)
        shared = len(_words(" ".join(cand.short_texts)) & wanted)
        key = (
            not cand.named_on_row,
            not cand.covers_invoice,
            -cand.times_used_before,
            distance is None,
            distance or 0,
            -shared,
            -(cand.to_invoice or Decimal(0)),
            number,
        )
        ranked.append((key, cand))
    ranked.sort(key=lambda pair: pair[0])
    return tuple(c for _, c in ranked[: rules.max_candidates])


def _text(value: Any) -> Any:
    """JSON-ready: Decimal and date as text, tuples as lists, None stays None."""
    if value is None or isinstance(value, bool | int | str):
        return value
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: _text(v) for k, v in value.items()}
    if isinstance(value, tuple | list):
        return [_text(v) for v in value]
    raise TypeError(f"not JSON-ready: {value!r}")


def exception_question(
    invoice: Invoice,
    result: MatchResult,
    candidates: Sequence[Candidate],
    rules_text: str,
    *,
    description: str = "",
) -> Question | None:
    """The question for Claude, or None when there is nothing to ask."""
    if not candidates or not QUESTION_PROBLEMS.intersection(result.problems):
        return None
    inv = {
        "company": invoice.company,
        "vendor_id": invoice.vendor_id,
        "invoice_number": invoice.invoice_number,
        "invoice_date": invoice.invoice_date,
        "date_received": invoice.date_received,
        "currency": invoice.currency,
        "amount": invoice.amount,
        "gst": invoice.gst,
        "qst": invoice.qst,
        "pr_po": None if invoice.pr_po is None else str(invoice.pr_po),
        "description": description,
    }
    po_facts = [
        {
            "po": p.po,
            "amount": p.amount,
            "open_gr": p.open_gr,
            "taken_by_older": p.taken_by_older,
            "older_invoices": p.older_invoices,
            "funds_left": p.funds_left,
            "new_po_needed": p.new_po_needed,
            "problems": p.problems,
            "gr": p.gr.gr if p.gr else None,
        }
        for p in result.pos
    ]
    data = {
        CTX_CANDIDATE_POS: [c.po for c in candidates],
        CTX_NET_AMOUNT: str(result.net_amount),
        "problems": list(result.problems),
        "reasons": list(result.reasons),
        "invoice": _text(inv),
        "candidates": [_text(dict(c)) for c in candidates],
        "po_facts": [_text(f) for f in po_facts],
    }
    return Question(task="exception", rules=rules_text, data=data)
