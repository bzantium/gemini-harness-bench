"""Hidden check for refactor_cachetools_timed (run with the workspace as cwd)."""
import importlib, pathlib, sys
sys.path.insert(0, "src")
import cachetools
timed = importlib.import_module("cachetools._timed")
for name in ("TTLCache", "TLRUCache"):
    cls = getattr(timed, name)
    assert cls.__module__ == "cachetools._timed", (name, cls.__module__)
    assert getattr(cachetools, name) is cls, name
init = pathlib.Path("src/cachetools/__init__.py").read_text()
for name in ("class TTLCache", "class TLRUCache", "class _TimedCache"):
    assert name not in init, f"{name} still defined in __init__.py"
print("refactor ok")
