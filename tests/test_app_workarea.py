"""Maximize keeps clear of the Windows taskbar (ap.app.workarea). Windows-only parts are faked."""

from __future__ import annotations

from typing import Any

import pytest

from ap.app import workarea
from ap.app.workarea import WorkAreaFix, maximized_bounds


@pytest.mark.parametrize(
    ("work", "bounds", "expected"),
    [
        # primary monitor, taskbar at the bottom (48 px)
        ((0, 0, 1920, 1032), (0, 0, 1920, 1080), (0, 0, 1920, 1032)),
        # secondary monitor to the right: desktop x starts at 1920, the offset is still relative
        ((1920, 0, 1920, 1032), (1920, 0, 1920, 1080), (0, 0, 1920, 1032)),
        # a monitor to the left (negative x), taskbar at the bottom
        ((-1920, 0, 1920, 1040), (-1920, 0, 1920, 1080), (0, 0, 1920, 1040)),
        # taskbar on the left (60 px)
        ((60, 0, 1860, 1080), (0, 0, 1920, 1080), (60, 0, 1860, 1080)),
        # taskbar on top (40 px), on the right-hand monitor
        ((1920, 40, 1920, 1040), (1920, 0, 1920, 1080), (0, 40, 1920, 1040)),
        # taskbar on the left of a left-hand monitor
        ((-1860, 0, 1860, 1080), (-1920, 0, 1920, 1080), (60, 0, 1860, 1080)),
    ],
)
def test_maximized_bounds(work, bounds, expected):
    assert maximized_bounds(work, bounds) == expected


class FakeForm:
    def __init__(self) -> None:
        self.MaximizedBounds: Any = None
        self.InvokeRequired = True
        self.handlers: dict[str, list] = {"Move": [], "Resize": [], "LocationChanged": []}

    def __getattr__(self, name: str) -> Any:  # pragma: no cover - only for the events below
        raise AttributeError(name)


class _Event:
    def __init__(self) -> None:
        self.fns: list = []

    def __iadd__(self, fn):
        self.fns.append(fn)
        return self

    def fire(self) -> None:
        for fn in self.fns:
            fn(None, None)


def make_form() -> Any:
    form = FakeForm()
    for name in ("Move", "Resize", "LocationChanged"):
        object.__setattr__(form, name, _Event())
    return form


def make_fix(screens: list, calls: list | None = None) -> WorkAreaFix:
    """``screens`` is read one entry at a time (the last repeats), to follow a moving window."""

    def screen_of(_form):
        return screens.pop(0) if len(screens) > 1 else screens[0]

    def invoke(form, fn):
        if calls is not None:
            calls.append("invoke")
        fn()

    return WorkAreaFix(screen_of=screen_of, rectangle=lambda r: ("Rect", *r), invoke=invoke)


def test_attach_sets_bounds_and_follows_moves():
    form = make_form()
    primary = ((0, 0, 1920, 1032), (0, 0, 1920, 1080))
    second = ((1920, 0, 1920, 1040), (1920, 0, 1920, 1080))
    fix = make_fix([primary, second, second])
    fix.attach(form)
    assert form.MaximizedBounds == ("Rect", 0, 0, 1920, 1032)
    form.Move.fire()  # the window was dragged to the other monitor
    assert form.MaximizedBounds == ("Rect", 0, 0, 1920, 1040)
    form.Resize.fire()
    form.LocationChanged.fire()
    assert form.MaximizedBounds == ("Rect", 0, 0, 1920, 1040)


def test_apply_failure_is_logged_not_raised(caplog):
    def boom(_form):
        raise RuntimeError("no monitor")

    fix = WorkAreaFix(screen_of=boom, rectangle=lambda r: r, invoke=lambda f, fn: fn())
    form = make_form()
    fix.apply(form)
    assert form.MaximizedBounds is None
    assert "taskbar" in caplog.text


class FakeEvents:
    def __init__(self) -> None:
        self.shown = _Event()


class FakeWindow:
    def __init__(self, native: Any = None) -> None:
        self.native = native
        self.events = FakeEvents()


class FakeApi:
    def __init__(self, frameless: bool = True) -> None:
        self._frameless = frameless
        self._before_maximize = None


SCREEN = [((0, 0, 1920, 1032), (0, 0, 1920, 1080))]


def test_wire_shown_then_before_maximize():
    form = make_form()
    window, api, calls = FakeWindow(form), FakeApi(), []
    workarea.wire(window, api, fix=make_fix(list(SCREEN), calls), platform="win32")
    assert form.MaximizedBounds is None
    window.events.shown.fns[0]()  # pywebview raises "shown" off the UI thread: goes through invoke
    assert calls == ["invoke"]
    assert form.MaximizedBounds == ("Rect", 0, 0, 1920, 1032)
    form.MaximizedBounds = None
    api._before_maximize()
    assert form.MaximizedBounds == ("Rect", 0, 0, 1920, 1032)
    assert calls == ["invoke", "invoke"]


def test_wire_does_nothing_off_windows_or_framed():
    for platform, frameless in (("linux", True), ("darwin", True), ("win32", False)):
        window, api = FakeWindow(make_form()), FakeApi(frameless)
        workarea.wire(window, api, fix=make_fix(list(SCREEN)), platform=platform)
        assert window.events.shown.fns == []
        assert api._before_maximize is None


def test_wire_without_native_form_still_opens(caplog):
    window, api = FakeWindow(None), FakeApi()
    workarea.wire(window, api, fix=make_fix(list(SCREEN)), platform="win32")
    window.events.shown.fns[0]()  # no form yet: logged, no crash
    api._before_maximize()  # and maximize still goes ahead
    assert "native form" in caplog.text


def test_bridge_calls_before_maximize_then_maximizes():
    from ap.app.bridge import Api

    order: list[str] = []

    class Win:
        def maximize(self):
            order.append("maximize")

    api = Api(frameless=True, demo=True)
    api._attach(Win())
    api._before_maximize = lambda: order.append("fit")
    result = api.window_action("maximize")
    assert order == ["fit", "maximize"]
    assert result["ok"]
