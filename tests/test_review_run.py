"""Gathering and the `review` command. Made-up data only; nothing real is read."""

from __future__ import annotations

import argparse
from datetime import date
from pathlib import Path

import openpyxl
import pytest

from apagent import cli_review
from apagent.config import Config
from apagent.io.tracker import read_tracker
from apagent.review_run import assemble
from apagent.rules import load_companies
from review_fixtures import BETA, PO1, TODAY, book, item, new_rows, po, trow


def make_tracker(path: Path, headers: list[str]) -> Path:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "AP Invoices"
    ws.cell(row=1, column=1, value="Made-up title")
    for c, h in enumerate(headers, start=1):
        ws.cell(row=2, column=c, value=h)
    values = {"Date Received": date(2026, 11, 1), "Company": "1391 - US", "Vendor ID": "100",
              "Vendor Name": "Oldvendor", "Invoice #": "OLD-1", "Invoice Date": date(2026, 11, 1),
              "Currency": "USD", "Amount": 100, "PR/PO": PO1, "GR": "No", "Status": "Pending"}
    for c, h in enumerate(headers, start=1):
        if h in values:
            ws.cell(row=3, column=c, value=values[h])
    wb.save(path)
    return path


def test_the_trackers_real_header_order_reaches_new_rows(tmp_path):
    headers = ["Vendor Name", *[h for h in BETA if h != "Vendor Name"]]
    tr = read_tracker(make_tracker(tmp_path / "t.xlsx", headers), load_companies())
    from apagent.rules import load_matching
    from review_fixtures import COMPANIES, RULES, exports
    b = assemble(tracker=tr, exports=exports([po(delivered="1000.00")]), items=[item()],
                 planned=[], companies=COMPANIES, matching=load_matching(), rules=RULES,
                 today=TODAY)
    heads = [c.header for c in b.sheet("New Rows").columns]
    assert heads[0] == "Vendor Name" and "Age" not in heads and "Status" not in heads
    assert new_rows(b)[0]["Vendor Name"] == "Northwind"
    assert new_rows(b)[0]["File Name"] is None  # no filing plan: no name, nothing invented


def test_open_rows_and_new_rows_are_matched_together():
    b = book([item()], [po(delivered="100.00")], rows=[trow(3, gr="No")])
    assert new_rows(b)[0]["GR"] != "Yes"
    assert len(b.sheet("Updates").rows) == 1


def test_log_lines_and_extra_items_are_passed_through():
    from apagent.review_items import ForYouItem
    extra = ForYouItem(source="moves", kind="k", company="1391", subject="s", text="t")
    b = book([], [po()], log_lines=["a"], extra_items=[extra])
    assert b.sheet("Run Log").rows == (("a",),)
    assert any(r[0] == "Moves" for r in b.sheet("For You").rows)


def test_an_invoice_without_company_or_amount_gets_no_gr_call():
    b = book([item(company=None), item("B", amount=None)], [po()])
    for row in new_rows(b):
        assert row["GR"] is None
        assert "no company or no amount" in row["Agent Notes"]


# --- the command ----------------------------------------


def config_file(tmp_path: Path) -> tuple[Path, Config]:
    root = tmp_path / "Sandbox"
    auto = root / "1391 - Co" / "Accounts Payable" / "Automation"
    auto.mkdir(parents=True)
    cfg = tmp_path / "local.toml"
    cfg.write_text(
        f'[paths]\nsandbox_root = "{root.as_posix()}"\n'
        'automation = "1391 - Co/Accounts Payable/Automation"\n'
        'tracker = "1391 - Co/Accounts Payable/Tracker.xlsx"\n', encoding="utf-8")
    from apagent.config import load_config
    return cfg, load_config(cfg)


def args(cfg: Path, **kw) -> argparse.Namespace:
    return argparse.Namespace(config=cfg, write=False, today=TODAY, **kw)


