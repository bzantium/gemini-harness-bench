# Known issues

- Codex reads stdin when it is not closed ("Reading additional input from stdin"); the runner passes /dev/null.
- Codex with a custom provider and no catalog entry prints "Model metadata for `gemini-4-neon` not found" and offers no apply_patch tool; Codex 0.180 only accepts `apply_patch_tool_type = "freeform"` in a catalog entry.
- Claude Code's `total_cost_usd` uses Claude prices; use the proxy log.
- agy on an API key does not offer `--mode auto` (it warns and continues in the default mode); the runner passes `--dangerously-skip-permissions` and no `--mode` on either backend.
- agy's untagged passthrough calls are matched to a run by time window; runs must not overlap (the runner takes a lock).
- Codex CLI 0.180.0 ends a run on an incomplete response (`max_output_tokens` with no text) and treats a `content_filter` stop as a dropped connection, resending the identical request up to 5 times before ending the run (E5, results/anatomy/loop_events.tsv).
- Claude Code asks for at most 32,000 output tokens per call; with gemini-4-neon at high thinking, a thinking-only response at the cap is dropped and retried with 128,000 after an injected "Output token limit hit" turn.
- Harbor's Docker builds run on the default bridge. A VPN that routes 172.17.0.0/20 breaks them (no DNS in the build). The workaround used during E5 was `network: host` in Harbor's compose build file inside the venv. It was reverted afterwards (archive/research-post/journal.md).
- Codex inside some TB4 containers sometimes fails a short command with `Argument list too long (os error 7)` (4 E5 commands). The cause was not isolated; the model reran a variant each time.
- Claude Code walks up from its working directory and loads any CLAUDE.md it finds, and adds git status from an enclosing repo. Keep workspaces outside personal project trees (the first capture run was redone for this reason).
