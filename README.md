# poe2-build-gen

Personal tool: generate original Path of Exile 2 builds from game data alone
(passive tree, gems/supports, item mods, crafting) by driving Path of Building 2
headless as a calculation engine, plus search/optimization on top.

- Spec: [SPEC.md](SPEC.md) (source of truth, co-designed)
- Smoke test: GitHub Actions workflow `.github/workflows/smoke-test.yml` — clones PoB2,
  decodes a real PoB2 code (pobb.in) and evaluates it headless with LuaJIT.
  Trigger it from the Actions tab ("Run workflow").

Status: M0 in progress. Private repo, personal use only.
