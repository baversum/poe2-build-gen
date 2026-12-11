#!/usr/bin/env python3
"""report.py — render build_finder proposals as a standalone HTML report.

Improvements over v1 (multi-persona review 2026-12-10):
- summary table at top (sortable, tier badges, tags like Mobalytics)
- run metadata header (params of the generation)
- ascendancy shown by NAME, not internal id
- humanized FR stats (k/M), resists vs cap 75 color-coded, "—" for missing
- "copy PoB code" button + import help
- craft plan with total, rounded costs, single farm note

Usage:
  python3 tools/report.py proposals.json [report.html] [--meta /tmp/meta.json]
"""
import argparse
import html
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pobgen  # noqa: E402

CSS = """
body { font-family: system-ui, sans-serif; background: #14161c; color: #d7dae0;
       margin: 24px auto; max-width: 1150px; padding: 0 12px; }
h1 { color: #e8b34b; } h2 { color: #7fb4e8; border-bottom: 1px solid #333; padding-bottom: 4px; }
h3 { color: #c9a0dc; margin-bottom: 6px; }
.build { background: #1c1f27; border: 1px solid #2c303c; border-radius: 8px;
         padding: 16px; margin: 18px 0; }
.stats span { display: inline-block; margin: 2px 8px 2px 0; background: #262a35;
              padding: 3px 9px; border-radius: 5px; font-size: 13px; }
.stat-ok { background: #234a2a !important; } .stat-warn { background: #4a3a1a !important; }
.stat-bad { background: #5a2323 !important; }
table { border-collapse: collapse; margin: 8px 0; font-size: 13px; width: 100%; }
td, th { border: 1px solid #2c303c; padding: 4px 8px; text-align: left; }
th { background: #262a35; cursor: pointer; user-select: none; }
th:hover { background: #323748; }
.tt { cursor: help; border-bottom: 1px dotted #7fb4e8; }
.tag { font-size: 11px; padding: 1px 6px; border-radius: 4px; margin-left: 6px; }
.req { background: #5a2323; color: #ffb3b3; } .opt { background: #234a2a; color: #b3ffc9; }
.tier { background: #e8b34b; color: #14161c; font-weight: bold; }
.code { font-family: monospace; font-size: 11px; word-break: break-all; color: #9aa;
        max-height: 90px; overflow: auto; background: #101218; padding: 6px; border-radius: 5px; }
.muted { color: #889; font-size: 12px; }
button { padding: 6px 14px; background: #e8b34b; border: 0; border-radius: 6px;
         font-weight: bold; cursor: pointer; }
button.copied { background: #4a9a5a; }
.arch { background: #241f14; border: 1px solid #4a3a1a; border-radius: 6px;
        padding: 8px 12px; margin: 8px 0; font-size: 13px; }
.meta { background: #1c1f27; border: 1px solid #2c303c; border-radius: 8px;
        padding: 10px 14px; font-size: 13px; color: #9ab; margin-bottom: 16px; }
details { margin: 6px 0; } summary { cursor: pointer; color: #7fb4e8; }
.gems { margin: 8px 0; }
.gem { display: inline-block; padding: 4px 12px; margin: 2px 4px 2px 0; border-radius: 14px;
       font-size: 13px; font-weight: bold; background: #262a35; border: 1px solid #2c303c; }
.gem.active { background: #4a3a1a; border-color: #e8b34b; color: #ffd98a; }
.gem.sup { background: #1d2b3a; border-color: #3a6a8a; color: #9fd0f0; font-weight: normal; }
.tree-wrap { background: #101218; border: 1px solid #2c303c; border-radius: 8px;
             margin: 8px 0; overflow: hidden; }
.tree-bar { padding: 6px 8px; background: #1c1f27; display: flex; flex-wrap: wrap; gap: 4px;
            align-items: center; }
.bandbtn { padding: 3px 10px; font-size: 12px; background: #262a35; color: #d7dae0;
           border: 1px solid #2c303c; border-radius: 5px; cursor: pointer; font-weight: normal; }
.bandbtn.active { background: #e8b34b; color: #14161c; font-weight: bold; }
.zoombtn { padding: 3px 9px; font-size: 12px; background: #262a35; color: #d7dae0;
           border: 1px solid #2c303c; border-radius: 5px; cursor: pointer; margin-left: auto; }
.tree-scroll { max-height: 560px; overflow: auto; cursor: grab; }
.tree-scroll svg { display: block; width: 100%; height: auto; }
circle.tn { fill: #3d4456; stroke: #22262f; stroke-width: 1; }
text.nlabel { fill: #8b93a7; font-size: 26px; pointer-events: none; paint-order: stroke;
              stroke: #101218; stroke-width: 4px; }
.nodeinfo { margin-left: 8px; font-size: 12px; color: #ffd98a; max-width: 46%;
            overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.nodeinfo b { color: #fff; }
circle.tn.start { fill: #3a6a9a; } circle.tn.astart { fill: #7a4a9a; }
circle.alloc { fill: #e8b34b; stroke: #fff2cf; stroke-width: 1.5; }
circle.alloc.asc { fill: #c07ae8; stroke: #f0d8ff; }
.bandg { display: none; } .bandg.on { display: block; }
"""

