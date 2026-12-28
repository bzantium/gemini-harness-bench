"""Harbor trial dirs (E5) -> run JSON in results/raw/<tag>/ in the same shape as E1's, plus the
CLI stream (gzipped, home path scrubbed) in results/raw/<tag>/streams/.

    .venv/bin/python analysis/import_harbor.py e5-2026-12-27

`passed` is Harbor's verifier reward of 1 (the task's full score); `reward` keeps the raw value.
"""
import glob, gzip, json, os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "bench"))
import agent_run as ar  # noqa: E402
import harness  # noqa: E402
sys.path.insert(0, os.path.join(ROOT, "analysis"))
from redact import redact_stream, redact_text  # noqa: E402

HOME = os.path.expanduser("~")
JOBS = os.path.join(ROOT, ".cache", "harbor-jobs")


def main(tag):
    out = os.path.join(ROOT, "results", "raw", tag)
    os.makedirs(os.path.join(out, "streams"), exist_ok=True)
    n = 0
    for res in sorted(glob.glob(os.path.join(JOBS, f"{tag}-*", "*", "result.json"))):
        trial = os.path.dirname(res)
        job = os.path.basename(os.path.dirname(trial))
        r = json.load(open(res))
        meta_p = os.path.join(trial, "agent", "ghb_meta.json")
        if not os.path.exists(meta_p):
            continue
        meta = json.load(open(meta_p))
        arm = meta["harness"]
        rep = int(job.rsplit("-r", 1)[1])
        task = r["task_name"].split("/")[-1]
        run_id = meta["run_id"]
        agent_dir = os.path.join(trial, "agent")
        sp = os.path.join(agent_dir, "stream.jsonl")
        def num(name):
            try:
                return float(open(os.path.join(agent_dir, name)).read().strip())
            except (OSError, ValueError):
                return None
        t0, t1, rc = num("t0"), num("t1"), num("rc")
        rewards = (r.get("verifier_result") or {}).get("rewards") or {}
        reward = rewards.get("reward", next(iter(rewards.values()), None)) if rewards else None
        tests = {}
        try:
            summ = json.load(open(os.path.join(trial, "verifier", "ctrf.json")))["results"]["summary"]
            tests = {"tests": summ.get("tests"), "tests_passed": summ.get("passed"), "tests_failed": summ.get("failed")}
            tests["failed_tests"] = sorted(t["name"] for t in json.load(open(os.path.join(trial, "verifier", "ctrf.json")))["results"]["tests"]
                                           if t.get("status") == "failed")
        except (OSError, KeyError, ValueError):
            pass
        data = {**tests, "harness": arm, "task": task, "rep": rep, "effort": meta["effort"],
                "rc": "timeout" if rc == 124 else (int(rc) if rc is not None else None), "timeout_s": meta["timeout_s"],
                "cmd": meta["cmd"], "wall_s": round(t1 - t0, 1) if t0 and t1 else None,
                "passed": reward is not None and float(reward) >= 1.0, "reward": reward, "rewards": rewards,
                "exception": (r.get("exception_info") or {}).get("exception_type"),
                "run_dir": run_id, "harbor_trial": f"{job}/{os.path.basename(trial)}",
                "proxy_calls": ar.proxy_calls(run_id) if arm != "agy" else [],
                "backend": "plan" if arm == "agy" else "proxy",
                "final_text": ar.final_text(arm, sp)[:4000] if os.path.exists(sp) else "",
                "harness_usage": ar.harness_usage(arm, sp) if os.path.exists(sp) else {}}
        data = json.loads(redact_text(json.dumps(data)))
        if os.path.exists(sp):
            with open(sp, errors="replace") as fi, gzip.open(os.path.join(out, "streams", f"{run_id}.jsonl.gz"), "wt") as fo:
                fo.write("\n".join(redact_stream(fi.read().split("\n"))[0]))
        # Harbor's own records next to the stream, so the analysis traces to committed files
        hdir = os.path.join(out, "harbor", run_id)
        os.makedirs(hdir, exist_ok=True)
        for src, name in [(res, "result.json"), (os.path.join(trial, "verifier", "reward-details.json"), "reward-details.json"),
                          (os.path.join(trial, "verifier", "ctrf.json"), "ctrf.json"),
                          (os.path.join(trial, "verifier", "test-stdout.txt"), "test-stdout.txt"),
                          (os.path.join(agent_dir, "stderr.txt"), "agent-stderr.txt")]:
            if os.path.exists(src):
                with open(src, errors="replace") as fi, open(os.path.join(hdir, name), "w") as fo:
                    fo.write(redact_text(fi.read()))
        harness.OUT = out
        harness.save(run_id, data, run={"harness": arm, "task": task, "rep": rep, "effort": meta["effort"]})
        n += 1
    print("imported", n, "trials")


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1].startswith("-"):
        sys.exit(__doc__)
    if not glob.glob(os.path.join(JOBS, f"{sys.argv[1]}-*")):
        sys.exit(f"no Harbor jobs named {sys.argv[1]}-* in {os.path.relpath(JOBS, ROOT)}")
    main(sys.argv[1])
