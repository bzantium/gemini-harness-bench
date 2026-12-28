# Method

How the runs were set up. The results are in [results.md](results.md) and the open problems in
[known_issues.md](known_issues.md).

## Model and harnesses

- Model: `gemini-4-neon` at thinking level high, in every arm.
- Harnesses: Antigravity CLI (`agy` 1.6.4), Claude Code 2.1.358 and Codex CLI 0.180.0. Each was
  the latest release when the runs started.
- Claude Code and Codex reach Gemini through a local LiteLLM proxy (`bench/proxy/`). The proxy
  translates their API formats and logs every call. agy uses its own Google sign-in (plan quota)
  in every counted run, and its API-key route only for the request capture.
- Cost is always recomputed from token usage at the gemini-4-neon list price. A CLI's own cost
  figure is never used.

## Task sets

**Small tasks (E1, 18 tasks, 3 repeats per harness).** Each task has a hidden check command and
protected test files (`bench/tasks/*/task.json`). Upstream repos are rebuilt by
`bench/build_tasks.py`.

| Family | Tasks | Check |
|---|---|---|
| A. upstream bug fixes, issue text plus test name | mi_peekable_slice, mi_numeric_range, mi_replace_pad, humanize_intword_carry, tomlkit_dotted_newline, cachetools_ttl_backwards, attrs_disabled_nested | upstream test plus module suite |
| B. harder upstream fixes, issue text only | cachetools_iter_modify, click_show_envvar, tomlkit_inline_delete | upstream tests |
| C. multi-file refactor | refactor_cachetools_timed, refactor_mi_lookahead | hidden check script plus full suite |
| D. codebase Q&A, no edits | qa_click_missing, qa_cachetools_defaults, qa_humanize_size | answer patterns on the final reply; any tracked change fails |
| E. planted JAX bugs | jax_broadcast, jax_tracer_if, jax_prng_reuse | hidden tests |

Every upstream fix was checked before any agent run: unmodified it fails, with the reference fix it
passes. No task was chosen or dropped after seeing agent results.

**Terminal-Bench 4.1 (E5, 6 tasks, 3 repeats per harness).** These come from the CPU-only set:
html-js-filter, cargo-flight-dispatch, wal-recovery-ordering, session-window-debug,
interleaved-vigenere and mvcc-lsm-compaction. They were chosen before any counted run, for small
images, at most 8 GB of memory, no sidecars, and a spread of work.

## Metrics

- **Outcome:** pass (the check passes and no protected file changed), timeout or error. On
  Terminal-Bench, Harbor's separate verifier container scores the run.
- **Cost:** input, cached, output and reasoning tokens per call, priced at list price.
- **Common tool kinds,** so that counts compare across harnesses:
  - read: agy `read_file`, Claude `Read`, shell `cat`/`sed`/`head`;
  - search: `grep`/`rg`/`find` and the Glob or Grep tools;
  - edit: agy `edit_file`/`write_file`, Claude `Edit`/`Write`, Codex `apply_patch` or a shell write;
  - test, run and git;
  - task or plan tools;
  - subagent;
  - other.
- **Behaviour:** tool calls by kind, tools per model call, reads before the first edit, diff size,
  whether anything ran after the last edit, and how the run ended.

## Isolation

- Every run starts from a fresh workspace and a fresh config directory (`CLAUDE_CONFIG_DIR`,
  `CODEX_HOME`, or an empty HOME for agy).
- The agent's shell is sealed: `SHELL=/bin/bash`, an empty `ZDOTDIR`, `env -i`, and no API key in
  the environment. Codex also runs with `--disable shell_snapshot`.

## Deviations from the official Terminal-Bench protocol

E5 pass rates are not leaderboard numbers.

- **Harness binaries:** all three harnesses run through one custom Harbor agent
  (`bench/harbor_agent.py`). It uploads the pinned binaries above instead of Harbor's built-in
  agents, which install their own versions.
- **Limits:** every arm gets a hard 30-minute wall clock instead of 8 hours. The proxied arms also
  have a USD 6 spend cap per run. There is no turn limit, because only Claude Code has a turn flag.
- **Container setup:**
  - Each trial gets a fresh HOME at `/opt/ghb/home` for every arm.
  - Claude Code gets `IS_SANDBOX=1`, because containers run as root. Harbor's own Claude Code
    agent sets the same.
  - agy gets the host CA bundle through `SSL_CERT_FILE`, because some images ship none.
- **Network and auth:**
  - Claude Code and Codex reach the proxy through a relay bound to the docker0 interface
    (`bench/proxy/relay.py`).
  - agy runs on the plan quota from a copy of its sign-in token files only.
- **Image builds:** a local VPN shadowed Docker's default bridge during the run. Image builds were
  switched to host networking in Harbor's compose build file inside the venv, then reverted. The
  task files were not changed.

## Runs and their settings