STAT_LABELS = {
    "TotalDPS": "DPS", "FullDPS": "DPS full (triggers)", "WithIgniteDPS": "DPS + ignite",
    "IgniteDPS": "DPS ignite", "CritChance": "Crit",
    "Life": "Vie", "EnergyShield": "ES", "Mana": "Mana",
    "FireResist": "Rés. feu", "ColdResist": "Rés. froid", "LightningResist": "Rés. foudre",
    "ChaosResist": "Rés. chaos", "Speed": "Vitesse", "Armour": "Armure",
    "BlockChance": "Block", "Evasion": "Évasion",
}
RES_KEYS = ("FireResist", "ColdResist", "LightningResist", "ChaosResist")
RES_CAP = 75


def esc(x):
    return html.escape(str(x if x is not None else ""))


def fmt(v):
    if v is None:
        return "—"
    if isinstance(v, float):
        if abs(v) >= 1e6:
            return f"{v/1e6:.2f} M"
        if abs(v) >= 1e4:
            return f"{v/1e3:.1f} k"
        return f"{v:.0f}" if abs(v) >= 100 else f"{v:.1f}"
    return str(v)


def tt(text, tip):
    return f'<span class="tt" title="{esc(tip)}">{esc(text)}</span>'


def asc_name(cls, ascend_id):
    if not ascend_id:
        return None
    try:
        pobgen.DATA_DIR = os.environ.get("POB2_DATA", "/tmp/pob2-data")
        d = pobgen.load_data()
        c = d["classes"].get(cls)
        if c:
            return next((a["name"] for a in c["ascendancies"]
                         if a.get("internalId") == ascend_id), ascend_id)
    except Exception:
        pass
    return ascend_id


def tags_for(p):
    tags = []
    variants = p.get("variants") or []
    if variants:
        cheapest = min(v.get("cost") or 1e18 for v in variants)
        if cheapest < 100_000:
            tags.append("Starter")
    if p.get("roadmap") and any(r["skill"] != p["skill"] for r in p["roadmap"][:3]):
        tags.append("Respec early")
    if p.get("required"):
        tags.append("Unique requis")
    return tags


