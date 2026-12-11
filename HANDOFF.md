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
- Known limits: tree fill is greedy BFS (no per-candidate tree optimization yet —
  that is M3).

## M2 polish (2026-12-10, later): items + correct support matching

- `dump_data.lua` also dumps `bases.json` (1397 item bases: name/type/tags/implicit/req)
  and `skilltypes.json` (SkillType enum id->name). Gems now carry `skillTypeIds`,
  `requireSkillTypes`, `excludeSkillTypes`.
- `pobgen.default_gear()` — budget leveling item set: weapon base matched to the
  archetype (element staff for spells, weapon-tag base for attacks) + armour pieces
  with life/resists. Item text format: RARE needs a rare-name line between
  `Rarity:` and the base (`Rarity: RARE\nNew Item\n<base>\n<mods>`), else the base
  line is eaten as the rare name and mods are lost.
- `pobgen.supports_for_active()` — PoB2-compatible supports only:
  `requireSkillTypes ⊆ active.skillTypeIds` and no `excludeSkillTypes` overlap
  (naive tag overlap picks supports PoB2 would never link, e.g. Volcanic Eruption
  on Fireball: requires Attack). Verified: supports DO apply when compatible
  (Multishot changes Fireball DPS), the earlier zero-delta was a selection bug.
- `search_m2.py` now: evaluates each compatible support alone, keeps the ones with
  measured +DPS, then searches combos of the best. Witch+Fireball lvl 90:
  base DPS 664 -> 750 with ["Uhtred's Exodus", "Dialla's Desire"], Life 1930,
  resists capped-ish (29 after difficulty penalties), PoB code emitted.

## M3 (2026-12-10): multi-archetype search + tree hill-climbing + Pareto — PoC works

- `tools/search_m3.py` — for each (class, active skill) archetype:
  PoB2-compatible supports filtered by measured +DPS (as M2), tree init by
  BFS toward element/keyword notables, then hill-climbing: swap the weakest
  allocated leaf node for the best adjacent candidate (connectivity checked by
  BFS from class start), keep the swap if score (TotalDPS + 5*Life) improves.
  Finally a Pareto front over (TotalDPS, Life) across archetypes, top-N with
  PoB codes. Example: `python3 tools/search_m3.py --element fire --classes
  Witch,Sorceress --skills Fireball,Flameblast,Firestorm,Incinerate --level 90`
- Verified: Witch/Fireball climbs from 255 DPS (no tree) to 614 DPS with
  optimized tree; supports add on top. Eval cost ~1.5-2 s/candidate via the
  daemon, so a full sweep is minutes — parallel workers / caching are the
  next lever (M1 target < 100 ms/run still open).

## build_finder (2026-12-10): 3 search modes + leveling roadmaps + uniques

`tools/build_finder.py` — the user-facing tool:
- `--mode class --class Witch --element fire` → best builds for a class
- `--mode skill --skill Fireball [--classes ...] [--with-ascend]` → classes /
  ascendancies that make this skill viable (verified: Monk/Fireball DPS=2236
  beats Witch 750 — class synergy is detected)
- `--mode unique --unique Blackflame` → builds built around the unique (mod text
  → element/kind hints via regex; unique equipped in its slot)
- Every proposal: class, ascendancy, skill, supports (measured +DPS),
  key stats, a **leveling roadmap** (skill + tree points per level band:
  Act 1 / Act 2 / Act 3 / white / red maps / endgame) and ONE PoB code that
  embeds all roadmap specs (`make_roadmap_xml`: N <Spec> + N <SkillSet>).
- Uniques: `dump_data.lua` dumps `uniques.json` (423 uniques, current-variant
  mods only, slot mapped). IMPORTANT: PoB2 stores unique mods explicitly in
  build XML — `unique_item_text()` writes them into the item text (verified:
  Astramentis gives +6 all attributes). Rarity line + name + base + mods.
- `pobgen.roadmap_bands()` / `pick_skill_for_band()`: per-band skill choice by
  attribute requirement (band_level*5), buffs only as fallback.
- `pobgen.bfs_allocate(..., ordered=True)` returns BFS allocation order so bands
  are prefixes of the final tree. `alloc_with_ascendancy()` allocates asc nodes
  from the ascendancy startNodeId first.

