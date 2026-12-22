"""A few hundred small made-up cases, each with a vendor and POs of its own, in one run."""

from __future__ import annotations

import datetime as dt
import random
from collections import defaultdict

import pytest

from ap.engine.loading import load_exports, load_tracker
from ap.engine.references import names_another
from ap.engine.result import analyse, build

from . import world as made_up
from .world import World

CASES = 300
START = dt.date(2026, 9, 1)


def _name(case: int) -> str:
    """No two vendors alike, or one is offered the other's GR."""
    return "".join(random.Random(f"{case}{k}").choice("BDFGKLMPRSTVZ") for k in range(9)).title()


def fill(w: World, seed: int, monkeypatch) -> None:
    rng = random.Random(seed)
    refs: dict[str, list] = {}
    for case in range(CASES):
        vendor = 510000 + case
        monkeypatch.setitem(made_up.NAMES, vendor, _name(case))
        pos = [4500300000 + 10 * case + i for i in range(rng.choice([1, 1, 2]))]
        amounts = [rng.choice([100, 250, 400, 500, 750, 1000]) for _ in range(3)]
        received, invoiced = defaultdict(float), defaultdict(float)
        days = rng.sample(range(90), 8)  # no two invoices as old as each other
        for k in range(rng.randint(1, 6)):
            number, a = f"{'AB'[k % 2]}-{case + 100}{k}", rng.choice(amounts)
            po, day = rng.choice(pos), START + dt.timedelta(days[k])
            state = rng.choice(["recorded", "ready", "pending", "pending", "pending", "unknown"])
            if state == "recorded" or rng.random() < 0.6:
                ref = rng.choice(["", "", number, f"INV {number}", f"{number}, {number}9"])
                w.gr(po, a, day=day + dt.timedelta(rng.randint(0, 9)), ref=ref)
                received[po] += a
                if state == "recorded":
                    invoiced[po] += a
            if state == "unknown":
                continue
            both = len(pos) > 1 and state != "recorded" and rng.random() < 0.3
            cell = "/".join(map(str, pos)) if both else str(po)
            gr = "No" if state == "pending" else "Yes"
            when = dt.date(2026, 12, 1) if state == "recorded" else None
            w.inv(number, a, cell, gr, vendor=vendor, date=day, recorded=when)
            if both and rng.random() < 0.7:
                refs[number] = [[str(p), a / 2, str(vendor)] for p in pos]
        for po in pos:
            text = "Monthly lease" if case % 5 == 0 else "Fiber parts"
            w.po(po, 90000, received[po], invoiced[po], vendor=vendor, text=text)
    w.state = {"invoice_refs": refs}


def test_an_invoiced_past_does_not_change_a_clear_case(world, monkeypatch):
    """A new GR that equals the only invoice is sure, whatever was received and invoiced before."""
    rng, rows = random.Random(7), []
    for case in range(CASES):
        vendor, po = 520000 + case, 4500400000 + case
        monkeypatch.setitem(made_up.NAMES, vendor, _name(case))
        past = [round(rng.uniform(100, 9000), 2) for _ in range(rng.randint(0, 12))]
        new = round(rng.uniform(100, 9000), 2)
        for k, a in enumerate(past):
            day = START - dt.timedelta(rng.randint(1, 200))
            ref = rng.choice(["", "", f"R-{case + 100}{k}"])
            world.gr(po, a, day=day, ref=ref)
            if rng.random() < 0.7:  # else its invoice is in no tracker
                off = rng.choice([0, 0, 0.01, -0.3])
                number = f"R-{case + 100}{k}"
                world.inv(number, a + off, str(po), "Yes", vendor=vendor, date=day, recorded=START)
        world.gr(po, new, day=START + dt.timedelta(60))
        world.po(po, 200000, round(sum(past) + new, 2), round(sum(past), 2), vendor=vendor)
        rows.append(world.inv(f"A-{case + 100}", new, str(po), vendor=vendor, date=START))
        world.inv(f"B-{case + 100}", new + 50, str(po), vendor=vendor, date=START)
    said = {c.row: (c.to, c.sure) for c in answers(world)[1].changes if c.field == "GR"}
    assert {r: said.get(r) for r in rows if said.get(r) != ("Yes", True)} == {}


def answers(w: World):
    inp = w.input()
    run = analyse(inp, load_exports(inp.exports), load_tracker(inp.tracker), lambda _: None)
    return run.ctx, build(inp, run)


@pytest.mark.parametrize("seed", [1, 2])
def test_what_always_holds(world, monkeypatch, seed):
    fill(world, seed, monkeypatch)
    ctx, rev = answers(world)

    used, by_row = defaultdict(float), defaultdict(list)
    for t in ctx.takers:
        for u in t.got:
            used[u.piece.po] += u.amount
            by_row[t.row].append((t, u))
    for po, amount in used.items():
        assert amount <= ctx.po[po]["open_gr"] + 0.01, po

    changes = {c.row: c for c in rev.changes if c.field == "GR" and "another PO" not in c.why}
    sure = [c for c in changes.values() if c.to == "Yes" and c.sure]
    assert len(sure) > 100
    for c in sure:
        assert by_row[c.row]
        for t, u in by_row[c.row]:
            assert ctx.monthly[u.piece.po] or not names_another(u.piece.reference, t.number)

    rows = {i.id: i for i in rev.invoices}
    assert len(rev.shared) > 10
    for s in rev.shared:
        i = rows[s.invoice_id]
        c = changes.get(i.row)
        gr = c.to if c else i.gr
        assert (gr == "Yes") == (sum(x.to_post for x in s.shares) == 0), s.invoice_id

    # the order of the rows and of the exports decides nothing
    said = {(c.invoice_id, c.field): (c.to, c.sure) for c in rev.changes}
    rng = random.Random(seed)
    for rows_ in (world.invoices, world.grs, world.pos):
        rng.shuffle(rows_)
    _, again = answers(world)
    assert {(c.invoice_id, c.field): (c.to, c.sure) for c in again.changes} == said
