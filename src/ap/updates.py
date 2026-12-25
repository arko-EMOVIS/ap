"""AP updates itself: the portable exe only, from the "beta" release of its own GitHub repo.

A newer build is downloaded into AP's cache in the background, compared with the size and SHA-256
that GitHub gives for it, and started once with ``--self-test``. Only then is it "ready". It takes
the place of the exe after AP has closed and finished saving: the running exe is renamed (Windows
allows that), the new one gets its name, and if that fails the old name comes back.

The key (a read-only GitHub token, needed while the repo is private) is kept by Windows Credential
Manager. It is sent to api.github.com only, and never to the page, a log or a file of AP's.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol

from ap.errors import APError

log = logging.getLogger(__name__)

REPO = "arko-EMOVIS/ap"
API = f"https://api.github.com/repos/{REPO}/releases"
LATEST = f"{API}/tags/beta"
ASSET = "AP-Beta.exe"
FIRST_LOOK, EVERY = 15.0, 4 * 3600.0  # seconds
LARGEST = 500_000_000
KEY = re.compile(r"(?:github_pat_|ghp_)[A-Za-z0-9_]{20,250}")
STUCK = "AP Beta {} could not replace the AP file. Restart AP to try again."
WAITS = (0.1, 0.3, 0.6, 1, 2, 3)  # seconds
TRIES = 3  # a busy PC or Excel can fail one check
FAILED = "failed.txt"  # in the cache: the version that did not open
# beside the exe, only while it is replaced and until the next start
OPENED = "opened.txt"  # in the cache: the version that did
OLD, NEW, BAD = ".old", ".new", ".bad"


class Refused(Exception):
    """Why there is no update now, as a sentence for the person."""


# -- the key --------------------------------------------------------------------------------------
class KeyStore(Protocol):
    def read(self) -> str: ...
    def save(self, key: str) -> None: ...
    def remove(self) -> None: ...


class WindowsKeys:  # pragma: no cover - needs Windows
    """Windows Credential Manager, for this person on this PC."""

    NAME = "AP updates (GitHub)"

    def read(self) -> str:
        import pywintypes
        import win32cred

        try:
            found = win32cred.CredRead(self.NAME, win32cred.CRED_TYPE_GENERIC)
        except pywintypes.error:
            return ""
        blob = found["CredentialBlob"]
        return blob.decode("utf-16-le") if isinstance(blob, bytes) else str(blob)

    def save(self, key: str) -> None:
        import win32cred

        win32cred.CredWrite({
            "Type": win32cred.CRED_TYPE_GENERIC, "TargetName": self.NAME, "UserName": "AP",
            "CredentialBlob": key, "Persist": win32cred.CRED_PERSIST_LOCAL_MACHINE,
        })  # fmt: skip

    def remove(self) -> None:
        import pywintypes
        import win32cred

        try:
            win32cred.CredDelete(self.NAME, win32cred.CRED_TYPE_GENERIC)
        except pywintypes.error:
            if self.read():
                raise


class NoKeys:
    def read(self) -> str:
        return ""

    def save(self, key: str) -> None:
        raise APError("not_available", "A key can only be saved in the installed Windows app.")

    def remove(self) -> None:
        return


# -- GitHub ---------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Release:
    number: int
    url: str
    size: int
    sha256: str


Fetch = Callable[[str, str, str], Any]  # url, key, accept: an open answer with .read(n)


def fetch(url: str, key: str, accept: str) -> Any:
    """Open an address. The key goes along to api.github.com and not to where GitHub sends the
    download on to: ``unredirected`` headers are left out of a redirect."""
    if not url.startswith(API):
        raise Refused("GitHub gave an unexpected address, so nothing was downloaded.")
    request = urllib.request.Request(url, headers={
        "Accept": accept, "User-Agent": "AP", "X-GitHub-Api-Version": "2022-11-28",
    })  # fmt: skip
    if key:
        request.add_unredirected_header("Authorization", f"Bearer {key}")
    return urllib.request.urlopen(request, timeout=60)


def _refusal(exc: Exception, key: str) -> str:
    code = getattr(exc, "code", None)
    if code == 401:
        return "GitHub did not accept the key. It may have expired. Save a new one."
    if code in (403, 429):
        return "GitHub refused the request. AP will try again later."
    if code == 404:
        # also for a few seconds while a new release is being published
        return (
            "GitHub shows no release to this key. Check that the key can read the AP repository."
            if key
            else "The AP repository is private. Save a key to receive updates."
        )
    if isinstance(getattr(exc, "reason", exc), ssl.SSLError):
        return "The connection to GitHub was not secure, so nothing was downloaded."
    return "AP could not reach GitHub. It will try again later."


def read_release(raw: bytes) -> Release:
    """The newest build, from GitHub's answer. Anything missing or odd is refused."""
    try:
        data = json.loads(raw)
        number = int(re.fullmatch(r"AP Beta (\d{1,9})", data["name"])[1])
        (asset,) = [a for a in data["assets"] if a["name"] == ASSET and a["state"] == "uploaded"]
        sha = re.fullmatch(r"sha256:([0-9a-f]{64})", asset["digest"])[1]
        size, url = asset["size"], asset["url"]
        if type(size) is not int or not 0 < size <= LARGEST:
            raise ValueError("size")
        if not re.fullmatch(re.escape(API) + r"/assets/\d+", url):
            raise ValueError("address")
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise Refused("The release on GitHub is not complete. AP will try again later.") from exc
    return Release(number, url, size, sha)


