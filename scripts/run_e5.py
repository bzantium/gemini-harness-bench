"""E5 driver: Terminal-Bench 4.1.0 tasks through Harbor, one Harbor job per trial, serialized.

    .venv/bin/python scripts/run_e5.py --rep 1 [--tasks a,b] [--arms agy,claude,codex]

Order: one repeat at a time over all tasks, arm order rotated per task and repeat (as E1). Before
every trial: the proxy and the docker0 relay answer, Gemini API spend so far (proxy log at list
price) is under --budget, the agy weekly Gemini bucket is above --agy-floor (else stop: E5 has no
API fallback for agy), and the filesystem at --disk-path (default: the repo's; point it at Docker's
data root, `docker info -f '{{.DockerRootDir}}'`, if that is elsewhere) has more than --min-free-gb
free. Finished trials (a job dir with a result) are skipped, so the script can be rerun after a stop.

Needs the Terminal-Bench 4.1.0 tasks in .cache/src/tb4 (or --tb4):
    git clone --filter=blob:limit=2m --sparse --branch v4.1.0 \\
        https://github.com/harbor-framework/terminal-bench .cache/src/tb4
    git -C .cache/src/tb4 sparse-checkout set tasks
"""
import argparse, glob, json, os, shutil, subprocess, sys, time, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
sys.path.insert(0, os.path.join(ROOT, "analysis"))
from run_e1 import agy_weekly, api_spend  # noqa: E402

ARMS = ["agy", "claude", "codex"]
TASKS = ["html-js-filter", "cargo-flight-dispatch", "wal-recovery-ordering", "session-window-debug",
         "interleaved-vigenere", "mvcc-lsm-compaction"]
JOBS = os.path.join(ROOT, ".cache", "harbor-jobs")
TB4 = os.path.join(ROOT, ".cache", "src", "tb4", "tasks")
DISK = ROOT  # --disk-path


def up(url):
    try:
        urllib.request.urlopen(urllib.request.Request(url, headers={"authorization": "Bearer sk-local-bench"}), timeout=10)
        return True
    except Exception:
        return False


