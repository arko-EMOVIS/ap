"""Record in SAP: which invoices a person recorded in SAP before the tracker says so.

Nothing of its own is saved. An act in the history (``ap.activity``) says that a person recorded an
invoice, and the act of a stamp says which SAP number AP put on whose PDF. An act that was undone
does not count, so Undo needs nothing more. An invoice leaves once the tracker has its date.
"""

from __future__ import annotations

from collections.abc import Iterable

from ap.model import Act, Invoice, Recorded

KIND = "recorded"


def undo_of(invoice: Invoice) -> dict[str, str]:
    return {"do": KIND, "key": invoice.id}


def said(invoice: Invoice) -> str:
    return f"Recorded in SAP: {invoice.vendor} {invoice.number}"


def waiting(acts: Iterable[Act], invoices: Iterable[Invoice]) -> dict[str, Recorded]:
    """By invoice id, for what the tracker still calls Ready to Record. The newest act wins, and
    a stamp adds its SAP number. ``acts`` is newest first."""
    ready = {i.id for i in invoices if i.record is not None}
    typed: dict[str, Recorded] = {}
    stamped: dict[str, Recorded] = {}
    for act in acts if ready else ():
        if act.undone is not None or not act.undo:
            continue
        if act.kind == KIND:
            typed.setdefault(str(act.undo.get("key")), Recorded(at=act.at, act=act.id))
        elif act.kind == "stamp":
            for f in act.undo.get("files", ()):
                if isinstance(f, dict) and f.get("sap") and f.get("invoice"):
                    one = Recorded(at=act.at, act=act.id, sap=f["sap"])
                    stamped.setdefault(f["invoice"], one)
    out = {}
    for key in ready & (typed.keys() | stamped.keys()):
        one = typed.get(key) or stamped[key]
        out[key] = one.model_copy(update={"sap": stamped[key].sap if key in stamped else ""})
    return out
