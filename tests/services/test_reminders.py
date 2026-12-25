from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from ap.blank_id import Rows
from ap.duplicates import find_duplicates
from ap.errors import APError
from ap.io.safe import WriteArea
from ap.model import (
    Change,
    Invoice,
    Mark,
    Person,
    PurchaseOrder,
    ReminderSettings,
    RunInfo,
    Share,
    SharedInvoice,
    ShareLine,
    Snapshot,
)
from ap.reminders import (
    NAME,
    ReminderStore,
    Saved,
    Sent,
    build_list,
    missing_for,
    said_now,
    starts_unticked,
)

from .conftest import NOW, TODAY

PRIYA = Person(name="Priya Nair", email="priya@example.com")
SHARE = "INV-1|900001|GRREQ|"
ROW = "INV-1|900001"


# -- what is missing -----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("prpo", "gr", "want"),
    [
        ("", "No", ("PO", False)),
        ("No", "No", ("PO", False)),
        ("no ", "", ("PO", False)),
        ("4599000001/ ", "No", ("PO", True)),
        ("2099000001", "No", ("PA", False)),
        ("4599000001/", "Partial", ("PO", True)),  # "/" beats Partial
        ("N/A", "No", (None, False)),
        ("4599000001", "Yes", (None, False)),
        ("4599000001", "N/A", (None, False)),
        ("4599000001", "Partial", (None, False)),
        ("PR 2099000001", "Yes", (None, False)),  # GR wins over a PR
        ("4599000001-PA", "yes", (None, False)),
        ("PR 2099000001", "No", ("PA", False)),
        ("Minor PR 2099000001", "", ("PA", False)),
        ("4599000001-PA", "No", ("PA", False)),
        ("4599000001/PR 2099000001", "No", ("PA", False)),
        ("4599000001", "No", ("GR", False)),
        ("4599000001, 4599000002", "", ("GR", False)),
        ("TBD", "No", ("PO", False)),
        ("No PO", "", ("PO", False)),
        ("n/a", "", (None, False)),
        ("PRs 2099000001, 2099000002", "No", ("PA", False)),
        ("4599000001 Apr", "No", ("GR", False)),
        ("4599000001 (approved)", "No", ("GR", False)),
    ],
)
def test_what_is_missing(prpo, gr, want):
    assert missing_for(prpo, gr) == want


# -- the list ------------------------------------------------------------------------------------
def inv(number="INV-1", **kw) -> Invoice:
    base = dict(
        id=f"{number}|900001", row=3, company="1391", vendor_id="900001", vendor="Halden Fiber",
        number=number, invoice_date=None, received=None, currency="USD", amount=100, net=100,
        requestor="Priya Nair", description="", prpo="4599000001", gr="No", stage="waiting_gr",
        days=5,
    )  # fmt: skip
    return Invoice(**{**base, **kw})


def change(field="GR", to="Yes", sure=True) -> Change:
    return Change(
        key=f"{ROW}|{field}|{to.upper()}", invoice_id=ROW, field=field, column="K", row=3,
        now="No", to=to, title="", why="", next="", sure=sure, confidence="High",
    )  # fmt: skip


def order(number, lane="ok") -> PurchaseOrder:
    return PurchaseOrder(
        number=number, company="1391", vendor="", vendor_id="", status="", usable=lane == "ok",
        currency="USD", text="", owner="", value=0, received=0, invoiced=0, open_gr=0, left=0,
        left_after=0, lane=lane,
    )  # fmt: skip


def share(person, group, to_post, pos=("4599000001",), room=1000.0, short=0.0) -> Share:
    return Share(
        key=SHARE + group, person=person, group=group, pos=list(pos), lines=[], billed=to_post,
        grs=[], existing_gr=0, to_post=to_post, room=room, short=short,
    )  # fmt: skip


def snap(*invoices, **kw) -> Snapshot:
    return Snapshot(run=RunInfo(today=TODAY, refreshed_at=NOW), invoices=list(invoices), **kw)


def listed(snapshot, **saved):
    return build_list(snapshot, Saved(**saved), TODAY, NOW)


def shared(*shares, **kw) -> Snapshot:
    net = round(sum(s.billed for s in shares), 2)
    has = {"requestor": "Priya Nair, Marcus Hale", "amount": net, "net": net, **kw}
    invoice = inv(shared=True, **has)
    whole = SharedInvoice(invoice_id=invoice.id, currency="USD", total=100, shares=list(shares))
    return snap(invoice, shared=[whole], pos=[order("4599000001"), order("4599000002", "approval")])


def test_people_and_their_rows_in_order():
    got = listed(
        snap(
            inv("A", days=3),
            inv("B", days=9, requestor="priya  NAIR", notes="Asked twice"),
            inv("C", days=1, prpo="No", stage="no_po"),
            inv("D", days=4, prpo="PR 2099000001", stage="approval"),
            inv("E", days=40, requestor="Marcus Hale"),
            inv("F", days=90, stage="to_pay"),
        ),
        people=[PRIYA],
        settings=ReminderSettings(pending_approval=True),
    )
    marcus, priya = got.people
    assert marcus.person == Person(name="Marcus Hale") and marcus.problem == "No email address."
    assert priya.person == PRIYA and priya.problem == ""
    assert [(r.missing, r.id[0]) for r in priya.rows] == [
        ("PO", "C"), ("PA", "D"), ("GR", "B"), ("GR", "A"),
    ]  # fmt: skip
    assert priya.rows[2].notes == "Asked twice"
    assert priya.rows[3].pos == ["4599000001"] and priya.rows[0].pos == []


def test_a_pending_invoice_that_asks_for_nothing_is_still_shown():
    got = listed(snap(inv(prpo="4599000001/PR 2099000001", gr="Partial", stage="no_po")))
    assert not got.people and [(r.id, r.on) for r in got.check] == [(ROW, False)]
    assert got.check[0].warning == "The tracker's GR says Partial. Check it first."


def test_the_order_never_follows_the_ticks():
    s = snap(inv("A", days=90), inv("B", days=1, requestor="Marcus Hale"))
    for ticks in ({}, {"A|900001": False}, {"B|900001": False}):
        got = listed(s, ticks=ticks)
        assert [p.person.name for p in got.people] == ["Priya Nair", "Marcus Hale"]


