#!/usr/bin/env bash
# Rebuild every table and figure from the committed raw results (no model calls).
# Running the experiments themselves needs the CLIs, Docker and API access: see README "Reproduce".
set -euo pipefail
cd "$(dirname "$0")/.."
uv run python analysis/summary.py results/raw/e1-2026-12-26
uv run python analysis/anatomy.py
uv run python analysis/variance.py
uv run python analysis/plots.py
