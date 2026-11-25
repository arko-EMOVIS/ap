"""What every bridge module shares (AP_Design.md §7): the error shape, the ``_api`` decorator,
the input models used by more than one screen, and ``ApiParts``, the attributes a screen's
mixin may use.

A screen's bridge lives in its own ``ap.app.api_<area>`` module as a mixin class; ``ap.app.bridge``
puts them together into ``Api``. A mixin method:

- is public (no leading ``_``) only if the page may call it, and is decorated ``@_api()``;
- validates its input with pydantic (``_invalid`` turns a ``ValidationError`` into the error);
- uses ``self._store``, ``self._config``, ``self._today()``, ``self._lock`` (``ApiParts``);
  these are the demo world's while demo mode is on, so the method never checks for demo;
- returns a JSON-safe dict, or ``error(code, message)`` with a plain sentence.
"""

from __future__ import annotations

import functools
import logging
import threading
from collections.abc import Callable
from datetime import date
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, Field, ValidationError

from ap.app import services

if TYPE_CHECKING:
    from ap.app.workspace import Workspace
    from ap.config import Config
    from ap.io.store import Store

log = logging.getLogger("ap.app.bridge")

FAILED = "AP could not do that. Try again; if it keeps happening, tell Arko."
BRIDGE_MARK = "_ap_bridge"  # set on every @_api() method; the tests check every public one has it


def error(code: str, message: str) -> dict[str, Any]:
    """The one error shape the page understands."""
    return {"error": {"code": code, "message": message}}


def _invalid(exc: ValidationError) -> dict[str, Any]:
    first = exc.errors()[0] if exc.errors() else {}
    where = ".".join(str(p) for p in first.get("loc", ())) or "input"
    return error("invalid_input", f"That {where} is not valid.")


def _api(*, locked: bool = True):
    """A public bridge method: serialised on the Api's lock (pywebview calls from many threads
    and the store shares one connection) and never raises; anything unexpected is logged and
    becomes a plain sentence. The specific errors a method returns come first."""

    def wrap(fn):
        @functools.wraps(fn)
        def call(self, *args, **kwargs):
            try:
                if locked:
                    with self._lock:
                        return fn(self, *args, **kwargs)
                return fn(self, *args, **kwargs)
            except Exception:
                log.exception("bridge call %s failed", fn.__name__)
                return error("failed", FAILED)

        setattr(call, BRIDGE_MARK, True)
        return call

    return wrap


# -- input models shared by more than one screen -------------------------------------------

class _DocIn(BaseModel):
    doc_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.-]+$")


class _InvoiceIn(BaseModel):
    invoice_id: int = Field(ge=1, strict=True)


class _NotesIn(_InvoiceIn):
    notes: str | None = Field(default=None, max_length=services.NOTES_MAX)


class ApiParts:
    """The attributes ``Api`` gives every mixin (declared here for the type checker only)."""

    _lock: threading.RLock
    _today: Callable[[], date]
    _window: Any  # pywebview's window once it exists (dialogs); None in tests and the browser
    _real_config: Config | None  # the person's own config, whatever mode is on

    def _enter_folder(self, ws: Workspace) -> None:  # pragma: no cover - Api defines it
        raise NotImplementedError

    @property
    def _config(self) -> Config | None:  # pragma: no cover - Api defines it
        raise NotImplementedError

    @property
    def _store(self) -> Store | None:  # pragma: no cover - Api defines it
        raise NotImplementedError
