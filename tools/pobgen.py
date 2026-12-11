#!/usr/bin/env python3
"""pobgen.py — build PoB2 build XML from scratch (M2 generator core).

Loads dumped game data (gems.json, tree.json, classes.json from dump_data.lua)
and produces:
  - a minimal but valid <PathOfBuilding2> XML document
  - a pobb.in-style export code (urlsafe base64 + zlib, inverse of decode_pob)

Tree allocation: BFS from the class start node over node connections, taking
the first `points` reachable nodes (always connected => always valid).
"""
import base64
import json
import os
import zlib
from collections import deque

RUNTIME_DIR = os.environ.get("RUNTIME_DIR", "/tmp/poe2-build-gen-runtime")
DATA_DIR = os.environ.get("POB2_DATA", os.path.join(RUNTIME_DIR, "data"))

_cache = {}


def load_data(data_dir: str = DATA_DIR):
    if "tree" in _cache:
        return _cache
    with open(os.path.join(data_dir, "tree.json")) as f:
        tree = json.load(f)
    with open(os.path.join(data_dir, "classes.json")) as f:
        classes = json.load(f)
    with open(os.path.join(data_dir, "gems.json")) as f:
        gems = json.load(f)
    bases_path = os.path.join(data_dir, "bases.json")
    bases = {"bases": []}
    if os.path.exists(bases_path):
        with open(bases_path) as f:
            bases = json.load(f)
    uniques_path = os.path.join(data_dir, "uniques.json")
    uniques = {"uniques": []}
    if os.path.exists(uniques_path):
        with open(uniques_path) as f:
            uniques = json.load(f)
    mods = {"mods": []}
    mods_path = os.path.join(data_dir, "mods.json")
    if os.path.exists(mods_path):
        with open(mods_path) as f:
            mods = json.load(f)
    essences = {"essences": []}
    ess_path = os.path.join(data_dir, "essences.json")
    if os.path.exists(ess_path):
        with open(ess_path) as f:
            essences = json.load(f)
    # prices: refreshed prices.json if present, else base prices committed in repo
    prices = {"currency": {}, "uniques": {}}
    repo_data = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
    for pp in (os.path.join(data_dir, "prices.json"),
               os.path.join(repo_data, "prices_base.json")):
        if os.path.exists(pp):
            with open(pp) as f:
                prices = json.load(f)
            if os.path.basename(pp) == "prices.json":
                break
    wiki_path = os.path.join(repo_data, "wiki.json")
    wiki = {}
    if os.path.exists(wiki_path):
        with open(wiki_path) as f:
            wiki = json.load(f)
    nodes = {n["id"]: n for n in tree["nodes"]}
    gems_by_name = {g["name"]: g for g in gems["gems"] if g.get("name")}
    uniques_by_name = {u["name"]: u for u in uniques["uniques"]}
    _cache.update({
        "tree": tree, "nodes": nodes, "classes": {c["name"]: c for c in classes},
        "gems": gems["gems"], "gems_by_name": gems_by_name, "bases": bases["bases"],
        "uniques": uniques["uniques"], "uniques_by_name": uniques_by_name,
        "mods": mods["mods"], "essences": essences["essences"],
        "prices": prices, "wiki": wiki,
    })
    return _cache


def load_combos() -> dict:
    """Knowledge base of damage combos (data/combos.json): supports, uniques,
    passives, researched mechanics — extracted from game data + web research."""
    ddir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
    with open(os.path.join(ddir, "combos.json")) as f:
        man = json.load(f)
    if "parts" in man:  # split manifest: merge combos_<key>_NNN.json parts
        out = {k: v for k, v in man.items() if k != "parts"}
        missing = False
        for p in man["parts"]:
            items = []
            for fn in p["files"]:
                fp = os.path.join(ddir, fn)
                if not os.path.exists(fp):
                    missing = True
                    break
                with open(fp) as f:
                    items += json.load(f)
            out[p["key"]] = items
        if not missing:
            return out
        # parts not deployed: rebuild in-memory from data/kb parts
        import glob as _glob
        kbd = os.path.join(ddir, "kb")
        def _parts(prefix):
            res = []
            for f in sorted(_glob.glob(os.path.join(kbd, prefix + "*.json"))):
                if f.endswith("_analysis.json"):
                    continue
                data = json.load(open(f))
                if isinstance(data, list):
                    res += data
                elif isinstance(data, dict):
                    for v in data.values():
                        if isinstance(v, list):
                            res += v
            return res
        out["supports"] = _parts("gems_supports_")
        out["uniques"] = _parts("uniques_list_")
        out["passives"] = _parts("tree_notables_by_cat_") + _parts("tree_keystones")
        return out
    return man


def load_archetypes() -> dict:
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "data", "archetypes.json")
    with open(path) as f:
        return json.load(f)


def ascend_name_for(cls_name: str, ascend_id) -> str | None:
    d = load_data()
    c = d["classes"].get(cls_name) or {}
    for a in c.get("ascendancies", []):
        if a.get("internalId") == ascend_id:
            return a.get("name")
    return None


def get_archetype(cls_name: str | None = None, ascend_id=None, active: dict | None = None) -> dict:
    """Archetype by ascendancy name, else by active-skill element, else by kind."""
    archs = load_archetypes()
    # skill-specific archetype wins (e.g. skill:Lightning Warp)
    if active and active.get("name") and f"skill:{active['name']}" in archs:
        return dict(archs[f"skill:{active['name']}"], key=f"skill:{active['name']}")
    name = ascend_name_for(cls_name, ascend_id) if (cls_name and ascend_id) else None
    if name and name in archs:
        return dict(archs[name], key=name)
    if active:
        tags = active.get("tags") or {}
        tags = set(tags.keys()) if isinstance(tags, dict) else set(tags)
        for e in ("fire", "cold", "lightning", "chaos", "physical"):
            if e in tags and f"element:{e}" in archs:
                return dict(archs[f"element:{e}"], key=f"element:{e}")
        kind = "attack" if "attack" in tags else ("spell" if "spell" in tags else None)
        if kind and f"kind:{kind}" in archs:
            return dict(archs[f"kind:{kind}"], key=f"kind:{kind}")
    return dict(archs.get("kind:spell", {}), key="kind:spell")


