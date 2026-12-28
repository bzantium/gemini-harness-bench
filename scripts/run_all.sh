#!/usr/bin/env bash
# Rebuild every table and figure from the committed raw results. CPU only: no model calls, no key,
# no Docker. On an unchanged checkout this leaves `git status` clean (tests/test_pipeline.py checks).
#   bash scripts/run_all.sh
#   E1=results/raw/<tag> E5=results/raw/<tag> bash scripts/run_all.sh   # other run tags
# Running the experiments themselves needs the CLIs, Docker and API access: see README "Reproduce".
set -euo pipefail
cd "$(dirname "$0")/.."
E1=${E1:-results/raw/e1-2026-12-26}
E3=${E3:-results/raw/e3-2026-12-27}
E4=${E4:-results/raw/e4-catalog-2026-12-27}
E5=${E5:-results/raw/e5-2026-12-27}
PY=${PY:-uv run python}
$PY analysis/summary.py "$E1"
$PY analysis/side_experiments.py --e1 "$E1" --e3 "$E3" --e4 "$E4"
$PY analysis/anatomy.py --e1 "$E1" --e5 "$E5"
$PY analysis/variance.py
$PY analysis/plots.py > /dev/null
