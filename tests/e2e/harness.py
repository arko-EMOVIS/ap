"""The end-to-end harness: the page in Chromium on the REAL ``Api``. Dev only, never shipped.

- ``Harness`` serves ``ui/`` and one test channel on **127.0.0.1 only** (a random port):
  ``POST /__ap_test__/call/<name>`` runs ``Api.<name>(*args)`` and answers the way pywebview does
  (the result through ``json.dumps``, so a result pywebview could not send fails here too);
  ``GET /__ap_test__/events`` hands the page the scripts Python ran with ``evaluate_js``.
- ``shim.js`` (added to the page by ``conftest.py``, never by ``ui/``) stands in for
  ``window.pywebview.api`` and fires ``pywebviewready`` after load, as pywebview does.
- ``FakeWindow`` stands in for pywebview's window: the folder dialog answers with the path a test
  sets, ``evaluate_js`` is queued for the page, the window buttons are recorded.

Nothing here is imported by ``src/``; ``packaging/`` ships ``ui/`` and ``src/ap`` only.
The fixtures are in ``conftest.py``.
"""

from __future__ import annotations

import json
import mimetypes
import queue
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from webview.util import escape_string  # pywebview's own, so the escaping is the same

LOOPBACK = "127.0.0.1"
CHANNEL = "/__ap_test__/"
SHIM = Path(__file__).with_name("shim.js")

MIME = {
    ".mjs": "text/javascript", ".js": "text/javascript", ".css": "text/css",
    ".html": "text/html", ".json": "application/json", ".svg": "image/svg+xml",
    ".woff2": "font/woff2", ".wasm": "application/wasm", ".png": "image/png",
    ".ftl": "text/plain", ".bcmap": "application/octet-stream",
}


class _Server(ThreadingHTTPServer):
    """The test server. Its listen queue is long: a page load (or reload) in Edge opens many
    connections at once, and on Windows the default queue of 5 refused some of them
    (ERR_CONNECTION_REFUSED), leaving the page half loaded. Quiet about the page going away
    mid-answer (a test closing its browser context)."""

    request_queue_size = 128
    daemon_threads = True

    def handle_error(self, request: Any, client_address: Any) -> None:
        import sys

        if isinstance(sys.exc_info()[1], ConnectionError):
            return
        super().handle_error(request, client_address)


class FakeWindow:
    """pywebview's window, as far as ``Api`` uses it."""

    def __init__(self) -> None:
        self.dialog_answer: list[str] | None = None  # what the next folder dialog returns
        self.dialogs = 0
        self.scripts: queue.Queue[str] = queue.Queue()
        self.actions: list[str] = []
        self.native = None  # no WinForms form here

    def create_file_dialog(self, *args: Any, **kwargs: Any) -> list[str] | None:
        self.dialogs += 1
        return self.dialog_answer

    def evaluate_js(self, script: str) -> None:
        self.scripts.put(script)

    def minimize(self) -> None:
        self.actions.append("minimize")

    def maximize(self) -> None:
        self.actions.append("maximize")

    def restore(self) -> None:
        self.actions.append("restore")

    def destroy(self) -> None:
        self.actions.append("close")


