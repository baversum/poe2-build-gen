#!/usr/bin/env python3
"""build_kb.py — build the full knowledge base from the raw game-data dump.

Reads the raw dump produced by tools/dump_data.lua (gems/tree/classes/bases/
uniques/mods/essences JSON in $POB2_DATA or --data) and writes an analyzed,
classified knowledge base to data/kb/:

  tree_analysis.json    every node classified (offense by element/kind, ailments,
                        crit, defense, mana, speed...), per-ascendancy notables,
                        keystones, adjacency
  gems_analysis.json    every gem: role (active/support/trigger), element, tags,
                        req level, gem family, quality scaling, description
  uniques_analysis.json every unique: slot, mods, classified hints (element/kind),
                        farm source
  mods_analysis.json    every mod: slot eligibility (weightKeys), tiers, group,
                        offense/defense classification, craft cost
  bases_analysis.json   bases per slot, best (highest req) per type
  index.json            summary + top lists (top notables per category, top
                        supports per element, best uniques per slot)

Regenerate after each game patch: re-run dump_data.lua, then this script.
Usage:
  python3 tools/build_kb.py [--data /tmp/pob2-data] [--out data/kb]
"""
import argparse
import json
import os
import re
import sys
from collections import Counter, defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)

ELEMS = ("fire", "cold", "lightning", "chaos", "physical")

NODE_CATS = [
    ("fire_damage", re.compile(r"fire damage", re.I)),
    ("cold_damage", re.compile(r"cold damage", re.I)),
    ("lightning_damage", re.compile(r"lightning damage", re.I)),
    ("chaos_damage", re.compile(r"chaos damage", re.I)),
    ("physical_damage", re.compile(r"physical damage", re.I)),
    ("elemental_damage", re.compile(r"elemental damage", re.I)),
    ("spell_damage", re.compile(r"spell damage|\bspell\b", re.I)),
    ("attack_damage", re.compile(r"attack damage|\battack\b", re.I)),
    ("projectile", re.compile(r"projectile", re.I)),
    ("melee", re.compile(r"melee", re.I)),
    ("crit", re.compile(r"crit", re.I)),
    ("ailment", re.compile(r"ailment", re.I)),
    ("ignite", re.compile(r"ignite", re.I)),
    ("shock", re.compile(r"shock", re.I)),
    ("chill_freeze", re.compile(r"chill|freeze", re.I)),
    ("poison_bleed", re.compile(r"poison|bleed", re.I)),
    ("life", re.compile(r"maximum life|\blife\b", re.I)),
    ("energy_shield", re.compile(r"energy shield", re.I)),
    ("armour", re.compile(r"armour", re.I)),
    ("evasion", re.compile(r"evasion", re.I)),
    ("block", re.compile(r"block", re.I)),
    ("resist", re.compile(r"resistance", re.I)),
    ("mana", re.compile(r"mana", re.I)),
    ("speed", re.compile(r"speed|cast speed|attack speed|movement", re.I)),
    ("aoe", re.compile(r"area of effect", re.I)),
    ("cooldown", re.compile(r"cooldown", re.I)),
    ("duration", re.compile(r"duration", re.I)),
    ("charges", re.compile(r"charge", re.I)),
    ("minion", re.compile(r"minion", re.I)),
    ("warcry_curse_aura", re.compile(r"warcry|curse|aura|herald", re.I)),
    ("penetration", re.compile(r"penetrat", re.I)),
    ("damage_taken", re.compile(r"damage taken|take .* damage", re.I)),
]

MOD_CATS = [
    ("offense_elem", re.compile(r"(fire|cold|lightning) damage|elemental damage", re.I)),
    ("offense_phys", re.compile(r"physical damage|adds .* physical", re.I)),
    ("offense_chaos", re.compile(r"chaos damage", re.I)),
    ("crit", re.compile(r"critical", re.I)),
    ("spell", re.compile(r"spell", re.I)),
    ("attack", re.compile(r"attack", re.I)),
    ("gem_levels", re.compile(r"level of .* skill", re.I)),
    ("penetration", re.compile(r"penetrat", re.I)),
    ("ailment", re.compile(r"ignite|shock|chill|freeze|poison|bleed|ailment", re.I)),
    ("life", re.compile(r"maximum life", re.I)),
    ("es", re.compile(r"energy shield", re.I)),
    ("armour", re.compile(r"armour", re.I)),
    ("evasion", re.compile(r"evasion", re.I)),
    ("resist", re.compile(r"resistance", re.I)),
    ("mana", re.compile(r"mana", re.I)),
    ("speed", re.compile(r"speed", re.I)),
    ("block", re.compile(r"block", re.I)),
]

