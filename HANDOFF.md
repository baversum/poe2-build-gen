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

## Quick local run (Linux, e.g. the owner's server)

```bash
git clone https://github.com/baversum/poe2-build-gen.git && cd poe2-build-gen
bash tools/run_local.sh            # evaluates https://pobb.in/Xii_bN-QbdZn by default
```

Requires: git, curl, python3, luajit. IMPORTANT: the PoB2 dev branch uses syntax
(`+=`) that Ubuntu's apt luajit (2.1.0-beta3) cannot parse (Main.lua:340 '=' expected near '+').
Use instead either:
- the official PoB2 test container: `docker run --rm -v $(pwd):/work ghcr.io/pathofbuildingcommunity/pathofbuilding-tests:latest ...`
- or a LuaJIT built from PoB2's pinned commit (see PathOfBuilding-PoE2 Dockerfile)

## CI status (2026-12-09, runs #1-#10 on branch main)

- Decode chain works in CI: pobb.in code -> 259,636 bytes XML (results/build.xml).
- apt luajit fails on PoB2 dev (`+` syntax) -> runs #5/#6 output show the parse error.
- Runs #7-#10 moved to the official PoB2 test container; the eval step completed in #8,
  but the "push results" step failed in every container run (git push dubious-ownership,
  then contents API). Latest attempt (#10, commit 9027af9) still failed.
- TODO next: make the results push reliable (or drop it and read artifacts), then verify
  pob-output.txt from the container run actually contains stats (run #8 artifact).

## Current goal (M1)

Headless evaluator: PoB2 XML in -> stats JSON out, benchmarked (< 100 ms/run target).
`tools/headless_eval.lua` already dumps `build.output` and `build.calcsTab.mainOutput`
as key=value lines; wrap it to emit JSON. Then M2 = single-archetype generator
(see SPEC.md section 5).

## Conventions

- Commits/issues/code comments: English. Chat with owner: French.
- Owner validates before major pushes; CI results go to branch `results`.
- Game data sources: PoB2 repo (src/Data, src/TreeData, runtime/lua) + GGG export
  grindinggear/poe2-skilltree-export. Pin versions per game patch.
- Prior art to reuse/learn from: lifan-builds/poe2brain (headless LuaJIT PoB2 at scale),
  PraedythXIV/poe2-build-converter (PoB2 decode), zhnpeng/WebPoB.