def tree_svg(p, idx):
    """Interactive SVG of the passive tree: full tree faint, allocated nodes gold,
    per-roadmap-band tabs, hover/click info panel, labels on notables/keystones,
    initial view zoomed on the class start, pan (drag) + zoom (wheel/buttons)."""
    try:
        pobgen.DATA_DIR = os.environ.get("POB2_DATA", "/tmp/pob2-data")
        d = pobgen.load_data()
        nodes = d["nodes"]
        cls = d["classes"].get(p.get("class")) or {}
        start_id = cls.get("startNodeId")
    except Exception:
        return ""
    bands = p.get("roadmap") or []
    band_sets = []
    for b in bands:
        ns = b.get("nodes")
        if ns:
            band_sets.append((b.get("band", "?"), b.get("level", "?"), set(int(n) for n in ns)))
    if p.get("allocated"):
        band_sets.append(("Final", 90, set(int(n) for n in p["allocated"])))
    if not band_sets or not nodes:
        return ""
    xs = [n["x"] for n in nodes.values()]
    ys = [n["y"] for n in nodes.values()]
    pad = 500
    minx, miny = min(xs) - pad, min(ys) - pad
    W = max(xs) - minx + 2 * pad
    H = max(ys) - miny + 2 * pad
    X = lambda n: n["x"] - minx
    Y = lambda n: n["y"] - miny

    def tip(n):
        t = esc(n.get("dn") or n.get("name") or f"Node {n.get('id')}")
        sd = n.get("sd") or []
        if sd:
            t += " — " + esc("; ".join(str(x) for x in sd))
        return t

    dpath = []
    for nid, n in nodes.items():
        for l in n.get("linkedId") or []:
            o = nodes.get(l)
            if o and nid < l:
                dpath.append(f"M{X(n):.0f} {Y(n):.0f}L{X(o):.0f} {Y(o):.0f}")
    edges = f'<path d="{" ".join(dpath)}" fill="none" stroke="#242935" stroke-width="2"/>'
    base = ['<g class="treenodes">']
    for nid, n in nodes.items():
        r = (n.get("size") or 54) / 10.0
        cls = "tn"
        if n.get("type") == "ClassStart":
            cls = "tn start"
        elif n.get("type") == "AscendClassStart":
            cls = "tn astart"
        name = esc(n.get("dn") or n.get("name") or "")
        sd = esc("; ".join(str(x) for x in (n.get("sd") or [])))
        base.append(f'<circle class="{cls}" data-id="{nid}" cx="{X(n):.0f}" cy="{Y(n):.0f}" r="{r:.1f}" '
                    f'data-name="{name}" data-stats="{sd}"><title>{tip(n)}</title></circle>')
        # labels for notables / keystones / class starts
        if n.get("type") in ("Notable", "Keystone", "ClassStart", "AscendClassStart") and name:
            base.append(f'<text class="nlabel" x="{X(n):.0f}" y="{Y(n) - r - 6:.0f}" '
                        f'text-anchor="middle">{name}</text>')
    base.append("</g>")
    all_alloc = set()
    for _, _, sset in band_sets:
        all_alloc |= sset
    aedges = []
    for nid in all_alloc:
        n = nodes.get(nid)
        if not n:
            continue
        for l in n.get("linkedId") or []:
            if l in all_alloc and nid < l:
                o = nodes[l]
                aedges.append(f"M{X(n):.0f} {Y(n):.0f}L{X(o):.0f} {Y(o):.0f}")
    aedge_svg = (f'<path d="{" ".join(aedges)}" fill="none" stroke="#e8b34b" '
                 f'stroke-width="3" opacity="0.5"/>') if aedges else ""
    groups = []
    for i, (name, lvl, sset) in enumerate(band_sets):
        cs = []
        for nid in sset:
            n = nodes.get(nid)
            if not n:
                continue
            r = (n.get("size") or 54) / 10.0 + 2.5
            nm = esc(n.get("dn") or n.get("name") or "")
            sd = esc("; ".join(str(x) for x in (n.get("sd") or [])))
            acl = "alloc asc" if n.get("ascendancyName") else "alloc"
            if n.get("ascendancyName"):
                nm = f'{nm} [{n["ascendancyName"]}]'
            cs.append(f'<circle class="{acl}" cx="{X(n):.0f}" cy="{Y(n):.0f}" r="{r:.1f}" '
                      f'data-name="{nm}" data-stats="{sd}"><title>{tip(n)}</title></circle>')
        on = " on" if i == len(band_sets) - 1 else ""
        groups.append(f'<g class="bandg{on}" data-b="{i}">' + "".join(cs) + "</g>")
    tabs = "".join(
        f'<button class="bandbtn{" active" if i == len(band_sets)-1 else ""}" data-b="{i}" data-svg="t{idx}">'
        f"{esc(name)} (lvl {lvl})</button>"
        for i, (name, lvl, _) in enumerate(band_sets))
    # initial view: bounding box of the allocated (final band) nodes + margin,
    # like Mobalytics/Maxroll build pages (zoomed on the actual tree path)
    final = band_sets[-1][2] if band_sets else set()
    pts = [(X(nodes[n]), Y(nodes[n])) for n in final if n in nodes]
    if pts:
        axs = [p[0] for p in pts]; ays = [p[1] for p in pts]
        m = 1200
        bw = max(max(axs) - min(axs) + 2 * m, 3000)
        bh = max(max(ays) - min(ays) + 2 * m, 3000)
        ivb = f"{min(axs) - m:.0f} {min(ays) - m:.0f} {bw:.0f} {bh:.0f}"
    else:
        ivb = f"0 0 {W:.0f} {H:.0f}"
    return (f'<div class="tree-wrap"><div class="tree-bar">{tabs}'
            f'<button class="zoombtn" data-z="fit" data-svg="t{idx}">tout voir</button>'
            f'<button class="zoombtn" data-z="0.7" data-svg="t{idx}">−</button>'
            f'<button class="zoombtn" data-z="1.4" data-svg="t{idx}">+</button>'
            f'<div class="nodeinfo" id="ni{idx}">Survole un nœud…</div></div>'
            f'<div class="tree-scroll" id="scroll{idx}">'
            f'<svg id="t{idx}" viewBox="{ivb}" data-vb="0 0 {W:.0f} {H:.0f}">'
            + edges + "".join(base) + aedge_svg + "".join(groups) + "</svg></div></div>")


