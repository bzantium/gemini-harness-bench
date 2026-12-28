"""CPU checks: the committed tables and figures rebuild from committed inputs only, plus the helpers
that keep paths and keys out of what gets committed."""
import gzip
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_run_all_from_clean_clone(tmp_path):
    """scripts/run_all.sh in a fresh clone (no .cache, no proxy logs, no Harbor jobs) must leave
    every committed table and figure byte-for-byte as it was."""
    clone = tmp_path / "clone"
    subprocess.run(["git", "clone", "-q", str(ROOT), str(clone)], check=True)
    env = {**os.environ, "PY": sys.executable, "MPLBACKEND": "Agg"}
    r = subprocess.run(["bash", "scripts/run_all.sh"], cwd=clone, env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-2000:]
    status = subprocess.run(["git", "status", "--porcelain"], cwd=clone, capture_output=True, text=True).stdout
    assert status == "", f"run_all.sh changed committed files:\n{status}"


def test_refresh_docs_replaces_only_auto_blocks(tmp_path):
    sys.path.insert(0, str(ROOT / "analysis"))
    import summary

    doc = tmp_path / "results.md"
    doc.write_text("x\n<!-- AUTO:t -->\nold\n<!-- /AUTO:t -->\ny\n<!-- AUTO:empty -->\n<!-- /AUTO:empty -->\n")
    summary.DOC = str(doc)
    header, rows = ["harness", "runs"], [["agy", 18], ["codex", 18]]
    assert summary.refresh_docs({"t": (header, rows), "empty": (["a"], [])}) == ["t", "empty"]
    text = doc.read_text()
    assert "old" not in text and "| harness | runs |" in text and text.startswith("x\n")
    assert "y\n<!-- AUTO:empty -->\n(no rows)\n<!-- /AUTO:empty -->" in text
    assert summary.refresh_docs({"t": (header, rows)}) == ["t"]  # idempotent
    assert doc.read_text() == text


def test_env_values_lose_paths(monkeypatch):
    sys.path.insert(0, str(ROOT / "bench"))
    import harness

    monkeypatch.setenv("GHB_FLAGS", "--out=/home/someone/dumps --fast=true")
    monkeypatch.setenv("CODEX_CATALOG", "~/x/catalog.json")
    monkeypatch.setenv("GHB_RUNS_DIR", "/home/someone/runs")  # *_DIR is never recorded
    env = harness.meta()["env"]
    assert env["GHB_FLAGS"] == "--out=<path> --fast=true"
    assert env["CODEX_CATALOG"] == "<path>"
    assert "GHB_RUNS_DIR" not in env


def test_table_cells_stay_on_one_row():
    sys.path.insert(0, str(ROOT / "analysis"))
    import summary

    out = summary.md_table(["source", "error", "ms"], [["a", "line1\nline2 | x", 1234.5]])
    assert out.splitlines()[-1] == "| a | line1 line2 \\| x | 1,234.5 |"


def test_redact_home_split_across_stream_deltas(tmp_path):
    """agy streams its answer in small deltas; a home path split across them must still go."""
    sys.path.insert(0, str(ROOT / "analysis"))
    import redact

    home = redact.HOME
    text = f"see [x](file://{home}/.cache/run/ws/a.py) done"
    cut = [text[:14], text[14:14 + len(home) // 2], text[14 + len(home) // 2:30], text[30:]]
    lines = [json.dumps({"event": "step_update", "step_update": {"conversation_id": "c", "step_index": 3,
                                                                "text_delta": c}}) for c in cut]
    lines.append(json.dumps({"other": f"{home}/x"}))
    p = tmp_path / "s.jsonl.gz"
    with gzip.open(p, "wt") as f:
        f.write("\n".join(lines))
    assert redact.contains_home(str(p))
    redact.redact_file(str(p))
    assert not redact.contains_home(str(p))
    with gzip.open(p, "rt") as f:
        new = f.read().split("\n")
    assert len(new) == len(lines)  # line numbers stay put
    joined = "".join(json.loads(l)["step_update"]["text_delta"] for l in new[:4])
    assert joined == "see [x](file://~/.cache/run/ws/a.py) done"
    assert redact.redact_text(f"rootdir: {home[:-2]}") == "rootdir: ~"
    assert redact.redact_text("/home/runner/work") == "/home/runner/work"
    # Claude Code's folder names spell the same path with dashes
    assert redact.redact_text("projects" + home.replace("/", "-") + "--cache-x") == "projects-~--cache-x"
    assert redact.redact_text("-home-runner-x") == "-home-runner-x"


def test_committed_files_have_no_home_path():
    sys.path.insert(0, str(ROOT / "analysis"))
    import redact

    files = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True).stdout.split()
    hits = [f for f in files if not f.endswith((".png", ".jpg")) and redact.contains_home(str(ROOT / f))]
    assert hits == []
