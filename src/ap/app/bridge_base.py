"""What the bridge is built from: the error shape and the ``_api`` decorator.

A public method of ``ap.app.bridge.Api`` is callable by the page, so it is decorated ``@_api``,
validates its input, returns a JSON-safe dict, and answers a failure with
``error(code, message)``: a plain sentence, never a traceback.
"""

from __future__ import annotations

import functools
import logging
from typing import Any

from pydantic import ValidationError

from ap.errors import APError

log = logging.getLogger("ap.app.bridge")

FAILED = "AP could not do that. Try again."
BRIDGE_MARK = "_ap_bridge"  # set on every @_api method; the tests check every public one has it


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

    setattr(call, BRIDGE_MARK, True)
    return call
