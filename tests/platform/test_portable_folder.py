import importlib.util
import zipfile
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location(
    "portable_folder", Path(__file__).resolve().parents[2] / "packaging" / "portable_folder.py")
packer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(packer)


def zipped(path, files):
    with zipfile.ZipFile(path, "w") as z:
        for name, text in files.items():
            z.writestr(name, text)
    return path


def test_the_folder_holds_python_the_libraries_and_the_app(tmp_path):
    python = zipped(tmp_path / "python.nupkg", {
        "tools/pythonw.exe": "x", "tools/Lib/os.py": "", "tools/Lib/test/a.py": "",
        "python.nuspec": ""})
    wheels = tmp_path / "wheels"
    wheels.mkdir()
    zipped(wheels / "a.whl", {"a/__init__.py": "", "a-1.data/platlib/b.pyd": "",
                              "a-1.data/scripts/a.exe": "", "pymupdf/layout/m.onnx": ""})
    packer.build(python, wheels, tmp_path / "out.zip")
    with zipfile.ZipFile(tmp_path / "out.zip") as z:
        names = {n.removeprefix("AP Test/") for n in z.namelist()}
        assert b"-m ap" in z.read("AP Test/Open AP.bat")
        # Windows marks a downloaded zip's files, and .NET would refuse its DLLs without this
        assert b'loadFromRemoteSources enabled="true"' in z.read(
            "AP Test/python/pythonw.exe.config")
    site = "python/Lib/site-packages/"
    assert {"python/pythonw.exe", "python/Lib/os.py", f"{site}a/__init__.py", f"{site}b.pyd",
            f"{site}ap.pth", "app/src/ap/__main__.py", "app/ui/index.html"} <= names
    assert not [n for n in names if "/test/" in n or "scripts" in n or "layout" in n
                or n.startswith("app/ui/app/mock") or "__pycache__" in n]


def test_a_wheel_cannot_write_outside_the_folder(tmp_path):
    python = zipped(tmp_path / "python.nupkg", {})
    zipped(tmp_path / "bad.whl", {"../bad.py": ""})
    with pytest.raises(ValueError, match="unsafe"):
        packer.build(python, tmp_path, tmp_path / "out.zip")


def test_a_missing_library_stops_it(tmp_path):
    zipped(tmp_path / "pandas-3.0-py3-none-any.whl", {})
    with pytest.raises(SystemExit, match="pywebview") as stop:
        packer.check(tmp_path)
    assert "pandas" not in str(stop.value).split(": ")[-1]