Every counted run used thinking level high (agy `--model gemini-4-neon-high`, the other two
`gemini-4-neon` with high effort) and the commands recorded in each run's JSON (`cmd`).
All three repeats of an experiment share one tag, which is the folder name in `results/raw/`.

| Folder | Runs | Driver and settings | Time (KST) |
|---|---:|---|---|
| e1-2026-12-26 | 162 | `run_e1.py --rep {1,2,3} --tag e1-2026-12-26`: 18 tasks x 3 harnesses, 20-minute timeout | 2026-12-26 22:37 to 12-27 07:07 |
| e3-2026-12-27 | 9 | `run_e1.py --tasks noop`: one prompt, no tools ("Reply with the single word OK. Do not use any tools.") | 2026-12-27 07:08 |
| e4-env-2026-12-27 | 3 | `run_e1.py --tasks probe_env`: each harness reports the environment its shell sees | 2026-12-27 07:09 |
| e4-catalog-2026-12-27 | 18 | `run_e1.py --arms codex --tasks <6 tasks> --extra-env CODEX_CATALOG=bench/codex_catalog.json`: the default is the matching E1 Codex runs | 2026-12-27 07:16 to 08:14 |
| e5-2026-12-27 | 54 | `run_e5.py --rep {1,2,3}`: 6 Terminal-Bench 4.1.0 tasks x 3 harnesses, 30-minute timeout, USD 6 cap per proxied run | 2026-12-27 09:48 to 23:59 |

`dev/` holds the request-capture runs and `smoke/` the E1 smoke runs; no table counts them.
`results/env.tsv` lists every run's recorded commit, time, platform and versions.

## Provenance: recorded commits after the history rewrite

Each run JSON records the commit it ran from (`_meta.git_sha`, also in `results/env.tsv`). On
2026-12-28, before the repo went public, its history was rewritten: to remove the internal
working notes, to remove the owner's home path from the CLI streams (both spellings, `/home/...`
and Claude Code's dash-spelled folder names) and to drop unused cover drafts. The recorded commits therefore name the pre-rewrite history. They map to this
history as follows. A commit whose only changes were removed files no longer exists; its code is
that of the commit given. `-dirty` means the run also had uncommitted edits on top of that commit
(the drivers were edited between repeats; each run's `cmd` records what it ran).

| Recorded | Runs | Commit here |
|---|---|---|
| 54fc025 | smoke, e1-2026-12-26 (`-dirty`), e3-2026-12-27 (`-dirty`), e4-env-2026-12-27 (`-dirty`) | 9006831 |
| 7941266 | 2 of e4-catalog-2026-12-27 | ae8081d (the recorded commit only changed notes) |
| 5aa4c5d | 16 of e4-catalog-2026-12-27 | d2f4d4b |
| 8288da3 | dev (`-dirty`) | 15a3bb2 (the recorded commit only changed notes) |
| 00492aa | e5-2026-12-27 (`-dirty`; recorded at import) | d38f533 (the recorded commit only added cover drafts). The trials ran under the driver of 3bc81dc and 85856bd plus edits (repeats 1 and 2) and of b4d2e0a (repeat 3) |

## Request capture

The system prompt, tool and first-turn tables in `results/anatomy/capture/` come from one
mi_replace_pad run per harness (`results/raw/dev/capture-*.json`), same flags as E1. A second
LiteLLM proxy on 127.0.0.1:4001 ran with `BODY_DIR=.cache/proxy/bodies`, which makes
`bench/proxy/usage_log.py` write every full request body Claude Code and Codex sent. agy ran on its
API route (`AGY_BACKEND=api`), whose `/gemini` passthrough skips that logger, so a local TCP tap
(127.0.0.1:4002 to 4001) recorded its raw HTTP requests; `bench/proxy/relay.py` with `TAP_DIR` set
records the same format. `analysis/capture_extract.py` then wrote the redacted tables. The bodies
were deleted after the extract (they hold the full prompts and the workspace), so the extract is
run by hand and is not part of `run_all.sh`; rerunning it needs a new capture.

## Discarded attempts

Every counted run is kept, passed or failed. These attempts were deleted and rerun before they
counted, each for a reason outside the agent:

- e5 codex interleaved-vigenere r1, first attempt: the task image failed to build (a local VPN
  shadowed Docker's bridge; see the deviations above); no model call was made.
- e5 agy interleaved-vigenere r1, first attempt: cancelled when the driver was stopped mid-trial
  during the network incident, then rerun at the end of repeat 1.
- The first three request-capture runs: their workspace sat inside a parent git repo, and Claude
  Code loaded that repo's instructions and git status into its first turn. Rerun with workspaces
  outside any repo, like E1's.
- The E5 smoke runs that checked the Harbor agent wiring: three proxied ones (Claude Code and Codex,
  USD 2.2 at list price) and one agy run on its plan, all before the counted runs and not kept in
  `results/raw/smoke/` (which holds the E1 smoke runs).

`scripts/run_e5.py` deletes a Harbor job folder that has no verifier reward before it reruns that
trial; all 54 counted trials have a reward.
