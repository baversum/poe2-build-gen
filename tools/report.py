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
.meta { background: #1c1f27; border: 1px solid #2c303c; border-radius: 8px;
        padding: 10px 14px; font-size: 13px; color: #9ab; margin-bottom: 16px; }
details { margin: 6px 0; } summary { cursor: pointer; color: #7fb4e8; }
"""

STAT_LABELS = {
    "TotalDPS": "DPS", "Life": "Vie", "EnergyShield": "ES", "Mana": "Mana",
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
        out.append(f'<tr><td><b>{i+1}</b> <span class="tag tier">{tier}</span></td>'
                   f'<td>{esc(p.get("class"))} / {esc(p.get("skill"))}</td>'
                   f'<td>{esc(an)}</td><td>{fmt(st.get("TotalDPS"))}</td><td>{fmt(st.get("Life"))}</td>'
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
        if p.get("supports"):
            out.append(f'<p class="muted">Supports : {esc(", ".join(p["supports"]))} '
                       f'· points d\'arbre : {p.get("tree_points")}</p>')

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

    out.append("""<script>
document.querySelectorAll('button.copy').forEach(b => b.onclick = () => {
  navigator.clipboard.writeText(b.dataset.code).then(() => {
    b.textContent = '✓ copié'; b.classList.add('copied');
    setTimeout(() => { b.textContent = '📋 Copier le code PoB'; b.classList.remove('copied'); }, 1500);
  });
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
