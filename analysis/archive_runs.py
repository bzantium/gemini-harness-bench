"""Copy what the analysis needs out of the run workspaces into the repo, scrubbed.

    python analysis/archive_runs.py results/raw/<RUN_TAG> [...]

For every run JSON: the CLI's stream (gzipped, home path replaced by ~, also where agy splits it across deltas) to streams/<run>.jsonl.gz,
the agent's diff to diffs/<run>.patch, and `git diff --numstat` totals into the run JSON
(`diff_added`, `diff_deleted`, `diff_files`, excluding protected test files). Run workspaces live
under ~/.cache/ghb-runs and are deleted after Phase 2.
"""
import glob, gzip, json, os, subprocess, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from redact import redact_stream, redact_text  # noqa: E402

HOME = os.path.expanduser("~")
RUNS = os.path.join(HOME, ".cache", "ghb-runs")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def scrub(s):
    return redact_text(s)


def main(dirs):
    n = 0
    for d in dirs:
        os.makedirs(os.path.join(d, "streams"), exist_ok=True)
        os.makedirs(os.path.join(d, "diffs"), exist_ok=True)
        for f in sorted(glob.glob(os.path.join(d, "*.json"))):
            data = json.load(open(f))
            if "harness" not in data:
                continue
            run = data["run_dir"]
            src = os.path.join(RUNS, run)
            gz = os.path.join(d, "streams", f"{run}.jsonl.gz")
            if os.path.exists(os.path.join(src, "stream.jsonl")) and not os.path.exists(gz):
                with open(os.path.join(src, "stream.jsonl"), errors="replace") as fi, gzip.open(gz, "wt") as fo:
                    fo.write("\n".join(redact_stream(fi.read().split("\n"))[0]))
            ws = os.path.join(src, "ws")
            if os.path.isdir(ws) and "diff_added" not in data:
                task = json.load(open(os.path.join(ROOT, "bench", "tasks", data["task"], "task.json")))
                prot = task.get("protected", [])
                excl = [f":(exclude){p}" for p in prot]
                subprocess.run(["git", "-C", ws, "add", "-N", "."], capture_output=True)  # count new files too
                num = subprocess.run(["git", "-C", ws, "diff", "--numstat", "--", ".", *excl], capture_output=True, text=True).stdout
                add = dele = files = 0
                for line in num.splitlines():
                    a, b, path = line.split("\t", 2)
                    if a == "-" or "__pycache__" in path:
                        continue
                    add += int(a); dele += int(b); files += 1
                patch = subprocess.run(["git", "-C", ws, "diff", "--", ".", *excl, ":(exclude)*__pycache__*"],
                                       capture_output=True, text=True).stdout
                with open(os.path.join(d, "diffs", f"{run}.patch"), "w") as fo:
                    fo.write(scrub(patch))
                data.update(diff_added=add, diff_deleted=dele, diff_files=files)
                json.dump(data, open(f, "w"), indent=1)
            n += 1
    print("archived", n, "runs")


if __name__ == "__main__":
    if not sys.argv[1:] or any(a.startswith("-") or not os.path.isdir(a) for a in sys.argv[1:]):
        sys.exit(__doc__)
    main(sys.argv[1:])