def combos_html(p):
    """Relevant KB mechanics for this build (by archetype element/mechanic)."""
    try:
        combos = pobgen.load_combos()
    except Exception:
        return ""
    arch = p.get("archetype") or {}
    mech = (arch.get("mechanic") or "").lower()
    elem = (arch.get("element") or "").lower()
    rows = []
    for m in combos.get("mechanics", []):
        blob = (m.get("name", "") + " " + (m.get("effect") or m.get("desc") or "")).lower()
        score = 0
        if mech and any(w in blob for w in mech.split() if len(w) > 3):
            score += 2
        if elem and elem in blob:
            score += 1
        if "trigger" in mech and "trigger" in blob:
            score += 2
        if score >= 2:
            rows.append(m)
    if not rows:
        rows = combos.get("mechanics", [])[:6]
    out = ['<h3>Combos & mécaniques (base de connaissances)</h3><table><tr><th>Combo</th><th>Effet</th><th>Palier</th><th>Budget</th></tr>']
    for m in rows[:8]:
        out.append(f'<tr><td><b>{esc(m["name"])}</b></td><td>{esc(m.get("effect") or m.get("desc") or "")}</td>'
                   f'<td>{esc(m.get("level_band", ""))}</td><td>{esc(m.get("budget", ""))}</td></tr>')
    out.append("</table>")
    return "".join(out)


def gems_html(p):
    chips = [f'<span class="gem active">{esc(p.get("skill"))}</span>']
    for sup in p.get("supports") or []:
        chips.append(f'<span class="gem sup">{esc(sup)}</span>')
    return f'<div class="gems">{"".join(chips)}</div>'


