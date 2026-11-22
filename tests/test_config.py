from pathlib import Path

import pytest
from pydantic import ValidationError

from ap.config import REPO_ROOT, Config, OutsideSandboxError, load_config
from ap.rules import load_companies


def make_config(root: Path, **paths) -> Config:
    base = {
        "sandbox_root": root,
        "automation": Path("1391 - Co") / "Accounts Payable" / "Automation",
        "tracker": Path("1391 - Co") / "Accounts Payable" / "Tracker.xlsx",
    }
    return Config.model_validate({"paths": base | paths})


def test_example_config_parses():
    cfg = load_config(REPO_ROOT / "config" / "local.example.toml")
    assert cfg.run.mode == "sandbox"
    assert cfg.inbox_dir.parent == cfg.automation_dir
    assert cfg.tracker_path.parent == cfg.automation_dir.parent


def test_paths_resolve_inside_sandbox(tmp_path):
    cfg = make_config(tmp_path / "AP Folders")
    assert cfg.inbox_dir == tmp_path / "AP Folders/1391 - Co/Accounts Payable/Automation/00 Inbox"
    assert cfg.guard(cfg.sandbox_root / "a & b" / "x.pdf").name == "x.pdf"


@pytest.mark.parametrize(
    "outside",
    [
        lambda root: root.parent,
        lambda root: root.parent / "Sibling" / "x.pdf",
        lambda root: root / ".." / "x.pdf",
        lambda root: root / "1391" / ".." / ".." / "x.pdf",
        lambda root: Path(str(root) + " Copy") / "x.pdf",
    ],
)
def test_guard_rejects_paths_outside_sandbox(tmp_path, outside):
    cfg = make_config(tmp_path / "AP Folders")
    with pytest.raises(OutsideSandboxError):
        cfg.guard(outside(cfg.sandbox_root))


def test_configured_folder_cannot_escape_sandbox(tmp_path):
    cfg = make_config(tmp_path / "AP Folders", automation=Path("..") / "Live")
    with pytest.raises(OutsideSandboxError):
        _ = cfg.automation_dir
    cfg = make_config(tmp_path / "AP Folders", inbox=tmp_path / "Elsewhere")
    with pytest.raises(OutsideSandboxError):
        _ = cfg.inbox_dir


def test_live_mode_is_refused(tmp_path):
    with pytest.raises(ValidationError):
        Config.model_validate(
            {
                "paths": {"sandbox_root": tmp_path, "automation": "A", "tracker": "T.xlsx"},
                "run": {"mode": "live"},
            }
        )


def test_check_rules_load_with_exact_decimals():
    from decimal import Decimal

    from ap.rules import load_checks

    rules = load_checks()
    assert rules.totals.qst_per_gst_min == Decimal("1.95")
    assert rules.totals.gst_max_rate == Decimal("0.0505")
    assert rules.dates.max_days_after_email == 7 and rules.duplicates.near_days == 7
    assert rules.bill_to.company["1391"] == ("emovis us",)
    assert rules.bill_to.ambiguous == ("emovis",)
    assert "emovis sas" in rules.bill_to.other_group
    assert "new bank" in rules.bank.bank_change_phrases
    assert rules.aws.vendor_names == ("amazon web services",)
    assert set(rules.bill_to.company) == {c.code for c in load_companies().company}


def test_check_rules_refuse_floats_and_unknown_keys(tmp_path):
    from ap.rules import load_checks

    text = (REPO_ROOT / "rules" / "checks.toml").read_text(encoding="utf-8")
    bad = tmp_path / "bad.toml"
    bad.write_text(text.replace('gst_max_rate = "0.0505"', "gst_max_rate = 0.0505"),
                   encoding="utf-8")
    with pytest.raises(ValueError):
        load_checks(bad)
    bad.write_text(text + "\n[extra]\nx = 1\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_checks(bad)


def test_company_rules():
    rules = load_companies()
    assert [c.code for c in rules.company] == ["1279", "1280", "1320", "1391"]
    assert rules.by_code("1280").paid_month_folder == "MM"
    assert rules.by_code("1391").paid_month_folder == "MM YYYY"


def test_database_defaults_to_app_data_outside_the_sandbox(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    cfg = make_config(tmp_path / "AP Folders")
    assert cfg.database_path == tmp_path / "Local" / "AP" / "AP.sqlite"
    assert cfg.backups_dir == cfg.automation_dir / "AP App" / "Backups"


@pytest.mark.parametrize("where", [
    lambda root, tmp: root / "db" / "AP.sqlite",
    lambda root, tmp: tmp / "OneDrive - Emovis" / "AP.sqlite",
    lambda root, tmp: tmp / "Synced" / "AP.sqlite",
])
def test_database_in_a_synced_folder_is_refused(tmp_path, monkeypatch, where):
    from ap.config import SyncedDatabaseError

    monkeypatch.setenv("OneDriveCommercial", str(tmp_path / "Synced"))
    root = tmp_path / "AP Folders"
    cfg = Config.model_validate({
        "paths": {"sandbox_root": root, "automation": "a", "tracker": "t.xlsx"},
        "store": {"database": where(root, tmp_path)},
    })
    with pytest.raises(SyncedDatabaseError):
        _ = cfg.database_path


def test_backups_folder_must_stay_in_the_sandbox(tmp_path):
    cfg = Config.model_validate({
        "paths": {"sandbox_root": tmp_path / "AP Folders", "automation": "a",
                  "tracker": "t.xlsx"},
        "store": {"backups": "../../../elsewhere"},
    })
    with pytest.raises(OutsideSandboxError):
        _ = cfg.backups_dir


def test_user_name_falls_back_to_windows_user(tmp_path):
    cfg = make_config(tmp_path)
    assert cfg.user_name
    named = Config.model_validate({**cfg.model_dump(), "user": {"name": " Arko "}})
    assert named.user_name == "Arko"
