# poe2-build-gen

Personal tool: generate original Path of Exile 2 builds from game data alone
(passive tree, gems/supports, item mods, crafting) by driving Path of Building 2
headless as a calculation engine, plus search/optimization on top.

- Spec: [SPEC.md](SPEC.md) (source of truth, co-designed)
- Resuming work (Vibe CLI / any agent): [HANDOFF.md](HANDOFF.md)
- Local setup (one time): `bash tools/setup_runtime.sh` — builds PoB2 dev checkout +
  pinned LuaJIT + lua-utf8 into `$RUNTIME_DIR` (default `/tmp/poe2-build-gen-runtime`)
- Local smoke test: `bash tools/run_local.sh [pobb.in URL|code|xml]` → stats JSON
- Headless evaluator (M1): `python3 tools/eval_build.py build.xml` → stats JSON;
  benchmark: `python3 tools/bench_daemon.py build.xml 10`
- M2 generator: `python3 tools/search_m2.py --class Witch --skill Fireball --level 90 --top 5`
  → top-N builds as JSON with PoB export codes (data auto-dumped to `$RUNTIME_DIR/data`)
- Build finder (user-facing): `python3 tools/build_finder.py --mode class --class Witch --element fire`
  or `--mode skill --skill Fireball` or `--mode unique --unique Blackflame`
  → proposals with stats, leveling roadmap (skill/tree per level band) and one PoB code each
  Options: `--craft` (gear from the real mod pool + craft plan per slot), `--boss Pinnacle`,
  `--enemy-level 83`, `--with-ascend` (test all ascendancies), `--workers 4 --iters 5` (parallel
  eval + tree hill-climbing)
- CI smoke test: Actions workflow `.github/workflows/smoke-test.yml`; run outputs land on branch `results`

Status: M0/M1 in progress. Public repo, personal use.
