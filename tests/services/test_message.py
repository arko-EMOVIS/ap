"""One person's reminder email: the wording, the arithmetic, and nothing from the data as HTML."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime
from html.parser import HTMLParser

import pytest

import ap.engine
from ap.app.bridge import Api
from ap.demo import build_world
from ap.engine.posting import where_to_post
from ap.message import compose, deadline, money, split_by_po
from ap.model import (
    Invoice,
    Person,
    PurchaseOrder,
    ReminderPerson,
    ReminderRow,
    ReminderSettings,
    RunInfo,
    Share,
    SharedInvoice,
    ShareLine,
    Snapshot,
)

TODAY = date(2026, 12, 22)
MAIN, SECOND = "4599000001", "4599000002"
PRIYA = Person(
    name="Priya Nair",
    email="priya@example.com",
    manager="Elena Voss",
    manager_email="elena@example.com",
)


def invoice(number: str, day=date(2026, 12, 1), vendor="Halden Fiber", **kw) -> Invoice:
    amount = kw.pop("amount", 100.0)
    base = {
        "id": f"{number}|900101", "row": 3, "company": "1391", "vendor_id": "900101",
        "vendor": vendor, "number": number, "invoice_date": day, "received": day,
        "currency": "USD", "amount": amount, "net": amount, "requestor": "Priya Nair",
        "description": "", "prpo": "", "gr": "No", "stage": "waiting_gr",
        "file_name": f"{vendor} Inv. {number}", "file_id": f"f-{number}",
    }  # fmt: skip
    return Invoice(**base | kw)


def ask(i: Invoice, missing: str, **kw) -> ReminderRow:
    base = {
        "id": i.id, "invoice_id": i.id, "missing": missing, "amount": i.amount,
        "currency": i.currency, "days": 21, "file_id": i.file_id,
    }  # fmt: skip
    return ReminderRow(**base | kw)


def order(number: str, value: float, received: float = 0, **kw) -> PurchaseOrder:
    base = {
        "number": number, "company": "1391", "vendor": "Nimbus Cloud", "vendor_id": "900101",
        "status": "Approved", "usable": True, "currency": "USD", "text": "", "owner": "Priya Nair",
        "value": value, "received": received, "invoiced": 0, "open_gr": 0, "left": value,
        "left_after": 0, "lane": "ok", "room": round(value - received, 2),
    }  # fmt: skip
    return PurchaseOrder(**base | kw)


def snapshot(invoices, shared=(), pos=()) -> Snapshot:
    run = RunInfo(today=TODAY, refreshed_at=datetime(2026, 12, 22, tzinfo=UTC))
    return Snapshot(run=run, invoices=list(invoices), shared=list(shared), pos=list(pos))


def placed(snap: Snapshot) -> Snapshot:
    """The room on the POs shared out, as the engine does it."""
    days = {i.id: (i.invoice_date or date.max, i.number) for i in snap.invoices}
    turns = sorted(snap.shared, key=lambda s: days[s.invoice_id])
    where_to_post([x for s in turns for x in s.shares], snap.pos)
    return snap


def send(rows, snap, settings=None, cc_manager=False, person=PRIYA, today=TODAY):
    who = ReminderPerson(person=person, rows=rows)
    return compose(
        who, placed(snap), settings or ReminderSettings(), cc_manager=cc_manager, today=today
    )


def share(number: str, lines, *, gr=0.0, room=0.0, short=0.0, pos=(MAIN, SECOND), group="WEB"):
    lines = [ShareLine(item=i, account=a, page=p, amount=x) for i, a, p, x in lines]
    billed = round(sum(x.amount for x in lines), 2)
    return Share(
        key=f"{number}|900101|GRREQ|{group}", person="Priya Nair", group=group, pos=list(pos),
        lines=lines, billed=billed, grs=[], existing_gr=gr, to_post=round(billed - gr, 2),
        room=room, short=short,
    )  # fmt: skip


def two_months():
    """October partly posted, a credit memo each month, and two POs short by 131.08."""
    october, november = invoice("7001", date(2026, 11, 3)), invoice("7002", date(2026, 12, 3))
    first = share(
        "7001",
        [("web_public", "999000000041", 3, 1000.10), ("web_preview", "999000000042", 4, 500.20),
         ("web_public, credit memo 7101", "999000000041", 2, -100.05)],
        gr=400.25, room=1900.0, short=131.08,
    )  # fmt: skip
    second = share(
        "7002",
        [("web_public", "999000000041", 5, 1100.33), ("web_preview", "999000000042", 6, 0.75),
         ("web_public, credit memo 7102", "999000000041", 2, -70.0)],
        room=1900.0, short=131.08,
    )  # fmt: skip
    shared = [
        SharedInvoice(invoice_id=i.id, period=m, currency="USD", total=9000, shares=[s])
        for i, m, s in ((november, "November 2026", second), (october, "October 2026", first))
    ]
    pos = [order(MAIN, 5000, 3700), order(SECOND, 700, 100)]
    rows = [
        ask(i, "GR", id=s.key, amount=s.to_post, pos=s.pos, days=d)
        for i, s, d in ((october, first, 49), (november, second, 19))
    ]
    return rows, snapshot([october, november], shared, pos)


class Tables(HTMLParser):
    """The tables of a message, as text, and a check that every tag is closed in order."""

    def __init__(self, html: str) -> None:
        super().__init__()
        self.tables, self.open, self.tags = [], [], set()
        self.feed(html)
        assert self.open == []

    def handle_starttag(self, tag, attrs):
        self.tags.add(tag)
        assert not {k for k, _ in attrs if k.startswith("on") or k == "class"}
        if tag not in ("br", "meta"):
            self.open.append(tag)
        if tag == "table":
            self.tables.append([])
        elif tag == "tr":
            self.tables[-1].append([])
        elif tag == "td":
            self.tables[-1][-1].append("")
        elif tag == "br" and "td" in self.open:
            self.tables[-1][-1][-1] += "\n"

    def handle_endtag(self, tag):
        assert self.open.pop() == tag

    def handle_data(self, data):
        if "td" in self.open:
            self.tables[-1][-1][-1] += data


def tables(html: str) -> list[list[list[str]]]:
    return Tables(html).tables


# -- shared invoices: the arithmetic -----------------------------------------------------------
def test_two_months_two_pos_and_a_credit_memo_add_up_to_the_cent():
    rows, snap = two_months()
    m = send(rows, snap)
    main, shared = tables(m.html)
    assert [r[4] for r in main[1:]] == ["$1,000.00", "$1,031.08"]
    months = {r[0]: r[-3:] for r in shared}
    assert shared[0] == ["Account", "Account ID", "PO", "October 2026", "November 2026", "Total"]
    assert months["Invoice #"] == ["7001", "7002", "\xa0"]
    assert months["web_public"] == [
        "page 3\xa0\xa0 $1,000.10", "page 5\xa0\xa0 $1,100.33", "$2,100.43",
    ]  # fmt: skip
    assert months["Credit memos"] == [
        "7101, page 2\xa0\xa0 $(100.05)", "7102, page 2\xa0\xa0 $(70.00)", "$(170.05)",
    ]  # fmt: skip
    assert months["Your Part"] == ["$1,400.25", "$1,031.08", "$2,431.33"]
    assert months["GR Already in SAP"] == ["$(400.25)", "None", "$(400.25)"]
    assert months["GR to Post"] == ["$1,000.00", "$1,031.08", "$2,031.08"]
    # the main PO has room for 1,300 and the second for 600: the oldest invoice takes the main one
    assert months[f"Post on PO {MAIN}"] == ["$1,000.00", "$300.00", "$1,300.00"]
    assert months[f"Post on PO {SECOND}"] == ["\xa0", "$600.00", "$600.00"]
    assert months["Needs a new PO"] == ["\xa0", "$131.08", "$131.08"]
    assert shared[2][2] == f"{MAIN}\n{SECOND}"
    assert "Please submit an additional PO for the remaining amount." in m.text
    assert m.subject == "Action Required: Invoices Missing PO / GR (2 missing GR)"


def test_every_split_adds_up_and_stays_inside_the_room():
    rows, snap = two_months()
    for po_room in (0, 0.01, 999.99, 1000, 2031.07, 2031.08, 9999):
        for x in snap.shared:
            x.shares[0].room = po_room
        snap.pos = [order(MAIN, po_room / 3), order(SECOND, po_room)]
        parts = split_by_po(placed(snap)).values()
        for p in parts:
            assert round(sum(p.on.values()) + p.new, 2) == p.share.to_post
        posted = round(sum(sum(p.on.values()) for p in parts), 2)
        assert posted == min(round(po_room, 2), 2031.08)


def test_an_unticked_month_still_uses_its_room():
    rows, snap = two_months()
    rows[0].on = False
    m = send(rows, snap)
    shared = {r[0]: r[-1] for r in tables(m.html)[1]}
    assert tables(m.html)[1][0][-1] == "November 2026"  # one month: no total
    assert shared[f"Post on PO {MAIN}"] == "$300.00" and shared["Needs a new PO"] == "$131.08"
    assert [a.invoice_id for a in m.attachments] == ["7002|900101"]


def test_two_parts_on_one_invoice_share_a_po_and_are_one_invoice():
    i = invoice("7003")
    a = share("7003", [("a", "999000000001", 2, 60.0)], room=100, pos=[MAIN], group="A")
    b = share("7003", [("b", "999000000002", 2, 70.0)], room=100, pos=[MAIN], group="B")
    shared = SharedInvoice(
        invoice_id=i.id, period="May 2026", currency="CAD", total=130, shares=[a, b]
    )
    rows = [ask(i, "GR", id=s.key, amount=s.to_post, currency="CAD", pos=s.pos) for s in (a, b)]
    m = send(rows, snapshot([i], [shared], [order(MAIN, 100)]))
    main, part = tables(m.html)
    assert len(main) == 2 and main[1][4] == "CAD$130.00" and "Goods Receipts (1)" in m.text
    part = {r[0]: r[-1] for r in part}
    assert part[f"Post on PO {MAIN}"] == "CAD$100.00" and part["Needs a new PO"] == "CAD$30.00"
    assert len(m.attachments) == 1


def test_a_po_waiting_for_approval_is_not_called_a_new_po():
    i = invoice("7004")
    s = share("7004", [("Ines (8 h)", "", 2, 80.0)], pos=[MAIN], short=80)
    s.notes = [f"PO {MAIN} is waiting for approval, so no GR can be posted on it yet."]
    shared = SharedInvoice(invoice_id=i.id, currency="USD", total=80, shares=[s])
    po = order(MAIN, 500, usable=False, lane="approval")
    m = send([ask(i, "GR", id=s.key, pos=s.pos)], snapshot([i], [shared], [po]))
    part = tables(m.html)[1]
    assert part[0] == ["Item", "PO", "12/1/2026"]
    assert part[-1] == [f"Pending Approval on PO {MAIN}", "$80.00"]
    assert "new PO" not in m.text and m.warnings == [f"7004: {s.notes[0]}"]


def one_part(room, pos, orders, amount=700.0):
    i = invoice("7005")
    s = share("7005", [("Ines", "", 2, amount)], room=room, pos=pos, short=max(amount - room, 0))
    whole = SharedInvoice(invoice_id=i.id, currency="USD", total=amount, shares=[s])
    m = send([ask(i, "GR", id=s.key, pos=s.pos)], snapshot([i], [whole], orders))
    return m, {r[0]: r[-1] for r in tables(m.html)[1]}


def test_the_room_is_the_engines_when_a_po_has_closed_lines():
    # value less received says 500; the closed line took more than its value, so 1,000 is open
    m, part = one_part(1000, [MAIN], [order(MAIN, 1100, 600, room=1000)])
    assert part[f"Post on PO {MAIN}"] == "$700.00" and "new PO" not in m.text
    # less is open than value less received
    m, part = one_part(400, [MAIN], [order(MAIN, 900, room=400)])
    assert part[f"Post on PO {MAIN}"] == "$400.00" and part["Needs a new PO"] == "$300.00"
    # one PO received more than its value: that takes nothing from the other
    m, part = one_part(700, [MAIN, SECOND], [order(MAIN, 100, 150), order(SECOND, 700)])
    assert part[f"Post on PO {SECOND}"] == "$700.00" and "new PO" not in m.text


def test_a_po_that_is_not_in_the_exports_is_not_called_a_new_po():
    for pos, orders in (([MAIN], []), ([MAIN, SECOND], [order(SECOND, 100)])):
        room = 100 if orders else 0
        m, part = one_part(room, pos, orders)
        assert "new PO" not in m.text and "additional PO" not in m.text
        assert part["GR to Post"] == "$700.00"
        assert m.warnings == [f"7005: PO {MAIN} is not in the SAP exports."]
        assert m.subject == "Action Required: Invoices Missing GR (1 missing GR)"


def test_pending_approval_of_a_part_names_its_own_po():
    i = invoice("7006", prpo=f"{MAIN}, {SECOND}-PA, 4599000003-PA")
    row = ask(i, "PA", id=f"{i.id}|GRREQ|WEB", pos=[SECOND])
    assert tables(send([row], snapshot([i])).html)[0][1][0] == f"PO {SECOND}"


@pytest.mark.parametrize(
    ("prpo", "shown"),
    [
        ("PRs 2099000001, 2099000002", ["PR 2099000001", "PR 2099000002"]),
        ("Minor PR#2099000001", ["PR 2099000001"]),
        ("PR 2099000001-PA", ["PR 2099000001"]),
        ("PRs 2099000001 & 2099000002", ["PR 2099000001", "PR 2099000002"]),
        (f"{MAIN} - PA", [f"PO {MAIN}"]),
        (f"{MAIN}-PA {SECOND}- PA", [f"PO {MAIN}", f"PO {SECOND}"]),
        (f"{MAIN} & {SECOND}-PA", [f"PO {SECOND}"]),
        (f"PR 2099000001 & {MAIN}", ["PR 2099000001"]),
        ("PR/PO 2099000001", ["PR 2099000001"]),
        ("2099000001 Minor", ["PR 2099000001"]),
        ("2099000001 (PR)", ["PR 2099000001"]),
        (f"PO {MAIN} (PR 2099000001)", ["PR 2099000001"]),
        ("PR-2099000001", ["PR 2099000001"]),
        (f"Minor {MAIN}-PA", [f"PO {MAIN}"]),
        ("PR 123456", ["PR 123456"]),
        ("1234567-PA", ["1234567"]),
        (f"{MAIN}-PA", [f"PO {MAIN}"]),
        (f"PO {MAIN}-PA", [f"PO {MAIN}"]),
        (f"{MAIN}, {SECOND}-PA", [f"PO {SECOND}"]),  # the first one is approved
        (f"{MAIN}/PR 2099000001", ["PR 2099000001"]),
    ],
)
def test_the_numbers_of_a_pending_approval(prpo, shown):
    i = invoice("7007", prpo=prpo)
    rows = tables(send([ask(i, "PA")], snapshot([i])).html)[0][1:]
    assert [r[0] for r in rows] == shown


def test_a_pr_or_po_is_listed_once_with_the_invoices_that_depend_on_it():
    one, two = invoice("8001", prpo=f"{MAIN}-PA"), invoice("8002", prpo=f"{MAIN}-PA")
    other = invoice("8003", prpo="PR 2099000001")
    both = invoice("8004", prpo=f"PR 2099000001, {MAIN}-PA", vendor="Halden Fiber Canada")
    days = {"8001": 40, "8002": 12, "8003": 30, "8004": 5}
    m = send([ask(i, "PA", days=days[i.number]) for i in (two, other, both, one)],
             snapshot([one, two, other, both]))  # fmt: skip
    rows = [x.split("\t") for x in m.text.splitlines() if x.startswith(("PO 4", "PR 2"))]
    assert [(r[0], r[3]) for r in rows] == [
        (f"PO {MAIN}", "8001"), (f"PO {MAIN}", "8002"), (f"PO {MAIN}", "8004"),
        ("PR 2099000001", "8003"), ("PR 2099000001", "8004"),
    ]  # fmt: skip
    assert "Pending Approval (4)" in m.text  # the invoice under both counts once
    drawn = tables(m.html)[0][1:]
    # another vendor's name on it is said on each line, never hidden under the first
    assert [len(r) for r in drawn] == [7, 5, 5, 7, 5]
    assert m.html.count(f">PO {MAIN}</td>") == 1 and 'rowspan="3"' in m.html


def test_two_parts_of_an_invoice_show_their_own_amount_under_their_own_po():
    i = invoice("8005", prpo=f"{MAIN}-PA, {SECOND}-PA", amount=100)
    parts = [ask(i, "PA", id=f"{i.id}|GRREQ|{k}", pos=[po], amount=x)
             for k, po, x in (("WEB", MAIN, 60), ("APP", SECOND, 40))]  # fmt: skip
    rows = tables(send(parts, snapshot([i])).html)[0][1:]
    assert [(r[0], r[5]) for r in rows] == [(f"PO {MAIN}", "$60.00"), (f"PO {SECOND}", "$40.00")]


@pytest.mark.parametrize("name", ["Priya Nair", "Nair, Priya", "Nair,  Priya M.", "Priya,"])
def test_the_greeting_uses_the_first_name(name):
    i = invoice("7008")
    m = send([ask(i, "GR")], snapshot([i]), person=Person(name=name, email="p@example.com"))
    assert m.text.startswith("Hello Priya,\n")


def test_a_manager_address_that_is_two_is_not_copied():
    i = invoice("7009")
    who = PRIYA.model_copy(update={"manager_email": "elena@example.com; other@example.com"})
    m = send([ask(i, "GR")], snapshot([i]), cc_manager=True, person=who)
    assert m.cc == "" and "not valid" in m.warnings[0]


# -- wording -------------------------------------------------------------------------------------
def test_the_approved_wording_whole():
    a = invoice("A-1", amount=1250.5, prpo="No", description="Splice kits")
    b = invoice("B-2", amount=40, prpo=f"{MAIN}/ ")
    c = invoice("C-3", prpo=f"Minor PR 2099000001, {SECOND}-PA, {MAIN}", currency="MXN", amount=1)
    d = invoice("D-4", prpo=MAIN, currency="EUR", amount=-2002)
    rows = [ask(a, "PO", days=9), ask(b, "PO", partly=True, days=30), ask(c, "PA", days=10)]
    rows += [ask(d, "GR", pos=[MAIN], days=None)]
    settings = ReminderSettings(
        sender="invoices@example.com",
        gr_deadline_day=23,
        contacts=[Person(name="Dana Whitlock", email="dana@example.com"), Person(name="Theo")],
        signature="Accounts Payable\nMade Up Company",
    )
    m = send(rows, snapshot([a, b, c, d]), settings)
    assert m.subject == (
        "Action Required: Invoices Missing PO / GR (2 missing PO, 1 pending approval, 1 missing GR)"
    )
    assert m.text == f"""Hello Priya,