def test_pending_approval_has_a_switch():
    s = snap(inv(prpo="4599000001-PA", stage="approval"))
    got = listed(s)
    assert got.people == [] and got.left_out == 1
    got = listed(s, settings=ReminderSettings(pending_approval=True))
    assert got.people[0].rows[0].missing == "PA" and got.left_out == 0


@pytest.mark.parametrize(
    ("who", "words"),
    [
        ("", "Nobody"),
        ("N/A", "Nobody"),
        ("Priya Nair, Marcus Hale", "Several people"),
        ("Priya Nair / Marcus Hale", "Several people"),
        ("Priya and Marcus", "Several people"),
    ],
)
def test_who_is_not_clear_goes_to_check(who, words):
    got = listed(snap(inv(requestor=who)), ticks={ROW: True})
    assert got.people == [] and words in got.check[0].warning and not got.check[0].on


def test_one_person_written_last_name_first():
    assert listed(snap(inv(requestor="Nair, Priya"))).check == []


def test_a_credit_memo_is_never_asked_about():
    got = listed(snap(inv(amount=-20)))
    assert got.people == [] and "credit memo" in got.check[0].warning


# -- shared invoices -----------------------------------------------------------------------------
def memo(number, amount, *, next_step, flag="Netted with Invoice", **kw) -> Invoice:
    more = {"flags": [flag], "next_step": next_step, "row": 4}
    return inv(number, amount=amount, net=amount, **(more | kw))


NAMED = "Record it with invoice INV-1"


@pytest.mark.parametrize(
    ("memos", "asked"),
    [
        ([memo("INV-1-CR", -20, next_step=NAMED)], 80),
        ([memo("INV-1-CR", -20, next_step=NAMED), memo("INV-1-CM", -5, next_step=NAMED)], 75),
        (  # a guess: nobody knows whose it is
            [
                memo(
                    "CM 88", -20, flag="Credit Memo Names No Invoice",
                    next_step="Check that the credit memo is for invoice INV-1",
                )
            ],
            100,
        ),
        ([memo("INV-9-CR", -20, next_step="Record it with invoice INV-9")], 100),
        ([memo("INV-1-CR", -20, next_step=NAMED, vendor_id="900002")], 100),
        ([memo("INV-1-CR", -20, next_step=NAMED, vendor_id="")], 80),
        ([memo("INV-1-CR", -20, next_step=NAMED, vendor_id="", vendor="Quill Law")], 100),
        ([memo("INV-1-CR", -20, next_step=NAMED, prpo="4599000002")], 100),
    ],
)  # fmt: skip
def test_a_gr_is_asked_for_less_the_credit_memo_that_names_it(memos, asked):
    built = listed(snap(inv(), *memos))
    row = next(r for p in built.people for r in p.rows if r.id == ROW)
    assert (row.amount, row.on) == (asked, True)
    assert ("INV-1-CR" in row.warning) == (asked < 100)


def test_a_credit_memo_as_big_as_the_invoice_needs_no_gr():
    whole = memo("INV-1-CR", -100, next_step=NAMED)
    built = listed(snap(inv(), whole))
    row = next(r for p in built.people for r in p.rows if r.id == ROW)
    assert not row.on and "as much as the invoice" in row.warning


def test_a_missing_po_is_asked_for_in_full():
    named = memo("INV-1-CR", -20, next_step=NAMED)
    built = listed(snap(inv(prpo="No"), named))
    assert next(r for p in built.people for r in p.rows if r.id == ROW).amount == 100


def test_each_person_is_asked_for_their_part():
    got = listed(
        shared(
            share("Priya Nair", "WEB", 60.5), share("Marcus Hale", "DATA", 39.5),
            share("Elena Voss", "DONE", 0), gr="Partial",
        )
    )  # fmt: skip
    rows = {p.person.name: p.rows for p in got.people}
    assert set(rows) == {"Priya Nair", "Marcus Hale"} and got.check == []
    (row,) = rows["Priya Nair"]
    assert (row.id, row.invoice_id, row.amount) == (SHARE + "WEB", ROW, 60.5)
    assert row.missing == "GR" and row.pos == ["4599000001"] and row.on


def test_a_part_whose_po_cannot_take_it():
    s = shared(
        share("A One", "1", 1, pos=()),
        share("B Two", "2", 1, room=0, short=1),
        share("C Three", "3", 1, room=5, short=1),
        share("D Four", "4", 1, pos=["4599000002"], room=0, short=1),
        share("E Five", "5", 1, pos=["4599000001", "4599000009"], room=0, short=1),
        share("No receptor in SAP", "6", 1),
    )
    got = listed(s, settings=ReminderSettings(pending_approval=True))
    rows = {p.person.name: p.rows[0] for p in got.people}
    assert {n[0]: (r.missing, r.partly) for n, r in rows.items()} == {
        "A": ("PO", False), "B": ("GR", True), "C": ("GR", True), "D": ("PA", False),
        "E": ("GR", False),
    }  # fmt: skip
    assert "new PO" in rows["B Two"].warning
    assert "not in the SAP exports" in rows["E Five"].warning and not rows["E Five"].on
    assert rows["D Four"].pos == ["4599000002"]
    assert [r.id for r in got.check] == [SHARE + "6"]


def test_a_missing_po_on_a_shared_invoice_is_not_lost():
    one = share("Marcus Hale", "DATA", 5)
    got = listed(shared(one, prpo="4599000001/ ", requestor="Priya Nair", stage="no_po"))
    assert {(p.person.name, p.rows[0].missing) for p in got.people} == {
        ("Priya Nair", "PO"), ("Marcus Hale", "GR"),
    }  # fmt: skip
    short = share("Marcus Hale", "DATA", 5, room=0, short=5)  # he is the one asked for it
    got = listed(shared(short, prpo="4599000001/ ", requestor="Priya Nair", stage="no_po"))
    assert [p.person.name for p in got.people] == ["Marcus Hale"]


@pytest.mark.parametrize("stage", ["waiting_gr", "ready"])
def test_every_part_posted_is_said(stage):
    s = shared(share("Priya Nair", "WEB", 0).model_copy(update={"billed": 100}), stage=stage)
    s.changes = [change()] if stage == "ready" else []
    got = listed(s)
    assert got.people == []
    assert [r.warning for r in got.check] == ["Everyone has posted. Update the tracker first."]


