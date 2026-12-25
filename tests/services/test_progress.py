from __future__ import annotations

import json
from datetime import date, datetime, timedelta

import pytest

from ap.io.safe import WriteArea
from ap.metrics import make_metrics
from ap.model import GrDoc, PurchaseOrder, Share, SharedInvoice
from ap.progress import NAME, Posted, Progress, note_down, posted_days, watched

from .test_metrics import inv

TODAY = date(2026, 12, 23)
PO = "4599000001"


def day(ago: int) -> date:
    return TODAY - timedelta(days=ago)


def empty() -> dict:
    return {"version": 1, "invoices": {}}


def look(raw, rows, today=TODAY, posted=None) -> bool:
    return note_down(raw, rows, posted or {}, today)


@pytest.fixture
def progress(tmp_path):
    data, cache = tmp_path / "data", tmp_path / "cache"
    data.mkdir()
    area = WriteArea(cache, data, sleep=lambda s: None)
    now = datetime(2026, 12, 23, 9).astimezone()
    return Progress(area, data, cache / "backups", now=lambda: now)


def test_each_fact_is_written_once():
    raw = empty()
    none = inv(1, "no_po", prpo="No", gr="No", received=TODAY)
    assert look(raw, [none])
    assert raw["start"] == "2026-12-23"
    who = {"received": "2026-12-23", "vendor": "halden fiber"}
    assert raw["invoices"] == {"1|1": {"seen": "2026-12-23", "had": "no", **who}}
    assert raw["days"] == ["2026-12-23"]
    before = json.dumps(raw)
    assert not look(raw, [none]) and json.dumps(raw) == before  # a second look the same day

    pr = none.model_copy(update={"stage": "approval", "prpo": "PR 2099000001"})
    look(raw, [pr], day(-1))
    assert "po" not in raw["invoices"]["1|1"]
    with_po = none.model_copy(update={"stage": "waiting_gr", "prpo": PO})
    look(raw, [with_po], day(-5))
    look(raw, [with_po], day(-6))
    ready = with_po.model_copy(update={"stage": "ready", "gr": "Yes"})
    look(raw, [ready], day(-8), {"1|1": Posted(day(-7), day(-7))})
    paid = ready.model_copy(update={"stage": "paid", "date_recorded": day(-9)})
    look(raw, [paid], day(-20))
    look(raw, [none], day(-30))  # the PO went away again: what was seen stays
    assert raw["invoices"]["1|1"] == {
        "seen": "2026-12-23", "had": "no", "po": "2026-12-28", "gr": "2026-12-31",
        "posted": "2026-12-30", "recorded": "2027-01-01", **who,
    }  # fmt: skip


def test_what_is_not_watched():
    raw = empty()
    look(raw, [
        inv(1, "paid", prpo=PO, received=day(30)),  # over before AP looked
        inv(2, "to_pay", prpo="N/A", received=TODAY), inv(3, "na", received=TODAY),
        inv(4, "no_po", -50, prpo="No", received=TODAY),
    ])  # fmt: skip
    assert raw["invoices"] == {}
    look(raw, [inv(5, "paid", prpo=PO, received=TODAY)])
    assert raw["invoices"]["5|1"]["had"] == "yes"


def test_a_suggested_po_is_neither_yes_nor_no():
    raw = empty()
    look(raw, [
        inv(1, "no_po", prpo="No", flags=["Possible PR/PO Found"], received=TODAY),
        inv(2, "no_po", prpo=PO, flags=["New PO Needed"], received=TODAY),
        inv(3, "ready", prpo="", received=TODAY),
    ])  # fmt: skip
    assert {x["had"] for x in raw["invoices"].values()} == {"unsure"}
    seen = watched(raw)
    assert all(seen.po_first(inv(n, "no_po", received=TODAY)) is None for n in (1, 2, 3))


def test_the_first_run_makes_no_false_answer():
    """An invoice from before AP looked: its PO may have come after it, and nobody knows."""
    raw = empty()
    old = inv(1, "waiting_gr", prpo=PO, received=day(40))
    bare = inv(2, "no_po", prpo="No", received=day(40), days=40)
    today = inv(3, "waiting_gr", prpo=PO, received=TODAY)
    undated = inv(4, "no_po", prpo="No")
    rows = [old, bare, today, undated]
    look(raw, rows)
    seen = watched(raw)
    assert [seen.po_first(i) for i in rows] == [None, None, True, None]
    assert [seen.came_early(i) for i in rows] == [False, True, False, True]


