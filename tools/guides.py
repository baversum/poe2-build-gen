#!/usr/bin/env python3
"""guides.py — curated, imported PoB builds (data/guides.json) served by the UI.

Import a real PoB2 build (XML file or pobb.in/pob code), measure it headless
(full uniques + a budget variant where uniques are replaced by crafted rares),
and store everything needed to render it in the report:
  tools/guides.py import <id> --title "..." [--xml path | --code B64] [--main-group N]
  tools/guides.py run <id> [--workers 4]      # emits build_finder-compatible JSON on stdout
  tools/guides.py list
"""
import argparse
import base64
import json
import os
import re
import sys
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import pobgen
from pobclient import PobPool

DATA = os.path.join(ROOT, "data")
GUIDES_JSON = os.path.join(DATA, "guides.json")
GUIDES_DIR = os.path.join(DATA, "guides")
POB2_DATA = os.environ.get("POB2_DATA", "/tmp/pob2-data")

STAT_KEYS = ("TotalDPS", "FullDPS", "WithIgniteDPS", "IgniteDPS", "CombinedDPS",
             "Life", "EnergyShield", "Mana", "FireResist", "ColdResist",
             "LightningResist", "ChaosResist", "Speed", "Armour", "Ward",
             "CritChance", "CritMultiplier", "HitChance", "TotalEHP", "BlockChance")


def load_guides():
    if os.path.exists(GUIDES_JSON):
        return json.load(open(GUIDES_JSON))
    return {"guides": {}}


def save_guides(g):
    os.makedirs(DATA, exist_ok=True)
    json.dump(g, open(GUIDES_JSON, "w"), indent=1, ensure_ascii=False)


def decode_code(code: str) -> str:
    code = code.strip()
    if code.startswith("<"):
        return code
    b = base64.urlsafe_b64decode(code + "=" * (-len(code) % 4))
    for wbits in (15, -15, 31):
        try:
            return zlib.decompress(b, wbits).decode("utf-8")
        except Exception:
            pass
    raise ValueError("cannot decode PoB code")


def normalize_xml(xml: str, main_group: int | None = None) -> str:
    """CALCS view, every group included in FullDPS, main group = the damaging skill."""
    xml = re.sub(r'viewMode="[^"]*"', 'viewMode="CALCS"', xml)
    xml = xml.replace('includeInFullDPS="nil"', 'includeInFullDPS="true"')
    m = re.search(r'<SkillSet id="1">(.*?)</SkillSet>', xml, re.S)
    if m and main_group:
        body = m.group(1)
        groups = re.findall(r'<Skill .*?</Skill>', body, re.S)
        if 1 <= main_group <= len(groups):
            for i, g in enumerate(groups, 1):
                g2 = g.replace('mainActiveSkillCalcs="1"', 'mainActiveSkillCalcs="nil"')
                g2 = re.sub(r'mainActiveSkill="(?!nil)[^"]*"', 'mainActiveSkill="nil"', g2)
                if i == main_group:
                    g2 = g2.replace('mainActiveSkillCalcs="nil"', 'mainActiveSkillCalcs="1"')
                    g2 = g2.replace('mainActiveSkill="nil"', 'mainActiveSkill="1"')
                groups[i - 1] = g2
            xml = xml.replace(body, "".join(groups))
            xml = re.sub(r'mainSocketGroup="\d+"', f'mainSocketGroup="{main_group}"', xml)
    return xml


def gem_groups(xml: str) -> list[list[str]]:
    m = re.search(r'<SkillSet id="1">(.*?)</SkillSet>', xml, re.S)
    out = []
    if m:
        for g in re.findall(r'<Skill .*?</Skill>', m.group(1), re.S):
            out.append(re.findall(r'nameSpec="([^"]+)"', g))
    return out


def tree_alloc(xml: str) -> list[int]:
    m = re.search(r'<Spec treeVersion="0_5" nodes="([^"]+)"', xml)
    if not m:
        return []
    return [int(x) for x in m.group(1).split(",") if x.strip()]


def items_of(xml: str) -> dict:
    slots = dict(re.findall(r'<Slot[^>]*name="([^"]+)"[^>]*itemId="(\d+)"', xml))
    items = {iid: [l.strip() for l in body.strip().split("\n") if l.strip()]
             for iid, body in re.findall(r'<Item id="(\d+)"[^>]*>(.*?)</Item>', xml, re.S)}
    out = {}
    for slot, iid in slots.items():
        if iid in items and items[iid]:
            out[slot] = items[iid]
    return out


# --- budget variant: swap every UNIQUE item for a crafted rare -----------------

