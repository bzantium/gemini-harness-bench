"""Figures from results/*.tsv with plotkit: name.png and name-dark.png in docs/figures/.

    .venv/bin/python analysis/plots.py
"""
import csv
import os
import statistics as st

import plotkit as pk

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIG = os.path.join(ROOT, "docs", "figures")
ARMS = ["agy", "claude", "codex"]
LABEL = {"agy": "Antigravity CLI", "claude": "Claude Code", "codex": "Codex CLI"}
SHORT = {
    "mi_peekable_slice": "peekable slice", "mi_numeric_range": "numeric_range hash",
    "mi_replace_pad": "replace() padding", "humanize_intword_carry": "intword rounding",
    "tomlkit_dotted_newline": "dotted key newline", "cachetools_ttl_backwards": "TTL timer backwards",
    "attrs_disabled_nested": "nested disabled()", "cachetools_iter_modify": "iterate while modifying",
    "click_show_envvar": "show_envvar", "tomlkit_inline_delete": "inline table delete",
    "refactor_cachetools_timed": "move timed caches", "refactor_mi_lookahead": "move peekable/seekable",
    "qa_click_missing": "Q: missing option", "qa_cachetools_defaults": "Q: ttl_cache defaults",
    "qa_humanize_size": "Q: naturalsize", "jax_broadcast": "JAX broadcast",
    "jax_tracer_if": "JAX if under jit", "jax_prng_reuse": "JAX key reuse",
}


def tsv(name):
    with open(os.path.join(ROOT, "results", f"{name}.tsv")) as f:
        return list(csv.DictReader(f, delimiter="\t"))


def colors():
    t = pk.current()
    return {"agy": t.blue, "claude": t.orange, "codex": t.aqua}


def cost_by_task(size="blog"):
    """Median and min-max cost per task and arm, tasks ordered by family then median cost."""
    rows = tsv("runs")
    by = {}
    for r in rows:
        by.setdefault((r["task"], r["arm"]), []).append(float(r["cost"]))
    fam = {r["task"]: r["family"] for r in rows}
    tasks = sorted({r["task"] for r in rows}, key=lambda k: (fam[k], st.median(
        [st.median(by[(k, a)]) for a in ARMS])))
    t = pk.current()
    c = colors()
    fig, ax = pk.figure(size, height=7.2, title="The cheapest harness changes from task to task",
                        subtitle="Cost per run (USD at gemini-4-neon list price), median dot and min-max track over 3 repeats",
                        note="Source: results/runs.tsv", left=2.1)  # fmt: skip
    pk.style_axes(ax, None, "USD per run", grid="x", yfmt=None, xfmt="{:.1f}", baseline=False)
    pk.category_axis(ax, [f"{fam[k]}  {SHORT.get(k, k)}" for k in tasks], axis="y")
    ax.tick_params(axis="y", labelfontfamily=pk.SANS, labelcolor=t.ink, labelsize=pk.fs(9))
    for k, a in enumerate(ARMS):
        for i, task in enumerate(tasks):
            v = by.get((task, a))
            if v:
                pk.range_dot(ax, i + (k - 1) * 0.26, min(v), st.median(v), max(v), c[a])
    pk.legend(ax, [(LABEL[a], c[a]) for a in ARMS], kind="dot", loc="lower right")
    return fig


