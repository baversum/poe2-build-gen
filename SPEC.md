# PoE2 Build Generator — Spec v0.1

Status: DRAFT (co-design, 2026-12-09). Language: English (per collaboration prefs; discussion in French).
Owner: personal tool, no publication. Runs on the user's own machine (Vibe desktop app required; mobile cannot touch the computer).

## 1. Vision

Generate original Path of Exile 2 builds from game data alone, without requiring an existing guide or published PoB code as input:

- Input: game data (passive tree, skills/supports, item bases, mod pool, crafting sources), a class (or "any"), a level band, and optional constraints (budget, HC/softcore, playstyle hints).
- Output: a PoB2 export code, a per-act leveling tree roadmap, a gear plan with crafting steps per slot, and a list of required uniques with farming hints.

The "companion/reader" use case (pick a meta build) is intentionally out of scope: poe.ninja + published PoB codes already cover it.

## 2. Core idea: do not reimplement PoE math

Use Path of Building 2 (PoB2) as a headless calculation engine:

- PoB2 ships `HeadlessWrapper.lua` and runs under LuaJIT without a UI (prior art: poe2brain runs PoB2 headless at scale).
- A candidate build is a PoB2 XML document (`<PathOfBuilding2>` with `<Spec>`, `<SkillSet>`, `<ItemSet>`). Round-trip already proven: a real pobb.in code was fully decoded (base64url → zlib → XML, 259 KB) into tree specs, socket groups and items.
- Pipeline: generate candidate XML → run headless PoB2 → parse resulting stats (DPS, EHP, max hit, mana, cooldowns) → score → mutate → repeat.

## 3. Data layer (all local, no scraping)

| Data | Source |
| --- | --- |
| Passive tree (nodes, stats, edges, versions) | GGG official export `grindinggear/poe2-skilltree-export` (`data.json`, ~5 MB) + PoB2 `src/TreeData/<version>/` |
| Skills, support gems, tags, stat descriptions | PoB2 source data (`src/Data/Gems.lua` etc.) |
| Item bases, uniques | PoB2 source data (`src/Data/Uniques`, base items) |
| Mod pool: tiers, weights, ilvl, tags, levels | PoB2 source data (item mods / crafting) |
| Crafting sources (essences, omens, recipes) | PoB2 data + poe2db cross-check |
| Game version pinning | Pin a tree/data version per PoE patch (1.0 tree rework: ~4,000 nodes) |

## 4. Build model

```
Build = { class, ascendancy, levelSpecs[] (per level band: allocated node ids), skillSets[] (socket groups: gems+supports), itemSets[] (per slot: item with mods/runes), config }
```

Validity constraints enforced before evaluation: points per level, tree connectivity, attribute requirements, gem level/attribute requirements, mana cost vs pool, weapon compatibility.

## 5. Search / generation method

1. **Archetype enumeration**: for each active skill (hundreds), select support gems by tag matching (data-driven), rank combos by simple heuristics (mana cost, cooldown, tags).
2. **Tree construction**: greedy pathing on the tree graph toward chosen notables + fill small passives; respect point budget per level band. Produce one spec per act/band (same shape as real PoB leveling specs).
3. **Gear synthesis**: per slot, pick 6 mods from the eligible pool (tiers/weights/ilvl), compute expected craft cost (EV), respect resists/attribute/defence balance constraints.
4. **Evaluation**: headless PoB2 at level bands (1, 20, 40, 60, 80, 90+). Metrics: FullDPS, EHP, max hit per damage type, mana sustain, cooldown, movement.
5. **Optimization**: local search / genetic algorithm over (tree points, support choices, item mods), multi-objective score: DPS, survivability, cost, QoL. Pareto front output, user picks a point on it.
6. **Report**: PoB2 code, leveling roadmap, craft plan per slot (which mod, which essence/omen, expected cost), uniques to farm.

## 6. Milestones

- **M0 — Data pipeline**: load tree/gem/mod data from PoB2 + GGG export into a queryable local store; PoB XML round-trip (encode + decode) proven. *(decode already proven 2026-12-09)*
- **M1 — Headless evaluator**: one PoB2 XML in → stats JSON out; benchmark eval time (target < 100 ms/run); parallel workers.
- **M2 — Single-archetype generator**: one class, one active skill, supports by tags, tree pathing, PoB-evaluated; output top-N builds + PoB codes.
- **M3 — Full search**: all classes/skills, GA/local search, Pareto output, per-level specs.
- **M4 — Crafting & farming planner**: mod EV per slot, essence/omen choice, unique drop sources, trade price hints.

## 7. Risks and honest limits

- **Calc fidelity**: PoB2 does not model every mechanic (unsupported mods show red). The engine optimizes what it can compute; brand-new mechanics it ignores will not be discovered. Mitigation: cross-check top candidates against ladder data when available.
- **Search space explosion**: ~4,000 nodes, hundreds of gems. Mitigation: constraints first (tags, requirements), greedy seeding, local search; never brute force.
- **Eval speed is the bottleneck**: headless PoB2 per run ~10–500 ms; thousands of runs needed. Mitigation: cache by build hash, parallel LuaJIT workers, incremental tree diffs.
- **Data drift**: every patch changes tree/mods. Mitigation: pin data version per patch, regenerate from PoB2 release matching the game version.
- **Scope**: this is close to existing OSS (poe2brain, exilefoundry). Mitigation: reuse PoB2 as-is, keep our code to generator + search + report.

## 8. Open questions

- Host runtime: Python orchestrator + LuaJIT subprocess per eval? Or pure Lua inside one LuaJIT process?
- Target machine: user's Linux server (headless, always on) vs desktop?
- First archetype to prove M2: fire crit self-cast? minion? attack? (informed by 1.0 league-start data after Dec 11)
- Output format priority: PoB code only, or full report (roadmap + crafts) from day one?
