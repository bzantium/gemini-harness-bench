# Probes (2026-12-26, before Gate A)

Versions: Antigravity CLI `agy` 1.6.4, Claude Code 2.1.358, Codex CLI 0.180.0 (upgraded from 0.167.0
during the probes; the only 0.167.0 check was a strings scan, redone on 0.180.0), LiteLLM 1.115.1,
model `gemini-4-neon` on the Gemini API. Every run row is in `probe_summary.tsv` (built by
`summarize.py` from `raw*/`); cost is recomputed from per-call usage at the list price
(USD per 1M tokens: input 3.00, cached input 0.15, output incl. thinking 15.00), which matches
LiteLLM's own cost figure to the cent (USD 3.02 over the first 125 proxied calls).

## API and wiring

| probe | command or file | result |
|---|---|---|
| models on the API | `GET v1beta/models` | `gemini-4-neon`, `-carbon`, `-hydrogen`, `-argon`, `gemini-helium` (+ `gemini-4-helium`); neon: 1M input, 65,536 output, thinking |
| native call, thinking low/high | `api_smoke.py` -> `api_smoke.txt` | 200; 39 input, 2 output, 26 thinking tokens either way on "pong" |
| OpenAI-compatible chat + tool | `api_smoke.txt` | 200; tool call returned, with `extra_content.google.thought_signature` |
| OpenAI Responses API | `api_smoke.txt` | **404**: Gemini serves no `/openai/responses` |
| Codex wire API | strings in the 0.167.0 and 0.180.0 binaries | `wire_api = "chat" is no longer supported`; Codex needs Responses, so it goes through LiteLLM's Responses bridge |
| Claude Code | `ANTHROPIC_BASE_URL` -> LiteLLM `/v1/messages` | works; tool calls and multi-turn thought signatures survive (0 proxy errors in all runs) |
| agy on the API | `--settings '{"modelProvider":"gemini"}'`, `GOOGLE_GEMINI_BASE_URL` -> LiteLLM `/gemini` passthrough | works; plan quota unchanged after it (`agy_usage_after1.json` vs `agy_usage_after_api.json`); agy only holds the local proxy key |
| reasoning level reaching the model | proxy log fields | agy sends `thinkingLevel: HIGH` natively; Claude Code sends `thinking: adaptive` + `output_config.effort` (from `CLAUDE_CODE_EFFORT_LEVEL`), Codex `reasoning.effort`; LiteLLM maps `high` -> `thinkingLevel: high` (`vertex_and_google_ai_studio_gemini.py`, `_map_reasoning_effort_to_thinking_level`). A `low` run sent `low` |

## Bridge fidelity (what LiteLLM actually sends to Gemini)

`bridge_fidelity.jsonl`: one line per outgoing Gemini request on `jax_broadcast` (runs
`probe-bridge-*`), logged in the proxy's pre-call hook (settings and counts only).

| route | thinkingConfig sent | max output tokens | function declarations | system chars | thought signatures returned |
|---|---|---|---:|---:|---|
| agy -> `/gemini` passthrough | `thinkingLevel: HIGH`, includeThoughts | 65,536 | 15 | 15,415 | on the first function call of every model turn |
| Claude Code -> `/v1/messages` | `thinkingLevel: high`, includeThoughts | 32,000 | 12 | 7,077 | same (turn 1 had two parallel calls, one signature, as the Gemini docs specify) |
| Codex -> `/v1/responses` | `thinkingLevel: high`, includeThoughts | not set | 13 | 18,525 | on every function call |

So the bridges carry the reasoning level and the signatures; what differs is the output cap and
the prompt and tool schemas each harness ships. The same hook runs on every E1 call (check C3).

## Each harness on the same tasks (one run each)

| task | agy (API) | Claude Code | Codex | file |
|---|---|---|---|---|
| `probe_median` (1-line bug, 2 tests) | pass, 37 s, USD 0.09, 7 tool calls | pass, 26 s, USD 0.09, 6 | pass, 19 to 51 s, USD 0.06 to 0.07 (all pre-fix env) | `probe_summary.tsv` |
| `jax_broadcast` (silent (N,1)-(N,) broadcast in a JAX MLP loss) | pass, 41 s, USD 0.09, 5 | pass, 43 s, USD 0.11, 6 | pass, 50 s, USD 0.12 (pre-fix env) | same; all three wrote `.squeeze(-1)` |
| `mi_peekable_slice` (more-itertools e6ce1b0, real upstream fix, 5,689-line file) | pass, 212 s, USD 0.46, 17 tool calls, **3-line diff** | pass, 267 s, USD 0.70, 16, **25-line diff** | pass, 190 s, USD 0.56, 12, **1-line diff** | same |

