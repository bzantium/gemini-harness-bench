"""E3 (no-op prompt) and E4 (Codex model catalog) tables from the committed raw runs.

    python analysis/side_experiments.py [--e3 results/raw/e3-2026-12-27] [--e4 results/raw/e4-catalog-2026-12-27]
                                        [--e1 results/raw/e1-2026-12-26] [--out results]

noop.tsv        one row per E3 run and one mean row per harness: input tokens of the single model
                call (agy from its own usage report, Claude Code and Codex from the proxy record),
                output tokens
e5_matched.tsv  Terminal-Bench runs on matched cells: the (task, repeat) cells where no harness ended
                its run, median tool calls and cost per harness; and the counterfactual for the cells
                where Codex's harness ended the run (how the other two did there). Reads
                results/anatomy/runs.tsv, so run it after analysis/anatomy.py
e4_catalog.tsv  Codex with the catalog entry (E4) vs the default (the matching E1 Codex runs on the
                same tasks): runs, passed, median and total cost at list price, and every edit by
                route: apply_patch (the tool with the catalog; without it, Codex's apply_patch shell
                command, which Codex intercepts and reports the same way), a Python script that
                rewrites the file, or another shell edit (sed -i, cat >)
"""
import argparse, csv, glob, json, os, re, statistics as st, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "analysis"))
import behavior as B  # noqa: E402

PY_EDIT = re.compile(r"\bpython3?\b[^\n]*(<<|-c)|write_text\(|open\([^)]*['\"]w['\"]")


def runs(d):
    out = []
    for f in sorted(glob.glob(os.path.join(d, "*.json"))):
        r = json.load(open(f))
        if isinstance(r, dict) and r.get("harness"):
            out.append(r)
    if not out:
        sys.exit(f"no runs in {os.path.relpath(d, ROOT)}")
    return out


def cost(r):
    return sum(c.get("cost_usd") or 0 for c in r.get("proxy_calls") or [])


def edit_routes(d, r):
    p = os.path.join(d, "streams", r["run_dir"] + ".jsonl.gz")
    if not os.path.exists(p):
        sys.exit(f"missing input {os.path.relpath(p, ROOT)}")
    c = {"apply_patch": 0, "python_script": 0, "other_shell": 0}
    for kind, name, cmd in B.events("codex", B.load(p)):
        if kind != "edit":
            continue
        if name == "apply_patch" or "apply_patch" in cmd or "*** Begin Patch" in cmd:
            c["apply_patch"] += 1
        elif PY_EDIT.search(B.unwrap(cmd)):
            c["python_script"] += 1
        else:
            c["other_shell"] += 1
    return c


def write(path, rows):
    cols = list(dict.fromkeys(k for r in rows for k in r))
    with open(path, "w", newline="") as f:
        w = csv.writer(f, delimiter="\t", lineterminator="\n")
        w.writerow(cols)
        for r in rows:
            w.writerow([r.get(k, "") for k in cols])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--e3", default=os.path.join(ROOT, "results", "raw", "e3-2026-12-27"))
    ap.add_argument("--e4", default=os.path.join(ROOT, "results", "raw", "e4-catalog-2026-12-27"))
    ap.add_argument("--e1", default=os.path.join(ROOT, "results", "raw", "e1-2026-12-26"))
    ap.add_argument("--runs", default=os.path.join(ROOT, "results", "anatomy", "runs.tsv"))
    ap.add_argument("--out", default=os.path.join(ROOT, "results"))
    a = ap.parse_args()

    rows = []
    for r in runs(a.e3):
        if r["harness"] == "agy":
            u = r["harness_usage"]
            inp, outp = u["input_tokens"], u["output_tokens"]
        else:
            u = r["proxy_calls"][0]["usage"]
            inp, outp = u["prompt_tokens"], u["completion_tokens"]
        rows.append({"harness": r["harness"], "rep": r["rep"], "input_tokens": inp, "output_tokens": outp})
    for h in ("agy", "claude", "codex"):
        hs = [x for x in rows if x["harness"] == h and x["rep"] != "mean"]
        rows.append({"harness": h, "rep": "mean", "input_tokens": round(st.mean(x["input_tokens"] for x in hs)),
                     "output_tokens": round(st.mean(x["output_tokens"] for x in hs))})
    write(os.path.join(a.out, "noop.tsv"), rows)

    cat = runs(a.e4)
    tasks = {r["task"] for r in cat}
    dflt = [r for r in runs(a.e1) if r["harness"] == "codex" and r["task"] in tasks]
    out = []
    for name, rs, d in (("catalog", cat, a.e4), ("default", dflt, a.e1)):
        routes = {"apply_patch": 0, "python_script": 0, "other_shell": 0}
        for r in rs:
            for k, v in edit_routes(d, r).items():
                routes[k] += v
        cs = [cost(r) for r in rs]
        out.append({"setting": name, "runs": len(rs), "passed": sum(1 for r in rs if r.get("passed")),
                    "median_cost_usd": round(st.median(cs), 3), "total_cost_usd": round(sum(cs), 2),
                    "edits": sum(routes.values()), **{f"edits_{k}": v for k, v in routes.items()}})
    write(os.path.join(a.out, "e4_catalog.tsv"), out)

    if not os.path.exists(a.runs):
        sys.exit(f"missing input {os.path.relpath(a.runs, ROOT)}: run analysis/anatomy.py first")
    e5 = [r for r in csv.DictReader(open(a.runs), delimiter="\t") if r["exp"] == "E5"]
    ended = {(r["task"], r["rep"]) for r in e5 if r["ending"].startswith("harness_abort")}
    matched = []
    for h in sorted({r["harness"] for r in e5}):
        rs = [r for r in e5 if r["harness"] == h and (r["task"], r["rep"]) not in ended]
        at = [r for r in e5 if r["harness"] == h and (r["task"], r["rep"]) in ended]
        matched.append({"harness": h, "matched_runs": len(rs),
                        "median_tool_calls": st.median(int(r["n_tool_calls"]) for r in rs),
                        "median_cost_usd": round(st.median(float(r["cost_usd_list"]) for r in rs), 3),
                        "runs_on_ended_cells": len(at), "passed_on_ended_cells": sum(r["reward"] == "1" for r in at)})
    write(os.path.join(a.out, "e5_matched.tsv"), matched)
    if os.path.abspath(a.out) == os.path.join(ROOT, "results"):
        import summary
        done = summary.refresh_docs({
            "noop": (list(rows[0]), [list(r.values()) for r in rows]),
            "e4_catalog": (list(out[0]), [list(r.values()) for r in out]),
            "e5_matched": (list(matched[0]), [list(r.values()) for r in matched])})
        print("refreshed AUTO blocks:", ", ".join(done) or "none")
    print(f"wrote noop.tsv ({len(rows)} rows), e4_catalog.tsv ({len(out)} rows), e5_matched.tsv ({len(matched)} rows)")


if __name__ == "__main__":
    main()