@pytest.fixture
def fake_run(monkeypatch):
    def fake(config_path, today, extra_items=(), log_lines=()):
        fake.calls.append(today)
        return book([item()], [po()])

    fake.calls = []
    monkeypatch.setattr(cli_review, "run_review", fake)
    return fake


def test_trial_prints_counts_and_writes_nothing(tmp_path, fake_run, capsys):
    cfg, config = config_file(tmp_path)
    assert cli_review.run(args(cfg)) == 0
    out = capsys.readouterr().out
    assert "New Rows: 1 rows" in out and "TRIAL RUN" in out
    assert list(config.automation_dir.iterdir()) == []
    assert fake_run.calls == [TODAY]


def test_write_creates_one_new_file_in_the_automation_folder(tmp_path, fake_run, capsys):
    cfg, config = config_file(tmp_path)
    a = args(cfg)
    a.write = True
    assert cli_review.run(a) == 0
    files = list(config.automation_dir.iterdir())
    assert len(files) == 1 and files[0].name.startswith("AP Review ")
    assert str(files[0]) in capsys.readouterr().out


def test_write_refuses_when_the_name_exists(tmp_path, fake_run, capsys, monkeypatch):
    from datetime import datetime as real

    class Frozen(real):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 11, 16, 9, 30)

    monkeypatch.setattr(cli_review, "datetime", Frozen)
    cfg, config = config_file(tmp_path)
    a = args(cfg)
    a.write = True
    assert cli_review.run(a) == 0
    (only,) = config.automation_dir.iterdir()
    before = only.read_bytes()
    assert cli_review.run(a) == 1
    assert "REFUSED" in capsys.readouterr().out
    assert only.read_bytes() == before


def test_parser_has_write_and_today():
    import argparse as ap
    parser = ap.ArgumentParser()
    sub = parser.add_subparsers(dest="command")
    cli_review.add_parser(sub)
    ns = parser.parse_args(["review", "--write", "--today", "2026-11-16"])
    assert ns.write is True and ns.today == date(2026, 11, 16)
    assert parser.parse_args(["review"]).write is False


def test_a_po_with_disagreeing_lines_is_one_item_and_no_gr_is_given():
    lines = [po(item="10"), po(item="20", supplier_id="999")]
    b = book([item()], lines, rows=[trow(3, gr="Yes")])
    assert new_rows(b)[0]["GR"] == "No"
    assert "GR not checked" in new_rows(b)[0]["Agent Notes"]
    found = [r for r in b.sheet("For You").rows if r[2] == "SAP PO list"]
    assert len(found) == 1 and PO1 in found[0][3]
    assert b.sheet("Updates").rows == ()


def test_unreadable_inputs_become_for_you_items():
    from apagent.review_run import problem_items
    items = problem_items(["Vendor Items could not be read (OSError)."])
    assert len(items) == 1 and "Vendor Items" in items[0].text
    assert items[0].source == "exports"


def test_an_unreadable_tracker_refuses_the_review(tmp_path, capsys):
    from apagent.review_run import ReviewInputError, run_review
    cfg, config = config_file(tmp_path)  # no tracker file is there
    with pytest.raises(ReviewInputError):
        run_review(cfg, TODAY)
    assert cli_review.run(args(cfg)) == 1
    assert "REFUSED" in capsys.readouterr().out
    assert list(config.automation_dir.iterdir()) == []


def test_checked_wrapper_prints_the_problems_and_keeps_its_return_shape(monkeypatch, capsys):
    from apagent import __main__ as main_mod
    from apagent import check_inputs

    monkeypatch.setattr(check_inputs, "gather_checks",
                        lambda config_path, tracker=None: ("R", "C", True, ("a problem",)))
    assert main_mod._checked(Path("x")) == ("R", "C", True)
    assert "a problem" in capsys.readouterr().out


def test_the_trial_message_mentions_question_files(tmp_path, fake_run, capsys):
    cfg, _ = config_file(tmp_path)
    cli_review.run(args(cfg))
    assert "Question files" in capsys.readouterr().out
