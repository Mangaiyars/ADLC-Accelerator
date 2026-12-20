"""pytest plugin: records the payloads the generated tests pass to run(), to offer them as examples."""
import functools
import importlib
import json
import os
import sys

_seen = []
_test = {"name": ""}


def _record(module, original):
    @functools.wraps(original)
    def run(*args, **kwargs):
        payload = args[0] if args else kwargs.get("payload")
        try:
            text = json.dumps(payload)  # copy now: run() may change it
        except (TypeError, ValueError):
            text = None
        result = original(*args, **kwargs)
        if text is not None and len(text) <= 20000:
            accepted = not (isinstance(result, dict) and result.get("error"))
            _seen.append({"module": module, "test": _test["name"], "payload": json.loads(text), "accepted": accepted})
        return result
    return run


def pytest_configure(config):
    sys.path.insert(0, os.path.abspath("src"))
    for name in json.loads(os.environ["ADLC_CAPTURE_MODULES"]):
        try:
            module = importlib.import_module(name)
            module.run = _record(name, module.run)
        except Exception:
            pass  # broken module: it simply has no examples


def pytest_runtest_setup(item):
    _test["name"] = item.name


def pytest_sessionfinish(session):
    with open(os.environ["ADLC_CAPTURE_OUT"], "w", encoding="utf-8") as f:
        json.dump(_seen, f)