def test_a_part_nobody_is_asked_for_is_said():
    s = shared(share("Priya Nair", "WEB", 60), net=100, amount=113)
    got = listed(s)
    assert [r.amount for r in got.people[0].rows] == [60]
    (row,) = got.check
    assert row.amount == 40 and "$40.00" in row.warning and row.id != ROW
    s.marks[SHARE + "DATA"] = Mark(status="wrong", at=NOW)  # and gone after the refresh
    assert "A part was dismissed." in listed(s).check[0].warning
    s.shared = []  # every part was dismissed
    got = listed(s)
    assert got.people == [] and [r.amount for r in got.check] == [100]
    more = listed(shared(share("Priya Nair", "WEB", 60), net=50, amount=50)).check[0]
    assert more.amount == 10 and "more than the invoice" in more.warning


def test_a_credit_memo_in_a_part_leaves_nothing_over():
    part = share("Priya Nair", "WEB", 80)
    part.lines = [
        ShareLine(item="web", amount=100), ShareLine(item="web, credit memo 9", amount=-20),
    ]  # fmt: skip
    assert listed(shared(part, net=100, amount=100)).check == []


def twins(*invoices, **kw) -> Snapshot:
    return snap(*invoices, duplicates=find_duplicates(list(invoices)), **kw)


def test_an_invoice_in_the_tracker_twice_is_asked_about_once():
    first, again = inv(), inv(id=f"{ROW}|2", row=4)
    memo = inv(id=f"{ROW}|3", row=5, amount=-5)
    s = twins(first, again, memo)
    got = listed(s)
    assert [r.id for r in got.people[0].rows] == [ROW]
    twice = "This invoice is in the tracker twice."
    assert [r.id for r in got.check if r.warning == twice] == [again.id]
    s.marks[s.duplicates[0].key] = Mark(status="wrong", at=NOW)  # two real invoices
    assert len(listed(s).people[0].rows) == 2
    # shared, and waiting for approval while that is switched off
    whole = shared(share("Priya Nair", "WEB", 60))
    again = again.model_copy(update={"prpo": "4599000002-PA"})
    s = twins(*whole.invoices, again, shared=whole.shared, pos=whole.pos)
    got = listed(s)
    assert [r.id for r in got.people[0].rows] == [SHARE + "WEB"] and got.left_out == 0
    assert [(r.id, r.warning) for r in got.check] == [(again.id, twice)]


def test_a_gr_request_marked_wrong_starts_unticked():
    s = shared(share("Priya Nair", "WEB", 5))
    s.marks[SHARE + "WEB"] = Mark(status="wrong", at=NOW)
    row = listed(s).people[0].rows[0]
    assert not row.on and "dismissed" in row.warning


# -- what Today knows ----------------------------------------------------------------------------
def test_a_sure_change_starts_unticked_and_a_suggestion_only_warns():
    row = listed(snap(inv(stage="ready"), changes=[change()])).people[0].rows[0]
    assert not row.on and row.warning == "The GR is in SAP. Update the tracker first."
    row = listed(snap(inv(), changes=[change(sure=False)])).people[0].rows[0]
    assert row.on and "suggestion" in row.warning
    s = snap(inv(prpo="No", stage="no_po"), changes=[change("PR/PO", "4599000001")])
    row = listed(s).people[0].rows[0]
    assert not row.on and row.warning.startswith("The PO is in SAP.")


def test_a_gr_does_not_settle_a_missing_po():
    row = listed(snap(inv(prpo="No"), changes=[change()])).people[0].rows[0]
    assert row.on and row.warning == ""


def test_a_change_marked_wrong_settles_nothing():
    c = change()
    s = snap(inv(stage="ready"), changes=[c], marks={c.key: Mark(status="wrong", at=NOW)})
    row = listed(s).people[0].rows[0]
    assert row.on and row.warning == ""


def test_a_tick_counts_against_a_warning_only_when_made_after_it(store):
    settled = snap(inv(), changes=[change()])
    store.set_ticks([ROW], True)  # an ordinary row that day; the GR came later
    row = build_list(settled, store.load(), TODAY, NOW).people[0].rows[0]
    assert not row.on and row.warning
    store.set_ticks([ROW], True, unticked=starts_unticked(settled))
    row = build_list(settled, store.load(), TODAY, NOW).people[0].rows[0]
    assert row.on and row.warning
    store.set_ticks([ROW], False, unticked=starts_unticked(settled))
    assert not build_list(settled, store.load(), TODAY, NOW).people[0].rows[0].on
    assert not listed(snap(inv()), ticks={ROW: False}).people[0].rows[0].on


# -- sent ----------------------------------------------------------------------------------------
def sent(days_ago=0, **kw) -> Sent:
    at = NOW - timedelta(days=days_ago)
    base = dict(id="x", name="priya nair", row_ids=[ROW], opened=at, sent=at, at=at)
    return Sent(**{**base, **kw})


def test_a_recent_reminder_warns_and_blocks_nothing():
    for ago, recent in ((0, True), (1, True), (2, False)):
        p = listed(snap(inv(), inv("B")), log=[sent(ago), sent(8, id="y")], people=[PRIYA])
        p = p.people[0]
        assert p.recent is recent and p.last_sent == NOW - timedelta(days=ago)
        assert {r.id[0]: r.last_sent for r in p.rows} == {"I": p.last_sent, "B": None}
        assert p.problem == "" and all(r.on for r in p.rows)


def test_opened_until_it_is_sent():
    assert listed(snap(inv()), log=[sent(1, sent=None)]).people[0].opened
    assert not listed(snap(inv()), log=[sent(1, sent=None), sent(0, id="y")]).people[0].opened
    assert not listed(snap(inv()), log=[sent(60, sent=None)]).people[0].opened


def test_probably_sent_is_not_sent():
    p = listed(snap(inv()), log=[sent(0, sent=None, probably=NOW)]).people[0]
    assert p.probably_sent == NOW and p.opened and not p.recent
    assert p.last_sent is None and p.rows[0].last_sent is None


def test_a_send_dated_in_the_future_is_not_recent():
    assert listed(snap(inv()), log=[sent(-300)]).people[0].last_sent is None


# -- the file ------------------------------------------------------------------------------------
@pytest.fixture
def folder(tmp_path: Path) -> Path:
    (tmp_path / "AP").mkdir()
    return tmp_path / "AP" / "AP Matching Data"


