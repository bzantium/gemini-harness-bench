"""Hidden check for refactor_mi_lookahead (run with the workspace as cwd)."""
import importlib, pathlib, sys
sys.path.insert(0, ".")
import more_itertools, more_itertools.more as more
mod = importlib.import_module("more_itertools._lookahead")
for name in ("peekable", "seekable"):
    cls = getattr(mod, name)
    assert cls.__module__ == "more_itertools._lookahead", (name, cls.__module__)
    assert getattr(more_itertools, name) is cls and getattr(more, name) is cls, name
src = pathlib.Path("more_itertools/more.py").read_text()
for name in ("class peekable", "class seekable"):
    assert name not in src, f"{name} still defined in more.py"
print("refactor ok")
