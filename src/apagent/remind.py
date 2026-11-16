"""Build the chase list for the AP Reminder Emails tool (plan §4.1 #15, §6.7).

Pure: tracker rows, the matching and the exports' PO summaries go in; plain data comes out.
Nothing is read or written here. The chase list never changes the tracker; it only says who
should be reminded about what. The goods receipt itself is never decided here: the matching
(``MatchRun``) is only read for amounts and PO numbers.

The readings below are the cautious ones (STATUS Decisions 30): only Pending rows are chased;
a row whose receipt the calculation already finds complete is left out; any doubt about who
should act gives the owner "Check".
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict

from apagent.exports import PoSummary, PrConversion
from apagent.io.tracker import TrackerRow, known_headers, norm_header
from apagent.match_rules import MatchResult, parse_pr_po
from apagent.match_run import Compared, MatchRun
from apagent.remind_rules import RemindRules
from apagent.review_items import ForYouItem
from apagent.rules import MatchingRules

Cell = str | Decimal | date | int | None
Kind = Literal["missing_po", "pr_not_po", "new_po", "missing_gr", "gr_partial", "credit_memo"]
OwnerKind = Literal["requestor", "receiver", "check"]

KNOWN_GR = ("", "yes", "no", "partial", "n/a")
FOLLOW_UP = "Follow-Up Date"

# The order of the chase list: what blocks the invoice most comes first.
KIND_ORDER: tuple[Kind, ...] = (
    "missing_po", "pr_not_po", "new_po", "missing_gr", "gr_partial", "credit_memo")


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ChaseRow(_M):
    kind: Kind
    tracker_row: int  # Excel row in the tracker
    company: str | None  # four-digit code
    owner: str  # a name, or "Check"
    owner_is: str  # "Requestor", "PO receiver" or "Check" (the words in rules/remind.toml)
    missing: str  # the plain-words name of the kind
    what_to_do: str
    days_waiting: int | None  # today - Date Received; None without a Date Received
    over_30: bool
    # The row's values under the paste headers (``ChaseList.headers``), in that order.
    paste: tuple[Cell, ...]


class ChaseList(_M):
    headers: tuple[str, ...]  # the paste block, in the order of the reminder workbook
    rows: tuple[ChaseRow, ...]
    not_due: int  # chasable rows that were chased too recently: only counted
    settled: int = 0  # rows left out because the calculation finds the receipt complete
    items: tuple[ForYouItem, ...] = ()


def _subject(row: TrackerRow) -> str:
    return f"{row.vendor_name or '(no vendor)'} Inv. {row.invoice_number or '(no number)'}"


def _money(amount: Decimal, currency: str | None, rules: RemindRules) -> str:
    code = (currency or "").strip().upper()
    symbol = rules.currency.symbols.get(code)
    if symbol is not None or not code:
        return f"{'-' if amount < 0 else ''}{symbol or '$'}{abs(amount):,.2f}"
    return f"{amount:,.2f} {code}"


def _pos_text(pos: Sequence[str], rules: RemindRules) -> str:
    if len(pos) == 1:
        return rules.texts.one_po.format(po=pos[0])
    return rules.texts.several_pos.format(pos=", ".join(pos))


def _prs_text(prs: Sequence[str], rules: RemindRules) -> str:
    if len(prs) == 1:
        return rules.texts.one_pr.format(pr=prs[0])
    return rules.texts.several_prs.format(prs=", ".join(prs))


def _row_pos(
    row: TrackerRow, parsed_refs: Sequence[tuple[str, str]], conversions: Sequence[PrConversion],
    known: bool = True,
) -> tuple[list[str], list[str]]:
    """(the row's POs, in order: the cell's own and those its requisitions became; the
    requisitions that are not fully a PO yet)."""
    pos: list[str] = []
    unconverted: list[str] = []
    for kind, number in parsed_refs:
        if kind == "po":
            if number not in pos:
                pos.append(number)
            continue
        if not known:  # the requisition exports were not read today: nothing can be said
            unconverted.append(number)
            continue
        same = [c for c in conversions if c.pr == number and c.company == row.company]
        got = [c.po for c in same if c.po is not None]
        for po in got:
            if po not in pos:
                pos.append(po)
        if not got or any(c.po is None for c in same):
            unconverted.append(number)
    return pos, unconverted


def _receiver(
    pos: Sequence[str], summaries: Mapping[str, PoSummary] | None, rules: RemindRules
) -> tuple[str | None, str]:
    """(the one receiver of every line of every PO, or None and the reason)."""
    if summaries is None:
        return None, rules.reasons.no_po_list
    unlisted = [p for p in pos if p not in summaries]
    if unlisted:
        return None, rules.reasons.po_not_listed.format(pos=_pos_text(unlisted, rules))
    names: dict[str, str] = {}
    blank: list[str] = []
    for po in pos:
        for line in summaries[po].lines:
            name = line.receptor.strip()
            if name:
                names.setdefault(name.casefold(), name)
            elif po not in blank:
                blank.append(po)
    if blank:
        return None, rules.reasons.no_receiver.format(pos=_pos_text(blank, rules))
    if len(names) != 1:
        if not names:
            return None, rules.reasons.no_receiver.format(pos=_pos_text(list(pos), rules))
        return None, rules.reasons.several_receivers.format(names=", ".join(names.values()))
    return next(iter(names.values())), ""


def _gr_text(
    kind: Kind, row: TrackerRow, pos: Sequence[str], compared: Compared | None, fresh: bool,
    rules: RemindRules,
) -> str:
    t = rules.texts
    result: MatchResult | None = compared.result if (compared and fresh) else None
    if result is None or not result.pos:
        key = "gr_partial_unchecked" if kind == "gr_partial" else "gr_missing_unchecked"
        return getattr(t, key).format(pos=_pos_text(pos, rules))
    amount = _money(result.net_amount, row.currency, rules)
    partial = kind == "gr_partial" or result.gr == "Partial"
    if partial:
        listed = _pos_text([m.po for m in result.pos], rules)
        covered = (result.net_amount + result.variance) if result.variance is not None else None
        if covered is not None and 0 < covered < result.net_amount:
            return t.gr_partial.format(covered=_money(covered, row.currency, rules),
                                       amount=amount, pos=listed)
        return t.gr_partial_unknown.format(amount=amount, pos=listed)
    parts = []
    for m in result.pos:
        share = m.amount if m.amount is not None else (
            result.net_amount if len(result.pos) == 1 else None)
        parts.append(f"{_money(share, row.currency, rules)} on PO {m.po}" if share is not None
                     else f"PO {m.po}")
    return t.gr_missing.format(amounts=", ".join(parts))


def _new_po_text(row: TrackerRow, pos: Sequence[str], compared: Compared,
                 rules: RemindRules) -> str:
    named = [m.po for m in compared.result.pos if m.new_po_needed]
    named = named or [m.po for m in compared.result.pos] or list(pos)
    return rules.texts.new_po.format(pos=_pos_text(named, rules))


def _paste(row: TrackerRow, headers: Sequence[str]) -> tuple[Cell, ...]:
    return tuple(row.value(h) for h in headers)


def _missing_headers(rows: Sequence[TrackerRow], headers: Sequence[str],
                     tracker_headers: Sequence[str] | None) -> list[str]:
    """The paste headers the tracker has no column for."""
    if tracker_headers is not None:
        have = {norm_header(h) for h in tracker_headers}
    else:
        if not rows:
            return []
        have = {norm_header(name) for r in rows for name, _ in r.cells}
        if any(not r.cells for r in rows):  # built by hand: the known columns are there
            have |= {norm_header(h) for h in known_headers()}
    return [h for h in headers if norm_header(h) not in have]


def chase_list(
    rows: Sequence[TrackerRow],
    match: MatchRun | None,
    pos: Mapping[str, PoSummary] | None,
    conversions: Sequence[PrConversion] | None,
    today: date,
    rules: RemindRules,
    *,
    matching: MatchingRules | None = None,
    paste_headers: Sequence[str] = (),
    tracker_headers: Sequence[str] | None = None,
) -> ChaseList:
    """The pending rows to remind somebody about, in the order they should be sent.

    ``match``: the tracker-only matching run (None: not run); its amounts are used only when
    ``match.fresh``. ``pos``: the PO list's summaries (None: not read today). ``paste_headers``:
    the reminder workbook's paste columns (default: the fallback list in rules/remind.toml).
    ``tracker_headers``: the tracker's header row, to tell a column the tracker lacks from an
    empty cell (default: judged from the rows).
    """
    if matching is None:
        from apagent.rules import load_matching

        matching = load_matching()
    headers = tuple(paste_headers) or rules.workbook.fallback_headers
    fresh = bool(match and match.fresh)
    by_row: dict[int, Compared] = {c.row.row: c for c in match.compared} if match else {}
    wanted_status = rules.rules.status.strip().casefold()
    conv_known = fresh and conversions is not None
    items: list[ForYouItem] = []
    chosen: list[tuple[Kind, TrackerRow, OwnerKind, str, str]] = []
    not_due = settled = 0
    for row in rows:
        if (row.status or "").strip().casefold() != wanted_status:
            continue
        parsed = parse_pr_po(row.pr_po, matching.pr_po)
        pos_list: list[str] = []
        unconverted: list[str] = []
        compared = by_row.get(row.row)
        kind: Kind
        if parsed.state == "not_needed":
            continue
        if parsed.state == "unrecognised":
            items.append(ForYouItem(
                source="match", kind="chase_unread_po", company=row.company,
                subject=_subject(row), tracker_row=row.row,
                text=rules.for_you.unread_po.format(unread=", ".join(parsed.unread) or "?")))
            continue
        if parsed.state == "none":
            kind = "missing_po"
        else:
            pos_list, unconverted = _row_pos(
                row, [(r.kind, r.number) for r in parsed.refs], conversions or (), conv_known)
            gr = (row.gr or "").strip().casefold()
            if gr not in KNOWN_GR:
                items.append(ForYouItem(
                    source="match", kind="chase_unread_gr", company=row.company,
                    subject=_subject(row), tracker_row=row.row,
                    text=rules.for_you.unread_gr.format(gr=(row.gr or "").strip())))
                continue
            owed = row.amount is not None and row.amount < 0 and gr in ("", "no", "partial")
            if unconverted:
                kind = "pr_not_po"
            elif fresh and compared is not None and compared.result.new_po_needed:
                kind = "new_po"
            elif owed:
                kind = "credit_memo"
            elif gr == "partial":
                kind = "gr_partial"
            elif gr in ("", "no"):
                kind = "missing_gr"
            else:
                continue  # Yes or N/A: nothing is missing
            if (kind in ("missing_gr", "gr_partial") and fresh and compared is not None
                    and compared.result.gr == "Yes"):
                settled += 1  # the receipt is there; the Updates sheet proposes GR = Yes
                continue
        # Who, and what to say.
        t = rules.texts
        if kind == "missing_po":
            text = t.missing_po
        elif kind == "pr_not_po":
            text = (t.pr_not_po.format(prs=_prs_text(unconverted, rules)) if conv_known
                    else t.pr_unchecked.format(prs=_prs_text(unconverted, rules)))
        elif kind == "new_po":
            assert compared is not None
            text = _new_po_text(row, pos_list, compared, rules)
            gr_now = (row.gr or "").strip()
            if gr_now.casefold() in ("yes", "n/a"):
                text += t.new_po_gr.format(gr=gr_now)
        elif kind == "credit_memo":
            text = t.credit_memo.format(pos=_pos_text(pos_list, rules))
        else:
            text = _gr_text(kind, row, pos_list, compared, fresh, rules)
        if kind == "credit_memo" or (kind == "pr_not_po" and not conv_known):
            owner, owner_is, reason = "", "check", ""  # the text already says why
        elif kind in ("missing_po", "pr_not_po", "new_po"):
            requestor = (row.requestor or "").strip()
            owner, owner_is, reason = (
                (requestor, "requestor", "") if requestor
                else ("", "check", rules.reasons.no_requestor))
        else:
            receiver, reason = _receiver(pos_list, pos, rules)
            owner, owner_is = (receiver, "receiver") if receiver else ("", "check")
        if owner_is == "check":
            owner = rules.owner_is.check
            if reason:
                text += rules.texts.owner_check.format(reason=reason)
        # Due?
        last = row.follow_up_date
        if any(p.startswith("Follow-Up Date") for p in row.problems):
            items.append(ForYouItem(
                source="match", kind="chase_followup_unreadable", company=row.company,
                subject=_subject(row), tracker_row=row.row,
                text=rules.for_you.unread_follow_up))
            not_due += 1  # cautious: a date that cannot be read is taken as "chased recently"
            continue
        if last is not None and (today - last).days < rules.rules.days_between:
            not_due += 1
            continue
        chosen.append((kind, row, owner_is, owner, text))  # type: ignore[arg-type]
    chosen.sort(key=lambda c: (KIND_ORDER.index(c[0]), c[1].date_received is None,
                               c[1].date_received or date.min, c[1].row))
    out: list[ChaseRow] = []
    for kind, row, owner_is, owner, text in chosen:
        days = (today - row.date_received).days if row.date_received else None
        out.append(ChaseRow(
            kind=kind, tracker_row=row.row, company=row.company, owner=owner,
            owner_is=getattr(rules.owner_is, owner_is), missing=getattr(rules.missing, kind),
            what_to_do=text,
            days_waiting=days, over_30=days is not None and days >= rules.rules.over_days,
            paste=_paste(row, headers),
        ))
    if chosen and _missing_headers(rows, [FOLLOW_UP], tracker_headers):
        items.append(ForYouItem(
            source="match", kind="chase_no_follow_up_column", company=None,
            subject="Chase List", text=rules.for_you.no_follow_up_column))
    lacking = _missing_headers(rows, headers, tracker_headers)
    if lacking:
        items.append(ForYouItem(
            source="match", kind="chase_columns_missing", company=None, subject="Chase List",
            text=rules.for_you.missing_headers.format(names=", ".join(lacking))))
    return ChaseList(headers=headers, rows=tuple(out), not_due=not_due, settled=settled,
                     items=tuple(items))


__all__ = ["ChaseList", "ChaseRow", "KIND_ORDER", "chase_list"]
