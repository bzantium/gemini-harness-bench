#!/usr/bin/env bash
# Create the two Python environments the graded tasks run their tests in (gitignored):
#   .cache/task-venvs/py   pytest plus the upstream projects' test dependencies (15 tasks)
#   .cache/task-venvs/jax  pytest plus jax/jaxlib (the 3 JAX tasks and probe_env)
# Versions are pinned in bench/task-venvs/{py,jax}.txt, frozen from the environments the runs used.
#   bash scripts/setup_task_venvs.sh
set -euo pipefail
cd "$(dirname "$0")/.."
for v in py jax; do
  uv venv -q --python 3.12 ".cache/task-venvs/$v"
  uv pip install -q --python ".cache/task-venvs/$v/bin/python" -r "bench/task-venvs/$v.txt"
  echo "ready: .cache/task-venvs/$v"
done
