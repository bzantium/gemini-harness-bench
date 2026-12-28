"""Raw run JSON -> results/*.tsv -> the AUTO tables in docs/results.md. Nothing is typed by hand.

    python analysis/summary.py results/raw/<RUN_TAG> [results/raw/<RUN_TAG2> ...]

Each table is a function in TABLES that reads the raw files and returns (header, rows). The rows
carry a ``source`` column (run tag and file) so every number traces to a run. docs/results.md
holds each table between ``<!-- AUTO:<name> -->`` and ``<!-- /AUTO:<name> -->``; a rerun replaces
exactly that block and leaves the hand-written text around it.
"""
from __future__ import annotations

import csv
import glob
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RES = os.path.join(ROOT, "results")
DOC = os.path.join(ROOT, "docs", "results.md")


def runs(dirs):
    """Yield (run_tag, relative file, data) for every JSON file under the given run folders."""
    for d in dirs:
        tag = os.path.basename(os.path.normpath(d))
        for p in sorted(glob.glob(os.path.join(d, "**", "*.json"), recursive=True)):
            with open(p) as f:
                yield tag, os.path.relpath(p, d), json.load(f)


# ------------------------------------------------------------------------- tables (edit these)
import random
import statistics as st

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from behavior import load, metrics  # noqa: E402
from trace import cost, proxy_totals  # noqa: E402

ARMS = ["agy", "claude", "codex"]
FAMILY = {}


def family(task):
    if task not in FAMILY:
        p = os.path.join(ROOT, "bench", "tasks", task, "task.json")
        FAMILY[task] = json.load(open(p)).get("family", "?") if os.path.exists(p) else "?"
    return FAMILY[task]


_ROWS = {}


def run_rows(dirs):
    """One dict per agent run, with outcome, tokens, cost and behavior metrics."""
    key = tuple(dirs)
    if key in _ROWS:
        return _ROWS[key]
    out = []
    for tag, rel, d in runs(dirs):
        if "harness" not in d or "/" in rel:
            continue
        calls = [c for c in d.get("proxy_calls") or [] if c.get("kind") != "outgoing"]
        hu = d.get("harness_usage") or {}
        if calls:
            t = proxy_totals(calls)
            small = [c for c in calls if c.get("client_model") == "gemini-4-neon-small"]
            ts = proxy_totals(small) if small else {"cost_usd": 0.0, "calls": 0}
            backend = d.get("backend", "proxy")
        elif d["harness"] == "agy" and hu.get("total_tokens") is not None:
            # plan backend: agy's own usage priced at the API list price (input excludes cache reads)
            i = hu["input_tokens"] + hu["cache_read_tokens"]
            t = {"calls": None, "in": i, "cached": hu["cache_read_tokens"], "out": hu["output_tokens"],
                 "reasoning": hu["thinking_tokens"], "cost_usd": round(cost(i, hu["output_tokens"], hu["cache_read_tokens"]), 4)}
            ts = {"cost_usd": 0.0, "calls": 0}
            backend = "plan"
        else:
            t, ts, backend = {"cost_usd": 0.0}, {"cost_usd": 0.0, "calls": 0}, d.get("backend", "?")
        sp = os.path.join(os.path.dirname(os.path.join(ROOT, "results", "raw", tag, rel)), "streams", f"{d['run_dir']}.jsonl.gz")
        m, _ = metrics(d["harness"], load(sp), d["run_dir"]) if os.path.exists(sp) else ({}, [])
        first = None
        if calls:
            first = (calls[0].get("usage") or {}).get("prompt_tokens")
        elif hu.get("first_step_usage"):
            fu = hu["first_step_usage"]
            first = fu.get("input_tokens", 0) + fu.get("cache_read_tokens", 0)
        out.append({"tag": tag, "source": f"{tag}/{rel}", "arm": d["harness"], "backend": backend, "task": d["task"],
                    "family": family(d["task"]), "rep": d["rep"], "passed": bool(d.get("passed")),
                    "timeout": d.get("rc") == "timeout", "wall_s": d.get("wall_s"),
                    "calls": t.get("calls"), "in": t.get("in"), "cached": t.get("cached"), "out": t.get("out"),
                    "reasoning": t.get("reasoning"), "cost": t.get("cost_usd"), "first_call_in": first,
                    "small_calls": ts.get("calls"), "small_cost": ts.get("cost_usd"),
                    "diff_lines": (d["diff_added"] + d["diff_deleted"]) if "diff_added" in d else None,
                    "diff_files": d.get("diff_files"), **m})
    _ROWS[key] = out
    return out