def run_spend(prefix, since=0.0):
    """USD spent by proxied calls whose run id starts with prefix, logged after `since` (this trial only)."""
    from trace import cost
    tot = 0.0
    path = os.path.join(ROOT, ".cache", "proxy", "usage.jsonl")
    if os.path.exists(path):
        for l in open(path):
            d = json.loads(l)
            if (d.get("run_id") or "").startswith(prefix) and d.get("t", 0) >= since:
                u = d.get("usage") or {}
                tot += cost(u.get("prompt_tokens") or 0, u.get("completion_tokens") or 0,
                            (u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0)
    return tot


def done(job):
    """A trial counts once the verifier scored it. A trial with no score (cancelled, or the image
    build failed before the agent started) is rerun."""
    for p in glob.glob(os.path.join(JOBS, job, "*", "result.json")):
        if ((json.load(open(p)).get("verifier_result") or {}).get("rewards")) is not None:
            return True
    return False


def cleanup(task, env):
    """Remove this task's Harbor containers and images (task-named or hb__*, both made by Harbor for
    our trials) and prune the build cache. Never touches other images."""
    d = lambda *c: subprocess.run(["docker", *c], env=env, capture_output=True, text=True).stdout.split()
    ctrs = [n for n in d("ps", "-a", "--format", "{{.Names}}") if n.startswith(f"{task}__")]
    if ctrs:
        d("rm", "-f", *ctrs)
    imgs = [i for i in d("images", "--format", "{{.Repository}}:{{.Tag}}")
            if i.startswith(f"{task}__") or i.startswith("hb__")]
    if imgs:
        d("rmi", "-f", *imgs)
    d("builder", "prune", "-f")
    print(f"  cleanup {task}: {len(ctrs)} containers, {len(imgs)} images removed, build cache pruned; "
          f"free {shutil.disk_usage(DISK).free/1e9:.1f} GB", flush=True)


def main():
    global DISK, TB4
    ap = argparse.ArgumentParser()
    ap.add_argument("--rep", type=int, required=True)
    ap.add_argument("--tasks", default=",".join(TASKS))
    ap.add_argument("--arms", default=",".join(ARMS))
    ap.add_argument("--budget", type=float, default=165.0)
    ap.add_argument("--agy-floor", type=float, default=0.22)
    ap.add_argument("--min-free-gb", type=float, default=20.0)
    ap.add_argument("--disk-path", default=ROOT, help="filesystem whose free space is checked before each trial")
    ap.add_argument("--tb4", default=TB4, help="Terminal-Bench 4.1.0 tasks folder")
    ap.add_argument("--agent-timeout", type=int, default=1800)
    ap.add_argument("--run-cap", type=float, default=6.0, help="USD per proxied run before the agent is stopped")
    ap.add_argument("--tag", default="e5-2026-12-27")
    ap.add_argument("--final", action="store_true",
                    help="last repeat: after each task, remove its containers and images and prune the build cache")
    a = ap.parse_args()
    DISK, TB4 = a.disk_path, a.tb4
    if not os.path.isdir(TB4):
        sys.exit(f"no Terminal-Bench tasks at {TB4}: see the clone command at the top of this file")
    for d in (JOBS, os.path.join(ROOT, ".cache", "logs"), os.path.join(ROOT, ".cache", "docker")):
        os.makedirs(d, exist_ok=True)
    tasks, arms = a.tasks.split(","), a.arms.split(",")
    env = {**os.environ, "DOCKER_CONFIG": os.path.join(ROOT, ".cache", "docker"), "PYTHONPATH": ROOT,
           "GHB_AGENT_TIMEOUT": str(a.agent_timeout)}
    mult = (a.agent_timeout + 120) / 28800  # every TB4 task's agent timeout is 28,800 s
    for ti, task in enumerate(tasks):
        k = (ti + a.rep) % len(arms)
        for arm in arms[k:] + arms[:k]:
            job = f"{a.tag}-{arm}-{task}-r{a.rep}"
            if done(job):
                continue
            if not (up("http://127.0.0.1:4000/v1/models") and up("http://172.17.0.1:4000/v1/models")):
                sys.exit("proxy or docker0 relay is down")
            spent = api_spend()
            if spent > a.budget:
                sys.exit(f"API spend {spent:.2f} passed the budget {a.budget}; stopping")
            if arm == "agy":
                w = agy_weekly()
                if w is not None and w < a.agy_floor:
                    sys.exit(f"agy weekly Gemini bucket {w:.3f} under {a.agy_floor}; stopping")
            free = shutil.disk_usage(DISK).free / 1e9
            if free < a.min_free_gb:
                sys.exit(f"{DISK} has {free:.1f} GB free, under {a.min_free_gb}; stopping")
            shutil.rmtree(os.path.join(JOBS, job), ignore_errors=True)  # a half-finished earlier attempt
            t0 = time.time()
            with open(os.path.join(ROOT, ".cache", "logs", f"{job}.log"), "w") as log:
                proc = subprocess.Popen([os.path.join(ROOT, ".cache", "harbor-venv", "bin", "harbor"), "run", "-p", TB4,
                                "-i", task, "-a", "bench.harbor_agent:GHBAgent", "--ak", f"harness={arm}",
                                "--ak", f"tag={a.tag}", "-n", "1", "-o", JOBS, "--job-name", job,
                                "--agent-timeout-multiplier", f"{mult:.5f}", "-y"],
                               env=env, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
                killed = False
                while proc.poll() is None:
                    time.sleep(20)
                    c = run_spend(f"{a.tag}-{arm}-{task}__", since=t0)
                    if c > a.run_cap and not killed:
                        # per-run spend cap: stop the CLI; Harbor then verifies what is there
                        names = subprocess.run(["docker", "ps", "--format", "{{.Names}}"], env=env,
                                               capture_output=True, text=True).stdout.split()
                        for n in names:
                            if n.startswith(f"{task}__"):
                                subprocess.run(["docker", "exec", n, "pkill", "-9", "-f", "/opt/ghb/bin/"], env=env,
                                               capture_output=True)
                        killed = True
                        print(f"  run cap: {arm} {task} r{a.rep} reached USD {c:.2f}; agent stopped", flush=True)
            print(f"[{time.strftime('%H:%M:%S')}] {arm} {task} r{a.rep} done in {time.time()-t0:.0f}s; "
                  f"API spend {api_spend():.2f}; free {shutil.disk_usage(DISK).free/1e9:.1f} GB", flush=True)
        if a.final and all(done(f"{a.tag}-{x}-{task}-r{a.rep}") for x in arms):
            cleanup(task, env)


if __name__ == "__main__":
    main()
