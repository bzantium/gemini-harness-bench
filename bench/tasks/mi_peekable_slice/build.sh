#!/usr/bin/env bash
# Rebuild repo/ for this task: more-itertools (MIT) at the parent of e6ce1b0, plus that commit's test only.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; SRC="$HERE/../../../.cache/src/more-itertools"
[ -d "$SRC" ] || git clone -q https://github.com/more-itertools/more-itertools.git "$SRC"
rm -rf "$HERE/repo"; mkdir -p "$HERE/repo"
git -C "$SRC" archive e6ce1b0^ | tar -x -C "$HERE/repo"
git -C "$SRC" show e6ce1b0 -- tests/test_more.py | patch -s -p1 -d "$HERE/repo"
