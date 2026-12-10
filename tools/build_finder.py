#!/usr/bin/env python3
"""build_finder.py — propose builds from a class, a skill, or a unique.

Modes:
  --mode class   --class Witch [--element fire]   -> best builds for this class
  --mode skill   --skill Fireball                  -> classes/ascendancies that
                                                      make this skill viable
  --mode unique  --unique Blackflame              -> builds built around this unique

Every proposal includes: class, ascendancy, active skill, supports, key stats,
a leveling roadmap (skill + points per level band) and one PoB export code
(the code contains all roadmap specs).

Usage:
  python3 tools/build_finder.py --mode class --class Witch --element fire --top 3
  python3 tools/build_finder.py --mode skill --skill Fireball --top 5
  python3 tools/build_finder.py --mode unique --unique Blackflame --top 3
"""
import argparse
import json
import os
import re
import sys
from collections import deque

RES_NODE_RE = re.compile(r"^\+(\d+)% to (?:all Elemental|[A-Za-z]+) Resistance$")


def res_nodes(nodes, per_elem=8):
    """Nodes granting the PLAYER +X% resistance, balanced across elements.
    Strict match per stat line (excludes minion/totem/aura/penetration variants).
    Returns {id: value}."""
    by_elem = {"fire": {}, "cold": {}, "lightning": {}, "chaos": {}, "all": {}}
    for node in nodes.values():
        for line in node.get("stats") or []:
            m = RES_NODE_RE.match(line.strip())
            if not m:
                continue
            v = int(m.group(1)) * (3 if node.get("isNotable") else 1)
            elem = "all" if "all Elemental" in line else line.split("to ")[-1].replace(" Resistance", "").lower()
            by_elem.setdefault(elem, {})[node["id"]] = by_elem.setdefault(elem, {}).get(node["id"], 0) + v
    out = {}
    for elem, d in by_elem.items():
        for nid, v in sorted(d.items(), key=lambda kv: -kv[1])[:per_elem]:
            out[nid] = max(out.get(nid, 0), v)
    return out

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pobclient import PobDaemon, PobPool  # noqa: E402
import pobgen  # noqa: E402

# unique mod text -> (element, kind) hints
UNIQUE_KW = [
    (r"ignite|burning|fire", "fire"), (r"chill|freeze|cold|frost", "cold"),
    (r"shock|lightning|electroc", "lightning"), (r"poison|chaos", "chaos"),
    (r"bleed|impale|physical", "physical"),
]
UNIQUE_KIND = [
    (r"minion|skeleton|golem", "minion"), (r"totem", "totem"),
    (r"\bmine\b", "mine"), (r"\btrap\b", "trap"), (r"curse", "curse"),
    (r"herald|aura", "aura"), (r"warcry", "warcry"), (r"melee", "melee"),
    (r"projectile", "projectile"), (r"\bspell\b", "spell"), (r"\battack\b", "attack"),
    (r"channel", "channel"),
]


def unique_hints(unique_name: str):
    d = pobgen.load_data()
    u = d["uniques_by_name"].get(unique_name)
    if not u:
        raise ValueError(f"unique not found: {unique_name}")
    text = " ".join(u["mods"]).lower()
    elements = [e for pat, e in UNIQUE_KW if re.search(pat, text)]
    kinds = [k for pat, k in UNIQUE_KIND if re.search(pat, text)]
    return u, (elements[0] if elements else None), (kinds[0] if kinds else None)


def notables_for(nodes, keywords, max_n=6):
    scored = []
    for n in nodes.values():
        if not n.get("isNotable"):
            continue
        text = (str(n.get("dn") or "") + " " + " ".join(n.get("stats") or [])).lower()
        hits = sum(1 for kw in keywords if kw.lower() in text)
        if hits:
            scored.append((hits, n["id"]))
    scored.sort(reverse=True)
    return {nid for _, nid in scored[:max_n]}


def node_value(node, keywords) -> float:
    text = (str(node.get("dn") or "") + " " + " ".join(node.get("stats") or [])).lower()
    v = sum(2.0 for kw in keywords if kw.lower() in text)
    if node.get("isNotable"):
        v *= 3
    elif node.get("isKeystone"):
        v *= 4
    return v