def make(folder: Path, cache: Path, now=lambda: NOW) -> ReminderStore:
    return ReminderStore(
        WriteArea(cache, folder, sleep=lambda s: None), folder, cache / "backups", now=now
    )


@pytest.fixture
def store(folder, tmp_path):
    return make(folder, tmp_path / "cache")


def raw(folder: Path) -> dict:
    return json.loads((folder / NAME).read_text(encoding="utf-8"))


def opened(store, name="Priya Nair") -> str:
    return store.log_opened(name, "priya@example.com", "", [ROW], [ROW], NOW)


def test_reading_makes_no_folder(store, folder):
    assert store.load() == Saved() and store.warnings == [] and not folder.exists()


def test_the_directory(store):
    store.save_person(PRIYA)
    store.save_person(PRIYA.model_copy(update={"cc_manager": True}), "Priya Nair")
    assert store.load().people[0].cc_manager
    with pytest.raises(APError, match="already"):
        store.save_person(PRIYA)
    store.save_person(PRIYA.model_copy(update={"name": "Priya N. Nair"}), "Priya Nair")
    assert [p.name for p in store.load().people] == ["Priya N. Nair"]
    store.save_person(Person(name="Marcus Hale"))
    with pytest.raises(APError, match="already"):
        store.save_person(PRIYA.model_copy(update={"name": "marcus  hale"}), "Priya N. Nair")
    store.remove_person("priya n. nair")
    assert [p.name for p in store.load().people] == ["Marcus Hale"]


@pytest.mark.parametrize(
    "bad",
    [
        "a@example.com\r\nBcc: b@example.com", "a@example.com\n", "a@example.com;b@example.com",
        "a@example.com, b@example.com", "Priya <a@example.com>", "a b@example.com", "a@example",
        "a@@example.com", "example.com", "a@example.com\u2028", "a@example.com\x00",
    ],
)  # fmt: skip
def test_one_address_cannot_add_a_line_or_a_person(store, folder, bad):
    for field in ("email", "manager_email"):
        with pytest.raises(APError):
            store.save_person(Person(name="Priya Nair", **{field: bad}))
    with pytest.raises(APError):
        store.set_settings({"sender": bad})
    if ";" not in bad:
        with pytest.raises(APError):
            store.set_settings({"cc": f"ok@example.com; {bad}"})
    with pytest.raises(APError):
        store.save_person(Person(name="Priya\r\nBcc: x"))
    assert not (folder / NAME).exists()


def test_settings(store):
    store.set_settings({"cc": "a@example.com;b@example.com;", "days_between": 1})
    got = store.set_settings({"signature": "Accounts Payable\r\nHalden"})
    assert (got.cc, got.days_between) == ("a@example.com; b@example.com", 1)
    assert store.load().settings == got and got.signature == "Accounts Payable\nHalden"
    bad = [{"days_between": -1}, {"gr_deadline_day": 32}, {"contacts": [PRIYA.model_dump()] * 3}]
    for value in bad:
        with pytest.raises(APError):
            store.set_settings(value)
    assert store.load().settings == got


def test_ticks_survive_and_old_ones_of_finished_invoices_go(folder, tmp_path):
    ids = ["A|1", "B|1", "B|1|GRREQ|WEB", "C|1"]
    make(folder, tmp_path / "c", now=lambda: NOW - timedelta(days=100)).set_ticks(ids, False)
    store = make(folder, tmp_path / "c")
    assert store.load().ticks == dict.fromkeys(ids, False)
    store.set_ticks(["C|1"], True, finished=["B|1", "C|1"])
    assert store.load().ticks == {"A|1": False, "C|1": True}


def test_opened_sent_and_taken_back(store):
    first = opened(store)
    assert [e.id for e in store.waiting()] == [first]
    store.log_sent(first, NOW)
    entry = store.load().log[0]
    assert store.waiting() == [] and entry.sent == NOW and entry.how == "outlook"
    store.undo_sent(first)
    assert store.load().log[0].sent is None
    store.mark_sent("priya nair", True)
    assert store.load().log[0].how == "person"
    store.mark_sent("Priya Nair", False)
    with pytest.raises(APError):
        store.mark_sent("Marcus Hale", True)
    with pytest.raises(APError):
        store.log_sent("nobody knows", NOW)


def test_only_the_last_message_is_meant(store):
    def log(row, minutes=0, days=0) -> str:
        at = NOW - timedelta(days=days, minutes=minutes)
        return store.log_opened("Priya Nair", "", "", [row], [row], at)

    def state():
        return [bool(e.sent) for e in store.load().log]

    log("OLD", days=50)
    with pytest.raises(APError):
        store.mark_sent("Priya Nair", True)  # too long ago to be the one meant
    store.log_sent(log("A", minutes=9), NOW)
    before = store.load()
    store.mark_sent("Priya Nair", True)  # a page that did not know yet, or a second click
    assert store.load() == before and state() == [False, True]
    log("B")
    store.mark_sent("Priya Nair", False)
    assert state() == [False, True, False]  # the older one did go out
    store.mark_sent("Priya Nair", True)
    store.mark_sent("Priya Nair", True)
    assert state() == [False, True, True]
    store.mark_sent("Priya Nair", False)
    store.mark_sent("Priya Nair", False)
    assert state() == [False, True, False]


def test_a_new_name_keeps_what_was_sent(store):
    store.save_person(PRIYA)
    store.log_sent(opened(store), NOW)
    store.save_person(PRIYA.model_copy(update={"name": "Priya N. Nair"}), "Priya Nair")
    s = snap(inv(requestor="Priya N. Nair"))
    assert build_list(s, store.load(), TODAY, NOW).people[0].recent


def test_settings_of_two_pcs_are_merged_one_by_one(folder, tmp_path):
    clock = [NOW]
    a = make(folder, tmp_path / "a", now=lambda: clock[0])
    b = make(tmp_path / "AP" / "b", tmp_path / "b", now=lambda: clock[0])
    old = {"people": {}, "settings": {"cc": "team@example.com", "at": NOW.isoformat()}}
    for s in (a, b):  # written before each setting had its own time
        s.folder.mkdir()
        (s.folder / NAME).write_text(json.dumps(old), encoding="utf-8")
    clock[0] += timedelta(minutes=1)
    a.set_settings({"cc": "new@example.com"})
    clock[0] += timedelta(minutes=1)
    b.set_settings({"days_between": 4})
    (folder / "ap-reminders-DESK2.json").write_bytes((b.folder / NAME).read_bytes())
    a.absorb()
    (folder / "ap-reminders-DESK2.json").unlink()
    got = a.load().settings
    assert (got.cc, got.days_between) == ("new@example.com", 4) and a.warnings == []


