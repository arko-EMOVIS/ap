"""The bridge is put together from one mixin per screen (ap.app.api_<area>). These checks run
over every mixin, so a screen's new methods are covered without adding anything here."""

from __future__ import annotations

import importlib
import inspect
import json
import pkgutil

import ap.app
from ap.app import bridge
from ap.app.bridge import Api
from ap.app.bridge_base import BRIDGE_MARK, ApiParts

AREAS = sorted(m.name for m in pkgutil.iter_modules(ap.app.__path__)
               if m.name.startswith("api_"))


def _mixins():
    for name in AREAS:
        module = importlib.import_module(f"ap.app.{name}")
        classes = [c for _, c in inspect.getmembers(module, inspect.isclass)
                   if c.__module__ == module.__name__ and issubclass(c, ApiParts)]
        assert len(classes) == 1, f"{name} must define one mixin class"
        yield module, classes[0]


def _public(cls):
    return [(n, f) for n, f in vars(cls).items() if not n.startswith("_") and callable(f)]


def test_every_area_has_a_mixin_and_a_record_list():
    assert {"api_inbox", "api_edit", "api_sapdata", "api_record", "api_payments",
            "api_reminders", "api_metrics", "api_settings"} <= set(AREAS)
    for module, cls in _mixins():
        assert issubclass(Api, cls), f"Api does not include {cls.__name__}"
        assert isinstance(module.RECORD, list)
        for entry in module.RECORD:
            method, args = entry
            assert isinstance(method, str) and isinstance(args, tuple)
            assert method in vars(cls), f"{module.__name__}.RECORD names {method}, not its own"


def test_every_public_method_is_a_bridge_method():
    for _module, cls in [*_mixins(), (bridge, Api)]:
        for name, fn in _public(cls):
            assert getattr(fn, BRIDGE_MARK, False), (
                f"{cls.__name__}.{name} is public but not decorated @_api()")


def test_no_two_mixins_define_the_same_method():
    seen: dict[str, str] = {}
    for module, cls in _mixins():
        for name, _ in _public(cls):
            assert name not in seen, f"{name} is in {seen.get(name)} and {module.__name__}"
            assert name not in vars(Api), f"{name} is in {module.__name__} and Api"
            seen[name] = module.__name__


class _Boom:
    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        raise RuntimeError(f"broken: {name}")


def test_every_public_method_answers_with_a_dict_never_raises():
    """Called with no arguments on a broken store and config, each method returns a JSON-safe
    dict (often an error), and never raises into pywebview."""
    api = Api(store=_Boom(), config=_Boom())
    for cls in [Api, *(c for _, c in _mixins())]:
        for name, _ in _public(cls):
            result = getattr(api, name)()
            assert isinstance(result, dict), name
            json.dumps(result)