def connected_after_removal(nodes, allocated, start_id, victim) -> bool:
    rest = allocated - {victim}
    if start_id == victim:
        return False
    seen = {start_id}
    q = deque([start_id])
    while q:
        cur = q.popleft()
        for nxt in pobgen.node_links(nodes, cur):
            if nxt in rest and nxt not in seen:
                seen.add(nxt)
                q.append(nxt)
    return len(seen) == len(rest)


def hill_climb_pool(pool, make_xml, nodes, start_id, allocated, keywords, iters,
                    score_fn, top_cands=5):
    """Tree hill-climbing with parallel candidate evaluation.
    Each iteration: swap the weakest removable leaf for the best adjacent
    candidate; candidates are evaluated in parallel, best improving swap wins."""
    allocated = set(allocated)
    stats = pool.eval_xml(make_xml(sorted(allocated)))
    best_score = score_fn(stats)
    for _ in range(iters):
        removable = [n for n in allocated
                     if n != start_id and not nodes[n].get("isNotable")
                     and connected_after_removal(nodes, allocated, start_id, n)]
        if not removable:
            break
        removable.sort(key=lambda n: node_value(nodes[n], keywords))
        victim = removable[0]
        addable = set()
        for n in allocated:
            for c in pobgen.node_links(nodes, n):
                if c in nodes and c not in allocated and not pobgen.is_ascendancy_node(nodes[c]):
                    addable.add(c)
        if not addable:
            break
        addable = sorted(addable, key=lambda n: -node_value(nodes[n], keywords))[:top_cands]
        trials = [(allocated - {victim}) | {c} for c in addable]
        xmls = [make_xml(sorted(t)) for t in trials]
        results = pool.map_eval(xmls)
        best_i = max(range(len(trials)), key=lambda i: score_fn(results[i]))
        if score_fn(results[best_i]) > best_score:
            best_score = score_fn(results[best_i])
            allocated = set(trials[best_i])
            stats = results[best_i]
        else:
            break
    return sorted(allocated), stats


def alloc_with_ascendancy(d, cls, ascend_internal_id, points, keywords=None):
    """Allocate up to 8 ascendancy points in the CHOSEN ascendancy only
    (greedy by keyword score), then fill the main tree (ascendancy nodes of
    other ascendancies are never allocatable)."""
    allocated = []
    if ascend_internal_id:
        asc = next((a for a in cls["ascendancies"] if a.get("internalId") == ascend_internal_id), None)
        if asc and asc.get("startNodeId") in d["nodes"]:
            allocated += pobgen.alloc_ascendancy_nodes(
                d["nodes"], asc.get("name"), asc["startNodeId"], n=8, keywords=keywords)
    remaining = points - len(allocated)
    if remaining > 0:
        allocated += pobgen.bfs_allocate(d["nodes"], cls["startNodeId"], remaining,
                                         ordered=True)
    seen = set()
    out = []
    for n in allocated:
        if n not in seen:
            seen.add(n)
            out.append(n)
    return out


def arch_extra_groups(arch: dict, level: int) -> list:
    """Resolve archetype extra_groups (list of gem-name lists) into gem dicts."""
    out = []
    for grp in (arch or {}).get("extra_groups") or []:
        g = []
        for name in grp:
            try:
                gem = pobgen.find_gem(name)
            except ValueError:
                continue
            g.append({"name": gem["name"], "gem_id": gem["id"], "skill_id": gem["skillId"],
                      "level": min(level, 20), "quality": 20})
        if g:
            out.append(g)
    return out


def dps_score(st) -> float:
    """Effective DPS: best of hit / ignite / full (triggers)."""
    return max(st.get("TotalDPS") or 0, st.get("WithIgniteDPS") or 0, st.get("FullDPS") or 0)