def test_a_person_settles_what_was_probably_sent(store):
    first, at = opened(store), NOW + timedelta(minutes=3)
    store.log_probably(first, at)
    assert store.load().log[0].sent is None and len(store.waiting()) == 1
    store.mark_sent("Priya Nair", True)
    assert store.load().log[0].sent == at  # the time of the email, not of the click
    store.undo_sent(first)
    store.log_probably(first, at)
    store.mark_sent("Priya Nair", False)
    entry = store.load().log[0]
    assert entry.probably is None and entry.not_it


def test_what_ap_does_not_know_stays_in_the_file(store, folder):
    folder.mkdir()
    odd = {
        "people": {"x": 5, "priya nair": {"name": "Priya Nair", "phone": "1"}}, "new": [1],
        "ticks": {"A|1": "yes"}, "log": [7], "settings": {"days_between": "often", "cc": ""},
    }  # fmt: skip
    (folder / NAME).write_text(json.dumps(odd), encoding="utf-8")
    assert store.load().people == [Person(name="Priya Nair")]
    assert store.load().settings == ReminderSettings() and "4 entries" in store.warnings[0]
    store.save_person(PRIYA, "Priya Nair")
    now = raw(folder)
    assert now["people"]["x"] == 5 and now["people"]["priya nair"]["phone"] == "1"
    assert now["new"] == [1] and now["log"] == [7] and now["ticks"] == {"A|1": "yes"}


@pytest.mark.parametrize("junk", ['{"people": {', "[]", '{"people": {}, "log": {}}', '{"log": []}'])
def test_an_unreadable_file_is_set_aside_never_emptied(store, folder, junk):
    store.save_person(PRIYA)
    (folder / NAME).write_text(junk, encoding="utf-8")
    assert store.load().people == [PRIYA] and store.warnings
    store.set_ticks(["A|1"], False)
    kept = list(folder.glob("ap-reminders unreadable *.json"))
    assert len(kept) == 1 and kept[0].read_text(encoding="utf-8") == junk
    assert store.load().people == [PRIYA] and store.load().ticks == {"A|1": False}


def test_a_file_from_a_newer_ap_is_never_written(store, folder):
    folder.mkdir()
    text = json.dumps({"version": 2, "people": {}, "ticks": []})
    (folder / NAME).write_text(text, encoding="utf-8")
    assert store.load() == Saved()
    with pytest.raises(APError, match="newer"):
        store.set_ticks(["A|1"], True)
    assert (folder / NAME).read_text(encoding="utf-8") == text


def test_two_aps_on_one_file(folder, tmp_path):
    a, b = make(folder, tmp_path / "a"), make(folder, tmp_path / "b")
    a.save_person(PRIYA)
    b.save_person(Person(name="Marcus Hale"))
    a.set_ticks(["A|1"], False)
    b.set_ticks(["B|1"], False)
    opened(b)
    opened(a, "Marcus Hale")
    got = a.load()
    assert len(got.people) == len(got.ticks) == len(got.log) == 2


def test_onedrives_conflict_copy_is_merged(folder, tmp_path):
    clock = [NOW]
    store = make(folder, tmp_path / "a", now=lambda: clock[0])
    other = make(tmp_path / "AP" / "other", tmp_path / "b", now=lambda: clock[0])
    for s in (store, other):
        s.save_person(PRIYA)
        s.save_person(Person(name="Marcus Hale"))
        s.set_ticks(["A|1", "B|1"], True)
        s.set_settings({"days_between": 5})
    entry = opened(store)
    clock[0] = NOW + timedelta(minutes=5)
    other.remove_person("Marcus Hale")
    other.set_ticks(["A|1"], False)
    other.set_settings({"days_between": 1})
    opened(other, "Marcus Hale")
    clock[0] = NOW + timedelta(minutes=9)
    store.save_person(PRIYA.model_copy(update={"manager": "Dana Whitlock"}), "Priya Nair")
    store.set_ticks(["B|1"], False)
    store.log_sent(entry, clock[0])
    copy = folder / "ap-reminders-DESK2.json"
    copy.write_bytes((tmp_path / "AP" / "other" / NAME).read_bytes())

    def right(got: Saved):
        assert [(p.name, p.manager) for p in got.people] == [("Priya Nair", "Dana Whitlock")]
        assert got.ticks == {"A|1": False, "B|1": False} and got.settings.days_between == 1
        assert len(got.log) == 2 and got.log[0].sent

    right(store.load())
    store.absorb()
    copy.unlink()
    right(store.load())


# -- the old workbook ----------------------------------------------------------------------------
def test_an_import_adds_and_never_overwrites(store):
    store.save_person(Person(name="Priya Nair", email="typed@example.com"))
    store.set_settings({"days_between": 1})
    people = [
        Person(name="PRIYA NAIR", email="old@example.com", manager="Dana Whitlock",
               manager_email="dana@example.com"),
        Person(name="Marcus Hale", email="not an address"),
    ]  # fmt: skip
    at = datetime(2026, 12, 20, 9, 0).astimezone()
    log = [{"at": at, "name": "Priya Nair", "to": "old@example.com", "invoices": 3}]
    settings = ReminderSettings(days_between=4, cc="team@example.com")
    got = store.merge_import(people, log, settings)
    assert (got["people"], got["filled"], got["sent"]) == (1, 1, 1) and len(got["warnings"]) == 1
    saved = store.load()
    priya, marcus = saved.people
    assert priya.email == "typed@example.com" and priya.manager_email == "dana@example.com"
    assert marcus.email == "" and saved.log[0].invoices == 3 and saved.log[0].how == "workbook"
    assert saved.settings.days_between == 1 and saved.settings.cc == "team@example.com"
    again = store.merge_import(people, log, settings)
    assert (again["people"], again["filled"], again["sent"]) == (0, 0, 0)
    assert len(store.load().log) == 1
    assert build_list(snap(inv()), saved, TODAY, NOW).people[0].last_sent == at


