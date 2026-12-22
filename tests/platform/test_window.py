import mimetypes
from types import SimpleNamespace
from wsgiref.simple_server import WSGIServer

import pytest

from ap.app import window, workarea


@pytest.fixture(autouse=True)
def local(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))


@pytest.mark.parametrize(
    ("screen", "size", "smallest", "maximized"),
    [
        (None, (1500, 940), (1100, 700), False),
        ((2560, 1392), (1500, 940), (1100, 700), False),
        ((1920, 1032), (1500, 940), (1100, 700), False),
        ((1366, 720), (1366, 720), (1100, 700), True),
        ((1280, 672), (1280, 672), (1100, 672), True),
        ((911, 472), (911, 472), (911, 472), True),
        ((0, 0), (1500, 940), (1100, 700), False),
    ],
)
def test_start_size_fits_the_screen(screen, size, smallest, maximized):
    got = window.fit_size(screen)
    assert (got["width"], got["height"]) == size
    assert got["min_size"] == smallest and got["maximized"] is maximized


def test_screen_room_is_scaled():
    area = SimpleNamespace(Width=2880, Height=1620)
    webview = SimpleNamespace(screens=[SimpleNamespace(frame=area, scale=1.5, width=0, height=0)])
    assert window.screen_room(webview) == (1920, 1080)
    plain = SimpleNamespace(screens=[SimpleNamespace(frame=None, width=1440, height=900)])
    assert window.screen_room(plain) == (1440, 900)
    assert window.screen_room(SimpleNamespace(screens=[])) is None


def test_window_and_start_options():
    options = window.window_options()
    assert options["frameless"] and not options["easy_drag"] and options["url"].endswith(".html")
    assert window.window_options(framed=True)["frameless"] is False
    start = window.start_options(platform="win32")
    assert start["gui"] == "edgechromium" and start["http_server"] and not start["debug"]
    assert not start["private_mode"] and start["storage_path"].endswith("webview")
    assert "gui" not in window.start_options(platform="linux")


def test_mime_types_and_queue():
    mimetypes.add_type("text/plain", ".mjs")  # a registry that has it wrong
    window.fix_mime_types()
    assert mimetypes.guess_type("pdf.min.mjs")[0] == "text/javascript"
    window.widen_server_queue()
    assert WSGIServer.request_queue_size >= window.SERVER_QUEUE


def test_webview2_version():
    def found(hive, key):
        if hive == "HKEY_CURRENT_USER":
            return "131.0.1"
        raise FileNotFoundError(key)

    def missing(hive, key):
        raise FileNotFoundError(key)

    assert window.webview2_version(found) == "131.0.1"
    assert window.webview2_version(missing) is None
    assert window.webview2_version(lambda hive, key: "0.0.0.0") is None


def test_a_start_that_fails_says_so_and_logs(monkeypatch, tmp_path):
    said = []
    monkeypatch.setattr(window, "tell", said.append)

    def boom(**_):
        raise RuntimeError("no window today")

    monkeypatch.setattr(window, "_open", boom)
    assert window.open_window() == 1
    assert said and said[0].startswith("AP could not start.") and "ap.log" in said[0]
    assert "no window today" in (tmp_path / "AP" / "logs" / "ap.log").read_text(encoding="utf-8")


class _Event:
    def __init__(self):
        self.handlers = []

    def __iadd__(self, handler):
        self.handlers.append(handler)
        return self

    def __call__(self):
        for handler in self.handlers:
            handler()


def test_maximize_keeps_clear_of_the_taskbar():
    assert workarea.maximized_bounds((1920, 0, 1920, 1040), (1920, 0, 1920, 1080)) == (
        0, 0, 1920, 1040)
    form = SimpleNamespace(Move=_Event(), Resize=_Event(), LocationChanged=_Event())
    shown = _Event()
    win = SimpleNamespace(native=form, events=SimpleNamespace(shown=shown))
    fix = workarea.WorkAreaFix(screen_of=lambda f: ((0, 0, 1920, 1040), (0, 0, 1920, 1080)),
                               rectangle=lambda r: r, invoke=lambda f, fn: fn())
    workarea.wire(win, frameless=False, fix=fix, platform="win32")
    workarea.wire(win, frameless=True, fix=fix, platform="linux")
    assert not shown.handlers
    workarea.wire(win, frameless=True, fix=fix, platform="win32")
    shown()
    assert form.MaximizedBounds == (0, 0, 1920, 1040)