def render(proposals, meta=None) -> str:
    out = ["<html><head><meta charset='utf-8'><title>poe2-build-gen — builds</title>",
           f"<style>{CSS}</style></head><body>", "<h1>poe2-build-gen — propositions</h1>"]
    if not proposals:
        out.append('<div class="meta">⚠️ Aucun build viable trouvé pour ces critères. '
                   'Essaie : ascendance « auto », un autre élément, boss = zone normale, '
                   'ou un autre skill/unique.</div>')
        out.append("</body></html>")
        return "\n".join(out)
    if meta:
        m = " · ".join(f"{esc(k)}={esc(v)}" for k, v in meta.items() if v not in (None, "", "auto"))
        out.append(f'<div class="meta">Run : {m}</div>')

    # --- summary table (tier-list style, sortable) ---
    out.append('<h2>Comparatif</h2><table id="summary"><tr>'
               '<th onclick="sortTable(0)">#</th><th onclick="sortTable(1)">Build</th>'
               '<th onclick="sortTable(2)">Ascendance</th><th onclick="sortTable(3)">DPS</th>'
               '<th onclick="sortTable(4)">Vie</th><th onclick="sortTable(5)">Rés F/C/L/Ch</th>'
               '<th onclick="sortTable(6)">Coût min</th><th>Tags</th></tr>')
    for i, p in enumerate(proposals):
        st = p.get("stats") or {}
        tier = "S" if i == 0 else ("A" if i == 1 else "B")
        res = "/".join(fmt(st.get(k)) for k in RES_KEYS)
        cost = min((v.get("cost") or 0) for v in p.get("variants") or [{"cost": 0}])
        tags = "".join(f'<span class="tag opt">{esc(t)}</span>' for t in tags_for(p))
        an = asc_name(p.get("class"), p.get("ascendancy")) or "—"
        eff_dps = max(st.get("TotalDPS") or 0, st.get("FullDPS") or 0, st.get("WithIgniteDPS") or 0)
        out.append(f'<tr><td><b>{i+1}</b> <span class="tag tier">{tier}</span></td>'
                   f'<td>{esc(p.get("class"))} / {esc(p.get("skill"))}</td>'
                   f'<td>{esc(an)}</td><td>{fmt(eff_dps)}</td><td>{fmt(st.get("Life"))}</td>'
                   f'<td>{esc(res)}</td><td>{fmt(cost)}</td><td>{tags}</td></tr>')
    out.append("</table>")

    # --- per-build cards ---
    for i, p in enumerate(proposals):
        st = p.get("stats") or {}
        an = asc_name(p.get("class"), p.get("ascendancy"))
        title = f"{p.get('class')} / {p.get('skill')}"
        if an:
            title += f" — {an}"
        if p.get("unique"):
            title += f" (autour de {p['unique']})"
        out.append(f'<div class="build"><h2>#{i+1} {esc(title)}</h2>')
        arch = p.get("archetype") or {}
        if arch.get("title"):
            out.append(f'<div class="arch"><b>🎯 {esc(arch["title"])}</b>'
                       + (f' <span class="tag opt">{esc(arch.get("mechanic",""))}</span>' if arch.get("mechanic") else "")
                       + (f'<br><span class="muted">{esc(arch.get("description",""))}</span>' if arch.get("description") else "")
                       + "</div>")
        for r in p.get("required") or []:
            tip = f"Unique REQUIS pour ce build. Farm : {r.get('source') or r.get('why','?')} Prix : {r.get('est_cost','?')}"
            out.append(f'<span class="tag req" title="{esc(tip)}">requis : {esc(r["name"])}</span>')
        out.append('<div class="stats">')
        for k, lab in STAT_LABELS.items():
            v = st.get(k)
            if v is None:
                continue
            cls = ""
            if k in RES_KEYS:
                cls = "stat-ok" if v >= RES_CAP else ("stat-warn" if v >= 0 else "stat-bad")
                tip = f"Résistance effective (après pénalité -60). Cap = {RES_CAP}."
                out.append(f'<span class="{cls}" title="{esc(tip)}">{esc(lab)} : <b>{fmt(v)}%</b></span>')
                continue
            out.append(f"<span>{esc(lab)} : <b>{fmt(v)}</b></span>")
        out.append("</div>")
        out.append(gems_html(p))
        out.append(combos_html(p))
        out.append(f'<p class="muted">Points d\'arbre : {p.get("tree_points")} '
                   f'· arbre de talents ci-dessous (survole = nom + stats, onglets = roadmap) :</p>')
        out.append(tree_svg(p, i))

        if p.get("variants"):
            out.append("<h3>Variantes de budget</h3><table><tr><th>Variante</th>"
                       "<th>Coût estimé</th><th>DPS</th><th>Vie</th><th>Rés F/C/L/Ch (eff.)</th></tr>")
            for v in p["variants"]:
                vs = v.get("stats") or {}
                res = "/".join(fmt(vs.get(k)) for k in RES_KEYS)
                tip = esc(v.get("label", ""))
                out.append(f'<tr><td>{tt(v["name"], tip)}</td><td>{fmt(v.get("cost"))}</td>'
                           f'<td>{fmt(vs.get("TotalDPS"))}</td><td>{fmt(vs.get("Life"))}</td>'
                           f'<td>{esc(res)}</td></tr>')
            out.append("</table>")

        if p.get("roadmap"):
            out.append("<h3>Roadmap de leveling</h3><table><tr><th>Bande</th><th>Niveau</th>"
                       "<th>Skill</th><th>Points d'arbre</th></tr>")
            for r in p["roadmap"]:
                tip = f"Niveau {r['level']} : jouer {r['skill']} avec {r['tree_points']} points alloués."
                out.append(f'<tr><td>{esc(r["band"])}</td><td>{r["level"]}</td>'
                           f'<td>{tt(r["skill"], tip)}</td><td>{r["tree_points"]}</td></tr>')
            out.append("</table>")

        lu = p.get("leveling_uniques_optional") or []
        if lu:
            out.append("<h3>Uniques optionnels (leveling)</h3>")
            for u in lu:
                tip = f"Slot {u['slot']}. Pourquoi : {u.get('why','')}. Coût : {u.get('est_cost','?')}."
                out.append(f'<span class="tag opt" title="{esc(tip)}">{esc(u["name"])}</span>')

        cp = p.get("craft_plan") or []
        if cp:
            total = sum(c.get("price_chaos") or 0 for c in cp if isinstance(c.get("price_chaos"), (int, float)))
            out.append(f'<h3>Plan de craft — coût total estimé : <b>{fmt(total)} chaos</b> '
                       f'(modèle relatif, à calibrer vs trade)</h3>')
            out.append('<table><tr><th>Slot</th><th>Base</th><th>Mods</th><th>Essence</th>'
                       "<th>Prix</th></tr>")
            for j, c in enumerate(cp, 1):
                if c.get("unique"):
                    tip = (f"UNIQUE {c['unique']}. Farm : {c.get('source') or c.get('farm') or 'trade'}. "
                           f"Prix : {c.get('price_chaos') or 'voir trade'}.")
                    out.append(f'<tr><td>{j}. {esc(c["slot"])}</td><td>UNIQUE</td>'
                               f'<td>{tt(c["unique"], tip)}</td><td>—</td>'
                               f'<td>{esc(c.get("price_chaos") or "trade")}</td></tr>')
                    continue
                mods_txt = "; ".join(m["text"] for m in c.get("mods", []))
                ess = c.get("essence")
                tip = (f"Craft : {c.get('hint','')}. Farm : {c.get('farm','')}. "
                       f"Essence : {ess or '—'} ({fmt(c.get('essence_price'))} chaos).")
                out.append(f'<tr><td>{j}. {esc(c["slot"])}</td><td>{esc(c.get("base"))}</td>'
                           f'<td>{tt(mods_txt, tip)}</td><td>{esc(ess or "—")}</td>'
                           f'<td>{fmt(c.get("price_chaos"))}</td></tr>')
            out.append("</table>")
            out.append('<p class="muted">Farm général : essences = monstres rares possédés en map '
                       '(Perfect = boss pinnacle 82+) ; craft basique = transmutation/augmentation/regal.</p>')

        if p.get("pob_code"):
            code = esc(p["pob_code"])
            out.append('<button class="copy" data-code="' + code + '">📋 Copier le code PoB</button>')
            out.append('<details><summary>À quoi sert ce code ?</summary>'
                       "Ouvre <b>Path of Building 2</b> (gratuit) → onglet <b>Import/Export</b> → colle le code. "
                       "Il embarque la roadmap de leveling (onglet Leveling, une spec par bande Act 1 → Endgame) "
                       "et les sets d'items budget/mid (switchables dans l'onglet Items).</details>")
            out.append(f'<p class="code">{code}</p>')
        out.append("</div>")

    out.append(r"""<script>
document.querySelectorAll('button.copy').forEach(b => b.onclick = () => {
  navigator.clipboard.writeText(b.dataset.code).then(() => {
    b.textContent = '✓ copié'; b.classList.add('copied');
    setTimeout(() => { b.textContent = '📋 Copier le code PoB'; b.classList.remove('copied'); }, 1500);
  });
});
document.querySelectorAll('.tree-scroll').forEach(sc => {
  const svg = sc.querySelector('svg');
  const panel = document.getElementById('ni' + svg.id.slice(1));
  svg.addEventListener('mouseover', e => {
    const t = e.target;
    if (t && t.dataset && t.dataset.name && panel) {
      panel.innerHTML = '<b>' + t.dataset.name + '</b>' + (t.dataset.stats ? ' — ' + t.dataset.stats : '');
    }
  });
  svg.addEventListener('click', e => {
    const t = e.target;
    if (t && t.dataset && t.dataset.name && panel) {
      panel.innerHTML = '<b>' + t.dataset.name + '</b>' + (t.dataset.stats ? ' — ' + t.dataset.stats : '');
    }
  });
});
document.querySelectorAll('.bandbtn').forEach(b => b.onclick = () => {
  const svg = document.getElementById(b.dataset.svg);
  svg.querySelectorAll('.bandg').forEach(g => g.classList.toggle('on', g.dataset.b === b.dataset.b));
  document.querySelectorAll(`.bandbtn[data-svg="${b.dataset.svg}"]`).forEach(x => x.classList.remove('active'));
  b.classList.add('active');
});
document.querySelectorAll('.zoombtn').forEach(b => b.onclick = () => {
  const svg = document.getElementById(b.dataset.svg);
  let vb = svg.dataset.vb.split(/\s+/).map(Number);
  if (b.dataset.z === 'reset' || b.dataset.z === 'fit') { svg.setAttribute('viewBox', svg.dataset.vb); return; }
  const f = parseFloat(b.dataset.z);
  const cx = vb[0] + vb[2] / 2, cy = vb[1] + vb[3] / 2;
  vb = [cx - vb[2] / (2 * f), cy - vb[3] / (2 * f), vb[2] / f, vb[3] / f];
  svg.setAttribute('viewBox', vb.join(' '));
});
document.querySelectorAll('.tree-scroll').forEach(sc => {
  const svg = sc.querySelector('svg');
  let drag = null;
  sc.addEventListener('mousedown', e => { drag = {x: e.clientX, y: e.clientY,
    vb: svg.getAttribute('viewBox').split(/\s+/).map(Number)}; sc.style.cursor = 'grabbing'; });
  window.addEventListener('mouseup', () => { drag = null; sc.style.cursor = 'grab'; });
  window.addEventListener('mousemove', e => {
    if (!drag) return;
    const r = svg.getBoundingClientRect();
    const vb = drag.vb;
    const dx = (e.clientX - drag.x) / r.width * vb[2];
    const dy = (e.clientY - drag.y) / r.height * vb[3];
    svg.setAttribute('viewBox', `${vb[0]-dx} ${vb[1]-dy} ${vb[2]} ${vb[3]}`);
  });
  sc.addEventListener('wheel', e => {
    e.preventDefault();
    const vb = svg.getAttribute('viewBox').split(/\s+/).map(Number);
    const f = e.deltaY > 0 ? 1.15 : 0.87;
    const cx = vb[0] + vb[2] / 2, cy = vb[1] + vb[3] / 2;
    svg.setAttribute('viewBox', `${cx - vb[2]/(2*f)} ${cy - vb[3]/(2*f)} ${vb[2]/f} ${vb[3]/f}`);
  }, {passive: false});
});
function sortTable(col) {
  const t = document.getElementById('summary');
  const rows = Array.from(t.rows).slice(1);
  const asc = t.dataset.sortCol == col && t.dataset.dir === 'asc' ? false : true;
  t.dataset.sortCol = col; t.dataset.dir = asc ? 'asc' : 'desc';
  rows.sort((a, b) => {
    const x = a.cells[col].textContent, y = b.cells[col].textContent;
    const nx = parseFloat(x.replace(/[^0-9.,-]/g, '').replace(',', '.'));
    const ny = parseFloat(y.replace(/[^0-9.,-]/g, '').replace(',', '.'));
    const cmp = (!isNaN(nx) && !isNaN(ny)) ? nx - ny : x.localeCompare(y);
    return asc ? cmp : -cmp;
  });
  rows.forEach(r => t.appendChild(r));
}
</script></body></html>""")
    return "\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("dst", nargs="?", default="report.html")
    ap.add_argument("--meta", default=None, help="JSON file with run params to show in header")
    args = ap.parse_args()
    with open(args.src) as f:
        proposals = json.load(f)
    meta = None
    if args.meta and os.path.exists(args.meta):
        with open(args.meta) as f:
            meta = json.load(f)
    with open(args.dst, "w") as f:
        f.write(render(proposals, meta))
    print(f"wrote {args.dst} ({len(proposals)} proposals)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
