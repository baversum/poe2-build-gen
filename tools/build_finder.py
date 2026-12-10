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

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pobclient import PobDaemon  # noqa: E402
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


def alloc_with_ascendancy(d, cls, ascend_internal_id, points):
    """Allocate ascendancy nodes first (up to 8 asc points), then main tree."""
    asc_pts = min(8, max(points // 4, 0)) if ascend_internal_id else 0
    allocated = []
    if ascend_internal_id:
        asc = next((a for a in cls["ascendancies"] if a["internalId"] == ascend_internal_id), None)
        if asc and asc.get("startNodeId") in d["nodes"]:
            allocated += pobgen.bfs_allocate(d["nodes"], asc["startNodeId"], asc_pts,
                                             ordered=True)
    remaining = points - len(allocated)
    if remaining > 0:
        allocated += pobgen.bfs_allocate(d["nodes"], cls["startNodeId"], remaining,
                                         ordered=True)
    # dedupe, keep order
    seen = set()
    out = []
    for n in allocated:
        if n not in seen:
            seen.add(n)
            out.append(n)
    return out


def evaluate(pob, cls_name, ascend, active, supports, allocated, gear, level):
    gems = [{"name": active["name"], "gem_id": active["id"],
             "skill_id": active["skillId"], "level": min(level, 20)}]
    for s in supports:
        gems.append({"name": s["name"], "gem_id": s["id"], "skill_id": s["skillId"],
                     "level": min(level, 20)})
    xml = pobgen.make_build_xml(cls_name, ascend, level, gems, allocated, items=gear)
    return pob.eval_xml(xml), xml


def best_supports(pob, cls_name, ascend, active, allocated, gear, level, max_cands=10, top=4):
    base_gem = [{"name": active["name"], "gem_id": active["id"],
                 "skill_id": active["skillId"], "level": min(level, 20)}]
    xml0 = pobgen.make_build_xml(cls_name, ascend, level, base_gem, allocated, items=gear)
    base_dps = pob.eval_xml(xml0).get("TotalDPS", 0)
    good = []
    for s in pobgen.supports_for_active(active, max_supports=max_cands):
        g = base_gem + [{"name": s["name"], "gem_id": s["id"], "skill_id": s["skillId"],
                         "level": min(level, 20)}]
        xml = pobgen.make_build_xml(cls_name, ascend, level, g, allocated, items=gear)
        st = pob.eval_xml(xml)
        delta = st.get("TotalDPS", 0) - base_dps
        if delta > 0:
            good.append((delta, s))
    good.sort(key=lambda x: -x[0])
    return [s for _, s in good[:top]], base_dps


def make_proposal(pob, cls_name, ascend, active, supports, allocated, gear, level,
                  element, kind):
    stats, _ = evaluate(pob, cls_name, ascend, active, supports, allocated, gear, level)
    bands = pobgen.roadmap_bands(pobgen.load_data()["nodes"],
                                  pobgen.load_data()["classes"][cls_name]["startNodeId"],
                                  max(level - 1, 1), element=element, kind=kind,
                                  supports=supports)
    roadmap_xml = pobgen.make_roadmap_xml(cls_name, ascend, bands, items=gear)
    return {
        "class": cls_name,
        "ascendancy": ascend,
        "skill": active["name"],
        "supports": [s["name"] for s in supports],
        "stats": {k: stats.get(k) for k in ("TotalDPS", "Life", "EnergyShield", "Mana",
                                             "FireResist", "ColdResist", "LightningResist",
                                             "ChaosResist", "Speed", "Armour")},
        "tree_points": len(allocated),
        "roadmap": [{"band": b["title"], "level": b["level"], "skill": b["skill"],
                     "tree_points": len(b["nodes"])} for b in bands],
        "pob_code": pobgen.encode_pob(roadmap_xml),
    }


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
    ap.add_argument("--with-ascend", action="store_true", help="also try ascendancies")
    ap.add_argument("--data", default=os.environ.get("POB2_DATA") or
                    os.path.join(os.environ.get("RUNTIME_DIR", "/tmp/poe2-build-gen-runtime"), "data"))
    args = ap.parse_args()

    pobgen.DATA_DIR = args.data
    d = pobgen.load_data(args.data)
    level = args.level
    points = max(level - 1, 1)
    proposals = []

    with PobDaemon() as pob:
        if args.mode == "class":
            cls_name = args.cls or "Witch"
            cls = d["classes"][cls_name]
            pool = pobgen.active_skills(args.element, None)
            pool.sort(key=pobgen.gem_attr_req)
            skills = pool[-args.max_skills:] if len(pool) > args.max_skills else pool
            for active in skills:
                tags = set(active.get("tags", {}).keys())
                kind = "attack" if "attack" in tags else ("spell" if "spell" in tags else None)
                elem = args.element or next((e for e in ("fire", "cold", "lightning", "chaos", "physical") if e in tags), None)
                kw = [elem.capitalize() if elem else "Damage", "Damage", "Critical"]
                if kind == "spell":
                    kw += ["Spell Damage", "Cast Speed"]
                elif kind == "attack":
                    kw += ["Attack Damage", "Attack Speed"]
                notables = notables_for(d["nodes"], kw)
                allocated = pobgen.bfs_allocate(d["nodes"], cls["startNodeId"], points, prefer=notables)
                gear = pobgen.default_gear(tags, level)
                supports, _ = best_supports(pob, cls_name, None, active, allocated, gear, level)
                p = make_proposal(pob, cls_name, None, active, supports, allocated, gear,
                                  level, elem, kind)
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
                kw = [elem.capitalize() if elem else "Damage", "Damage"]
                notables = notables_for(d["nodes"], kw)
                allocated = pobgen.bfs_allocate(d["nodes"], cls["startNodeId"], points, prefer=notables)
                gear = pobgen.default_gear(tags, level)
                supports, _ = best_supports(pob, cls_name, None, active, allocated, gear, level)
                stats, _ = evaluate(pob, cls_name, None, active, supports, allocated, gear, level)
                if stats.get("TotalDPS", 0) <= 0:
                    continue
                p = make_proposal(pob, cls_name, None, active, supports, allocated, gear,
                                  level, elem, kind)
                proposals.append(p)
                print(f"[{cls_name}/{args.skill}] DPS={(p['stats'].get('TotalDPS') or 0):.0f} "
                      f"Life={(p['stats'].get('Life') or 0):.0f}", file=sys.stderr)
                if args.with_ascend:
                    for asc in cls["ascendancies"][:2]:
                        alloc_a = alloc_with_ascendancy(d, cls, asc["internalId"], points)
                        supports_a, _ = best_supports(pob, cls_name, asc["internalId"], active,
                                                       alloc_a, gear, level, max_cands=6, top=3)
                        st, _ = evaluate(pob, cls_name, asc["internalId"], active, supports_a,
                                         alloc_a, gear, level)
                        if st.get("TotalDPS", 0) > stats.get("TotalDPS", 0) * 1.05:
                            pa = make_proposal(pob, cls_name, asc["internalId"], active,
                                               supports_a, alloc_a, gear, level, elem, kind)
                            proposals.append(pa)
                            print(f"  +asc {asc['internalId']}: DPS={(pa['stats'].get('TotalDPS') or 0):.0f}",
                                  file=sys.stderr)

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
                    gear = pobgen.default_gear(tags, level, unique=u["name"])
                    notables = notables_for(d["nodes"], [elem.capitalize() if elem else "Damage", "Damage"])
                    allocated = pobgen.bfs_allocate(d["nodes"], cls["startNodeId"], points,
                                                    prefer=notables)
                    supports, _ = best_supports(pob, cls_name, None, active, allocated, gear,
                                                level, max_cands=6, top=3)
                    p = make_proposal(pob, cls_name, None, active, supports, allocated, gear,
                                      level, elem, kind)
                    p["unique"] = u["name"]
                    proposals.append(p)
                    print(f"[{cls_name}/{active['name']}+{u['name']}] DPS={(p['stats'].get('TotalDPS') or 0):.0f} "
                          f"Life={(p['stats'].get('Life') or 0):.0f}", file=sys.stderr)

    proposals.sort(key=lambda p: -(p["stats"].get("TotalDPS") or 0))
    out = proposals[: args.top]
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
