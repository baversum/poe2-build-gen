#!/usr/bin/env bash
# setup_runtime.sh — build the local headless PoB2 runtime (idempotent).
#
# Produces, under $RUNTIME_DIR (default /tmp/poe2-build-gen-runtime):
#   pob2/      PoB2 dev branch (shallow clone)
#   luajit/    LuaJIT built from the commit pinned in PoB2's Dockerfile
#              (apt luajit 2.1.0-beta3 cannot parse PoB2 dev's `+=` syntax)
#   clibs/     lua-utf8.so (luautf8) compiled against that LuaJIT
#
# Usage: bash tools/setup_runtime.sh [runtime_dir]
set -euo pipefail

RUNTIME_DIR="${1:-${RUNTIME_DIR:-/tmp/poe2-build-gen-runtime}}"
POB2_REPO="${POB2_REPO:-https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2.git}"
POB2_BRANCH="${POB2_BRANCH:-dev}"
# Pinned in PathOfBuilding-PoE2 dev Dockerfile (luajit stage) at setup time.
LUAJIT_COMMIT="${LUAJIT_COMMIT:-2460b3ff93a1c955de3d62cfc825de7d68dc272e}"
LUAUTF8_REPO="${LUAUTF8_REPO:-https://github.com/starwing/luautf8.git}"

mkdir -p "$RUNTIME_DIR"

# --- PoB2 ---
if [ ! -d "$RUNTIME_DIR/pob2/src" ]; then
  echo ">> cloning PoB2 ($POB2_BRANCH)"
  git clone --depth 1 -b "$POB2_BRANCH" "$POB2_REPO" "$RUNTIME_DIR/pob2"
fi

# --- LuaJIT (pinned commit, same as PoB2's test container) ---
if [ ! -x "$RUNTIME_DIR/luajit/bin/luajit" ]; then
  echo ">> building LuaJIT @ $LUAJIT_COMMIT"
  work="$(mktemp -d)"
  git clone --quiet https://github.com/LuaJIT/LuaJIT "$work/LuaJIT"
  git -C "$work/LuaJIT" checkout --quiet "$LUAJIT_COMMIT"
  make -C "$work/LuaJIT" -j"$(nproc)" >/dev/null
  make -C "$work/LuaJIT" install PREFIX="$RUNTIME_DIR/luajit" >/dev/null
  rm -rf "$work"
fi
"$RUNTIME_DIR/luajit/bin/luajit" -v

# --- luautf8 (lua-utf8), the only C module PoB2 needs beyond its runtime/lua ---
if [ ! -f "$RUNTIME_DIR/clibs/lua-utf8.so" ]; then
  echo ">> building lua-utf8.so"
  work="$(mktemp -d)"
  git clone --quiet --depth 1 "$LUAUTF8_REPO" "$work/luautf8"
  mkdir -p "$RUNTIME_DIR/clibs"
  cc -O2 -fPIC -shared -I"$RUNTIME_DIR/luajit/include/luajit-2.1" \
     "$work/luautf8/lutf8lib.c" -o "$RUNTIME_DIR/clibs/lua-utf8.so"
  rm -rf "$work"
fi

# --- game data dump (gems/tree/classes as JSON) ---
if [ ! -f "$RUNTIME_DIR/data/tree.json" ]; then
  echo ">> dumping game data (gems/tree/classes)"
  HERE="$(cd "$(dirname "$0")" && pwd)"
  mkdir -p "$RUNTIME_DIR/data"
  ( cd "$RUNTIME_DIR/pob2/src"
    LUA_PATH="$RUNTIME_DIR/pob2/runtime/lua/?.lua;$RUNTIME_DIR/pob2/runtime/lua/?/init.lua;;" \
    LUA_CPATH="$RUNTIME_DIR/clibs/?.so;;" \
    "$RUNTIME_DIR/luajit/bin/luajit" "$HERE/dump_data.lua" x "$RUNTIME_DIR/data" ) >/dev/null 2>&1
fi

# --- knowledge base (analyzed tree/gems/uniques/mods/bases -> data/kb/) ---
# Re-run after each game patch: rm -rf "$RUNTIME_DIR/data" then re-run this script,
# then `python3 tools/build_kb.py --data "$RUNTIME_DIR/data"` refreshes data/kb/.
if [ -f "$RUNTIME_DIR/data/tree.json" ]; then
  echo ">> building knowledge base (data/kb)"
  python3 "$HERE/build_kb.py" --data "$RUNTIME_DIR/data" --out "$HERE/../data/kb" || true
fi

echo ">> runtime ready in $RUNTIME_DIR"
echo "   export RUNTIME_DIR=$RUNTIME_DIR"