UNIQUE_HINT_KW = [
    (r"\bfire\b|ignite|flammab", "fire"), (r"\bcold\b|chill|freeze", "cold"),
    (r"\blightning\b|shock", "lightning"), (r"\bchaos\b|poison", "chaos"),
    (r"\bphysical\b|bleed|impale", "physical"),
    (r"\bspell\b", "spell"), (r"\battack\b", "attack"), (r"\bminion\b|spectre", "minion"),
    (r"\btotem\b", "totem"), (r"\bmine\b", "mine"), (r"\btrap\b", "trap"),
    (r"\bcurse\b", "curse"), (r"herald|aura", "aura"), (r"warcry", "warcry"),
    (r"\bmelee\b", "melee"), (r"\bprojectile\b", "projectile"),
    (r"\bcrit", "crit"), (r"\bwarp\b|teleport", "warp"),
    (r"\bring\b|kalandra", "ring"), (r"\bamulet\b", "amulet"),
]


def classify(text, cats):
    return [name for name, rx in cats if rx.search(text or "")]


def write_json_split(path, obj, max_bytes=45000):
    """Write compact JSON; if the result would exceed max_bytes and obj is a list,
    split it into <stem>_000.json, _001.json, ... and write a manifest."""
    compact = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    if len(compact) <= max_bytes or not isinstance(obj, list):
        with open(path, "w") as f:
            f.write(compact)
        return [os.path.basename(path)]
    stem = path[:-5] if path.endswith(".json") else path
    parts = []
    chunk = []
    size = 2
    for item in obj:
        cj = json.dumps(item, ensure_ascii=False, separators=(",", ":"))
        if size + len(cj) + 1 > max_bytes and chunk:
            name = f"{os.path.basename(stem)}_{len(parts):03d}.json"
            with open(os.path.join(os.path.dirname(path), name), "w") as f:
                f.write("[" + ",".join(chunk) + "]")
            parts.append(name)
            chunk = []
            size = 2
        chunk.append(cj)
        size += len(cj) + 1
    if chunk:
        name = f"{os.path.basename(stem)}_{len(parts):03d}.json"
        with open(os.path.join(os.path.dirname(path), name), "w") as f:
            f.write("[" + ",".join(chunk) + "]")
        parts.append(name)
    # remove the unsplit file if it exists
    if os.path.exists(path):
        os.remove(path)
    return parts


