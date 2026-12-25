"""What only Windows can prove about updates: a running exe is replaced, and Windows keeps the key."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from ap.updates import OLD, WindowsKeys
from tests.services.test_updates import BODY, KEY, GitHub, make

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="needs Windows")


def test_an_exe_that_is_running_is_replaced(tmp_path):
    exe = tmp_path / "My Apps & More" / "AP-Beta.exe"
    exe.parent.mkdir()
    shutil.copyfile(Path(os.environ["SystemRoot"]) / "System32" / "cmd.exe", exe)
    running = subprocess.Popen([str(exe)], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL)
    try:
        up = make(exe, GitHub())
        assert up.check()["state"] == "ready", up.status()
        assert running.poll() is None and up.finish()
        assert exe.read_bytes() == BODY
        up._clean()  # the old one is still running: nothing breaks, it goes at a later start
    finally:
        running.communicate(b"exit\r\n", timeout=30)
    up._clean()
    assert not exe.with_name(exe.name + OLD).exists() and exe.read_bytes() == BODY


def test_windows_keeps_the_key():
    keys = WindowsKeys()
    keys.NAME = "AP updates (test)"
    keys.remove()
    try:
        assert keys.read() == ""
        keys.save(KEY)
        assert WindowsKeys.read(keys) == KEY
    finally:
        keys.remove()
    assert keys.read() == ""