## Parallel pool + tree climb in build_finder (2026-12-10)

- `pobclient.PobPool(workers=N)`: N persistent PoB2 daemons (one per thread),
  `map_eval()` dispatches evals in parallel. ~400 MB RAM per daemon. Measured:
  2-skill run with 4 workers + 3 climb iters in 12 s wall (26 s CPU).
- `build_finder.py --workers 4 --iters N`: hill-climbs each proposal's tree
  (weakest-leaf swap vs best adjacent candidates, evaluated in parallel,
  connectivity-checked). Score = TotalDPS + 5*Life. Witch/Fireball:
  750 -> 768 DPS with 8 iters (start tree is already decent; bigger gains when
  starting from a weaker tree, see search_m3 255 -> 1399).

## D + M4 (2026-12-10): ascendancy auto-test, config options, real-mod crafting

- build_finder `--with-ascend`: tests no-ascendancy + every ascendancy of the
  class in ALL 3 modes (parallel via pool, alloc from ascendancy startNodeId),
  keeps the best by score. `--boss Boss|Pinnacle|Uber` and `--enemy-level N`
  write PoB2 `<Config><Input name="enemyIsBoss" .../>` into the build XML.
- M4 PoC: `dump_data.lua` also dumps `mods.json` (2550 item mods: id, text,
  ilvl, group, tags, per-slot weights) and `essences.json` (82 essences:
  slot -> guaranteed modId). `pobgen.crafted_gear()` builds each slot from the
  REAL mod pool (weightKey-eligible, best tier <= ilvl, priority patterns,
  per-slot resist rotation) and returns a craft_plan: per slot, base + chosen
  mods (id/text/ilvl) + matching essence + hint. Verified in-game: Witch
  Fireball with crafted gear = DPS 4220, Life 2918 (vs 664 with budget rares).
  Tuning note: resists reach ~15 effective (75 real - 60 penalty) — capping
  needs more resist sources per element, not yet tuned.
- classes.json gotcha: ascendancies list contains a `{"name": "None"}` entry
  with no internalId — skip it (use .get("internalId")).

## Budget variants, cost model, leveling uniques (2026-12-10, later)

- **CRITICAL FIX**: the tree graph is `linkedId`, NOT `connections` (connections
  reaches <10% of the tree from a class start). pobgen.node_links() uses
  linkedId everywhere (bfs_allocate, hill-climb, connectivity checks).
- Cost model (local, relative units, no scraping per SPEC): mod_cost_score =
  ilvl^1.2 * 100 / sum(weights); item = sum(mods); unique = "trade". build_cost()
  totals a craft_plan. `BUDGET_TIERS` = budget (ilvl 60, 2 mods) / mid (76, 3) /
  endgame (86, 4). `crafted_gear_variant()` per tier.
- build_finder `--variants budget,mid`: evaluates each tier and embeds all of
  them as <ItemSet>s in ONE PoB code (activeItemSet = endgame). Proposal gets
  `variants: [{name, label, cost, stats}]` — builds are categorizable by cost.
  Verified: Witch Fireball budget DPS 1908 (cost 66k) / mid 3360 (172k) /
  endgame 4220 (200k).
- Leveling: proposal includes `leveling_uniques_optional` (uniques matching the
  element, with est_cost "low (common drop)" / "check trade"). In `--mode
  unique`, the build-defining unique is in `required` at the top of the
  proposal ("required from the start") so the player chooses knowingly.