def test_seen_long_after_it_came_proves_nothing():
    raw = {"start": day(60).isoformat(), "invoices": {}}
    late_po = inv(1, "waiting_gr", prpo=PO, received=day(30))
    late_none = inv(2, "no_po", prpo="No", received=day(30))
    soon = inv(3, "waiting_gr", prpo=PO, received=day(7))
    look(raw, [late_po, late_none, soon])
    seen = watched(raw)
    assert [seen.po_first(i) for i in (late_po, late_none, soon)] == [None, None, True]


def test_it_stays_bounded():
    raw = {
        "start": "2025-01-01",
        "invoices": {
            n: {
                "seen": "2025-01-02",
                "had": had,
                "received": "2025-01-02",
                "vendor": "halden fiber",
            }
            for n, had in (("1|1", "yes"), ("2|1", "no"))
        },
    }
    paid = inv(1, "paid", prpo=PO, received=date(2025, 1, 2))
    still = inv(2, "no_po", prpo="No", received=date(2025, 1, 2))
    assert look(raw, [paid, still]) and list(raw["invoices"]) == ["2|1"]
    assert not look(raw, [paid, still])  # and it does not come back as new
    raw["days"] = ["2020-01-01", *raw["days"]]
    assert look(raw, [paid, still]) and raw["days"] == [TODAY.isoformat()]


def test_odd_lines_are_left_out():
    raw = {
        "start": "x",
        "invoices": {
            "1|1": 5,
            "2|1": {"seen": "soon", "had": "no"},
            "3|1": {"seen": "2026-12-01", "had": "?"},
            "4|1": {"seen": "2026-12-05", "had": "no", "po": 7},
        },
    }
    assert list(watched(raw).invoices) == ["4|1"] and watched(raw).start is None
    look(raw, [inv(1, "no_po", received=TODAY)])
    assert raw["start"] == "2026-12-05" and raw["invoices"]["1|1"] == 5


def test_an_unreadable_file_is_set_aside(progress):
    path = progress.doc.path
    path.write_text("{ not json", encoding="utf-8")
    row = inv(1, "no_po", prpo="No", received=TODAY)
    seen = progress.save([row], {}, TODAY)
    assert seen.start == TODAY and progress.warnings
    kept = list(path.parent.glob("ap-progress unreadable*"))
    assert len(kept) == 1 and kept[0].read_text(encoding="utf-8") == "{ not json"
    # again, now that there is a good copy: nothing that was seen is lost
    path.write_text("", encoding="utf-8")
    seen = progress.save([row, inv(2, "no_po", prpo="No", received=TODAY)], {}, day(-3))
    assert seen.start == TODAY and seen.invoices["1|1"].seen == TODAY
    assert seen.invoices["2|1"].seen == day(-3)
    assert path.name == NAME


def test_a_locked_file_does_not_stop_a_refresh(progress, monkeypatch):
    def locked(*a, **kw):
        raise PermissionError("in use")

    monkeypatch.setattr(progress.doc.area, "write_bytes", locked)
    seen = progress.save([inv(1, "no_po", prpo="No", received=TODAY)], {}, TODAY)
    assert seen.invoices["1|1"].had == "no" and not progress.doc.path.exists()


# -- the numbers -------------------------------------------------------------------------------
def gr(ago: int, counts_for: str = "", amount: float = 100) -> GrDoc:
    return GrDoc(doc="1", date=day(ago), amount=amount, currency="USD", counts_for=counts_for)


def order(*grs: GrDoc) -> PurchaseOrder:
    return PurchaseOrder(
        number=PO, company="1391", vendor="V", vendor_id="1", status="Approved", usable=True,
        currency="USD", text="", owner="", value=1, received=1, invoiced=0, open_gr=1, left=1,
        left_after=1, lane="ok", grs=list(grs),
    )  # fmt: skip


def person(m, name, key="12"):
    return next(x for p in m.periods if p.key == key for x in p.people if x.name == name)


