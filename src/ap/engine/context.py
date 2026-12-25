"""What one run knows: the tracker, SAP, what was read on the PDFs and what the person marked.

A new ``Context`` is made for every run, and nothing in it outlives the run.
"""

from __future__ import annotations

import datetime as dt
import re
from collections import defaultdict
from dataclasses import dataclass, field, replace

from ap.blank_id import Rows
from ap.model import LineRule, Mark, Setup

from .claims import Memo, Opened, Piece, Taker, open_pieces, use_up
from .loading import WAITING, Exports, Tracker
from .notation import one_digit_away, split_key
from .references import credit_names, is_credit_for, names, names_another, plain
from .util import (
    CENT,
    as_date,
    cell_text,
    dup_key_parts,
    fmt,
    fmt_date,
    is_po,
    money,
    norm_ref,
    person,
    same_owner,
    same_vendor_name,
    total,
    unique,
)


@dataclass
class Note:
    """One finding about an invoice: ``kind`` is what the rules look at, ``text`` what a person
    reads."""

    kind: str
    text: str
    po: str = ""
    who: str = ""
    ref: str = ""


@dataclass
class Split:
    """What each PO carries of one invoice."""

    shares: dict[str, float]
    no_po: float
    source: str  # "pdf", "cloud_pdf" or "sheet"
    label: str = ""
    credits: float = 0.0  # credit memos already taken off the shares
    ties: bool = True  # the lines on the PDF add up to its total

    def gap(self, r: dict) -> float:
        """What the shares leave out of the invoice, or have too much."""
        added = round(sum(self.shares.values()) + self.no_po + self.credits, 2)
        gaps = [round(r["_net"] - added, 2), round(money(r.get("Amount")) - added, 2)]
        return min(gaps, key=abs)


@dataclass
class Item:
    """One tracker row being matched, with what was worked out on the way."""

    row: dict
    pos: list[str]
    prs: list[tuple[str, dict | None]] = field(default_factory=list)
    notes: list[Note] = field(default_factory=list)
    split: Split | None = None
    typos: dict[str, list[str]] = field(default_factory=dict)
    pdf_refs: list[str] = field(default_factory=list)
    alloc: dict[str, dict] = field(default_factory=dict)
    pool: dict | None = None  # several POs and no split known
    multi: dict | None = None  # the lines and groups of a shared cloud invoice
    netted_with: dict | None = None  # the invoice row this credit memo is recorded with
    credit_mates: list[dict] = field(default_factory=list)
    unmatched_gr: bool = False
    typo_guess: bool = False  # which PO a mistyped number means is not certain
    unsure_gr: bool = False  # the GR may be this invoice's, for a person to check
    unsure_yes: bool = False  # the same, but only when it covers the whole invoice
    open_credit: bool = False  # a credit memo on its PO names no invoice: only a Yes can be sure
    given_to: int | None = None  # the row of the older invoice that has the GR naming this one
    nameless_credit: float = 0.0  # taken off by credit memos that name no invoice
    booked: bool = False  # a credit memo with a Date Recorded whose row is not Recorded yet
    in_need: float = 0.0  # the part of a credit memo that makes its invoice's need smaller
    in_cloud: bool = False  # a credit memo that is in the split of its cloud invoice
    guessed: bool = False  # a credit memo that names no invoice: netted_with is AP's guess
    names_none: bool = False  # a credit memo that names no invoice, and AP cannot tell which
    guess_mates: list[dict] = field(default_factory=list)  # credit mates that name no invoice
    open_memos: list[dict] = field(default_factory=list)  # those on its PO, taken off no invoice
    twin: int | None = None  # the row of the same invoice, entered before this one
    waits_on: list[str] = field(default_factory=list)  # the POs whose GR and room it may use
    pr_swap: dict[str, str] = field(default_factory=dict)
    # recorded since the exports: the POs its given lines may be on, and how much more than its
    # split has there
    may_use: dict[str, float] = field(default_factory=dict)

    @property
    def number(self) -> str:
        return cell_text(self.row.get("Invoice #")).strip()


