"""Where the three harness CLIs are. Override with GHB_AGY, GHB_CLAUDE, GHB_CODEX (full paths);
otherwise the first `agy` / `claude` / `codex` on PATH, then ~/.local/bin. The runs in results/raw
used agy 1.6.4, Claude Code 2.1.358 and Codex CLI 0.180.0 from ~/.local/bin."""
import os, shutil

VERSIONS = {"agy": "1.6.4", "claude": "2.1.358", "codex": "0.180.0"}


def cli(name):
    p = os.environ.get(f"GHB_{name.upper()}") or shutil.which(name) or os.path.expanduser(f"~/.local/bin/{name}")
    if not os.path.exists(p):
        raise SystemExit(f"{name} CLI not found: install {name} {VERSIONS[name]} or set GHB_{name.upper()}")
    return os.path.realpath(p) if name == "codex" else p


def cli_dirs():
    """Directories of the CLIs that exist, for the agent's PATH."""
    out = []
    for n in VERSIONS:
        try:
            d = os.path.dirname(cli(n))
        except SystemExit:
            continue
        if d not in out:
            out.append(d)
    return out
