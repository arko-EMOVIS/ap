"""What the bridge is built from: the error shape and the ``_api`` decorator.

A public method of ``ap.app.bridge.Api`` is callable by the page, so it is decorated ``@_api``,
validates its input, returns a JSON-safe dict, and answers a failure with
``error(code, message)``: a plain sentence, never a traceback.
"""

from __future__ import annotations

import functools
import logging
import threading
from typing import Any

from pydantic import ValidationError

from ap.errors import APError

log = logging.getLogger("ap.app.bridge")

FAILED = "AP could not do that. Try again."
BRIDGE_MARK = "_ap_bridge"  # set on every @_api method; the tests check every public one has it


_at_work: dict[int, str] = {}  # the calls Python is working on now: thread, name


def at_work() -> set[str]:
    """The names of the calls that are not finished: closing waits for them."""
    return set(_at_work.copy().values())


class Turns:
    """pywebview gives every call its own thread, so two quick marks could be saved in the wrong
    order. The page numbers them (``[its own name, 0, 1, 2…]``) and each waits for the one before,
    but not for ever: that one may never have arrived."""

    def __init__(self, patience: float = 20) -> None:
        self._patience = patience
        self._next: dict[str, int] = {}
        self._change = threading.Condition()

    def run(self, turn: Any, work: Any) -> Any:
        if not (isinstance(turn, list) and len(turn) == 2 and isinstance(turn[0], str)
                and type(turn[1]) is int):
            return work()
        page, number = turn
        with self._change:
            self._change.wait_for(lambda: self._next.get(page, 0) >= number, self._patience)
        try:
            return work()
        finally:
            with self._change:
                self._next[page] = max(self._next.get(page, 0), number + 1)
                self._change.notify_all()


def error(code: str, message: str) -> dict[str, Any]:
    """The one error shape the page understands."""
    return {"error": {"code": code, "message": message}}


def _invalid(exc: ValidationError) -> dict[str, Any]:
    first = exc.errors()[0] if exc.errors() else {}
    where = ".".join(str(p) for p in first.get("loc", ())) or "input"
    return error("invalid_input", f"That {where} is not valid.")


def _api(fn):
    """A public bridge method. It never raises: an ``APError`` becomes its own sentence, bad
    input says which part was bad, and anything else is logged and answered plainly."""

    @functools.wraps(fn)
    def call(self, *args, **kwargs):
        me = threading.get_ident()
        outer = _at_work.get(me)
        _at_work[me] = fn.__name__
        try:
            return fn(self, *args, **kwargs)
        except APError as exc:
            return error(exc.code, exc.message)
        except ValidationError as exc:
            return _invalid(exc)
        except TypeError as exc:
            # pywebview passes whatever the page passed; too many arguments must not raise
            if "positional argument" in str(exc) or "keyword argument" in str(exc):
                log.warning("bridge call %s: %s", fn.__name__, exc)
                return error("invalid_input", "That is not something AP can do.")
            log.exception("bridge call %s failed", fn.__name__)
            return error("failed", FAILED)
        except Exception:
            log.exception("bridge call %s failed", fn.__name__)
            return error("failed", FAILED)
        finally:
            if outer is None:
                _at_work.pop(me, None)
            else:
                _at_work[me] = outer

    setattr(call, BRIDGE_MARK, True)
    return call
