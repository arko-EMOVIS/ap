"""AP's updates: only a newer, whole and tried version replaces the exe; the key stays private."""

from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import threading
import urllib.error
import urllib.request
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from ap import updates
from ap.errors import APError
from ap.updates import API, LATEST, Refused, Updater, read_release

KEY = "github_pat_" + "a1B2" * 10
BODY = b"the new exe " * 1000


class Keys:
    def __init__(self, key=""):
        self.key = key

    def read(self):
        return self.key

    def save(self, key):
        self.key = key

    def remove(self):
        self.key = ""


def release(number=200, body=BODY, **asset):
    return {"name": f"AP Beta {number}", "assets": [{
        "name": "AP-Beta.exe", "state": "uploaded", "size": len(body), "url": f"{API}/assets/7",
        "digest": "sha256:" + hashlib.sha256(body).hexdigest(), **asset,
    }]}  # fmt: skip


class GitHub:
    """Answers like GitHub; ``private``: only with the key."""

    def __init__(self, data=None, body=BODY, private=False):
        self.data, self.body, self.private = data or release(), body, private
        self.error, self.asked = None, []

    def __call__(self, url, key, accept):
        self.asked.append(url)
        if self.error:
            raise self.error
        if self.private and key != KEY:
            raise urllib.error.HTTPError(url, 401 if key else 404, "no", {}, None)
        return io.BytesIO(json.dumps(self.data).encode() if url == LATEST else self.body)


@pytest.fixture
def place(tmp_path):
    exe = tmp_path / "My Apps & More" / "AP-Beta (2).exe"
    exe.parent.mkdir()
    exe.write_bytes(b"the old exe")
    return exe


def make(place, github, *, keys=None, test=lambda exe, report: True, build="beta 191"):
    told, opened = [], []
    up = Updater(
        place.parents[1] / "cache" / "updates", build, exe=place, keys=keys or Keys(),
        tell=told.append, fetch=github, test=test, start=opened.append,
        now=lambda: datetime(2026, 12, 28, 9, tzinfo=UTC), sleep=lambda s: None,
    )  # fmt: skip
    up.told, up.opened = told, opened
    return up


def test_a_newer_version_is_ready_and_replaces_the_exe_when_ap_closes(place):
    tried = []
    up = make(place, GitHub(), test=lambda exe, report: tried.append(exe.read_bytes()) or True)
    got = up.check()
    assert (got["state"], got["version"]) == ("ready", 200) and tried == [BODY]
    assert place.read_bytes() == b"the old exe"  # nothing changes while AP is open
    assert [t["state"] for t in up.told if t["state"] != "downloading"] == [
        "checking", "testing", "ready"]  # fmt: skip
    assert up.finish() and up.opened == []
    assert place.read_bytes() == BODY
    # the next start puts the old one away, and says nothing is newer
    again = make(place, GitHub(), build="beta 200")
    again._clean()
    assert [f.name for f in place.parent.iterdir()] == [place.name]
    assert [f.name for f in again.folder.glob("*.exe")] == ["AP-Beta-previous.exe"]
    assert again.check()["state"] == "current"


def test_restart_opens_it_again(place):
    up = make(place, GitHub())
    with pytest.raises(APError):
        up.ask_restart()
    up.check()
    up.ask_restart()
    assert up.finish() and up.opened == [place]


@pytest.mark.parametrize("number", [190, 191])
def test_the_same_or_an_older_version_is_never_taken(place, number):
    github = GitHub(release(number))
    assert make(place, github).check()["state"] == "current" and github.asked == [LATEST]


@pytest.mark.parametrize("body", [BODY[:-1], BODY + b"x", b"y" * len(BODY), b""])
def test_a_download_that_is_not_the_published_file_is_thrown_away(place, body):
    up = make(place, GitHub(body=body), test=lambda *a: pytest.fail("never tried"))
    assert up.check()["state"] == "problem"
    assert not up.finish() and place.read_bytes() == b"the old exe"
    assert list(up.folder.iterdir()) == []


@pytest.mark.parametrize("asset", [
    {"digest": None}, {"digest": "md5:1"}, {"size": 0}, {"size": 10**12}, {"size": "12"},
    {"state": "starter"}, {"name": "Other.exe"}, {"url": "https://example.com/AP-Beta.exe"},
    {"url": f"{API}/assets/7/../../x"},
])  # fmt: skip
def test_an_odd_release_is_refused(asset):
    with pytest.raises(Refused):
        read_release(json.dumps(release(**asset)).encode())