def med(xs):
    xs = [x for x in xs if x is not None]
    return round(st.median(xs), 4) if xs else ""


def by(rows, *keys):
    g = {}
    for r in rows:
        g.setdefault(tuple(r[k] for k in keys) if len(keys) > 1 else r[keys[0]], []).append(r)
    return g


def runs_table(dirs):
    cols = ["arm", "backend", "task", "family", "rep", "passed", "timeout", "wall_s", "calls", "in", "cached", "out",
            "reasoning", "cost", "first_call_in", "small_calls", "small_cost", "tool_calls", "n_read", "n_search",
            "n_edit", "n_test", "n_run", "n_git", "n_task", "n_subagent", "n_other", "looks_before_first_edit",
            "verified_after_last_edit", "tested_after_last_edit", "diff_lines", "diff_files", "outside_workspace_cmds", "source"]
    rows = sorted(run_rows(dirs), key=lambda r: (r["task"], r["arm"], r["rep"]))
    return cols, [[("" if r.get(c) is None else r.get(c)) for c in cols] for r in rows]


def outcome(dirs):
    rows = run_rows(dirs)
    out = []
    for a in ARMS:
        rs = [r for r in rows if r["arm"] == a]
        if not rs:
            continue
        out.append([a, len(rs), sum(r["passed"] for r in rs), round(100 * sum(r["passed"] for r in rs) / len(rs), 1),
                    sum(r["timeout"] for r in rs), med([r["cost"] for r in rs]), round(sum(r["cost"] or 0 for r in rs), 2),
                    med([r["wall_s"] for r in rs]), ",".join(sorted({r["backend"] for r in rs}))])
    return ["arm", "runs", "passed", "pass_%", "timeouts", "median_cost_usd", "total_cost_usd", "median_wall_s", "backend"], out


def task_pass(rows):
    t = {}
    for (a, task), rs in by(rows, "arm", "task").items():
        t.setdefault(task, {})[a] = sum(r["passed"] for r in rs) / len(rs)
    return {k: v for k, v in t.items() if all(a in v for a in ARMS)}


def outcome_paired(dirs):
    """H1: per-task pass fraction differences, 95% bootstrap CI over tasks (seed 0, 10,000 draws)."""
    rows = run_rows(dirs)
    tp = task_pass(rows)
    tasks = sorted(tp)
    if not tasks:
        return ["pair", "tasks", "mean_diff_pts", "ci_low", "ci_high", "all_arms_3of3_share"], []
    rng = random.Random(0)
    ceiling = sum(1 for k in tasks if all(tp[k][a] == 1.0 for a in ARMS)) / len(tasks)
    out = []
    for i, a in enumerate(ARMS):
        for b in ARMS[i + 1:]:
            diffs = [100 * (tp[k][a] - tp[k][b]) for k in tasks]
            boots = sorted(st.mean(rng.choice(diffs) for _ in diffs) for _ in range(10000))
            out.append([f"{a} - {b}", len(tasks), round(st.mean(diffs), 1), round(boots[249], 1), round(boots[9749], 1),
                        round(ceiling, 2)])
    return ["pair", "tasks", "mean_diff_pts", "ci_low", "ci_high", "all_arms_3of3_share"], out


def cost_paired(dirs):
    """H2: per-task median cost per arm and the max/min ratio."""
    rows = run_rows(dirs)
    out = []
    for task, rs in sorted(by(rows, "task").items()):
        meds = {a: med([r["cost"] for r in rs if r["arm"] == a]) for a in ARMS}
        if any(v in ("", 0) for v in meds.values()):
            continue
        out.append([task, family(task), meds["agy"], meds["claude"], meds["codex"],
                    round(max(meds.values()) / min(meds.values()), 2), min(meds, key=meds.get), max(meds, key=meds.get)])
    if out:
        out.append(["(median over tasks)", "", med([r[2] for r in out]), med([r[3] for r in out]), med([r[4] for r in out]),
                    med([r[5] for r in out]), "", ""])
    return ["task", "family", "agy_usd", "claude_usd", "codex_usd", "max_over_min", "cheapest", "dearest"], out