def test_an_import_leaves_out_who_was_removed(store):
    store.save_person(PRIYA)
    store.remove_person("Priya Nair")
    got = store.merge_import([PRIYA], [])
    assert got["people"] == 0 and "removed" in got["warnings"][0] and store.load().people == []
    store.save_person(PRIYA)  # typed again: that counts
    assert store.load().people == [PRIYA]


def test_a_setting_put_back_to_the_usual_one_is_still_the_persons(store):
    store.set_settings({"days_between": 5})
    store.set_settings({"days_between": 2})
    store.merge_import([], [], ReminderSettings(days_between=7))
    assert store.load().settings.days_between == 2


def test_an_import_does_not_pair_a_manager_with_another_address(store):
    store.save_person(Person(name="Priya Nair", manager="Elena Voss"))
    new = Person(name="Priya Nair", manager="Dana Whitlock", manager_email="dana@example.com")
    store.merge_import([new], [])
    assert store.load().people[0].manager_email == ""


# -- a line of a shared invoice given to someone else --------------------------------------------
def one_part(**kw):
    part = share("Theo Lindqvist", "WEB", 350.0).model_copy(update=kw)
    whole = SharedInvoice(invoice_id=ROW, currency="USD", total=350, shares=[part])
    one = inv(amount=350, net=350, shared=True)
    return part, snap(one, shared=[whole], pos=[order("4599000001")])


@pytest.mark.parametrize(
    ("amount", "moved", "counts"),
    [(350, True, True), (350, False, True), (349.99, False, False), (None, False, True),
     (None, True, False)],
)  # fmt: skip
def test_what_was_said_about_another_amount_does_not_count(amount, moved, counts):
    part, s = one_part(moved=moved)
    known = {} if amount is None else {part.key: amount}
    (p,) = listed(s, ticks={part.key: False}, amounts=known).people
    assert p.rows[0].on is not counts
    for status in ("done", "wrong"):
        s.marks = {part.key: Mark(status=status, at=NOW, amount=amount)}
        (p,) = listed(s).people
        assert p.rows[0].on is not counts and ("You " in p.rows[0].warning) is counts


def test_a_part_on_a_pr_waits_for_approval():
    part, s = one_part(pos=["2099000001"], room=0)
    assert listed(s).people == [] and listed(s).left_out == 1
    (p,) = listed(s, settings=ReminderSettings(pending_approval=True)).people
    assert (p.rows[0].missing, p.rows[0].pos, p.rows[0].on) == ("PA", ["2099000001"], True)


def test_a_part_on_a_pr_that_became_two_pos_is_a_check():
    note = "PR 2099000001 became POs 4599000001 and 4599000002. Choose one."
    part, s = one_part(pos=["2099000001"], room=0, notes=[note])
    found = listed(s)
    assert found.people == [] and found.left_out == 0
    assert [(r.id, r.warning, r.amount) for r in found.check] == [(part.key, note, 350)]


def test_a_gr_that_may_be_posted_already_starts_unticked():
    why = "Invoice X was recorded after the exports. Check it in SAP."
    _, s = one_part(doubt=why, notes=[why])
    (p,) = listed(s).people
    assert (p.rows[0].on, p.rows[0].warning, p.rows[0].amount) == (False, why, 350)
    (p,) = listed(snap(inv(doubt=why))).people
    assert (p.rows[0].on, p.rows[0].warning) == (False, why)


# -- the tracker is behind SAP -------------------------------------------------------------------
def test_invoices_whose_tracker_is_behind_are_named():
    assert listed(snap(inv(stage="ready"), changes=[change()])).to_update == [inv().id]
    assert listed(snap(inv(), changes=[change(sure=False)])).to_update == []
    assert listed(snap(inv())).to_update == []


def test_one_that_is_left_out_is_named_as_well():
    # its PO is approved in SAP; the tracker's -PA keeps it off the list
    i = inv(prpo="4599000001-PA", stage="approval")
    got = listed(snap(i, changes=[change("PR/PO", "4599000001")]))
    assert got.left_out == 1 and got.to_update == [i.id]


def test_a_change_marked_wrong_is_not_something_to_update():
    s = snap(inv(stage="ready"), changes=[change()])
    s.marks[s.changes[0].key] = Mark(status="wrong", at=NOW)
    assert listed(s).to_update == []


# -- already opened, and what the rules hold back ------------------------------------------------
def test_opens_count_today_and_the_six_days_before():
    name = PRIYA.name
    times = [NOW - timedelta(days=n) for n in (7, 6, 0)]
    log = [
        sent(id="old", name=name, opened=times[0], sent=None),
        sent(id="six", name=name.upper(), opened=times[1], sent=None),
        sent(id="now", name=name, opened=times[2], sent=None),
        sent(id="workbook", name=name, opened=None, sent=NOW - timedelta(days=1), how="workbook"),
        sent(id="other", name="Marcus Hale"),
        sent(id="ahead", name=name, opened=NOW + timedelta(days=30), sent=None),
    ]
    person = listed(snap(inv()), log=log).people[0]
    assert person.opens == sorted([times[1], times[2], NOW - timedelta(days=1)])


def test_a_row_the_rules_start_unticked_stays_held_after_a_tick():
    settled = snap(inv(prpo="4599000001", stage="waiting_gr"), changes=[change("GR", "Yes")])
    row = listed(settled, ticks={ROW: True}, insisted={ROW}).people[0].rows[0]
    assert row.on and row.held
    assert not listed(snap(inv())).people[0].rows[0].held


def test_the_email_text_is_saved_and_checked(store):
    assert store.set_settings({"greeting": "Hi {FirstName},\r\nAll good?  "}).greeting == (
        "Hi {FirstName},\nAll good?"
    )
    store.set_settings({"cc": "a@example.com"})
    kept = store.load().settings
    assert kept.greeting.startswith("Hi {FirstName}") and kept.closing == "Thank you,"
    for bad in ({"subject": "two\nlines"}, {"intro": "x" * 2001}, {"closing": "a\x00b"}):
        with pytest.raises(APError):
            store.set_settings(bad)
    assert store.load().settings.greeting == kept.greeting