def test_a_person():
    who = "Marcus Hale"
    start = day(60)
    days = [day(n).isoformat() for n in range(61)]
    raw = {"start": start.isoformat(), "days": days, "invoices": {
        "1|1": {"seen": day(50).isoformat(), "had": "no", "po": day(40).isoformat()},
        "2|1": {"seen": day(50).isoformat(), "had": "no", "po": day(30).isoformat()},
        "3|1": {"seen": day(50).isoformat(), "had": "yes", "po": day(50).isoformat()},
        "4|1": {"seen": day(59).isoformat(), "had": "no", "po": day(20).isoformat()},
        "5|1": {"seen": day(20).isoformat(), "had": "no"},
    }}  # fmt: skip
    rows = [
        inv(1, "to_pay", requestor=who, prpo=PO, gr="Yes", received=day(50),
            date_recorded=day(30)),
        inv(2, "waiting_gr", 70, requestor="marcus  hale", prpo=PO, gr="No", received=day(50),
            days=50),
        inv(3, "ready", requestor=who, prpo=PO, gr="Yes", received=day(50), days=50),
        inv(4, "waiting_gr", 30, "CAD", requestor=who, prpo=PO, received=day(90), days=90),
        inv(5, "no_po", 5, requestor=who, prpo="No", received=day(20), days=20),
        inv(6, "no_po", -9, requestor=who, prpo="No", received=day(20), days=20),
        inv(7, "paid", requestor=who, prpo=PO, received=day(500), date_recorded=day(490)),
        inv(8, "no_po", requestor="", received=day(1)),
        inv(9, "ready", requestor="A One; B Two", received=day(1)),
    ]  # fmt: skip
    for i in rows:
        if i.id in raw["invoices"]:
            raw["invoices"][i.id] |= {"received": i.received.isoformat(), "vendor": "halden fiber"}
    posted = posted_days([order(gr(45, "1|1", 50), gr(41, "1|1"), gr(60, "3|1"),
                                gr(1, "3|1", -100), gr(2, "2|1"))], [])  # fmt: skip
    m = make_metrics(rows, TODAY, (), watched(raw), posted)
    p = person(m, who)
    assert m.watched_since == start and m.unnamed == 2
    assert p.invoices == 5
    assert (p.po_first.yes, p.po_first.of) == (1, 4)  # not the one from before AP looked
    assert (p.to_po.days, p.to_po.of) == (15.0, 2)
    assert (p.to_gr.days, p.to_gr.of) == (4.5, 2)  # 9 days, and one that was there before: 0
    assert (p.to_record.days, p.to_record.of) == (20.0, 1)
    assert (p.no_po, p.no_gr, p.oldest_days) == (1, 2, 90)
    assert [(a.currency, a.amount) for a in p.no_gr_amounts] == [("USD", 70), ("CAD", 30)]
    assert [(w.invoice_id, w.missing) for w in p.waiting] == [
        ("4|1", "GR"), ("2|1", "GR"), ("5|1", "PO")]  # fmt: skip
    assert [(e.invoice_id, e.days) for e in p.early] == [("1|1", 10), ("2|1", 20), ("4|1", 70)]

    vendor = m.periods[0].vendors[0]
    assert (vendor.invoices, vendor.early, vendor.open, vendor.no_po) == (7, 5, 7, 2)
    steps = {s.key: (s.typical.days, s.typical.of) for s in m.periods[0].steps}
    assert steps == {"po": (15.0, 2), "gr": (4.5, 2), "gr_record": (11.0, 1),
                     "record": (20.0, 1), "pay": (None, 0)}  # fmt: skip


def test_nothing_is_known_on_the_first_day():
    m = make_metrics([inv(1, "waiting_gr", requestor="A One", prpo=PO, received=day(9))], TODAY)
    p = person(m, "A One")
    assert m.watched_since is None and p.po_first.of == 0 and p.to_po.days is None


def test_who_comes_first():
    rows = [
        inv(1, "waiting_gr", requestor="Two Gr", received=day(5), days=5),
        inv(2, "waiting_gr", requestor="Two Gr", received=day(5), days=5),
        inv(3, "waiting_gr", requestor="One Old", received=day(80), days=80),
        inv(4, "waiting_gr", requestor="One New", received=day(8), days=8),
        inv(5, "no_po", requestor="No Po", received=day(1), days=1),
        inv(6, "approval", requestor="Approval", received=day(99), days=99),
    ]
    names = [p.name for p in make_metrics(rows, TODAY).periods[0].people]
    assert names == ["No Po", "Two Gr", "One Old", "One New", "Approval"]