def tokens(dirs):
    """Where the tokens go, per arm: medians per run."""
    rows = run_rows(dirs)
    out = []
    for a in ARMS:
        rs = [r for r in rows if r["arm"] == a and r["in"]]
        if not rs:
            continue
        out.append([a, med([r["first_call_in"] for r in rs]), med([r["calls"] for r in rs]), med([r["in"] for r in rs]),
                    med([round(r["cached"] / r["in"], 3) for r in rs if r["in"]]), med([r["out"] for r in rs]),
                    med([round(r["reasoning"] / r["out"], 3) for r in rs if r["out"]]),
                    med([round((r["out"] * 15) / (r["cost"] * 1e6), 3) for r in rs if r["cost"]])])
    return ["arm", "first_call_input", "model_calls", "input_tokens", "cached_share", "output_tokens",
            "reasoning_share_of_output", "output_share_of_cost"], out


def behavior(dirs):
    rows = run_rows(dirs)
    out = []
    for a in ARMS:
        rs = [r for r in rows if r["arm"] == a]
        ed = [r for r in rs if r["family"] in "ABCE"]
        if not rs:
            continue
        ver = [r["verified_after_last_edit"] for r in ed if r.get("verified_after_last_edit") is not None]
        out.append([a, med([r.get("tool_calls") for r in rs]), med([r.get("n_read", 0) + r.get("n_search", 0) for r in rs]),
                    med([r.get("looks_before_first_edit") for r in ed]), med([r.get("n_test") for r in ed]),
                    round(sum(ver) / len(ver), 2) if ver else "", med([r.get("diff_lines") for r in ed]),
                    sum(r.get("outside_workspace_cmds") or 0 for r in rs)])
    return ["arm", "tool_calls", "reads_and_searches", "looks_before_first_edit", "test_runs", "verified_after_last_edit",
            "diff_lines", "outside_workspace_cmds"], out


H3_METRICS = [("diff_lines", "ABCE"), ("tool_calls", "ABCDE"), ("looks_before_first_edit", "ABCE"), ("n_test", "ABCE")]


def h3(dirs):
    """H3 per metric: tasks where the range of arm medians exceeds the largest within-arm range, plus a
    permutation test (arm labels shuffled within tasks, statistic = summed range of arm medians)."""
    rows = run_rows(dirs)
    rng = random.Random(0)
    out = []
    for mname, fams in H3_METRICS:
        per_task = {}
        for task, rs in by(rows, "task").items():
            if family(task) not in fams:
                continue
            vals = {a: [r.get(mname) for r in rs if r["arm"] == a and r.get(mname) is not None] for a in ARMS}
            if all(len(v) >= 2 for v in vals.values()):
                per_task[task] = vals
        if not per_task:
            out.append([mname, 0, 0, "", "", "n/a"]); continue
        def stat(pt):
            return sum(max(st.median(v) for v in vals.values()) - min(st.median(v) for v in vals.values()) for vals in pt.values())
        effect = sum(1 for vals in per_task.values()
                     if (max(st.median(v) for v in vals.values()) - min(st.median(v) for v in vals.values()))
                     > max(max(v) - min(v) for v in vals.values()))
        obs = stat(per_task)
        ge = 0
        for _ in range(2000):
            sh = {}
            for task, vals in per_task.items():
                pool = [x for a in ARMS for x in vals[a]]
                rng.shuffle(pool)
                sizes = [len(vals[a]) for a in ARMS]
                i = 0; sv = {}
                for a, n in zip(ARMS, sizes):
                    sv[a] = pool[i:i + n]; i += n
                sh[task] = sv
            ge += stat(sh) >= obs
        p = (ge + 1) / 2001
        share = effect / len(per_task)
        verdict = "holds" if share >= 0.5 and p < 0.05 else ("false" if share < 1 / 3 else "undecided")
        out.append([mname, len(per_task), effect, round(share, 2), round(p, 4), verdict])
    return ["metric", "tasks", "tasks_with_effect", "share", "perm_p", "verdict"], out


