"""The AWS account to PO map and the split of an AWS invoice (pure, no I/O).

An AWS invoice is billed per AWS account and may split its total over several
accounts. The code looks up each account's PO in the team's map and checks
that the parts add up to the invoice total, to the cent. Nothing is guessed,
spread or rounded: any doubt gives state ``unclear`` with reasons in words.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict

from apagent.io.tracker import AwsMapRead
from apagent.money import require_money

ACCOUNT_DIGITS = 12
_NON_DIGIT = re.compile(r"[\s\-]")
_ACCOUNT = re.compile(r"[0-9]{12}")  # ASCII digits only

LookupStatus = Literal["found", "not_in_map", "no_po", "pr_only", "ambiguous", "bad_account"]


def normalize_account(raw: str) -> str | None:
    """12 digits, or None. Dashes and spaces are dropped; short numbers are
    not padded (the sheet holds its accounts as 12-digit text)."""
    digits = _NON_DIGIT.sub("", raw.strip())
    return digits if _ACCOUNT.fullmatch(digits) else None


class LookupResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    status: LookupStatus
    account: str  # normalised when valid, otherwise as given
    po: str | None = None  # set only when status is "found"
    candidates: tuple[str, ...] = ()  # the different POs when ambiguous
    reason: str = ""


def lookup(account: str, amap: AwsMapRead) -> LookupResult:
    """The PO for one account.

    The sheet has no year or validity column, so nothing tells two rows of
    one account apart: the same PO twice is that PO, two different POs are
    ``ambiguous``. A row with a blank PO cell adds nothing; a row with a PR
    or an unreadable PO next to a PO makes the account ``ambiguous``.
    """
    norm = normalize_account(account)
    if norm is None:
        return LookupResult(
            status="bad_account", account=account.strip(),
            reason="the account number is not 12 digits",
        )
    rows = [r for r in amap.rows if normalize_account(r.account) == norm]
    if not rows:
        return LookupResult(status="not_in_map", account=norm, reason="not in the AWS map")
    pos = sorted({r.po for r in rows if r.po is not None})
    # An extra row that is unreadable or holds a PR may name another PO.
    doubtful = any(r.po is None and (r.pr is not None or r.problems) for r in rows)
    if len(pos) > 1 or (pos and doubtful):
        return LookupResult(
            status="ambiguous", account=norm, candidates=tuple(pos),
            reason="more than one possible PO in the AWS map",
        )
    if len(pos) == 1:
        return LookupResult(status="found", account=norm, po=pos[0])
    if any(r.pr is not None for r in rows):
        return LookupResult(
            status="pr_only", account=norm,
            reason="the map has only a PR (requisition), no PO yet",
        )
    if any(r.problems for r in rows):
        return LookupResult(
            status="no_po", account=norm, reason="the PO entry in the AWS map cannot be read"
        )
    return LookupResult(status="no_po", account=norm, reason="no PO in the AWS map")


class AccountLine(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    account: str
    amount: Decimal
    po: str | None
    lookup: LookupStatus


class PoAmount(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    po: str
    amount: Decimal
    accounts: tuple[str, ...]


class Split(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    state: Literal["ok", "unclear"]
    reasons: tuple[str, ...] = ()  # why unclear, in plain words
    notes: tuple[str, ...] = ()  # for the reviewer; state may still be ok
    per_po: tuple[PoAmount, ...] = ()  # empty when unclear
    per_account: tuple[AccountLine, ...] = ()

    def agent_notes(self) -> str:
        """One line per account, for the Agent Notes column."""
        return "; ".join(
            f"{ln.account} {ln.amount:.2f}" + (f" PO {ln.po}" if ln.po else " no PO")
            for ln in self.per_account
        )


def split_invoice(
    charges: Sequence[tuple[str, Decimal]] | Iterable[tuple[str, Decimal]],
    invoice_total: Decimal,
    amap: AwsMapRead,
) -> Split:
    """Per-PO amounts for an AWS invoice, or ``unclear`` with the reasons.

    ``charges`` are (account, amount) pairs; amounts may be negative or zero.
    The parts must add up to ``invoice_total`` exactly. A zero charge for an
    account that is not in the map (or ambiguous) is allowed but noted; a
    non-zero one makes the invoice unclear.
    """
    total = require_money(invoice_total, "invoice_total")
    pairs = [(a, require_money(m, "charge")) for a, m in charges]
    if not pairs:
        return Split(state="unclear", reasons=("no charges per account were read",))

    reasons: list[str] = []
    notes: list[str] = []
    lines: list[AccountLine] = []
    seen: set[str] = set()
    for raw, amount in pairs:
        res = lookup(raw, amap)
        if res.account in seen:
            reasons.append(f"account {res.account} is listed twice")
        seen.add(res.account)
        lines.append(AccountLine(account=res.account, amount=amount, po=res.po, lookup=res.status))
        if res.status != "found":
            if res.status != "bad_account" and amount == 0:
                notes.append(f"account {res.account} has a zero charge and {res.reason}")
            else:
                reasons.append(f"account {res.account}: {res.reason}")

    parts = sum((m for _, m in pairs), Decimal("0.00"))
    if parts != total:
        reasons.append(f"the charges add up to {parts:.2f}, the invoice total is {total:.2f}")

    if reasons:
        return Split(
            state="unclear", reasons=tuple(reasons), notes=tuple(notes), per_account=tuple(lines)
        )

    sums: dict[str, Decimal] = {}
    accounts: dict[str, list[str]] = {}
    for ln in lines:
        if ln.po is None or ln.amount == 0:  # nothing to assign
            continue
        sums[ln.po] = sums.get(ln.po, Decimal("0.00")) + ln.amount
        accounts.setdefault(ln.po, []).append(ln.account)
    per_po = tuple(
        PoAmount(po=po, amount=amt, accounts=tuple(accounts[po])) for po, amt in sums.items()
    )
    return Split(state="ok", notes=tuple(notes), per_po=per_po, per_account=tuple(lines))


def single_account(account: str, invoice_total: Decimal, amap: AwsMapRead) -> Split:
    """An invoice with no printed split: the whole amount belongs to one account."""
    return split_invoice([(account, invoice_total)], invoice_total, amap)