def test_a_shared_invoice_is_about_the_owners_of_its_lines():
    base = dict(group="", lines=[], billed=60, existing_gr=0, room=500)
    shared = SharedInvoice(invoice_id="1|1", currency="USD", total=100, shares=[
        Share(key="a", person="Priya Nair", pos=[PO], grs=[], to_post=60, **base),
        Share(key="b", person="Elena Voss", pos=[PO], grs=[gr(6)], to_post=0, **base),
        Share(key="c", person="Theo Lindqvist", pos=[], grs=[], to_post=12, **base),
    ])  # fmt: skip
    row = inv(1, "waiting_gr", requestor="Priya Nair, Elena Voss, Theo Lindqvist", prpo=PO,
              received=day(10), days=10)  # fmt: skip
    m = make_metrics([row], TODAY, shared=[shared], pos=[order()])
    assert m.unnamed == 0
    priya, elena, theo = (person(m, n) for n in ("Priya Nair", "Elena Voss", "Theo Lindqvist"))
    assert (priya.no_gr, priya.no_gr_amounts[0].amount, priya.po_first.of) == (1, 60, 0)
    assert (elena.no_gr, elena.invoices, elena.to_gr.days) == (0, 1, 4)
    assert (theo.no_po, theo.no_po_amounts[0].amount) == (1, 12)


def test_the_periods():
    rows = [inv(n, "paid", requestor="A One", received=d) for n, d in enumerate(
        (date(2025, 12, 23), date(2025, 12, 24), date(2026, 1, 1), date(2026, 10, 1)))]  # fmt: skip
    m = make_metrics(rows, TODAY)
    assert [(p.key, p.people[0].invoices) for p in m.periods] == [("12", 3), ("year", 2), ("3", 1)]
    assert make_metrics([], date(2028, 2, 29)).periods[0].since == date(2027, 3, 1)


def test_ages_by_stage():
    m = make_metrics([inv(1, "ready", days=30), inv(2, "ready", days=31), inv(3, "ready")], TODAY)
    ready = next(s for s in m.stages if s.stage == "ready")
    assert ready.ages == [1, 1, 0, 0] and ready.oldest_days == 31


# -- nobody is blamed for what is not proven ---------------------------------------------------
def rate(rows, raw, posted=None):
    p = person(make_metrics(rows, TODAY, (), watched(raw), posted), "A One")
    return p.po_first.yes, p.po_first.of


def bare(n: int, ago: int, **kw):
    return inv(n, "no_po", requestor="A One", prpo="No", received=day(ago), **kw)


def filled(i, stage="waiting_gr"):
    gr_cell = "Yes" if stage == "ready" else "No"
    return i.model_copy(update={"stage": stage, "prpo": PO, "gr": gr_cell})


def test_a_gr_from_before_the_invoice_proves_the_po():
    raw = {"start": day(60).isoformat(), "invoices": {}}
    rows = [bare(1, 20), bare(2, 20), bare(3, 20)]
    look(raw, rows, day(20))
    rows = [filled(i, "ready") for i in rows]
    posted = posted_days([order(gr(30, "1|1"), gr(5, "1|1"), gr(20, "2|1"), gr(19, "3|1"))], [])
    look(raw, rows, day(5), posted)
    assert [x["had"] for x in raw["invoices"].values()] == ["yes", "unsure", "no"]
    assert rate(rows, raw, posted) == (1, 2)


def test_a_po_entered_the_same_day_is_not_known():
    raw = {"start": day(60).isoformat(), "invoices": {}}
    look(raw, [bare(1, 20), bare(2, 20)], day(20))
    look(raw, [filled(bare(1, 20)), bare(2, 20)], day(20))
    look(raw, [filled(bare(1, 20)), filled(bare(2, 20))], day(19))
    assert [x["had"] for x in raw["invoices"].values()] == ["unsure", "no"]


def test_days_ap_was_closed_are_nobodys():
    raw = {"start": day(60).isoformat(), "invoices": {}}
    rows = [bare(1, 30), bare(2, 30)]
    look(raw, rows, day(30))
    look(raw, [filled(rows[0], "ready"), rows[1]], day(27))  # over a weekend
    look(raw, [filled(rows[0], "ready"), filled(rows[1], "ready")], day(2))
    p = person(make_metrics([filled(i, "ready") for i in rows], TODAY, (), watched(raw)), "A One")
    assert (p.to_po.days, p.to_po.of) == (3.0, 1) and (p.to_gr.days, p.to_gr.of) == (3.0, 1)
    assert [e.days for e in p.early] == [3, None] and p.po_first.of == 2