Per-call request shape (first call of `probe_median`, proxy log): agy 15 function declarations,
system instruction 14,883 chars, 11,530 input tokens; Claude Code 12 tools, 7,292-char system
prompt, 11,541 input tokens; Codex 8 tools, 8,146 input tokens. Gemini implicit caching works for
all three (51,105 of 74,881 input tokens cached on agy's `probe_median` run).

Behavior already visible in one run each: agy pushed the long test run into a background task and
polled it with `manage_task`; Codex wrapped the new test in `timeout 5` before running it (the
unfixed slice hangs on `count()`); Claude Code wrote a 25-line rework where Codex changed one line.

## Findings that change the setup

| finding | evidence | what changed |
|---|---|---|
| Codex with an unknown model uses fallback metadata: **no `apply_patch` tool**, edits go through the shell | stream warning "Model metadata for `gemini-4-neon` not found"; proxy `tool_names` | added `bench/codex_catalog.json` (a Gemini entry; only `freeform` apply_patch is accepted in 0.180); with it Codex offers and uses `apply_patch` (`probe-catalog` run) |
| **Codex's command shell saw the owner's real `GEMINI_API_KEY`** (shell snapshot / login shell picks up the owner's zsh environment); value never printed or stored (grep of runs and repo: 0 files) | `probe_env` task: `printenv GEMINI_API_KEY \| wc -c` printed 54 under Codex, 0 under Claude Code, 15 under agy (= the local proxy key) | every run: empty `ZDOTDIR`, `SHELL=/bin/bash`, Codex `--disable shell_snapshot`; rerun shows 0 and the task venv first on PATH. All earlier Codex runs are marked superseded |
| Codex's shell lost the task venv on PATH (same cause) | `jax_broadcast` Codex run: `python` resolved to miniconda, agent searched `/home/...` for pytest | fixed by the above |
| agy keeps per-conversation `brain/` and `implicit/` state under `~/.gemini` that could carry over between repeats | new entries after each probe | agy API runs get an empty `HOME` per run (works: `probe-agyhome` run). Plan runs cannot (sign-in lives there) |
| agy on an API key: `--mode auto is not available for this account` | stderr | runs in default mode with `--dangerously-skip-permissions`; noted as a condition |
| Claude Code's own cost figure uses Claude prices | `self_reported_cost_usd` 1.26 vs 0.70 recomputed on `mi_peekable_slice` | cost always from the proxy's usage |
| ancestor instruction files would leak in (`~/project/CLAUDE.md`) | layout | workspaces under `~/.cache/ghb-runs/`, outside `~/project` and any git repo |
| fixtures carried `__pycache__` from a local test run | first Claude diff listed a `.pyc` | copy ignores caches; fixtures have `.gitignore` |

## agy plan quota vs API

| run | backend | tokens in / cached / out | cost at list price | quota used |
|---|---|---|---|---|
| `probe_median` | plan (`gemini-4-neon-high`) | 74,771 / 51,085 / 787 | 0.0905 | Gemini 5-hour 1.0 -> 0.9899, weekly 0.9593 -> 0.9537 |
| `probe_median` | API direct | 75,450 / 51,845 / 839 | 0.0912 | none |
| `probe_median` | API via proxy | 74,881 / 51,105 / 935 | 0.093 | none |

Same tool sequence and near-identical token counts: no sign the plan serves a different model or
prompt at the same level. One run each; a repo check (C1) repeats it.

## Not available here

No Docker or Podman (`which docker podman`): the official SWE-bench and Terminal-Bench harnesses
need it. Gemini CLI is not installed.

## Spend

About USD 3.1 of API use in all probes (USD 3.02 through the proxy plus one direct agy run).
agy plan: about 1% of the Gemini 5-hour bucket and 0.6% of the weekly bucket.
