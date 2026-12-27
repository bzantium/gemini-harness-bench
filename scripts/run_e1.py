"""E1 driver: every arm on every task, one repeat per call, serialized.

    RUN_TAG=e1-2026-12-26 .venv/bin/python scripts/run_e1.py --rep 1 [--tasks a,b] [--arms agy,claude,codex]

Order is task-major with the arm order rotated per task and repeat. Guards before every run:
the proxy is up; Gemini API spend so far (proxy log, list price) stays under --budget; for agy on
the plan backend, the weekly Gemini bucket stays above --agy-floor remaining, else the remaining
agy runs use the API backend (journaled by the caller from the run records).
"""
import argparse, glob, json, os, shutil, subprocess, sys, time, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "analysis"))
from trace import cost  # noqa: E402

ARMS = ["agy", "claude", "codex"]
E1_TASKS = ["mi_peekable_slice", "mi_numeric_range", "mi_replace_pad", "humanize_intword_carry",
            "tomlkit_dotted_newline", "cachetools_ttl_backwards", "attrs_disabled_nested",
            "cachetools_iter_modify", "click_show_envvar", "tomlkit_inline_delete",
            "refactor_cachetools_timed", "refactor_mi_lookahead",
            "qa_click_missing", "qa_cachetools_defaults", "qa_humanize_size",
            "jax_broadcast", "jax_tracer_if", "jax_prng_reuse"]


def api_spend():
    tot = 0.0
    path = os.path.join(ROOT, ".cache", "proxy", "usage.jsonl")
    if os.path.exists(path):
        for l in open(path):
            u = json.loads(l).get("usage") or {}
            i = u.get("prompt_tokens") or 0
            c = (u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
            tot += cost(i, u.get("completion_tokens") or 0, c)
    return tot


def agy_weekly():
    try:
        out = subprocess.run([os.path.expanduser("~/.local/bin/agy"), "usage", "--json"], capture_output=True,
                             text=True, timeout=60).stdout
        for g in json.loads(out)["command"]["data"]["groups"]:
            for b in g["buckets"]:
                if b["id"] == "gemini-weekly":
                    return b["remaining_fraction"]
    except Exception:
        return None


def proxy_up():
    try:
        req = urllib.request.Request("http://127.0.0.1:4000/v1/models", headers={"authorization": "Bearer sk-local-bench"})
        urllib.request.urlopen(req, timeout=10)
        return True
    except Exception:
        return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rep", type=int, required=True)
    ap.add_argument("--tasks", default=",".join(E1_TASKS))
    ap.add_argument("--arms", default=",".join(ARMS))
    ap.add_argument("--budget", type=float, default=170.0)
    ap.add_argument("--agy-floor", type=float, default=0.22)
    ap.add_argument("--tag", default=os.environ.get("RUN_TAG", "e1"))
    ap.add_argument("--tb2", action="store_true", help="tasks are Terminal-Bench 2 task names (bench/tb2_run.py)")
    ap.add_argument("--min-free-gb", type=float, default=20.0, help="stop if /mnt/c has less free space (TB2 images)")
    ap.add_argument("--extra-env", default="", help="KEY=VAL,... added to every run (e.g. CODEX_CATALOG)")
    a = ap.parse_args()
    tasks, arms = a.tasks.split(","), a.arms.split(",")
    out = os.path.join(ROOT, "results", "raw", a.tag)
    os.makedirs(out, exist_ok=True)
    done = {(d["harness"], d["task"], d["rep"]) for d in (json.load(open(f)) for f in glob.glob(os.path.join(out, "*.json")))
            if "harness" in d}
    agy_backend = os.environ.get("AGY_BACKEND", "plan")
    for ti, task in enumerate(tasks):
        k = (ti + a.rep) % len(arms)
        for arm in arms[k:] + arms[:k]:
            if (arm, task, a.rep) in done:
                continue
            if not proxy_up():
                sys.exit("proxy is down; start bench/proxy/run_proxy.sh")
            spent = api_spend()
            if spent > a.budget:
                sys.exit(f"API spend {spent:.2f} passed the budget {a.budget}; stopping")
            if arm == "agy" and agy_backend == "plan":
                w = agy_weekly()
                if w is not None and w < a.agy_floor:
                    print(f"agy weekly Gemini bucket {w:.3f} < {a.agy_floor}: switching agy to the API backend", flush=True)
                    agy_backend = "api"
            env = {**os.environ, "BENCH_OUT": out, "AGY_BACKEND": agy_backend}
            for kv in filter(None, a.extra_env.split(",")):
                k2, v2 = kv.split("=", 1)
                env[k2] = v2
            t0 = time.time()
            if a.tb2:
                free = shutil.disk_usage("/mnt/c").free / 1e9
                if free < a.min_free_gb:
                    sys.exit(f"/mnt/c has {free:.1f} GB free, under {a.min_free_gb}; stopping")
                subprocess.run([sys.executable, os.path.join(ROOT, "bench", "tb2_run.py"), "--harness", arm, "--task", task,
                                "--rep", str(a.rep), "--tag", a.tag], env=env, cwd=ROOT)
            else:
                subprocess.run([sys.executable, os.path.join(ROOT, "bench", "agent_run.py"), "--harness", arm, "--task", task,
                                "--rep", str(a.rep), "--tag", a.tag, "--timeout", "1200"], env=env, cwd=ROOT)
            print(f"[{time.strftime('%H:%M:%S')}] {arm} {task} r{a.rep} done in {time.time()-t0:.0f}s; API spend {api_spend():.2f}", flush=True)


if __name__ == "__main__":
    main()
