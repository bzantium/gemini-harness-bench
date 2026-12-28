#!/usr/bin/env bash
# Start the LiteLLM proxy on 127.0.0.1:4000 (override with PROXY_PORT). Uses GEMINI_API_KEY from
# the environment; if it is not set, falls back to an `export GEMINI_API_KEY=...` line in ~/.zshrc
# or ~/.bashrc, read into this process only. stdout/stderr go to .cache/proxy/proxy.log, which never
# contains the key (no --detailed_debug, message logging off).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
if [ -z "${GEMINI_API_KEY:-}" ]; then
  for rc in ~/.zshrc ~/.bashrc; do
    if [ -f "$rc" ] && grep -qE '^export GEMINI_API_KEY=' "$rc"; then
      eval "$(grep -E '^export GEMINI_API_KEY=' "$rc" | tail -1)"
      break
    fi
  done
fi
if [ -z "${GEMINI_API_KEY:-}" ]; then
  echo "GEMINI_API_KEY is not set (export it, or put an export line in ~/.zshrc or ~/.bashrc)" >&2
  exit 1
fi
export GEMINI_API_KEY
export PROXY_LOCAL_KEY="${PROXY_LOCAL_KEY:-sk-local-bench}"
mkdir -p "$ROOT/.cache/proxy"
cd "$ROOT/bench/proxy"
exec "$ROOT/.cache/proxy-venv/bin/litellm" --config config.yaml --host 127.0.0.1 --port "${PROXY_PORT:-4000}" \
  >>"$ROOT/.cache/proxy/proxy.log" 2>&1
