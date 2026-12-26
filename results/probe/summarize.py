"""Probe runs -> results/probe/probe_summary.tsv (one row per run; cost at gemini-4-neon list price).

    .venv/bin/python results/probe/summarize.py
Rows marked superseded were run before a harness setup fix (see results/probe/README.md).
"""
import csv, glob, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "analysis"))
from trace import proxy_totals, cost  # noqa: E402

# Codex runs before the shell-environment fix (empty ZDOTDIR, shell_snapshot off) saw the owner's
# login-shell environment; the first Claude/Codex runs predate per-call tool-name logging.
SUPERSEDED = {"probe-codex-probe_median-r1-73791e": "codex shell env (pre-fix); stdin open",
              "probe-codex-probe_median-r1-5f5049": "codex shell env (pre-fix)",
              "probe-catalog-codex-probe_median-r1-472297": "catalog schema error, no run",
              "probe-catalog-codex-probe_median-r1-0b3990": "catalog schema error, no run",
              "probe-catalog-codex-probe_median-r1-bcfc31": "codex shell env (pre-fix)",
              "probe-shape-codex-probe_median-r1-02d1fe": "codex shell env (pre-fix)",
              "probe-jax-codex-jax_broadcast-r1-66082a": "codex shell env (pre-fix): PATH lost the task venv",
              "probe-env-codex-probe_env-r1-793b77": "the leak finding itself (pre-fix)",
              }

rows = []
for f in sorted(glob.glob(os.path.join(HERE, "raw*", "*.json"))):
    d = json.load(open(f))
    if "harness" not in d:
        continue
    t = proxy_totals(d.get("proxy_calls") or [])
    hu = d.get("harness_usage") or {}
    if not t.get("calls") and d["harness"] == "agy" and hu.get("total_tokens"):
        # plan backend: no proxy; agy's own usage (input_tokens excludes cache reads; output includes thinking)
        t = {"calls": "", "in": hu["input_tokens"] + hu["cache_read_tokens"], "cached": hu["cache_read_tokens"],
             "out": hu["output_tokens"], "reasoning": hu["thinking_tokens"]}
        t["cost_usd"] = round(cost(t["in"], t["out"], t["cached"]), 4)
    backend = d.get("backend") or ("proxy" if d["harness"] != "agy" else "plan")
    rows.append({"run": d["run_dir"], "harness": d["harness"], "backend": backend, "task": d["task"],
                 "effort": d.get("effort"), "passed": d["passed"], "wall_s": d["wall_s"],
                 "calls": t.get("calls", 0), "in_tok": t.get("in", 0), "cached_tok": t.get("cached", 0),
                 "out_tok": t.get("out", 0), "reasoning_tok": t.get("reasoning", 0),
                 "cost_usd": t.get("cost_usd", "") if t.get("in") else "",
                 "self_reported_cost_usd": hu.get("self_reported_cost_usd", ""),
                 "superseded": SUPERSEDED.get(d["run_dir"], ""),
                 "source": os.path.relpath(f, os.path.join(HERE, "..", ".."))})
with open(os.path.join(HERE, "probe_summary.tsv"), "w", newline="") as fo:
    w = csv.DictWriter(fo, fieldnames=list(rows[0]), delimiter="\t")
    w.writeheader()
    w.writerows(rows)
for r in rows:
    print(r["harness"], r["backend"], r["task"], r["effort"], r["passed"], r["wall_s"], r["calls"], r["in_tok"], r["cached_tok"], r["out_tok"], r["cost_usd"], r["superseded"][:30], sep="\t")
