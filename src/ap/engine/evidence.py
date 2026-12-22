"""The proof beside each answer: every GR on a PO and the invoice it counts for, and the
"Does It Match?" lines. Where SAP and the rules do not say, it says "Not known"."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

from ap.model import Check, GrDoc

from .claims import newest_first, reversals
from .context import Item
from .decisions import Decision
from .loading import Receipt
from .matching import Match
from .references import names, names_another
from .util import (
    CENT,
    as_date,
    cell_text,
    fmt,
    is_po,
    money,
    person,
    same_owner,
    same_vendor_name,
    tolerance,
    unique,
)

UNKNOWN = "Not known"
UNUSED = "Not used yet"
INVOICED = "Already invoiced"
CLOSED = "Does not count, closed WBS"
_STATUS = {
    "approved": "Approved",
    "without release strategy": "Without Release Strategy",
    "awaiting aproval": "Awaiting Approval",
    "awaiting approval": "Awaiting Approval",
    "hold": "On Hold",
    "cancelled": "Cancelled",
}


def status_words(s: str) -> str:
    """SAP's words, spelled properly."""
    return ", ".join(_STATUS.get(x.strip().lower(), x.strip()) for x in (s or "").split("/"))


@dataclass
class PoGrs:
    docs: list[GrDoc] = field(default_factory=list)  # newest first
    by_row: dict[int, list[tuple[Receipt, float]]] = field(default_factory=dict)