def build_number(build: str) -> int | None:
    m = re.fullmatch(r"beta (\d{1,9})", build or "")
    return int(m[1]) if m else None


def portable_exe() -> Path | None:
    """The one-file exe that is running, or None: from the source or the installer, AP does not
    update itself."""
    inside = getattr(sys, "_MEIPASS", None)
    if not getattr(sys, "frozen", False) or not inside or sys.platform != "win32":
        return None
    exe = Path(sys.executable).resolve()
    if Path(inside).resolve().is_relative_to(exe.parent / "_internal"):
        return None
    return exe


def _sha(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _own_env() -> dict[str, str]:
    """For another AP: PyInstaller must not take it for a part of this one."""
    return {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}


@contextmanager
def _own_libraries() -> Iterator[None]:
    """PyInstaller points Windows at this AP's own DLLs; a program started here must not get that,
    and this AP needs it again right after."""
    mine = getattr(sys, "_MEIPASS", None)
    if sys.platform != "win32" or not mine:
        yield
        return
    import ctypes  # pragma: no cover - needs Windows

    ctypes.windll.kernel32.SetDllDirectoryW(None)  # pragma: no cover
    try:  # pragma: no cover
        yield
    finally:  # pragma: no cover
        ctypes.windll.kernel32.SetDllDirectoryW(str(mine))


def self_test(exe: Path, report: Path) -> bool:
    """Does the new exe work on this PC? It opens no window and touches nothing of the person's."""
    hidden = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        with _own_libraries():
            running = subprocess.Popen(
                [str(exe), "--self-test", "--self-test-report", str(report)],
                env=_own_env(), creationflags=hidden,
            )  # fmt: skip
        try:
            code = running.wait(300)
        except subprocess.TimeoutExpired:
            running.kill()
            running.wait(10)
            raise
    except (OSError, subprocess.TimeoutExpired):
        log.warning("The new version could not be tried", exc_info=True)
        return False
    if code:
        log.warning("The new version's self-test ended with %s", code)
    return code == 0


def start(exe: Path) -> None:
    with _own_libraries():
        subprocess.Popen([str(exe), *sys.argv[1:]], env=_own_env(), close_fds=True)


def _rename(a: Path, b: Path, sleep: Callable[[float], None]) -> None:
    """Antivirus and OneDrive hold a file for a moment: try for some seconds."""
    for wait in WAITS:
        try:
            os.rename(a, b)
            return
        except FileNotFoundError:
            raise
        except OSError:
            sleep(wait)
    os.rename(a, b)


def go_back(folder: Path, exe: Path | None, build: str) -> bool:
    """A version that could not open its window, on its first start: the one before it gets its
    name again, and this one is not installed again. True when that is done."""
    mine = build_number(build)
    old = exe.with_name(exe.name + OLD) if exe else None
    if mine is None or old is None or not old.is_file():
        return False
    try:
        if int((folder / OPENED).read_text()) == mine:
            return False  # it has worked: this is another problem
    except (OSError, ValueError):
        pass
    bad = exe.with_name(exe.name + BAD)
    try:
        bad.unlink(missing_ok=True)
        _rename(exe, bad, time.sleep)
        try:
            _rename(old, exe, time.sleep)
        except OSError:
            _rename(bad, exe, time.sleep)
            raise
    except OSError:
        log.exception("The version before this one could not be put back")
        return False
    try:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / FAILED).write_text(str(mine))
    except OSError:
        log.warning("AP Beta %s did not open, and that could not be saved", mine, exc_info=True)
    return True


