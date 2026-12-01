"""Window options and finding ui/ (pure functions: no GUI is started)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from ap.app import window


def test_ui_root_finds_index_html():
    root = window.ui_root()
    assert (root / "index.html").is_file()
    assert (root / "vendor" / "orion" / "orion.css").is_file()
    assert (root / "vendor" / "pdfjs" / "pdf.min.mjs").is_file()


def test_ui_root_prefers_a_pyinstaller_bundle(tmp_path, monkeypatch):
    (tmp_path / "ui").mkdir()
    (tmp_path / "ui" / "index.html").write_text("<!doctype html>", encoding="utf-8")
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    assert window.ui_root() == tmp_path / "ui"


def test_frameless_window_options():
    opts = window.window_options()
    assert opts["title"] == "AP"
    assert opts["frameless"] is True
    assert opts["easy_drag"] is False
    assert opts["text_select"] is True
    assert opts["zoomable"] is False
    assert opts["min_size"][0] >= 1000
    assert Path(opts["url"]).name == "index.html" and Path(opts["url"]).is_file()
    assert "js_api" not in opts


def test_framed_fallback_keeps_windows_title_bar():
    assert window.window_options(framed=True)["frameless"] is False


def test_start_options_serve_static_files_locally_and_keep_settings(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    opts = window.start_options()
    assert opts["http_server"] is True
    assert opts["debug"] is False
    assert opts["private_mode"] is False
    assert Path(opts["storage_path"]) == tmp_path / "AP" / "webview"


def test_importing_the_app_modules_does_not_import_pywebview():
    code = ("import sys, ap.app.window, ap.app.bridge, ap.app.events, ap.app.__main__; "
            "print('webview' in sys.modules)")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "False"


def test_pdfjs_modules_are_served_as_javascript(monkeypatch):
    import mimetypes

    from ap.app.window import fix_mime_types

    mimetypes.add_type("text/plain", ".mjs")  # as a PC's registry may say
    fix_mime_types()
    assert mimetypes.guess_type("ui/vendor/pdfjs/pdf.min.mjs")[0] == "text/javascript"
    assert mimetypes.guess_type("pdf.worker.min.mjs")[0] == "text/javascript"
    assert mimetypes.guess_type("x.wasm")[0] == "application/wasm"


def test_the_local_server_keeps_many_connections_waiting():
    """WebView2 loads the page's files over several connections at once; Python's default
    queue of 5 refused some on Windows, so the page started without some scripts."""
    from wsgiref.simple_server import WSGIServer

    from webview.http import ThreadedAdapter  # pywebview's own server adapter

    from ap.app.window import SERVER_QUEUE, widen_server_queue

    widen_server_queue()
    assert WSGIServer.request_queue_size >= SERVER_QUEUE
    assert ThreadedAdapter is not None  # still the wsgiref-based server this widens