class Harness:
    """``with Harness(api, ui_root) as h:`` then open ``h.url``."""

    def __init__(self, api: Any, ui_root: Path) -> None:
        self.api = api
        self.root = Path(ui_root).resolve()
        self.window = FakeWindow()
        api._attach(self.window)
        self.calls: list[tuple[str, list[Any]]] = []
        self.failures: list[str] = []  # calls pywebview could not have answered
        self._server = _Server((LOOPBACK, 0), self._handler())
        self._server.daemon_threads = True
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    @property
    def address(self) -> tuple[str, int]:
        return self._server.server_address[:2]

    @property
    def url(self) -> str:
        host, port = self.address
        return f"http://{host}:{port}/index.html"

    def __enter__(self) -> Harness:
        self._thread.start()
        return self

    def __exit__(self, *exc: Any) -> None:
        self._server.shutdown()
        self._server.server_close()

    # -- the HTTP side -------------------------------------------------------------------
    def _call(self, name: str, args: list[Any], call_id: str) -> tuple[int, bytes]:
        """Run ``Api.<name>`` and answer with the very script pywebview 6 would run in the page
        (``webview.util.js_bridge_call`` then ``Window.evaluate_js``): the result through
        ``json.dumps`` (no ``default=``), quoted into a JS literal, then escaped into ``eval("…")``.
        So a result pywebview cannot send, or a string its escaping breaks, fails here too."""
        self.calls.append((name, args))
        fn = getattr(self.api, name, None) if not name.startswith("_") else None
        if fn is None or not callable(fn):
            return 404, json.dumps({"message": f"{name} does not exist"}).encode()
        try:
            result = json.dumps(fn(*args)).replace("\\", "\\\\").replace("'", "\\'")
            retval = f"{{value: '{result}'}}"
        except Exception as exc:  # pywebview rejects the page's promise
            self.failures.append(f"{name}: {type(exc).__name__}: {exc}")
            error = json.dumps({"message": str(exc), "name": type(exc).__name__})
            quoted = error.replace("\\", "\\\\").replace("'", "\\'")
            retval = f"{{isError: true, value: '{quoted}'}}"
        script = f'window.__apTestReturn["{call_id}"]({retval})'
        return 200, f'eval("{escape_string(script)}")'.encode()

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        harness = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:  # quiet
                pass

            def _send(self, code: int, body: bytes, ctype: str) -> None:
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self) -> None:  # noqa: N802
                url = urlparse(self.path)
                if not url.path.startswith(CHANNEL + "call/"):
                    return self._send(404, b"{}", "application/json")
                name = unquote(url.path[len(CHANNEL + "call/"):])
                call_id = (parse_qs(url.query).get("id") or ["0"])[0]
                if not call_id.isdigit():
                    return self._send(400, b"{}", "application/json")
                length = int(self.headers.get("Content-Length") or 0)
                args = json.loads(self.rfile.read(length) or b"[]")
                code, body = harness._call(name, args, call_id)
                self._send(code, body, "text/javascript")

            def do_GET(self) -> None:  # noqa: N802
                path = unquote(urlparse(self.path).path)
                if path == CHANNEL + "events":
                    out = []
                    while True:
                        try:
                            out.append(harness.window.scripts.get_nowait())
                        except queue.Empty:
                            break
                    return self._send(200, json.dumps(out).encode(), "application/json")
                if path == "/favicon.ico":  # the browser asks by itself; WebView2 has none
                    return self._send(204, b"", "image/x-icon")
                target = (harness.root / path.lstrip("/")).resolve()
                if not target.is_relative_to(harness.root) or not target.is_file():
                    return self._send(404, b"not found", "text/plain")
                ctype = MIME.get(target.suffix.lower()) or mimetypes.guess_type(target.name)[0]
                self._send(200, target.read_bytes(), ctype or "application/octet-stream")

        return Handler


ANSWERED = "Object.keys(window.__apTestReturn).length === 0"


def at_rest(app: Harness, page: Any, timeout: float = 60_000) -> None:
    """The page is open and nothing goes on behind it: its own first refresh and the reading of the
    PDFs for GST and QST have ended, and the page has their events. Before that, new data replaces
    what a test put in the page, on a slow computer in the middle of the test."""
    page.wait_for_function(
        f"window.AP && AP.store && AP.store.phase === 'ready' && {ANSWERED}", timeout=timeout)
    ws = app.api._current()
    assert ws.wait(timeout / 1000) and ws.taxes.wait(timeout / 1000)
    app.window.evaluate_js("window.__apTestRest = true")  # after the events that wait already
    page.wait_for_function("window.__apTestRest === true", timeout=timeout)
    page.evaluate("AP.store.reload()")
    page.wait_for_function(f"!AP.store.refreshing && {ANSWERED}", timeout=timeout)
    page.evaluate("window.__apTestRest = false")