The invoices below are pending in Accounts Payable and can't be recorded in SAP until the \
missing PO / GR is in place. Please see the attached invoices for reference.

Missing PO (2)

Please submit a PO for the invoices below as soon as possible. If a PR or PO has already been \
submitted, please reply with the PR or PO number. Invoices with a current PO listed are only \
partly covered by that PO. Please submit an additional PO for the remaining amount.

Company\tVendor Name\tInvoice #\tInvoice Date\tAmount\tDescription\tCurrent PO\tDays Since Received
1391\tHalden Fiber\tB-2\t12/1/2026\t$40.00\t\t{MAIN}\t30
1391\tHalden Fiber\tA-1\t12/1/2026\t$1,250.50\tSplice kits\t\t9

Pending Approval (1)

The PRs and POs for the invoices below are pending approval. Please follow up with the approvers \
so they are approved as soon as possible.

PR / PO\tCompany\tVendor Name\tInvoice #\tInvoice Date\tAmount\tDays Since Received
PR 2099000001\t1391\tHalden Fiber\tC-3\t12/1/2026\tMXN 1.00\t10
PO {SECOND}\t1391\tHalden Fiber\tC-3\t12/1/2026\tMXN 1.00\t10

Goods Receipts (1)

Please submit a goods receipt (GR) for the invoices below as soon as possible. If a GR has \
already been submitted, please provide the goods receipt.