def evaluate(pob, cls_name, ascend, active, supports, allocated, gear, level, config="<Config/>",
             extra_groups=None):
    gems = [{"name": active["name"], "gem_id": active["id"],
             "skill_id": active["skillId"], "level": min(level, 20), "quality": 20}]
    for s in supports:
        gems.append({"name": s["name"], "gem_id": s["id"], "skill_id": s["skillId"],
                     "level": min(level, 20), "quality": 20})
    xml = pobgen.make_build_xml(cls_name, ascend, level, gems, allocated, items=gear,
                                config=config, extra_groups=extra_groups)
    return pob.eval_xml(xml), xml


def best_supports(pool, cls_name, ascend, active, allocated, gear, level,
                  max_cands=10, top=4, config="<Config/>", pref=None):
    base_gem = [{"name": active["name"], "gem_id": active["id"],
                 "skill_id": active["skillId"], "level": min(level, 20), "quality": 20}]
    xml0 = pobgen.make_build_xml(cls_name, ascend, level, base_gem, allocated, items=gear,
                                 config=config)
    base_dps = pool.eval_xml(xml0).get("TotalDPS", 0)
    cands = pobgen.supports_for_active(active, max_supports=200)
    if pref:
        prefset = {x.lower() for x in pref}
        cands.sort(key=lambda g: 0 if (g.get("name") or "").lower() in prefset else 1)
    cands = cands[:max_cands]
    xmls = []
    for s in cands:
        g = base_gem + [{"name": s["name"], "gem_id": s["id"], "skill_id": s["skillId"],
                         "level": min(level, 20), "quality": 20}]
        xmls.append(pobgen.make_build_xml(cls_name, ascend, level, g, allocated, items=gear,
                                          config=config))
    results = pool.map_eval(xmls) if xmls else []
    good = []
    for s, st in zip(cands, results):
        delta = st.get("TotalDPS", 0) - base_dps
        if delta > 0:
            good.append((delta, s))
    good.sort(key=lambda x: -x[0])
    # dedupe by gem family: PoB keeps only the best gem of a family anyway
    chosen, chosen_families = [], set()
    for _, s in good:
        fam = set((s.get("grantedEffect") or {}).get("gemFamily") or [])
        if fam & chosen_families:
            continue
        chosen.append(s)
        chosen_families |= fam
        if len(chosen) >= top:
            break
    return chosen, base_dps


def make_proposal(pob, cls_name, ascend, active, supports, allocated, gear, level,
                  element, kind, config="<Config/>", craft_plan=None, variants=None,
                  required=None, leveling=None, archetype=None, extra_groups=None):
    stats, _ = evaluate(pob, cls_name, ascend, active, supports, allocated, gear, level,
                        config=config, extra_groups=extra_groups)
    bands = pobgen.roadmap_bands(pobgen.load_data()["nodes"],
                                  pobgen.load_data()["classes"][cls_name]["startNodeId"],
                                  max(level - 1, 1), element=element, kind=kind,
                                  supports=supports)
    # the endgame band must use the proposal's main skill (+ its supports),
    # so the exported PoB code matches the reported endgame stats
    if bands:
        main_gems = [{"name": active["name"], "gem_id": active["id"],
                      "skill_id": active["skillId"], "level": min(level, 20), "quality": 20}]
        for sp in (supports or [])[:5]:
            main_gems.append({"name": sp["name"], "gem_id": sp["id"],
                              "skill_id": sp["skillId"], "level": min(level, 20), "quality": 20})
        bands[-1]["gems"] = main_gems
        bands[-1]["skill"] = active["name"]
    item_sets = None
    if variants:
        item_sets = [(v["name"], v["gear"]) for v in variants] + [("endgame", gear)]
        item_sets = list({t: g for t, g in item_sets}.items())  # dedupe by name keep order
    roadmap_xml = pobgen.make_roadmap_xml(cls_name, ascend, bands, items=gear, config=config,
                                          item_sets=item_sets, extra_groups=extra_groups)
    prop = {
        "class": cls_name,
        "ascendancy": ascend,
        "skill": active["name"],
        "supports": [s["name"] for s in supports],
        "stats": {k: stats.get(k) for k in ("TotalDPS", "FullDPS", "WithIgniteDPS", "IgniteDPS",
                                             "Life", "EnergyShield", "Mana",
                                             "FireResist", "ColdResist", "LightningResist",
                                             "ChaosResist", "Speed", "Armour", "CritChance")},
        "tree_points": len(allocated),
        "allocated": sorted(int(n) for n in allocated),
        "roadmap": [{"band": b["title"], "level": b["level"], "skill": b["skill"],
                     "tree_points": len(b["nodes"]),
                     "nodes": sorted(int(n) for n in b["nodes"])} for b in bands],
        "pob_code": pobgen.encode_pob(roadmap_xml),
    }
    if craft_plan:
        prop["craft_plan"] = craft_plan
    if variants:
        prop["variants"] = [{k: v[k] for k in ("name", "label", "cost", "stats")} for v in variants]
    if required:
        prop["required"] = required
    if leveling:
        prop["leveling_uniques_optional"] = leveling
    if archetype:
        prop["archetype"] = {k: archetype.get(k) for k in ("key", "title", "mechanic", "description")}
    return prop


