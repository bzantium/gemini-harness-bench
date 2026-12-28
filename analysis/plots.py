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
                          subtitle="Output tokens per model call, stream-processor task, run 1; hatched = cut at the output limit",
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
                ax.bar([x], [y], width=0.7, color=col[a], edgecolor=t.ink, linewidth=1.6, hatch="////")
        ax.set_ylim(0, ymax / 1000)
        ax.set_ylabel("k tokens", fontsize=pk.fs(8.5), color=t.ink2)
        pk.panel_title(ax, f"{LABEL[a]}: {ending[a]}")
    axes[-1].set_xlabel("model call", fontsize=pk.fs(9), color=t.ink2)
    return fig



TB_TASKS = [("html-js-filter", "XSS filter"), ("cargo-flight-dispatch", "cargo flight planner"),
            ("wal-recovery-ordering", "write-ahead-log recovery"), ("session-window-debug", "stream processor"),
            ("interleaved-vigenere", "cipher cracker"), ("mvcc-lsm-compaction", "LSM tree (C++)")]


def anat(name):
    with open(os.path.join(ROOT, "results", "anatomy", f"{name}.tsv")) as f:
        return list(csv.DictReader(f, delimiter="\t"))


def outcome_grid(size="blog"):
    """Every Terminal-Bench trial as one mark: filled = passed, ring = the model's fix failed the
    hidden tests, cross = the harness ended the run."""
    runs = {(r["task"], r["harness"], r["rep"]): r for r in anat("runs") if r["exp"] == "E5"}
    harness_end = {(r["task"], r["harness"], r["rep"]) for r in anat("e5_failures") if r["owner"] == "harness"}
    t = pk.current()
    c = colors()
    fig, ax = pk.figure(size, height=5.4, title="Which runs passed, and who ended the ones that didn't",
                        subtitle="Terminal-Bench 4.1, six tasks, three runs per harness; one mark per run",
                        note="Source: results/anatomy/runs.tsv, e5_failures.tsv", left=2.4, right=0.4,
                        top=1.55, bottom=0.6)  # fmt: skip
    pk.bare_axes(ax)
    ax.set_xlim(-0.6, 2.6)
    ax.set_ylim(len(TB_TASKS) - 0.4, -0.75)
    ax.set_yticks(range(len(TB_TASKS)), [n for _, n in TB_TASKS], color=t.ink, fontsize=pk.fs(10))
    ax.set_xticks([])
    totals = {}
    for j, a in enumerate(ARMS):
        ax.text(j, -0.62, LABEL[a], ha="center", va="center", fontsize=pk.fs(10), color=t.ink, weight="bold")
        for i, (task, _) in enumerate(TB_TASKS):
            for k, rep in enumerate("123"):
                x = j + (k - 1) * 0.22
                key = (task, a, rep)
                if key in harness_end:
                    ax.scatter([x], [i], marker="x", s=pk.fs(9) ** 2 * 1.6, color=t.ink, linewidths=2.2, zorder=5)
                elif float(runs[key]["reward"]) >= 1:
                    totals[a] = totals.get(a, 0) + 1
                    ax.scatter([x], [i], s=pk.fs(10) ** 2 * 1.7, color=c[a], edgecolors=c[a], linewidths=1.5, zorder=5)
                else:
                    ax.scatter([x], [i], s=pk.fs(10) ** 2 * 1.7, facecolors="none", edgecolors=c[a], linewidths=1.8, zorder=5)
        ax.text(j, len(TB_TASKS) - 0.45, f"{totals.get(a, 0)} of 18 passed", ha="center", va="top",
                fontsize=pk.fs(9.5), color=t.ink2, fontfamily=pk.MONO)  # fmt: skip
    for i in range(len(TB_TASKS)):
        ax.axhline(i + 0.5, color=t.grid, lw=0.8, zorder=1)
    from matplotlib.lines import Line2D
    handles = [Line2D([], [], marker="o", ls="", color=t.ink2, markersize=9, label="passed"),
               Line2D([], [], marker="o", ls="", markerfacecolor="none", markeredgecolor=t.ink2, markersize=9,
                      markeredgewidth=1.6, label="fix failed the hidden tests"),
               Line2D([], [], marker="x", ls="", color=t.ink, markersize=9, markeredgewidth=2, label="harness ended the run")]
    leg = ax.legend(handles=handles, loc="lower left", bbox_to_anchor=(0, 1.02), ncol=3, frameon=False,
                    fontsize=pk.fs(9), handletextpad=0.4, columnspacing=1.6)  # fmt: skip
    for txt in leg.get_texts():
        txt.set_color(t.ink)
    return fig


