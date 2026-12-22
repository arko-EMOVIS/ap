"""One invoice shared by several people, each with a PO."""

import datetime as dt

import pytest

from .world import NIMBUS, invoice

A, B = 4500111222, 4500111333


def cloud(world, *, got_a=300.0, room_b=5000.0):
    world.share(("Priya Nair", A, ["111"]), ("Theo Lindqvist", B, ["222"]))
    world.po(A, 5000, received=got_a, vendor=NIMBUS, owner="PRIYA NAIR", text="Cloud hosting")
    world.po(B, room_b, vendor=NIMBUS, owner="THEO LINDQVIST", text="Cloud hosting")
    if got_a:
        world.gr(A, got_a, ref="C-9001", user="PRIYA NAIR (PNAIR)")
    world.inv("C-9001", 1000, f"{A}/{B}", vendor=NIMBUS, who="Priya Nair", text="Cloud November")
    world.state = {
        "invoice_refs": {"C-9001": [[str(A), 300.0, str(NIMBUS)], [str(B), 700.0, str(NIMBUS)]]},
        "invoice_items": {
            "C-9001": [
                {"ref": str(A), "amount": 300.0, "item": "Web", "page": 2},
                {"ref": str(B), "amount": 450.0, "item": "Data", "page": 3},
                {"ref": str(B), "amount": 250.0, "item": "Backup", "page": 3},
            ]
        },
    }


def test_each_share_and_what_is_left_to_post(world):
    cloud(world)
    rev = world.run()
    (s,) = rev.shared
    by = {x.person: x for x in s.shares}
    a, b = by["Priya Nair"], by["Theo Lindqvist"]
    assert (a.billed, a.existing_gr, a.to_post) == (300, 300, 0)
    assert (b.billed, b.existing_gr, b.to_post, b.short) == (700, 0, 700, 0)
    assert s.total == sum(x.billed for x in s.shares) == 1000
    assert [(line.item, line.page, line.amount) for line in b.lines] == [
        ("Data", 3, 450),
        ("Backup", 3, 250),
    ]
    assert [g.amount for g in a.grs] == [300]
    assert s.shares[0].person == "Theo Lindqvist"  # who still has to post comes first
    i = invoice(rev, "C-9001")
    assert (i.shared, i.waiting_on) == (True, "Theo Lindqvist")
    assert i.next_step == "Post the rest of the GR, see Shared Invoices"


def test_share_over_what_the_po_can_take(world):
    cloud(world, room_b=500)
    b = next(x for x in world.run().shared[0].shares if x.person == "Theo Lindqvist")
    assert (b.to_post, b.room, b.short) == (700, 500, 200)
    assert "only has room for $500.00" in b.notes[0]


@pytest.mark.parametrize("live", [[400], [250, 150]])
@pytest.mark.parametrize("closed", [[500], [300, 200], [100, 300, 100]])
def test_a_closed_line_gives_no_room_for_a_share(world, live, closed):
    cloud(world, room_b=live[0])
    world.setup.closed_wbs = ["1391-100"]
    more = {"vendor": NIMBUS, "owner": "THEO LINDQVIST"}
    for n, value in enumerate(live[1:]):
        world.po(B, value, line=20 + n, **more)
    for n, value in enumerate(closed):
        world.po(B, value, line=50 + n, wbs="1391-100001", closed=True, **more)
    b = next(x for x in world.run().shared[0].shares if x.person == "Theo Lindqvist")
    assert (b.to_post, b.room, b.short) == (700, 400, 300)


def test_existing_gr_over_the_bill(world):
    cloud(world, got_a=350)
    a = next(x for x in world.run().shared[0].shares if x.person == "Priya Nair")
    assert (a.existing_gr, a.to_post, a.over) == (300, 0, 50)
    assert sum(g.amount for g in a.grs) == 300


def test_emailed_is_noted_and_done_is_checked(world):
    cloud(world)
    key = next(x.key for x in world.run().shared[0].shares if x.person == "Theo Lindqvist")
    world.mark(key, "emailed", day=dt.date(2026, 12, 16))
    b = next(x for x in world.run().shared[0].shares if x.key == key)
    assert b.notes == ["Emailed on 12/16/2026, not posted yet."]
    world.mark(key, "done")
    (c,) = world.run().checked
    assert (c.kind, c.ok) == ("gr_request", False)
    assert "$700.00" in c.detail


def test_wrong_hides_the_share(world):
    cloud(world)
    key = next(x.key for x in world.run().shared[0].shares if x.person == "Theo Lindqvist")
    world.mark(key, "wrong")
    assert [x.person for x in world.run().shared[0].shares] == ["Priya Nair"]


def test_only_the_person_whose_po_is_short_is_asked_for_a_new_one(world):
    cloud(world, got_a=0, room_b=500)
    i = invoice(world.run(), "C-9001")
    assert i.next_step == (
        "New PR or PO for Theo Lindqvist, GR from Priya Nair, see Shared Invoices"
    )
    assert set(i.waiting_on.split(", ")) == {"Priya Nair", "Theo Lindqvist"}
