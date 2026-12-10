#!/usr/bin/env python3
"""search_m2.py — M2: single-archetype build generator + search.

Given a class and an active skill, enumerate support-gem combos (tag matching),
greedily path the passive tree toward matching notables, evaluate every
candidate headless through the PoB daemon, and print the top-N builds
with PoB export codes.

Usage:
  python3 tools/search_m2.py --class Warrior --skill Fireball --level 90 \
      --top 5 --support-combos 12 --data /tmp/pob2-data
"""
import argparse
import itertools
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pobclient import PobDaemon  # noqa: E402
import pobgen  # noqa: E402

# keyword -> archetype hints for notable selection (matched against node dn/stats text)
ELEMENT_KEYWORDS = {
    "fire": ["Fire", "Ignite", "Burning"],
    "cold": ["Cold", "Chill", "Freeze", "Frost"],
    "lightning": ["Lightning", "Shock", "Electrocute"],
    "physical": ["Physical", "Bleed", "Impale"],
    "chaos": ["Chaos", "Poison"],
}


def node_text(node) -> str:
    parts = [str(node.get("dn") or ""), " ".join(node.get("stats") or [])]
    return " ".join(parts)


def pick_notables(nodes, active_tags, max_notables=6):
    """Notables whose text matches the active skill's elemental/attack tags."""
    keywords = []
    for tag in active_tags:
        keywords += ELEMENT_KEYWORDS.get(tag, [])
    if not keywords:
        keywords = ["Damage", "Critical", "Defences", "Life", "Resist"]
    scored = []
    for n in nodes.values():
        if not n.get("isNotable"):
            continue
        text = node_text(n)
        hits = sum(1 for kw in keywords if kw.lower() in text.lower())
        if hits:
            scored.append((hits, n["id"]))
    scored.sort(reverse=True)
    return {nid for _, nid in scored[:max_notables]}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--class", dest="cls", default="Warrior")
    ap.add_argument("--skill", default="Fireball")
    ap.add_argument("--ascend", default=None, help="ascendancy internal id (e.g. SmithOfKitava)")
    ap.add_argument("--level", type=int, default=90)
    ap.add_argument("--top", type=int, default=5)
    ap.add_argument("--support-combos", type=int, default=12, help="how many support combos to try")
    ap.add_argument("--supports-per-combo", type=int, default=4)
    ap.add_argument("--notables", type=int, default=6)
    ap.add_argument("--no-gear", action="store_true", help="skip the default budget item set")
    ap.add_argument("--data", default=os.environ.get("POB2_DATA") or
                    os.path.join(os.environ.get("RUNTIME_DIR", "/tmp/poe2-build-gen-runtime"), "data"))
    args = ap.parse_args()

    pobgen.DATA_DIR = args.data
    d = pobgen.load_data(args.data)
    cls = d["classes"][args.cls]
    active = pobgen.find_gem(args.skill)
    active_tags = set(active.get("tags", {}).keys())
    points = max(args.level - 1, 1)

    # tree: path toward matching notables first, then fill (same for all candidates;
    # per-candidate tree search is M3)
    notables = pick_notables(d["nodes"], active_tags, args.notables)
    allocated = pobgen.bfs_allocate(d["nodes"], cls["startNodeId"], points, prefer=notables)
    print(f"class={args.cls} skill={args.skill} level={args.level} points={points} "
          f"allocated={len(allocated)} notables_targeted={sorted(notables)}", file=sys.stderr)

    # supports: PoB2-compatible ones only (requireSkillTypes matching), then
    # keep those that actually raise DPS when socketed alone (evaluated)
    gear = None if args.no_gear else pobgen.default_gear(active_tags, args.level)
    candidates = pobgen.supports_for_active(active, max_supports=20)
    print(f"{len(candidates)} PoB2-compatible supports for {args.skill}", file=sys.stderr)

    results = []
    with PobDaemon() as pob:
        def ev(gems):
            xml = pobgen.make_build_xml(args.cls, args.ascend, args.level, gems,
                                        allocated, items=gear)
            return pob.eval_xml(xml)

        base_gem = {"name": active["name"], "gem_id": active["id"],
                    "skill_id": active["skillId"], "level": min(args.level, 20)}
        base_stats = ev([base_gem])
        base_dps = base_stats.get("TotalDPS", 0)
        print(f"base DPS={base_dps:.1f}", file=sys.stderr)

        # filter supports by measured delta DPS
        good = []
        for s in candidates:
            g = [base_gem, {"name": s["name"], "gem_id": s["id"],
                            "skill_id": s["skillId"], "level": min(args.level, 20)}]
            st = ev(g)
            delta = st.get("TotalDPS", 0) - base_dps
            if delta > 0:
                good.append((delta, s))
        good.sort(key=lambda x: -x[0])
        supports = [s for _, s in good[:8]]
        print(f"supports with +DPS: {[s['name'] for s in supports]}", file=sys.stderr)

        combos = list(itertools.combinations(supports, min(args.supports_per_combo, len(supports))))[: args.support_combos]
        if not combos:
            combos = [()]
        print(f"{len(combos)} support combos", file=sys.stderr)
        for combo in combos:
            gems = [dict(base_gem)]
            for s in combo:
                gems.append({"name": s["name"], "gem_id": s["id"],
                             "skill_id": s["skillId"], "level": min(args.level, 20)})
            xml = pobgen.make_build_xml(args.cls, args.ascend, args.level, gems,
                                        allocated, items=gear)
            stats = pob.eval_xml(xml)
            if "__error" in stats:
                print(f"  eval error: {stats['__error'][:100]}", file=sys.stderr)
                continue
            score = stats.get("TotalDPS", 0) * (1 + min(stats.get("Life", 0), 5000) / 5000)
            results.append({
                "supports": [s["name"] for s in combo],
                "score": score,
                "TotalDPS": stats.get("TotalDPS", 0),
                "Life": stats.get("Life", 0),
                "Mana": stats.get("Mana", 0),
                "FireResist": stats.get("FireResist"),
                "ColdResist": stats.get("ColdResist"),
                "LightningResist": stats.get("LightningResist"),
                "ChaosResist": stats.get("ChaosResist"),
                "Speed": stats.get("Speed"),
                "pob_code": pobgen.encode_pob(xml),
            })
    results.sort(key=lambda r: -r["score"])
    out = results[: args.top]
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