def test_a_person_can_be_chosen_for_any_invoice(make_ws):
    """What has no one person to ask is not a dead end, and it can be taken back."""
    ws = make_ws()
    ws.refresh_now()
    row = ws.reminders().people[0].rows[0]
    act = ws.assign_reminder(row.id, "Marcus Hale")
    assert act.text == "Assigned Halden Fiber 77120 to Marcus Hale"
    (person,) = ws.reminders().people
    assert person.person.name == "Marcus Hale" and person.rows[0].assigned and person.rows[0].on
    assert ws.assign_reminder(row.id, "marcus  hale") is None  # the same person
    ws.activity.undo(act.id)
    (person,) = ws.reminders().people
    assert person.person.name == "Priya Nair" and not person.rows[0].assigned
    ws.assign_reminder(row.id, "Marcus Hale")
    ws.assign_reminder(row.id, "")
    assert ws.reminders().people[0].person.name == "Priya Nair"
    with pytest.raises(APError, match="no longer in Reminders"):
        ws.assign_reminder("gone|1", "Marcus Hale")


@pytest.mark.parametrize(
    "why", [{"requestor": ""}, {"requestor": "Ann Lee / Bo Ray"}, {"gr": "Partial"}, {"amount": -5}]
)
def test_what_needs_review_can_be_assigned(why):
    s = snap(inv(**why))
    assert not listed(s).people and listed(s).check[0].id == ROW
    given = {"assigned": {ROW: "Marcus Hale"}, "agreed": said_now(s)}
    got = listed(s, **given)
    assert not got.check and got.people[0].rows[0].on
    assert not listed(s, **given, ticks={ROW: False}).people[0].rows[0].on
    given["agreed"] = {ROW: "GR|what it said before"}  # a new warning since: it waits for a tick
    if "gr" in why:
        assert not listed(s, **given).people[0].rows[0].on


def test_a_tick_after_assigning_outlives_the_next_assignments_undo(make_ws):
    ws = make_ws()
    ws.refresh_now()
    row = ws.reminders().people[0].rows[0].id
    ws.assign_reminder(row, "Marcus Hale")
    ws.set_ticks([row], False)
    assert not ws.reminders().people[0].rows[0].on
    act = ws.assign_reminder(row, "Elena Voss")
    assert ws.reminders().people[0].rows[0].on
    ws.activity.undo(act.id)
    (person,) = ws.reminders().people
    assert person.person.name == "Marcus Hale" and not person.rows[0].on


def test_a_tick_counts_when_another_pcs_clock_runs_ahead(make_ws):
    ws = make_ws()
    ws.refresh_now()
    row = ws.reminders().people[0].rows[0].id
    ws.reminder_store.assign(row, "Marcus Hale", since=(NOW + timedelta(minutes=5)).isoformat())
    ws.set_ticks([row], False)
    assert not ws.reminders().people[0].rows[0].on


def test_assigning_leaves_the_tick_as_it_was(make_ws):
    ws = make_ws()
    ws.refresh_now()
    row = ws.reminders().people[0].rows[0]
    ws.set_ticks([row.id], False)
    act = ws.assign_reminder(row.id, "Marcus Hale")
    ws.activity.undo(act.id)
    assert not ws.reminders().people[0].rows[0].on


# -- badly typed cells ---------------------------------------------------------------------------
CURRENCY = "The invoice is in US$, PO 4599000001 is in USD."


@pytest.mark.parametrize(
    ("cells", "why"),
    [
        ({"amount": 0, "unread": "The tracker has no amount that AP can read."}, "no amount"),
        ({"amount": 0}, "The amount is 0.00"),
        ({"unread": CURRENCY}, CURRENCY),
        ({"unread": "The tracker's Company is blank."}, "Company is blank"),
    ],
)
def test_what_ap_cannot_read_starts_unticked(cells, why):
    (person,) = listed(snap(inv(**cells))).people
    assert not person.rows[0].on and why in person.rows[0].warning


@pytest.mark.parametrize("saved", [{"ticks": {ROW: True}, "insisted": {ROW}}, {}])
def test_a_gr_of_nothing_is_never_asked_for(saved):
    s = snap(inv(amount=0))
    if not saved:
        saved = {"assigned": {ROW: "Marcus Hale"}, "agreed": said_now(s)}
    (person,) = listed(s, **saved).people
    assert not person.rows[0].on


def test_a_part_of_an_invoice_that_cannot_be_read_starts_unticked():
    s = shared(share("Priya Nair", "WEB", 60.5), unread=CURRENCY)
    row = next(r for p in listed(s).people for r in p.rows)
    assert not row.on and row.warning == CURRENCY


@pytest.mark.parametrize(
    ("cell", "to", "other"),
    [
        ("PO 4599000001 (see note)", "4599000001", False),
        ("4599000001 ref 1234567", "4599000001", False),
        ("4599000002 (old)", "4599000001", True),
        ("4599000001, 4599000002", "4599000001", True),
        ("459900001 GR", "4599000001", True),  # a digit short
    ],
)
def test_the_same_po_written_another_way_is_not_another_po(cell, to, other):
    s = snap(inv(prpo=cell), changes=[change("PR/PO", to)])
    (person,) = listed(s).people
    assert ("Today has another PO" in person.rows[0].warning) == other
    assert person.rows[0].on


# -- the vendor is not in SAP yet -----------------------------------------------------------------
@pytest.mark.parametrize(("prpo", "gr"), [("No", "No"), ("4599000001", "Partial"), ("N/A", "N/A")])
def test_a_vendor_to_set_up_is_one_row_first(prpo, gr):
    new = inv("Z", vendor_id="", id="Z|", prpo=prpo, gr=gr, stage="vendor_setup", days=1)
    (priya,) = listed(snap(inv("A", days=9), new, inv("B", prpo="No", stage="no_po"))).people
    assert [(r.missing, r.id) for r in priya.rows] == [
        ("VENDOR", "Z|"), ("PO", "B|900001"), ("GR", "A|900001"),
    ]  # fmt: skip
    assert all(r.on and not r.warning for r in priya.rows)


@pytest.mark.parametrize("kw", [{"unread": "No amount."}, {"amount": 0}])
def test_a_vendor_to_set_up_without_an_amount_starts_off(kw):
    (p,) = listed(snap(inv(vendor_id="", stage="vendor_setup", **kw))).people
    assert [(r.on, bool(r.warning)) for r in p.rows] == [(False, True)]