class Evidence:
    def __init__(self, m: Match, ids: dict[int, str]):
        self.m, self.ctx, self.ids = m, m.ctx, ids
        self._pos: dict[str, PoGrs] = {}
        self._by_vendor: dict[str, list[dict]] = defaultdict(list)
        for r in self.ctx.tracker.rows:
            if r["_status"] == "Recorded" and cell_text(r.get("Vendor ID")):
                self._by_vendor[cell_text(r.get("Vendor ID"))].append(r)

    # -- every GR on a PO ---------------------------------------------------------------------
    def grs(self, po: str) -> PoGrs:
        if po not in self._pos:
            self._pos[po] = self._work_out(po)
        return self._pos[po]

    def _work_out(self, po: str) -> PoGrs:
        rows = newest_first(self.ctx.ex.receipts.get(po, []))
        said: dict[int, tuple[str, str]] = _reversals(rows)
        by_row: dict[int, list[tuple[Receipt, float]]] = defaultdict(list)
        used, unused = self._open(po)
        for x, amount, item in used:
            by_row[item.row["_row"]].append((x, amount))
        for x in rows:
            takers = [(a, i) for y, a, i in used if y is x]
            if takers:
                first = takers[0][1]
                if len(takers) == 1 and x.amount - takers[0][0] <= CENT:
                    label = self._waits(first)
                else:  # only a part of the GR counts, or it is shared
                    label = "; ".join(f"{self._waits(i)} ({fmt(a, x.currency)})" for a, i in takers)
                said[id(x)] = (self.ids.get(first.row["_row"], ""), label)
            elif id(x) in said:
                continue
            elif id(x) in unused:
                said[id(x)] = ("", UNUSED)
        p = self.ctx.po.get(po)
        if p and p["closed_lines"] and not self.ctx.closed(p["wbs"]):
            closed = {str(x) for x in p["closed_lines"]}
            for x in rows:
                if x.line in closed:
                    said.setdefault(id(x), ("", CLOSED))
        self._recorded(po, [x for x in rows if id(x) not in said], said)
        if p and p["open_gr"] <= CENT:  # SAP has invoiced all of it, for which invoice is not known
            for x in rows:
                said.setdefault(id(x), ("", INVOICED))
        docs = [
            GrDoc(
                doc=x.doc,
                date=x.date,
                reference=x.reference,
                amount=x.amount,
                currency=x.currency,
                posted_by=self._who(x),
                text=x.text,
                counts_for=said.get(id(x), ("", ""))[0],
                counts_label=said.get(id(x), ("", UNKNOWN))[1],
            )
            for x in rows
        ]
        return PoGrs(docs, dict(by_row))

    def _who(self, x: Receipt) -> str:
        """The tracker's spelling when SAP's receptor or the requestor is the same person."""
        name = person(x.user)
        known = [n for n in self.ctx.people if name and same_owner(n, name)]
        same = [n for n in known if n.split()[0].lower() == name.split()[0].lower()]
        return (same or (known if len(known) == 1 else [name]))[0]

    @staticmethod
    def _waits(item: Item) -> str:
        ready = item.row["_status"] == "Ready to Record"
        return f"{item.number}, {'ready to record' if ready else 'waiting'}"

    def _open(self, po: str) -> tuple[list[tuple[Receipt, float, Item]], set[int]]:
        """(counted receipts, unused ones) of a PO's unused GR, as the run shared it out."""
        used: dict[tuple[int, int], list] = {}
        for t in self.ctx.takers:
            for u in t.got:
                if u.piece.po == po and u.piece.receipt:
                    k = (id(u.piece.receipt), t.row)
                    was = used.setdefault(k, [u.piece.receipt, 0.0, self.m.items[t.row]])
                    was[1] = round(was[1] + u.amount, 2)
        taken = {k[0] for k in used}
        pieces = self.ctx.unused(po) if po in self.ctx.po else []
        free = {id(p.receipt) for p in pieces if p.receipt and p.left > CENT}
        return [tuple(x) for x in used.values()], free - taken

    def _recorded(self, po: str, rows: list[Receipt], said: dict) -> None:
        """GRs that are already invoiced: for the recorded invoice the reference names, or the
        only one with that amount."""
        on_po = self.ctx.tracker.recorded_on.get(po, [])
        p = self.ctx.po.get(po)
        near = on_po + (self._by_vendor.get(str(p["supplier"]), []) if p else [])
        left = []
        for x in rows:
            hit = [r for r in near if x.reference and names(x.reference, r.get("Invoice #"))]
            if hit and x.amount > 0:
                said[id(x)] = self._done(max(hit, key=lambda r: len(cell_text(r["Invoice #"]))))
            else:
                left.append(x)
        named = {v[0] for v in said.values()}
        free = [r for r in on_po if self.ids.get(r["_row"]) not in named]
        for x in left:
            same = [
                r for r in free if len(r["_cell"].pos) == 1 and abs(r["_net"] - x.amount) < CENT
            ]
            alike = [y for y in left if abs(y.amount - x.amount) < CENT]
            if len(same) == 1 and len(alike) == 1:
                said[id(x)] = self._done(same[0])

    def _done(self, r: dict) -> tuple[str, str]:
        word = "paid" if as_date(r.get("Payment Date")) else "recorded"
        number = cell_text(r.get("Invoice #")).strip()
        return self.ids.get(r["_row"], ""), f"{number}, {word}"

    def counted(self, d: Decision) -> list[tuple[Receipt, float]]:
        """The GR lines that count for one invoice, oldest first."""
        out = [x for po in unique(d.pos) for x in self.grs(po).by_row.get(d.row, [])]
        return sorted(out, key=lambda x: (x[0].date or as_date("1900-01-01"), x[0].doc))

    # -- "Does It Match?" -------------------------------------------------------------------------
    def vendor_check(self, r: dict, supplier: int | None, name: str) -> Check:
        vid = cell_text(r.get("Vendor ID"))
        if not supplier:
            return Check(
                label="Vendor ID", invoice=vid or "Blank", sap="Not assigned yet", result="check"
            )
        if vid == str(supplier):
            return Check(label="Vendor ID", invoice=vid, sap=vid, result="ok")
        alias = supplier in self.ctx.alias.get(vid, set())
        same = alias or same_vendor_name(r.get("Vendor Name"), name)
        note = (
            "Same vendor, another ID. Record the invoice under the PO's vendor ID."
            if same
            else f"SAP says {name.rstrip('.')}."
        )
        return Check(
            label="Vendor ID",
            invoice=vid or "Blank",
            sap=str(supplier),
            result="check" if same or not vid else "wrong",
            note=note,
        )

    def _basics(self, r: dict, x: dict) -> list[Check]:
        """Only shown when they do not match: company and currency."""
        out = []
        if r["_cc"] and x["company"] != r["_cc"]:
            out.append(
                Check(label="Company", invoice=str(r["_cc"]), sap=str(x["company"]), result="wrong")
            )
        cur = cell_text(r.get("Currency")).upper()
        if cur and x["currency"] and x["currency"] != cur:
            out.append(Check(label="Currency", invoice=cur, sap=x["currency"], result="wrong"))
        return out

    def _po_line(self, po: str, printed: bool = False) -> Check:
        p = self.ctx.po.get(po)
        if not p:
            return Check(label="PO", invoice=po, sap="Not in today's PO list", result="check")
        if self.ctx.closed(p["wbs"]):
            return Check(
                label="PO",
                invoice=po,
                sap=status_words(p["status"]),
                result="wrong",
                note="It is on a closed WBS.",
            )
        return Check(
            label="PO",
            invoice=po,
            sap=status_words(p["status"]),
            result="ok" if p["usable"] else "check",
            note="Printed on the invoice."
            if printed
            else ""
            if p["usable"]
            else "No GR can be posted until it is approved.",
        )

    @staticmethod
    def amount_label(r: dict) -> str:
        taxed = abs(r["_net"] - _amount(r)) > CENT
        return "Amount Before GST and QST" if taxed else "Amount"

    def _room(self, label: str, need: float, room: float, cur: str) -> Check:
        ok = need <= room + tolerance(need)
        return Check(
            label=label,
            invoice=fmt(need, cur),
            sap=f"{fmt(max(room, 0), cur)} left",
            result="ok" if ok else "wrong",
            note="" if ok else f"{fmt(need - max(room, 0), cur)} short.",
        )

    @staticmethod
    def _low(d: Decision, room: Check) -> None:
        """What this invoice leaves on the PO, when that is little."""
        note = d.note("running_low", "used_up")
        if note and room.result == "ok":
            flag = "PO Running Low" if note.kind == "running_low" else "PO Used Up"
            room.note = f"{flag}. {note.text}"

    def ref_checks(self, d: Decision, ref: str, words: set[str], *, suggested: bool) -> list[Check]:
        """A PR or PO against the invoice."""
        r, ctx, cur, net = d.item.row, self.ctx, d.currency, d.net
        if is_po(ref):
            p = ctx.po.get(ref)
            printed = ref in [x[0] for x in ctx.splits.get(d.item.number, [])]
            out = [self._po_line(ref, printed)]
            if p:
                out += [self.vendor_check(r, p["supplier"], p["vendor"]), *self._basics(r, p)]
                a = d.item.alloc.get(ref)
                if a and "val_before" in a:
                    out.append(self._room("Room on the PO", a["takes"], a["val_before"], cur))
                    if len(d.pos) == 1:
                        self._low(d, out[-1])
                elif net > 0 and (suggested or ref not in d.pos):
                    room = ctx.val_left.get(ref, p["left"])
                    out.append(self._room("Room on the PO", net, room, cur))
            text = p["texts"] if p else ""
        else:
            q = ctx.pr.get(ref)
            if not q:
                return [
                    Check(
                        label="PR",
                        invoice=ref,
                        sap="Not in the PR exports",
                        result="check",
                        note="Check the number.",
                    )
                ]
            bad = all(s.lower() in ("cancelled",) for s in q["statuses"])
            out = [
                Check(
                    label="PR",
                    invoice=ref,
                    sap=status_words("/".join(q["statuses"])),
                    result="wrong" if bad else "ok",
                ),
                self.vendor_check(r, q["supplier"], q["vendor"]),
                *self._basics(r, q),
            ]
            if net > 0:
                same = abs(q["total"] - net) <= tolerance(net)
                enough = q["total"] + tolerance(net) >= net
                out.append(
                    Check(
                        label=self.amount_label(r),
                        invoice=fmt(net, cur),
                        sap=fmt(q["total"], cur),
                        result="ok" if enough else "check",
                        note=""
                        if same
                        else "The PR is larger: it may cover several invoices."
                        if enough
                        else "The PR is smaller than the invoice.",
                    )
                )
            text = q["text"]
        if suggested and text:
            said = cell_text(r.get("Description")) or "No description"
            out.append(
                Check(
                    label="Words",
                    invoice=said[:80],
                    sap=text[:80],
                    result="ok" if words else "check",
                    note=f"Both say {', '.join(sorted(words)[:3])}."
                    if words
                    else "No telling word in common.",
                )
            )
        return out

    def gr_checks(self, d: Decision, got: list[tuple[Receipt, float]]) -> list[Check]:
        """The invoice against the GRs that count for it."""
        r, ctx, cur, net, item = d.item.row, self.ctx, d.currency, d.net, d.item
        out: list[Check] = []
        known = [po for po in d.pos if po in ctx.po]
        if item.split and len(item.split.shares) > 1:
            for po, need in item.split.shares.items():
                a = item.alloc.get(po)
                has = a["gr_before"] if a and "gr_before" in a else 0.0
                out.append(self._gr_amount(f"PO {po}", need, min(has, need), cur))
            if item.split.no_po > CENT:
                out.append(
                    Check(
                        label="No PO Yet",
                        invoice=fmt(item.split.no_po, cur),
                        sap="No PO",
                        result="ok" if d.gr == "Yes" else "check",
                    )
                )
        elif item.pool:
            for po, (gr, _) in item.pool["per_po"].items():
                out.append(
                    Check(
                        label=f"PO {po}",
                        invoice="Share not known",
                        sap=f"{fmt(gr, cur)} of GR" if gr > CENT else "No unused GR",
                        result="ok" if d.gr == "Yes" else "check",
                    )
                )
        elif d.pos:
            out.append(self._po_line(d.pos[0]))
        if len(known) == 1 or (known and len({ctx.po[po]["supplier"] for po in known}) == 1):
            p = ctx.po[known[0]]
            out += [self.vendor_check(r, p["supplier"], p["vendor"]), *self._basics(r, p)]
        if got and net > 0:
            out.append(_reference(item.number, [x for x, _ in got]))
        a = item.alloc.get(known[0]) if len(known) == 1 else None
        if net < 0:
            if a and a["credit"]:
                ok = a["room"] + tolerance(net) >= -net
                out.append(
                    Check(
                        label="GR Reversal",
                        invoice=fmt(-net, cur),
                        sap=fmt(a["room"], cur),
                        result="ok" if ok else "wrong",
                    )
                )
            return out
        less = [(cell_text(c.get("Invoice #")), -c["_net"]) for c in item.credit_mates]
        unseen = round((item.split.credits if item.split else 0) - sum(a for _, a in less), 2)
        if unseen > CENT:
            less.append(("On the PDF", unseen))
        line = room = None
        if a and "gr_before" in a:
            line = self._gr_amount(self.amount_label(r), net, a["gr_before"], cur, a["less"])
            amounts = [x for _, x in got]
            if 1 < len(amounts) <= 3 and abs(sum(amounts) - a["gr_before"]) <= CENT:
                line.sap = " + ".join(fmt(x, cur) for x in amounts)
            room = self._room("Room on the PO", net, a["val_before"] + net - a["takes"], cur)
            guessed = a["takes"] - a["need"]  # the credit memo's part is not in SAP yet
            room.sap = f"{fmt(max(a['val_before'] - guessed, 0), cur)} left"
            if a["less"] and room.result == "ok":
                room.note = "Enough for the invoice less its credit memo."
            self._low(d, room)
        elif len(known) != 1 and d.open_gr is not None:
            off = item.split.credits if item.split else 0.0
            line = self._gr_amount(self.amount_label(r), net, d.open_gr, cur, off)
        if line and d.gr == "Yes" and line.result != "ok":  # short, but within the tolerance
            line.result = "ok"
            line.note = "The invoices are covered together, within the tolerance."
        elif line and d.gr != "Yes" and all(c.result == "ok" for c in [*out, line, room] if c):
            line.result = "check"
        out += [line] if line else []
        for number, amount in less if line else []:
            guess = number in [cell_text(c.get("Invoice #")) for c in item.guess_mates]
            out.append(
                Check(
                    label="Credit Memo",
                    invoice=f"{number}, {fmt(-amount, cur)}",
                    sap="AP's best guess" if guess else "Recorded together",
                    result="check" if guess else "ok",
                    note="It does not name its invoice." if guess else "",
                )
            )
        return out + ([room] if room else [])

    @staticmethod
    def _gr_amount(label: str, need: float, has: float, cur: str, less: float = 0.0) -> Check:
        """``less``: credit memos recorded with the invoice, which the GR does not have to cover."""
        short = round(need - less - has, 2)
        if short <= CENT:
            note = "The PO has more unused GR than this." if -short > CENT and not less else ""
            if less:
                note = "The GR covers the invoice less its credit memo."
            result = "ok"
        elif short <= tolerance(need - less) and has > CENT:
            result, note = "ok", f"{fmt(short, cur)} short, within the tolerance."
        else:
            result, note = ("check" if has > CENT else "wrong"), f"{fmt(short, cur)} missing."
        sap = fmt(has, cur) if has > CENT else "No unused GR"
        return Check(label=label, invoice=fmt(need, cur), sap=sap, result=result, note=note)


def _amount(r: dict) -> float:
    return money(r.get("Amount"))


def _reference(number: str, rows: list[Receipt]) -> Check:
    refs = unique(x.reference for x in rows)
    named = [x for x in refs if names(x, number)]
    shown = ", ".join(x or "Blank" for x in refs[:3]) + (" and more" if len(refs) > 3 else "")
    if len(named) == len(refs):
        return Check(label="Reference", invoice=number, sap=shown, result="ok")
    if not any(refs):
        note = "The GR does not name an invoice."
    elif named:
        note = "Not every GR names this invoice."
    elif any(names_another(x, number) for x in refs):
        note = "The GR names another invoice."
    else:
        note = "The GR's reference is not this invoice number."
    return Check(label="Reference", invoice=number, sap=shown, result="check", note=note)


def _reversals(rows: list[Receipt]) -> dict[int, tuple[str, str]]:
    """Each reversal and the receipt it cancels."""
    back, gone, maybe = reversals(rows)
    return (
        dict.fromkeys(back, ("", "Reversal"))
        | dict.fromkeys(gone, ("", "Reversed"))
        | dict.fromkeys(maybe, ("", "May be the reversed one"))
    )
