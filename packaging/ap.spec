# PyInstaller spec for AP, the Windows app (P1).
# Build from the repo root:  pyinstaller --noconfirm --clean packaging/ap.spec
# Output: dist/AP/AP.exe (one folder, no console window). The Inno Setup script
# (packaging/ap.iss) wraps that folder in a per-user installer.
# What goes into the build is in packaging/spec_common.py, shared with ap-portable.spec.
import sys
from pathlib import Path

sys.path.insert(0, str(Path(SPECPATH).resolve()))  # noqa: F821  (SPECPATH is set by PyInstaller)
import spec_common as common  # noqa: E402

a = Analysis(  # noqa: F821
    [common.ENTRY],
    pathex=common.PATHEX,
    datas=common.datas(),
    hiddenimports=common.hiddenimports(),
    excludes=common.EXCLUDES,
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
    icon=common.ICON,
    version=None,
)
coll = COLLECT(  # noqa: F821
    exe,
    a.binaries,
    a.datas,
    name="AP",
)
