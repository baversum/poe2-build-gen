#!/usr/bin/env python3
"""search_m3.py — M3: multi-archetype search with tree hill-climbing + Pareto output.

For each (class, active skill) archetype:
  1. pick PoB2-compatible supports, keep those with measured +DPS
  2. init tree: BFS from class start toward matching notables
  3. hill-climb: swap weakest allocated leaf node for the best adjacent
     candidate (connectivity-checked), keep swap if score improves
Then: Pareto front over (TotalDPS, Life) across all archetypes, top-N with
PoB export codes.

Usage:
  python3 tools/search_m3.py --element fire --classes Witch,Sorceress \
      --skills Fireball,Flameblast,Firestorm --level 90 --iters 5 --top 10
"""
import argparse
import json
import os
import sys
from collections import deque

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pobclient import PobDaemon  # noqa: E402
import pobgen  # noqa: E402

WEAPON_KW = {
    "spell": ["Spell Damage", "Cast Speed", "Critical", "Elemental Damage", "Area"],
    "attack": ["Physical Damage", "Attack Speed", "Critical", "Elemental Damage", "Area"],
}
ELEM_KW = {"fire": "Fire", "cold": "Cold", "lightning": "Lightning", "chaos": "Chaos", "physical": "Physical"}


def node_value(node, keywords) -> float:
    text = (str(node.get("dn") or "") + " " + " ".join(node.get("stats") or [])).lower()
    v = sum(2.0 for kw in keywords if kw.lower() in text)
    if node.get("isNotable"):
        v *= 3
    elif node.get("isKeystone"):
        v *= 4
    return v


def connected_after_removal(nodes, allocated, start_id, victim) -> bool:
    """True if allocated - {victim} is still connected to start_id."""
    rest = allocated - {victim}
    if start_id == victim:
        return False
    seen = {start_id}
    q = deque([start_id])
    while q:
        cur = q.popleft()
        for nxt in nodes[cur].get("connections", []):
            if nxt in rest and nxt not in seen:
                seen.add(nxt)
                q.append(nxt)
    return len(seen) == len(rest)


def hill_climb(pob, make_xml, nodes, start_id, allocated, points, keywords, iters, score_fn):
    """Greedy swaps; returns (best_allocated, best_stats)."""
    allocated = set(allocated)
    stats = pob.eval_xml(make_xml(sorted(allocated)))
    best_score = score_fn(stats)
    best_alloc = set(allocated)
    for _ in range(iters):
        if len(allocated) < points:
            break
        # weakest removable leaf (non-notable first)
        removable = [n for n in allocated
                     if n != start_id and not nodes[n].get("isNotable")
                     and connected_after_removal(nodes, allocated, start_id, n)]
        if not removable:
            break
        removable.sort(key=lambda n: node_value(nodes[n], keywords))
        victim = removable[0]
        # best addable candidate: adjacent to allocated, not allocated
        addable = set()
        for n in allocated:
            for c in nodes[n].get("connections", []):
                if c in nodes and c not in allocated:
                    addable.add(c)
        if not addable:
            break
        addable = sorted(addable, key=lambda n: -node_value(nodes[n], keywords))
        improved = False
        for cand in addable[:5]:
            trial = (allocated - {victim}) | {cand}
            st = pob.eval_xml(make_xml(sorted(trial)))
            sc = score_fn(st)
            if sc > best_score:
                best_score = sc
                best_alloc = set(trial)
                allocated = set(trial)
                stats = st
                improved = True
                break
        if not improved:
            # try removing victim without adding (frees a point, rarely useful) -> stop
            break
    return best_alloc, stats


