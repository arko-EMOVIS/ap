"""An invoice recorded since the exports, against the split it really had that day.

Rules are given, replaced and taken back before and after it was recorded. AP does not know when it
was recorded, so it must not be sure of a GR that the recorded one may have used."""

import datetime as dt
import random

import pytest

from ap.engine import matching
from ap.engine.util import tolerance

from .test_lines import DANA, NIMBUS, ORCHARD, PRIYA, THEO, A, B, C, delivered, doc, rule
from .world import TODAY, World

OWNER = {A: PRIYA, B: THEO, C: DANA}
AMOUNTS = [100, 200, 350.5]


def true_split(number, day, lines, rules) -> dict:
    out = {}
    for name, own, amount in lines:
        mine = [
            x for x in rules
            if x.item == name and (x.invoice == number if x.invoice else day >= x.since)
        ]  # fmt: skip
        po = max(mine, key=lambda x: (bool(x.invoice), x.at)).po if mine else own
        out[po] = round(out.get(po, 0) + amount, 2)
    return out


def made_up(seed: int, root):
    """(world, free GR by PO in truth, what each waiting invoice needs, are there no rules and
    only cells that say the split)."""
    r, w = random.Random(seed), World(root)
    cloud = r.random() < 0.5
    vendor = NIMBUS if cloud else ORCHARD
    names = ["web", "mail", "data"] if cloud else ["Ines", "Noor", "Al"]
    base = dict(zip(names, [A, A, B] if cloud else [A, B, r.choice([A, B])], strict=True))
    if cloud and r.random() < 0.3:
        base["lab"] = None  # an account with no PO
    if cloud:
        w.share((PRIYA, A, ["web", "mail"]), (THEO, B, ["data"]))
    w.state = {"aws_docs": {}, "invoice_refs": {}, "invoice_items": {}}
    for po, who in OWNER.items():
        w.po(po, 90000, vendor=vendor, owner=who.upper())

    late = [f"X-9001{k}" for k in range(r.choice([1, 1, 1, 2]))]
    wait = [f"X-9002{k}" for k in range(r.choice([1, 2]))]
    bills, same = {}, [r.choice(AMOUNTS) for _ in base]
    for k, number in enumerate([*late, *wait]):
        amounts = same if r.random() < 0.6 else [r.choice(AMOUNTS) for _ in base]
        lines = [(n, po, float(x)) for (n, po), x in zip(base.items(), amounts, strict=True)]
        if number in wait and r.random() < 0.5:
            lines = [x for x in lines if x[1] == r.choice([A, B])][:1] or lines
        bills[number] = (dt.date(2026, 9, 1 + k), lines)
        if cloud:
            paper = [(n, f"10{names.index(n) if n in names else 9}", x) for n, _, x in lines]
            w.state["aws_docs"][number] = doc(number, paper)
        else:
            w.state["invoice_refs"][number] = [[po, x, str(vendor)] for _, po, x in lines]
            w.state["invoice_items"][number] = [
                {"ref": po, "amount": x, "item": n, "page": 1} for n, po, x in lines
            ]

    days, plain = [[]], r.random() < 0.25  # the rules as they were, day by day
    for minute in range(0 if plain else r.choice([1, 1, 2, 4])):
        now = list(days[-1])
        if now and r.random() < 0.5:
            gone = now.pop(r.randrange(len(now)))
            w.undone.append(gone)
        else:
            name, only = r.choice(names), r.random() < 0.3
            when = {"invoice": r.choice(list(bills))} if only else {
                "since": dt.date(2026, 9, r.randint(1, 4))}  # fmt: skip
            account = f"10{names.index(name)}" if cloud else ""
            now.append(rule(name, r.choice(list(OWNER.values())), r.choice([A, B, A, B, C]),
                            minute=minute, vendor=vendor, account=account, **when))  # fmt: skip
        days.append(now)
    if r.random() < 0.4:  # every rule taken back since
        w.undone += days[-1]
        days.append([])
    w.rules = days[-1]

    free, named = dict.fromkeys(OWNER, 0.0), r.choice([0, 0, 0.5, 1])
    posted = r.choice([0, 0, 0.5, 0.9])

    def post(po, amount, number):
        ref = number if r.random() < named else ""
        w.gr(po, amount, ref=ref, user=OWNER[po].upper(), day=dt.date(2026, 12, r.randint(1, 9)))

    clean = plain
    for number in late:
        day, lines = bills[number]
        split = true_split(number, day, lines, r.choice(days[1:] or days))
        loose, on = split.pop(None, 0), r.choice(sorted(split))
        clean = clean and not loose
        split[on] = round(split[on] + loose, 2)
        for po, amount in split.items():
            post(po, amount, number)
        cell = set(split)
        if r.random() < 0.2:
            clean, cell = clean and C in cell, cell | {C}
        w.inv(number, sum(x for *_, x in lines), ", ".join(sorted(cell)), "Yes", vendor=vendor,
              who=PRIYA, date=day, recorded=TODAY)  # fmt: skip
    needs = {}
    for number in wait:
        day, lines = bills[number]
        needs[number] = true_split(number, day, lines, w.rules)
        for po, amount in needs[number].items():
            if po and r.random() < posted:
                free[po] = round(free[po] + amount, 2)
                post(po, amount, number)
        cell = "/".join(sorted({po for _, po, _ in lines if po}))
        w.inv(number, sum(x for *_, x in lines), cell, vendor=vendor, who=PRIYA, date=day)
    delivered(w)
    return w, free, needs, clean


def answers(w):
    rev = w.run()
    number = {i.id: i.number for i in rev.invoices}
    said = {number[c.invoice_id]: (c.to, c.sure) for c in rev.changes if c.field == "GR"}
    return said, {x.key: x.to_post for s in rev.shared for x in s.shares}


def compare(seed: int, root) -> list[str]:
    """What is wrong with the answers in this world."""
    w, free, needs, clean = made_up(seed, root)
    said, asked = answers(w)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(matching, "_doubt", lambda *_: None)
        before, plain = answers(w)
    out = []
    sure = [n for n in needs if said.get(n) == ("Yes", True)]
    for po in [*OWNER, None]:
        need = [needs[n].get(po, 0) for n in sure]
        if sum(need) > free.get(po, 0) + sum(map(tolerance, need)) + 0.005:
            out.append(f"{seed}: a wrong sure Yes for {sure}, {need} on {po}, free {free}")
    if asked != plain:
        out.append(f"{seed}: the doubt changed what is asked for")
    if clean and said != before:
        out.append(f"{seed}: {before} became {said}, with no rule and right cells")
    return out


# the four are wrong without the doubt, 410 also when the undone rules are left out
@pytest.mark.parametrize("seeds", [(87, 91, 192, 410), range(1, 9), range(9, 17)])
def test_no_sure_yes_that_the_recorded_invoice_may_have_used(seeds, tmp_path):
    said = []
    for seed in seeds:
        (tmp_path / str(seed)).mkdir()
        said += compare(seed, tmp_path / str(seed))
    assert said == []
