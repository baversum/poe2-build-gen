#!/usr/bin/env bash
# Local smoke test: evaluate a PoB2 build headless with PoB2's engine.
# Usage: tools/run_local.sh [pobb.in URL or raw code file] [pob2 checkout dir]
set -euo pipefail

CODE_SRC="${1:-https://pobb.in/Xii_bN-QbdZn/raw}"
POB2_DIR="${2:-/tmp/pob2}"
HERE="$(cd "$(dirname "$0")/.." && pwd)"

if [ ! -d "$POB2_DIR/src" ]; then
  git clone --depth 1 -b dev https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2.git "$POB2_DIR"
fi

if [[ "$CODE_SRC" == http* ]]; then
  curl -sL "$CODE_SRC" -o /tmp/build.code
else
  cp "$CODE_SRC" /tmp/build.code
fi

python3 "$HERE/tools/decode_pob.py" /tmp/build.code /tmp/build.xml

cd "$POB2_DIR/src"
export LUA_PATH="$POB2_DIR/runtime/lua/?.lua;;"
luajit "$HERE/tools/headless_eval.lua" /tmp/build.xml