@pytest.mark.parametrize("raw", [b"", b"[]", b"{}", b"null", b'{"name": "AP Beta x"}'])
def test_an_answer_that_is_not_a_release_is_refused(raw):
    with pytest.raises(Refused):
        read_release(raw)


def test_a_version_that_does_not_work_here_is_not_used(place):
    github = GitHub()
    up = make(place, github, test=lambda *a: False)
    assert "did not pass its check" in up.check()["message"]
    assert not up.finish() and place.read_bytes() == b"the old exe"
    up._test = lambda *a: tried.append(1) or False
    tried = []
    for _ in range(5):
        up.check()
    assert github.asked.count(f"{API}/assets/7") == 1  # not downloaded every four hours
    assert len(tried) == 2 and "does not work" in up.status()["message"]
    github.data = release(201)
    up._test = lambda *a: True
    assert up.check()["version"] == 201


def test_a_ready_file_that_changed_since_is_not_used(place):
    up = make(place, GitHub())
    up.check()
    up._path(200).write_bytes(b"z" * len(BODY))
    up.ask_restart()
    assert not up.finish() and place.read_bytes() == b"the old exe" and up.opened == [place]
    assert [f.name for f in place.parent.iterdir()] == [place.name]
    again = make(place, GitHub())
    again._note = again._last_time()
    got = again.check()
    assert got["state"] == "ready" and "could not replace" in got["message"]


def test_the_old_exe_comes_back_when_the_swap_fails(place, monkeypatch):
    up, real = make(place, GitHub()), os.rename
    up.check()

    def rename(a, b):
        if str(a).endswith(".new"):
            raise PermissionError("busy")
        real(a, b)

    monkeypatch.setattr(updates.os, "rename", rename)
    assert not up.finish()
    assert place.read_bytes() == b"the old exe"
    assert [f.name for f in place.parent.iterdir()] == [place.name]


def test_a_file_that_is_held_for_a_moment_is_tried_again(place, monkeypatch):
    up, real, held = make(place, GitHub()), os.rename, []
    up.check()

    def rename(a, b):
        held.append(a)
        if len(held) in (1, 2, 4, 5, 8):
            raise PermissionError("antivirus")
        real(a, b)

    monkeypatch.setattr(updates.os, "rename", rename)
    assert up.finish() and place.read_bytes() == BODY


def test_when_neither_gets_its_name_both_stay_and_it_is_said(place, monkeypatch):
    up, real, said, order = make(place, GitHub()), os.rename, [], []
    up.check()

    def rename(a, b):
        if str(b) == str(place):
            raise PermissionError("held")
        real(a, b)

    monkeypatch.setattr(updates.os, "rename", rename)
    assert not up.finish(lambda: order.append(1), said.append)
    assert {f.name for f in place.parent.iterdir()} == {place.name + ".old", place.name + ".new"}
    assert "rename" in said[0] and order == [1]


def test_another_ap_can_start_only_after_the_exchange(place):
    up, seen = make(place, GitHub()), []
    up.check()
    up.ask_restart()
    up.finish(lambda: seen.append((place.read_bytes(), list(up.opened))))
    assert seen == [(BODY, [])] and up.opened == [place]


def test_a_version_that_cannot_open_gives_its_place_back(place):
    up = make(place, GitHub())
    assert not updates.go_back(up.folder, place, "beta 191")  # nothing was replaced
    up.check()
    up.finish()
    assert updates.go_back(up.folder, place, "beta 200")
    assert place.read_bytes() == b"the old exe"
    again = make(place, GitHub())
    assert "does not work" in again.check()["message"]
    again._clean()
    assert [f.name for f in place.parent.iterdir()] == [place.name]
    assert make(place, GitHub(release(201))).check()["state"] == "ready"


def test_a_version_that_has_worked_keeps_its_place(place):
    up = make(place, GitHub())
    up.check()
    up.finish()
    make(place, GitHub(), build="beta 200").it_opened()
    assert not updates.go_back(up.folder, place, "beta 200") and place.read_bytes() == BODY


