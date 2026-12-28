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
