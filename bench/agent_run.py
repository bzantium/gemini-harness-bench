"""Run one coding-agent harness on one task in a fresh workspace, headless, and save the result.

    python bench/agent_run.py --harness agy|claude|codex --task probe_median [--rep 1] [--effort high]

Each run gets a fresh root under $GHB_RUNS (default ~/.cache/ghb-runs), outside any git repo and
outside ~/project, so no ancestor CLAUDE.md / AGENTS.md / GEMINI.md reaches the agent. The task's
repo is copied in and committed, so `git diff` shows what the agent changed.

Model: gemini-4-neon for all three. agy uses its plan model (gemini-4-neon-<effort>); Claude Code
and Codex reach the Gemini API through the local LiteLLM proxy (bench/proxy), which logs usage per
call tagged with the run id. Claude Code runs with a fresh CLAUDE_CONFIG_DIR and Codex with a fresh
CODEX_HOME inside the run root, so nothing touches ~/.claude or ~/.codex.
"""
import argparse, fcntl, json, os, shutil, subprocess, sys, time, uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import harness  # noqa: E402
from clis import cli, cli_dirs  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOME = os.path.expanduser("~")
RUNS = os.environ.get("GHB_RUNS", os.path.join(HOME, ".cache", "ghb-runs"))
PROXY = os.environ.get("PROXY_URL", "http://127.0.0.1:4000")
PROXY_KEY = os.environ.get("PROXY_LOCAL_KEY", "sk-local-bench")
USAGE_LOG = os.path.join(ROOT, ".cache", "proxy", "usage.jsonl")
OUTGOING_LOG = os.path.join(ROOT, ".cache", "proxy", "outgoing.jsonl")  # request shape sent to Gemini


def _read(path):
    if not os.path.exists(path):
        return []
    with open(path) as f:
        return [json.loads(l) for l in f if l.strip()]
MODEL = "gemini-4-neon"
# Optional Codex model catalog with a gemini-4-neon entry (bench/codex_catalog.json); unset = Codex fallback metadata.
CODEX_CATALOG = os.environ.get("CODEX_CATALOG")


def git(ws, *args):
    return subprocess.run(["git", "-c", "user.name=dev", "-c", "user.email=dev@example.com", *args],
                          cwd=ws, check=True, capture_output=True, text=True).stdout


TASK_VENV = None  # set per run from task.json "venv": its bin/ goes first on PATH for agent and check


def base_env():
    venv = [os.path.join(ROOT, ".cache", "task-venvs", TASK_VENV, "bin")] if TASK_VENV else []
    # The recorded runs had ~/.local/bin and ~/miniconda3/bin here; GHB_EXTRA_PATH adds such dirs back.
    extra = [d for d in os.environ.get("GHB_EXTRA_PATH", "").split(":") if d]
    path = ":".join(venv + cli_dirs() + extra + ["/usr/local/bin", "/usr/bin", "/bin"])
    return {"HOME": HOME, "PATH": path, "LANG": "C.UTF-8", "TERM": "dumb", "USER": os.environ.get("USER", "dev"),
            "NO_COLOR": "1", "JAX_PLATFORMS": "cpu"}


