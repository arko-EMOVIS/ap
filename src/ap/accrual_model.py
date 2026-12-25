"""Accrual (docs/ACCRUAL.md): what a person chose for a month, and what the page and the export get.

Money of different currencies is never added together. Every amount is in the invoice's currency.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import Field

from ap.model import M, Money

Match = Literal["Matched", "Likely", "Check", "No Match"]
Source = Literal["you", "tracker", "po", "pr", "earlier", "suggested", "vendor", "settings"]
LeftOut = Literal[
    "full_gr", "nothing", "later_month", "recorded_after", "recorded_in_ap", "paid", "twice",
    "taken_off", "unreadable", "new",
]  # fmt: skip


class AccrualCoding(M):
    """What a line is posted to: a GL, and a WBS or a cost center."""

    gl: str = ""
    wbs: str = ""
    cost_center: str = ""


class CodingOption(M):
    """One coding AP found, and why."""

    coding: AccrualCoding
    source: Source
    ref: str = ""  # the PO or PR it is from
    match: Match
    reason: str  # one short plain sentence


class AccrualLine(M):
    """One line to post. ``coding`` is None while nobody knows which one is right."""

    key: str  # what a choice for this line is saved under
    label: str = ""  # whose part it is, or what: empty for an invoice with one line
    billed: Money
    gr: Money = 0  # the GR in SAP that is taken off
    amount: Money  # to accrue: billed less gr, unless a person says otherwise
    coding: AccrualCoding | None = None
    match: Match
    source: Source | None = None
    reason: str
    options: list[CodingOption] = []  # every coding found, the selected one first
    netted: list[str] = []  # keys of the lines that a person put on this one


class AccrualRow(M):
    """One invoice. ``to_accrue`` is always the sum of its lines."""

    id: str  # the invoice's id; "new|…" for one that is saved in New Invoices only
    row: int = 0  # in the tracker
    company: str
    vendor_id: str = ""
    vendor: str
    number: str
    invoice_date: date | None = None
    currency: str = ""
    description: str = ""
    prpo: str = ""
    amount: Money | None = None  # with its taxes; None: AP cannot read it
    taxes: Money = 0  # the GST and QST in it
    credits: Money = 0  # credit memos that its parts have already, above 0
    gr: Money = 0  # what counts for it in SAP; below 0: a GR reversal for a credit memo
    gr_after: Money = 0  # the part of that GR dated after the month's end
    to_accrue: Money = 0
    on: bool  # ticked
    chosen: bool = False  # a person ticked or unticked it
    left_out: LeftOut | None = None  # why it started without a tick
    reason: str = ""  # the same in words
    match: Match  # the least certain of its lines
    lines: list[AccrualLine] = []
    shared: bool = False
    off: Money = 0  # what the parts miss of the invoice, or have too much
    notes: list[str] = []  # what a person has to know or check


class AccrualTotal(M):
    """The ticked invoices of one company in one currency."""

    company: str
    currency: str
    invoices: int
    to_accrue: Money
    uncoded: Money = 0  # the part of it that has no coding yet


class Accrual(M):
    month: str  # "2026-12"
    last_day: date
    rows: list[AccrualRow] = []
    totals: list[AccrualTotal] = []
    warnings: list[str] = []


# -- what a person chose ----------------------------------------------------------------------
class ChosenLine(M):
    amount: Money
    coding: AccrualCoding


class AccrualChoice(M):
    """What a person chose for one invoice in one month. None or empty: AP's own answer stays.
    ``number`` to ``credits_was`` are the row's own number, vendor, amount, gr, currency and credits
    when the person chose. They say which invoice it was about, because an id can move to another
    row, and whether what they typed still fits. None: not known, and then not compared."""

    on: bool | None = None
    amount: Money | None = None  # to accrue, typed
    coding: AccrualCoding | None = None  # for the whole invoice
    parts: dict[str, AccrualCoding] = {}  # for one line, by its key
    lines: list[ChosenLine] = []  # the amount split by hand
    net: dict[str, str] = {}  # the key of a line -> the key of the line it is put on
    number: str | None = None
    vendor: str | None = None
    amount_was: Money | None = None
    gr_was: Money | None = None
    currency_was: str | None = None
    credits_was: Money | None = None


class EarlierAccrual(M):
    """An invoice as an earlier month accrued it (from AP's own months, later the GL exports)."""

    month: str  # "2026-11"
    company: str
    vendor_id: str = ""
    vendor: str = ""
    number: str
    amount: Money  # the invoice's, not what was accrued
    currency: str = ""
    lines: list[ChosenLine] = Field(min_length=1)