def node_links(nodes, n_id):
    """Full adjacency of a node: linkedId is the real graph (connections is
    only a subset and reaches <10% of the tree from a class start)."""
    n = nodes[n_id]
    return n.get("linkedId") or n.get("connections") or []


def is_ascendancy_node(node) -> bool:
    return bool(node.get("ascendancyName"))


def alloc_ascendancy_nodes(nodes, asc_name: str, start_id: int, n: int = 8,
                            keywords: list | None = None):
    """Greedy: from the ascendancy start, repeatedly add the best keyword-scoring
    node of THIS ascendancy only (ascendancyName == asc_name), up to n points."""
    out = [start_id]
    allocated = {start_id}
    kw = keywords or []

    def val(nid):
        n = nodes[nid]
        text = (str(n.get("dn") or "") + " " + " ".join(n.get("stats") or [])).lower()
        v = sum(2.0 for k in kw if k.lower() in text)
        if n.get("isNotable"):
            v *= 3
        if n.get("isKeystone"):
            v *= 4
        return v

    while len(out) < n:
        cands = set()
        for a in out:
            for l in node_links(nodes, a):
                nd = nodes.get(l)
                if nd and l not in allocated and nd.get("ascendancyName") == asc_name:
                    cands.add(l)
        if not cands:
            break
        best = max(cands, key=val)
        allocated.add(best)
        out.append(best)
    return out


def bfs_allocate(nodes, start_id: int, points: int, prefer: set | None = None,
                 ordered: bool = False, allow_ascendancy: str | None = None):
    """Allocate `points` nodes reachable from start_id. BFS order; if `prefer`
    (set of node ids, e.g. notables matching the archetype) is given, those are
    prioritized: we path to each preferred node (shortest path) before filling
    with plain BFS nodes. If ordered, returns the BFS allocation order (list).
    Ascendancy nodes (ascendancyName set) are only allocatable when
    allow_ascendancy matches their ascendancy name."""
    order = []
    allocated = set()
    start = nodes.get(start_id)
    if start is None:
        raise ValueError(f"start node {start_id} not in tree")

    def allowed(nid):
        n = nodes.get(nid)
        if n is None:
            return False
        an = n.get("ascendancyName")
        return an is None or an == allow_ascendancy

    allocated.add(start_id)
    order.append(start_id)

    def path_to(target):
        """BFS shortest path start->target through allowed nodes; or None."""
        if target in allocated:
            return []
        prev = {start_id: None}
        q = deque([start_id])
        while q:
            cur = q.popleft()
            if cur == target:
                path = []
                while cur is not None:
                    path.append(cur)
                    cur = prev[cur]
                return path[::-1]
            for nxt in node_links(nodes, cur):
                if nxt in nodes and nxt not in prev and allowed(nxt):
                    prev[nxt] = cur
                    q.append(nxt)
        return None

    if prefer:
        if isinstance(prefer, dict):
            pref_order = sorted(prefer, key=lambda t: -prefer[t])
        else:
            pref_order = sorted(prefer, key=lambda t: -len(nodes.get(t, {}).get("connections", [])))
        for t in pref_order:
            if len(allocated) >= points:
                break
            path = path_to(t)
            if path:
                for n in path:
                    if len(allocated) < points:
                        allocated.add(n)
                        order.append(n)
                    else:
                        break

    # fill remaining with BFS from all allocated nodes
    q = deque(allocated)
    seen = set(allocated)
    while q and len(allocated) < points:
        cur = q.popleft()
        for nxt in node_links(nodes, cur):
            if nxt in nodes and nxt not in seen and allowed(nxt):
                seen.add(nxt)
                allocated.add(nxt)
                order.append(nxt)
                q.append(nxt)
                if len(allocated) >= points:
                    break
    return order if ordered else sorted(allocated)


GEM_ATTRS = ('count="1" level="{level}" quality="{quality}" nameSpec="{name}" '
             'skillId="{skill_id}" gemId="{gem_id}" enabled="true" '
             'enableGlobal1="true" enableGlobal2="true" corrupted="false"')