- Resists: tree res nodes are targeted per element (res_nodes, strict
  "+X% to ... Resistance" match to exclude minion/totem variants), gear rotates
  resists per slot + all-elem on jewellery. Witch Fireball now: 31/11/11/33.
  Capping 75 effective (135 raw vs -60 penalty) still needs dedicated res
  pathing or charm/flask slots (charms don't parse from plain text mods).
- Endgame points budget now includes ~30 quest points (level-1+30).

## Prices (base + optional poe.ninja refresh) + farm wiki + HTML report (2026-12-10)

- `data/prices_base.json` (committed): fallback prices in chaos (currency,
  essences by tier). `tools/update_prices.py` tries poe.ninja exchange API
  (league auto-detect Standard/Hardcore, UA header, timeouts, per-type skip)
  and merges into `<data>/prices.json`. NEVER fails hard: if poe.ninja is down
  or empty (it often is), base prices are kept — exactly the "not always
  available" case. Run: `python3 tools/update_prices.py --data $POB2_DATA`
- pobgen: `price_of(name)`, `essence_price()`, `farm_hint(kind, name)`.
  craft_plan entries carry `price_chaos` (mod cost model + essence price) and
  `farm` (wiki hint); unique entries carry `price_chaos` (ninja if known) and
  `source` (auto-extracted "Source:" line from PoB2 unique data — 46 uniques
  have one, e.g. Assailum -> "Drops from unique{Kosis, The Revelation}").
- `data/wiki.json` (committed, editable): essence farm (map essence monsters /
  Perfect = pinnacle bosses), crafting currency hints, uniques fallback.
- `tools/report.py`: proposals JSON -> standalone `report.html`. Craft/unique/
  roadmap/variant entries are hover tooltips (title=) = native pop-ups in the
  build/craft section. Usage: `build_finder ... > out.json && python3
  tools/report.py out.json report.html`
- mode unique marks the build-defining unique in `required` at the top of the
  proposal so the player chooses knowingly.

M4 remaining: omens/desecrated craft sources in the plan, price calibration.
All milestones M0-M4 have working PoCs.

## Conventions

- Commits/issues/code comments: English. Chat with owner: French.
- Owner validates before major pushes; CI results go to branch `results`.
- Game data sources: PoB2 repo (src/Data, src/TreeData, runtime/lua) + GGG export
  grindinggear/poe2-skilltree-export. Pin versions per game patch.
- Prior art to reuse/learn from: lifan-builds/poe2brain (headless LuaJIT PoB2 at scale),
  PraedythXIV/poe2-build-converter (PoB2 decode), zhnpeng/WebPoB.

## 2026-12-10 — Infernalist fix + weapon types (commit b72a423)

Root causes of "no builds for Infernalist" / all attack builds DPS=0:
1. `dump_data.lua` bases filter was exact-match on type → weapons missing from
   bases.json (1547 after substring fix). Weapon mods were never applied.
2. Skills declare `grantedEffect.weaponTypes` (e.g. Sunder = One/Two Hand Mace,
   Bow Shot = Bow). PoB silently gives DPS=0 when the equipped weapon base does
   not match. Fix: `pobgen.gem_weapon_types()` + `pick_weapon_base()`; threaded
   through `crafted_gear` / `default_gear` / `crafted_gear_variant` /
   `build_finder.make_gear/make_variants` (param `weapon_types`).
3. Weapon mods use weightKey "weapon" for ALL weapon types (flat attack dmg is on
   gloves/ring via "default"); attack builds get "Physical Damage to Attacks"
   first in armour priorities.
4. build_finder: global DPS>0 filter only applied if at least one proposal has
   DPS>0 (can't empty the result set); dedupe identical proposals.
5. serve.py: level field moved to advanced options (roadmap covers leveling,
   budget variants cover endgame); ascend select resets to "auto" on class change;
   ascend internalId validated against chosen class.

Verified: Sunder/Witch1 crafted → Flanged Mace, TotalDPS 833. API mode=class
Witch+Witch1 → 2 proposals DPS 611-738. API mode=skill Sunder → Monk 929 /
Sorceress 882 / Druid 833 (was: empty before fix).

Still open: resist cap 75 effective not reached from gear alone (~15-31); consider
tree res nodes (res_nodes exists) or charm mods in crafted gear.

## 2026-12-10 — version tracking vs PoE2 1.0 (commit 501a364+)

- Today = 2026-12-10. PoE2 **1.0 Full Release launches 2026-12-11 11:00 PST**
  (pathofexile2.com/fullrelease): new Duelist class + 2 ascendancies, Shadow
  returns, 40+ new uniques, reworks. PoB2 dev does NOT have 1.0 data yet
  (latest tree version = 0_5, 8 classes in our dump).
- Local runtime updated to PoB2 dev `8909711e5eb8ff5fd212d4787eb84cf1f380eb1`
  (2026-12-10; our old pin was 0ed218c, 1 commit behind). LuaJIT pin
  `2460b3ff...` unchanged in PoB2's Dockerfile → our /tmp/luajit-install stays valid.
- Data re-dumped to /tmp/pob2-data from 8909711 (969 gems, 1547 bases, 8 classes).
- Smoke test on new dev: Sunder/Witch1 DPS=833, Fireball DPS=412 — OK.
- setup_runtime.sh clones PoB2 `dev` HEAD (shallow) → to get 1.0 data after
  launch: `git -C $RUNTIME_DIR/pob2 pull` (or re-run setup_runtime.sh), then
  re-run dump_data.lua into $RUNTIME_DIR/data, restart serve.py.
  TODO after launch: verify new tree version (likely 1_0), new classes
  (Duelist, Shadow, Marauder, Templar), new gems/uniques, re-run smoke test.

## 2026-12-10 — archetype system (Infernalist-quality builds)

New `data/archetypes.json`: per-ascendancy build archetypes (Infernalist=ignite fire,
Stormweaver=lightning crit, Titan=phys slam, Pathfinder=poison, ...) + element/kind
fallbacks. Each defines: preferred skills, supports_pref, tree keywords, weapon/armour
mod priorities, description, config.

Pipeline changes (build_finder/pobgen):
- class mode orders candidate skills by archetype pref; keywords come from archetype.
- NEW polish phase (inside the pool): top-N proposals are rebuilt around their
  ascendancy archetype — archetype gear prios, alloc_with_ascendancy, supports with
  pref-first ordering, hill-climb with max(iters*4, 12) iterations.
- pick_mods: empty-weights mods are global (eligible everywhere); weapon slots also
  match the specific wkey ("wand", "mace", ...); within a mod group the earliest
  priority pattern wins over raw tier (fixes all-elem being crushed by chaos res).
- resist groups: only specific resists are excluded per slot, so all-elem stays
  available on amulet/rings.
- spell weapons prefer wand/focus (they carry spell mods).
- enemy level defaults to 84.

Verified (Witch/Witch1 Infernalist, craft+variants): Firestorm 12208 DPS (was ~990
generic), Fireball 5552, supports = Fire Penetration II / Elemental Focus / Fire
Attunement / Controlled Destruction / Supercritical, resists 47/47/47/75 effective,
budget/mid/endgame variants 3577/4572/5552 (Fireball). Report shows archetype card
(title, mechanic, description) + interactive tree per build.

## 2026-12-10/11 — ascendancy bug fix, Mobalytics-like tree, Lightning Warp archetype

1. **Ascendancy points bug fixed**: tree nodes carry `ascendancyName`; bfs_allocate now
   takes `allow_ascendancy` (main tree never allocates ascendancy nodes; asc start only
   its own cluster). `alloc_ascendancy_nodes` greedily picks the best 8 keyword-scored
   nodes of the CHOSEN ascendancy. hill_climb swaps exclude ascendancy nodes.
   Verified: Witch/Witch1 alloc = 111 main + exactly 8 Infernalist nodes.
2. **Tree UI**: initial view = bounding box of allocated nodes (like Mobalytics build
   pages), ascendancy nodes highlighted purple with [Ascendancy] label, hover/click
   info panel, notable labels, band tabs, pan/zoom.
3. **Hand-researched archetype `skill:Lightning Warp`** (from 0.5 LW-Infernalist builds:
   Pyromantic Pact + Bringer of Flame => all damage incl. lightning contributes to
   ignite; low-life/ES, crit, triggers, culling). Skill-specific archetypes now take
   precedence in get_archetype. Mode skill=Lightning Warp proposes Witch/Infernalist
   25.9k DPS (Sorceress/Stormweaver 32.6k #1), res 43/43/43/75, supports
   Lightning Penetration/Elemental Focus/Lightning Attunement/Esh's Prowess/Supercritical.

## 2026-12-11 — config fix (typed attrs), charges, trigger groups, dps_score

- **BUG**: PoB2 config `<Input>` needs typed attributes (boolean=/number=/string=),
  not value= — ALL config inputs were silently ignored (enemy level, boss, charges).
  make_config_xml now emits typed attrs and defaults usePower/Frenzy/EnduranceCharges=true.
- make_build_xml / make_roadmap_xml accept `extra_groups` (trigger setups like
  Cast on Critical + Comet) — emitted on the endgame skillset of the PoB code.
- archetypes can define `extra_groups` (skill:Lightning Warp = CoA Fireball ignite +
  CoC Comet). build_finder.arch_extra_groups resolves them; evaluate/make_proposal/
  hill-climb/polish thread them through.
- dps_score = max(TotalDPS, WithIgniteDPS, FullDPS) used for ranking + hill-climb score.
- report shows TotalDPS / FullDPS / WithIgniteDPS / Crit and ranks by effective DPS.

Measured LW Infernalist (Witch/Witch1, lvl 90, budget rares): 25.9k hit DPS
(budget 16.5k / mid 21k / endgame 25.9k), crit 14%, res 43/43/43/75. Triggers are in
the PoB code but PoB FullDPS does not count them at 14% crit. Reaching 200k-2M needs
the real high-end mechanics: crit cap + CoC chains, Bringer-of-Flame ignite magnitude,
uniques (Blackflame, Rite of Passage...), mana stacking — i.e. curated guide templates
with uniques, next step.

## 2026-12-11 — combo knowledge base + per-band test harness

- `data/combos.json`: KB auto-extracted from game data (337 damage supports with
  req_level/tags/family, 255 damage uniques, 658 damage notables/keystones) +
  12 researched mechanics (Bringer of Flame ignite, Flammability/Fulmination,
  exposure, Controlled Destruction, crit scaling, trigger chains, culling,
  Kalandra's Touch, Rite of Passage, Blackflame, +gem levels, pen) each with
  level_band + budget + source.
- `tools/test_combos.py`: validates KB with real PoB evals per (skill, level band):
  picks supports available at that band (KB req_level), evaluates all in parallel,
  writes data/combos_report.json. Measured LW: 1694 (lvl20) -> 3699 (60) -> 6985 (90)
  base; best supports = Supercritical / Pinpoint Critical. Fireball: 340 -> 711 -> 1294.
- pobgen.load_combos(); "more" supports get +3 in _support_relevance.
- report.py: "Combos & mécaniques" table per build (matched to archetype).
- Verified via API: mode skill LW -> Witch/Infernalist 19.7k DPS with
  Supercritical/Pinpoint Critical picked (KB boost), combos section in report.

## 2026-12-11 — full knowledge base (data/kb/), regenerable each patch

`tools/build_kb.py` analyzes the raw dump (dump_data.lua output) into data/kb/:
- tree_analysis.json: all 4914 nodes classified (offense per element/kind, ailments,
  crit, pen, defense, mana, speed, cooldown, charges, minion...), 33 keystones,
  notables by category, per-ascendancy node lists, class/ascendancy starts.
- gems_analysis.json: 969 gems = 394 actives / 557 supports / 8 triggers
  (Cast on X), each with role, element, tags, req_level, family, quality, desc, cats.
- uniques_analysis.json: 423 uniques with slot, mods, hints (element/kind/warp/ring...),
  offense/defense cats, farm source; by_slot index.
- mods_analysis.json: 2550 mods with slot eligibility (weightKeys), tiers, group,
  cats, craft cost; top offense mods per slot (ilvl>=70).
- bases_analysis.json: best bases per type per slot.
- index.json: counts, top keystones, top offense notables, triggers, essences.

Patch update procedure: update PoB2 dev clone (git pull), re-run dump_data.lua into
$RUNTIME_DIR/data, then `python3 tools/build_kb.py --data $RUNTIME_DIR/data`
(setup_runtime.sh now chains this automatically). Commit data/kb/ with the patch note.

## Session 2026-12-11 (post-compaction #2) — exploration Infernalist + guides curatés

### Vérité terrain (PoB headless = fiable)
- Import du build 1.0 réel **KingPinUwU LW Spellslinger Infernalist** (pobarchives `9N3wMMnB`, pobb.in `-32XW6y3oRNo`) : mesuré **TotalDPS 4 674 521 / FullDPS 6 015 165**, crit 53.8%, CritMulti 13.9x, IgniteDPS 210k, lvl 97, 131 pts arbre. → Notre pipeline PoB mesure correctement ; l'écart venait de nos builds auto.
- **Variante budget** (tous les uniques remplacés par des rares craftés via pick_mods) : **3,09M DPS** — le gear unique n'est PAS le facteur limitant, c'est l'arbre + les gemmes.
- Décomposition de l'écart (mêmes items budget) :
  - gemmes génériques LW+5 supports, arbre kingpin : 237k (et crit 0 sans base)
  - gemmes kingpin (triggers CoC/CoA/CoB/CoA, Spellslinger BL), notre arbre 111 pts BFS : 468k
  - les deux + rares : 3,09M ; + uniques lvl 97 : 4,67M

### Mécaniques 0.5/1.0 découvertes (corrigées dans la KB)
- **Wands = 0 base crit en 0.5** (`weapon.CritChanceBase` absent). Seul `+#% to Critical Hit Chance` (mod BASE) crée du crit. Wording 0.5 : « Critical Hit Chance » / « Critical Damage Bonus » (PAS « Strike »). `GEAR_PRIORITIES` corrigé en conséquence (pobgen.py).
- **Immolate = support ATTAQUE uniquement** (requireSkillTypes {Attack, CrossbowAmmoSkill}) — ne link pas les sorts.
- **Stormfire 0.5** = « ennemis Shocked take 20% of Ignite damage as Lightning » (pas « lightning can ignite »).
- Ignite = Flammability buildup (hitAvg/enemyThreshold × mult + flat, cap 100, stack 8s). Ignite III = +200% MORE chance to ignite final.
- Supports 0.5 = 1 row de level, scalent avec la qualité (quality=20). Actives scalent avec le level.
- Setup LW meta : LW + Rakiata's Flow / Esh's Radiance / Extraction / Deliberation / Magnified Area II ; triggers CoC double Comet, CoA double Comet, CoA Arc, CoB Comet ; Spellslinger + Ball Lightning. Keystones : Chaos Inoculation, Pyromantic Pact, Bringer of Flame, Critical Overload, Altered Flesh, Grinning Immolation.

### Nouveautés code
- `tools/guides.py` : import de vrais PoB (XML/pobb.in) → `data/guides.json` + `data/guides/<id>.xml` (+ `_budget.xml` auto-généré) ; `run <id>` émet un JSON compatible build_finder (stats full + budget mesurés, arbre, craft plan, code PoB).
- `tools/serve.py` : nouveau mode **guide** dans l'UI (`mode=guide&guide=<id>`) → rapport identique aux builds auto. Guide dispo : `infernalist_lw_spellslinger`.
- `tools/build_combos.py` : regénère `data/combos.json` (manifest + `combos_*_NNN.json` parts ≤45 Ko) depuis `data/kb/` + 12 mécaniques researchées corrigées 1.0. `pobgen.load_combos()` lit le manifest.
- `data/archetypes.json` : `skill:Lightning Warp` = vrai setup 1.0 (supports + extra_groups triggers) avec stats mesurées dans la description.
- `tools/report.py` : tolérant aux mécaniques `desc`/`effect`.
- **Bug fix** : l'ancien `data/combos.json` était tronqué à 49 688 octets (corruption read_file) aussi bien en local que sur origin → reconstruit et splitté.

### Serveur
- `tools/serve.py` sur :8765 (process tools.process). Redémarrage : tuer le PID qui écoute sur 8765 (`ss -ltnp | grep 8765`) puis `tools.process.start` avec env `POB2_DATA=/tmp/pob2-data POB2_DIR=/tmp/pob2 LUAJIT_BIN=/tmp/luajit-install/bin/luajit CLIBS_DIR=/tmp/lua-clibs`.
- Test end-to-end OK : `/api/options` liste le guide ; POST `mode=guide&guide=infernalist_lw_spellslinger` → `/report` rend le build (1,5 Mo HTML, arbre SVG, combos, variantes budget/endgame, code PoB copiable).

### Cibles DPS user : 200k budget / 2M+ confort
- Atteint : budget rares 3,09M (mais avec arbre 131 pts + keystones). Le générateur auto (arbre BFS 111 pts sans keystones) reste ~10-26k → prochaine étape : keystones + flat crit + supports spécialisés dans le finder auto.