def setup(task, run_dir):
    os.makedirs(os.path.join(run_dir, "zdotdir"))
    ws = os.path.join(run_dir, "ws")
    shutil.copytree(os.path.join(ROOT, "bench", "tasks", task["id"], "repo"), ws,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache"))
    git(ws, "init", "-q")
    git(ws, "add", "-A")
    git(ws, "commit", "-qm", "init")
    return ws


# agy backend: "plan" (signed-in plan quota, model gemini-4-neon-<effort>) or "api" (Gemini API key
# via session-only settings; AGY_BASE_URL optionally points it at the logging proxy).
AGY_BACKEND = os.environ.get("AGY_BACKEND", "api")  # the E1 arm; "plan" only for check C1


def cmd_agy(task, ws, run_dir, run_id, effort, timeout):
    env = base_env()
    cmd = [cli("agy"), "-p", task["prompt"], "--output-format", "stream-json",
           "--dangerously-skip-permissions", "--print-timeout", f"{timeout}s"]
    # No --mode auto: API-key accounts refuse it ("continuing in the default mode"), so neither
    # backend gets it and plan and API runs use the same mode.
    if AGY_BACKEND == "plan":
        cmd += ["--model", f"{MODEL}-{effort}"]
    else:
        cmd += ["--settings", json.dumps({"modelProvider": "gemini"}), "--model", os.environ.get("AGY_API_MODEL", f"{MODEL}-{effort}")]
        if os.environ.get("AGY_FRESH_HOME", "1") == "1":
            # API mode needs no sign-in, so agy gets an empty HOME: no brain/, implicit/ or
            # conversations from earlier runs can reach this one.
            home = os.path.join(run_dir, "agy-home")
            os.makedirs(home)
            env["HOME"] = home
        if os.environ.get("AGY_VIA_PROXY", "1") == "1":
            # The proxy's Gemini passthrough holds the real key; agy only gets the local proxy key.
            env["GEMINI_API_KEY"] = PROXY_KEY
            env["GOOGLE_GEMINI_BASE_URL"] = f"{PROXY}/gemini"
        else:
            env["GEMINI_API_KEY"] = os.environ["GEMINI_API_KEY"]  # from the caller's env only; never written
    return cmd, env


def cmd_claude(task, ws, run_dir, run_id, effort, timeout):
    cfg = os.path.join(run_dir, "claude-config")
    os.makedirs(cfg)
    env = {**base_env(), "CLAUDE_CONFIG_DIR": cfg, "ANTHROPIC_BASE_URL": PROXY,
           "ANTHROPIC_AUTH_TOKEN": PROXY_KEY, "ANTHROPIC_MODEL": MODEL,
           "ANTHROPIC_DEFAULT_SONNET_MODEL": MODEL, "ANTHROPIC_DEFAULT_OPUS_MODEL": MODEL,
           "ANTHROPIC_DEFAULT_HAIKU_MODEL": f"{MODEL}-small", "ANTHROPIC_SMALL_FAST_MODEL": f"{MODEL}-small",
           "ANTHROPIC_CUSTOM_HEADERS": f"x-run-id: {run_id}",
           "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "DISABLE_TELEMETRY": "1",
           "DISABLE_AUTOUPDATER": "1", "CLAUDE_CODE_EFFORT_LEVEL": effort}
    cmd = [cli("claude"), "-p", task["prompt"], "--output-format", "stream-json", "--verbose",
           "--permission-mode", "bypassPermissions", "--model", MODEL]
    return cmd, env


def cmd_codex(task, ws, run_dir, run_id, effort, timeout):
    home = os.path.join(run_dir, "codex-home")
    os.makedirs(home)
    with open(os.path.join(home, "config.toml"), "w") as f:
        if CODEX_CATALOG:
            f.write(f'model_catalog_json = "{CODEX_CATALOG}"\n')
        f.write(f'''model = "{MODEL}"
model_provider = "litellm"
model_reasoning_effort = "{effort}"

[model_providers.litellm]
name = "LiteLLM proxy to Gemini API"
base_url = "{PROXY}/v1"
env_key = "PROXY_LOCAL_KEY"
wire_api = "responses"
http_headers = {{ "x-run-id" = "{run_id}" }}
''')
    env = {**base_env(), "CODEX_HOME": home, "PROXY_LOCAL_KEY": PROXY_KEY}
    cmd = [cli("codex"), "exec", "--json", "--skip-git-repo-check", "--disable", "shell_snapshot",
           "--dangerously-bypass-approvals-and-sandbox", "-C", ws, task["prompt"]]
    return cmd, env


CMDS = {"agy": cmd_agy, "claude": cmd_claude, "codex": cmd_codex}


def proxy_calls(run_id, t0=None, t1=None):
    """Calls tagged with this run id; agy can't send a header, so its untagged calls are matched by
    time window (runs are serialized by the lock in run())."""
    if not os.path.exists(USAGE_LOG):
        return []
    with open(USAGE_LOG) as f:
        recs = [json.loads(l) for l in f if l.strip()]
    recs += [dict(r, kind="outgoing") for r in _read(OUTGOING_LOG)]
    tagged = [r for r in recs if r.get("run_id") == run_id]
    if tagged or t0 is None:
        return tagged
    return [r for r in recs if r.get("run_id") is None and t0 <= r["t"] <= t1 + 5]


def harness_usage(name, stream_path):
    """The usage each CLI reports about itself (agy: result event; Claude Code: result event, whose
    cost uses Claude prices and is not used; Codex: summed turn.completed usage)."""
    out = {}
    try:
        lines = [json.loads(l) for l in open(stream_path, errors="replace") if l.strip().startswith("{")]
    except OSError:
        return out
    for e in lines:
        su = e.get("step_update") or {}
        if name == "agy" and su.get("step_type") == "agent_response" and su.get("usage") and "first_step_usage" not in out:
            out["first_step_usage"] = su["usage"]  # carry-over check: grows if earlier conversations leak in
        if name == "agy" and e.get("event") == "result":
            out = {**out, **(e["result"].get("usage") or {}), "num_turns": e["result"].get("num_turns"), "status": e["result"].get("status")}
        elif name == "claude" and e.get("type") == "result":
            out = {**(e.get("usage") or {}), "num_turns": e.get("num_turns"), "self_reported_cost_usd": e.get("total_cost_usd")}
        elif name == "codex" and e.get("type") == "turn.completed":
            for k, v in (e.get("usage") or {}).items():
                if isinstance(v, (int, float)):
                    out[k] = out.get(k, 0) + v
    return out


def final_text(name, stream_path):
    """The agent's final reply, from each CLI's stream."""
    text = ""
    try:
        lines = [json.loads(l) for l in open(stream_path, errors="replace") if l.strip().startswith("{")]
    except OSError:
        return text
    for e in lines:
        if name == "agy" and e.get("event") == "result":
            text = e["result"].get("response") or ""
        elif name == "claude" and e.get("type") == "result":
            text = e.get("result") or ""
        elif name == "codex" and e.get("type") == "item.completed" and (e.get("item") or {}).get("type") == "agent_message":
            text = e["item"].get("text") or ""
    return text


def check(task, ws, answer=""):
    task_dir = os.path.join(ROOT, "bench", "tasks", task["id"])
    if task.get("answer_patterns"):  # Q&A: every pattern must match the reply, and no tracked file changed
        import re
        missing = [pat for pat in task["answer_patterns"] if not re.search(pat, answer, re.I | re.S)]
        changed = git(ws, "status", "--porcelain", "--untracked-files=no").strip()
        return {"passed": not missing and not changed, "check_rc": 0 if not missing else 1, "tampered": [],
                "missing_patterns": missing, "changed_files": changed[:500], "check_tail": ""}
    env = {**base_env(), **task.get("env", {})}
    p = subprocess.run(task["check"].replace("{TASK}", task_dir), shell=True, cwd=ws, capture_output=True,
                       text=True, timeout=900, env=env)
    tampered = []
    for rel in task.get("protected", []):
        if git(ws, "status", "--porcelain", "--", rel).strip():
            tampered.append(rel)
    return {"passed": p.returncode == 0 and not tampered, "check_rc": p.returncode, "tampered": tampered,
            "check_tail": (p.stdout + p.stderr)[-800:]}


def run(harness_name, task_id, rep, effort, timeout, tag):
    with open(os.path.join(ROOT, "bench", "tasks", task_id, "task.json")) as f:
        task = json.load(f)
    global TASK_VENV
    TASK_VENV = task.get("venv")
    run_id = f"{tag}-{harness_name}-{task_id}-r{rep}-{uuid.uuid4().hex[:6]}"
    run_dir = os.path.join(RUNS, run_id)
    os.makedirs(run_dir)
    lock = open(os.path.join(RUNS, ".lock"), "a")
    fcntl.flock(lock, fcntl.LOCK_EX)  # one run at a time: time-window matching and wall times need it
    ws = setup(task, run_dir)
    cmd, env = CMDS[harness_name](task, ws, run_dir, run_id, effort, timeout)
    env.update(task.get("env", {}))
    # No harness shell may source the owner's zsh startup files (Codex's shell snapshot did, and
    # saw GEMINI_API_KEY): point zsh at an empty folder and use bash for login shells.
    env.update({"ZDOTDIR": os.path.join(run_dir, "zdotdir"), "SHELL": "/bin/bash"})
    t0 = time.time()
    with open(os.path.join(run_dir, "stream.jsonl"), "w") as out, open(os.path.join(run_dir, "stderr.txt"), "w") as err:
        try:
            rc = subprocess.run(cmd, cwd=ws, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=err, timeout=timeout + 60).returncode
        except subprocess.TimeoutExpired:
            rc = "timeout"
    wall = time.time() - t0
    time.sleep(3)  # let the proxy callback flush
    answer = final_text(harness_name, os.path.join(run_dir, "stream.jsonl"))
    res = check(task, ws, answer)
    diff = git(ws, "diff", "--stat")
    data = {"harness": harness_name, "task": task_id, "rep": rep, "effort": effort, "rc": rc, "timeout_s": timeout,
            "cmd": [c if c != task["prompt"] else "<prompt>" for c in cmd],
            "wall_s": round(wall, 1), **res, "diff_stat": diff, "run_dir": run_id,
            "proxy_calls": proxy_calls(run_id, t0, t0 + wall),
            "backend": AGY_BACKEND if harness_name == "agy" else "proxy",
            "final_text": answer[:4000],
            "harness_usage": harness_usage(harness_name, os.path.join(run_dir, "stream.jsonl"))}
    data = json.loads(json.dumps(data).replace(HOME, "~"))  # no local paths in results
    harness.OUT = os.environ.get("BENCH_OUT", os.path.join(ROOT, "results", "raw", "dev"))
    path = harness.save(run_id, data, run={"harness": harness_name, "task": task_id, "rep": rep, "effort": effort})
    print(f"{run_id}: rc={rc} passed={res['passed']} wall={wall:.1f}s calls={len(data['proxy_calls'])} -> {run_dir}")
    return path


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--harness", required=True, choices=sorted(CMDS))
    ap.add_argument("--task", required=True)
    ap.add_argument("--rep", type=int, default=1)
    ap.add_argument("--effort", default="high")
    ap.add_argument("--timeout", type=int, default=1200)
    ap.add_argument("--tag", default="probe")
    a = ap.parse_args()
    run(a.harness, a.task, a.rep, a.effort, a.timeout, a.tag)
