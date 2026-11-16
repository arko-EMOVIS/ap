"""The two commands: plain messages instead of tracebacks, and --approve --folder."""

import argparse
import json
from datetime import datetime
from decimal import Decimal

import pytest

from apagent import cli_folders, cli_sweep
from apagent.io.files import FileBusyError, LocalFileStore, OutsideRootError
from apagent.io.tracker import TrackerRead, TrackerRow
from apagent.rules import load_companies

COMPANIES = load_companies()
VF = f"{COMPANIES.by_code('1391').folder}/{COMPANIES.folders.ap}/{COMPANIES.folders.vendor_files}"


@pytest.fixture
def sandbox(tmp_path):
    root = tmp_path / "sb"
    (root / "auto").mkdir(parents=True)
    cfg = tmp_path / "local.toml"
    cfg.write_text(
        f"[paths]\nsandbox_root = '{root}'\nautomation = 'auto'\ntracker = 'tracker.xlsx'\n",
        encoding="utf-8",
    )
    return root, cfg


def tracker_read(rows):
    return TrackerRead(rows=tuple(rows), missing_columns=(), modified=datetime(2026, 11, 16))


def widget_row():
    return TrackerRow(row=2, company="1391", vendor_id="1", vendor_name="Widgets, Inc.",
                      status="Review", amount=Decimal("1"),
                      file_name="Widgets, Inc. Inv. 1 3-4-2026 $1.00")


def args(cfg, **kw):
    base = {"config": cfg, "list": False, "approve": [], "folder": None}
    base.update(kw)
    return argparse.Namespace(**base)


@pytest.mark.parametrize("error", [FileBusyError("x"), OutsideRootError("x"), PermissionError("x")])
@pytest.mark.parametrize("module,place", [
    (cli_folders, "apagent.filing.list_existing"),
    (cli_sweep, "apagent.filing.list_existing"),
    (cli_folders, "apagent.io.tracker.read_tracker"),
    (cli_sweep, "apagent.io.tracker.read_tracker"),
    (cli_folders, "apagent.vendor_folders.list_vendor_folders"),
])
def test_read_errors_give_a_message_and_exit_1(sandbox, monkeypatch, capsys, module, place, error):
    _, cfg = sandbox
    mod, name = place.rsplit(".", 1)
    monkeypatch.setattr(f"{mod}.{name}", lambda *a, **k: (_ for _ in ()).throw(error))
    if name != "read_tracker":
        monkeypatch.setattr("apagent.io.tracker.read_tracker",
                            lambda *a, **k: tracker_read([widget_row()]))
    if module is cli_folders and name == "list_vendor_folders":
        monkeypatch.setattr(cli_folders, "list_vendor_folders",
                            lambda *a, **k: (_ for _ in ()).throw(error))
    assert module.run(args(cfg)) == 1
    assert "Try again" in capsys.readouterr().out


def test_approve_writes_failing_is_a_message_too(sandbox, monkeypatch, capsys):
    root, cfg = sandbox
    LocalFileStore(root).write_new(f"{VF}/Widgets LLC/x.txt", b"x")
    monkeypatch.setattr("apagent.io.tracker.read_tracker",
                        lambda *a, **k: tracker_read([widget_row()]))
    monkeypatch.setattr(LocalFileStore, "append_text",
                        lambda *a, **k: (_ for _ in ()).throw(PermissionError("locked")))
    assert cli_folders.run(args(cfg, approve=["1391:1"])) == 1
    assert "Try again" in capsys.readouterr().out


def test_approve_proposed_and_approve_with_folder(sandbox, monkeypatch, capsys):
    root, cfg = sandbox
    store = LocalFileStore(root)
    store.write_new(f"{VF}/Widgets LLC/x.txt", b"x")
    store.write_new(f"{VF}/Other Co/x.txt", b"x")
    rows = [widget_row(), widget_row().model_copy(update={
        "row": 3, "vendor_id": "2", "vendor_name": "Nobody"})]
    monkeypatch.setattr("apagent.io.tracker.read_tracker", lambda *a, **k: tracker_read(rows))
    log = root / "auto" / "_agent" / "vendor_folders.jsonl"

    # without --folder a "none" cannot be approved
    assert cli_folders.run(args(cfg, approve=["1391:2"])) == 1
    assert not log.exists()
    # --folder must name an existing top-level folder
    assert cli_folders.run(args(cfg, approve=["1391:2"], folder="No Such")) == 1
    assert not log.exists()
    # one key only with --folder
    assert cli_folders.run(args(cfg, approve=["1391:1", "1391:2"], folder="other co")) == 1
    assert not log.exists()
    # a named folder is stored with the disk's spelling
    assert cli_folders.run(args(cfg, approve=["1391:2"], folder="other co")) == 0
    assert json.loads(log.read_text(encoding="utf-8"))["folder"] == "Other Co"
    # the proposed folder
    assert cli_folders.run(args(cfg, approve=["1391:1"])) == 0
    assert len(log.read_text(encoding="utf-8").splitlines()) == 2
    assert "approved" in capsys.readouterr().out
    # nothing but the log was written
    written = sorted(p.name for p in (root / "auto").rglob("*") if p.is_file())
    assert written == ["vendor_folders.jsonl"]


@pytest.mark.parametrize("module", [cli_folders, cli_sweep])
def test_any_oserror_gives_a_message(sandbox, monkeypatch, capsys, module):
    _, cfg = sandbox
    monkeypatch.setattr("apagent.io.tracker.read_tracker",
                        lambda *a, **k: (_ for _ in ()).throw(OSError(5, "disk trouble")))
    assert module.run(args(cfg)) == 1
    assert "Try again" in capsys.readouterr().out
