"""``ap db status`` and ``ap db backup``."""

from __future__ import annotations

from ap.__main__ import main


def _config(tmp_path):
    root = tmp_path / "AP Folders"
    (root / "a" / "_agent").mkdir(parents=True)
    db = tmp_path / "Local" / "AP.sqlite"
    cfg = tmp_path / "local.toml"
    cfg.write_text(
        "[paths]\n"
        f"sandbox_root = '{root}'\nautomation = 'a'\ntracker = 't.xlsx'\n"
        f"[store]\ndatabase = '{db}'\n",
        encoding="utf-8",
    )
    return cfg, root, db


def test_status_without_a_database_writes_nothing(tmp_path, capsys):
    cfg, _, db = _config(tmp_path)
    assert main(["--config", str(cfg), "db", "status"]) == 0
    assert "No database yet" in capsys.readouterr().out
    assert not db.exists()


def test_backup_then_status(tmp_path, capsys):
    cfg, root, _ = _config(tmp_path)
    assert main(["--config", str(cfg), "db", "backup", "--today", "2026-11-22"]) == 0
    assert (root / "a" / "AP App" / "Backups" / "AP Backup 2026-11-22.sqlite").is_file()
    assert main(["--config", str(cfg), "db", "backup", "--today", "2026-11-22"]) == 0
    assert "already there" in capsys.readouterr().out
    assert main(["--config", str(cfg), "db", "status"]) == 0
    out = capsys.readouterr().out
    assert "Invoices: 0" in out and "Ready to Record: 0" in out


def test_a_database_option_in_a_synced_folder_is_refused(tmp_path, capsys):
    cfg, root, _ = _config(tmp_path)
    target = root / "AP.sqlite"
    assert main(["--config", str(cfg), "db", "status", "--database", str(target)]) == 1
    assert "REFUSED" in capsys.readouterr().out
    assert not target.exists()
