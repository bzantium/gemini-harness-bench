# Known issues

- Codex reads stdin when it is not closed ("Reading additional input from stdin"); the runner passes /dev/null.
- Codex with a custom provider and no catalog entry prints "Model metadata for `gemini-4-neon` not found" and offers no apply_patch tool; Codex 0.180 only accepts `apply_patch_tool_type = "freeform"` in a catalog entry.
- Claude Code's `total_cost_usd` uses Claude prices; use the proxy log.
- agy on an API key does not offer `--mode auto` (it warns and continues in the default mode); the runner passes `--dangerously-skip-permissions` and no `--mode` on either backend.
- agy's untagged passthrough calls are matched to a run by time window; runs must not overlap (the runner takes a lock).
