"""The page's bridge (ap.app.bridge.Api) and the Python-to-page events. No GUI needed."""

from __future__ import annotations

import base64
import json

import pytest

from ap import __version__
from ap.app.bridge import Api
from ap.app.events import emit, emit_script, window_state, wire_window_events
from ap.app.sample import sample_pdf


class FakeEvent:
    def __init__(self):
        self.handlers = []

    def __iadd__(self, fn):
        self.handlers.append(fn)
        return self

    def fire(self):
        for fn in self.handlers:
            fn()


class FakeEvents:
    def __init__(self):
        self.maximized = FakeEvent()
        self.restored = FakeEvent()
        self.minimized = FakeEvent()


class FakeWindow:
    def __init__(self, fail: bool = False):
        self.calls: list[str] = []
        self.scripts: list[str] = []
        self.events = FakeEvents()
        self.fail = fail

    def _do(self, name):
        if self.fail:
            raise RuntimeError("boom")
        self.calls.append(name)

    def minimize(self):
        self._do("minimize")

    def maximize(self):
        self._do("maximize")

    def restore(self):
        self._do("restore")

    def destroy(self):
        self._do("destroy")

    def evaluate_js(self, script):
        self.scripts.append(script)


def _is_error(result, code):
    assert set(result) == {"error"}
    assert result["error"]["code"] == code
    assert isinstance(result["error"]["message"], str) and result["error"]["message"]
    assert "Traceback" not in result["error"]["message"]


def _json_safe(result):
    assert json.loads(json.dumps(result)) == result


# -- app_info ------------------------------------------------------------------------------

def test_app_info_names_the_app_and_versions():
    info = Api().app_info()
    _json_safe(info)
    assert info["name"] == "AP"
    assert info["version"] == __version__
    assert info["frameless"] is True
    assert info["orion"].startswith("S4 Orion")
    assert info["pdfjs"].startswith("pdfjs-dist")


def test_app_info_says_when_the_window_is_framed():
    assert Api(frameless=False).app_info()["frameless"] is False


# -- window_action -------------------------------------------------------------------------

@pytest.mark.parametrize("action,call", [
    ("minimize", "minimize"), ("maximize", "maximize"), ("restore", "restore"),
    ("close", "destroy"),
])
def test_window_actions_reach_the_window(action, call):
    api, win = Api(), FakeWindow()
    api._attach(win)
    result = api.window_action(action)
    _json_safe(result)
    assert result["ok"] is True
    assert win.calls == [call]


def test_maximize_toggles_like_windows_button():
    api, win = Api(), FakeWindow()
    api._attach(win)
    assert api.window_action("maximize")["maximized"] is True
    assert api.window_action("maximize")["maximized"] is False
    assert api.window_action("toggle")["maximized"] is True
    assert win.calls == ["maximize", "restore", "maximize"]


@pytest.mark.parametrize("bad", [None, "", "explode", 3, {"a": 1}, ["close"]])
def test_window_action_rejects_bad_input(bad):
    api = Api()
    api._attach(FakeWindow())
    _is_error(api.window_action(bad), "invalid_input")


def test_window_action_without_a_window():
    _is_error(Api().window_action("minimize"), "no_window")


def test_window_action_failure_is_a_sentence_not_a_traceback():
    api = Api()
    api._attach(FakeWindow(fail=True))
    _is_error(api.window_action("minimize"), "window_failed")


# -- pdf / open_external -------------------------------------------------------------------

def test_pdf_returns_the_sample_as_base64():
    result = Api().pdf("sample")
    _json_safe(result)
    assert result["name"].endswith(".pdf")
    assert base64.b64decode(result["data_base64"]) == sample_pdf()


@pytest.mark.parametrize("doc_id", ["other", "1234", "sample2"])
def test_pdf_unknown_id_is_not_found(doc_id):
    _is_error(Api().pdf(doc_id), "not_found")


@pytest.mark.parametrize("bad", [None, "", "../secret.pdf", "C:\\x.pdf", "a" * 65, 5, ["sample"]])
def test_pdf_rejects_bad_ids(bad):
    _is_error(Api().pdf(bad), "invalid_input")


def test_open_external_is_not_available_in_p1():
    result = Api().open_external("sample")
    _is_error(result, "not_available")
    assert "sample" in result["error"]["message"]


def test_open_external_rejects_bad_ids():
    _is_error(Api().open_external("../../x"), "invalid_input")


def test_private_members_are_not_part_of_the_page_api():
    # The shell's own methods are there; each screen's mixin adds its own (test_app_bridge_parts
    # checks those). Nothing private leaks: pywebview exposes only names without "_".
    api = Api()
    public = {n for n in dir(api) if not n.startswith("_")}
    assert {
        "app_info", "set_demo", "window_action", "pdf", "open_external", "invoices", "invoice",
        "update_notes",
    } <= public
    assert all(callable(getattr(api, n)) for n in public)


# -- events --------------------------------------------------------------------------------

def test_emit_script_json_encodes_name_and_payload():
    script = emit_script("x'); alert(1); ('", {"t": "</script>"})
    assert script == ('window.AP && AP.emit("x\'); alert(1); (\'", {"t": "</script>"});')


def test_emit_ignores_a_window_that_is_gone():
    class Gone:
        def evaluate_js(self, s):
            raise RuntimeError("closed")

    emit(Gone(), "window-state", {})  # no exception


def test_window_events_send_state_and_track_maximized():
    api, win = Api(), FakeWindow()
    api._attach(win)
    wire_window_events(win, api)
    win.events.maximized.fire()
    assert api._maximized is True
    assert json.dumps(window_state(maximized=True)) in win.scripts[-1]
    win.events.restored.fire()
    assert api._maximized is False
    assert '"maximized": false' in win.scripts[-1]
    win.events.minimized.fire()
    assert '"focused": false' in win.scripts[-1]
    assert all(s.startswith('window.AP && AP.emit("window-state"') for s in win.scripts)
