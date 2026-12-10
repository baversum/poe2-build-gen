# HANDOFF — poe2-build-gen (for Vibe CLI / any agent resuming this work)

Read this first, then [SPEC.md](SPEC.md). Discussion with the owner happens in French;
all repo files, commits and issues are in English.

## What this project is

Personal tool to generate original Path of Exile 2 builds from game data alone
(passive tree, gems/supports, item mods, crafting), by driving Path of Building 2
(PoB2) headless as the calculation engine, plus search/optimization on top.
The "reader/companion" use case is out of scope (poe.ninja + published PoB codes cover it).

## Repo layout

- `SPEC.md` — full spec (vision, architecture, milestones M0-M4, risks)
- `tools/decode_pob.py` — PoB2 export code -> XML (urlsafe base64 + zlib)
- `tools/headless_eval.lua` — PoB2 headless runner: loads build XML, prints stats as key=value
- `tools/run_local.sh` — one-command local smoke test (see below)
- `.github/workflows/smoke-test.yml` — CI smoke test (see status below)
- branch `results` — CI pushes run outputs here (pob-output.txt, pob-exit.txt, build.xml)

## Quick local run (Linux, e.g. the owner's server) — 2026-12-10 update: WORKS

```bash
git clone https://github.com/baversum/poe2-build-gen.git && cd poe2-build-gen
bash tools/setup_runtime.sh        # one time: PoB2 dev + pinned LuaJIT + lua-utf8 -> /tmp/poe2-build-gen-runtime
bash tools/run_local.sh            # evaluates https://pobb.in/Xii_bN-QbdZn by default, prints stats JSON
python3 tools/eval_build.py /tmp/build.xml --key=TotalDPS,Life
python3 tools/bench_daemon.py /tmp/build.xml 10   # benchmark daemon mode
```

Requires: git, curl, python3, gcc/make (for setup only). No docker, no apt luajit.

IMPORTANT gotchas solved on 2026-12-10:
- apt luajit (2.1.0-beta3) cannot parse PoB2 dev (`+=`); `setup_runtime.sh` builds
  LuaJIT from the commit pinned in PoB2's Dockerfile (`2460b3f...`, LuaJIT 2.1.1784580905).
- `lua-utf8` (luautf8) is the only C module needed; compiled to `clibs/lua-utf8.so`.
- LUA_PATH must include `runtime/lua/?/init.lua` (sha1 is a pure-lua subdir module).
- PoB2's Main.lua consumes `arg[1]` as a possible import link (sets it to nil):
  always pass a dummy first arg, XML path in `arg[2]` (or env `POB_BUILD_XML`).

## CI status (2026-12-09, runs #1-#10 on branch main)

- Decode chain works in CI: pobb.in code -> 259,636 bytes XML (results/build.xml).
- apt luajit fails on PoB2 dev (`+` syntax) -> runs #5/#6 output show the parse error.
- Runs #7-#10 moved to the official PoB2 test container; the eval step completed in #8,
  but the "push results" step failed in every container run (git push dubious-ownership,
  then contents API). Latest attempt (#10, commit 9027af9) still failed.
- TODO next: make the results push reliable (or drop it and read artifacts), then verify
  pob-output.txt from the container run actually contains stats (run #8 artifact).

## M1 status (2026-12-10): headless evaluator WORKS locally

- `tools/headless_eval.lua` now emits one JSON line (dkjson) of `build.calcsTab.mainOutput`
  numbers + `build.output`, plus `__eval_cpu_s`. Modes: one-shot (XML path in arg[2] /
  `POB_BUILD_XML`) and `--daemon` (length-prefixed XML blocks on stdin -> JSON lines,
  one PoB2 startup for many evals).
- `tools/eval_build.py` — M1 interface: pobb.in URL / .code / .xml in -> stats JSON out.
- `tools/bench_daemon.py` — benchmark of daemon mode.
- Verified on pobb.in/Xii_bN-QbdZn (Druid Oracle lvl 99): 819 stat keys, TotalDPS=2.13e6,
  Life=1494, resists 75/75/75/73. One-shot wall ~5 s (startup ~3 s + eval ~2 s CPU);
  daemon mode ~1.5-1.9 s CPU per eval on this lvl-99 build. The < 100 ms/run target is
  still open — likely needs simpler builds, caching by build hash, or incremental calcs.
- CI: smoke-test.yml updated with the same fixes (arg[2] dummy, LUA_PATH ?/init.lua).

## M2 status (2026-12-10): single-archetype generator WORKS (proof of concept)

- `tools/dump_data.lua` — dumps game data from PoB2 headless to JSON:
  `gems.json` (966 gems: id/name/skillId/tags/isSupport), `tree.json` (4914 nodes:
  dn/type/stats/connections/x/y, treeVersion 0_5), `classes.json` (8 classes with
  integerId/startNodeId/ascendancies). `setup_runtime.sh` now dumps into
  `$RUNTIME_DIR/data` automatically.
- `tools/pobgen.py` — builds a valid `<PathOfBuilding2>` XML from scratch
  (class/ascendancy/level/gems/allocated nodes) + `encode_pob()` (zlib+urlsafe-b64,
  inverse of decode_pob). Tree allocation: BFS from class start node, optionally
  pathing to preferred notables first. Guards against "missing node" ids (nodes
  removed from tree 0_5 but still referenced in connections).
- `tools/pobclient.py` — persistent daemon client (one PoB2 process, many evals).
- `tools/search_m2.py` — archetype search: class + active skill -> support combos by
  tag matching -> XML -> daemon eval -> score -> top-N JSON with PoB codes.
- Verified: Witch+Fireball lvl 90 -> TotalDPS=373, Life=1322 (vs Warrior+Fireball
  DPS=135: class choice is correctly reflected by the scorer). Generated XML is
  accepted by PoB2 and round-trips through encode/decode.
- Known limits: no items yet (resists negative, no weapon -> attack builds weak);
  supports at level 1 barely move DPS; tree fill is greedy BFS (no per-candidate
  tree optimization yet — that is M3); support gem choice needs gem levels > 1.

Next: M3 = full search (all classes/skills, per-candidate tree local search,
Pareto output). Before that, M2 polish: add basic item templates per slot so
resists/weapon DPS are realistic.

## Conventions

- Commits/issues/code comments: English. Chat with owner: French.
- Owner validates before major pushes; CI results go to branch `results`.
- Game data sources: PoB2 repo (src/Data, src/TreeData, runtime/lua) + GGG export
  grindinggear/poe2-skilltree-export. Pin versions per game patch.
- Prior art to reuse/learn from: lifan-builds/poe2brain (headless LuaJIT PoB2 at scale),
  PraedythXIV/poe2-build-converter (PoB2 decode), zhnpeng/WebPoB.