def tool_mix(size="blog"):
    """Tool calls by common kind, summed over all E1 runs per arm."""
    rows = tsv("runs")
    kinds = [(("n_read", "n_search"), "read or search"), (("n_edit",), "edit"), (("n_test",), "run tests"),
             (("n_run", "n_git", "n_task", "n_subagent", "n_other"), "other commands")]
    parts = []
    for a in ARMS:
        rs = [r for r in rows if r["arm"] == a]
        n = len({r["rep"] for r in rs}) or 1
        vals = []
        for cols, _ in kinds:
            vals.append(round(sum(int(r[c] or 0) for r in rs for c in cols) / n))
        parts.append(vals)
    t = pk.current()
    palette = [t.blue, t.orange, t.aqua, t.gray]
    fig, ax = pk.figure(size, height=3.8, title="Same model, different habits",
                        subtitle="Tool calls per repeat of the 18 tasks, by kind (shell commands classified by what they do)",
                        note="Source: results/runs.tsv", left=1.9, right=0.8, top=1.35, bottom=0.15)  # fmt: skip
    pk.bare_axes(ax)
    ax.set_xticks([])
    ax.set_ylim(len(ARMS) - 0.5, -0.5)
    ax.set_xlim(0, max(map(sum, parts)) * 1.12)
    ax.set_yticks(range(len(ARMS)), [LABEL[a] for a in ARMS], color=t.ink, fontsize=pk.fs(9.5))
    h = pk.bar_width(ax, 24, "y")
    for i, vals in enumerate(parts):
        spans = pk.stacked_bar(ax, i, vals, palette, h, horizontal=True)
        for (a0, b0), v, col in zip(spans, vals, palette):
            pk.label_inside(ax, f"{v}", a0, b0, i, col)
        pk.value_label(ax, f"{sum(vals)}", (sum(vals), i), 8, 0, ha="left", va="center", size=9.5)
    pk.legend(ax, [(name, col) for (_, name), col in zip(kinds, palette)], loc="lower left",
              bbox_to_anchor=(0, 1.0), ncol=4, fontsize=9)  # fmt: skip
    return fig


def long_thought(size="blog"):
    """Output tokens per model call in one run of session-window-debug (E5, repeat 1) per harness,
    with the call that hit an output cap marked."""
    rows = [r for r in csv.DictReader(open(os.path.join(ROOT, "results", "anatomy", "calls.tsv")), delimiter="\t")
            if r["exp"] == "E5" and r["task"] == "session-window-debug" and r["rep"] == "1"]
    t = pk.current()
    col = {"agy": t.blue, "claude": t.orange, "codex": t.aqua}
    ending = {"agy": "finished, passed", "claude": "cut at 32k, resumed; finished, failed a test",
              "codex": "cut at 65,536; run ended"}
    fig, axes = pk.figure(size, height=4.6, nrows=3, sharex=True, hspace=0.75,
                          title="The same long thought, three endings",
                          subtitle="Output tokens per model call on session-window-debug, repeat 1 (thinking included)",
                          note="Source: results/anatomy/calls.tsv", left=1.0, right=0.4, top=1.3, bottom=0.55)  # fmt: skip
    ymax = max(int(r["out"] or 0) for r in rows) * 1.15
    for ax, a in zip(axes, ARMS):
        rs = sorted((r for r in rows if r["harness"] == a), key=lambda r: int(r["idx"]))
        xs = [int(r["idx"]) + 1 for r in rs]
        ys = [int(r["out"] or 0) / 1000 for r in rs]
        pk.style_axes(ax)
        ax.bar(xs, ys, width=0.7, color=col[a])
        for r, x, y in zip(rs, xs, ys):
            if r["truncated"] == "True":
                ax.bar([x], [y], width=0.7, color=t.ink)
        ax.set_ylim(0, ymax / 1000)
        ax.set_ylabel("k tokens", fontsize=pk.fs(8.5), color=t.ink2)
        pk.panel_title(ax, f"{LABEL[a]}: {ending[a]}")
    axes[-1].set_xlabel("model call", fontsize=pk.fs(9), color=t.ink2)
    return fig


if __name__ == "__main__":
    out = []
    out.append(pk.render_both(cost_by_task, "cost_by_task", FIG,
                              alt="Cost per run for each of the 18 tasks and three harnesses; no harness is cheapest on every task."))
    out.append(pk.render_both(tool_mix, "tool_mix", FIG,
                              alt="Tool calls per repeat of the 18 tasks by kind for each harness."))
    out.append(pk.render_both(long_thought, "long_thought", FIG,
                              alt="On session-window-debug, each harness hit one very long model call; dark bars mark the call that hit an output cap."))
    for r in out:
        print(r.picture("docs/figures/"))