def load(data, name, default):
    path = os.path.join(data, name)
    if not os.path.exists(path):
        return default
    with open(path) as f:
        return json.load(f)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=os.environ.get("POB2_DATA", "/tmp/pob2-data"))
    ap.add_argument("--out", default=os.path.join(REPO, "data", "kb"))
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)

    gems_raw = load(args.data, "gems.json", {"gems": []})["gems"]
    tree_raw = load(args.data, "tree.json", {"nodes": []})
    nodes = tree_raw.get("nodes", [])
    classes = load(args.data, "classes.json", [])
    bases = load(args.data, "bases.json", {"bases": []})["bases"]
    uniques = load(args.data, "uniques.json", {"uniques": []})["uniques"]
    mods = load(args.data, "mods.json", {"mods": []})["mods"]
    essences = load(args.data, "essences.json", {"essences": []})["essences"]
    skilltypes = load(args.data, "skilltypes.json", {})

    # ---------- tree analysis ----------
    tree_out = {"treeVersion": tree_raw.get("treeVersion"), "nodes": [], "by_ascendancy": {},
                "keystones": [], "notables_by_cat": defaultdict(list), "counts": {}}
    for n in nodes:
        text = (n.get("dn") or "") + " " + " ".join(n.get("stats") or []) + " " + " ".join(n.get("sd") or [])
        cats = classify(text, NODE_CATS)
        rec = {"id": n["id"], "name": n.get("dn"), "type": n.get("type"),
               "ascendancy": n.get("ascendancyName"), "cats": cats,
               "stats": (n.get("stats") or [])[:4], "links": n.get("linkedId") or []}
        tree_out["nodes"].append(rec)
        if n.get("type") == "Keystone":
            tree_out["keystones"].append(rec)
        if n.get("ascendancyName"):
            tree_out["by_ascendancy"].setdefault(n["ascendancyName"], []).append(rec)
        if n.get("isNotable") or n.get("type") == "Notable":
            for c in cats:
                tree_out["notables_by_cat"][c].append({"id": n["id"], "name": n.get("dn"),
                                                       "stats": rec["stats"][:2],
                                                       "asc": n.get("ascendancyName")})
    tree_out["counts"] = dict(Counter(n.get("type") for n in nodes))
    for c in tree_out["notables_by_cat"]:
        tree_out["notables_by_cat"][c] = tree_out["notables_by_cat"][c][:60]
    tree_out["notables_by_cat"] = dict(tree_out["notables_by_cat"])
    tree_out["classes"] = [{"name": c["name"], "startNodeId": c.get("startNodeId"),
                            "ascendancies": [{"name": a.get("name"),
                                             "internalId": a.get("internalId"),
                                             "startNodeId": a.get("startNodeId")}
                                            for a in c.get("ascendancies", [])]}
                           for c in classes]
    node_parts = write_json_split(os.path.join(args.out, "tree_nodes.json"),
                                  tree_out.pop("nodes"))
    tree_out["tree_nodes_parts"] = node_parts
    offense_notables = {c: v[:10] for c, v in tree_out.get("notables_by_cat", {}).items()
                        if c.endswith("damage") or c in ("crit", "ailment", "penetration")}
    # split big dict-of-lists sections into part files
    for key in ("by_ascendancy", "notables_by_cat"):
        section = tree_out.pop(key)
        parts = {}
        for sub, lst in section.items():
            safe = re.sub(r"[^A-Za-z0-9_-]+", "_", sub)
            parts[sub] = write_json_split(
                os.path.join(args.out, f"tree_{key}_{safe}.json"), lst)
        tree_out[key + "_parts"] = parts
    keystones_list = tree_out.get("keystones", [])
    kp = write_json_split(os.path.join(args.out, "tree_keystones.json"), keystones_list)
    tree_out["keystones_parts"] = kp
    tree_out["keystones"] = []  # contents live in the part files
    with open(os.path.join(args.out, "tree_analysis.json"), "w") as f:
        json.dump(tree_out, f, ensure_ascii=False, separators=(",", ":"))

    # ---------- gems analysis ----------
    gems_out = {"actives": [], "supports": [], "triggers": [], "counts": {}}
    for g in gems_raw:
        ge = g.get("grantedEffect") or {}
        desc = (ge.get("description") or g.get("description") or "").replace("\n", " ")
        tags = g.get("tags") or {}
        tags = sorted(tags.keys()) if isinstance(tags, dict) else sorted(tags)
        lv = ge.get("levels") or []
        req = lv[0].get("levelRequirement", 1) if lv and isinstance(lv[0], dict) else 1
        rec = {"name": g.get("name"), "id": g.get("id"), "skillId": g.get("skillId"),
               "gemType": g.get("gemType"), "tags": tags, "req_level": req,
               "family": ge.get("gemFamily") or [], "desc": desc[:300],
               "cats": classify(desc + " " + " ".join(tags), NODE_CATS),
               "elems": [e for e in ELEMS if e in tags],
               "isSupport": bool(g.get("isSupport")),
               "naturalMaxLevel": g.get("naturalMaxLevel")}
        if g.get("isSupport"):
            gems_out["supports"].append(rec)
        elif (g.get("name") or "").startswith("Cast on"):
            gems_out["triggers"].append(rec)
        elif "grants_active_skill" in tags:
            gems_out["actives"].append(rec)
    gems_out["counts"] = {"actives": len(gems_out["actives"]),
                          "supports": len(gems_out["supports"]),
                          "triggers": len(gems_out["triggers"])}
    gems_out["supports_by_elem"] = {
        e: [s["name"] for s in gems_out["supports"] if e in s["elems"]][:40] for e in ELEMS}
    parts = {}
    trigger_names = [t["name"] for t in gems_out["triggers"]]
    for key in ("actives", "supports", "triggers"):
        parts[key] = write_json_split(os.path.join(args.out, f"gems_{key}.json"),
                                      gems_out.pop(key))
    gems_out["parts"] = parts
    gems_out["trigger_names"] = trigger_names
    with open(os.path.join(args.out, "gems_analysis.json"), "w") as f:
        json.dump(gems_out, f, ensure_ascii=False)

    # ---------- uniques analysis ----------
    uniq_out = []
    for u in uniques:
        mods_text = " ".join(u.get("mods") or [])
        hints = [h for pat, h in UNIQUE_HINT_KW if re.search(pat, mods_text, re.I)]
        uniq_out.append({"name": u.get("name"), "slot": u.get("slot"),
                         "mods": mods_text[:400], "hints": sorted(set(hints)),
                         "cats": classify(mods_text, MOD_CATS), "source": u.get("source")})
    parts = write_json_split(os.path.join(args.out, "uniques_list.json"), uniq_out)
    with open(os.path.join(args.out, "uniques_analysis.json"), "w") as f:
        json.dump({"parts": parts,
                   "by_slot": {sl: [u["name"] for u in uniq_out if u["slot"] == sl]
                               for sl in sorted({u["slot"] for u in uniq_out})}},
                  f, ensure_ascii=False)

    # ---------- mods analysis ----------
    mods_out = []
    for m in mods:
        w = m.get("weights") or {}
        slots = sorted(k for k, v in w.items() if v > 0) or ["global"]
        mods_out.append({"id": m.get("id"), "text": m.get("text"), "group": m.get("group"),
                         "level": m.get("level"), "slots": slots,
                         "cats": classify(m.get("text"), MOD_CATS),
                         "cost": round((m.get("level", 1) ** 1.2) * 100.0 / (sum(w.values()) or 1), 2)})
    parts = write_json_split(os.path.join(args.out, "mods_list.json"), mods_out)
    with open(os.path.join(args.out, "mods_analysis.json"), "w") as f:
        json.dump({"parts": parts,
                   "top_offense_by_slot": {
                       slot: [m["text"] for m in mods_out
                              if slot in m["slots"] and any(c.startswith("offense") or c in ("crit", "gem_levels", "penetration") for c in m["cats"])
                              and m["level"] >= 70][:12]
                       for slot in sorted({s for m in mods_out for s in m["slots"]})}},
                  f, ensure_ascii=False)

    # ---------- bases analysis ----------
    by_slot = defaultdict(list)
    for b in bases:
        by_slot[b.get("type")].append(b)
    bases_out = {t: sorted(bs, key=lambda b: -((b.get("req") or {}).get("level", 0)))[:5]
                 for t, bs in sorted(by_slot.items())}
    with open(os.path.join(args.out, "bases_analysis.json"), "w") as f:
        json.dump({"by_type": {t: [{"name": b["name"], "req": (b.get("req") or {}).get("level", 0)}
                                   for b in bs] for t, bs in bases_out.items()}}, f, indent=1)

    # ---------- index / summary ----------
    index = {
        "treeVersion": tree_raw.get("treeVersion"),
        "counts": {"nodes": len(nodes), "gems": len(gems_raw), "uniques": len(uniques),
                   "mods": len(mods), "bases": len(bases), "essences": len(essences),
                   "classes": len(classes)},
        "top_keystones": [{"id": k["id"], "name": k["name"], "stats": k["stats"][:2]}
                          for k in keystones_list],
        "top_notables_offense": offense_notables,
        "triggers": gems_out.get("trigger_names") or [],
        "essences": [{"name": e.get("name"), "mods": str(e.get("mods"))[:150]} for e in essences][:40],
    }
    with open(os.path.join(args.out, "index.json"), "w") as f:
        json.dump(index, f, ensure_ascii=False, indent=1)

    print(f"KB written to {args.out}")
    print("counts:", index["counts"])
    print("keystones:", len(index["top_keystones"]), "| triggers:", index["triggers"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
