"""How much of the run-to-run variation does the harness explain, with the model fixed?

Balanced two-way decomposition per metric over results/anatomy/runs.tsv: total sum of squares
split into task, harness, task x harness and repeat noise (within cell). Shares are of the total.
A permutation test (harness labels shuffled within each task, 2,000 times, seed 0) gives the
chance of a harness share at least this large if harness labels meant nothing.

    .venv/bin/python analysis/variance.py      # results/anatomy/variance.tsv
"""
import csv, math, os, random, statistics as st, sys
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNS = os.path.join(ROOT, "results", "anatomy", "runs.tsv")
OUT = os.path.join(ROOT, "results", "anatomy", "variance.tsv")
METRICS = [("reward", False), ("cost_usd_list", True), ("wall_s", True), ("out_total", True),
           ("n_model_calls", True), ("n_tool_calls", True), ("tools_per_call", False),
           ("prompt_max", True)]


def num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def shares(rows, key, log):
    vals = [(r["task"], r["harness"], num(r[key])) for r in rows]
    vals = [(t, h, (math.log(v) if log else v)) for t, h, v in vals if v is not None and (v > 0 or not log)]
    if len(vals) < 6:
        return None
    grand = st.mean(v for _, _, v in vals)
    tot = sum((v - grand) ** 2 for _, _, v in vals)
    if tot == 0:
        return {"total_ss": 0}
    cell, task, harn = defaultdict(list), defaultdict(list), defaultdict(list)
    for t, h, v in vals:
        cell[(t, h)].append(v)
        task[t].append(v)
        harn[h].append(v)
    single = sum(1 for x in cell.values() if len(x) < 2)
    if single:
        # one repeat per cell leaves no within-cell spread: the noise would land in task_x_harness
        print(f"warning: {key}: {single} of {len(cell)} task x harness cells have one repeat; "
              "repeat_noise and task_x_harness are not separable there", file=sys.stderr)
    ss_task = sum(len(x) * (st.mean(x) - grand) ** 2 for x in task.values())
    ss_harn = sum(len(x) * (st.mean(x) - grand) ** 2 for x in harn.values())
    ss_within = sum((v - st.mean(cell[(t, h)])) ** 2 for t, h, v in vals)
    ss_inter = max(0.0, tot - ss_task - ss_harn - ss_within)
    return {"n": len(vals), "task": ss_task / tot, "harness": ss_harn / tot, "task_x_harness": ss_inter / tot,
            "repeat_noise": ss_within / tot, "vals": vals, "grand": grand, "tot": tot}


def perm_p(res, n=2000, seed=0):
    rng = random.Random(seed)
    vals, grand, tot = res["vals"], res["grand"], res["tot"]
    obs = res["harness"]
    by_task = defaultdict(list)
    for t, h, v in vals:
        by_task[t].append((h, v))
    hit = 0
    for _ in range(n):
        harn = defaultdict(list)
        for t, items in by_task.items():
            labels = [h for h, _ in items]
            rng.shuffle(labels)
            for lab, (_, v) in zip(labels, items):
                harn[lab].append(v)
        s = sum(len(x) * (st.mean(x) - grand) ** 2 for x in harn.values()) / tot
        hit += s >= obs - 1e-12
    return (hit + 1) / (n + 1)


def main():
    rows = list(csv.DictReader(open(RUNS), delimiter="\t"))
    out = []
    for exp in ["E1", "E5"]:
        rs = [r for r in rows if r["exp"] == exp]
        for key, log in METRICS:
            res = shares(rs, key, log)
            if not res or "task" not in res:
                continue
            out.append({"exp": exp, "metric": key + (" (log)" if log else ""), "n": res["n"],
                        "task": round(res["task"], 3), "harness": round(res["harness"], 3),
                        "task_x_harness": round(res["task_x_harness"], 3),
                        "repeat_noise": round(res["repeat_noise"], 3), "harness_p": round(perm_p(res), 4)})
    cols = ["exp", "metric", "n", "task", "harness", "task_x_harness", "repeat_noise", "harness_p"]
    with open(OUT, "w", newline="") as f:
        w = csv.DictWriter(f, cols, delimiter="\t", lineterminator="\n")
        w.writeheader()
        w.writerows(out)
    for r in out:
        print("\t".join(str(r[c]) for c in cols))


if __name__ == "__main__":
    main()