Please note that goods receipts need to be submitted by December 23rd.

Company\tVendor Name\tInvoice #\tInvoice Date\tAmount\tPO\tDays Since Received
1391\tHalden Fiber\tD-4\t12/1/2026\t\u20ac(2,002.00)\t{MAIN}\t

If you have any questions, please reply to this email. Please feel free to also reach out to \
Dana Whitlock or Theo.

Thank you,

Accounts Payable
Made Up Company
invoices@example.com
"""
    assert re.search(r"font-weight:bold;\">Please note that goods", m.html)
    assert re.search(r"color:#C00000;[^>]*>\u20ac\(2,002\.00\)", m.html)
    for days, color in ((30, "#FBD5DC"), (10, "#FFF1BF"), (9, "#DFF2E3")):
        assert re.search(rf"background:{color};[^>]*>{days}</td>", m.html)
    assert 'href="mailto:invoices@example.com"' in m.html
    assert [a.name for a in m.attachments] == [
        "Halden Fiber Inv. A-1.pdf", "Halden Fiber Inv. B-2.pdf", "Halden Fiber Inv. D-4.pdf",
    ]  # fmt: skip


@pytest.mark.parametrize(
    ("missing", "subject"),
    [
        ("PO", "Action Required: Invoices Missing PO (1 missing PO)"),
        ("PA", "Action Required: Invoices Missing PO (1 pending approval)"),
        ("GR", "Action Required: Invoices Missing GR (1 missing GR)"),
    ],
)
def test_the_subject_of_one_kind(missing, subject):
    i = invoice("A-1", prpo=MAIN)
    m = send([ask(i, missing)], snapshot([i]))
    assert m.subject == subject
    assert ("attached" in m.text) == bool(m.attachments) == (missing != "PA")
    assert len(tables(m.html)) == 1 and "Description" not in m.text


@pytest.mark.parametrize(
    ("day", "today", "words"),
    [
        (None, TODAY, ""),
        (21, TODAY, ""),
        (22, TODAY, "December 22nd"),
        (23, TODAY, "December 23rd"),
        (31, TODAY, "December 31st"),
        (31, date(2026, 2, 5), "February 28th"),
        (31, date(2028, 2, 29), "February 29th"),
        (11, date(2026, 6, 1), "June 11th"),
        (12, date(2026, 6, 1), "June 12th"),
        (13, date(2026, 6, 1), "June 13th"),
        (1, date(2026, 6, 1), "June 1st"),
    ],
)
def test_the_gr_deadline(day, today, words):
    assert deadline(day, today) == words


@pytest.mark.parametrize(
    ("amount", "currency", "words"),
    [
        (1234.5, "USD", "$1,234.50"),
        (1, "", "$1.00"),
        (1, "cad", "CAD$1.00"),
        (1, "EUR", "\u20ac1.00"),
        (1, "GBP", "\u00a31.00"),
        (1, "MXN", "MXN 1.00"),
        (-2002, "USD", "$(2,002.00)"),
        (-0.0, "USD", "$0.00"),
    ],
)
def test_amounts(amount, currency, words):
    assert money(amount, currency) == words


# -- data is never HTML ------------------------------------------------------------------------
def test_text_from_the_files_is_escaped_and_kept_on_one_line():
    bad = "<script>alert('x')</script>\"\r\n\t<img src=x onerror=1> & Co\u202e"
    i = invoice("A\n1", vendor=bad, description=bad, prpo=bad, company=bad, file_name=bad)
    s = share("A", [(bad, bad, 2, 100.0)], pos=[bad])
    shared = SharedInvoice(invoice_id=i.id, period=bad, currency=bad, total=1, shares=[s])
    person = Person(name=f"{bad} x", email="p@example.com\r\nBcc: x", manager_email=bad)
    settings = ReminderSettings(
        cc=bad, signature=bad, sender=bad, contacts=[Person(name=bad, email='a"b?cc=x@example.com')]
    )
    rows = [ask(i, "GR", id=s.key, pos=[bad]), ask(i, "PO", partly=True), ask(i, "PA")]
    m = send(rows, snapshot([i], [shared]), settings, cc_manager=True, person=person)
    seen = Tables(m.html)
    assert seen.tags <= {
        "html", "head", "meta", "body", "div", "p", "b", "br", "a", "span", "table", "tr", "td",
    }  # fmt: skip
    clean = "<script>alert('x')</script>\" <img src=x onerror=1> & Co"
    assert seen.tables[0][1][1] == clean
    assert "\u202e" not in m.html + m.text and "?cc" not in m.html
    for line in (m.to, m.cc, m.sender, m.subject, m.name, m.attachments[0].name):
        assert "\n" not in line and "\r" not in line
    assert not re.search(r'[\\/:*?"<>|]', m.attachments[0].name)


# -- who gets it, and the PDFs --------------------------------------------------------------------
def test_copies_attachments_and_ticks():
    a, b, c = invoice("A-1"), invoice("B-2", file_id=""), invoice("C-3")
    rows = [ask(a, "PO"), ask(b, "GR", pos=[MAIN]), ask(c, "PO", on=False)]
    settings = ReminderSettings(cc="team@example.com; ELENA@example.com;priya@example.com;")
    snap = snapshot([a, b, c])
    m = send(rows, snap, settings, cc_manager=True)
    assert (m.name, m.to) == ("Priya Nair", "priya@example.com")
    assert m.cc == "team@example.com; ELENA@example.com"
    assert send(rows, snap, cc_manager=True).cc == "elena@example.com"
    assert send(rows, snap).cc == ""
    assert m.warnings == ["No PDF was found for B-2."]
    assert [x.file_id for x in m.attachments] == ["f-A-1"]
    assert m.row_ids == [a.id, b.id] and "C-3" not in m.html + m.text


def test_nothing_ticked_makes_no_email():
    i = invoice("A-1")
    m = send([ask(i, "PO", on=False)], snapshot([i]))
    assert m.html == m.text == m.subject == "" and m.warnings == ["No invoice is ticked."]


# -- the made-up company ------------------------------------------------------------------------
@pytest.mark.skipif(not hasattr(ap.engine, "review"), reason="no engine yet")
def test_the_made_up_company(tmp_path):
    build_world(tmp_path / "Made Up", TODAY)
    api = Api(home=tmp_path, local=tmp_path / "local", today=lambda: TODAY)
    api.refresh()
    assert api._current().wait(90)
    snap = Snapshot.model_validate(api.snapshot()["snapshot"])
    invoices = {i.id: i for i in snap.invoices}
    asked = 0
    for x in snap.shared:
        for s in x.shares:
            if s.to_post <= 0:
                continue
            i = invoices[x.invoice_id]
            row = ask(i, "GR", id=s.key, amount=s.to_post, pos=s.pos, days=i.days)
            m = send([row], snap, person=Person(name=s.person, email="p@example.com"))
            part = {r[0]: r[-1] for r in tables(m.html)[1]}
            assert part["GR to Post"] == part[f"Post on PO {s.pos[0]}"] == money(s.to_post, "USD")
            assert "Needs a new PO" not in part and not m.warnings
            memos = {y.item.partition(", credit memo ")[2] for y in s.lines} - {""}
            assert {a.invoice_id.split("|")[0] for a in m.attachments} == {i.number} | memos
            asked += 1
    assert asked == 6


# -- the email's words -----------------------------------------------------------------------------
def test_edited_words_fill_their_placeholders_and_are_escaped():
    i = invoice("A-1", prpo=MAIN, description="")
    settings = ReminderSettings(
        subject="{Name}: {InvoiceCount} waiting {Oops}",
        greeting="Dear {FirstName} <&>",
        gr_heading="GR ({GRCount}) for {POCount} {PACount}",
        intro="",
        attached="",
        closing="Bye,\n{FirstName}",
        contacts=[Person(name="Dana Whitlock", email="dana@example.com")],
        contact_people="Or ask {Contacts}!",
    )
    m = send([ask(i, "GR")], snapshot([i]), settings)
    assert m.subject == "Priya Nair: 1 waiting {Oops}"
    assert m.text.startswith("Dear Priya <&>\n\nGR (1) for 0 0\n\n")
    assert "Dear Priya &lt;&amp;&gt;" in m.html and "<&>" not in m.html
    assert "Bye,<br>Priya" in m.html and "Bye,\nPriya" in m.text
    assert "Or ask Dana Whitlock!" in m.text and 'href="mailto:dana@example.com"' in m.html
    assert "can't be recorded" not in m.text


def test_an_empty_subject_is_the_original_one():
    i = invoice("A-1", prpo=MAIN)
    m = send([ask(i, "GR")], snapshot([i]), ReminderSettings(subject=""))
    assert m.subject == "Action Required: Invoices Missing GR (1 missing GR)"


# -- the vendor is not in SAP yet -----------------------------------------------------------------
def test_vendor_setup_is_its_own_small_table():
    a = invoice("A-1", vendor="Zebra <b>Pumps</b>", vendor_id="", amount=70, description="Pumps")
    b = invoice("B-2", prpo="No")
    rows = [ask(a, "VENDOR"), ask(b, "PO")]
    m = send(rows, snapshot([a, b]))
    assert m.subject == (
        "Action Required: Invoices Missing Vendor Setup / PO (1 missing vendor setup, 1 missing PO)"
    )
    assert """
Vendor Setup (1)

Please complete the vendor setup for the invoices below as soon as possible, so they can be \
recorded in SAP.

Vendor Name\tInvoice #\tInvoice Date\tAmount\tDescription
Zebra <b>Pumps</b>\tA-1\t12/1/2026\t$70.00\tPumps

Missing PO (1)
""" in m.text
    assert m.text.count("A-1") == 1 and "<b>Pumps" not in m.html
    assert len(m.attachments) == 2
    assert send([rows[0]], snapshot([a])).subject == (
        "Action Required: Invoices Missing Vendor Setup (1 missing vendor setup)"
    )


def test_the_vendor_text_can_be_changed_or_left_out():
    a = invoice("A-1", vendor_id="", amount=70)
    settings = ReminderSettings(vendor_heading="New Vendors: {VendorCount}", vendor_request="")
    text = send([ask(a, "VENDOR")], snapshot([a]), settings).text
    assert "New Vendors: 1\n\nVendor Name\tInvoice #\tInvoice Date\tAmount\n" in text


def test_without_one_nothing_in_the_email_says_so():
    a = invoice("A-1", prpo="No")
    m = send([ask(a, "PO")], snapshot([a]))
    assert "vendor setup" not in (m.subject + m.text + m.html).lower()