def h4(dirs):
    rows = [r for r in run_rows(dirs) if r["family"] in "AB" and r["reasoning"] is not None]
    out = []
    for task, rs in sorted(by(rows, "task").items()):
        meds = {a: med([r["reasoning"] for r in rs if r["arm"] == a]) for a in ARMS}
        if any(v in ("", 0) for v in meds.values()):
            continue
        out.append([task, meds["agy"], meds["claude"], meds["codex"], round(max(meds.values()) / min(meds.values()), 2)])
    if out:
        out.append(["(median over tasks)", med([r[1] for r in out]), med([r[2] for r in out]), med([r[3] for r in out]),
                    med([r[4] for r in out])])
    return ["task", "agy_reasoning", "claude_reasoning", "codex_reasoning", "max_over_min"], out


def ratio_null(dirs, metric, fams):
    """Median over tasks of (max arm median / min arm median), observed and under a null where arm
    labels are shuffled within each task (seed 0, 2,000 shuffles). With 3 repeats, three noisy
    medians of the same distribution already differ, so the observed ratio is read against this."""
    rows = [r for r in run_rows(dirs) if r["family"] in fams and r.get(metric)]
    per_task = {}
    for task, rs in by(rows, "task").items():
        vals = {a: [r[metric] for r in rs if r["arm"] == a] for a in ARMS}
        if all(vals.values()):
            per_task[task] = vals
    if not per_task:
        return None
    def stat(pt):
        return st.median(max(st.median(v) for v in vals.values()) / min(st.median(v) for v in vals.values())
                         for vals in pt.values())
    obs = stat(per_task)
    rng = random.Random(0)
    null = []
    for _ in range(2000):
        sh = {}
        for task, vals in per_task.items():
            pool = [x for a in ARMS for x in vals[a]]
            rng.shuffle(pool)
            i, sv = 0, {}
            for a in ARMS:
                sv[a] = pool[i:i + len(vals[a])]; i += len(vals[a])
            sh[task] = sv
        null.append(stat(sh))
    null.sort()
    p = (sum(1 for x in null if x >= obs) + 1) / (len(null) + 1)
    return [metric, len(per_task), round(obs, 3), round(st.median(null), 3), round(null[int(0.95 * len(null))], 3), round(p, 4)]


def ratio_vs_noise(dirs):
    rows = [x for x in (ratio_null(dirs, "cost", "ABCDE"), ratio_null(dirs, "reasoning", "AB"),
                        ratio_null(dirs, "in", "ABCDE"), ratio_null(dirs, "wall_s", "ABCDE")) if x]
    return ["metric", "tasks", "median_max_over_min", "null_median", "null_95th", "p"], rows


def per_family(dirs):
    rows = run_rows(dirs)
    out = []
    for (fam, a), rs in sorted(by(rows, "family", "arm").items()):
        out.append([fam, a, len(rs), sum(r["passed"] for r in rs), med([r["cost"] for r in rs]), med([r["wall_s"] for r in rs]),
                    med([r.get("tool_calls") for r in rs]), med([r.get("diff_lines") for r in rs])])
    return ["family", "arm", "runs", "passed", "median_cost_usd", "median_wall_s", "tool_calls", "diff_lines"], out


def claude_slot(dirs):
    rs = [r for r in run_rows(dirs) if r["arm"] == "claude" and r["cost"]]
    if not rs:
        return ["runs", "small_slot_calls", "all_calls", "small_slot_cost_share"], []
    return ["runs", "small_slot_calls", "all_calls", "small_slot_cost_share"], [[
        len(rs), sum(r["small_calls"] or 0 for r in rs), sum(r["calls"] or 0 for r in rs),
        round(sum(r["small_cost"] or 0 for r in rs) / sum(r["cost"] for r in rs), 4)]]


def fidelity(dirs):
    """C3: outgoing Gemini requests per arm (proxy pre-call log): thinking level and signatures."""
    out = {}
    for tag, rel, d in runs(dirs):
        if "harness" not in d or "/" in rel:
            continue
        for c in d.get("proxy_calls") or []:
            if c.get("kind") != "outgoing":
                continue
            o = out.setdefault(d["harness"], {"calls": 0, "high": 0, "fc": 0, "fc_turns_signed": 0, "turns": 0})
            o["calls"] += 1
            tl = ((c.get("generationConfig") or {}).get("thinkingConfig") or {}).get("thinkingLevel", "")
            o["high"] += str(tl).lower() == "high"
            o["turns"] += c.get("n_model_turns") or 0
            o["fc_turns_signed"] += c.get("n_parts_with_signature") or 0
    rows = [[a, v["calls"], v["high"], round(v["high"] / v["calls"], 3) if v["calls"] else "",
             v["turns"], v["fc_turns_signed"]] for a, v in sorted(out.items())]
    return ["arm", "outgoing_requests", "thinking_high", "share_high", "model_turns_sent", "signed_parts_sent"], rows


