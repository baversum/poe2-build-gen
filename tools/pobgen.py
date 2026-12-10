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
    nodes = {n["id"]: n for n in tree["nodes"]}
    gems_by_name = {g["name"]: g for g in gems["gems"] if g.get("name")}
    _cache.update({
        "tree": tree, "nodes": nodes, "classes": {c["name"]: c for c in classes},
        "gems": gems["gems"], "gems_by_name": gems_by_name,
    })
    return _cache


def bfs_allocate(nodes, start_id: int, points: int, prefer: set | None = None):
    """Allocate `points` nodes reachable from start_id. BFS order; if `prefer`
    (set of node ids, e.g. notables matching the archetype) is given, those are
    prioritized: we path to each preferred node (shortest path) before filling
    with plain BFS nodes."""
    allocated = set()
    start = nodes.get(start_id)
    if start is None:
        raise ValueError(f"start node {start_id} not in tree")
    allocated.add(start_id)

    def path_to(target):
        """BFS shortest path start->target; returns list of node ids or None."""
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
            for nxt in nodes[cur].get("connections", []):
                if nxt in nodes and nxt not in prev:
                    prev[nxt] = cur
                    q.append(nxt)
        return None

    if prefer:
        for t in sorted(prefer, key=lambda t: -len(nodes.get(t, {}).get("connections", []))):
            if len(allocated) >= points:
                break
            path = path_to(t)
            if path:
                for n in path:
                    if len(allocated) < points:
                        allocated.add(n)
                    else:
                        break

    # fill remaining with BFS from all allocated nodes
    q = deque(allocated)
    seen = set(allocated)
    while q and len(allocated) < points:
        cur = q.popleft()
        for nxt in nodes[cur].get("connections", []):
            if nxt in nodes and nxt not in seen:
                seen.add(nxt)
                allocated.add(nxt)
                q.append(nxt)
                if len(allocated) >= points:
                    break
    return sorted(allocated)


GEM_ATTRS = ('count="1" level="{level}" quality="0" nameSpec="{name}" '
             'skillId="{skill_id}" gemId="{gem_id}" enabled="true" '
             'enableGlobal1="true" enableGlobal2="true" corrupted="false"')


def make_build_xml(class_name: str, ascend_internal_id: str | None, level: int,
                   gems: list[dict], allocated_nodes: list[int],
                   title: str = "M2") -> str:
    """gems: list of dicts with keys name, gem_id, skill_id, level (active first)."""
    d = load_data()
    cls = d["classes"][class_name]
    class_internal = cls["integerId"]
    ascend_class_id = 0
    ascend_name = "None"
    if ascend_internal_id:
        for i, a in enumerate(cls["ascendancies"], start=1):
            if a["internalId"] == ascend_internal_id:
                ascend_class_id = i
                ascend_name = a["name"]
                break
    nodes_str = ",".join(str(n) for n in allocated_nodes)
    gem_xml = "\n".join(
        "      <Gem " + GEM_ATTRS.format(
            level=g.get("level", 20), name=g["name"],
            skill_id=g["skill_id"], gem_id=g["gem_id"]) + "/>"
        for g in gems)
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<PathOfBuilding2>
  <Build targetVersion="0_1" characterLevelAutoMode="false" mainSocketGroup="1" className="{class_name}" viewMode="IMPORT" ascendClassName="{ascend_name}" level="{level}"/>
  <Tree activeSpec="1">
    <Spec title="{title}" classInternalId="{class_internal}" ascendClassId="{ascend_class_id}" ascendancyInternalId="{ascend_internal_id or ''}" nodes="{nodes_str}" masteryEffects="" url=""/>
  </Tree>
  <Skills activeSkillSet="1" defaultGemLevel="normalMaximum" defaultGemQuality="0">
    <SkillSet id="1" title="{title}">
      <Skill enabled="true" mainActiveSkill="1" includeInFullDPS="true" label="">
{gem_xml}
      </Skill>
    </SkillSet>
  </Skills>
  <Items/>
  <Config/>
</PathOfBuilding2>
"""


def encode_pob(xml: str) -> str:
    """XML -> pobb.in export code (zlib + urlsafe base64, no padding)."""
    compressed = zlib.compress(xml.encode("utf-8"), 9)
    return base64.urlsafe_b64encode(compressed).decode("ascii").rstrip("=")


def find_gem(name: str) -> dict:
    d = load_data()
    g = d["gems_by_name"].get(name)
    if not g:
        raise ValueError(f"gem not found: {name}")
    return g


def supports_for_tags(active_tags: set, max_supports: int = 4) -> list[dict]:
    """Pick support gems whose tags overlap the active skill's tags."""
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
