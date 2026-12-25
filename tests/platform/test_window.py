import mimetypes
import threading
import time
from types import SimpleNamespace
from wsgiref.simple_server import WSGIServer

import pytest

from ap.app import nativeframe, window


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


def test_screen_room():
    """1080p at 150%: Windows already tells AP 1280 x 672 while it scales AP's window."""
    area = SimpleNamespace(Width=1280, Height=672)
    screen = SimpleNamespace(frame=area, scale=1.5, width=1280, height=720)
    assert window.screen_room(screen, lambda: 1.0) == (1280, 672)
    area = SimpleNamespace(Width=1920, Height=1008)  # AP scales itself: these are real pixels
    assert window.screen_room(SimpleNamespace(frame=area), lambda: 1.5) == (1280, 672)
    plain = SimpleNamespace(frame=None, width=1440, height=900)
    assert window.screen_room(plain, lambda: 1.0) == (1440, 900)
    assert window.screen_room(None) is None


def test_the_main_screen_is_the_one_at_the_corner():
    left, main = SimpleNamespace(x=-1920, y=0), SimpleNamespace(x=0, y=0)
    assert window.main_screen(SimpleNamespace(screens=[left, main])) is main
    assert window.main_screen(SimpleNamespace(screens=[])) is None


class Closing:
    """The threads after the window closed: ``works`` seconds of a call, then stuck or not."""

    def __init__(self, name, works, stuck):
        self.name, self.works, self.stuck, self.at, self.left = name, works, stuck, 0.0, None

    def run(self):
        window.finish(
            lambda: {self.name} if self.at < self.works else set(),
            others=lambda: [1] if self.stuck or self.at < self.works else [],
            leave=lambda code: setattr(self, "left", self.at),
            clock=lambda: self.at,
            sleep=lambda s: setattr(self, "at", self.at + 1),
        )
        return self.left


def test_closing_waits_for_what_is_being_saved_and_not_for_a_page_that_is_gone():
    assert Closing("set_mark", 9, stuck=False).run() is None  # saved, and Python ends by itself
    assert 9 < Closing("set_mark", 9, stuck=True).run() < 15
    assert Closing("open_reminders", 9999, stuck=True).run() == 61  # Outlook never answered
    assert Closing("stamp", 300, stuck=False).run() is None  # it moves files: never cut off early


def test_window_and_start_options():
    options = window.window_options()
    assert options["frameless"] is False and options["url"].endswith(".html")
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

    def boom(*_, **__):
        raise RuntimeError("no window today")

    monkeypatch.setattr(window, "_open", boom)
    assert window.open_window() == 1
    assert said and said[0].startswith("AP could not start.") and "ap.log" in said[0]
    assert "no window today" in (tmp_path / "AP" / "logs" / "ap.log").read_text(encoding="utf-8")


def test_the_page_reaches_the_top_edge_and_the_other_sides_stay_windows():
    whole, usual = (100, 50, 1600, 990), (108, 81, 1592, 982)
    assert nativeframe.client_rect(whole, usual, maximized=False, frame=8) == (108, 50, 1592, 982)
    # maximized, the window hangs 8 pixels over the screen on every side
    whole, usual = (-8, -8, 1928, 1048), (0, 23, 1920, 1040)
    full = nativeframe.client_rect(whole, usual, maximized=True, frame=8)
    assert full == (0, 0, 1920, 1040)
    hidden = nativeframe.client_rect(whole, usual, maximized=True, frame=8, autohide=True)
    assert hidden == (0, 0, 1920, 1038)


@pytest.mark.parametrize("works", [True, False])
def test_a_window_that_keeps_its_title_bar_says_so(works):
    calls, said = [], []

    class Chrome:
        def __init__(self, form):
            calls.append("made")

        def on_webview_ready(self, sender, args):
            settings = sender.CoreWebView2.Settings
            calls.append(getattr(settings, "IsNonClientRegionSupportEnabled", 0))

    def take(hwnd):
        if not works:
            raise OSError("no")
        return lambda: calls.append("given back")

    nativeframe.patch(Chrome, said.append, take)
    chrome = Chrome(SimpleNamespace(Handle=SimpleNamespace(ToInt64=lambda: 5)))
    sender = SimpleNamespace(CoreWebView2=SimpleNamespace(Settings=SimpleNamespace()))
    chrome.on_webview_ready(sender, SimpleNamespace(IsSuccess=True))
    # the drag regions are on before pywebview opens the page
    assert said == [works] and calls == ["made", True if works else 0]


@pytest.mark.parametrize("trouble", ["webview2", "old webview2", "page", "none"])
def test_windows_title_bar_comes_back_when_the_page_cannot_be_one(trouble):
    said, back, looked = [], [], threading.Event()

    class Chrome:
        def __init__(self, form):
            pass

        def on_webview_ready(self, sender, args):
            pass

    class Old:
        def __setattr__(self, name, value):
            raise AttributeError(name)

    def alive():
        looked.set()
        return trouble != "page"

    nativeframe.patch(
        Chrome, said.append, lambda hwnd: lambda: back.append(hwnd),
        alive=alive, patience=0.05, on_window=lambda form, work: work())
    chrome = Chrome(SimpleNamespace(Handle=SimpleNamespace(ToInt64=lambda: 5)))
    settings = Old() if trouble == "old webview2" else SimpleNamespace()
    sender = SimpleNamespace(CoreWebView2=SimpleNamespace(Settings=settings))
    chrome.on_webview_ready(sender, SimpleNamespace(IsSuccess=trouble != "webview2"))
    assert looked.wait(5)
    time.sleep(0.1)
    assert (said, back) == (([True], []) if trouble == "none" else ([True, False], [5]))


def test_the_framed_window_draws_no_buttons():
    said = []
    nativeframe.prepare(said.append, framed=True, platform="win32")
    nativeframe.prepare(said.append, framed=False, platform="linux")
    assert said == [False, True]
