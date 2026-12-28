# One Gemini, three harnesses: Antigravity CLI, Claude Code and Codex CLI on gemini-4-neon

The model was fixed to `gemini-4-neon` at thinking level high, and three coding-agent harnesses
drove it on the same tasks: Antigravity CLI (`agy` 1.6.4), Claude Code 2.1.358 and Codex CLI
0.180.0. The first set was 18 easy Python and JAX repair tasks, 3 repeats each. The second was 6
Terminal-Bench 4.1.0 tasks, 3 repeats each.

- **What got solved:** the model decided. Every easy run passed, and on the hard tasks the harness
  explains 3% of pass/fail, within chance.
- **How, and at what cost:** the harness decided. It explains 37% of tool calls and 10% of cost per
  hard run.
- **Whether a run survived an unexpected response:** the loop policy decided. Codex ended 4 runs when
  Gemini thought past the output limit or tripped a safety filter. Claude Code and agy recovered from
  the same kinds of event.

The story is in [the blog post](https://bzantium.github.io/posts/gemini-harness-anatomy/). This
repo holds the tasks, the runners, every run's trace and the analysis. It is not a library.

## Results at a glance

<picture><source media="(prefers-color-scheme: dark)" srcset="docs/figures/long_thought-dark.png"><img alt="On session-window-debug each harness hit one very long model call: agy's passed without a cut, Claude Code's was cut at 32,000 tokens and retried, Codex's was cut at 65,536 and the run ended." src="docs/figures/long_thought.png"></picture>

Output tokens per model call in one run of a Terminal-Bench task per harness. The dark bars mark
the call that hit an output cap.

| | agy | Claude Code | Codex CLI |
|---|---:|---:|---:|
| Easy tasks passed (of 54) | 54 | 54 | 54 |
| Easy tasks, total cost at list price (USD) | 27.70 | 29.23 | 28.38 |
| Hard tasks passed (of 18) | 11 | 9 | 7 |
| Hard runs the harness ended | 0 | 0 | 4 |
| Tool calls per model call (hard) | 1.55 | 1.44 | 0.94 |

Every number, with the runs it came from, is in [docs/results.md](docs/results.md). The per-call and
per-run anatomy tables are in [results/anatomy/](results/anatomy/).

## What is here

- `bench/tasks/`: the 18 easy tasks. They were built from upstream bug-fix commits by
  `bench/build_tasks.py`, which checks that the unmodified code fails and the reference fix passes.
- `bench/agent_run.py`: runs one harness on one easy task in a fresh workspace, with a fresh config
  dir and a sealed shell.
- `bench/harbor_agent.py`: one [Harbor](https://github.com/harbor-framework/harbor) agent for all
  three harnesses. It uploads the pinned binaries into the Terminal-Bench task container and runs
  them with the same flags.
- `bench/proxy/`: the LiteLLM proxy config and usage logger that bridge Claude Code and Codex to
  the Gemini API. `relay.py` exposes the proxy on the docker0 bridge only.
- `scripts/run_e1.py`, `scripts/run_e5.py`: the experiment drivers, with spend, quota and disk guards.
- `analysis/`: `summary.py` (E1 tables), `anatomy.py` (E1 and E5 per-call and per-run anatomy),
  `variance.py` (the task, harness and noise decomposition), `capture_extract.py` (redacted
  request extracts), and `plots.py` and `cover.py`.
- `results/raw/`: run JSON, gzipped CLI streams, diffs, and Harbor's result and verifier records
  per trial.

## Reproduce

You need Linux with Docker, the three CLIs at the versions above, a Gemini API key and an
Antigravity sign-in. At the Gemini list price, E1 costs about USD 85 (agy priced the same, though it runs on its plan) and E5 about USD 70 for Claude Code and Codex.

```bash
git clone https://github.com/bzantium/gemini-harness-bench && cd gemini-harness-bench
uv sync
uv venv .cache/proxy-venv && uv pip install --python .cache/proxy-venv 'litellm[proxy]==1.115.1'
(cd bench/proxy && setsid ./run_proxy.sh &)          # 127.0.0.1:4000; reads GEMINI_API_KEY from ~/.zshrc
uv run python bench/build_tasks.py --check           # builds the easy tasks, checks fail-then-pass
for r in 1 2 3; do uv run python scripts/run_e1.py --rep $r --tag e1-$(date +%F); done  # 18 tasks x 3 harnesses
# hard tasks: Harbor in its own venv, the docker0 relay, then the driver
uv venv .cache/harbor-venv && uv pip install --python .cache/harbor-venv harbor==0.31.0
(setsid .cache/proxy-venv/bin/python bench/proxy/relay.py 172.17.0.1 4000 &)
for r in 1 2 3; do uv run python scripts/run_e5.py --rep $r; done
uv run python analysis/import_harbor.py e5-2026-12-27
uv run python analysis/anatomy.py && uv run python analysis/variance.py && uv run python analysis/plots.py
```

The task source for E5 is a sparse clone of
[harbor-framework/terminal-bench](https://github.com/harbor-framework/terminal-bench) at tag
v4.1.0, in `.cache/src/tb4`. [archive/research-post/journal.md](archive/research-post/journal.md) lists every deviation from the
official protocol (30-minute wall clock, our own Harbor agent, the CA bundle for agy). Run
`bash scripts/check_secrets.sh` before you publish anything.

## Known issues

See [docs/known_issues.md](docs/known_issues.md) and [docs/upstream.md](docs/upstream.md).

## References

- [The blog post](https://bzantium.github.io/posts/gemini-harness-anatomy/)
- [Terminal-Bench](https://github.com/harbor-framework/terminal-bench) (Apache-2.0) and [Harbor](https://github.com/harbor-framework/harbor)
- [LiteLLM](https://docs.litellm.ai/)
- Task sources (their own licenses, not vendored as code beyond the task snapshots): more-itertools, humanize, tomlkit, cachetools, attrs, click

## License

MIT
