"""Figures from results/*.tsv with plotkit: name.png and name-dark.png in docs/figures/.

    .venv/bin/python analysis/plots.py
"""
from pathlib import Path
import csv
import os
import statistics as st
import sys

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


def _rows(path):
    if not os.path.exists(path):
        sys.exit(f"missing input {os.path.relpath(path, ROOT)}: run analysis/summary.py and analysis/anatomy.py first")
    with open(path) as f:
        rows = list(csv.DictReader(f, delimiter="\t"))
    if not rows:
        sys.exit(f"empty input {os.path.relpath(path, ROOT)}")
    return rows


class Skip(Exception):
    """A showcase figure whose run is not in the data (e.g. a rerun with other tasks or repeats)."""


def tsv(name):
    return _rows(os.path.join(ROOT, "results", f"{name}.tsv"))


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
    fig, ax = pk.figure(size, height=7.2, title="",
                        left=2.1)  # fmt: skip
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
    fig, ax = pk.figure(size, height=3.8, title="",
                        left=1.9, right=0.8, top=1.35, bottom=0.15)  # fmt: skip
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
    rows = [r for r in anat("calls") if r["exp"] == "E5" and r["task"] == "session-window-debug" and r["rep"] == "1"]
    if not rows:
        raise Skip("no E5 session-window-debug repeat 1 calls in results/anatomy/calls.tsv")
    t = pk.current()
    col = {"agy": t.blue, "claude": t.orange, "codex": t.aqua}
    ending = {"agy": "finished, passed", "claude": "cut at 32k, resumed; finished, failed a test",
              "codex": "cut at 65,536; run ended"}
    fig, axes = pk.figure(size, height=4.6, nrows=3, sharex=True, hspace=0.75,
                          title="",
                          left=1.0, right=0.4, top=1.3, bottom=0.55)  # fmt: skip
    ymax = max(int(r["out"] or 0) for r in rows) * 1.2
    called = [int(r["idx"]) + 1 for r in rows if int(r["out"] or 0) > 500]
    xmin, xmax = min(called), max(called)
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
        for cap, name in ((32.0, "Claude Code cap, 32k"), (65.536, "Codex cap, 65,536")):
            ax.axhline(cap, color=t.ink2, lw=1, ls=(0, (4, 3)), zorder=1)
            if a == ARMS[0]:
                ax.text(xmax + 0.45, cap, name, ha="right", va="bottom", fontsize=pk.fs(7.5), color=t.ink2)
        if ys:
            k = max(range(len(ys)), key=lambda i: ys[i])
            ax.text(xs[k], ys[k] + ymax / 1000 * 0.03, f"{ys[k]:.1f}k", ha="center", va="bottom",
                    fontsize=pk.fs(8.5), color=t.ink, fontfamily=pk.MONO)  # fmt: skip
        ax.set_ylabel("k tokens", fontsize=pk.fs(8.5), color=t.ink2)
        pk.panel_title(ax, f"{LABEL[a]}: {ending[a]}")
    axes[0].set_xlim(xmin - 0.6, xmax + 0.6)
    axes[0].text(1.0, 1.32, "hatched bar: the call hit an output cap", transform=axes[0].transAxes, ha="right",
                 va="bottom", fontsize=pk.fs(8.5), color=t.ink2)  # fmt: skip
    axes[-1].set_xlabel("model call", fontsize=pk.fs(9), color=t.ink2)
    return fig



TB_TASKS = [("html-js-filter", "XSS filter"), ("cargo-flight-dispatch", "cargo flight planner"),
            ("wal-recovery-ordering", "write-ahead-log recovery"), ("session-window-debug", "stream processor"),
            ("interleaved-vigenere", "cipher cracker"), ("mvcc-lsm-compaction", "LSM tree (C++)")]


def anat(name):
    return _rows(os.path.join(ROOT, "results", "anatomy", f"{name}.tsv"))


