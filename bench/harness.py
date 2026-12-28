"""Provenance for every run record: bench/agent_run.py and analysis/import_harbor.py call save()
or meta(). Every result file carries ``_meta``: git SHA, time, platform, Python, package versions and the env
vars that change behavior (never host names, local paths or anything that looks like a secret). ``analysis/summary.py`` turns those into ``results/env.tsv``.
"""
from __future__ import annotations

import importlib.metadata
import json
import os
import platform
import re
import subprocess
import time

OUT = os.environ.get("BENCH_OUT", "results/raw/local")
# Env vars recorded with every result: anything with these prefixes, plus the names in BENCH_ENV.
ENV_PREFIXES = tuple(p for p in os.environ.get("BENCH_ENV_PREFIXES", "GHB_").split(",") if p)
ENV_NAMES = {"RUN_TAG", "CODEX_CATALOG", *filter(None, os.environ.get("BENCH_ENV", "").split(","))}
# Never recorded: values that are local paths or could hold credentials. The results go public.
SKIP = ("_HOME", "_DIR", "_PATH", "CACHE", "TOKEN", "SECRET", "KEY", "PASSWORD", "CREDENTIAL")
_PATH = re.compile(r"(?<![\w.])(?:~|/)[^\s,;:=\"']+")  # absolute or home paths inside a value


def _redact(value: str) -> str:
    """Replace paths inside an env value (GHB_X=--out=/home/...) with <path>."""
    return _PATH.sub("<path>", value)


PACKAGES = [p for p in os.environ.get("BENCH_PACKAGES", "numpy").split(",") if p]


def _git_sha() -> str:
    if os.environ.get("GIT_SHA"):
        return os.environ["GIT_SHA"]
    try:
        sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                             timeout=5).stdout.strip()  # fmt: skip
        dirty = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"],
                               capture_output=True, text=True, timeout=5).stdout.strip()  # fmt: skip
        return (sha + ("-dirty" if dirty else "")) or "unknown"
    except Exception:
        return "unknown"


def meta(extra: dict | None = None) -> dict:
    """Provenance stored next to every result."""
    versions = {}
    for p in PACKAGES:
        try:
            versions[p] = importlib.metadata.version(p)
        except importlib.metadata.PackageNotFoundError:
            pass
    env = {k: _redact(v) for k, v in sorted(os.environ.items())
           if (k.startswith(ENV_PREFIXES) or k in ENV_NAMES) and not any(s in k for s in SKIP)}
    # The platform, not the host name: host names and paths are private and the results go public.
    m = {"git_sha": _git_sha(), "time": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
         "platform": f"{platform.system()}-{platform.machine()}", "python": platform.python_version(),
         "versions": versions, "env": env}  # fmt: skip
    m.update(extra or {})
    return m


def save(name: str, data: dict, run: dict | None = None) -> str:
    """Write ``OUT/<name>.json`` with the data, the run's settings (``run``) and ``_meta``."""
    os.makedirs(OUT, exist_ok=True)
    path = os.path.join(OUT, name + ".json")
    with open(path, "w") as f:
        json.dump({**data, "_run": run or {}, "_meta": meta()}, f, indent=1)
    print("saved", path)
    return path