def failures(dirs):
    rows = [[r["source"], r["arm"], r["task"], "timeout" if r["timeout"] else "check failed"]
            for r in run_rows(dirs) if not r["passed"]]
    return ["source", "arm", "task", "why"], rows


TABLES = {"runs": runs_table, "outcome": outcome, "outcome_paired": outcome_paired, "cost_paired": cost_paired,
          "tokens": tokens, "behavior": behavior, "h3": h3, "h4": h4, "per_family": per_family,
          "claude_slot": claude_slot, "ratio_vs_noise": ratio_vs_noise, "fidelity": fidelity, "failures": failures}


# ------------------------------------------------------------------------------------ plumbing
def env(dirs):
    """results/env.tsv: provenance of every result file, from its _meta."""
    header = ["source", "git_sha", "time", "platform", "python", "versions", "env"]
    rows = []
    for tag, rel, d in runs(dirs):
        if not isinstance(d, dict) or "harness" not in d:
            continue  # Harbor's own records (result.json, ctrf.json) under harbor/
        m = d.get("_meta", {})
        rows.append([f"{tag}/{rel}", m.get("git_sha", ""), m.get("time", ""), m.get("platform", ""),
                     m.get("python", ""), " ".join(f"{k}={v}" for k, v in m.get("versions", {}).items()),
                     " ".join(f"{k}={v}" for k, v in m.get("env", {}).items())])  # fmt: skip
    return header, rows


def write_tsv(name, header, rows):
    os.makedirs(RES, exist_ok=True)
    path = os.path.join(RES, f"{name}.tsv")
    with open(path, "w", newline="") as f:
        w = csv.writer(f, delimiter="\t", lineterminator="\n")
        w.writerow(header)
        w.writerows(rows)
    return path


def md_table(header, rows):
    def cell(v):
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return f"{v:,}"  # thousands with commas, ints and floats alike
        return " ".join(str(v).split()).replace("|", "\\|")  # one line, no stray column breaks
    num = [bool(rows) and all(isinstance(r[i], (int, float)) for r in rows) for i in range(len(header))]
    out = ["| " + " | ".join(header) + " |",
           "|" + "|".join("---:" if n else "---" for n in num) + "|"]  # fmt: skip
    out += ["| " + " | ".join(cell(v) for v in r) + " |" for r in rows]
    return "\n".join(out)


def refresh_docs(tables):
    if not os.path.exists(DOC):
        return []
    text = open(DOC).read()
    done = []
    for name, (header, rows) in tables.items():
        pat = re.compile(rf"(<!-- AUTO:{re.escape(name)} -->).*?(<!-- /AUTO:{re.escape(name)} -->)", re.S)
        if pat.search(text):
            table = md_table(header, rows) if rows else "(no rows)"
            text = pat.sub(lambda m: f"{m.group(1)}\n{table}\n{m.group(2)}", text)
            done.append(name)
    open(DOC, "w").write(text)
    return done


def main(dirs):
    if not dirs:
        sys.exit("usage: python analysis/summary.py results/raw/<RUN_TAG> [...]")
    tables = {name: fn(dirs) for name, fn in TABLES.items()}
    # env.tsv covers every run folder in results/raw, not only the ones the tables are built from
    raw = os.path.join(RES, "raw")
    every = sorted(os.path.join(raw, d) for d in os.listdir(raw)
                   if os.path.isdir(os.path.join(raw, d)) and glob.glob(os.path.join(raw, d, "*.json")))
    for name, (header, rows) in {**tables, "env": env(every)}.items():
        print("wrote", write_tsv(name, header, rows), f"({len(rows)} rows)")
    print("refreshed AUTO blocks:", ", ".join(refresh_docs(tables)) or "none")


if __name__ == "__main__":
    main(sys.argv[1:])