BUDGET_PRIOS = {
    "Weapon 1": ["to Level of all", "to Critical Hit Chance", "Critical Damage Bonus",
                 "Spell Damage", "Gain", "Mana", "Cast Speed"],
    "Weapon 2": ["Chance to Block", "to Critical Hit Chance", "maximum Life",
                 "to all Elemental Resistances"],
    "Amulet": ["to Level of all", "to Critical Hit Chance", "Critical Damage Bonus",
               "Spirit", "Cast Speed", "maximum Life", "to all Elemental Resistances"],
    "Helmet": ["maximum Life", "to Critical Hit Chance", "Critical Damage Bonus",
               "to all Elemental Resistances", "Ward", "Evasion"],
    "Body Armour": ["maximum Life", "Ward", "Armour", "to all Elemental Resistances"],
    "Gloves": ["maximum Life", "Ward", "to all Elemental Resistances", "Attack Speed"],
    "Boots": ["maximum Life", "Movement Speed", "Ward", "to all Elemental Resistances"],
    "Belt": ["maximum Life", "to all Elemental Resistances", "to Strength",
             "Charm Slots"],
    "Ring 1": ["Cast Speed", "Spell Damage", "to Critical Hit Chance",
               "Critical Damage Bonus", "maximum Life", "to all Elemental Resistances"],
    "Ring 2": ["Cast Speed", "Spell Damage", "to Critical Hit Chance",
               "Critical Damage Bonus", "maximum Life", "to all Elemental Resistances"],
}


def budgetize(xml: str) -> str:
    """Replace UNIQUE items by crafted rares (keeping 'Grants Skill' lines so the
    gem setup stays valid — in game you would socket those trigger gems instead)."""
    d = pobgen.load_data(POB2_DATA)
    bases = d["bases"]
    slots = dict(re.findall(r'<Slot[^>]*name="([^"]+)"[^>]*itemId="(\d+)"', xml))

    def base_for(slot, old_lines):
        # keep the same base type when it is a rare/unique base line
        t = None
        if len(old_lines) >= 3:
            t = old_lines[2]
        for b in bases:
            if b.get("name") == t:
                return b
        for sub in ("Wand", "Shield", "Amulet", "Helmet", "Body Armour",
                    "Gloves", "Boots", "Belt", "Ring"):
            if sub.lower() in (t or "").lower():
                c = [b for b in bases if sub.lower() in b.get("type", "").lower()
                     or sub.lower() in b.get("name", "").lower()]
                if c:
                    return c[-1]
        return None

    for slot, iid in slots.items():
        m = re.search(r'<Item id="%s"[^>]*>(.*?)</Item>' % iid, xml, re.S)
        if not m:
            continue
        lines = [l.strip() for l in m.group(1).strip().split("\n") if l.strip()]
        if not lines or not lines[0].startswith("Rarity: UNIQUE"):
            continue
        base = base_for(slot, lines)
        if not base:
            continue
        grants = [l for l in lines if l.startswith("Grants Skill")]
        prios = BUDGET_PRIOS.get(slot, BUDGET_PRIOS["Ring 1"] if slot.startswith("Ring")
                                 else ["maximum Life", "to all Elemental Resistances"])
        mods = pobgen.pick_mods(slot, base["type"], prios, ilvl=86, n=4)
        body = ["Rarity: RARE", base["name"]] + grants + [mm["text"] for mm in mods]
        new_item = '<Item id="%s">\n%s\n\t\t</Item>' % (iid, "\n".join(body))
        xml = xml[:m.start()] + new_item + xml[m.end():]
    return xml


def eval_stats(pool, xml: str) -> dict:
    st = pool.map_eval([xml])[0]
    return {k: st.get(k) for k in STAT_KEYS if st.get(k) is not None}


def craft_plan_from_items(items: dict, d) -> list:
    plan = []
    for slot, lines in items.items():
        if not lines:
            continue
        rarity = lines[0]
        name = lines[1] if len(lines) > 1 else "?"
        base = lines[2] if len(lines) > 2 else ""
        mods = [l for l in lines[3:] if not l.startswith(("Item Level", "LevelReq",
                "Implicits", "Quality", "Sockets", "Rune", "Unique ID", "Corrupted",
                "Has ", "{enchant}", "{rune}", "<ModRange", "Prefix:", "Suffix:"))]
        entry = {"slot": slot, "base": base or name,
                 "mods": [{"text": m} for m in mods],
                 "unique": name if "UNIQUE" in rarity else None}
        if "UNIQUE" in rarity and name in d.get("uniques_by_name", {}):
            entry["price_chaos"] = pobgen.price_of(name)
            entry["source"] = d["uniques_by_name"][name].get("source")
            entry["farm"] = pobgen.farm_hint("unique", name)
        else:
            entry["cost"] = "craft"
            entry["hint"] = "rare craftée (essences / alt-aug-regal)"
        plan.append(entry)
    return plan