def test_a_vendor_to_set_up_with_nobody_to_ask_or_a_credit_memo():
    got = listed(
        snap(
            inv("A", vendor_id="", stage="vendor_setup", requestor=""),
            inv("B", vendor_id="", stage="vendor_setup", amount=-5),
        )
    )
    assert not got.people and [r.on for r in got.check] == [False, False]


def test_settings_from_before_the_vendor_text_still_load():
    old = ReminderSettings().model_dump(exclude={"vendor_heading", "vendor_request"})
    assert ReminderSettings.model_validate(old) == ReminderSettings()


# -- the Vendor ID is typed later -----------------------------------------------------------------
def rows_of(*rows) -> Rows:
    return Rows(("A-1", vendor_id, vendor) for vendor_id, vendor in rows)


HALDEN, WITH_ID = ("", "Halden Fiber"), ("7", "Halden Fiber")
YONDER = ("", "Yonder Tiles")


def shown(store, *rows):
    got = store.load(rows_of(*rows))
    return got.assigned, got.ticks


def ticking(folder, tmp_path):
    clock = iter(NOW + timedelta(minutes=n) for n in range(99))
    return make(folder, tmp_path / "cache", now=lambda: next(clock))


def test_choices_count_for_the_invoice_once_it_has_an_id(folder, tmp_path):
    store = ticking(folder, tmp_path)
    store.assign("A-1|", "Marcus Hale", vendor="halden fiber")
    store.set_ticks(["A-1|"], False, rows=rows_of(HALDEN))
    before = raw(folder)
    assert shown(store, WITH_ID) == ({"A-1|7": "Marcus Hale"}, {"A-1|7": False})
    store.set_ticks(["A-1|7"], True, rows=rows_of(WITH_ID))
    assert shown(store, WITH_ID) == ({"A-1|7": "Marcus Hale"}, {"A-1|7": True})
    for later in (("8", "Halden Fiber"), HALDEN):  # corrected, or cleared
        assert shown(store, later)[0] == {f"A-1|{later[0]}": "Marcus Hale"}
    assert all(raw(folder)[k]["A-1|"] == before[k]["A-1|"] for k in ("ticks", "assigned"))


def test_the_newer_of_the_two_counts_and_nothing_is_deleted(folder, tmp_path):
    store = ticking(folder, tmp_path)
    store.assign("A-1|7", "Marcus Hale")
    store.assign("A-1|", "Elena Voss", vendor="halden fiber")
    assert shown(store, WITH_ID)[0] == {"A-1|7": "Elena Voss"}
    store.assign("A-1|7", "")
    assert shown(store, WITH_ID)[0] == {}
    assert set(raw(folder)["assigned"]) == {"A-1|", "A-1|7"}


@pytest.mark.parametrize("vendor", ["halden fiber", ""])
def test_a_second_vendor_with_that_number_gets_nothing(store, vendor):
    store.assign("A-1|", "Marcus Hale", vendor=vendor)
    assert shown(store, HALDEN, YONDER)[0] == {"A-1|": "Marcus Hale"}
    assert shown(store, WITH_ID, YONDER)[0] == {}
    if vendor:  # the row of the first is gone; then the second gets its ID
        assert shown(store, YONDER)[0] == shown(store, ("9", "Yonder Tiles"))[0] == {}


def set_id(ws, vendor_id):
    invoices = [
        i.model_copy(update={"vendor_id": vendor_id, "id": f"77120|{vendor_id}"})
        if i.number == "77120" else i
        for i in ws._snapshot.invoices
    ]  # fmt: skip
    ws._snapshot = ws._snapshot.model_copy(update={"invoices": invoices})


def later(make_ws):
    clock = iter(NOW + timedelta(minutes=n) for n in range(999))
    ws = make_ws(now=lambda: next(clock))
    ws.refresh_now()
    set_id(ws, "")
    return ws


def asked(ws):
    saved = ws.reminder_store.load(ws._rows_now())
    return next((v for k, v in saved.assigned.items() if k.startswith("77120|")), "")


@pytest.mark.parametrize("newer_first", [True, False])
def test_undo_of_an_assignment_only_touches_its_own_key(make_ws, newer_first):
    ws = later(make_ws)
    a = ws.assign_reminder("77120|", "Marcus Hale")
    set_id(ws, "900001")
    b = ws.assign_reminder("77120|900001", "Elena Voss")
    assert asked(ws) == "Elena Voss"
    ws.activity.undo((b if newer_first else a).id)
    assert asked(ws) == ("Marcus Hale" if newer_first else "Elena Voss")
    ws.activity.undo((a if newer_first else b).id)
    assert asked(ws) == ""


def test_an_undo_does_not_make_an_older_choice_the_newest(make_ws):
    ws = later(make_ws)
    ws.assign_reminder("77120|", "Marcus Hale")
    c = ws.assign_reminder("77120|", "Theo Lindqvist")
    set_id(ws, "900001")
    b = ws.assign_reminder("77120|900001", "Elena Voss")
    ws.activity.undo(c.id)
    assert asked(ws) == "Elena Voss"
    ws.activity.undo(b.id)
    assert asked(ws) == "Marcus Hale"
    assert ws.assign_reminder("77120|900001", "") and asked(ws) == ""


@pytest.mark.parametrize("newer_first", [True, False])
def test_undo_of_a_mark_only_touches_its_own_key(make_ws, newer_first):
    def said():
        return {k: m.status for k, m in ws.current_marks().items()}

    ws, new = later(make_ws), "77120|900001|GR|YES"
    a = ws.mark("77120||GR|YES", "wrong", "")[1]
    set_id(ws, "900001")
    assert said() == {new: "wrong"}
    b = ws.mark(new, "done", "")[1]
    assert said() == {new: "done"}
    ws.activity.undo((b if newer_first else a).id)
    assert said() == {new: "wrong" if newer_first else "done"}
    ws.activity.undo((a if newer_first else b).id)
    assert said() == {}


def test_a_mark_of_before_the_id_can_be_put_back(make_ws):
    ws, new = later(make_ws), "77120|900001|GR|YES"
    ws.mark("77120||GR|YES", "wrong", "")
    set_id(ws, "900001")
    ws.clear_mark(new)
    assert not ws.current_marks() and "77120||GR|YES" in ws.marks.load()
    ws.refresh_now()
    assert not ws.current_marks()
