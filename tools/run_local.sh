#!/usr/bin/env bash
# Local smoke test: evaluate a PoB2 build headless with PoB2's engine, print stats JSON.
# Usage: tools/run_local.sh [pobb.in URL | raw code | xml file]
#
# First run: bash tools/setup_runtime.sh   (builds PoB2 checkout + pinned LuaJIT + lua-utf8)
set -euo pipefail

CODE_SRC="${1:-https://pobb.in/Xii_bN-QbdZn/raw}"
HERE="$(cd "$(dirname "$0")/.." && pwd)"
RUNTIME_DIR="${RUNTIME_DIR:-/tmp/poe2-build-gen-runtime}"
POB2_DIR="${POB2_DIR:-$RUNTIME_DIR/pob2}"
LUAJIT_BIN="${LUAJIT_BIN:-$RUNTIME_DIR/luajit/bin/luajit}"
CLIBS_DIR="${CLIBS_DIR:-$RUNTIME_DIR/clibs}"

if [ ! -x "$LUAJIT_BIN" ]; then
  echo "LuaJIT not found at $LUAJIT_BIN — run: bash tools/setup_runtime.sh" >&2
  exit 1
fi
if [ ! -d "$POB2_DIR/src" ]; then
  echo "PoB2 not found at $POB2_DIR — run: bash tools/setup_runtime.sh" >&2
  exit 1
fi

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

case "$CODE_SRC" in
  http*) curl -sL "$CODE_SRC" -o "$WORK/build.code" ;;
  *.xml) cp "$CODE_SRC" "$WORK/build.xml" ;;
  *)     cp "$CODE_SRC" "$WORK/build.code" ;;
esac

if [ -f "$WORK/build.code" ]; then
  python3 "$HERE/tools/decode_pob.py" "$WORK/build.code" "$WORK/build.xml" >&2
fi

cd "$POB2_DIR/src"
# NB: arg[1] is consumed by PoB2's Main.lua as a possible import link, so pass a
# dummy first arg and the XML path as arg[2]. LUA_PATH needs ?/init.lua for sha1.
export LUA_PATH="$POB2_DIR/runtime/lua/?.lua;$POB2_DIR/runtime/lua/?/init.lua;;"
export LUA_CPATH="$CLIBS_DIR/?.so;;"
"$LUAJIT_BIN" "$HERE/tools/headless_eval.lua" x "$WORK/build.xml"