def outcome_grid(size="blog"):
    """Every Terminal-Bench trial as one mark: filled = passed, ring = the model's fix failed the
    hidden tests, cross = the harness ended the run."""
    runs = {(r["task"], r["harness"], r["rep"]): r for r in anat("runs") if r["exp"] == "E5"}
    harness_end = {(r["task"], r["harness"], r["rep"]) for r in anat("e5_failures") if r["owner"] == "harness"}
    t = pk.current()
    c = colors()
    fig, ax = pk.figure(size, height=5.4, title="",
                        left=2.4, right=0.4,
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
    parts = [("harness", t.blue, 1.0), ("everything else: task, task x harness, repeats", t.gray, 0.35)]
    fig, ax = pk.figure(size, height=4.4, title="",
                        left=2.6, right=1.5, top=1.5, bottom=0.55)  # fmt: skip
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
        rest = float(r["task"]) + float(r["task_x_harness"]) + float(r["repeat_noise"])
        vals = [float(r["harness"]), rest]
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
    pk.legend(ax, [(n, col, {"alpha": al}) for n, col, al in parts], loc="lower left", bbox_to_anchor=(0, 1.0), ncol=2, fontsize=9)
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
    fig, ax = pk.canvas("wide", height=4.7, title="",
                        bottom=0.35)  # fmt: skip
    ax.set_ylim(-0.4, 10.4)
    lanes = [
        ("agy", "Antigravity CLI", [("step failed", "retry the step; the user sees no reason\n(on the API-key route agy tells the\nmodel why, with retries left)")], "run continues", False),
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
    if not rows:
        raise Skip("no E5 wal-recovery-ordering repeat 2 calls in results/anatomy/calls.tsv")
    t = pk.current()
    ph = {"explore": (t.seq[2], "read and search"), "edit_loop": (t.seq[4], "edit and test"),
          "verify": (t.ink, "check after the last edit"), "final": (t.gray, "final answer"),
          "no_tool": (t.gray, "final answer")}
    fig, ax = pk.figure(size, height=4.4, title="",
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
    ax.text(nmax + 0.15, 3.05, "number in a block = tool calls that model call asked for", ha="right", va="center",
            fontsize=pk.fs(8.5), color=t.ink2)  # fmt: skip
    ax.annotate("", xy=(2.9, 3.05), xytext=(1.25, 3.05),
                arrowprops=dict(arrowstyle="-|>", color=t.ink2, lw=1, mutation_scale=9))  # fmt: skip
    pk.legend(ax, [(ph[k][1], ph[k][0]) for k in ("explore", "edit_loop", "verify", "final")], loc="lower left",
              bbox_to_anchor=(0, 1.0), ncol=4, fontsize=9)  # fmt: skip
    return fig



def _trim_top(folder, margin=24):
    """Figures carry no title or source line (owner's rule): crop the empty bands plotkit leaves."""
    from PIL import Image, ImageChops
    for f in sorted(Path(folder).glob("*.png")):
        if f.name.startswith("cover"):
            continue
        im = Image.open(f)
        rgb = im.convert("RGB")
        bg = Image.new("RGB", rgb.size, rgb.getpixel((rgb.width - 1, 0)))
        box = ImageChops.difference(rgb, bg).getbbox()
        if box:
            top = max(0, box[1] - margin)
            bottom = min(im.height, box[3] + margin)
            if top > 0 or bottom < im.height:
                im.crop((0, top, im.width, bottom)).save(f)


if __name__ == "__main__":
    # long_thought and work_timeline show specific runs of e5-2026-12-27, and their labels describe
    # what happened in those runs; on other data they are skipped with a warning, the rest still draw.
    figs = [
        (cost_by_task, "Cost per run for each of the 18 tasks and three harnesses; no harness is cheapest on every task."),
        (tool_mix, "Tool calls per repeat of the 18 tasks by kind for each harness."),
        (long_thought, "On session-window-debug, each harness made one very long model call: agy's reached about 77k tokens, above Codex's 65,536 cap and Claude Code's 32k cap; Claude Code's was cut at 32k and Codex's at 65,536."),
        (outcome_grid, "Terminal-Bench runs per task and harness: the cargo planner failed under every harness; Codex's four harness-ended runs are on the stream processor and the cipher."),
        (harness_share, "Share of the variation explained by the harness: 3% of pass or fail on Terminal-Bench, 10% of cost and 37% of tool calls; on the small tasks 0% of cost and 28% of tools per call. The rest is task, task by harness, and repeats."),
        (loop_policy, "When a response came back cut off or blocked, Codex failed the turn or resent the same request, and the run usually ended; Claude Code told the model and retried; agy retried the step without showing the user a reason (on the API-key route it tells the model why, with retries left)."),
        (work_timeline, "On the same task agy and Claude Code asked for 10 to 15 file reads in one call and edited after three or four calls; Codex ran one command per call and spent seven calls reading before its first edit."),
    ]
    out = []
    for fn, alt in figs:
        try:
            out.append(pk.render_both(fn, fn.__name__, FIG, alt=alt))
        except Skip as e:
            print(f"skipped {fn.__name__}: {e}", file=sys.stderr)
    _trim_top(FIG)
    for r in out:
        print(r.picture("docs/figures/"))
