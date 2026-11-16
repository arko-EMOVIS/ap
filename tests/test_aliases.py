"""Remembered vendor short names (everything is made up)."""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal as D

from apagent.aliases import (
    ALIAS_FILE,
    AliasMemory,
    AliasPair,
    Evidence,
    alias_key,
    append_text,
    learn,
    pair_line,
    parse_memory,
    plan_aliases,
)
from apagent.check_run import run_checks
from apagent.io.files import LocalFileStore
from apagent.read import ReadReport
from test_check import answer, codes, rd, row
from test_check_run import COMPANIES, RULES, read_item, record

PRINTED = "Zeta Global Services, Inc."
TODAY = date(2026, 4, 1)
EV_DAY = date(2026, 3, 5)  # the teaching row's Date Received

TEACHING_ROW = row(
    7, vendor_id="300", vendor_name="ZGS", invoice_number="ZG-77",
    invoice_date=date(2026, 3, 1), amount=D("100.00"), date_received=EV_DAY,
)


def evidence(number="ZG-77", when=date(2026, 3, 1), amount="100.00", printed=PRINTED):
    return Evidence(printed, number, when, D(amount))


def pair(**over) -> AliasPair:
    data = {
        "printed": PRINTED, "key": alias_key(PRINTED), "supplier_id": "300",
        "team_name": "ZGS", "row": 7, "invoice_number": "ZG-77", "as_of": EV_DAY,
        "learned": TODAY,
    }
    data.update(over)
    return AliasPair(**data)


# --- learning ----------------------------------------------------------------------------------


def test_learning_needs_number_date_and_amount_equal():
    (p,) = learn([evidence("zg 77")], [TEACHING_ROW], TODAY)  # number is normalised
    assert (p.supplier_id, p.team_name, p.row, p.as_of) == ("300", "ZGS", 7, EV_DAY)
    assert learn([evidence(number="ZG-78")], [TEACHING_ROW], TODAY) == ()
    assert learn([evidence(when=date(2026, 3, 2))], [TEACHING_ROW], TODAY) == ()
    assert learn([evidence(amount="100.01")], [TEACHING_ROW], TODAY) == ()


def test_learning_needs_exactly_one_row_and_a_vendor_id():
    twin = TEACHING_ROW.model_copy(update={"row": 8})
    assert learn([evidence()], [TEACHING_ROW, twin], TODAY) == ()
    blank = TEACHING_ROW.model_copy(update={"vendor_id": " "})
    assert learn([evidence()], [blank], TODAY) == ()
    no_name = TEACHING_ROW.model_copy(update={"vendor_name": None})
    assert learn([evidence()], [no_name], TODAY) == ()


def test_two_supplier_ids_are_a_conflict_not_learned():
    other = pair(supplier_id="400", team_name="Other", row=9)
    plan = plan_aliases(AliasMemory(), [pair(), other])
    assert plan.learned == () and plan.book.by_key == {}
    (c,) = plan.conflicts
    assert c.supplier_ids == ("300", "400")
    # also against what the memory already holds
    plan = plan_aliases(AliasMemory(pairs=(pair(),)), [other])
    assert plan.learned == () and len(plan.conflicts) == 1


def test_a_struck_pair_is_not_used_and_not_relearned():
    memory = parse_memory(pair_line(pair()) + json.dumps({"strike": "ZETA global SERVICES inc"})
                          + "\n")
    assert memory.problems == ()
    plan = plan_aliases(memory, [pair(row=8)])
    assert plan.learned == () and plan.book.by_key == {}


def test_nothing_is_learned_twice():
    memory = AliasMemory(pairs=(pair(),))
    plan = plan_aliases(memory, [pair(), pair()])
    assert plan.learned == ()
    assert plan.book.lookup(alias_key(PRINTED), date(2026, 4, 1), True) is not None
    plan = plan_aliases(AliasMemory(), [pair(), pair()])  # twice in one run: once
    assert len(plan.learned) == 1


def test_as_of_rule_on_the_book():
    book = plan_aliases(AliasMemory(), [pair()]).book
    key = alias_key(PRINTED)
    assert book.lookup(key, EV_DAY, True) is None  # strictly after
    assert book.lookup(key, date(2026, 3, 6), True) is not None
    assert book.lookup(key, None, True) is None
    assert book.lookup(key, EV_DAY, False) is not None  # production: every pair applies
    assert book.lookup(key, None, False) is not None
    undated = plan_aliases(AliasMemory(), [pair(as_of=None)]).book
    assert undated.lookup(key, date(2030, 1, 1), True) is None


# --- the file ----------------------------------------------------------------------------------


def test_a_damaged_line_is_reported_and_skipped():
    text = ("not json\n" + pair_line(pair()) + '{"printed": "x"}\n[1]\n{"strike": 5}\n\n')
    memory = parse_memory(text)
    assert len(memory.pairs) == 1
    assert len(memory.problems) == 4 and "Line 1" in memory.problems[0]
    assert ALIAS_FILE in memory.problems[0]


