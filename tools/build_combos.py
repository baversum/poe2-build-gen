#!/usr/bin/env python3
"""build_combos.py — rebuild data/combos.json from data/kb parts + researched mechanics.

The original combos.json got truncated by a large-file read; this script makes it
reproducible:  python3 tools/build_combos.py
"""
import glob
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
ROOT = os.path.dirname(HERE)
KB = os.path.join(ROOT, "data", "kb")
OUT = os.path.join(ROOT, "data", "combos.json")


def load_parts(prefix):
    out = []
    for f in sorted(glob.glob(os.path.join(KB, prefix + "*.json"))):
        if f.endswith("_analysis.json"):
            continue
        data = json.load(open(f))
        if isinstance(data, list):
            out += data
        elif isinstance(data, dict):
            for v in data.values():
                if isinstance(v, list):
                    out += v
    return out


RESEARCHED = [
    {"name": "Crit base en 0.5 — les wands n'ont PAS de crit d'arme", "level_band": "all", "budget": "starter",
     "effect": "En 0.5, weapon.CritChanceBase n'existe plus sur les wands et le crit de base des sorts est 0. Seul un mod '+#% to Critical Hit Chance' (BASE) sur arme/amulet/helmet crée du crit. 'increased Critical Hit Chance' seul = 0% effectif. Wording 0.5 : 'Critical Hit Chance' / 'Critical Damage Bonus' (pas 'Strike')."},
    {"name": "Ignite = Flammability (buildup) en 0.5", "level_band": "all", "budget": "starter",
     "effect": "Chance to Ignite = hitAvg / enemyThreshold * IgniteChanceMultiplier + chance flat, cap 100%, et la Flammability s'accumule sur 8s (hits répétés). Ignite III donne +200% MORE chance to ignite (final) + ignite faster. PoB: IgniteChancePerHit."},
    {"name": "Immolate = support ATTAQUE uniquement en 0.5", "level_band": "all", "budget": "starter",
     "effect": "requireSkillTypes = {Attack, CrossbowAmmoSkill} : Immolate ne supporte PAS les sorts (Fireball etc.). Ne pas le mettre dans un link de spell."},
    {"name": "Stormfire en 0.5 = dégâts d'ignite aussi en foudre sur ennemis Shocked", "level_band": "mid", "budget": "mid",
     "effect": "'Enemies Shocked by Supported Skills take 20% of damage from Ignite as Lightning damage as well as Fire'. Ce n'est PAS 'lightning can ignite'. Combo : appliques Shock (Arc, Ball Lightning, LW remnant) + ignite fire -> double dip."},
    {"name": "Bringer of Flame (Infernalist) — toute source élémentaire alimente l'ignite", "level_band": "ascend", "budget": "mid",
     "effect": "Keystone Infernalist : les dégâts de foudre/froid comptent aussi pour la magnitude de l'ignite. C'est la base des builds LW/Spark Infernalist ignite (proc facile de Cast on Elemental Ailment)."},
    {"name": "Pyromantic Pact (Infernalist) — mana -> Infernal Flame / Archon", "level_band": "ascend", "budget": "budget",
     "effect": "Keystone : spend mana as Infernal Flame, buff Elemental Archon (dégâts/crit). Permet des setups 'infinite mana' (recoup/mana on hit)."},
    {"name": "Chains de triggers 1.0 LW Infernalist (mesuré 4,67M DPS)", "level_band": "endgame", "budget": "endgame",
     "effect": "LW + Rakiata's Flow/Esh's Radiance/Extraction/Deliberation/Magnified Area II ; CoC + double Comet, CoA + double Comet, CoA + Arc, CoB + Comet, Spellslinger + Ball Lightning. Keystones : Chaos Inoculation, Critical Overload, Bringer of Flame, Pyromantic Pact. Variante budget (rares) ~3,1M DPS. Source : pobarchives 9N3wMMnB, mesuré dans notre PoB headless."},
    {"name": "Keystones crit 1.0 pour casters", "level_band": "endgame", "budget": "mid",
     "effect": "Critical Overload (crit chance based on... ), True Strike, For the Jugular, Sudden Escalation, Throatseeker, Heartbreaking (+25% crit multi). Cumul avec 'to Critical Hit Chance' de gear pour cap 100%."},
    {"name": "Elemental Discharge = payoff qui CONSUME les ailments", "level_band": "mid", "budget": "budget",
     "effect": "Support trigger : consomme Ignite/Shock/Freeze sur la cible pour un gros burst. Fort avec un skill d'application rapide (Spark, LW)."},
    {"name": "Fan The Flames = trigger qui propage/boost l'ignite", "level_band": "mid", "budget": "budget",
     "effect": "Support area/fire/trigger : booste la durée/magnitude des ignites existants. Se combine avec Ignite III + Bringer of Flame."},
    {"name": "Coût : parse 'to X' vs 'increased X' dans les crafts", "level_band": "all", "budget": "starter",
     "effect": "Dans le pool de mods 0.5, '+#% to Critical Hit Chance' = BASE (créateur), '% increased Critical Hit Chance' = INC (multiplicatif, nul à base 0). Pareil pour les résists : 'to Fire Resistance' = flat."},
    {"name": "Niveaux de gemmes : supports = 1 row, scale avec la QUALITÉ", "level_band": "all", "budget": "starter",
     "effect": "En 0.5 les supports ont une seule row de level ; ils scalent avec gem quality (mettre quality=20). Les gemmes actives scalent avec le level (20 = max)."},
]


def write_split(key, obj, max_bytes=45000):
    """Write data/combos_<key>.json or split parts + return manifest entry."""
    import build_kb
    base = os.path.join(ROOT, "data", "combos_" + key)
    files = build_kb.write_json_split(base + ".json", obj, max_bytes=max_bytes)
    return {"key": key, "files": files}


def main():
    supports = load_parts("gems_supports_")
    uniques = load_parts("uniques_list_")
    passives = load_parts("tree_notables_by_cat_") + load_parts("tree_keystones")
    manifest = {
        "_comment": "Knowledge base of damage combos for PoE2 1.0 (tree 0_5). Rebuilt by tools/build_combos.py from data/kb parts + researched entries. Lists are split into combos_<key>_NNN.json parts (see 'parts'). level_band: when it becomes available. budget: starter/budget/mid/endgame.",
        "parts": [
            write_split("supports", supports),
            write_split("uniques", uniques),
            write_split("passives", passives),
        ],
        "mechanics": RESEARCHED,
    }
    with open(OUT, "w") as f:
        json.dump(manifest, f, indent=1, ensure_ascii=False)
    print(f"wrote {OUT} manifest + parts: {len(supports)} supports, {len(uniques)} uniques, "
          f"{len(passives)} passives, {len(RESEARCHED)} mechanics")


if __name__ == "__main__":
    main()
