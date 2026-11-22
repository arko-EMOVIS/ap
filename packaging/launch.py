"""Entry script for the PyInstaller build: opens the AP window (same as ``python -m ap.app``)."""

import runpy

if __name__ == "__main__":
    runpy.run_module("ap.app", run_name="__main__", alter_sys=True)
