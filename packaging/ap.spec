# PyInstaller spec for AP, the Windows app (P1).
# Build from the repo root:  pyinstaller --noconfirm --clean packaging/ap.spec
# Output: dist/AP/AP.exe (one folder, no console window). The Inno Setup script
# (packaging/ap.iss) wraps that folder in a per-user installer.
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

ROOT = Path(SPECPATH).resolve().parent  # noqa: F821  (SPECPATH is set by PyInstaller)

datas = [
    (str(ROOT / "ui"), "ui"),  # the page, Orion and PDF.js; found through sys._MEIPASS
    (str(ROOT / "rules"), "rules"),  # the business rules (companies, naming, ...); ap.rules.rules_root()
]
datas += collect_data_files("webview")
# the dist-info, so importlib.metadata can name the versions shown in Settings → About
datas += copy_metadata("pywebview")
datas += copy_metadata("PyMuPDF")

a = Analysis(  # noqa: F821
    [str(ROOT / "packaging" / "launch.py")],
    pathex=[str(ROOT / "src")],
    datas=datas,
    hiddenimports=collect_submodules("ap") + collect_submodules("webview"),
    excludes=["tkinter"],
    noarchive=False,
)
pyz = PYZ(a.pure)  # noqa: F821
exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="AP",
    console=False,
    version=None,
)
coll = COLLECT(  # noqa: F821
    exe,
    a.binaries,
    a.datas,
    name="AP",
)
