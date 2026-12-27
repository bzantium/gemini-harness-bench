# Upstream bugs and surprises

| project | what | evidence | status |
|---|---|---|---|
| Codex CLI 0.180.0 | command shell inherits variables from the user's zsh startup files via shell snapshot / login shell, so an API key exported there is visible to agent commands | results/probe/README.md (probe_env) | check docs; file with the owner later if undocumented |
| Codex CLI 0.180.0 | a `content_filter` stop is retried as a transport error with the identical request (5 reconnects), then the turn fails; a `max_output_tokens` stop with no text ends the turn | results/anatomy/loop_events.tsv (codex interleaved-vigenere r2, session-window-debug r1-r3) | logged only (no issue filed, per the owner) |
| Codex CLI 0.180.0 | without a model catalog entry, a custom provider gets fallback metadata and no apply_patch or plan tool | E4 catalog, docs/results.md | logged only |