def test_a_po_to_confirm_or_too_small_is_not_no_po():
    rows = [
        inv(1, "no_po", 7, requestor="A One", prpo="No", flags=["PO on Invoice"], days=90),
        inv(2, "no_po", 7, requestor="A One", prpo=PO, flags=["New PO Needed"], days=90),
        inv(3, "waiting_gr", 7, requestor="A One", prpo=PO, flags=["PO Number Looks Wrong"]),
        inv(4, "waiting_gr", 7, requestor="A One", prpo=PO, doubt="Not clear", days=90),
        inv(5, "no_po", 7, requestor="A One", prpo="No", days=2),
    ]
    m = make_metrics([i.model_copy(update={"received": day(2)}) for i in rows], TODAY)
    p = person(m, "A One")
    assert (p.no_po, p.no_gr, p.oldest_days) == (1, 0, 2)
    assert {w.invoice_id: w.why for w in p.waiting} == {
        "1|1": "PO to Confirm", "2|1": "PO Too Small", "3|1": "PO Number Looks Wrong",
        "4|1": "GR to Check", "5|1": "",
    }  # fmt: skip
    vendor = m.periods[0].vendors[0]
    assert (vendor.early, vendor.no_po) == (1, 1)


def test_one_shared_invoice_counts_once_for_a_person():
    base = dict(lines=[], billed=60, existing_gr=0, room=500, pos=[PO], grs=[], to_post=60)
    shared = SharedInvoice(invoice_id="1|1", currency="USD", total=180, shares=[
        Share(key=g, group=g, person=who, **base)
        for g, who in (("a", "Ann One"), ("b", "One, Ann"), ("c", "ANN  ONE"))])  # fmt: skip
    row = inv(1, "waiting_gr", requestor="X; Y", prpo=PO, received=day(10), days=10)
    people = make_metrics([row], TODAY, shared=[shared], pos=[order()]).periods[0].people
    assert [(p.name, p.no_gr, p.no_gr_amounts[0].amount) for p in people] == [("Ann One", 1, 180)]


def test_a_record_never_passes_to_another_invoice():
    blank = bare(1, 20).model_copy(update={"id": "|1", "number": ""})
    twice = [bare(2, 20), bare(2, 20).model_copy(update={"id": "2|1|2"})]
    raw = {"start": day(60).isoformat(), "invoices": {}}
    look(raw, [blank, *twice], day(20))
    assert raw["invoices"] == {}

    first = bare(3, 20)
    look(raw, [first], day(20))
    other = filled(first.model_copy(update={"received": day(1)}))
    assert rate([other], raw) == (0, 0)
    vendor = filled(first.model_copy(update={"vendor": "Tessera Print"}))
    assert rate([vendor], raw) == (0, 0)
    look(raw, [other], TODAY)  # what is noted from now on is about this one, from nothing
    assert raw["invoices"]["3|1"]["had"] == "unsure"
    assert raw["invoices"]["3|1"]["seen"] == TODAY.isoformat()
    # and one that another row shares its number with since is not used either
    raw["invoices"]["3|1"]["had"] = "no"
    copy = other.model_copy(update={"id": "3|1|2"})
    assert rate([other], raw) == (0, 1) and rate([other, copy], raw) == (0, 0)


def test_names():
    rows = [inv(n, "no_po", requestor=who) for n, who in enumerate(
        ("One, Ann", "Ann One", "ANN  ONE", "N/A", "-", "", "Ann One; Bo Two"))]  # fmt: skip
    m = make_metrics(rows, TODAY)
    assert [(p.name, p.no_po) for p in m.periods[0].people] == [("Ann One", 3)] and m.unnamed == 4


def test_conflict_copies(progress):
    row = bare(1, 0)
    progress.save([row, bare(2, 0)], {}, TODAY)
    who = {"received": TODAY.isoformat(), "vendor": "halden fiber"}
    copy = progress.doc.path.with_name("ap-progress-OTHER.json")
    copy.write_text(json.dumps({"version": 1, "start": day(9).isoformat(),
        "days": [day(9).isoformat()], "invoices": {
            "1|1": {"seen": day(4).isoformat(), "had": "no", "po": day(2).isoformat(), **who},
            "2|1": {"seen": TODAY.isoformat(), "had": "yes", **who},
            "3|1": {"seen": day(5).isoformat(), "had": "no", **who}, "4|1": 5,
        }}), encoding="utf-8")  # fmt: skip
    copy.with_name("ap-progress-BROKEN.json").write_text("{", encoding="utf-8")
    seen = progress.save([row, bare(2, 0)], {}, TODAY)
    assert seen.start == day(9) and seen.days == {day(9), TODAY}
    assert (seen.invoices["1|1"].seen, seen.invoices["1|1"].po) == (day(4), day(2))
    assert [seen.invoices[k].had for k in ("1|1", "2|1", "3|1")] == ["no", "unsure", "no"]
    saved = progress.doc.path.read_bytes()
    progress.save([row, bare(2, 0)], {}, TODAY)  # the copy is still there: nothing new in it
    assert progress.doc.path.read_bytes() == saved