def _clean_words(text: str) -> str:
    seen: set[str] = set()
    out = []
    for w in str(text).split():
        if w.lower() not in seen:
            seen.add(w.lower())
            out.append(w)
    return " ".join(out)


class Context:
    def __init__(
        self,
        exports: Exports,
        tracker: Tracker,
        today: dt.date,
        *,
        state: dict | None = None,
        setup: Setup | None = None,
        marks: dict[str, Mark] | None = None,
        put_back: dict[str, dt.datetime] | None = None,
        line_rules: list[LineRule] | None = None,
        undone_rules: list[LineRule] | None = None,
    ):
        state = state or {}
        self.ex, self.tracker, self.today = exports, tracker, today
        self.setup = setup or Setup()
        # what was said before the vendor had an ID counts for the invoice it was about
        self.rows_now = Rows(
            tuple(cell_text(r.get(c)) for c in ("Invoice #", "Vendor ID", "Vendor Name"))
            for r in tracker.rows
        )
        self.marks = self.rows_now.read(marks or {}, put_back)
        self.line_rules = line_rules or []
        self.undone_rules = undone_rules or []
        self.noted = {n.ref: n.text for n in self.setup.notes if n.about in ("PO", "PR")}
        self.given_pos: set[str] = set()  # the PRs and POs that a line was given to
        self.given_on: dict[int, set[str]] = {}  # the same by row: whose line it was
        self.po = {k: dict(v) for k, v in exports.po.items()}  # a run changes a few amounts
        self.pr = exports.pr
        for p in self.po.values():
            self._leave_out_closed_lines(p)
        self.pieces: dict[str, list[Piece]] = {}  # the unused GR of each PO, shared out by the run
        self.late: dict[str, list[tuple[str, float]]] = {}  # recorded after the exports were made
        self.may_late: dict[str, list[tuple[str, float]]] = {}  # how much more it may have used
        self.doubted: dict[str, str] = {}  # PO: the invoice that may have used its GR, or not
        self.all_doubted: set[str] = set()  # also a GR there that names an invoice
        self.gaps: dict[str, str] = {}  # PO: a recorded credit memo there is not read, in words
        self.gap_rows: list[tuple[str, dict]] = []  # those, by PO and row
        self.doubts: dict[tuple[int, str], str] = {}  # (row, PO): that, in words
        self.late_rows: set[int] = set()
        self.takers: list[Taker] = []

        # read on the PDFs, by invoice number
        self.splits: dict[str, list[tuple[str, float | None, str]]] = {}
        for inv, refs in (state.get("invoice_refs") or {}).items():
            self.splits[inv] = [
                (str(r[0]), None if r[1] is None else money(r[1]), str(r[2] or "")) for r in refs
            ]
        self.not_duplicates = [
            x for k, m in self.marks.items() if m.status == "wrong" and (x := dup_key_parts(k))
        ]
        self.keywords = {k: _clean_words(v) for k, v in (state.get("keywords") or {}).items()}
        self.items: dict[str, list[dict]] = dict(state.get("invoice_items") or {})
        self.cloud_docs: dict[str, dict] = dict(state.get("aws_docs") or {})
        self.emailed: dict[str, str] = self.rows_now.read(state.get("gr_emailed") or {})

        # what the person said: Wrong hides an item for good, and rejects the number in it
        self.feedback = {(str(i), str(r)): bool(v) for i, r, v in state.get("feedback") or []}
        self.wrong = set(self.rows_now.read(dict.fromkeys(state.get("wrong_keys") or []), put_back))
        self.wrong |= {k for k, m in self.marks.items() if m.status == "wrong"}
        for key in self.wrong:
            parts = split_key(key)
            if parts and parts[2] in ("PR/PO", "GR"):
                for ref in re.findall(r"(?:45|20)\d{8}", parts[3]):
                    self.feedback.setdefault((parts[0], ref), False)

        # learned from the tracker's recorded rows
        self.alias: dict[str, set[int]] = defaultdict(set)  # vendor ID -> SAP suppliers used
        self.history: dict[str, list[tuple[dt.date, str]]] = defaultdict(list)
        for r in tracker.rows:
            if r["_status"] != "Recorded":
                continue
            vid, pos = cell_text(r.get("Vendor ID")), r["_cell"].pos
            if len(pos) == 1 and vid and pos[0] in self.po:
                self.alias[vid].add(self.po[pos[0]]["supplier"])
            when = as_date(r.get("Invoice Date"))
            if when:
                used = cell_text(r.get("PR/PO")).strip()
                self.history[self.vendor_key(r)].append((when, used))
        self.people = sorted(
            {
                n.strip()
                for r in tracker.rows
                if r["_ours"]
                for n in cell_text(r.get("Requestor")).split(",")
                if n.strip()
            }
        )

        # filled by the run
        self.gr_left: dict[str, float] = {}
        self.val_left: dict[str, float] = {}
        self.queue: dict[str, list[tuple[int, float]]] = {}
        self.owned: dict[str, list[tuple[str, float]]] = {}
        self.monthly: dict[str, bool] = {}
        self.used_up: dict[str, list[tuple[str, str, set[str]]]] = {}
        self.recorded_since: list[str] = []
        self.memo_room: dict[str, float] = {}  # PO -> what its waiting credit memos give back
        self.booked: dict[str, list[Memo]] = {}  # the recorded credit memos, by PO
        self._opened: dict[str, Opened] = {}
        self.booked_rows: list[dict] = []  # the ones whose row is not Recorded, on one PO
        self.in_sap: set[str] = set()  # the numbers of the ones from before the exports
        self.exports_day = today
        self.late_memos: dict[str, float] = {}  # PO -> what the ones since the exports give back
        # PO -> room of the ones recorded on the day of the exports: SAP's list may have it already
        self.maybe_room: dict[str, float] = {}
        self._replacements: dict[str, list[dict]] = {}

    def is_late(self, r: dict) -> bool:
        """Recorded on the day of the exports or since: SAP's list may not have it."""
        day = as_date(r.get("Date Recorded"))
        return r["_status"] == "Recorded" and day is not None and day >= self.exports_day

    def names_invoice(self, r: dict) -> bool:
        """The credit memo's number names an invoice, whether or not the tracker has it."""
        number = cell_text(r.get("Invoice #")).strip()
        return credit_names(number) or any(
            x["_net"] > 0 and is_credit_for(number, cell_text(x.get("Invoice #")).strip())
            for x in self.tracker.rows
            if self.same_vendor(r, x)
        )

    @staticmethod
    def same_vendor(a: dict, b: dict) -> bool:
        """The same vendor ID, or the same name when one of them has no ID."""
        mine, other = cell_text(a.get("Vendor ID")), cell_text(b.get("Vendor ID"))
        if mine and other:
            return mine == other
        return same_vendor_name(a.get("Vendor Name"), str(b.get("Vendor Name") or ""))

    # -- what a person noted --------------------
    def stops(self, ref: str, r: dict | None = None) -> bool:
        """The number has a note, so it is not suggested for this row. One that the row has already,
        in its cell, on a line of it that a person gave or as the PO of a cloud account, is no
        suggestion."""
        if ref not in self.noted:
            return False
        if r is None:
            return True
        cell = r["_cell"]
        own = {*cell.pos, *cell.prs, *self.given_on.get(r["_row"], ())}
        own |= {po for x in cell.prs if x in self.pr for po in self.pr[x]["pos"]}
        if self.is_cloud(r):
            own |= {g.po for g in self.setup.cloud_groups}
        return ref not in own

    def why_noted(self, ref: str) -> str:
        what = "PO" if is_po(ref) else "PR"
        return f"AP does not suggest {what} {ref} because of the note on it: {self.noted[ref]}"

    # -- vendors and people --------------------
    @staticmethod
    def vendor_key(r: dict) -> str:
        vid = cell_text(r.get("Vendor ID"))
        return vid or cell_text(r.get("Vendor Name")).strip().lower()

    def vendor_history(self, r: dict) -> Note | None:
        seen = sorted(self.history.get(self.vendor_key(r), []), key=lambda x: x[0])
        if not seen:
            return None
        last = seen[-6:]
        if all(v.upper() == "N/A" for _, v in last):
            n = len(last)
            what = "last recorded invoice" if n == 1 else f"last {n} recorded invoices"
            return Note("history_na", f"This vendor's {what} needed no PO (N/A).")
        when, used = seen[-1]
        return Note(
            "history",
            f"This vendor's last recorded invoice ({fmt_date(when)}) used {used or 'no PR or PO'}.",
        )

    def is_cloud(self, r: dict) -> bool:
        return (
            cell_text(r.get("Vendor ID")) in self.setup.cloud_vendor_ids
            or cell_text(r.get("Vendor Name")).strip().upper() == "AWS"
        )

    def spelled(self, name: str) -> str:
        """A SAP name in the tracker's spelling, where the tracker has the person."""
        clean = person(name)
        return next((n for n in self.people if clean and same_owner(n, clean)), clean)

    def owner_for(self, po: str, default: str = "") -> str:
        """Who posts the GR on a PO: the cloud sheet's owner, the given one, or SAP's receptor."""
        if self.tracker.cloud:
            for r in self.tracker.cloud["items"]:
                if cell_text(r[self.tracker.cloud["po_col"]]).strip() == po and len(r) > 1:
                    owner = cell_text(r[1]).strip()
                    if owner:
                        return owner
        if default:
            return default
        p = self.po.get(po)
        return self.spelled(p["receptor"].split(",")[0]) if p else ""

    # -- POs --------------------
    def _leave_out_closed_lines(self, p: dict) -> None:
        """GR and room on a line with a closed WBS do not count. When every line is closed, the
        whole PO is."""
        closed = [x for x in p["lines"] if self.closed(x["wbs"])]
        p["closed_lines"] = [x["line"] for x in closed]
        if not closed or len(closed) == len(p["lines"]):
            return
        live = [x for x in p["lines"] if x not in closed]
        p["lines"] = live
        p["wbs"], p["cost_center"] = live[0]["wbs"], live[0]["cost_center"]
        p["open_gr"] = total(max(x["open_gr"], 0) for x in live)
        p["over_inv"] = total(-x["open_gr"] for x in live if x["open_gr"] < -CENT)
        p["over_value"] = total(max(-x["left"], 0) for x in live)
        p["left"] = total(max(x["left"], 0) for x in live)

    def room_to_post(self, p: dict) -> float:
        """What can still be received on a PO, without its closed lines. ``lines`` has those only
        when every line is closed: then the whole PO is, and it counts as one. The GR that credit
        memos send back can be received again, as the invoices' own answers have it."""
        back = self.to_send_back(p)
        if not p["closed_lines"] or self.closed(p["lines"][0]["wbs"]):
            return round(p["N"] - p["D"] + back, 2)
        return round(total(max(x["N"] - x["D"], 0) for x in p["lines"]) + back, 2)

    def to_send_back(self, p: dict) -> float:
        """The GR on a PO that is still to be reversed for its credit memos: the waiting ones less
        what is reversed already, the ones recorded since the exports, and of the ones in SAP what
        no invoice has."""
        po = p["po"]
        waiting = round(self.memo_room.get(po, 0.0) + self.late_memos.get(po, 0.0), 2)
        in_sap = sum(m.amount for m in self.opened(po).left if m.seen)
        free = min(in_sap, self.gr_left.get(po, p["open_gr"]))
        return round(max(waiting - p["over_inv"], 0) + max(free, 0), 2)

    def unused(self, po: str) -> list[Piece]:
        """The GR lines that make up a PO's unused GR, with what is left of each."""
        if po in self.pieces:
            return self.pieces[po]
        found = self.opened(po)
        pieces = self.pieces[po] = found.pieces
        waits = [n for n, _ in self.waiting_for(po, self.po[po]["supplier"])]
        for number, amount in found.late:
            before = self._nameless(pieces, number)
            use_up(pieces, number, amount, waits)
            if po in self.may_late and self._nameless(pieces, number) < before - CENT:
                self.doubted[po] = number
        maybe = [replace(p) for p in pieces]  # what may be used is only doubted, never taken
        for number, amount in self.may_late.get(po, []):
            free = [p for p in maybe if not names_another(p.reference, number)]
            before = self._nameless(free, number)
            if amount > total(p.left for p in free) + CENT:  # then it used one that names another
                self.doubted[po] = number
                self.all_doubted.add(po)
            use_up(free, number, amount)
            if self._nameless(free, number) < before - CENT:
                self.doubted[po] = number
        return pieces

    def _receipts(self, po: str) -> list:
        p, closed = self.po[po], set()
        if not self.closed(p["wbs"]):
            closed = {str(x) for x in p["closed_lines"]}
        return [x for x in self.ex.receipts.get(po, []) if x.line not in closed]

    def _recorded(self, po: str) -> list[tuple]:
        """The invoices that SAP has on the PO, as the tracker has them. The amount is 0 when it is
        on others too."""
        found = [
            (
                cell_text(r.get("Invoice #")),
                r["_net"] if r["_cell"].pos == [po] else 0.0,
                as_date(r.get("Invoice Date")),
                as_date(r.get("Date Recorded")),
            )
            for r in self.tracker.recorded_on.get(po, [])
            if r["_net"] >= 0 and r["_row"] not in self.late_rows
        ]  # in an order of their own, so that sorting the tracker changes no answer
        return sorted(found, key=lambda x: (x[2] or dt.date.max, x[0], x[1]))

    def opened(self, po: str) -> Opened:
        """The unused GR of a PO before it is shared out, and the other ways to read it."""
        if po not in self._opened:
            p = self.po[po]
            self._opened[po] = open_pieces(
                po,
                {str(x["line"]): x["open_gr"] for x in p["lines"]},
                self._receipts(po),
                self._recorded(po),
                self.waiting_for(po, p["supplier"]),
                self.monthly.get(po, False),
                sorted(self.booked.get(po, []), key=lambda m: (m.booked, m.number, m.amount)),
                self.late.get(po, []),
            )
        return self._opened[po]

    def doubt_on(self, row: int, pos: list[str] | None = None) -> str:
        """Why AP cannot tell how much GR the row has (on these POs), or nothing."""
        return next((x for (r, po), x in self.doubts.items()
                     if r == row and (pos is None or po in pos)), "")  # fmt: skip

    @staticmethod
    def _nameless(pieces: list[Piece], number: str) -> float:
        return total(p.left for p in pieces if not names(p.reference, number))

    def waiting_for(self, po: str, supplier) -> list[tuple]:
        """The numbers and dates of the vendor's open invoices, and of any other on the PO."""
        return [
            (cell_text(r.get("Invoice #")), as_date(r.get("Invoice Date")))
            for r in self.tracker.rows
            if r["_status"] in WAITING
            and (po in r["_cell"].pos or cell_text(r.get("Vendor ID")) == str(supplier))
        ]

    def free_gr(self, po: str, r: dict) -> float:
        """The unused GR on a PO that no invoice took and that names no other one."""
        number = cell_text(r.get("Invoice #"))
        return total(p.left for p in self.unused(po) if not names_another(p.reference, number))

    def fits(self, po: str, r: dict) -> bool:
        """The PO can be this invoice's: the same company, vendor and currency."""
        return not self.po_checks(po, r)[0]

    def same_vendor_as(self, po: str, r: dict) -> bool:
        return all(x.kind != "wrong_supplier" for x in self.po_checks(po, r)[0])

    def closed(self, wbs: str) -> bool:
        return any(str(wbs or "").startswith(p) for p in self.setup.closed_wbs if p)

    def current(self, wbs: str) -> bool:
        return any(str(wbs or "").startswith(p) for p in self.setup.current_wbs if p)

    def coding(self, po: str) -> str:
        p = self.po.get(po)
        if not p:
            return ""
        cc = f"CC {p['cost_center']}" if p["cost_center"] else ""
        return " / ".join(x for x in (p["wbs"], cc) if x)

    def po_checks(self, num: str, r: dict) -> tuple[list[Note], list[Note]]:
        """(problems that rule the PO out, warnings) for using PO ``num`` on row ``r``."""
        p = self.po[num]
        probs, warns = [], []
        cc = r["_cc"]
        if cc and p["company"] != cc:
            probs.append(
                Note(
                    "wrong_company",
                    f"PO {num} is in company {p['company']}, but the invoice is in {cc}.",
                    po=num,
                )
            )
        vid, name = cell_text(r.get("Vendor ID")), r.get("Vendor Name")
        if vid and str(p["supplier"]) != vid:
            if same_vendor_name(name, p["vendor"]) or p["supplier"] in self.alias.get(vid, set()):
                warns.append(
                    Note(
                        "supplier_id",
                        f"PO {num} is on vendor ID {p['supplier']}, "
                        f"the tracker has {vid}. Record the invoice under "
                        f"{p['supplier']}.",
                        po=num,
                    )
                )
            else:
                probs.append(
                    Note(
                        "wrong_supplier",
                        f"PO {num} belongs to another vendor: {p['vendor']} ({p['supplier']}).",
                        po=num,
                    )
                )
        elif not vid and not same_vendor_name(name, p["vendor"]):
            warns.append(
                Note(
                    "supplier_name",
                    f"PO {num} is for {p['vendor']}. Check that it is this vendor.",
                    po=num,
                )
            )
        cur = cell_text(r.get("Currency")).upper()
        if cur and p["currency"] and cur != p["currency"]:
            probs.append(
                Note(
                    "wrong_currency",
                    f"The invoice is in {cur}, PO {num} is in {p['currency']}.",
                    po=num,
                )
            )
        return probs, warns

    def near_po_numbers(self, bad: str, r: dict) -> list[str]:
        """Real POs of the same company that differ from a mistyped number by one digit."""
        digits = re.sub(r"\D", "", bad)
        vid, name = cell_text(r.get("Vendor ID")), r.get("Vendor Name")
        out = [
            n
            for n, p in self.po.items()
            if (not r["_cc"] or p["company"] == r["_cc"]) and one_digit_away(digits, n)
        ]
        out.sort(
            key=lambda n: (
                str(self.po[n]["supplier"]) != vid,
                not same_vendor_name(name, self.po[n]["vendor"]),
            )
        )
        return out[:3]

    def grs_elsewhere(self, r: dict, own: set[str]) -> list[dict]:
        """GRs whose reference names this invoice but that sit on another PO, in any company:
        probably posted on the wrong one."""
        number = cell_text(r.get("Invoice #"))
        inv = norm_ref(number)
        if len(inv) < 5:
            return []
        core = plain(number)
        by_po = defaultdict(list)
        for _, norm, x in self.ex.references:
            if core in norm and x.po not in own and names(x.reference, number):
                by_po[x.po].append(x)
        # numbers AP makes up (rent, utilities, expenses) are shared by many vendors
        generic = len(re.sub(r"\D", "", inv)) < 6 or bool(
            re.search(r"RENT|ELEC|EXPENSE|UTIL|WATER", inv)
        )
        out = []
        for po in sorted(by_po):
            p = self.po.get(po)
            same = p and (
                str(p["supplier"]) == cell_text(r.get("Vendor ID"))
                or same_vendor_name(r.get("Vendor Name"), p["vendor"])
            )
            if (len(inv) < 8 or generic) and not same:
                continue
            lines = [x for x in by_po[po] if abs(x.amount) > CENT]
            if not lines:
                continue
            first = lines[0]
            out.append(
                {
                    "po": po,
                    "where": f"company {first.company}"
                    if first.company
                    else f"plant {first.plant}, not one of our companies",
                    "amounts": " + ".join(fmt(x.amount, x.currency) for x in lines),
                    "date": max(filter(None, (x.date for x in lines)), default=None),
                    "by": person(first.user),
                    "docs": unique(x.doc for x in lines),
                }
            )
        return out

    def elsewhere_notes(self, r: dict, own: set[str]) -> list[Note]:
        return [
            Note(
                "gr_wrong_po",
                f"{g['by'] or 'Someone'} posted a GR naming this invoice on PO {g['po']} "
                f"({g['where']}): {g['amounts']} on {fmt_date(g['date'])}. That is probably the "
                "wrong PO: reverse it and post it on the right one.",
                po=g["po"],
                who=g["by"],
            )
            for g in self.grs_elsewhere(r, own)
        ]