def xml_escape(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def pick_base(bases, type_substr: str, max_level: int = 20, elem_hint: str | None = None) -> dict | None:
    """Pick an item base by type substring (e.g. 'Staff', 'Axe'), low level req."""
    cands = [b for b in bases
             if type_substr.lower() in (b.get("type") or "").lower()
             and (b.get("req") or {}).get("level", 0) <= max_level]
    if elem_hint and cands:
        hinted = [b for b in cands if elem_hint.lower() in b["name"].lower()]
        if hinted:
            cands = hinted
    cands.sort(key=lambda b: -((b.get("req") or {}).get("level", 0)))
    return cands[0] if cands else None


def make_item_text(base_name: str, mods: list[str], rarity: str = "RARE") -> str:
    # PoB2 item parser: RARE items need a rare-name line between Rarity and the base
    if rarity == "RARE":
        return "\n".join([f"Rarity: {rarity}", "New Item", base_name] + mods)
    return "\n".join([f"Rarity: {rarity}", base_name] + mods)


ELEM_STAFF = {"fire": "Ashen Staff", "cold": "Gelid Staff", "lightning": "Voltaic Staff"}
WEAPON_TAG_TO_TYPE = {
    "axe": "Axe", "sword": "Sword", "mace": "Mace", "bow": "Bow", "claw": "Claw",
    "dagger": "Dagger", "crossbow": "Crossbow", "spear": "Spear", "flail": "Flail",
    "wand": "Wand", "staff": "Staff",
}


def unique_item_text(unique_name: str) -> str:
    """Item text for a unique. PoB2 stores unique mods explicitly in build XML
    (the uniqueDB is only consulted on clipboard import), so we write the mod
    lines ourselves; range rolls like (5-7) are handled natively by the parser."""
    d = load_data()
    u = d["uniques_by_name"].get(unique_name)
    if not u:
        raise ValueError(f"unique not found: {unique_name}")
    mods = "\n".join(u["mods"])
    return f"Rarity: UNIQUE\n{u['name']}\n{u['base']}\nImplicits: 0\n{mods}"


def unique_slot(unique_name: str) -> str:
    d = load_data()
    return d["uniques_by_name"][unique_name]["slot"]


def default_gear(active_tags: set, level: int = 90, unique: str | None = None,
                 weapon_types: list | None = None, arch_prios: dict | None = None) -> dict:
    """A simple 'budget leveling' item set: weapon matching the archetype plus
    armour pieces with life + resists so resists cap at 75."""
    d = load_data()
    bases = d["bases"]
    max_lvl = min(level, 68)
    gear = {}

    # weapon
    elem = next((e for e in ("fire", "cold", "lightning", "chaos") if e in active_tags), None)
    if "spell" in active_tags:
        staff = ELEM_STAFF.get(elem, "Voltaic Staff")
        base = pick_base(bases, "Staff", max_lvl, elem_hint=elem.capitalize() if elem else None) \
            or next((b for b in bases if b["name"] == staff), None)
        mods = ["60% increased Spell Damage"]
        if elem:
            mods.append(f"+2 to Level of all {elem.capitalize()} Spell Skills")
        gear["Weapon 1"] = make_item_text(base["name"], mods) if base else None
    elif "attack" in active_tags:
        base = pick_weapon_base(bases, weapon_types, max_lvl)
        if not base:
            wtype = next((WEAPON_TAG_TO_TYPE[t] for t in active_tags if t in WEAPON_TAG_TO_TYPE), "Axe")
            base = pick_base(bases, wtype, max_lvl)
        mods = ["60% increased Physical Damage", "Adds 10 to 20 Physical Damage"]
        gear["Weapon 1"] = make_item_text(base["name"], mods) if base else None
    else:
        base = pick_base(bases, "Staff", max_lvl)
        gear["Weapon 1"] = make_item_text(base["name"], ["+2 to Level of all Spell Skills"]) if base else None
    gear = {k: v for k, v in gear.items() if v}

    # armour pieces: life + one resist each (cycle fire/cold/lightning/chaos)
    pieces = [
        ("Helmet", "Helmet", ["+# to maximum Life", "+#% to Fire Resistance"]),
        ("Body Armour", "Body Armour", ["+# to maximum Life", "+#% to Cold Resistance"]),
        ("Gloves", "Gloves", ["+# to maximum Life", "+#% to Lightning Resistance"]),
        ("Boots", "Boots", ["+# to maximum Life", "+#% to Chaos Resistance", "10% increased Movement Speed"]),
        ("Belt", "Belt", ["+# to maximum Life", "+#% to Fire Resistance"]),
        ("Amulet", "Amulet", ["+# to maximum Life", "+#% to Cold Resistance"]),
        ("Ring 1", "Ring", ["+# to maximum Life", "+#% to Lightning Resistance"]),
        ("Ring 2", "Ring", ["+# to maximum Life", "+#% to all Elemental Resistances"]),
    ]
    life_val = min(90, 20 + level // 2)
    for slot, tsubstr, mods in pieces:
        base = pick_base(bases, tsubstr, max_lvl)
        if not base:
            continue
        real_mods = [m.replace("+# to maximum Life", f"+{life_val} to maximum Life")
                     .replace("+#% to Fire Resistance", "+30% to Fire Resistance")
                     .replace("+#% to Cold Resistance", "+30% to Cold Resistance")
                     .replace("+#% to Lightning Resistance", "+30% to Lightning Resistance")
                     .replace("+#% to Chaos Resistance", "+30% to Chaos Resistance")
                     .replace("+#% to all Elemental Resistances", "+15% to all Elemental Resistances")
                     for m in mods]
        gear[slot] = make_item_text(base["name"], real_mods)
    if unique:
        uslot = unique_slot(unique)
        gear[uslot] = unique_item_text(unique)
    return gear


def make_build_xml(class_name: str, ascend_internal_id: str | None, level: int,
                   gems: list[dict], allocated_nodes: list[int],
                   title: str = "M2", items: dict | None = None,
                   config: str = "<Config/>", extra_groups: list | None = None) -> str:
    """gems: list of dicts with keys name, gem_id, skill_id, level (active first)."""
    d = load_data()
    cls = d["classes"][class_name]
    class_internal = cls["integerId"]
    ascend_class_id = 0
    ascend_name = "None"
    if ascend_internal_id:
        for i, a in enumerate(cls["ascendancies"], start=1):
            if a.get("internalId") == ascend_internal_id:
                ascend_class_id = i
                ascend_name = a["name"]
                break
    nodes_str = ",".join(str(n) for n in allocated_nodes)
    gem_xml = "\n".join(
        "      <Gem " + GEM_ATTRS.format(
            level=g.get("level", 20), quality=g.get("quality", 20), name=g["name"],
            skill_id=g["skill_id"], gem_id=g["gem_id"]) + "/>"
        for g in gems)
    extra_xml = ""
    for gi, grp in enumerate(extra_groups or [], start=2):
        gx = "\n".join(
            "      <Gem " + GEM_ATTRS.format(
                level=g.get("level", 20), quality=g.get("quality", 20), name=g["name"],
                skill_id=g["skill_id"], gem_id=g["gem_id"]) + "/>"
            for g in grp)
        extra_xml += (f'\n      <Skill enabled="true" mainActiveSkill="1" '
                      f'includeInFullDPS="true" label="g{gi}">\n{gx}\n      </Skill>')
    items_xml = "<Items/>"
    if items:
        item_tags = []
        slot_tags = []
        for i, (slot, text) in enumerate(sorted(items.items()), start=1):
            item_tags.append(f'  <Item id="{i}">\n{xml_escape(text)}\n  </Item>')
            slot_tags.append(f'    <Slot name="{slot}" itemId="{i}"/>')
        items_xml = ('<Items activeItemSet="1" useSecondWeaponSet="false">\n'
                     + "\n".join(item_tags)
                     + f'\n  <ItemSet id="1" title="{title}" useSecondWeaponSet="false">\n'
                     + "\n".join(slot_tags) + "\n  </ItemSet>\n</Items>")
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<PathOfBuilding2>
  <Build targetVersion="0_1" characterLevelAutoMode="false" mainSocketGroup="1" className="{class_name}" viewMode="IMPORT" ascendClassName="{ascend_name}" level="{level}"/>
  <Tree activeSpec="1">
    <Spec title="{title}" classInternalId="{class_internal}" ascendClassId="{ascend_class_id}" ascendancyInternalId="{ascend_internal_id or ''}" nodes="{nodes_str}" masteryEffects="" url=""/>
  </Tree>
  <Skills activeSkillSet="1" defaultGemLevel="normalMaximum" defaultGemQuality="20">
    <SkillSet id="1" title="{title}">
      <Skill enabled="true" mainActiveSkill="1" includeInFullDPS="true" label="">
{gem_xml}
      </Skill>
    </SkillSet>
  </Skills>
  {items_xml}
  {config}
</PathOfBuilding2>
"""


def encode_pob(xml: str) -> str:
    """XML -> pobb.in export code (zlib + urlsafe base64, no padding)."""
    compressed = zlib.compress(xml.encode("utf-8"), 9)
    return base64.urlsafe_b64encode(compressed).decode("ascii").rstrip("=")


# --- leveling roadmap (multi-band specs) ---
LEVEL_BANDS = [(1, "Act 1"), (20, "Act 2"), (40, "Act 3"),
               (60, "White maps"), (80, "Red maps"), (90, "Endgame")]


def gem_req_level(gem: dict) -> int:
    """Rough character-level requirement of a gem at level 1."""
    ge = gem.get("grantedEffect") or {}
    lv = ge.get("levels") or {}
    first = lv[0] if isinstance(lv, list) and len(lv) > 0 else (lv.get("1") if isinstance(lv, dict) else None)
    req = (first or {}).get("levelRequirement", 0) if isinstance(first, dict) else 0
    req = req + (gem.get("reqInt", 0) + gem.get("reqStr", 0) + gem.get("reqDex", 0)) // 60
    return req


def active_skills(element: str | None = None, kind: str | None = None) -> list[dict]:
    d = load_data()
    st = None
    st_path = os.path.join(DATA_DIR, "skilltypes.json")
    if os.path.exists(st_path):
        with open(st_path) as f:
            st = json.load(f)
    out = []
    for g in d["gems"]:
        if g.get("isSupport") or not g.get("skillId"):
            continue
        tags = g.get("tags") or {}
        tags = set(tags.keys()) if isinstance(tags, dict) else set(tags)
        if "grants_active_skill" not in tags:
            continue
        if element and element not in tags:
            continue
        if kind == "spell" and "spell" not in tags:
            continue
        if kind == "attack" and "attack" not in tags:
            continue
        out.append(g)
    return out


def gem_attr_req(gem: dict) -> int:
    """Attribute requirement of a gem (rough proxy for when it becomes available)."""
    return gem.get("reqInt", 0) + gem.get("reqStr", 0) + gem.get("reqDex", 0)


def pick_skill_for_band(element: str, kind: str, band_level: int,
                        pool: list[dict] | None = None, no_buffs: bool = True) -> dict:
    """Best active skill available at this band: highest attribute requirement
    that still fits the band. Buffs/auras are only used if nothing else fits."""
    pool = pool if pool is not None else active_skills(element, kind)
    if not pool:
        pool = active_skills(element)
    if not pool and element:
        pool = active_skills(element) or active_skills()  # keep element if possible
    if no_buffs:
        dmg = [g for g in pool
               if not (set(g.get("tags") or {}) & {"buff", "aura", "herald", "meta", "warcry", "curse"})]
        if dmg:
            pool = dmg
    threshold = band_level * 5
    cands = [g for g in pool if gem_attr_req(g) <= threshold]
    if not cands:
        cands = pool
    cands.sort(key=gem_attr_req)
    return cands[-1]


def make_roadmap_xml(class_name: str, ascend_internal_id: str | None,
                     bands: list[dict], items: dict | None = None,
                     title: str = "roadmap", config: str = "<Config/>",
                     item_sets: list | None = None, extra_groups: list | None = None) -> str:
    """item_sets: optional list of (variant_title, gear_dict) — emits one
    <ItemSet> per variant so a single PoB code carries all budget variants
    (activeItemSet = last one)."""
    """bands: list of {title, level, nodes: [ids], gems: [gem dicts]}.
    Emits one <Spec> per band in <Tree> and one <SkillSet> per band in <Skills>;
    Build level = last band's level, active spec/skillset = last."""
    d = load_data()
    cls = d["classes"][class_name]
    class_internal = cls["integerId"]
    ascend_class_id = 0
    ascend_name = "None"
    if ascend_internal_id:
        for i, a in enumerate(cls["ascendancies"], start=1):
            if a.get("internalId") == ascend_internal_id:
                ascend_class_id = i
                ascend_name = a["name"]
                break
    n = len(bands)
    final_level = bands[-1]["level"]
    spec_xml = []
    skillset_xml = []
    for i, b in enumerate(bands, start=1):
        nodes_str = ",".join(str(x) for x in b["nodes"])
        spec_xml.append(
            f'    <Spec title="{xml_escape(b["title"])} (lvl {b["level"]})" '
            f'classInternalId="{class_internal}" ascendClassId="{ascend_class_id}" '
            f'ascendancyInternalId="{ascend_internal_id or ""}" nodes="{nodes_str}" '
            f'masteryEffects="" url=""/>')
        gem_xml = "\n".join(
            "        <Gem " + GEM_ATTRS.format(
                level=g.get("level", min(b["level"], 20)), quality=g.get("quality", 20),
                name=g["name"], skill_id=g["skill_id"], gem_id=g["gem_id"]) + "/>"
            for g in b["gems"])
        extra = ""
        if extra_groups and i == n:  # trigger groups only on the endgame skillset
            for gi, grp in enumerate(extra_groups, start=2):
                gx = "\n".join(
                    "        <Gem " + GEM_ATTRS.format(
                        level=g.get("level", min(b["level"], 20)), quality=g.get("quality", 20),
                        name=g["name"], skill_id=g["skill_id"], gem_id=g["gem_id"]) + "/>"
                    for g in grp)
                extra += (f'\n      <Skill enabled="true" mainActiveSkill="1" '
                          f'includeInFullDPS="true" label="g{gi}">\n{gx}\n      </Skill>')
        skillset_xml.append(
            f'    <SkillSet id="{i}" title="{xml_escape(b["title"])}">\n'
            f'      <Skill enabled="true" mainActiveSkill="1" includeInFullDPS="true" label="">\n'
            f'{gem_xml}\n      </Skill>{extra}\n    </SkillSet>')

    items_xml = "<Items/>"
    sets = item_sets if item_sets else ([(title, items)] if items else None)
    if sets:
        item_tags = []
        next_id = 1
        set_xmls = []
        for sid, (vtitle, gear) in enumerate(sets, start=1):
            slot_tags = []
            for slot, text in sorted(gear.items()):
                item_tags.append(f'  <Item id="{next_id}">\n{xml_escape(text)}\n  </Item>')
                slot_tags.append(f'    <Slot name="{slot}" itemId="{next_id}"/>')
                next_id += 1
            set_xmls.append(f'  <ItemSet id="{sid}" title="{xml_escape(vtitle)}" '
                            f'useSecondWeaponSet="false">\n' + "\n".join(slot_tags) +
                            "\n  </ItemSet>")
        items_xml = ('<Items activeItemSet="%d" useSecondWeaponSet="false">\n' % len(sets)
                     + "\n".join(item_tags) + "\n" + "\n".join(set_xmls) + "\n</Items>")

    return f"""<?xml version="1.0" encoding="UTF-8"?>
<PathOfBuilding2>
  <Build targetVersion="0_1" characterLevelAutoMode="false" mainSocketGroup="{n}" className="{class_name}" viewMode="IMPORT" ascendClassName="{ascend_name}" level="{final_level}"/>
  <Tree activeSpec="{n}">
{chr(10).join(spec_xml)}
  </Tree>
  <Skills activeSkillSet="{n}" defaultGemLevel="normalMaximum" defaultGemQuality="20">
{chr(10).join(skillset_xml)}
  </Skills>
  {items_xml}
  {config}
</PathOfBuilding2>
"""


def roadmap_bands(nodes, start_id, points_total, element=None, kind=None,
                  supports: list[dict] | None = None,
                  bands: list | None = None, prefer: set | None = None):
    """Build the band list: full BFS allocation order, cut at each band's point
    budget; each band gets the best active skill available at its level."""
    bands = bands or LEVEL_BANDS
    order = bfs_allocate(nodes, start_id, points_total, prefer=prefer, ordered=True)
    out = []
    for level, title in bands:
        pts = max(level - 1, 1)
        band_nodes = order[:min(pts, len(order))]
        active = pick_skill_for_band(element, kind, level)
        gems = [{"name": active["name"], "gem_id": active["id"],
                 "skill_id": active["skillId"], "level": min(level, 20)}]
        for s in (supports or [])[:4]:
            gems.append({"name": s["name"], "gem_id": s["id"],
                         "skill_id": s["skillId"], "level": min(level, 20)})
        out.append({"title": title, "level": level, "nodes": band_nodes, "gems": gems,
                    "skill": active["name"]})
    return out


def price_of(name: str):
    """Chaos-equivalent price from prices.json/prices_base.json, or None."""
    d = load_data()
    pr = d.get("prices") or {}
    return (pr.get("currency") or {}).get(name) or (pr.get("uniques") or {}).get(name)


def essence_price(essence_name: str | None):
    if not essence_name:
        return None
    d = load_data()
    pr = d.get("prices") or {}
    if essence_name in (pr.get("currency") or {}):
        return pr["currency"][essence_name]
    tier = essence_name.split()[0]  # Lesser/Normal/Greater/Perfect
    return (pr.get("essences_by_tier") or {}).get(tier)


def farm_hint(kind: str, name: str | None = None) -> str:
    d = load_data()
    wiki = d.get("wiki") or {}
    if kind == "essence":
        w = wiki.get("essences") or {}
        tier = (name or "").split()[0] if name else ""
        return (w.get(tier) or w.get("*") or {}).get("farm", "")
    if kind == "unique" and name:
        u = (d.get("uniques_by_name") or {}).get(name) or {}
        return u.get("source") or wiki.get("uniques_fallback", "")
    return (wiki.get("crafting") or {}).get(kind, "")


def find_gem(name: str) -> dict:
    d = load_data()
    g = d["gems_by_name"].get(name)
    if not g:
        raise ValueError(f"gem not found: {name}")
    return g


def gem_weapon_types(gem: dict) -> list[str] | None:
    """Weapon base types required by the gem's active skill, e.g. ['One Hand Mace',
    'Two Hand Mace']. None means any weapon (or spell)."""
    ge = gem.get("grantedEffect") or {}
    wt = gem.get("weaponTypes") or ge.get("weaponTypes") or {}
    if isinstance(wt, dict):
        keys = [k for k, v in wt.items() if v and k != "None"]
        return keys or None
    if isinstance(wt, list):
        return [w for w in wt if w and w != "None"] or None
    return None


def pick_weapon_base(bases, weapon_types, max_level: int = 68):
    """Best (highest req level) base matching one of the skill's required weapon
    types. Falls back to None."""
    if weapon_types:
        cands = []
        for wt in weapon_types:
            b = pick_base(bases, wt, max_level)
            if b:
                cands.append(b)
        if cands:
            return max(cands, key=lambda b: (b.get("req") or {}).get("level", 0))
    return None


def supports_for_tags(active_tags: set, max_supports: int = 4) -> list[dict]:
    """Pick support gems whose tags overlap the active skill's tags (naive)."""
    d = load_data()
    scored = []
    for g in d["gems"]:
        if not g.get("isSupport") or not g.get("skillId"):
            continue
        tags = g.get("tags") or {}
        tags = set(tags.keys()) if isinstance(tags, dict) else set(tags)
        overlap = len(tags & active_tags)
        if overlap > 0:
            scored.append((overlap, g))
    scored.sort(key=lambda x: -x[0])
    return [g for _, g in scored[:max_supports]]


# SkillType enum ids for the boolean operators used in require/excludeSkillTypes
ST_OR, ST_AND, ST_NOT = 73, 74, 75


def _type_expr_match(expr, skill_ids) -> bool:
    """Evaluate PoB2's postfix skill-type expression (calcLib.doesTypeExpressionMatch):
    plain ids are pushed, OR/AND/NOT combine the stack; matches if any stack top is true."""
    stack = []
    for t in expr or []:
        if t == ST_OR:
            other = stack.pop() if stack else False
            cur = stack.pop() if stack else False
            stack.append(cur or other)
        elif t == ST_AND:
            other = stack.pop() if stack else False
            cur = stack.pop() if stack else False
            stack.append(cur and other)
        elif t == ST_NOT:
            stack.append(not (stack.pop() if stack else False))
        else:
            stack.append(t in skill_ids)
    return any(stack)


def _support_relevance(g: dict, active: dict) -> float:
    """Heuristic rank: damage-dealing supports first (element match, 'more',
    crit, pen), then tag overlap with the active skill."""
    ge = g.get("grantedEffect") or {}
    text = " ".join(str(x) for x in (ge.get("description") or "") .split("\n")) if isinstance(ge.get("description"), str) else ""
    stats = " ".join(str(x) for st in (ge.get("statSets") or []) for x in (st.get("stats") or {}).values()) if isinstance(ge.get("statSets"), list) else ""
    blob = (text + " " + stats).lower()
    atags = active.get("tags") or {}
    atags = set(atags.keys()) if isinstance(atags, dict) else set(atags)
    gtags = g.get("tags") or {}
    gtags = set(gtags.keys()) if isinstance(gtags, dict) else set(gtags)
    score = len(atags & gtags) * 0.5
    for e in ("fire", "cold", "lightning", "chaos", "physical"):
        if e in atags and e in blob:
            score += 3
    if "more" in blob:
        score += 2
    try:
        kb = load_combos()
        kb_more = {s["name"].lower() for s in kb.get("supports", [])
                   if "more" in s.get("desc", "").lower()}
        if (g.get("name") or "").lower() in kb_more:
            score += 3
    except Exception:
        pass
    if "penetrat" in blob:
        score += 2
    if "critical" in blob:
        score += 1
    if "damage" in blob:
        score += 1
    return score


def supports_for_active(active: dict, max_supports: int = 200) -> list[dict]:
    """Support gems PoB2 would actually link to this active skill:
    requireSkillTypes expression matches active skillTypeIds, exclude does not.
    Results are ranked by relevance so evaluating the first N is meaningful."""
    d = load_data()
    active_ids = set(active.get("skillTypeIds") or [])
    out = []
    for g in d["gems"]:
        if not g.get("isSupport") or not g.get("skillId"):
            continue
        req = g.get("requireSkillTypes") or []
        exc = g.get("excludeSkillTypes") or []
        if req and not _type_expr_match(req, active_ids):
            continue
        if exc and _type_expr_match(exc, active_ids):
            continue
        if (g.get("grantedEffect") or {}).get("supportGemsOnly"):
            continue
        out.append(g)
    out.sort(key=lambda g: -_support_relevance(g, active))
    return out[:max_supports]


if __name__ == "__main__":
    import sys
    d = load_data()
    cls_name = sys.argv[1] if len(sys.argv) > 1 else "Warrior"
    cls = d["classes"][cls_name]
    nodes = bfs_allocate(d["nodes"], cls["startNodeId"], points=20)
    fireball = find_gem("Fireball")
    gems = [{"name": fireball["name"], "gem_id": fireball["id"],
             "skill_id": fireball["skillId"], "level": 20}]
    for s in supports_for_tags(set(fireball["tags"].keys()), 3):
        gems.append({"name": s["name"], "gem_id": s["id"],
                     "skill_id": s["skillId"], "level": 1})
    xml = make_build_xml(cls_name, None, 20, gems, nodes)
    print(xml)
    print("POB CODE:", encode_pob(xml)[:80], "...")


# --- M4: crafting from the real mod pool ---

SLOT_WKEYS = {
    "Ring 1": ["ring"], "Ring 2": ["ring"], "Amulet": ["amulet"], "Belt": ["belt"],
    "Helmet": ["helmet", "armour"], "Body Armour": ["body_armour", "armour"],
    "Gloves": ["gloves", "armour"], "Boots": ["boots", "armour"],
    "Weapon 1": ["default"],  # weapon-type wkey added dynamically from base type
}

# priority text patterns per gear role; first match wins per mod group
GEAR_PRIORITIES = {
    # PoE2 0.5 wording: "+#% to Critical Hit Chance" is the BASE crit (wands have
    # no weapon base crit in 0.5, so only this mod creates a crit chance) — it must
    # come before any "increased Critical ..." pattern. "Critical Damage Bonus" is
    # the 0.5 wording for crit multiplier.
    "weapon_spell": ["to Level of all", "to Critical Hit Chance", "Critical Damage Bonus",
                     "Spell Damage", "Gain", "Mana", "Critical", "Cast Speed"],
    "weapon_attack": ["to Critical Hit Chance", "Critical Damage Bonus",
                      "increased Physical Damage", "Adds", "Attack Speed", "Critical", "Accuracy"],
    "armour": ["maximum Life", "to Critical Hit Chance", "Critical Damage Bonus",
               "to Fire Resistance", "to Cold Resistance",
               "to Lightning Resistance", "to Chaos Resistance",
               "to all Elemental Resistances", "to all Attributes", "maximum Mana",
               "Armour", "Energy Shield", "Evasion", "Movement Speed"],
}


def _mod_eligible(mod, wkeys) -> bool:
    w = mod.get("weights") or {}
    if not w:
        return True  # untagged/global mod: eligible everywhere
    return any(w.get(k, 0) > 0 for k in wkeys) or w.get("default", 0) > 0


# base type -> mod weightKey category. All weapons share the "weapon" category;
# flat attack damage lives on gloves/ring/quiver (weightKey "default" covers them).
WEAPON_TYPES = ("axe", "sword", "mace", "bow", "claw", "dagger", "crossbow",
                "spear", "flail", "staff", "warstaff", "wand", "sceptre",
                "talisman", "fishing", "traptool", "focus")
BASE_TYPE_TO_WKEY = {
    "body armour": "body_armour", "helmet": "helmet", "gloves": "gloves",
    "boots": "boots", "belt": "belt", "ring": "ring", "amulet": "amulet",
    "shield": "shield", "buckler": "shield", "quiver": "quiver", "flask": "flask",
    "charm": "charm",
}


def base_wkey(base_type: str) -> str:
    t = (base_type or "").lower()
    for k, v in BASE_TYPE_TO_WKEY.items():
        if k in t:
            return v
    if any(w in t for w in WEAPON_TYPES):
        return "weapon"
    return t.replace(" ", "_")


def pick_mods(slot: str, base_type: str, priorities: list, ilvl: int = 86,
              n: int = 3, exclude_groups: set | None = None) -> list[dict]:
    """Pick up to n real mods for a slot: eligible by weightKey, matching a
    priority pattern, best tier (highest ilvl) per group."""
    d = load_data()
    wkeys = list(SLOT_WKEYS.get(slot, ["default"])) + [base_wkey(base_type)]
    # weapon-specific weightKey ("Dueling Wand" -> "wand", "One Hand Mace" -> "mace")
    parts = (base_type or "").lower().replace("-", " ").split()
    if parts:
        wkeys.append(parts[-1])
    exclude_groups = exclude_groups or set()

    def prio(m):
        t = m["text"].lower()
        for i, p in enumerate(priorities):
            if p.lower() in t:
                return i
        return len(priorities)

    by_group = {}
    for m in d["mods"]:
        if m.get("level", 0) > ilvl or m.get("group") in exclude_groups:
            continue
        if not _mod_eligible(m, wkeys):
            continue
        text = m["text"]
        if not any(p.lower() in text.lower() for p in priorities):
            continue
        g = m.get("group") or m["id"]
        cur = by_group.get(g)
        # within a group prefer the earliest priority pattern, then the best tier
        if cur is None or prio(m) < prio(cur) or (prio(m) == prio(cur) and m["level"] > cur["level"]):
            by_group[g] = m
    # order by priority pattern index
    chosen = sorted(by_group.values(), key=prio)[:n]
    return chosen


def essence_for_mod(mod_id: str, slot_type: str) -> str | None:
    """Find an essence that guarantees mod_id on slot_type."""
    d = load_data()
    for e in d["essences"]:
        mods = e.get("mods") or {}
        for st, mid in mods.items():
            if mid == mod_id and (st == slot_type or st in ("Body Armour",) and slot_type == "Body Armour"):
                return e["name"]
            if mid == mod_id and st == slot_type:
                return e["name"]
    # fallback: any slot
    for e in d["essences"]:
        if mod_id in (e.get("mods") or {}).values():
            return e["name"]
    return None


def crafted_gear(active_tags: set, level: int = 90, unique: str | None = None,
                 element: str | None = None, n_mods: int = 3, ilvl: int | None = None,
                 weapon_types: list | None = None, arch_prios: dict | None = None):
    """Gear built from real pool mods. Returns (gear dict slot->item text,
    craft_plan list)."""
    d = load_data()
    bases = d["bases"]
    if ilvl is None:
        ilvl = min(level + 2, 86)
    kind = "attack" if "attack" in active_tags else "spell"
    gear = {}
    plan = []
    elem_cap = element.capitalize() if element else None

    def weapon_priorities():
        if arch_prios and arch_prios.get("weapon_prios"):
            p = list(arch_prios["weapon_prios"])
        elif kind == "attack":
            p = list(GEAR_PRIORITIES["weapon_attack"])
            if elem_cap:
                p = [f"{elem_cap} Damage"] + p
        else:
            p = list(GEAR_PRIORITIES["weapon_spell"])
            if elem_cap:
                p = [f"Level of all {elem_cap}", f"{elem_cap}"] + p
        return p

    # weapon
    if "spell" in active_tags:
        base = (pick_base(bases, "Wand", min(level, 68), elem_hint=elem_cap)
                or pick_base(bases, "Focus", min(level, 68))
                or pick_base(bases, "Staff", min(level, 68), elem_hint=elem_cap))
    elif "attack" in active_tags:
        base = pick_weapon_base(bases, weapon_types, min(level, 68))
        if not base:
            wtype = next((WEAPON_TAG_TO_TYPE[t] for t in active_tags if t in WEAPON_TAG_TO_TYPE), "Axe")
            base = pick_base(bases, wtype, min(level, 68))
    else:
        base = pick_base(bases, "Staff", min(level, 68))
    if base:
        mods = pick_mods("Weapon 1", base["type"], weapon_priorities(), ilvl, n_mods)
        gear["Weapon 1"] = make_item_text(base["name"], [m["text"] for m in mods])
        plan.append({"slot": "Weapon 1", "base": base["name"],
                     "mods": [{"id": m["id"], "text": m["text"], "ilvl": m["level"]} for m in mods],
                     "mods_raw": mods, "cost": item_cost(mods),
                     "essence": next((essence_for_mod(m["id"], base["type"]) for m in mods
                                      if essence_for_mod(m["id"], base["type"])), None)})
        e = plan[-1]["essence"]
        plan[-1]["essence_price"] = essence_price(e)
        plan[-1]["price_chaos"] = round(item_cost(mods) + (essence_price(e) or 0), 1)
        plan[-1]["farm"] = farm_hint("essence", e) or farm_hint("transmutation_aug")

    # resist coverage: one specific resist on the first 4 armour slots
    # (fire/cold/lightning/chaos), then "all Elemental Resistances" on the rest,
    # so the total reaches ~135% per element = 75 effective after the -60 penalty
    resist_cycle = ["Fire", "Cold", "Lightning", "Chaos"]
    used_resist_groups = set()
    for i, (slot, tsubstr) in enumerate([("Helmet", "Helmet"), ("Body Armour", "Body Armour"),
                                          ("Gloves", "Gloves"), ("Boots", "Boots"), ("Belt", "Belt"),
                                          ("Amulet", "Amulet"), ("Ring 1", "Ring"), ("Ring 2", "Ring")]):
        if unique and unique_slot(unique) == slot:
            gear[slot] = unique_item_text(unique)
            u = d["uniques_by_name"][unique]
            plan.append({"slot": slot, "base": "UNIQUE", "unique": unique, "mods": [],
                         "cost": "trade", "price_chaos": price_of(unique),
                         "source": u.get("source"), "farm": farm_hint("unique", unique)})
            continue
        base = pick_base(bases, tsubstr, min(level, 68))
        if not base:
            continue
        target_resist = resist_cycle[i] if i < 4 else None
        armour_prios = list((arch_prios or {}).get("armour_prios") or GEAR_PRIORITIES["armour"])
        if kind == "attack":
            armour_prios = ["Physical Damage to Attacks"] + armour_prios
        if target_resist:
            prios = [f"to {target_resist} Resistance", "to all Elemental Resistances"] + \
                    [p for p in armour_prios if "Resistance" not in p]
        else:
            prios = ["to all Elemental Resistances", "to Chaos Resistance"] + \
                    [p for p in armour_prios if "Resistance" not in p]
        mods = pick_mods(slot, base["type"], prios, ilvl, n_mods,
                         exclude_groups=used_resist_groups)
        for m in mods:
            # only exclude specific-resist groups; all-elem/chaos share a group
            # with them and must stay available for later slots
            if ("esistance" in m["text"] and "all Elemental" not in m["text"]
                    and "Chaos" not in m["text"]):
                used_resist_groups.add(m.get("group") or m["id"])
        gear[slot] = make_item_text(base["name"], [m["text"] for m in mods])
        ess = next((essence_for_mod(m["id"], base["type"]) for m in mods
                    if essence_for_mod(m["id"], base["type"])), None)
        plan.append({"slot": slot, "base": base["name"],
                     "mods": [{"id": m["id"], "text": m["text"], "ilvl": m["level"]} for m in mods],
                     "mods_raw": mods, "cost": item_cost(mods),
                     "essence": ess,
                     "hint": (f"essence {ess}" if ess else "alt/aug spam then regal")
                              + f", {n_mods} mods target"})
        plan[-1]["essence_price"] = essence_price(ess)
        plan[-1]["price_chaos"] = round(item_cost(mods) + (essence_price(ess) or 0), 1)
        plan[-1]["farm"] = farm_hint("essence", ess) or farm_hint("transmutation_aug")
    return gear, plan


def make_config_xml(boss: str | None = None, enemy_level: int | None = None,
                    title: str = "config", extra: dict | None = None) -> str:
    """PoB2 config inputs use TYPED attributes: boolean=/number=/string= (not value=).
    Charges default on: real builds assume max power/frenzy/endurance charges."""
    inputs = []
    if boss:
        inputs.append(f'    <Input name="enemyIsBoss" string="{boss}"/>')
    if enemy_level:
        inputs.append(f'    <Input name="enemyLevel" number="{enemy_level}"/>')
    extra = dict(extra or {})
    extra.setdefault("usePowerCharges", True)
    extra.setdefault("useFrenzyCharges", True)
    extra.setdefault("useEnduranceCharges", True)
    for k, v in extra.items():
        if isinstance(v, bool):
            inputs.append(f'    <Input name="{k}" boolean="{"true" if v else "false"}"/>')
        elif isinstance(v, (int, float)):
            inputs.append(f'    <Input name="{k}" number="{v}"/>')
        else:
            inputs.append(f'    <Input name="{k}" string="{v}"/>')
    if not inputs:
        return "<Config/>"
    return ('<Config activeConfigSet="1">\n  <ConfigSet id="1" title="%s">\n%s\n  </ConfigSet>\n</Config>'
            % (title, "\n".join(inputs)))


# --- cost model (local, relative "chaos-equivalent" units; no scraping) ---

def mod_cost_score(mod: dict) -> float:
    """Relative cost of rolling this mod: rarer (low weight) + higher ilvl tier
    = more expensive. Roughly chaos-equivalent units."""
    w = sum(v for v in (mod.get("weights") or {}).values() if v > 0) or 1
    return round((mod.get("level", 1) ** 1.2) * 100.0 / w, 2)


def item_cost(mods: list[dict], unique: bool = False):
    if unique:
        return "trade"
    return round(sum(mod_cost_score(m) for m in mods), 1)


def build_cost(craft_plan: list[dict]) -> float:
    total = 0.0
    for entry in craft_plan:
        c = entry.get("price_chaos", entry.get("cost"))
        if isinstance(c, (int, float)):
            total += c
    return round(total, 1)


BUDGET_TIERS = {
    "budget": {"ilvl": 60, "n_mods": 2, "label": "budget rares (leveling/early maps)"},
    "mid": {"ilvl": 76, "n_mods": 3, "label": "mid rares (yellow maps)"},
    "endgame": {"ilvl": 86, "n_mods": 4, "label": "endgame crafted"},
}


def crafted_gear_variant(active_tags, level, unique=None, element=None, tier="endgame",
                         weapon_types=None, arch_prios=None):
    """One budget variant of the crafted gear. Returns (gear, plan, cost)."""
    t = BUDGET_TIERS[tier]
    gear, plan = crafted_gear(active_tags, level, unique=unique, element=element,
                              n_mods=t["n_mods"], ilvl=t["ilvl"], weapon_types=weapon_types,
                              arch_prios=arch_prios)
    cost = build_cost(plan)
    return gear, plan, cost


def leveling_uniques(element: str | None = None, kind: str | None = None,
                     n: int = 5, max_mods: int = 4) -> list[dict]:
    """Cheap-ish uniques that help while leveling: mods matching the element/kind,
    few mods (common drops). Each gets a rough cost hint."""
    d = load_data()
    out = []
    kws = []
    if element:
        kws.append(element.capitalize())
    if kind:
        kws.append(kind.capitalize())
    import re as _re
    for u in d["uniques"]:
        if len(u["mods"]) > max_mods:
            continue
        text = " ".join(u["mods"])
        if kws and not any(_re.search(rf"\b{kw.lower()}\b", text.lower()) for kw in kws):
            continue
        if not kws and "to maximum Life" not in text and "Resistance" not in text:
            continue
        # skip uniques that are clearly for another weapon kind (e.g. bow for a spell build)
        if kind == "spell" and _re.search(r"\b(bow|arrow|quiver|crossbow|bolt)\b", text.lower()):
            continue
        if kind == "attack" and _re.search(r"\b(spell|wand|staff|cast)\b", text.lower()):
            continue
        out.append({"name": u["name"], "slot": u["slot"],
                    "why": next((m for m in u["mods"]
                                 if any(kw.lower() in m.lower() for kw in kws)), u["mods"][0] if u["mods"] else ""),
                    "est_cost": "low (common drop)" if len(u["mods"]) <= 3 else "check trade"})
        if len(out) >= n:
            break
    return out