def test_old_sap_exports_say_nothing_about_a_person(progress):
    assert not progress.save([bare(1, 0)], {}, TODAY, fresh=False).invoices
    seen = progress.save([bare(1, 0)], {}, TODAY)
    assert list(seen.invoices) == [bare(1, 0).id]
    seen = progress.save([bare(1, 0), bare(2, 0)], {}, TODAY, fresh=False)
    assert list(seen.invoices) == [bare(1, 0).id]


# -- the vendor is not in SAP yet -----------------------------------------------------------------
@pytest.mark.parametrize(
    ("flags", "cell", "want"),
    [(["No PO"], "No", "no"), (["New PO Needed"], PO, "unsure"), ([], PO, "yes")],
)
def test_whether_it_came_with_a_po_does_not_wait_for_its_vendor(flags, cell, want):
    raw = empty()
    look(raw, [inv(1, "vendor_setup", prpo=cell, gr="No", received=TODAY, flags=flags)])
    assert raw["invoices"]["1|1"]["had"] == want


def test_its_gr_counts_from_the_tracker():
    raw = empty()
    x = inv(1, "vendor_setup", prpo=PO, gr="No", received=TODAY)
    look(raw, [x])
    assert "gr" not in raw["invoices"]["1|1"]
    look(raw, [x.model_copy(update={"gr": "Yes"})], day(-1))
    assert raw["invoices"]["1|1"]["gr"] == day(-1).isoformat()


def test_a_person_waits_with_it():
    m = make_metrics([inv(1, "vendor_setup", requestor="Priya Nair", received=TODAY)], TODAY)
    (p,) = m.periods[0].people
    assert [(w.missing, w.why) for w in p.waiting] == [("VENDOR", "")]
    assert (p.no_po, p.no_gr) == (0, 0)
    assert next(s for s in m.stages if s.stage == "vendor_setup").count == 1


def _at(vendor_id, x, **kw):
    return x.model_copy(update={"id": f"A-1|{vendor_id}", "vendor_id": vendor_id, **kw})


@pytest.mark.parametrize("ids", [["7"], ["7", ""], ["7", "8"]])
@pytest.mark.parametrize("name", ["Halden Fiber", "Halden Fiber Inc."])
@pytest.mark.parametrize("wait", [0, 1])
def test_what_came_without_a_po_never_came_with_one(ids, name, wait):
    """Its Vendor ID is typed, corrected or cleared later. What was written stays as it was."""
    raw = empty()
    x = inv(1, "vendor_setup", prpo="No", gr="No", received=TODAY, flags=["No PO"])
    x = _at("", x, number="A-1", vendor="Halden Fiber")
    look(raw, [x])
    first = dict(raw["invoices"]["A-1|"])
    for n, vendor_id in enumerate(ids, start=1):
        y = _at(vendor_id, x, stage="waiting_gr", prpo=PO, flags=[], vendor=name)
        look(raw, [y], day(-n * wait))
        assert watched(raw).about([y]).po_first(y) in (False, None)
        if name == x.vendor and wait:
            assert watched(raw).about([y]).po_first(y) is False
    assert "A-1|" in raw["invoices"] and (ids[-1] == "" or raw["invoices"]["A-1|"] == first)


def test_another_vendors_invoice_of_that_number_changes_nothing():
    raw = empty()
    x = _at("5", inv(1, "no_po", prpo="No", gr="No", received=TODAY), number="A-1")
    y = _at("6", x, vendor="Yonder", stage="waiting_gr", prpo=PO)
    look(raw, [x, y])
    seen = watched(raw).about([x, y])
    assert (seen.po_first(x), seen.po_first(y)) == (False, True)


def test_with_two_of_a_number_the_one_with_an_id_is_not_known_to_have_had_a_po():
    raw = empty()
    x = inv(1, "vendor_setup", prpo="No", gr="No", received=TODAY, flags=["No PO"])
    x = _at("", x, number="A-1")
    look(raw, [x])
    y = _at("7", x, stage="waiting_gr", prpo=PO, flags=[])
    rows = [y, _at("", x, vendor="Yonder Tiles")]
    look(raw, rows, day(-1))
    assert not watched(raw).about(rows).po_first(y)
