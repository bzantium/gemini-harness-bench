# One Gemini, three harnesses: Antigravity CLI, Claude Code and Codex CLI on gemini-4-neon

Three coding-agent harnesses drove the same model, `gemini-4-neon` at thinking level high, on the
same tasks: Antigravity CLI (`agy` 1.6.4), Claude Code (2.1.358) and Codex CLI (0.180.0). The harness
barely changed which tasks got solved, but it changed how the model worked, what a run cost, and
whether a run survived a cut-off or a safety stop: Codex ended 4 of its 18 Terminal-Bench runs on
such events, where the other two recovered. The story is in
[the blog post](https://bzantium.github.io/posts/gemini-harness-anatomy/). This repo holds the
tasks, the runners, every run's trace and the analysis; it is not a library.

## Results at a glance

<picture><source media="(prefers-color-scheme: dark)" srcset="docs/figures/outcome_grid-dark.png"><img alt="Terminal-Bench runs per task and harness: agy passed 11 of 18, Claude Code 9, Codex 7; the cargo planner failed under every harness, and Codex's four harness-ended runs are on the stream processor and the cipher cracker." src="docs/figures/outcome_grid.png"></picture>

Every Terminal-Bench run, one mark each: filled = passed, ring = the fix failed the hidden tests,
cross = the harness ended the run. Six Terminal-Bench 4.1 tasks, three runs per harness, local
Docker on an x86-64 Linux desktop (WSL2).

| | agy | Claude Code | Codex CLI |
|---|---:|---:|---:|
| Small tasks passed (of 54) | **54** | **54** | **54** |
| Small tasks, total cost at list price (USD) | 27.70 | 29.23 | 28.38 |
| Terminal-Bench passed (of 18) | **11** | 9 | 7 |
| Terminal-Bench runs the harness ended | **0** | **0** | 4 |
| Tool calls per model call (Terminal-Bench) | 1.55 | 1.44 | 0.94 |

Bold marks the best value in a row where one is better; the cost gap is within noise (harness
p 0.45). Costs are at the gemini-4-neon list price: Claude Code and Codex from the proxy's per-call
token counts, agy (on its sign-in route) from the token counts it reports. Every number,
with the runs it came from, is in [docs/results.md](docs/results.md); the per-call and per-run
tables are in [results/anatomy/](results/anatomy/), and the setup in [docs/method.md](docs/method.md).

## Reproduce

**From the committed runs (CPU only, no key, no Docker, about a minute).** This rebuilds every
table and figure from `results/raw/` and should leave the checkout unchanged:

```bash
git clone https://github.com/bzantium/gemini-harness-bench && cd gemini-harness-bench
uv sync                                   # https://docs.astral.sh/uv/
bash scripts/run_all.sh                   # summary, E3/E4, anatomy, variance, figures
git status --short                        # prints nothing: the tables match the committed ones
uv run pytest -q                          # includes the same check in a fresh clone
```

**New runs.** You need Linux x86-64 with Docker, the three CLIs at the versions above (on PATH, or
set `GHB_AGY`, `GHB_CLAUDE`, `GHB_CODEX` to their paths), an exported `GEMINI_API_KEY` for the proxy,
and agy signed in to a Google account (its sign-in route). At list price, the small tasks cost about
USD 85 per full pass of three repeats and Terminal-Bench about USD 70 for Claude Code and Codex.

```bash
bash scripts/setup_task_venvs.sh                          # .cache/task-venvs/{py,jax}, pinned
uv venv .cache/proxy-venv && uv pip install --python .cache/proxy-venv 'litellm[proxy]==1.115.1'
export GEMINI_API_KEY=...                                 # read by the proxy only, never by an agent
(cd bench/proxy && setsid ./run_proxy.sh &)               # 127.0.0.1:4000
uv run python bench/build_tasks.py --check                # about 11 min; one unfixed baseline (cachetools_iter_modify) grows in memory until its 600 s timeout or a memory cap
T1=e1-$(date +%F); for r in 1 2 3; do uv run python scripts/run_e1.py --rep $r --tag $T1; done
uv run python analysis/archive_runs.py results/raw/$T1    # streams and diffs into the repo, redacted

# Terminal-Bench 4.1.0 through Harbor
git clone --filter=blob:limit=2m --sparse --branch v4.1.0 \
    https://github.com/harbor-framework/terminal-bench .cache/src/tb4
git -C .cache/src/tb4 sparse-checkout set tasks
uv venv .cache/harbor-venv && uv pip install --python .cache/harbor-venv harbor==0.31.0
(setsid .cache/proxy-venv/bin/python bench/proxy/relay.py 172.17.0.1 4000 &)   # proxy on docker0
T5=e5-$(date +%F); for r in 1 2 3; do uv run python scripts/run_e5.py --rep $r --tag $T5; done
uv run python analysis/import_harbor.py $T5
uv run python analysis/extract_proxy_log.py               # per-call metadata into results/raw/proxy
E1=results/raw/$T1 E5=results/raw/$T5 bash scripts/run_all.sh
```

[docs/method.md](docs/method.md) lists every deviation from the official Terminal-Bench protocol
(30-minute wall clock, one custom Harbor agent, the CA bundle for agy). Run
`bash scripts/check_secrets.sh` before you publish anything.

## Layout

- `bench/tasks/`: the 18 graded small tasks plus the no-op and probe tasks. `bench/build_tasks.py`
  builds the 15 upstream-based ones and checks fail-then-pass for the 10 bug fixes.
- `bench/agent_run.py` (small tasks) and `bench/harbor_agent.py` (Terminal-Bench): run one harness
  on one task with a fresh config dir and a sealed shell. `bench/clis.py` finds the CLIs.
- `bench/proxy/`: the LiteLLM config, the per-call metadata logger, and the docker0 relay.
- `scripts/`: the experiment drivers (`run_e1.py`, `run_e5.py`), `run_all.sh`, `setup_task_venvs.sh`,
  `check_secrets.sh`.
- `analysis/`: `summary.py` (small-task tables), `side_experiments.py` (no-op prompt, Codex catalog),
  `anatomy.py` (per-call and per-run anatomy), `variance.py`, `plots.py`, and the importers that
  redact the home path (`redact.py`, `archive_runs.py`, `import_harbor.py`, `extract_proxy_log.py`).
- `results/raw/`: run JSON, gzipped CLI streams, diffs, Harbor's verifier records, and the proxy's
  per-call metadata.

## Known issues

See [docs/known_issues.md](docs/known_issues.md) and [docs/upstream.md](docs/upstream.md).

## Acknowledgments

Built on [Harbor](https://github.com/harbor-framework/harbor) and
[Terminal-Bench](https://github.com/harbor-framework/terminal-bench), with
[LiteLLM](https://docs.litellm.ai/) as the bridge to the Gemini API and
[plotkit](https://github.com/bzantium/plotkit) for the figures.

## References

- [The blog post](https://bzantium.github.io/posts/gemini-harness-anatomy/)
- [Terminal-Bench](https://github.com/harbor-framework/terminal-bench) (Apache-2.0) and [Harbor](https://github.com/harbor-framework/harbor)
- [LiteLLM](https://docs.litellm.ai/)
- Task sources, under their own licenses, cloned at pinned commits by `bench/build_tasks.py` and
  not vendored: more-itertools, humanize, tomlkit, cachetools, attrs, click

## License

MIT