def harness_share(size="blog"):
    """Share of the variation in each measure explained by task, harness, their interaction, and
    repeats (two-way sum of squares; costs and counts on a log scale)."""
    v = {(r["exp"], r["metric"]): r for r in anat("variance")}
    rows = [("E5", "reward", "pass or fail"), ("E5", "cost_usd_list (log)", "cost per run"),
            ("E5", "n_tool_calls (log)", "tool calls per run"), ("E1", "cost_usd_list (log)", "cost per run"),
            ("E1", "tools_per_call", "tools per model call")]
    t = pk.current()
    parts = [("task", t.ink2, 0.55), ("harness", t.blue, 1.0), ("task x harness", t.gray, 0.45), ("repeats", t.grid, 1.0)]
    fig, ax = pk.figure(size, height=4.4, title="The harness changed how runs worked, not whether they passed",
                        subtitle="Share of run-to-run variation explained by each factor; p from 2,000 label shuffles within task",
                        note="Source: results/anatomy/variance.tsv", left=2.6, right=1.5, top=1.5, bottom=0.55)  # fmt: skip
    pk.bare_axes(ax)
    ys = [0, 1, 2, 3.4, 4.4]
    ax.set_ylim(4.95, -1.0)
    ax.set_xlim(0, 1)
    ax.set_xticks([])
    ax.set_yticks(ys, [n for *_, n in rows], color=t.ink, fontsize=pk.fs(10))
    ax.text(-0.01, -0.62, "Terminal-Bench", ha="right", va="center", fontsize=pk.fs(9), color=t.ink2, transform=ax.get_yaxis_transform())
    ax.text(-0.01, 2.78, "18 small tasks", ha="right", va="center", fontsize=pk.fs(9), color=t.ink2, transform=ax.get_yaxis_transform())
    for y, (exp, metric, _) in zip(ys, rows):
        r = v[(exp, metric)]
        vals = [float(r["task"]), float(r["harness"]), float(r["task_x_harness"]), float(r["repeat_noise"])]
        tot = sum(vals)
        x0 = 0.0
        for (name, col, al), val in zip(parts, vals):
            w = val / tot
            ax.barh(y, w, left=x0, height=0.62, color=col, alpha=al, edgecolor=t.bg, linewidth=1.5)
            if name == "harness":
                lab = f"{val:.0%}"
                if w > 0.07:
                    ax.text(x0 + w / 2, y, lab, ha="center", va="center", fontsize=pk.fs(9.5), color=t.on_fill, fontfamily=pk.MONO, weight="bold")
            x0 += w
        p = float(r["harness_p"])
        ptxt = "p < 0.001" if p < 0.001 else f"p = {p:.3f}" if p < 0.01 else f"p = {p:.2f}"
        hs = float(r["harness"])
        lead = f"harness {hs:.0%}, " if hs / tot <= 0.07 else ""
        ax.text(1.02, y, lead + ptxt, ha="left", va="center", fontsize=pk.fs(8.5), color=t.ink2, fontfamily=pk.MONO, transform=ax.get_yaxis_transform())
    pk.legend(ax, [(n, col, {"alpha": al}) for n, col, al in parts], loc="lower left", bbox_to_anchor=(0, 1.0), ncol=4, fontsize=9)
    return fig


