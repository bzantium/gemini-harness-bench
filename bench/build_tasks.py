"""Build the repo/ folder of every upstream-fix task, and check the grader (check C2).

    python bench/build_tasks.py            # build all tasks with an "upstream" block
    python bench/build_tasks.py --check    # also: unmodified repo fails, reference fix passes

A task's repo is the upstream tree at the parent of the fix commit, plus the test files as of the
fix commit. The reference fix (for C2 only) is the fix commit's diff on non-test files. Sources are
cloned into .cache/src; built repos are gitignored.
"""
import glob, json, os, shutil, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, ".cache", "src")
VENVS = os.path.join(ROOT, ".cache", "task-venvs")


def sh(cmd, **kw):
    return subprocess.run(cmd, shell=True, check=True, capture_output=True, text=True, **kw).stdout


def build(task_dir, t):
    up = t["upstream"]
    src = os.path.join(SRC, up["name"])
    if not os.path.isdir(src):
        sh(f"git clone -q {up['url']} {src}")
    repo = os.path.join(task_dir, "repo")
    shutil.rmtree(repo, ignore_errors=True)
    os.makedirs(repo)
    base = up["commit"] if up.get("base") == "self" else up["commit"] + "^"
    sh(f"git -C {src} archive {base} | tar -x -C {repo}")
    for p in up["tests"]:
        os.makedirs(os.path.dirname(os.path.join(repo, p)) or repo, exist_ok=True)
        with open(os.path.join(repo, p), "w") as f:
            f.write(sh(f"git -C {src} show {up['commit']}:{p}"))
    for p, text in up.get("extra_files", {}).items():  # generated files a build would create
        with open(os.path.join(repo, p), "w") as f:
            f.write(text)
    # files the agent must not see: changelog fragments that describe the fix
    for pat in up.get("remove", []):
        for p in glob.glob(os.path.join(repo, pat)):
            os.remove(p)
    return repo


def reference_patch(t):
    up = t["upstream"]
    src = os.path.join(SRC, up["name"])
    files = [f for f in sh(f"git -C {src} show --name-only --format= {up['commit']}").split()
             if f.endswith(".py") and f not in up["tests"] and "test" not in f.lower()]
    return sh(f"git -C {src} diff {up['commit']}^ {up['commit']} -- {' '.join(files)}")


def run_check(t, repo):
    env = {"PATH": f"{os.path.join(VENVS, t.get('venv', 'py'), 'bin')}:/usr/bin:/bin", "HOME": os.environ["HOME"],
           "LANG": "C.UTF-8", **t.get("env", {})}
    p = subprocess.run(t["check"], shell=True, cwd=repo, env=env, capture_output=True, text=True, timeout=900)
    return p.returncode, (p.stdout + p.stderr)[-400:]


def main():
    check = "--check" in sys.argv
    only = [a for a in sys.argv[1:] if not a.startswith("--")]
    ok = True
    for tj in sorted(glob.glob(os.path.join(ROOT, "bench", "tasks", "*", "task.json"))):
        t = json.load(open(tj))
        if "upstream" not in t or (only and t["id"] not in only):
            continue
        repo = build(os.path.dirname(tj), t)
        if not check or "reference" not in t and t["upstream"].get("base") == "self":
            print("built", t["id"]); continue
        rc0, out0 = run_check(t, repo)
        scratch = os.path.join(ROOT, ".cache", "c2", t["id"])
        shutil.rmtree(scratch, ignore_errors=True)
        shutil.copytree(repo, scratch)
        subprocess.run(["patch", "-s", "-p1", "-d", scratch], input=reference_patch(t), text=True, check=True)
        rc1, out1 = run_check(t, scratch)
        good = rc0 != 0 and rc1 == 0
        ok &= good
        print(f"{t['id']}: unmodified rc={rc0} (want !=0), reference rc={rc1} (want 0) -> {'OK' if good else 'BAD'}")
        if not good:
            print("   unmodified:", out0.replace(chr(10), " | ")[-300:])
            print("   reference:", out1.replace(chr(10), " | ")[-300:])
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