def test_free_text_cannot_inject_lines():
    nasty = 'Evil Corp\n{"strike": "zeta"}\r\n {"x":1}'
    evil_row = TEACHING_ROW.model_copy(
        update={"vendor_name": "Team\nName", "invoice_number": "A\nB"})
    (p,) = learn([evidence("A\nB", printed=nasty)], [evil_row], TODAY)
    line = pair_line(p)
    assert line.count("\n") == 1 and line.endswith("\n")
    text = append_text("", [p, p])
    assert len(text.split("\n")) == 3  # two lines and the empty rest
    memory = parse_memory(text)
    assert memory.struck == frozenset() and len(memory.pairs) == 2 and memory.problems == ()
    assert "\n" not in memory.pairs[0].printed


def test_append_text_adds_a_newline_after_a_hand_edited_file():
    assert append_text("", []) == ""
    assert append_text("abc", [pair()]).startswith("\n")
    assert not append_text("abc\n", [pair()]).startswith("\n")


def test_file_round_trip_and_rerun_appends_nothing(tmp_path):
    store = LocalFileStore(tmp_path)
    plan = plan_aliases(AliasMemory(), [pair()])
    store.append_text(ALIAS_FILE, append_text("", plan.learned))
    memory = parse_memory(store.read_bytes(ALIAS_FILE).decode("utf-8"))
    assert memory.pairs == (pair(),)
    again = plan_aliases(memory, learn([evidence()], [TEACHING_ROW], TODAY))
    assert again.learned == ()  # nothing to append on a rerun


# --- in the checks -----------------------------------------------------------------------------

TEACH = read_item("a" * 64, "r1", 5, answer(
    vendor_name=rd(PRINTED), invoice_number=rd("ZG-77"), total=rd("100.00")))
LATER = read_item("b" * 64, "r2", 12, answer(
    vendor_name=rd(PRINTED), invoice_number=rd("ZG-90"), total=rd("50.00")))
RECS = [record("r1", 5, "a" * 64), record("r2", 12, "b" * 64)]
OTHER_ROW = row(1, date_received=date(2026, 1, 15), invoice_number="INV-0100")


def run(items, memory=None, as_of=True, rows=None):
    pages = {i.sha256: ("Zeta Global Services, Inc. ZG-77 ZG-90 100.00 50.00",) for i in items}
    return run_checks(
        ReadReport(items=tuple(items)), {r.record_id: r for r in RECS}, pages,
        rows if rows is not None else [OTHER_ROW, TEACHING_ROW], RULES, COMPANIES, None, None,
        as_of, alias_memory=memory, learned_on=TODAY,
    )


def by_sha(rep, sha):
    return next(i for i in rep.items if i.sha256 == sha)


def test_teaching_invoice_is_not_helped_but_a_later_one_is_order_independent():
    for items in ([TEACH, LATER], [LATER, TEACH]):
        rep = run(items)
        teaching, later = by_sha(rep, "a" * 64), by_sha(rep, "b" * 64)
        assert "vendor_new" in codes(teaching.flags) and teaching.supplier_id is None
        assert teaching.vendor_name == PRINTED
        assert "vendor_remembered" in codes(later.flags)
        assert "vendor_new" not in codes(later.flags)
        assert later.supplier_id == "300" and later.vendor_name == "ZGS"
        assert (next(f for f in later.flags if f.code == "vendor_remembered").severity
                == "note")
        assert later.company == "1391"  # from the vendor's history
        (p,) = rep.learned
        assert p.team_name == "ZGS" and p.row == 7 and p.invoice_number == "ZG-77"


def test_remembered_text_names_the_team_spelling_and_invoice():
    rep = run([TEACH, LATER])
    text = next(f.text for f in by_sha(rep, "b" * 64).flags if f.code == "vendor_remembered")
    assert text == "Known as ZGS (remembered from invoice ZG-77)."


def test_production_mode_helps_every_invoice():
    rep = run([TEACH], as_of=False)
    assert "vendor_remembered" in codes(rep.items[0].flags)


def test_memory_is_used_and_not_relearned_on_a_rerun():
    first = run([TEACH, LATER])
    memory = AliasMemory(pairs=first.learned)
    rep = run([LATER], memory=memory)
    assert rep.learned == ()
    assert "vendor_remembered" in codes(rep.items[0].flags)


def test_struck_memory_gives_vendor_new_and_reports_problems():
    memory = parse_memory(pair_line(pair()) + '{"strike": "Zeta Global Services Inc"}\nbroken\n')
    rep = run([LATER], memory=memory)
    assert "vendor_new" in codes(rep.items[0].flags) and rep.learned == ()
    assert len(rep.alias_problems) == 1


def test_a_known_spelling_is_not_touched_and_no_evidence_means_nothing_learned():
    plain = read_item("c" * 64, "r2", 12, answer(vendor_name=rd("ZGS")))
    rep = run([plain])
    assert "vendor_remembered" not in codes(rep.items[0].flags) and rep.learned == ()
    rep = run([TEACH], rows=[OTHER_ROW])
    assert rep.learned == ()
