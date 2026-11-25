"""The app's icon is in the repo and used by both builds and the installer."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_icon_is_a_windows_icon():
    data = (ROOT / "packaging" / "ap.ico").read_bytes()
    assert data[:4] == b"\x00\x00\x01\x00"  # ICO header
    assert int.from_bytes(data[4:6], "little") >= 1  # at least one size


def test_both_builds_and_the_installer_use_it():
    assert "icon=common.ICON" in (ROOT / "packaging" / "ap.spec").read_text()
    assert "icon=common.ICON" in (ROOT / "packaging" / "ap-portable.spec").read_text()
    assert "SetupIconFile=ap.ico" in (ROOT / "packaging" / "ap.iss").read_text()
