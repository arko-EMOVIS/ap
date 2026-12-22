"""``ap --self-test``: does this build work? The Windows build runs it on the packaged exe.

Imports everything, checks the page files are there, builds the made-up world in a temporary
folder and runs one refresh through the bridge. Opens no window and touches nothing of the
person's: ``LOCALAPPDATA`` points into the temporary folder while it runs.
"""

from __future__ import annotations

import importlib
import os
import pkgutil
import re
import sys
import tempfile
import time
import traceback
from collections.abc import Callable
from pathlib import Path
from typing import Any

import ap
from ap.app.window import ui_root

TIMEOUT = 90.0
NEEDED = ("vendor/pdfjs/pdf.min.mjs", "vendor/pdfjs/pdf.worker.min.mjs")


def import_everything() -> list[str]:
    names = [m.name for m in pkgutil.walk_packages(ap.__path__, "ap.")
             if not m.name.endswith("__main__")]
    names += ["webview", "openpyxl", "pymupdf", "pandas"]
    if sys.platform == "win32":  # pragma: no cover - needs Windows
        names += ["pythoncom", "pywintypes", "win32com.client", "win32com.client.dynamic",
                  "win32gui", "win32timezone",
                  "webview.platforms.winforms", "webview.platforms.edgechromium"]
    for name in names:
        importlib.import_module(name)
    return names


def check_page(root: Path) -> None:
    """``index.html`` and everything it links to are there."""
    index = root / "index.html"
    if not index.is_file():
        raise RuntimeError(f"the page is missing: {index}")
    html = index.read_text(encoding="utf-8")
    html = re.sub(r"<!--.*?-->", "", html, flags=re.S)
    links = re.findall(r"""<(?:script|link|img)\b[^>]*?\b(?:src|href)=["']([^"']+)["']""", html)
    wanted = [u.split("?")[0].split("#")[0] for u in links
              if not re.match(r"[a-z]+:|//|#", u)]
    missing = [u for u in [*wanted, *NEEDED] if u and not (root / u).is_file()]
    if missing:
        raise RuntimeError("page files missing: " + ", ".join(missing))
    if getattr(sys, "frozen", False) and (root / "app" / "mock").exists():
        raise RuntimeError("the build holds the tests' made-up answers")


def check_excel_door() -> str:
    """The parts Go to Cell needs from Windows, without Excel: a date that comes from another
    program through COM (its conversion loads ``win32timezone`` on the way), and the search for
    running Excels."""
    if sys.platform != "win32":
        return "Go to Cell is for Windows: not checked here"
    from win32com.client import Dispatch  # pragma: no cover - needs Windows

    from ap.excel import ComDoor, cell_text

    door = ComDoor()
    with door.session():
        made = Dispatch("Scripting.FileSystemObject").GetFolder(tempfile.gettempdir()).DateCreated
        text = cell_text(made)
        if not re.match(r"(19|20)\d\d-\d\d-\d\d ", text):
            raise RuntimeError(f"a date from COM came back as {text!r}")
        books = len(door.workbooks())
        door.protected()
    return f"a date from COM reads as {text}; {books} workbooks open"


def check_outlook_door() -> str:
    """The parts Outlook needs from Windows, tried on another program: Outlook itself is the
    person's and stays untouched."""
    if sys.platform != "win32":
        return "Outlook is for Windows: not checked here"
    from win32com.client import dynamic  # pragma: no cover - needs Windows

    from ap.outlook import com

    with com():
        dynamic.Dispatch("Scripting.FileSystemObject").GetTempName()
    return "late-bound COM works, as Outlook needs it"


def _answer(result: Any, step: str) -> Any:
    if isinstance(result, dict) and "error" in result:
        raise RuntimeError(f"{step}: {result['error'].get('message')}")
    return result


def refresh_once(api: Any, timeout: float = TIMEOUT) -> dict:
    """One refresh through the bridge; returns the snapshot."""
    _answer(api.refresh(), "refresh")
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        got = _answer(api.snapshot(), "snapshot")
        if not got["refreshing"]:
            if not got["snapshot"]:
                raise RuntimeError("the refresh finished with nothing to show")
            return got["snapshot"]
        time.sleep(0.2)
    raise RuntimeError(f"the refresh did not finish in {timeout:.0f} seconds")


def _demo_api() -> Any:
    from ap.app.bridge import Api

    return Api(frameless=True, demo=True)


def run(*, report: Path | None = None, make_api: Callable[[], Any] = _demo_api) -> int:
    lines: list[str] = []
    before = os.environ.get("LOCALAPPDATA")
    try:
        with tempfile.TemporaryDirectory(prefix="ap-self-test-", ignore_cleanup_errors=True) as tmp:
            os.environ["LOCALAPPDATA"] = str(Path(tmp) / "local")
            lines.append(f"imported {len(import_everything())} modules")
            lines.append(check_excel_door())
            lines.append(check_outlook_door())
            check_page(ui_root())
            lines.append("page files are there")
            from ap.demo import build_world

            build_world(Path(tmp) / "world")
            lines.append("made-up world built")
            snapshot = refresh_once(make_api())
            lines.append(f"refreshed: {len(snapshot['invoices'])} invoices, "
                         f"{len(snapshot['changes'])} changes")
            if not snapshot["invoices"] or not snapshot["changes"]:
                raise RuntimeError("the refresh found no invoices or nothing to change")
            code = 0
            lines.append("OK")
    except BaseException:
        code = 1
        lines.append("FAILED\n" + traceback.format_exc())
    finally:
        if before is None:
            os.environ.pop("LOCALAPPDATA", None)
        else:
            os.environ["LOCALAPPDATA"] = before
    text = "\n".join(lines) + "\n"
    if report:
        report.write_text(text, encoding="utf-8")
    if sys.stdout is not None:
        print(text, end="")
    return code
