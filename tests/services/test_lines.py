from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path

import pytest

from ap.errors import APError
from ap.io.safe import WriteArea
from ap.lines import LineStore

from .conftest import NOW, fake_engine

NEW = {"vendor_id": "900104", "item": "media-staging", "account": "000000000101",
       "person": " Dana Whitlock ", "po": "PO 4599990033", "since": "2026-12-01"}  # fmt: skip


def make(folder: Path, cache: Path) -> LineStore:
    area = WriteArea(cache, folder, sleep=lambda s: None)
    return LineStore(area, folder, cache / "backups", now=lambda: NOW)


@pytest.fixture
def folder(tmp_path):
    (tmp_path / "ap").mkdir()
    return tmp_path / "ap" / "AP Matching Data"


@pytest.fixture
def store(folder, tmp_path):
    return make(folder, tmp_path / "cache")


def raw(folder):
    return json.loads((folder / "ap-lines.json").read_text(encoding="utf-8"))


def test_reading_makes_no_folder(store, folder):
    assert store.load() == [] and store.warnings == [] and not folder.exists()


def test_add_then_undo_only_that_one(store, folder):
    first, second = store.add(NEW), store.add(NEW)
    assert (first.person, first.po, first.invoice) == ("Dana Whitlock", "4599990033", "")
    assert second.at > first.at  # the newest one always wins, also within the same moment
    assert store.load() == [first, second]
    assert raw(folder)["version"] == 1
    assert store.remove(second.model_dump(mode="json"))
    assert store.load() == [first]
    assert store.remove(second.model_dump(mode="json"))  # twice does no harm
    assert store.load() == [first]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("person", "  "), ("person", "x" * 81), ("person", "A|B"), ("person", "A\nB"),
        ("po", ""), ("po", "4699990033"), ("po", "459999003"), ("po", "4599990033 or so"),
        ("po", "٤٥99990033"), ("item", ""), ("vendor_id", ""), ("item", "x" * 301),
        ("since", "soon"), ("at", "2026-01-01"), ("person", None),
    ],
)  # fmt: skip
def test_what_is_not_a_rule_is_refused(store, folder, field, value):
    with pytest.raises(APError):
        store.add(NEW | {field: value})
    assert not folder.exists()


def test_a_pr_will_do(store):
    assert store.add(NEW | {"po": "pr 2000000123"}).po == "2000000123"


def test_what_ap_does_not_know_stays_in_the_file(store, folder):
    folder.mkdir()
    odd = {"person": "Nobody"}
    text = json.dumps({"version": 1, "rules": [odd], "more": 1})
    (folder / "ap-lines.json").write_text(text, encoding="utf-8")
    assert store.load() == []
    assert "1 line in ap-lines.json could not be understood" in store.warnings[0]
    store.add(NEW)
    assert raw(folder)["rules"][0] == odd and raw(folder)["more"] == 1


def test_a_broken_file_is_set_aside(store, folder):
    rule = store.add(NEW)
    (folder / "ap-lines.json").write_text('{"rules": [', encoding="utf-8")
    assert store.load() == [rule] and store.warnings
    new = store.add(NEW)
    assert store.load() == [rule, new]
    assert any("kept as" in w for w in store.warnings)
    assert len(list(folder.iterdir())) == 2


def test_a_conflict_copy_is_merged_and_an_undo_holds(store, folder, tmp_path):
    ours, gone = store.add(NEW), store.add(NEW)
    other = make(tmp_path / "ap" / "Other", tmp_path / "c2")
    theirs = other.add(NEW | {"person": "Theo Lindqvist"})
    copy = json.loads((tmp_path / "ap" / "Other" / "ap-lines.json").read_text("utf-8"))
    copy["rules"].append(gone.model_dump(mode="json"))
    copy["removed"] = [ours.model_dump(mode="json")]
    store.remove(gone.model_dump(mode="json"))
    path = folder / "ap-lines-PC2.json"
    path.write_text(json.dumps(copy), encoding="utf-8")
    assert store.load() == [theirs]
    before = raw(folder)
    store.absorb()
    assert raw(folder) != before
    path.unlink()
    assert store.load() == [theirs]
    path.write_text("nonsense", encoding="utf-8")
    assert store.load() == [theirs] and "second file" in store.warnings[-1]


def test_the_refresh_reads_the_rules_and_notices_a_new_one(make_ws):
    seen = []

    def engine(inp, progress):
        seen.append(inp.line_rules)
        return fake_engine(inp, progress)

    ws = make_ws(engine=engine)
    ws.refresh_now()
    before = ws.signature()
    rule = ws.lines.add(NEW)
    assert ws.signature() != before
    ws.refresh_now()
    assert seen == [[], [rule]]
    assert timedelta(0) == rule.at - NOW


def test_a_rule_without_an_invoice_or_a_date_is_refused(store, folder):
    with pytest.raises(APError, match="no date"):
        store.add(NEW | {"since": None})
    assert not folder.exists()
    assert store.add(NEW | {"since": None, "invoice": "C-9001"}).invoice == "C-9001"


def test_a_saved_rule_with_neither_is_named_and_never_used(store, folder):
    store.add(NEW)
    data = raw(folder)
    data["rules"].append(data["rules"][0] | {"item": "old-lab", "since": None})
    (folder / "ap-lines.json").write_text(json.dumps(data), encoding="utf-8")
    assert [x.item for x in store.load()] == ["media-staging"]
    (said,) = store.warnings
    assert "old-lab (to Dana Whitlock)" in said and "neither an invoice nor a date" in said
    store.add(NEW)
    assert len(raw(folder)["rules"]) == 3  # it stays in the file


def test_the_po_a_line_came_from(store):
    assert store.add(NEW | {"from_po": "4599990002"}).from_po == "4599990002"
    assert store.load()[0].from_po == "4599990002"
    with pytest.raises(APError):
        store.add(NEW | {"from_po": "somewhere"})


def test_what_was_taken_back_is_read_too(store):
    rule = store.add(NEW)
    assert store.load() and store.undone == []
    store.remove(rule.model_dump(mode="json"))
    assert store.load() == [] and store.undone == [rule]