def pareto_front(results, dps_key="TotalDPS", life_key="Life"):
    front = []
    for r in results:
        dominated = False
        for o in results:
            if o is r:
                continue
            if (o[dps_key] >= r[dps_key] and o[life_key] >= r[life_key]
                    and (o[dps_key] > r[dps_key] or o[life_key] > r[life_key])):
                dominated = True
                break
        if not dominated:
            front.append(r)
    return front


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--element", default="fire")
    ap.add_argument("--classes", default="Witch,Sorceress")
    ap.add_argument("--skills", default="")  # empty = all active skills with the element tag
    ap.add_argument("--level", type=int, default=90)
    ap.add_argument("--iters", type=int, default=5)
    ap.add_argument("--top", type=int, default=10)
    ap.add_argument("--max-supports", type=int, default=10)
    ap.add_argument("--no-gear", action="store_true")
    ap.add_argument("--data", default=os.environ.get("POB2_DATA") or
                    os.path.join(os.environ.get("RUNTIME_DIR", "/tmp/poe2-build-gen-runtime"), "data"))
    args = ap.parse_args()

    pobgen.DATA_DIR = args.data
    d = pobgen.load_data(args.data)
    classes = [c.strip() for c in args.classes.split(",") if c.strip()]
    if args.skills:
        skill_names = [s.strip() for s in args.skills.split(",") if s.strip()]
    else:
        skill_names = [g["name"] for g in d["gems"]
                       if not g.get("isSupport") and isinstance(g.get("tags"), dict)
                       and g["tags"].get(args.element) and g["tags"].get("grants_active_skill")]
    points = max(args.level - 1, 1)
    elem_kw = ELEM_KW.get(args.element, args.element.capitalize())

    results = []
    with PobDaemon() as pob:
        for cls_name in classes:
            cls = d["classes"][cls_name]
            for skill_name in skill_names:
                try:
                    active = pobgen.find_gem(skill_name)
                except ValueError:
                    continue
                tags = set(active.get("tags", {}).keys())
                if args.element not in tags:
                    continue
                kind = "attack" if "attack" in tags else "spell"
                keywords = [elem_kw, "Damage", "Critical"] + WEAPON_KW.get(kind, [])
                gear = None if args.no_gear else pobgen.default_gear(tags, args.level)

                # supports
                cands = pobgen.supports_for_active(active, max_supports=args.max_supports)
                base_gem = {"name": active["name"], "gem_id": active["id"],
                            "skill_id": active["skillId"], "level": min(args.level, 20)}

                def make_xml_sup(alloc, sup_combo):
                    gems = [dict(base_gem)] + [
                        {"name": s["name"], "gem_id": s["id"], "skill_id": s["skillId"],
                         "level": min(args.level, 20)} for s in sup_combo]
                    return pobgen.make_build_xml(cls_name, None, args.level, gems, alloc, items=gear)

                st0 = pob.eval_xml(make_xml_sup([], []))
                base_dps = st0.get("TotalDPS", 0)
                good = []
                for s in cands:
                    st = pob.eval_xml(make_xml_sup([], [s]))
                    delta = st.get("TotalDPS", 0) - base_dps
                    if delta > 0:
                        good.append((delta, s))
                good.sort(key=lambda x: -x[0])
                best_supports = [s for _, s in good[:4]]
                print(f"[{cls_name}/{skill_name}] base DPS={base_dps:.0f} "
                      f"+supports={[s['name'] for s in best_supports]}", file=sys.stderr)

                def make_xml_final(alloc):
                    return make_xml_sup(alloc, best_supports)

                score_fn = lambda st: st.get("TotalDPS", 0) + st.get("Life", 0) * 5

                notables = {n["id"] for n in d["nodes"].values()
                            if n.get("isNotable") and any(
                                kw.lower() in (str(n.get("dn") or "") + " ".join(n.get("stats") or [])).lower()
                                for kw in [elem_kw, "Spell Damage", "Damage"])}
                alloc0 = pobgen.bfs_allocate(d["nodes"], cls["startNodeId"], points, prefer=notables)
                best_alloc, best_stats = hill_climb(
                    pob, make_xml_final, d["nodes"], cls["startNodeId"], alloc0, points,
                    keywords, args.iters, score_fn)
                xml = make_xml_final(sorted(best_alloc))
                results.append({
                    "class": cls_name, "skill": skill_name,
                    "supports": [s["name"] for s in best_supports],
                    "TotalDPS": best_stats.get("TotalDPS", 0),
                    "Life": best_stats.get("Life", 0),
                    "EnergyShield": best_stats.get("EnergyShield", 0),
                    "Mana": best_stats.get("Mana", 0),
                    "FireResist": best_stats.get("FireResist"),
                    "ColdResist": best_stats.get("ColdResist"),
                    "LightningResist": best_stats.get("LightningResist"),
                    "ChaosResist": best_stats.get("ChaosResist"),
                    "nodes": len(best_alloc),
                    "pob_code": pobgen.encode_pob(xml),
                })
                print(f"[{cls_name}/{skill_name}] after climb: DPS={best_stats.get('TotalDPS',0):.0f} "
                      f"Life={best_stats.get('Life',0):.0f}", file=sys.stderr)

    front = pareto_front(results)
    front.sort(key=lambda r: -r["TotalDPS"])
    print(json.dumps(front[: args.top], indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
