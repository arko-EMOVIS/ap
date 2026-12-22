import logging
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from ap import __main__ as entry
from ap.app import crashlog, events, selftest
from ap.app.instance import ERROR_ALREADY_EXISTS, SingleInstance


def test_the_command_line(monkeypatch):
    opened = []
    from ap.app import window

    monkeypatch.setattr(window, "open_window", lambda **kw: opened.append(kw) or 0)
    assert entry.main([]) == 0
    assert entry.main(["--demo", "--framed", "--debug"]) == 0
    assert opened == [{"framed": False, "debug": False, "demo": False},
                      {"framed": True, "debug": True, "demo": True}]
    assert "--self-test" not in entry.parser().format_help()


def test_events_cannot_break_out_of_the_script():
    script = events.emit_script("progress", {"label": '");alert(1)//\u2028'})
    assert script.startswith('window.AP && AP.emit("progress", ') and "\u2028" not in script
    assert '\\");alert(1)' in script

    def gone(_):
        raise RuntimeError("closed")

    events.emit(SimpleNamespace(evaluate_js=gone), "snapshot")  # ignored
    with pytest.raises(TypeError):
        events.emit(SimpleNamespace(evaluate_js=print), "snapshot", object())


class _Event(list):
    def __iadd__(self, handler):
        self.append(handler)
        return self


def test_window_events_reach_the_page():
    sent, remembered = [], []
    win = SimpleNamespace(evaluate_js=sent.append, events=SimpleNamespace(
        maximized=_Event(), restored=_Event(), minimized=_Event()))
    events.wire_window_events(win, SimpleNamespace(_set_maximized=remembered.append))
    win.events.maximized[0]()
    win.events.minimized[0]()
    win.events.restored[0]()
    assert remembered == [True, False]
    assert '"maximized": true, "focused": false' in sent[1]
    assert sent[2] == events.emit_script("window", events.window_state(maximized=False))


class _Windows:
    """kernel32 and user32 as far as one-instance needs them; one object plays both."""

    def __init__(self):
        self.names, self.signals, self.calls = set(), threading.Semaphore(0), []
        self.error = 0
        self.waits = 0

    def CreateMutexW(self, _a, _b, name):
        self.error = ERROR_ALREADY_EXISTS if name in self.names else 0
        self.names.add(name)
        return 1

    def last_error(self):
        return self.error

    def CreateEventW(self, *_):
        return 2

    def AllowSetForegroundWindow(self, who):
        self.calls.append(("allow", who))

    def SetEvent(self, _):
        self.signals.release()

    def WaitForSingleObject(self, *_):
        self.waits += 1
        if self.waits > 1:
            return 1  # stop the listening thread after one request
        self.signals.acquire(timeout=5)
        return 0

    def IsIconic(self, hwnd):
        return True

    def ShowWindow(self, hwnd, how):
        self.calls.append(("show", hwnd, how))

    def SetForegroundWindow(self, hwnd):
        self.calls.append(("front", hwnd))


def test_a_second_start_brings_the_first_forward():
    windows = _Windows()
    first = SingleInstance("AP", dlls=(windows, windows))
    second = SingleInstance("AP", dlls=(windows, windows))
    assert first.first() and not second.first()
    shown = threading.Event()
    form = SimpleNamespace(Handle=SimpleNamespace(ToInt64=lambda: 77))

    def show():
        first.bring_forward(SimpleNamespace(native=form))
        shown.set()

    first.listen(show)
    second.ask_to_show()
    assert shown.wait(5)
    assert windows.calls == [("allow", -1), ("show", 77, 9), ("front", 77)]


@pytest.mark.parametrize("demo", [True, False])
def test_the_demo_and_the_real_ap_are_one_program(monkeypatch, demo):
    """The demo can switch to the real data, so the two must never run side by side."""
    from ap.app import instance, window

    asked = []

    class One:
        def __init__(self, name):
            asked.append(name)

        def first(self):
            return False

        def ask_to_show(self):
            pass

    monkeypatch.setattr(instance, "SingleInstance", One)
    assert window._open(framed=False, debug=False, demo=demo) == 0 and asked == ["AP"]


def test_the_build_has_what_pywin32_imports_by_itself():
    text = (Path(__file__).parents[2] / "packaging" / "spec_common.py").read_text(encoding="utf-8")
    assert '"win32timezone"' in text


def test_the_self_test_reads_a_date_from_com():
    said = selftest.check_excel_door()
    assert "a date from COM reads as" in said if sys.platform == "win32" else "not checked" in said


def test_the_self_test_tries_late_bound_com():
    said = selftest.check_outlook_door()
    assert "COM works" in said if sys.platform == "win32" else "not checked" in said


@pytest.mark.skipif(sys.platform == "win32", reason="the stand-in for other systems")
def test_elsewhere_every_start_is_the_first():
    assert SingleInstance("AP").first()


def test_the_log_holds_crashes_and_survives_no_console(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    monkeypatch.setattr(threading, "excepthook", threading.excepthook)
    monkeypatch.setattr(sys, "stdout", None)
    path = crashlog.setup(tmp_path)
    print("no console, no crash")
    worker = threading.Thread(target=lambda: 1 / 0)
    worker.start()
    worker.join()
    logging.getLogger("ap").warning("noted")
    text = path.read_text(encoding="utf-8")
    assert "ZeroDivisionError" in text and "noted" in text
    crashlog.setup(tmp_path)  # twice does not log twice
    logging.getLogger("ap").warning("once")
    assert path.read_text(encoding="utf-8").count("once") == 1


def test_page_check(tmp_path):
    (tmp_path / "vendor" / "pdfjs").mkdir(parents=True)
    for name in selftest.NEEDED:
        (tmp_path / name).write_text("")
    (tmp_path / "index.html").write_text(
        '<link rel="stylesheet" href="app/ap.css?v=1"><!-- <script src="gone.js"> -->'
        '<a href="#top">x</a><script src="https://example.invalid/x.js"></script>')
    with pytest.raises(RuntimeError, match="app/ap.css"):
        selftest.check_page(tmp_path)
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "ap.css").write_text("")
    selftest.check_page(tmp_path)


class _Api:
    def __init__(self, snapshot):
        self.asked = 0
        self._snapshot = snapshot

    def refresh(self):
        return {"started": True}

    def snapshot(self):
        self.asked += 1
        return {"refreshing": self.asked < 2, "snapshot": self._snapshot}


@pytest.mark.parametrize(("snapshot", "code"), [
    ({"invoices": [1], "changes": [1]}, 0),
    ({"invoices": [], "changes": []}, 1),
    (None, 1),
])
def test_self_test_reports_and_leaves_the_environment(tmp_path, monkeypatch, snapshot, code):
    monkeypatch.setenv("LOCALAPPDATA", "mine")
    monkeypatch.setattr(selftest, "import_everything", lambda: ["ap"])
    monkeypatch.setattr(selftest, "check_page", lambda root: None)
    report = tmp_path / "report.txt"
    assert selftest.run(report=report, make_api=lambda: _Api(snapshot)) == code
    assert report.read_text(encoding="utf-8").rstrip().endswith("OK") is (code == 0)
    import os

    assert os.environ["LOCALAPPDATA"] == "mine"