def _box(ax, x, y, w, h, text, fill, t, *, alpha=1.0, size=8.6, ink=None):
    pk.tile(ax, x, y, w, h, fill, alpha=alpha)
    ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=pk.fs(size), color=ink or pk.text_on(fill),
            linespacing=1.25, zorder=6)  # fmt: skip


def _arrow(ax, x0, y0, x1, y1, t):
    ax.annotate("", xy=(x1, y1), xytext=(x0, y0), arrowprops=dict(arrowstyle="-|>", color=t.ink2, lw=1.2,
                shrinkA=0, shrinkB=0, mutation_scale=11), zorder=4)  # fmt: skip


def loop_policy(size="blog"):
    """What each harness's loop did when Gemini's response came back cut off or blocked, as read
    from the run streams (results/anatomy/loop_events.tsv)."""
    t = pk.current()
    c = colors()
    fig, ax = pk.canvas("wide", height=4.7, title="Same event, three loop policies",
                        subtitle="What each harness did when Gemini's response came back cut off (output limit) or blocked (safety filter)",
                        bottom=0.35)  # fmt: skip
    ax.set_ylim(-0.4, 10.4)
    lanes = [
        ("agy", "Antigravity CLI", [("step failed,\ncause not shown", "retry the step")], "run continues", False),
        ("claude", "Claude Code", [("cut off", "drop it, tell the model the limit was hit,\nretry with a 128k budget"),
                                   ("blocked", "tell the model it was a safety stop,\nnot an error; don't repeat it")],
         "run continues", False),
        ("codex", "Codex CLI", [("cut off", "fail the turn at once"), ("blocked", "treat as a dropped stream, resend the\nsame request up to 5x; end if all blocked")],
         "run usually ends", True),
    ]
    ys = [7.2, 3.9, 0.6]
    hh = 2.6
    for (a, name, branches, end, bad), y in zip(lanes, ys):
        pk.tile(ax, 0.5, y, 13.5, hh, c[a])
        ax.text(7.25, y + hh / 2, name, ha="center", va="center", fontsize=pk.fs(10.5), color=pk.text_on(c[a]), weight="bold", zorder=6)
        n = len(branches)
        bh = (hh - 0.3 * (n - 1)) / n
        for k, (ev, act) in enumerate(branches):
            by = y + hh - (k + 1) * bh - k * 0.3
            _arrow(ax, 14.0, y + hh / 2, 17.5, by + bh / 2, t)
            _box(ax, 17.5, by, 13, bh, ev, t.grid, t, ink=t.ink, size=8.8)
            _arrow(ax, 30.5, by + bh / 2, 34.0, by + bh / 2, t)
            _box(ax, 34.0, by, 33, bh, act, t.gray, t, alpha=0.35, ink=t.ink, size=8.6)
            _arrow(ax, 67.0, by + bh / 2, 72.5, y + hh / 2, t)
        endfill = t.ink if bad else t.bg
        pk.tile(ax, 72.5, y + 0.35, 20, hh - 0.7, endfill)
        if not bad:
            pk.tile(ax, 72.5, y + 0.35, 20, hh - 0.7, t.ink2, hatch=None, alpha=0.12)
        ax.text(82.5, y + hh / 2, end, ha="center", va="center", fontsize=pk.fs(10), color=t.bg if bad else t.ink, weight="bold", zorder=6)
    return fig