def import_guide(gid, title, xml_path=None, code=None, main_group=None, notes=""):
    xml = decode_code(open(xml_path).read()) if xml_path else decode_code(code)
    xml = normalize_xml(xml, main_group)
    g = load_guides()
    with PobPool(workers=2) as pool:
        full_stats = eval_stats(pool, xml)
        budget_xml = budgetize(xml)
        budget_stats = eval_stats(pool, budget_xml)
    d = pobgen.load_data(POB2_DATA)
    bm = re.search(r'<Build[^>]*className="([^"]+)"', xml)
    ba = re.search(r'<Build[^>]*ascendClassName="([^"]*)"', xml)
    cls = bm.group(1) if bm else ""
    asc = ba.group(1) if ba else ""
    # map ascendancy display name -> internalId used by the report
    try:
        for a in d["classes"].get(cls, {}).get("ascendancies", []):
            if a.get("name") == asc:
                asc = a.get("internalId") or asc
    except Exception:
        pass
    lvl = re.search(r'<Build[^>]*level="(\d+)"', xml)
    groups = gem_groups(xml)
    main = groups[main_group - 1][0] if main_group and groups else (groups[0][0] if groups else "")
    os.makedirs(GUIDES_DIR, exist_ok=True)
    open(os.path.join(GUIDES_DIR, gid + ".xml"), "w").write(xml)
    open(os.path.join(GUIDES_DIR, gid + "_budget.xml"), "w").write(budget_xml)
    g["guides"][gid] = {
        "id": gid, "title": title, "notes": notes,
        "class": cls, "ascendancy": asc, "level": int(lvl.group(1)) if lvl else 90,
        "skill": main, "supports": groups[main_group - 1][1:] if main_group and groups else [],
        "gem_groups": groups,
        "xml_file": f"guides/{gid}.xml", "xml_budget_file": f"guides/{gid}_budget.xml",
        "stats": full_stats, "stats_budget": budget_stats,
        "allocated": tree_alloc(xml),
        "items": items_of(xml),
        "source": "pobarchives/pobb.in import",
    }
    save_guides(g)
    print(f"imported {gid}: {cls}/{asc} skill={main} lvl={lvl.group(1) if lvl else '?'}")
    print("  full  :", {k: round(v) for k, v in full_stats.items() if k in ('TotalDPS', 'FullDPS', 'CritChance', 'IgniteDPS')})
    print("  budget:", {k: round(v) for k, v in budget_stats.items() if k in ('TotalDPS', 'FullDPS', 'CritChance', 'IgniteDPS')})


def guide_xml(g, key_xml="xml_file", key_budget="xml_budget_file"):
    xf = g.get(key_xml)
    if xf and os.path.exists(os.path.join(DATA, xf)):
        return open(os.path.join(DATA, xf)).read()
    return g.get("xml", "")


def run_guide(gid, workers=4):
    g = load_guides()["guides"][gid]
    d = pobgen.load_data(POB2_DATA)
    xml_full = guide_xml(g)
    xml_budget = guide_xml(g, "xml_budget_file", "xml_budget_file") or budgetize(xml_full)
    with PobPool(workers=workers) as pool:
        full_stats = eval_stats(pool, xml_full)
        budget_stats = eval_stats(pool, xml_budget)
    supports = g.get("supports") or []
    prop = {
        "class": g["class"], "ascendancy": g["ascendancy"], "skill": g["skill"],
        "supports": supports,
        "stats": full_stats,
        "tree_points": len(g["allocated"]),
        "allocated": sorted(g["allocated"]),
        "roadmap": [{"band": f"Endgame (niveau {g['level']})", "level": g["level"],
                     "skill": g["skill"], "tree_points": len(g["allocated"]),
                     "nodes": sorted(g["allocated"])}],
        "pob_code": pobgen.encode_pob(xml_full),
        "craft_plan": craft_plan_from_items(g["items"], d),
        "variants": [
            {"name": "budget", "label": "Budget — objets rares craftés (uniques remplacés)",
             "cost": 0, "stats": budget_stats},
            {"name": "endgame", "label": "Endgame — setup complet importé (uniques)",
             "cost": 0, "stats": full_stats},
        ],
        "archetype": {"title": g["title"], "mechanic": "guide curaté importé",
                      "description": g.get("notes", "")},
        "guide": gid,
    }
    print(json.dumps([prop], ensure_ascii=False))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    pi = sub.add_parser("import")
    pi.add_argument("id")
    pi.add_argument("--title", required=True)
    pi.add_argument("--xml")
    pi.add_argument("--code")
    pi.add_argument("--main-group", type=int, default=None)
    pi.add_argument("--notes", default="")
    pr = sub.add_parser("run")
    pr.add_argument("id")
    pr.add_argument("--workers", type=int, default=4)
    sub.add_parser("list")
    a = ap.parse_args()
    if a.cmd == "import":
        import_guide(a.id, a.title, a.xml, a.code, a.main_group, a.notes)
    elif a.cmd == "run":
        run_guide(a.id, a.workers)
    else:
        g = load_guides()
        for gid, gg in g["guides"].items():
            st = gg.get("stats") or {}
            print(f"{gid}: {gg['class']}/{gg['ascendancy']} {gg['skill']} "
                  f"DPS={st.get('TotalDPS') or 0:.0f} FullDPS={st.get('FullDPS') or 0:.0f} "
                  f"budget DPS={(gg.get('stats_budget') or {}).get('TotalDPS') or 0:.0f} — {gg['title']}")


if __name__ == "__main__":
    main()
