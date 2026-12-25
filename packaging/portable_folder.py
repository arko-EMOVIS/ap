"""AP as a folder for Windows, packed on any computer, without GitHub Actions or PyInstaller.

    python packaging/portable_folder.py <python.nupkg> <folder of Windows wheels> <out.zip>

Python for Windows comes from Python's own NuGet package, the libraries are their Windows wheels
(the versions the tests ran with), and AP is this checkout. Nothing is compiled. The person
extracts the zip and double-clicks "Open AP.bat". It is for trying a change when the usual build
cannot run; nothing here proves that it works on Windows.
"""

from __future__ import annotations

import sys
import zipfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent.parent
TOP = "AP Test"
SITE = f"{TOP}/python/Lib/site-packages"
# parts of Python that AP never uses
NOT_NEEDED = ("Lib/test/", "Lib/idlelib/", "Lib/ensurepip/", "Lib/tkinter/", "Lib/turtledemo/",
              "Lib/site-packages/", "include/", "libs/", "Scripts/")
# Windows marks what comes out of a downloaded zip, and .NET Framework then refuses to load
# pythonnet's and WebView2's DLLs ("Failed to resolve Python.Runtime.Loader.Initialize"). This is
# Microsoft's own setting for a program that trusts the files beside it; it is for this Python only.
TRUST = """<?xml version="1.0" encoding="utf-8"?>
<configuration>
  <runtime>
    <loadFromRemoteSources enabled="true"/>
  </runtime>
</configuration>
"""
OPEN = '@echo off\r\nstart "" "%~dp0python\\pythonw.exe" -m ap %*\r\n'


def wheel_path(name: str) -> str | None:
    """Where a file of a wheel is installed, or None for one AP does not need. Pure."""
    if name.startswith("pymupdf/layout/"):  # page-layout models, 30 MB
        return None
    first, _, rest = name.partition("/")
    if not first.endswith(".data"):
        return f"{SITE}/{name}"
    kind, _, inside = rest.partition("/")
    return f"{SITE}/{inside}" if kind in ("purelib", "platlib") and inside else None


def app_files() -> list[tuple[Path, str]]:
    found = []
    for folder in ("src", "ui"):
        for f in sorted((ROOT / folder).rglob("*")):
            rel = f.relative_to(ROOT)
            skip = "__pycache__" in rel.parts or any(p.endswith(".egg-info") for p in rel.parts)
            if f.is_file() and not skip:
                found.append((f, f"{TOP}/app/{rel.as_posix()}"))
    return found


def check(wheels: Path) -> None:
    """Stop when a library AP needs is not there: the zip would not open."""
    have = {w.name.split("-")[0].lower() for w in wheels.glob("*.whl")}
    if missing := {"fonttools", "olefile", "openpyxl", "pandas", "pydantic", "pymupdf",
                   "pythonnet", "pywebview", "pywin32"} - have:
        raise SystemExit(f"Not in {wheels}: {', '.join(sorted(missing))}")


def build(python: Path, wheels: Path, out: Path) -> None:
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        with zipfile.ZipFile(python) as src:
            for name in src.namelist():
                rel = name.removeprefix("tools/")
                if name.startswith("tools/") and rel and not name.endswith("/") \
                        and not rel.startswith(NOT_NEEDED):
                    z.writestr(f"{TOP}/python/{rel}", src.read(name))
        for wheel in sorted(wheels.glob("*.whl")):
            with zipfile.ZipFile(wheel) as src:
                for name in src.namelist():
                    if ".." in PurePosixPath(name).parts:
                        raise ValueError(f"{wheel.name} has an unsafe path")
                    to = None if name.endswith("/") else wheel_path(name)
                    if to:
                        z.writestr(to, src.read(name))
        z.writestr(f"{SITE}/ap.pth", "..\\..\\..\\app\\src\n")
        for f, to in app_files():
            z.write(f, to)
        for exe in ("python.exe", "pythonw.exe"):
            z.writestr(f"{TOP}/python/{exe}.config", TRUST)
        z.writestr(f"{TOP}/Open AP.bat", OPEN)


if __name__ == "__main__":
    check(Path(sys.argv[2]))
    build(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]))
