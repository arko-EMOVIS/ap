# PyInstaller spec for the portable beta: ONE file, dist/AP-Beta.exe, no console window.
# Build from the repo root:  pyinstaller --noconfirm --clean packaging/ap-portable.spec
#
# What it is: the same app as the installer (packaging/ap.spec), packed into a single exe that
# is downloaded and double-clicked. Nothing is installed, no Start menu entry, no uninstaller;
# delete the file to remove it. It unpacks itself into a temporary folder at each start
# (sys._MEIPASS, which ui_root() and rules_root() already use), so it opens a few seconds slower
# than the installed app. Its data (the record, settings) lives where the installed app's does.
# Published by .github/workflows/windows-installer.yml as the rolling "AP Beta" pre-release.
# What goes into the build is in packaging/spec_common.py, shared with ap.spec.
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
    a.binaries,
    a.datas,
    [],
    name="AP-Beta",
    console=False,
    icon=common.ICON,
    version=None,
)