def work_timeline(size="blog"):
    """Every model call in one passing run per harness on the same task (write-ahead-log recovery,
    repeat 2): one block per call in order, color = phase, number = tool calls it asked for."""
    rows = [r for r in anat("calls") if r["exp"] == "E5" and r["task"] == "wal-recovery-ordering" and r["rep"] == "2"]
    t = pk.current()
    ph = {"explore": (t.seq[2], "read and search"), "edit_loop": (t.seq[4], "edit and test"),
          "verify": (t.seq[6], "check after the last edit"), "final": (t.gray, "final answer"),
          "no_tool": (t.gray, "final answer")}
    fig, ax = pk.figure(size, height=4.4, title="Same task, three working styles",
                        subtitle="Each block is one model call, in order, on a write-ahead-log task all three passed; the number is how many tools it called",
                        note="Source: results/anatomy/calls.tsv (Terminal-Bench, wal-recovery-ordering, run 2)",
                        left=1.9, right=0.5, top=1.55, bottom=0.75)  # fmt: skip
    pk.bare_axes(ax)
    order = ["agy", "claude", "codex"]
    Y = [0, 1.3, 2.6]
    ax.set_ylim(3.25, -0.55)
    ax.set_yticks(Y, [LABEL[a] for a in order], color=t.ink, fontsize=pk.fs(10))
    ax.set_xticks([])
    nmax = 0
    for i, a in zip(Y, order):
        rs = sorted((r for r in rows if r["harness"] == a), key=lambda r: int(r["idx"]))
        nmax = max(nmax, len(rs))
        for k, r in enumerate(rs):
            col, _ = ph.get(r["phase"], (t.gray, ""))
            n = int(r["tools_emitted"] or 0)
            if r["phase"] == "no_tool" and r["truncated"] == "True":
                ax.barh(i, 0.9, left=k + 0.05, height=0.62, color="none", edgecolor=t.ink2, hatch="////", linewidth=0.8)
                ax.text(k + 0.5, i + 0.42, "cut at 32k,\nthrown away", ha="center", va="top", fontsize=pk.fs(7.5), color=t.ink2)
                continue
            ax.barh(i, 0.9, left=k + 0.05, height=0.62, color=col)
            if n:
                ax.text(k + 0.5, i, str(n), ha="center", va="center", fontsize=pk.fs(10 if n > 1 else 8.5),
                        color=pk.text_on(col), fontfamily=pk.MONO, weight="bold" if n > 1 else "normal")  # fmt: skip
    ax.set_xlim(0, nmax + 0.2)
    ax.text(0.05, 3.05, "first call", ha="left", va="center", fontsize=pk.fs(8.5), color=t.ink2)
    ax.annotate("", xy=(2.9, 3.05), xytext=(1.25, 3.05),
                arrowprops=dict(arrowstyle="-|>", color=t.ink2, lw=1, mutation_scale=9))  # fmt: skip
    pk.legend(ax, [(ph[k][1], ph[k][0]) for k in ("explore", "edit_loop", "verify", "final")], loc="lower left",
              bbox_to_anchor=(0, 1.0), ncol=4, fontsize=9)  # fmt: skip
    return fig


if __name__ == "__main__":
    out = []
    out.append(pk.render_both(cost_by_task, "cost_by_task", FIG,
                              alt="Cost per run for each of the 18 tasks and three harnesses; no harness is cheapest on every task."))
    out.append(pk.render_both(tool_mix, "tool_mix", FIG,
                              alt="Tool calls per repeat of the 18 tasks by kind for each harness."))
    out.append(pk.render_both(long_thought, "long_thought", FIG,
                              alt="On session-window-debug, each harness hit one very long model call; dark bars mark the call that hit an output cap."))
    out.append(pk.render_both(outcome_grid, "outcome_grid", FIG,
                              alt="Terminal-Bench runs per task and harness: the cargo planner failed under every harness; Codex's four harness-ended runs are on the stream processor and the cipher."))
    out.append(pk.render_both(harness_share, "harness_share", FIG,
                              alt="The harness explains 3% of pass or fail on Terminal-Bench, 10% of cost and 37% of tool calls; on the small tasks 0% of cost and 28% of tools per call."))
    out.append(pk.render_both(loop_policy, "loop_policy", FIG,
                              alt="When a response came back cut off or blocked, Codex failed the turn or resent the same request, and the run usually ended; Claude Code told the model and retried; agy retried silently."))
    out.append(pk.render_both(work_timeline, "work_timeline", FIG,
                              alt="On the same task agy and Claude Code asked for 10 to 15 file reads in one call and edited after three or four calls; Codex ran one command per call and spent seven calls reading before its first edit."))
    for r in out:
        print(r.picture("docs/figures/"))
