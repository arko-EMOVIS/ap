"""Match the tracker's open rows against the exports and compare with the GR column.

The M2 check (plan §2.3): does the calculation reproduce the team's GR column
on the rows that are not recorded yet? Pure: takes tracker rows and an export
set, returns plain data; ``python -m apagent match`` does the reading and
printing. Nothing is written anywhere.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict

from apagent.exports import ExportSet, MixedPoError, summarize_pos
from apagent.io.tracker import TrackerRow
from apagent.match_exceptions import exception_question, shortlist
from apagent.match_rules import Invoice, MatchResult, gr_amount, match_invoices, parse_pr_po
from apagent.rules import CompanyRules, MatchingRules
from apagent.vendors import past_pos, to_invoice

# Rows that are not recorded in SAP yet: their invoices are not in the PO
# list's Invoiced amount, so they compete for the open GR.
OPEN_STATUSES = ("review", "pending", "ready", "ready to record")

Verdict = Literal[
    "same",  # the program's GR is the team's
    "new yes",  # the team has no Yes, the program does: a new GR, or a wrong Yes - look
    "stricter",  # the team has Yes, the program does not
    "for review",  # the program makes no call (Unclear) or proposes Partial for review
    "differs",  # anything else
]


class Compared(BaseModel):
    model_config = ConfigDict(frozen=True)

    row: TrackerRow
    team_gr: str  # the tracker's GR, trimmed, as "Yes" / "No" / "Partial" / "N/A" / ""
    result: MatchResult
    verdict: Verdict
    has_question: bool  # an exception question would be written for this row


class MatchRun(BaseModel):
    model_config = ConfigDict(frozen=True)

    fresh: bool
    compared: tuple[Compared, ...]
    not_matched: tuple[int, ...]  # open tracker rows with no company or amount
    # The results for the extra invoices given to run_match (new invoices that are
    # not in the tracker yet), in the order they were given.
    extra: tuple[MatchResult, ...] = ()
    # Set when a PO's lines disagree (company, supplier or currency) so the PO list cannot be
    # used: no GR call is made, like stale exports (``fresh`` is False then too).
    po_problem: str = ""


_GR_NAMES = {"yes": "Yes", "no": "No", "partial": "Partial", "n/a": "N/A"}


def _verdict(team: str, result: MatchResult) -> Verdict:
    if result.gr == team:
        return "same"
    if result.gr == "Yes":
        return "new yes"
    if team == "Yes":
        return "stricter"
    if result.gr in ("Unclear", "Partial"):
        return "for review"
    return "differs"


def _recorded_credits(rows: Sequence[TrackerRow], companies: CompanyRules) -> list[Invoice]:
    """Credit memos already recorded in SAP: rows not in the open statuses whose
    amount to cover is below zero. A row of a company not in the rules is left out
    (its POs are not in the exports either)."""
    out = []
    for row in rows:
        if (row.status or "").strip().casefold() in OPEN_STATUSES:
            continue
        invoice = to_invoice(row)
        if invoice is None:
            continue
        try:
            company = companies.by_code(invoice.company)
        except KeyError:
            continue
        if gr_amount(company, invoice.amount, invoice.gst, invoice.qst) < 0:
            out.append(invoice)
    return out


def run_match(
    rows: Sequence[TrackerRow],
    exports: ExportSet,
    companies: CompanyRules,
    rules: MatchingRules,
    today: date,
    exception_rules: str = "",
    extra_invoices: Sequence[Invoice] = (),
) -> MatchRun:
    """Match the open rows; ``extra_invoices`` (new, not in the tracker yet) take part in the
    same sharing of each PO's open GR, so older open invoices are served first. Their keys must
    differ from ``row<n>``. Their results come back in ``MatchRun.extra``."""
    open_rows = [r for r in rows if (r.status or "").strip().casefold() in OPEN_STATUSES]
    invoices = {}
    not_matched = []
    for row in open_rows:
        invoice = to_invoice(row)
        if invoice is None:
            not_matched.append(row.row)
        else:
            invoices[invoice.key] = (row, invoice)
    fresh = exports.is_fresh(today)
    po_problem = ""
    try:
        pos = summarize_pos(exports.po_lines) if fresh else {}
    except MixedPoError as exc:
        pos, fresh, po_problem = {}, False, str(exc)
    extras = list(extra_invoices)
    results = match_invoices(
        [inv for _, inv in invoices.values()] + extras, pos, exports.conversions, companies, rules,
        exports_fresh=fresh, gr_lines=exports.gr_lines if fresh else (),
        recorded_credits=_recorded_credits(rows, companies) if fresh else (),
    )

    def po_numbers(cell: str | None) -> list[str]:
        return [ref.number for ref in parse_pr_po(cell, rules.pr_po).refs if ref.kind == "po"]

    history = past_pos(rows, po_numbers)
    compared = []
    for key, (row, invoice) in invoices.items():
        result = results[key]
        vendor = (invoice.vendor_id or "").strip().lstrip("0")
        candidates = shortlist(
            invoice, result.net_amount, pos, history.get((invoice.company, vendor), ()),
            rules.shortlist, description=row.description or "", named=po_numbers(row.pr_po),
        )
        question = exception_question(
            invoice, result, candidates, exception_rules, description=row.description or ""
        )
        team = _GR_NAMES.get((row.gr or "").strip().casefold(), (row.gr or "").strip())
        compared.append(
            Compared(row=row, team_gr=team, result=result, verdict=_verdict(team, result),
                     has_question=question is not None)
        )
    return MatchRun(fresh=fresh, compared=tuple(compared), not_matched=tuple(not_matched),
                    extra=tuple(results[inv.key] for inv in extras), po_problem=po_problem)
