"""Made-up reminder data: people in the Directory (only if no module made them yet), who receives
the goods receipt for a few POs, and some reminders sent in the past days, so the spam guard
(a person emailed yesterday is Held), the manager copy (a third reminder) and the Check status
(a person with no email) all show. Everything is invented; emails end in ``.invalid``."""

from __future__ import annotations

from datetime import timedelta

from ap.app import reminders_service as rs
from ap.app.demo import DemoContext
from ap.io.store import PROGRAM
from ap.record import HistoryAction, Status

# (name, email, manager, department)
PEOPLE = [
    ("Pat Example", "pat.example@example.invalid", "Morgan Manager", "Accounts Payable"),
    ("Sam Sample", "sam.sample@example.invalid", "Morgan Manager", "Finance"),
    ("Alex Placeholder", "alex.placeholder@example.invalid", "Casey Chief", "Operations"),
    ("Robin Testcase", None, "Casey Chief", "Operations"),
    ("Jordan Demo", "jordan.demo@example.invalid", "Riley Lead", "Facilities"),
    ("Taylor Mockup", "taylor.mockup@example.invalid", "Riley Lead", "Facilities"),
    ("Morgan Manager", "morgan.manager@example.invalid", None, "Finance"),
    ("Casey Chief", "casey.chief@example.invalid", None, "Operations"),
    ("Riley Lead", "riley.lead@example.invalid", None, "Facilities"),
    ("Drew Approver", "drew.approver@example.invalid", "Morgan Manager", "Procurement"),
]


def seed(ctx: DemoContext) -> None:
    store = ctx.store
    if not store.records("settings", "person"):
        for name, email, manager, dept in PEOPLE:
            store.add_record("settings", "person", name, {
                "name": name, "email": email, "manager": manager, "department": dept,
                "active": True}, by=PROGRAM)
    items = rs.build_items(store.list_invoices(), {}, [], ctx.today)
    # one invoice nobody asked for: its line shows as "Check", never guessed
    orphan = next((i for i in items if i.kind == "missing_po" and i.line_no == 0), None)
    if orphan is not None:
        with ctx.at(ctx.today - timedelta(days=3)):
            store.update_invoice(orphan.invoice_id, {"requestor": None}, by=ctx.user)
    items = rs.build_items(store.list_invoices(), {}, [], ctx.today)
    gr_pos = []
    for it in items:
        if it.kind == "missing_gr" and it.po and it.po not in gr_pos:
            gr_pos.append(it.po)
    for po, who in zip(gr_pos[:3], ["Jordan Demo", "Taylor Mockup", "Jordan Demo"], strict=False):
        store.add_record(rs.AREA, "receptor", po, {"name": who}, by=PROGRAM,
                         note="Receptor from the PO list (made up)")
    items = rs.build_items(store.list_invoices(),
                           rs.receptors(store.records(rs.AREA, "receptor")), [], ctx.today)
    # who was reminded, and how many days ago (each number is one earlier reminder)
    past = {"Sam Sample": [1], "Alex Placeholder": [9, 4], "Jordan Demo": [6],
            "Taylor Mockup": [3], "Pat Example": [12]}
    emails = {name.casefold(): email for name, email, *_ in PEOPLE}
    for it in items:
        for back in past.get(it.person, []):
            when = ctx.today - timedelta(days=back)
            with ctx.at(when):
                store.add_record(
                    rs.AREA, "sent", f"{when.isoformat()}|{it.key}",
                    {"item_key": it.key, "person": it.person,
                     "to": emails.get(it.person.casefold()), "cc": [], "kind": it.kind,
                     "line_no": it.line_no, "reminder_no": 1, "mode": "sent",
                     "sent_on": when.isoformat(), "amount": rs.money_text(it.amount),
                     "currency": it.currency, "file": None},
                    by=ctx.user, invoice_id=it.invoice_id)

    # earlier reminders that worked: invoices now Ready, reminded a few days before they moved
    acted = 0
    for inv in store.list_invoices(statuses=[Status.READY]):
        who = (inv.requestor or "").strip()
        moved = [h.at.date() for h in store.history(inv.id)
                 if h.action == HistoryAction.STATUS and h.new == Status.READY.value]
        if not who or not moved or acted >= 5:
            continue
        when = moved[0] - timedelta(days=2 + acted % 3)
        key = f"{inv.id}:0:missing_gr"
        with ctx.at(when):
            store.add_record(
                rs.AREA, "sent", f"{when.isoformat()}|{key}",
                {"item_key": key, "person": who, "to": emails.get(who.casefold()), "cc": [],
                 "kind": "missing_gr", "line_no": 0, "reminder_no": 1, "mode": "sent",
                 "sent_on": when.isoformat(), "amount": rs.money_text(inv.amount),
                 "currency": inv.currency, "file": None},
                by=ctx.user, invoice_id=inv.id)
        acted += 1