def test_the_old_one_is_never_away_while_ap_waits(place, monkeypatch):
    up, real = make(place, GitHub()), os.rename
    up.check()

    def rename(a, b):
        if str(a).endswith(".new"):
            raise PermissionError("antivirus")
        real(a, b)

    monkeypatch.setattr(updates.os, "rename", rename)
    there = []
    up._sleep = lambda s: there.append(place.is_file())
    assert not up.finish() and there and all(there)


@pytest.mark.parametrize("now", [b"a newer one put there by hand", None])
def test_an_exe_that_was_changed_meanwhile_is_left_alone(place, now):
    up, said = make(place, GitHub()), []
    up.check()
    place.unlink()
    if now:
        place.write_bytes(now)
    assert not up.finish(warn=said.append) and said == []
    assert not place.exists() if now is None else place.read_bytes() == now


def test_the_button_does_not_make_closing_wait(place):
    go, up = threading.Event(), None
    up = make(place, GitHub(), test=lambda *a: go.wait(10))
    assert up.check_now()["supported"]
    (mine,) = [t for t in threading.enumerate() if t.name == "update-now"]
    assert mine.daemon
    go.set()
    mine.join(10)
    assert up.status()["state"] == "ready"


def test_a_problem_later_keeps_what_is_ready(place):
    github = GitHub()
    up = make(place, github)
    up.check()
    github.error = urllib.error.URLError("no network")
    assert up.check()["state"] == "ready"
    assert up.finish()


@pytest.mark.parametrize(("error", "words"), [
    (urllib.error.URLError("x"), "could not reach GitHub"),
    (TimeoutError(), "could not reach GitHub"),
    (urllib.error.HTTPError(LATEST, 403, "", {}, None), "refused"),
])  # fmt: skip
def test_no_connection_is_said_plainly(place, error, words):
    github = GitHub()
    github.error = error
    assert words in make(place, github).check()["message"]


def test_a_private_repository_needs_the_key(place, caplog):
    caplog.set_level(logging.DEBUG)
    keys, github = Keys(), GitHub(private=True)
    up = make(place, github, keys=keys)
    assert "private" in up.check()["message"]
    wrong = "github_pat_" + "x" * 40
    with pytest.raises(APError, match="did not accept"):
        up.save_key(wrong)
    assert keys.key == ""
    with pytest.raises(APError, match="not a GitHub key"):
        up.save_key("hunter2")
    assert up.save_key(f" {KEY}\n")["key"] is True
    for t in threading.enumerate():
        if t.name == "update-now":
            t.join(10)
    assert up.status()["state"] == "ready"
    said = json.dumps(up.told) + caplog.text
    assert KEY not in said and wrong not in said
    assert not any(KEY.encode() in f.read_bytes() for f in up.folder.iterdir())
    up.remove_key()
    assert keys.key == ""


def test_the_key_does_not_follow_the_download_to_another_server(monkeypatch):
    seen = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            seen[self.path] = self.headers.get("Authorization")
            if self.path == "/assets/7":
                self.send_response(302)
                self.send_header("Location", f"http://localhost:{self.server.server_port}/blob")
                self.end_headers()
            else:
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"ok")

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    monkeypatch.setattr(updates, "API", base)
    monkeypatch.setenv("no_proxy", "127.0.0.1,localhost")
    try:
        with updates.fetch(f"{base}/assets/7", KEY, "x") as answer:
            assert answer.read() == b"ok"
    finally:
        server.shutdown()
        server.server_close()
    assert seen == {"/assets/7": f"Bearer {KEY}", "/blob": None}
    with pytest.raises(Refused):
        updates.fetch("https://example.com/x", KEY, "x")


def test_from_the_source_there_is_nothing_to_update(tmp_path):
    up = Updater(tmp_path, "development")
    assert up.status()["supported"] is False
    for call in (up.check, up.ask_restart, up.remove_key, lambda: up.save_key(KEY)):
        with pytest.raises(APError):
            call()
    up.watch()
    assert not up.finish() and list(tmp_path.iterdir()) == []


def test_a_folder_that_cannot_be_written_is_said_before_the_download(place, monkeypatch):
    github = GitHub()
    up = make(place, github)
    up.exe = place.parent / "gone" / "AP-Beta.exe"
    assert "another folder" in up.check()["message"] and github.asked == [LATEST]