def _seen(exe: Path | None) -> tuple[int, int] | None:
    try:
        found = exe.stat() if exe else None
    except OSError:
        return None
    return (found.st_size, found.st_mtime_ns) if found else None


# -- the updater ----------------------------------------------------------------------------------
@dataclass
class Status:
    supported: bool = False
    key: bool = False  # one is saved
    state: str = "idle"  # idle, checking, downloading, testing, ready, current, problem
    version: int | None = None  # the newer one
    part: float = 0.0  # of the download
    message: str = ""
    checked_at: str = ""


class Updater:
    def __init__(
        self,
        folder: Path,
        build: str,
        *,
        exe: Path | None = None,
        keys: KeyStore | None = None,
        tell: Callable[[dict[str, Any]], None] = lambda status: None,
        fetch: Fetch = fetch,
        test: Callable[[Path, Path], bool] = self_test,
        start: Callable[[Path], None] = start,
        now: Callable[[], datetime] = lambda: datetime.now().astimezone(),
        sleep: Callable[[float], None] = time.sleep,
        opened: Callable[[], bool] = lambda: True,
    ) -> None:
        self.folder, self.mine, self.exe = folder, build_number(build), exe
        self._keys = keys or (WindowsKeys() if exe else NoKeys())
        self._tell, self._fetch, self._test, self._start = tell, fetch, test, start
        self._now, self._sleep, self.opened = now, sleep, opened
        self._lock = threading.Lock()  # one check at a time
        self._stop = threading.Event()
        self._ready: Release | None = None
        self._restart = False
        self._note = ""  # why the last one was not put in place
        self._again = False  # look once more: a key was saved during a look
        self._fails: dict[int, int] = {}  # by version, how often it did not pass its check
        try:
            self._fails[int((folder / FAILED).read_text())] = TRIES
        except (OSError, ValueError):
            pass
        self._was = _seen(exe)
        self._status = Status(supported=bool(exe) and self.mine is not None)

    # -- what the page sees --------
    def status(self) -> dict[str, Any]:
        if self._status.supported:
            try:
                self._status.key = bool(self._keys.read())
            except Exception:
                log.warning("The update key could not be read", exc_info=True)
        return asdict(self._status)

    def _say(self, **new: Any) -> None:
        for k, v in new.items():
            setattr(self._status, k, v)
        self._tell(self.status())

    def _need(self) -> None:
        if not self._status.supported:
            raise APError("not_available", "This version of AP does not update itself.")

    # -- looking --------
    def watch(self) -> None:
        """Look shortly after AP opened, and then every few hours."""
        if not self._status.supported:
            return

        def loop() -> None:
            self._note = self._last_time()
            wait, clean = FIRST_LOOK, False
            while not self._stop.wait(wait):
                if not clean and self.opened():  # the version before stays until this one works
                    clean = True
                    self._clean()
                self.check()
                wait = EVERY

        threading.Thread(target=loop, name="updates", daemon=True).start()

    def check_now(self) -> dict[str, Any]:
        """Look now, on a thread that closing AP does not wait for."""
        self._need()
        threading.Thread(target=self.check, name="update-now", daemon=True).start()
        return self.status()

    def check(self) -> dict[str, Any]:
        """Look for a newer build and make it ready. Never raises for the network."""
        self._need()
        if not self._lock.acquire(blocking=False):
            self._again = True
            return self.status()
        try:
            self._look()
        except Refused as exc:
            self._problem(str(exc))
        except Exception:
            log.exception("The update failed")
            self._problem("The update could not be prepared. AP will try again later.")
        finally:
            self._lock.release()
        if self._again and not self._stop.is_set():
            self._again = False
            return self.check()
        return self.status()

    def _problem(self, text: str) -> None:
        if self._ready:  # what is ready stays ready
            self._say(state="ready", version=self._ready.number, message="")
        else:
            self._say(state="problem", message=text, checked_at=self._now().isoformat())

    def _latest(self, key: str) -> Release:
        try:
            with self._fetch(LATEST, key, "application/vnd.github+json") as answer:
                raw = answer.read(5_000_000)
        except (OSError, ValueError) as exc:  # URLError and HTTPError are OSErrors
            log.info("GitHub: %s", type(exc).__name__)
            raise Refused(_refusal(exc, key)) from exc
        return read_release(raw)

    def _look(self) -> None:
        if not self._ready:
            self._say(state="checking", message="")
        key = self._keys.read()
        new = self._latest(key)
        at = self._now().isoformat()
        if new.number <= self.mine:
            if not self._ready:
                self._say(state="current", version=None, message="", checked_at=at)
            return
        if self._ready and new.number <= self._ready.number:
            self._say(state="ready", version=self._ready.number, checked_at=at)
            return
        if self._fails.get(new.number, 0) >= TRIES:
            raise Refused(
                f"AP Beta {new.number} does not work on this computer. This version stays in use."
            )
        self._room()
        path = self._path(new.number)
        if not (path.is_file() and path.stat().st_size == new.size and _sha(path) == new.sha256):
            self._download(new, key, path)
        if self._stop.is_set():
            return
        if not self._ready:
            self._say(state="testing", version=new.number)
        if not self._test(path, self.folder / "self-test.txt"):
            self._fails[new.number] = self._fails.get(new.number, 0) + 1
            raise Refused(
                f"AP Beta {new.number} did not pass its check on this computer. "
                "This version stays in use, and AP will check again later."
            )
        self._ready = new
        self._say(state="ready", version=new.number, message=self._note, checked_at=at)

    def _path(self, number: int) -> Path:
        return self.folder / f"AP-Beta-{number}.exe"

    def _room(self) -> None:
        """Can the exe be replaced where it is? Better known before 100 MB are downloaded."""
        self.folder.mkdir(parents=True, exist_ok=True)
        probe = self.exe.with_name(self.exe.name + NEW)
        try:
            probe.write_bytes(b"")
            probe.unlink()
        except OSError as exc:
            raise Refused(
                "AP cannot replace itself in its folder. Move the AP file to another folder, "
                "such as Documents, and open it there."
            ) from exc

    def _download(self, new: Release, key: str, path: Path) -> None:
        part, digest, had, shown = path.with_suffix(".part"), hashlib.sha256(), 0, -1
        try:
            with self._fetch(new.url, key, "application/octet-stream") as answer:
                with part.open("wb") as out:
                    while block := answer.read(1 << 20):
                        if self._stop.is_set():
                            return
                        had += len(block)
                        if had > new.size:
                            break
                        digest.update(block)
                        out.write(block)
                        now = had * 20 // new.size
                        if now != shown and not self._ready:
                            shown = now
                            self._say(state="downloading", version=new.number, part=now / 20)
            if had != new.size or digest.hexdigest() != new.sha256:
                raise Refused("The download was not complete. AP will try again later.")
            os.replace(part, path)
        except urllib.error.URLError as exc:
            raise Refused(_refusal(exc, key)) from exc
        except OSError as exc:
            log.warning("The download stopped", exc_info=True)
            raise Refused(
                "The download stopped. AP will try again later. Check that the disk is not full."
            ) from exc
        finally:
            if self._stop.is_set() or part.exists():
                part.unlink(missing_ok=True)

    # -- the key --------
    def save_key(self, key: str) -> dict[str, Any]:
        """Keep the key if GitHub accepts it for the AP repository."""
        self._need()
        key = key.strip()
        if not KEY.fullmatch(key):
            raise APError(
                "invalid_input", "That is not a GitHub key. It starts with github_pat_."
            )
        try:
            self._latest(key)
        except Refused as exc:
            raise APError("refused", str(exc)) from None
        self._keys.save(key)
        self._say()
        return self.check_now()

    def remove_key(self) -> dict[str, Any]:
        self._need()
        self._keys.remove()
        self._say()
        return self.status()

    # -- replacing, after the window closed --------
    def ask_restart(self) -> None:
        self._need()
        if not self._ready:
            raise APError("not_ready", "The update is not ready yet.")
        self._restart = True

    def it_opened(self) -> None:
        """The page works, so this version does not give its place back any more."""
        if not self._status.supported:
            return
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            (self.folder / OPENED).write_text(str(self.mine))
        except OSError:
            log.warning("Could not save that this version works", exc_info=True)

    def close(self) -> None:
        self._stop.set()

    def finish(
        self,
        release: Callable[[], None] = lambda: None,
        warn: Callable[[str], None] = lambda text: None,
    ) -> bool:
        """The last thing AP does: put a ready update in place, then let another AP start
        (``release``), and open it if the person asked for a restart. An AP that starts during
        the exchange would read half of each. True when it is in place. Never raises."""
        done = False
        try:
            if self._ready and self.exe:
                done = self._replace(self._ready)
        except Exception:
            log.exception("The update was not put in place")
        release()  # before any message: they may open AP while it is on screen
        if self._ready and self.exe and not done:
            old = self.exe.with_name(self.exe.name + OLD)
            if not self.exe.is_file() and old.is_file():
                warn(
                    f"Windows did not let AP finish its update. In {self.exe.parent}, rename "
                    f"{old.name} to {self.exe.name}, then open it."
                )
                return done
            try:
                (self.folder / "stuck.txt").write_text(str(self._ready.number))
            except OSError:
                log.warning("Could not save that the update is still to do", exc_info=True)
        if self._restart and self.exe:
            try:
                self._start(self.exe)
            except Exception:
                log.exception("AP could not be opened again")
        return done

    def _replace(self, new: Release) -> bool:
        exe, path = self.exe, self._path(new.number)
        fresh, old = exe.with_name(exe.name + NEW), exe.with_name(exe.name + OLD)
        if self._was is None or _seen(exe) != self._was:
            log.warning("The AP file was changed or moved while AP was open, so it stays as it is")
            return False
        try:
            shutil.copyfile(path, fresh)
            if fresh.stat().st_size != new.size or _sha(fresh) != new.sha256:
                log.warning("The update changed after it was downloaded, so it was not used")
                return False
            old.unlink(missing_ok=True)
            for wait in WAITS:
                _rename(exe, old, self._sleep)
                try:
                    os.rename(fresh, exe)
                    return True
                except OSError:  # held for a moment: the old one is back before AP waits
                    log.info("The new version did not get its name yet", exc_info=True)
                try:
                    _rename(old, exe, self._sleep)
                except OSError:  # any working AP is better than none
                    _rename(fresh, exe, self._sleep)
                    return True
                self._sleep(wait)
            return False
        except OSError:
            log.warning("The update was not put in place", exc_info=True)
            return False
        finally:
            if exe.is_file():
                try:
                    fresh.unlink(missing_ok=True)
                except OSError:
                    log.info("%s is cleaned up at the next start", fresh.name)

    def _last_time(self) -> str:
        """What to say when the update was ready and this is still the old version."""
        stuck = self.folder / "stuck.txt"
        try:
            number = int(stuck.read_text())
            stuck.unlink()
        except (OSError, ValueError):
            return ""
        return STUCK.format(number) if number > self.mine else ""

    def _clean(self) -> None:
        """This version started, so the one before it and old downloads can go. One version back
        is kept in the cache."""
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            old = self.exe.with_name(self.exe.name + OLD)
            if old.is_file():
                before = self.folder / "AP-Beta-previous.exe"
                before.unlink(missing_ok=True)
                shutil.move(old, before)
            for end in (NEW, BAD):
                self.exe.with_name(self.exe.name + end).unlink(missing_ok=True)
            for f in self.folder.glob("AP-Beta-*"):
                m = re.fullmatch(r"AP-Beta-(\d+)\.(exe|part)", f.name)
                if m and (m[2] == "part" or int(m[1]) <= self.mine):
                    f.unlink(missing_ok=True)
        except OSError:  # still in use by the AP that is ending: next time
            log.info("Old versions are cleaned up at the next start")
