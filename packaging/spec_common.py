"""What the two PyInstaller specs share (ap.spec: the installer's folder build; ap-portable.spec:
the one-file beta exe), so the two builds cannot drift apart. Imported by the specs; needs
PyInstaller, so it only runs inside a build."""

from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

ROOT = Path(__file__).resolve().parent.parent
ENTRY = str(ROOT / "packaging" / "launch.py")
PATHEX = [str(ROOT / "src")]
EXCLUDES = ["tkinter", "matplotlib", "pytest", "playwright"]
# The app's icon (Arko, November 25, 2026): AP.exe, AP-Beta.exe, the window and the installer.
ICON = str(ROOT / "packaging" / "ap.ico")
# pywin32 (Go to Cell talks to Excel, reminders to Outlook): parts that are only named at run time.
PYWIN32 = [
    "pythoncom",
    "pywintypes",
    "win32api",
    "win32con",
    "win32gui",
    "win32process",
    "win32timezone",  # imported from C as soon as a cell holds a date
    "win32com",
    "win32com.client",
    "win32com.client.dynamic",
]


def datas():
    # the page, Orion and PDF.js; found through sys._MEIPASS. Not the made-up answers the page's
    # tests use: they must never be able to show up in the installed app
    ui = ROOT / "ui"
    found = [
        (str(f), str(f.parent.relative_to(ROOT)))
        for f in sorted(ui.rglob("*"))
        if f.is_file() and ui / "app" / "mock" not in f.parents
    ]
    found += collect_data_files("webview")
    # the dist-info, so importlib.metadata can name the versions shown in Settings -> About
    found += copy_metadata("ap")
    found += copy_metadata("pywebview")
    found += copy_metadata("PyMuPDF")
    return found


def hiddenimports():
    return collect_submodules("ap") + collect_submodules("webview") + PYWIN32
