#!/usr/bin/env python3
"""test_combos.py — validate the combo knowledge base with real PoB evals.

For each (skill, level band), picks the best supports available at that level
(req_level <= band) from the KB, evaluates them in PoB, and records the DPS.
Output: data/combos_report.json + stdout table. This is the "many tests across
possibilities, per level band" harness.

Usage:
  python3 tools/test_combos.py [--skills "Lightning Warp,Fireball,Sunder"] \
      [--bands 1,20,40,60,80,90] [--workers 4]
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pobgen  # noqa: E402
from pobclient import PobDaemon  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--skills", default="Lightning Warp,Fireball,Sunder")
    ap.add_argument("--bands", default="1,20,40,60,80,90")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--data", default=os.environ.get("POB2_DATA", "/tmp/pob2-data"))
    ap.add_argument("--cls", default="Witch")
    ap.add_argument("--ascend", default=None)
    ap.add_argument("--out", default=os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "data", "combos_report.json"))
    args = ap.parse_args()

    pobgen.DATA_DIR = args.data
    d = pobgen.load_data(args.data)
    cls = d["classes"][args.cls]
    kb = pobgen.load_combos()
    kb_sups = {s["name"]: s for s in kb.get("supports", [])}
    bands = [int(b) for b in args.bands.split(",")]
    report = {"skills": {}, "kb_sizes": {k: len(v) for k, v in kb.items() if isinstance(v, list)}}

    from pobclient import PobPool
    with PobPool(workers=args.workers) as pob:
        for skill_name in [s.strip() for s in args.skills.split(",") if s.strip()]:
            try:
                active = pobgen.find_gem(skill_name)
            except ValueError:
                print(f"skill not found: {skill_name}", file=sys.stderr)
                continue
            tags = set(active.get("tags") or {})
            tags = set(tags.keys()) if isinstance(tags, dict) else set(tags)
            elem = next((e for e in ("fire", "cold", "lightning", "chaos", "physical") if e in tags), None)
            arch = pobgen.get_archetype(args.cls, args.ascend, active)
            wt = pobgen.gem_weapon_types(active)
            cands = pobgen.supports_for_active(active, max_supports=200)
            entry = {"element": elem, "archetype": arch.get("key"), "bands": {}}
            for band in bands:
                points = max(band - 1, 1) + (30 if band >= 90 else 0)
                alloc = pobgen.bfs_allocate(d["nodes"], cls["startNodeId"], points)
                if args.ascend:
                    alloc = pobgen.bfs_allocate(d["nodes"], cls["startNodeId"], max(points - 8, 1))
                gear, _ = pobgen.crafted_gear(tags, band, element=elem, weapon_types=wt,
                                              arch_prios=arch)
                lvl = min(band, 20)
                base = [{"name": active["name"], "gem_id": active["id"],
                         "skill_id": active["skillId"], "level": lvl, "quality": 20}]
                config = pobgen.make_config_xml(enemy_level=min(band + 4, 84))
                # supports available at this band (KB req_level) ranked by relevance
                avail = [g for g in cands
                         if kb_sups.get(g.get("name"), {}).get("req_level", 1) <= max(band, 1)
                         or g.get("reqLevel", 1) <= max(band, 1)]
                avail = avail[:8]
                xml0 = pobgen.make_build_xml(args.cls, args.ascend, band, base, alloc,
                                             items=gear, config=config)
                st0 = pob.eval_xml(xml0)
                results = []
                xmls = []
                for s in avail:
                    g = base + [{"name": s["name"], "gem_id": s["id"], "skill_id": s["skillId"],
                                 "level": lvl, "quality": 20}]
                    xmls.append(pobgen.make_build_xml(args.cls, args.ascend, band, g, alloc,
                                                      items=gear, config=config))
                for s, st in zip(avail, pob.map_eval(xmls) if xmls else []):
                    results.append({"support": s["name"],
                                    "dps": round(st.get("TotalDPS") or 0, 1),
                                    "delta": round((st.get("TotalDPS") or 0) - (st0.get("TotalDPS") or 0), 1)})
                results.sort(key=lambda r: -r["dps"])
                entry["bands"][str(band)] = {
                    "base_dps": round(st0.get("TotalDPS") or 0, 1),
                    "best": results[:5],
                }
                print(f"[{skill_name} lvl {band}] base={st0.get('TotalDPS'):.0f} "
                      f"best={[(r['support'], r['dps']) for r in results[:3]]}")
            report["skills"][skill_name] = entry

    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w") as f:
        json.dump(report, f, indent=1, ensure_ascii=False)
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
