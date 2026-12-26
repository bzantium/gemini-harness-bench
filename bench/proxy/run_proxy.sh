#!/usr/bin/env bash
# Start the LiteLLM proxy on 127.0.0.1:4000 (override with PROXY_PORT). Loads the Gemini key
# from ~/.zshrc into this process only; stdout/stderr go to .cache/proxy/proxy.log, which never
# contains the key (no --detailed_debug, message logging off).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
eval "$(grep -E '^export GEMINI_API_KEY=' ~/.zshrc)"
export PROXY_LOCAL_KEY="${PROXY_LOCAL_KEY:-sk-local-bench}"
mkdir -p "$ROOT/.cache/proxy"
cd "$ROOT/bench/proxy"
exec "$ROOT/.cache/proxy-venv/bin/litellm" --config config.yaml --host 127.0.0.1 --port "${PROXY_PORT:-4000}" \
  >>"$ROOT/.cache/proxy/proxy.log" 2>&1
