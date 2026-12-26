# Upstream bugs and surprises

| project | what | evidence | status |
|---|---|---|---|
| Codex CLI 0.180.0 | command shell inherits variables from the user's zsh startup files via shell snapshot / login shell, so an API key exported there is visible to agent commands | results/probe/README.md (probe_env) | check docs; file with the owner later if undocumented |