def choose_ascendancy(pool, cls_name, active, supports, gear, level, config, d, points, kw):
    """Try no-ascendancy + every ascendancy of the class, return the best
    (ascend_id, allocated). Parallel across the pool."""
    cls = d["classes"][cls_name]
    cands = [(None, pobgen.bfs_allocate(d["nodes"], cls["startNodeId"], points,
                                        prefer={n: 1 for n in notables_for(d["nodes"], kw)} | res_nodes(d["nodes"])))]
    for asc in cls["ascendancies"]:
        if not asc.get("internalId"):
            continue  # the "None" entry
        alloc = alloc_with_ascendancy(d, cls, asc["internalId"], points, kw)
        cands.append((asc["internalId"], alloc))
    xmls = []
    for asc_id, alloc in cands:
        gems = [{"name": active["name"], "gem_id": active["id"],
                 "skill_id": active["skillId"], "level": min(level, 20)}]
        for sp in supports:
            gems.append({"name": sp["name"], "gem_id": sp["id"], "skill_id": sp["skillId"],
                         "level": min(level, 20)})
        xmls.append(pobgen.make_build_xml(cls_name, asc_id, level, gems, alloc,
                                          items=gear, config=config))
    results = pool.map_eval(xmls)
    def score(st):
        return (st.get("TotalDPS") or 0) + (st.get("Life") or 0) * 5
    best_i = max(range(len(cands)), key=lambda i: score(results[i]))
    return cands[best_i][0], cands[best_i][1], results[best_i]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["class", "skill", "unique"], required=True)
    ap.add_argument("--class", dest="cls", default=None)
    ap.add_argument("--skill", default=None)
    ap.add_argument("--unique", default=None)
    ap.add_argument("--element", default=None)
    ap.add_argument("--classes", default=None, help="comma list (skill mode)")
    ap.add_argument("--level", type=int, default=90)
    ap.add_argument("--top", type=int, default=3)
    ap.add_argument("--max-skills", type=int, default=5)
    ap.add_argument("--with-ascend", action="store_true", help="test all ascendancies, keep best")
    ap.add_argument("--ascend", default=None, help="force this ascendancy internalId (e.g. Witch1)")
    ap.add_argument("--workers", type=int, default=4, help="parallel PoB2 daemons")
    ap.add_argument("--craft", action="store_true",
                    help="gear from the real mod pool + craft plan (M4) instead of budget rares")
    ap.add_argument("--boss", choices=["Boss", "Pinnacle", "Uber"], default=None,
                    help="config: enemy is a boss of this tier")
    ap.add_argument("--enemy-level", type=int, default=None, help="config: enemy level")
    ap.add_argument("--variants", default="",
                    help="comma list of budget tiers to evaluate and embed as ItemSets "
                         "(budget,mid,endgame); empty = endgame only")
    ap.add_argument("--iters", type=int, default=0,
                    help="tree hill-climbing iterations per proposal (0=off)")
    ap.add_argument("--data", default=os.environ.get("POB2_DATA") or
                    os.path.join(os.environ.get("RUNTIME_DIR", "/tmp/poe2-build-gen-runtime"), "data"))
    args = ap.parse_args()

    pobgen.DATA_DIR = args.data
    d = pobgen.load_data(args.data)
    level = args.level
    points = max(level - 1, 1) + 30  # + ~30 quest passive points at endgame
    proposals = []

    pool_cls = PobPool
    with pool_cls(workers=args.workers) as pob:
        config = pobgen.make_config_xml(boss=args.boss, enemy_level=args.enemy_level or 84)

        def make_gear(tags, unique=None, elem=None, wtypes=None, arch=None):
            if args.craft:
                return pobgen.crafted_gear(tags, level, unique=unique, element=elem,
                                           weapon_types=wtypes, arch_prios=arch)
            return pobgen.default_gear(tags, level, unique=unique, weapon_types=wtypes,
                                       arch_prios=arch), None

        variant_tiers = [t.strip() for t in args.variants.split(",") if t.strip()]

        def make_variants(tags, unique=None, elem=None, supports=None, wtypes=None, arch=None):
            """Evaluate each budget tier; returns list of variant dicts."""
            out = []
            for tier in variant_tiers:
                if tier not in pobgen.BUDGET_TIERS:
                    continue
                g, plan, cost = pobgen.crafted_gear_variant(tags, level, unique=unique,
                                                            element=elem, tier=tier,
                                                            weapon_types=wtypes, arch_prios=arch)
                st, _ = evaluate(pob, last_cls[0], last_ascend[0], active_ref[0], supports or [],
                                 last_alloc[0], g, level, config=config)
                out.append({"name": tier, "label": pobgen.BUDGET_TIERS[tier]["label"],
                            "gear": g, "craft_plan": plan, "cost": cost, "stats": {
                                k: st.get(k) for k in ("TotalDPS", "Life", "EnergyShield",
                                                       "FireResist", "ColdResist",
                                                       "LightningResist", "ChaosResist")}})
            return out

        # mutable refs used by make_variants (set before each call)
        last_cls = [None]
        last_ascend = [None]
        last_alloc = [[]]
        active_ref = [None]

        def leveling_opts(elem, kind):
            if args.craft or True:
                return pobgen.leveling_uniques(elem, kind, n=5)
            return []

        def maybe_climb(cls_name, ascend, active, allocated, gear, kw):
            """Optionally hill-climb the tree; returns (allocated, stats)."""
            if args.iters <= 0:
                return allocated, None
            gems = [{"name": active["name"], "gem_id": active["id"],
                     "skill_id": active["skillId"], "level": min(args.level, 20)}]
            def make_xml(alloc):
                return pobgen.make_build_xml(cls_name, ascend, args.level, gems, alloc,
                                            items=gear)
            def score_fn(st):
                res = sum(min(st.get(k) or 0, 75) for k in
                          ("FireResist", "ColdResist", "LightningResist", "ChaosResist"))
                return dps_score(st) + (st.get("Life") or 0) * 5 + res * 40
            alloc2, st = hill_climb_pool(pob, make_xml, d["nodes"],
                                         d["classes"][cls_name]["startNodeId"],
                                         allocated, kw, args.iters, score_fn)
            return alloc2, st

        if args.mode == "class":
            cls_name = args.cls or "Witch"
            cls = d["classes"][cls_name]
            pool = pobgen.active_skills(args.element, None)
            dmg = [g for g in pool
                   if not (set(g.get("tags") or {}) & {"buff", "aura", "herald", "meta", "warcry", "curse"})]
            if dmg:
                pool = dmg
            # archetype-driven skill preference when ascendancy/element is known
            arch0 = pobgen.get_archetype(cls_name, args.ascend,
                                         {"tags": {args.element: True}} if args.element else None)
            pref_skills = arch0.get("skills") or []
            if pref_skills:
                by_name = {g.get("name"): g for g in pool}
                ordered = [by_name[n] for n in pref_skills if n in by_name]
                ordered += [g for g in pool if g.get("name") not in pref_skills]
                skills = ordered[:args.max_skills]
            else:
                pool.sort(key=pobgen.gem_attr_req)
                skills = pool[-args.max_skills:] if len(pool) > args.max_skills else pool
            for active in skills:
                tags = set(active.get("tags", {}).keys())
                kind = "attack" if "attack" in tags else ("spell" if "spell" in tags else None)
                elem = args.element or next((e for e in ("fire", "cold", "lightning", "chaos", "physical") if e in tags), None)
                arch = pobgen.get_archetype(cls_name, args.ascend, active)
                kw = list(arch.get("keywords") or [])
                kw += ["Damage", "Critical", "Resistance", "maximum Life"]
                if kind == "spell":
                    kw += ["Spell Damage", "Cast Speed"]
                elif kind == "attack":
                    kw += ["Attack Damage", "Attack Speed"]
                notables = {n: 1 for n in notables_for(d["nodes"], kw)}; notables.update(res_nodes(d["nodes"]))
                allocated = pobgen.bfs_allocate(d["nodes"], cls["startNodeId"], points, prefer=notables)
                gear, plan = make_gear(tags, elem=elem, wtypes=pobgen.gem_weapon_types(active), arch=arch)
                allocated, _ = maybe_climb(cls_name, None, active, allocated, gear, kw)
                supports, _ = best_supports(pob, cls_name, None, active, allocated, gear,
                                            level, max_cands=40, top=5, config=config)
                ascend = None
                if args.ascend:
                    ascend = args.ascend
                    allocated = alloc_with_ascendancy(d, cls, ascend, points, kw)
                elif args.with_ascend:
                    ascend, allocated, _ = choose_ascendancy(pob, cls_name, active, supports,
                                                             gear, level, config, d, points, kw)
                variants = None
                if args.craft and variant_tiers:
                    last_cls[0], last_ascend[0], last_alloc[0], active_ref[0] = cls_name, ascend, allocated, active
                    variants = make_variants(tags, elem=elem, supports=supports, wtypes=pobgen.gem_weapon_types(active))
                p = make_proposal(pob, cls_name, ascend, active, supports, allocated, gear,
                                  level, elem, kind, config=config, craft_plan=plan,
                                  variants=variants, leveling=leveling_opts(elem, kind),
                                  archetype=arch, extra_groups=arch_extra_groups(arch, level))
                proposals.append(p)
                print(f"[{cls_name}/{active['name']}] DPS={(p['stats'].get('TotalDPS') or 0):.0f} "
                      f"Life={(p['stats'].get('Life') or 0):.0f} sup={p['supports']}", file=sys.stderr)

        elif args.mode == "skill":
            active = pobgen.find_gem(args.skill)
            tags = set(active.get("tags", {}).keys())
            kind = "attack" if "attack" in tags else ("spell" if "spell" in tags else None)
            elem = next((e for e in ("fire", "cold", "lightning", "chaos", "physical") if e in tags), None)
            class_names = [c.strip() for c in args.classes.split(",")] if args.classes else list(d["classes"].keys())
            for cls_name in class_names:
                cls = d["classes"][cls_name]
                arch = pobgen.get_archetype(cls_name, args.ascend, active)
                kw = list(arch.get("keywords") or []) + [elem.capitalize() if elem else "Damage", "Damage", "Resistance", "maximum Life"]
                notables = {n: 1 for n in notables_for(d["nodes"], kw)}; notables.update(res_nodes(d["nodes"]))
                allocated = pobgen.bfs_allocate(d["nodes"], cls["startNodeId"], points, prefer=notables)
                gear, plan = make_gear(tags, elem=elem, wtypes=pobgen.gem_weapon_types(active), arch=arch)
                allocated, _ = maybe_climb(cls_name, None, active, allocated, gear, kw)
                supports, _ = best_supports(pob, cls_name, None, active, allocated, gear,
                                            level, max_cands=40, top=5, config=config,
                                            pref=arch.get("supports_pref"))
                stats, _ = evaluate(pob, cls_name, None, active, supports, allocated, gear,
                                    level, config=config)
                if stats.get("TotalDPS", 0) <= 0:
                    continue
                ascend = None
                if args.ascend:
                    ascend = args.ascend
                    allocated = alloc_with_ascendancy(d, cls, ascend, points, kw)
                elif args.with_ascend:
                    ascend, allocated, _ = choose_ascendancy(pob, cls_name, active, supports,
                                                             gear, level, config, d, points, kw)
                variants = None
                if args.craft and variant_tiers:
                    last_cls[0], last_ascend[0], last_alloc[0], active_ref[0] = cls_name, ascend, allocated, active
                    variants = make_variants(tags, elem=elem, supports=supports, wtypes=pobgen.gem_weapon_types(active))
                p = make_proposal(pob, cls_name, ascend, active, supports, allocated, gear,
                                  level, elem, kind, config=config, craft_plan=plan,
                                  variants=variants, leveling=leveling_opts(elem, kind),
                                  archetype=arch, extra_groups=arch_extra_groups(arch, level))
                proposals.append(p)
                print(f"[{cls_name}/{args.skill}] DPS={(p['stats'].get('TotalDPS') or 0):.0f} "
                      f"Life={(p['stats'].get('Life') or 0):.0f}", file=sys.stderr)

        elif args.mode == "unique":
            u, elem, kind_hint = unique_hints(args.unique)
            print(f"unique {u['name']} ({u['slot']}) hints: element={elem} kind={kind_hint}",
                  file=sys.stderr)
            pool = pobgen.active_skills(elem, None)
            if kind_hint in ("spell", "attack", "minion", "totem", "melee"):
                pool2 = pobgen.active_skills(elem, None)
                pool = [g for g in pool2 if kind_hint in (g.get("tags") or {})] or pool
            pool.sort(key=pobgen.gem_attr_req)
            skills = pool[-args.max_skills:] if len(pool) > args.max_skills else pool
            class_names = [c.strip() for c in args.classes.split(",")] if args.classes else list(d["classes"].keys())
            for cls_name in class_names:
                cls = d["classes"][cls_name]
                for active in skills[:3]:
                    tags = set(active.get("tags", {}).keys())
                    kind = "attack" if "attack" in tags else ("spell" if "spell" in tags else None)
                    gear, plan = make_gear(tags, unique=u["name"], elem=elem, wtypes=pobgen.gem_weapon_types(active))
                    kw2 = [elem.capitalize() if elem else "Damage", "Damage", "Resistance", "maximum Life"]
                    notables = {n: 1 for n in notables_for(d["nodes"], kw2)}; notables.update(res_nodes(d["nodes"]))
                    allocated = pobgen.bfs_allocate(d["nodes"], cls["startNodeId"], points,
                                                    prefer=notables)
                    allocated, _ = maybe_climb(cls_name, None, active, allocated, gear, kw2)
                    supports, _ = best_supports(pob, cls_name, None, active, allocated, gear,
                                                level, max_cands=40, top=5, config=config)
                    ascend = args.ascend
                    if ascend:
                        allocated = alloc_with_ascendancy(d, cls, ascend, points, kw)
                    variants = None
                    if args.craft and variant_tiers:
                        last_cls[0], last_ascend[0], last_alloc[0], active_ref[0] = cls_name, None, allocated, active
                        variants = make_variants(tags, unique=u["name"], elem=elem, supports=supports, wtypes=pobgen.gem_weapon_types(active))
                    req = [{"name": u["name"], "slot": u["slot"],
                            "why": "build-enabling unique — required from the start of this build",
                            "est_cost": "check trade (build-defining)"}]
                    p = make_proposal(pob, cls_name, ascend, active, supports, allocated, gear,
                                      level, elem, kind, config=config, craft_plan=plan,
                                      variants=variants, required=req,
                                      leveling=leveling_opts(elem, kind))
                    p["unique"] = u["name"]
                    proposals.append(p)
                    print(f"[{cls_name}/{active['name']}+{u['name']}] DPS={(p['stats'].get('TotalDPS') or 0):.0f} "
                          f"Life={(p['stats'].get('Life') or 0):.0f}", file=sys.stderr)

        proposals.sort(key=lambda p: -dps_score(p["stats"]))
        if any((p["stats"].get("TotalDPS") or 0) > 0 for p in proposals):
            proposals = [p for p in proposals if (p["stats"].get("TotalDPS") or 0) > 0]
        seen = set()
        deduped = []
        for p in proposals:
            key = json.dumps([p.get("stats"), p.get("skill"), p.get("ascendancy"),
                              [c.get("base") for c in (p.get("craft_plan") or [])]],
                             sort_keys=True, default=str)
            if key in seen:
                continue
            seen.add(key)
            deduped.append(p)

        # --- polish: rebuild top proposals around their ascendancy archetype ---
        # (archetype keywords + gear prios + preferred supports + longer hill-climb)
        def polish(p):
            active = pobgen.find_gem(p["skill"])
            tags = set(active.get("tags", {}).keys())
            kind = "attack" if "attack" in tags else ("spell" if "spell" in tags else None)
            elem = next((e for e in ("fire", "cold", "lightning", "chaos", "physical") if e in tags), None)
            arch = pobgen.get_archetype(p["class"], p.get("ascendancy"), active)
            kw = list(arch.get("keywords") or []) + ["Damage", "Critical", "Resistance", "maximum Life"]
            cls = d["classes"][p["class"]]
            gear2, plan2 = make_gear(tags, elem=elem, wtypes=pobgen.gem_weapon_types(active),
                                     arch=arch)
            if p.get("ascendancy"):
                allocated2 = alloc_with_ascendancy(d, cls, p["ascendancy"], points, kw)
            else:
                notables = {n: 1 for n in notables_for(d["nodes"], kw)}
                notables.update(res_nodes(d["nodes"]))
                allocated2 = pobgen.bfs_allocate(d["nodes"], cls["startNodeId"], points,
                                                 prefer=notables)
            supports2, _ = best_supports(pob, p["class"], p.get("ascendancy"), active,
                                         allocated2, gear2, level, max_cands=40, top=5,
                                         config=config, pref=arch.get("supports_pref"))
            # longer hill-climb for the polished tree
            gems = [{"name": active["name"], "gem_id": active["id"],
                     "skill_id": active["skillId"], "level": min(level, 20), "quality": 20}]
            for s_ in supports2:
                gems.append({"name": s_["name"], "gem_id": s_["id"], "skill_id": s_["skillId"],
                             "level": min(level, 20), "quality": 20})
            xgroups = arch_extra_groups(arch, level)
            def make_xml(alloc):
                return pobgen.make_build_xml(p["class"], p.get("ascendancy"), level, gems, alloc,
                                            items=gear2, config=config, extra_groups=xgroups)
            def score_fn(st):
                res = sum(min(st.get(k) or 0, 75) for k in
                          ("FireResist", "ColdResist", "LightningResist", "ChaosResist"))
                return dps_score(st) + (st.get("Life") or 0) * 5 + res * 40
            allocated2, _ = hill_climb_pool(pob, make_xml, d["nodes"], cls["startNodeId"],
                                            allocated2, kw, max(args.iters * 4, 12), score_fn)
            variants2 = None
            if args.craft and variant_tiers:
                last_cls[0], last_ascend[0], last_alloc[0], active_ref[0] = \
                    p["class"], p.get("ascendancy"), allocated2, active
                variants2 = make_variants(tags, elem=elem, supports=supports2,
                                          wtypes=pobgen.gem_weapon_types(active), arch=arch)
            np = make_proposal(pob, p["class"], p.get("ascendancy"), active, supports2,
                               allocated2, gear2, level, elem, kind, config=config,
                               craft_plan=plan2, variants=variants2,
                               leveling=leveling_opts(elem, kind), archetype=arch,
                               extra_groups=xgroups)
            if p.get("unique"):
                np["unique"] = p["unique"]
            if p.get("required"):
                np["required"] = p["required"]
            print(f"[polish {p['class']}/{active['name']}/{arch.get('key')}] "
                  f"DPS={p['stats'].get('TotalDPS'):.0f} -> {np['stats'].get('TotalDPS'):.0f}",
                  file=sys.stderr)
            return np

        polished = []
        for p in deduped[: args.top]:
            try:
                polished.append(polish(p))
            except Exception as e:
                print(f"[polish failed: {e}]", file=sys.stderr)
                polished.append(p)
            polished.sort(key=lambda p: -dps_score(p["stats"]))
        out = polished
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
