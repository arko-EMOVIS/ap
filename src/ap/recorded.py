"""Which invoices a person recorded or paid in SAP before the tracker says so.

Nothing of its own is saved. An act in the history (``ap.activity``) says that a person recorded an
invoice, or that it is not recorded after all, and the act of a stamp says which SAP number AP put
on whose PDF. An act that was undone does not count, so Undo needs nothing more. An invoice leaves
once the tracker has its date.

An invoice's id counts rows when its number and vendor come twice, so it can name another row after
the tracker is sorted. Each act therefore says what the invoice looked like, and is given only to
the invoice that still looks like it.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from ap.listing import alnum
from ap.model import Act, Invoice, Paid, Recorded

KIND = "recorded"


def facts(invoice: Invoice) -> dict[str, Any]:
    return {
        "number": invoice.number,
        "vendor_id": invoice.vendor_id,
        "vendor": invoice.vendor,
        "amount": invoice.amount,
        "date": invoice.invoice_date.isoformat() if invoice.invoice_date else "",
        "file": invoice.file_name,
        "received": invoice.received.isoformat() if invoice.received else "",
    }


def undo_of(invoice: Invoice, yes: bool = True) -> dict[str, Any]:
    out = {"do": KIND, "key": invoice.id, "facts": facts(invoice)}
    return out if yes else {**out, "not": True}


def said(invoice: Invoice, yes: bool = True) -> str:
    what = "Recorded in SAP" if yes else "Not recorded in SAP"
    return f"{what}: {invoice.vendor} {invoice.number}"


def _likeness(saved: dict[str, Any], i: Invoice) -> int:
    """How much of it is the same; 0 when it is another invoice. One thing may have been corrected
    since: the vendor, the amount or the date. Another number needs the same PDF as well: a vendor
    can bill the same amount twice on one day."""
    now = facts(i)

    def same(name: str) -> bool:
        return bool(alnum(now[name])) and alnum(now[name]) == alnum(saved.get(name))

    number, vendor = same("number"), same("vendor_id") or same("vendor")
    amount, day = saved.get("amount") == i.amount, same("date")
    alike = number + vendor + amount + day
    if alike < 3 or not (number or same("file")):
        return 0
    return 2 * alike + same("file")


def find(saved: Any, key: Any, invoices: list[Invoice]) -> str:
    """The id today of the invoice an act was about. All rows count, also those no longer ready:
    the other row of a pair must not take over what was said of the one that left."""
    if not isinstance(saved, dict):
        return ""
    best, found = 0, ""
    for i in invoices:
        n = _likeness(saved, i)
        if n > best or n and n == best and i.id == key:
            best, found = n, i.id
    return found


def waiting(acts: Iterable[Act], invoices: Iterable[Invoice]) -> dict[str, Recorded]:
    """By invoice id, for what the tracker does not call recorded yet, and for what AP stamped and
    the tracker has no Date Recorded for. ``invoices`` is the whole tracker, ``acts`` is newest
    first. The newest act wins, and a stamp adds its SAP number."""
    invoices = list(invoices)
    ready = {i.id for i in invoices if i.record is not None}  # open: ready to record or not
    dateless = {i.id for i in invoices if i.date_recorded is None}
    typed: dict[str, Recorded] = {}
    stamped: dict[str, Recorded] = {}
    over: set[str] = set()  # said to be not recorded: what came before does not count
    for act in acts:
        if act.undone is not None or not act.undo:
            continue
        if act.kind == KIND:
            whose = find(act.undo.get("facts"), act.undo.get("key"), invoices)
            if act.undo.get("not"):
                over.add(whose)
            elif whose not in over:
                typed.setdefault(whose, Recorded(at=act.at, act=act.id))
        elif act.kind == "stamp":
            for f in act.undo.get("files", ()):
                if isinstance(f, dict) and f.get("sap") and not f.get("paid") and not f.get("open"):
                    whose = find(f.get("facts"), f.get("invoice"), invoices)
                    if whose not in over:
                        one = Recorded(at=act.at, act=act.id, sap=f["sap"], stamp=act.id)
                        stamped.setdefault(whose, one)
    out = {}
    for key in ready & typed.keys() | (ready | dateless) & stamped.keys():
        one, had = typed.get(key) or stamped[key], stamped.get(key)
        out[key] = one.model_copy(
            update={"sap": had.sap if had else "", "stamp": had.stamp if had else ""}
        )
    return out


def paid(acts: Iterable[Act], invoices: Iterable[Invoice]) -> dict[str, Paid]:
    """By invoice id: a payment AP stamped, for as long as the tracker has no Payment Date."""
    invoices = list(invoices)
    out: dict[str, Paid] = {}
    for act in acts:
        if act.kind != "stamp" or act.undone is not None or not act.undo:
            continue
        for f in act.undo.get("files", ()):
            if isinstance(f, dict) and f.get("paid") and f.get("day") and not f.get("open"):
                whose = find(f.get("facts"), f.get("invoice"), invoices)
                if whose:
                    out.setdefault(whose, Paid(at=act.at, act=act.id, sap=f["paid"], day=f["day"]))
    return {i.id: out[i.id] for i in invoices if i.id in out and i.payment_date is None}
