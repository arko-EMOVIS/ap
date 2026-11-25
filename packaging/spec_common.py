"""What the two PyInstaller specs share (ap.spec: the installer's folder build; ap-portable.spec:
the one-file beta exe), so the two builds cannot drift apart. Imported by the specs; needs
PyInstaller, so it only runs inside a build."""

from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

ROOT = Path(__file__).resolve().parent.parent
ENTRY = str(ROOT / "packaging" / "launch.py")
PATHEX = [str(ROOT / "src")]
EXCLUDES = ["tkinter"]
# The app's icon (Arko, November 25, 2026): AP.exe, AP-Beta.exe, the window and the installer.
ICON = str(ROOT / "packaging" / "ap.ico")


def datas():
    found = [
        (str(ROOT / "ui"), "ui"),  # the page, Orion and PDF.js; found through sys._MEIPASS
        (str(ROOT / "rules"), "rules"),  # the business rules; ap.rules.rules_root()
    ]
    found += collect_data_files("webview")
    # the dist-info, so importlib.metadata can name the versions shown in Settings -> About
    found += copy_metadata("pywebview")
    found += copy_metadata("PyMuPDF")
    return found


def hiddenimports():
    return collect_submodules("ap") + collect_submodules("webview")
